"""B5dd direct research verifier; no rank, no stable scoring changes."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, cast

from marketworld.evaluation.research_scoring import PublishedReference, research_score
from marketworld.market.models import Trade
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
from marketworld.scenarios.background_market import (
    DEFAULT_WILLINGNESS_POLICY,
    BackgroundRoleAllocationPolicy,
)
from marketworld.scenarios.continuous_history import verify_continuous_history
from marketworld.scenarios.economic_trial import (
    RUN_ID,
    TrialBudget,
    _audit_recovered_economic,
    _canonical,
    _init_manifest,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import EconomicWorld, WorldConfig, generate_world
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.v10_init import InitManifest

SCHEMA = "marketworld-research-durable-audit-v1"
BOUNDED_SCHEMA = "marketworld-research-durable-audit-willingness-v1"
JointProfile = Literal["held-position-v1", "designated-high-sell-v1"]
JointArm = Literal["combined", "combined-bounded"]
FILES = {
    "market.sqlite3",
    "report.json",
    "world-config.json",
    "market-manifest.json",
    "public-window-evidence.jsonl",
    "public-traded-history.json",
}
MAX_JSON = 8 * 1024**2
MAX_DB = 1024**3


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate evidence JSON key")
        result[name] = value
    return result


def _parse(payload: bytes) -> Any:
    return json.loads(
        payload,
        object_pairs_hook=_unique,
        parse_constant=lambda v: (_ for _ in ()).throw(ValueError("nonfinite JSON")),
    )


def _file(root: Path, name: str) -> Path:
    p = root / name
    if not p.is_file() or p.is_symlink():
        raise ValueError("expected regular artifact: " + name)
    return p


def artifact_commitment(root: Path) -> dict[str, str]:
    """Capture independent trusted input identities, not a signature or admission."""
    if root.is_symlink() or (root / "failure.json").exists():
        raise ValueError("invalid completed evidence directory")
    for suffix in ("-wal", "-shm", "-journal"):
        if (root / ("market.sqlite3" + suffix)).exists():
            raise ValueError("unsealed database sidecar")
    result = {}
    for name in sorted(FILES):
        p = _file(root, name)
        limit = MAX_DB if name == "market.sqlite3" else MAX_JSON
        if p.stat().st_size > limit:
            raise ValueError("evidence exceeds byte limit")
        h = sha256()
        with p.open("rb") as f:
            for block in iter(lambda: f.read(1024**2), b""):
                h.update(block)
        result[name] = h.hexdigest()
    return result


def _read(root: Path, name: str) -> Any:
    with _file(root, name).open("rb") as f:
        b = f.read(MAX_JSON + 1)
    if len(b) > MAX_JSON:
        raise ValueError("evidence JSON exceeds budget")
    return _parse(b)


def _public_reference(
    root: Path, world: EconomicWorld, report: dict[str, Any]
) -> dict[str, PublishedReference]:
    projection = sha256(
        _canonical(
            {
                "history": [asdict(v) for v in world.history],
                "trading": [asdict(v) for v in world.trading],
            }
        )
    ).hexdigest()
    if report.get("public_projection_sha256") != projection:
        raise ValueError("regenerated public projection differs")
    with _file(root, "public-window-evidence.jsonl").open("rb") as f:
        for number, public in enumerate(world.trading, 1):
            line = f.readline(65537)
            if not line or len(line) > 65536:
                raise ValueError("invalid public evidence line")
            row = _parse(line)
            if (
                type(row.get("round")) is not int
                or row["round"] != number
                or type(row.get("logical_tick")) is not int
                or row["logical_tick"] != 120 + number
                or row.get("public_window_sha256") != sha256(_canonical(asdict(public))).hexdigest()
            ):
                raise ValueError("actual public window evidence differs from regenerated world")
        if f.read(1):
            raise ValueError("extra public evidence")
    # This is the published reference before the final participant decision,
    # not a fair price, not a later private fundamental, not the actual quote.
    return {
        symbol: PublishedReference(price, 120 + len(world.trading))
        for symbol, price in world.trading[-1].reference_ticks
    }


def _durable_research(
    root: Path,
    expected_sha256: dict[str, str],
    *,
    arm: Literal["legacy", "combined", "combined-bounded"],
) -> dict[str, Any]:
    """Verify exact operator-frozen artifacts plus full durable chain and replay.

    Narrow scope: existing legacy roster/anchor economic-world-v1, V14 fully
    sealed, continuous-v1, 120/30/6. Alternate policy artifacts are refused
    unless a version-matched verifier is separately implemented.
    """
    if arm not in ("legacy", "combined", "combined-bounded"):
        raise ValueError("unrecognized research policy arm")
    roles: BackgroundRoleAllocationPolicy = (
        "cyclic-v1" if arm == "legacy" else "seeded-stratified-v1"
    )
    willingness = (
        "bounded-willingness-v1" if arm == "combined-bounded" else DEFAULT_WILLINGNESS_POLICY
    )
    anchor = "initial-or-last-v1" if arm == "legacy" else "reference-on-untraded-v1"
    if artifact_commitment(root) != expected_sha256:
        raise ValueError("artifact commitment differs")
    report = _read(root, "report.json")
    cfg = WorldConfig(**_read(root, "world-config.json"))
    if (
        report.get("status") != "completed"
        or report.get("storage_engine") != "v14-lab"
        or report.get("history_mode") != "continuous-v1"
        or report.get("formal_tick_offset") != 120
        or report.get("decision_windows") != 180
        or report.get("paced") is not False
        or report.get("world_model", "economic-world-v1") != "economic-world-v1"
        or report.get("background_role_allocation_policy", "cyclic-v1") != roles
        or report.get("maker_quote_anchor_policy", "initial-or-last-v1") != anchor
        or report.get("willingness_policy", DEFAULT_WILLINGNESS_POLICY) != willingness
        or not isinstance(report.get("traded_prehistory"), dict)
        or report["traded_prehistory"].get("willingness_policy", DEFAULT_WILLINGNESS_POLICY)
        != willingness
        or cfg.windows_per_day != 6
        or cfg.trading_days != 30
        or cfg.history_days != 120
    ):
        raise ValueError("not the supported completed research evidence scope")
    if arm == "combined-bounded" and (
        report.get("willingness_policy") != willingness
        or report["traded_prehistory"].get("willingness_policy") != willingness
        or report["traded_prehistory"].get("maker_quote_anchor_policy") != anchor
        or report["traded_prehistory"].get("background_role_allocation_policy") != roles
    ):
        raise ValueError("bounded research history provenance differs")
    world = generate_world(cfg)
    refs = _public_reference(root, world, report)
    expected = _init_manifest(
        world,
        report["maker_depth_multiplier"],
        report["liquidity_profile"],
        "continuous-v1",
        background_role_allocation_policy=roles,
    )
    manifest = InitManifest.model_validate(_read(root, "market-manifest.json"))
    if manifest != expected:
        raise ValueError("retained genesis manifest differs from regenerated world")
    with closing(_HybridReadStore(root / "market.sqlite3")) as store:
        if store._connection.execute("PRAGMA user_version").fetchone()[0] != 14:
            raise ValueError("not V14 sealed evidence")
        # RunManager re-admits chain and reconstructs ledger, checkpoints, samples.
        manager = RunManager(store)
        score = _audit_recovered_economic(
            store,
            manager,
            world,
            expected,
            "continuous-v1",
            120,
            report,
            RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
            False,
        )
        if _canonical(score) != _canonical(
            (
                report["state_fingerprint"],
                report["independent_metrics"],
                report["evaluation_error"],
                report["terminal_liquidation"],
            )
        ):
            raise ValueError("legacy score, state or settlement evidence differs")
        if not store.verify_hash_chain(RUN_ID):
            raise ValueError("complete durable hash chain invalid")
        reader = store._reader(RUN_ID)
        if reader.prefix != reader.head or reader.prefix_hash != reader.head_hash:
            raise ValueError("not fully sealed committed chain")
        head = reader.head
        head_hash = reader.head_hash.hex()
        trade_count = 0
        action_count = 0
        action_tape = sha256()

        def tape() -> Iterator[Trade]:
            nonlocal trade_count, action_count
            for r in store.iter_timeline(RUN_ID, include_trades=True):
                if r["event_type"] in ("submit_order", "cancel_order"):
                    action_count += 1
                    action_tape.update(
                        _canonical(
                            {
                                key: r[key]
                                for key in (
                                    "event_type",
                                    "tick",
                                    "participant_id",
                                    "action_id",
                                    "accepted",
                                    "payload",
                                    "trades",
                                )
                            }
                        )
                        + b"\n"
                    )
                for t in cast(list[dict[str, Any]], r["trades"]):
                    trade_count += 1
                    yield Trade(**t)

        candidate = research_score(
            manager.get_run(RUN_ID),
            ENTRANT,
            formal_start_tick=120,
            authenticated_ordered_tape=tape(),
            tape_provenance=(
                f"complete chain/locator and ledger replay verified, sealed head {head}:{head_hash}"
            ),
            published_reference=refs,
            reference_provenance=(
                "180 regenerated public windows matched sequential release digests"
            ),
        )
        if report["storage_profile"]["durable_submit_cancel_actions"] != action_count:
            raise ValueError("durable action count differs")
        verify_continuous_history(store, expected, ENTRANT, report["traded_prehistory"])
        if (
            sha256(_canonical(_read(root, "public-traded-history.json"))).hexdigest()
            != report["traded_prehistory"]["public_bars_sha256"]
        ):
            raise ValueError("retained public history differs")
    if artifact_commitment(root) != expected_sha256:
        raise ValueError("evidence changed during audit")
    before = score[1]
    after = candidate["marked_curve_diagnostic"]
    return {
        "schema": BOUNDED_SCHEMA if arm == "combined-bounded" else SCHEMA,
        "ranking_eligible": False,
        "source_scope": (
            "v1 continuous economic sealed full-world engineering, not formal competition"
        ),
        "policy_arm": arm,
        "policy_provenance": "legacy baseline artifact replay"
        if arm == "legacy"
        else "unqualified until controlled reproduction",
        "artifact_commitment": expected_sha256,
        "provenance": {
            "external_signature_verified": False,
            "integrity_and_replay_verified": True,
            "complete_sealed_head_sequence": head,
            "complete_sealed_head_sha256": head_hash,
            "complete_tape_trade_count": trade_count,
            "durable_action_count": action_count,
            "ordered_actions_and_trades_sha256": action_tape.hexdigest(),
            "public_projection_sha256": report["public_projection_sha256"],
            "database_unchanged": True,
            "all_artifact_hashes_unchanged": True,
        },
        "world": {
            "scenario": cfg.scenario,
            "seed": cfg.seed,
            "firms": cfg.firms,
            "background_traders": cfg.background_traders,
        },
        "legacy_v1_metrics": before,
        "research_report": candidate,
        "metric_differences_candidate_minus_legacy": None
        if before is None or after is None
        else {
            key: after[key] - before[key]
            for key in (
                "period_count",
                "total_return",
                "maximum_drawdown",
                "period_volatility",
                "downside_deviation",
                "positive_period_ratio",
            )
        },
    }


def durable_research(root: Path, expected_sha256: dict[str, str]) -> dict[str, Any]:
    """Default direct audit explicitly refuses all research policy variants."""
    return _durable_research(root, expected_sha256, arm="legacy")


def controlled_decision(req: dict[str, Any]) -> str:
    """Fixed observable-only held-position diagnostic, not competitor scoring."""
    obs = req["observation"]
    actions: list[dict[str, Any]] = []
    if req["round"] in (1, 180):
        for q in obs["instruments"]:
            if q["best_ask"] and not q["trading_halted"]:
                price, size = q["best_ask"]
                actions.append(
                    {
                        "kind": "submit",
                        "order_id": f"buy-{req['round']}-{len(actions)}",
                        "instrument_id": q["instrument_id"],
                        "side": "buy",
                        "price_ticks": price,
                        "quantity": min(100, size),
                    }
                )
                if len(actions) == 3:
                    break
    return json.dumps(
        {
            "protocol": req["protocol"],
            "round": req["round"],
            "observed_revision": obs["market_revision"],
            "actions": actions,
        }
    )


def run_controlled_world(
    config: WorldConfig,
    output: Path,
    *,
    arm: Literal["legacy", "combined"],
) -> None:
    if config.firms != 20 or config.background_traders != 100 or config.windows_per_day != 6:
        raise ValueError("controlled reproduction requires the fixed 20/100 six-window world")
    run_economic_trial(
        config,
        output,
        controlled_decision,
        background_group_traders=64,
        maker_policy="inventory-v1",
        liquidity_profile="notional-v1",
        history_mode="continuous-v1",
        range_codec="zstd-9",
        budget=TrialBudget(wall_seconds=600),
        maker_quote_anchor_policy="initial-or-last-v1"
        if arm == "legacy"
        else "reference-on-untraded-v1",
        background_role_allocation_policy="cyclic-v1"
        if arm == "legacy"
        else "seeded-stratified-v1",
    )


def reproduced_durable_research(
    root: Path,
    expected_sha256: dict[str, str],
    reproduction: Path,
) -> dict[str, Any]:
    """Qualify a combined candidate only by running an independent full world.

    A report string or another caller-supplied reproduction is not proof. This
    function generates the fresh reproduction itself using fixed trusted code.
    Equality of ordered actions and fills, state, scores, history and exogenous
    projection establishes behavioral reproducibility, not external signature
    or unique proof of which binary originally generated the candidate.
    """
    if reproduction.exists():
        raise ValueError("fresh reproduction directory required")
    initial = _durable_research(root, expected_sha256, arm="combined")
    cfg = WorldConfig(**_read(root, "world-config.json"))
    run_controlled_world(cfg, reproduction, arm="combined")
    second = _durable_research(reproduction, artifact_commitment(reproduction), arm="combined")
    for key in (
        "ordered_actions_and_trades_sha256",
        "public_projection_sha256",
        "complete_tape_trade_count",
        "durable_action_count",
    ):
        if initial["provenance"][key] != second["provenance"][key]:
            raise ValueError("combined controlled reproduction differs: " + key)
    for key in ("legacy_v1_metrics", "metric_differences_candidate_minus_legacy"):
        if initial[key] != second[key]:
            raise ValueError("combined score reproduction differs")
    first_report = initial["research_report"]
    second_report = second["research_report"]
    if (
        first_report["provenance"]["state_fingerprint"]
        != second_report["provenance"]["state_fingerprint"]
        or first_report["terminal_execution"] != second_report["terminal_execution"]
    ):
        raise ValueError("combined state or settlement reproduction differs")
    if (
        initial["artifact_commitment"]["public-traded-history.json"]
        != second["artifact_commitment"]["public-traded-history.json"]
    ):
        raise ValueError("combined public history reproduction differs")
    if artifact_commitment(root) != expected_sha256:
        raise ValueError("candidate changed while reproducing")
    initial["policy_provenance"] = "independently reproduced controlled order/fill tape and state"
    initial["reproduction_provenance"] = {
        "artifact_commitment": second["artifact_commitment"],
        "provenance": second["provenance"],
        "state_fingerprint": second_report["provenance"]["state_fingerprint"],
        "exact_behavior_reproduced": True,
        "external_signature_verified": False,
    }
    return initial


def _designated_high_sell_decision() -> Callable[[dict[str, Any]], str]:
    """Frozen PR30 observable-only adversarial probe, private state per new world.

    Non-decision logging is omitted, but decision logic/order IDs exactly match
    the already preregistered synthetic probe. No seed, actor role, private
    state, future observation or recalibration enters this entrant's behavior.
    """
    posted: dict[str, str] = {}

    def decide(r: dict[str, Any]) -> str:
        obs = r["observation"]
        acct = obs["account"]
        cash = acct["available_cash_minor"]
        marks = dict(r["world"]["reference_ticks"])
        quotes = sorted(obs["instruments"], key=lambda x: x["instrument_id"])
        for fill in r["execution_updates"]["fills"]:
            for symbol, oid in list(posted.items()):
                if fill.get("order_id") == oid:
                    del posted[symbol]
        actions = []
        start = ((r["round"] - 1) * 8) % len(quotes)
        for cur in (quotes + quotes)[start : start + 8]:
            symbol = cur["instrument_id"]
            ask = cur["best_ask"]
            if cur["trading_halted"]:
                continue
            if ask and ask[0] <= marks[symbol] * 110 // 100:
                qty = min(ask[1], cash * 10000 // (ask[0] * 10005))
                if qty:
                    actions.append(
                        dict(
                            kind="submit",
                            order_id=f"b-{symbol}-{r['round']}",
                            instrument_id=symbol,
                            side="buy",
                            price_ticks=ask[0],
                            quantity=qty,
                        )
                    )
                    cash -= qty * ask[0] + qty * ask[0] * 5 // 10000
            pos = next(
                (
                    x["available_quantity"]
                    for x in acct["positions"]
                    if x["instrument_id"] == symbol
                ),
                0,
            )
            if symbol not in posted and pos > 0:
                posted[symbol] = f"h-{symbol}-{r['round']}"
                actions.append(
                    dict(
                        kind="submit",
                        order_id=posted[symbol],
                        instrument_id=symbol,
                        side="sell",
                        price_ticks=marks[symbol] * 10,
                        quantity=1,
                    )
                )
        if len(actions) > 16:
            raise ValueError("controlled adversarial action budget exceeded")
        return json.dumps(
            dict(
                protocol=r["protocol"],
                round=r["round"],
                observed_revision=obs["market_revision"],
                actions=actions,
            )
        )

    return decide


def _joint_conditions(config: WorldConfig, profile: JointProfile) -> tuple[str, int, str]:
    """Only predeclared, exact ordinary or adversarial source-world designs."""
    if config != WorldConfig(config.seed, config.scenario, firms=20, background_traders=100):
        raise ValueError("joint reproduction requires fixed 20/100 and 120/30/6 world")
    if profile == "held-position-v1" and config.scenario == "normal":
        return "notional-v1", 64, "zstd-9"
    if profile == "designated-high-sell-v1" and config.scenario == "supply_crisis":
        return "legacy", 16, "zstd-19"
    raise ValueError("joint reproduction profile or scenario outside fixed study")


def run_joint_controlled_world(
    config: WorldConfig,
    output: Path,
    *,
    arm: JointArm,
    profile: JointProfile,
) -> None:
    """Run a fresh joint-policy engineering world, not an official trial ranking."""
    liquidity, group, codec = _joint_conditions(config, profile)
    if arm not in ("combined", "combined-bounded"):
        raise ValueError("invalid joint policy arm")
    decide = (
        controlled_decision if profile == "held-position-v1" else (_designated_high_sell_decision())
    )
    # Runtime types are validated by the fixed condition selector above.
    run_economic_trial(
        config,
        output,
        decide,
        background_group_traders=group,
        maker_policy="inventory-v1",
        liquidity_profile=cast(Literal["legacy", "notional-v1"], liquidity),
        history_mode="continuous-v1",
        range_codec=cast(Literal["zstd-9", "zstd-19"], codec),
        budget=TrialBudget(wall_seconds=600),
        maker_quote_anchor_policy="reference-on-untraded-v1",
        background_role_allocation_policy="seeded-stratified-v1",
        willingness_policy=(
            "bounded-willingness-v1" if arm == "combined-bounded" else DEFAULT_WILLINGNESS_POLICY
        ),
    )


def _joint_report_settings(
    root: Path,
    config: WorldConfig,
    profile: JointProfile,
    arm: JointArm,
) -> None:
    liquidity, group, codec = _joint_conditions(config, profile)
    report = _read(root, "report.json")
    expected = {
        "maker_policy": "inventory-v1",
        "liquidity_profile": liquidity,
        "background_group_traders": group,
        "range_codec": codec,
        "maker_depth_multiplier": 1,
        "background_uses_public_sentiment": True,
        "maker_quote_anchor_policy": "reference-on-untraded-v1",
        "background_role_allocation_policy": "seeded-stratified-v1",
        "willingness_policy": (
            "bounded-willingness-v1" if arm == "combined-bounded" else DEFAULT_WILLINGNESS_POLICY
        ),
    }
    if any(report.get(k) != v for k, v in expected.items()):
        raise ValueError("joint controlled reproduction settings differ")


def _research_content(result: dict[str, Any]) -> dict[str, Any]:
    """Compare every score value; only the source-dependent sealed head text may differ."""
    content = dict(result["research_report"])
    provenance = dict(content["provenance"])
    provenance.pop("tape_provenance")
    content["provenance"] = provenance
    return content


def joint_actual_fill_summary(
    root: Path,
    expected_sha256: dict[str, str],
) -> dict[str, int]:
    """Count actual entrant fills and designated high sell proceeds, not assumed P&L."""
    if artifact_commitment(root) != expected_sha256:
        raise ValueError("joint fill evidence commitment differs")
    manifest = InitManifest.model_validate(_read(root, "market-manifest.json"))
    if manifest.fee_bps != 5 or manifest.duration_ticks != 301:
        raise ValueError("unsupported joint fill-summary fee or cadence")
    count = high = gross = fees = 0
    with closing(_HybridReadStore(root / "market.sqlite3")) as store:
        if not store.verify_hash_chain(RUN_ID):
            raise ValueError("joint fill hash chain invalid")
        for event in store.iter_timeline(RUN_ID, include_trades=True):
            for raw in cast(list[dict[str, Any]], event["trades"]):
                if ENTRANT not in (raw["buyer_id"], raw["seller_id"]):
                    continue
                count += 1
                if raw["seller_id"] == ENTRANT and raw["sell_order_id"].startswith("entrant:h-"):
                    high += 1
                    notional = raw["price_ticks"] * raw["quantity"]
                    gross += notional
                    fees += notional * manifest.fee_bps // 10000
    if artifact_commitment(root) != expected_sha256:
        raise ValueError("joint fill evidence changed during audit")
    return {
        "actual_entrant_fill_count": count,
        "designated_high_sell_fill_count": high,
        "designated_high_sell_gross_minor": gross,
        "designated_high_sell_fees_minor": fees,
        "designated_high_sell_net_proceeds_minor_not_profit": gross - fees,
    }


def joint_reproduced_durable_research(
    root: Path,
    expected_sha256: dict[str, str],
    reproduction: Path,
    *,
    arm: JointArm,
    profile: JointProfile,
) -> dict[str, Any]:
    """Versioned joint proof: complete original audit plus independently regenerated world.

    Not an external signature, not unique binary attestation, not ranking.
    No arbitrary decision callback or caller-supplied reproduction is accepted.
    """
    if arm not in ("combined", "combined-bounded"):
        raise ValueError("invalid joint policy arm")
    if reproduction.exists():
        raise ValueError("fresh reproduction directory required")
    initial = _durable_research(root, expected_sha256, arm=arm)
    config = WorldConfig(**_read(root, "world-config.json"))
    _joint_report_settings(root, config, profile, arm)
    run_joint_controlled_world(config, reproduction, arm=arm, profile=profile)
    second = _durable_research(reproduction, artifact_commitment(reproduction), arm=arm)
    _joint_report_settings(reproduction, config, profile, arm)
    for key in (
        "ordered_actions_and_trades_sha256",
        "public_projection_sha256",
        "complete_tape_trade_count",
        "durable_action_count",
    ):
        if initial["provenance"][key] != second["provenance"][key]:
            raise ValueError("joint controlled reproduction differs: " + key)
    for key in ("legacy_v1_metrics", "metric_differences_candidate_minus_legacy"):
        if initial[key] != second[key]:
            raise ValueError("joint legacy score reproduction differs")
    if _research_content(initial) != _research_content(second):
        raise ValueError("joint corrected score, state or settlement reproduction differs")
    for name in ("public-traded-history.json", "public-window-evidence.jsonl"):
        if initial["artifact_commitment"][name] != second["artifact_commitment"][name]:
            raise ValueError("joint released public evidence reproduction differs: " + name)
    if artifact_commitment(root) != expected_sha256:
        raise ValueError("candidate changed while reproducing")
    first_fills = joint_actual_fill_summary(root, expected_sha256)
    second_fills = joint_actual_fill_summary(reproduction, second["artifact_commitment"])
    if first_fills != second_fills:
        raise ValueError("joint actual fill summary reproduction differs")
    initial["actual_fill_summary"] = first_fills
    initial["schema"] = BOUNDED_SCHEMA
    initial["policy_provenance"] = (
        "joint independently regenerated world and exact ordered action/fill tape, state and scores"
    )
    initial["decision_profile"] = profile
    initial["willingness_policy"] = (
        "bounded-willingness-v1" if arm == "combined-bounded" else DEFAULT_WILLINGNESS_POLICY
    )
    initial["reproduction_provenance"] = {
        "artifact_commitment": second["artifact_commitment"],
        "provenance": second["provenance"],
        "exact_behavior_reproduced": True,
        "exact_legacy_and_corrected_scores_reproduced": True,
        "exact_public_history_and_window_evidence_reproduced": True,
        "state_fingerprint": second["research_report"]["provenance"]["state_fingerprint"],
        "external_signature_verified": False,
    }
    return initial
