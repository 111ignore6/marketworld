"""B5dd direct research verifier; no rank, no stable scoring changes."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, cast

from marketworld.evaluation.research_scoring import PublishedReference, research_score
from marketworld.market.models import Trade
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
from marketworld.scenarios.background_market import BackgroundRoleAllocationPolicy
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
    root: Path, expected_sha256: dict[str, str], *, arm: Literal["legacy", "combined"]
) -> dict[str, Any]:
    """Verify exact operator-frozen artifacts plus full durable chain and replay.

    Narrow scope: existing legacy roster/anchor economic-world-v1, V14 fully
    sealed, continuous-v1, 120/30/6. Alternate policy artifacts are refused
    unless a version-matched verifier is separately implemented.
    """
    roles: BackgroundRoleAllocationPolicy = (
        "cyclic-v1" if arm == "legacy" else "seeded-stratified-v1"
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
        or cfg.windows_per_day != 6
        or cfg.trading_days != 30
        or cfg.history_days != 120
    ):
        raise ValueError("not the supported completed research evidence scope")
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
        "schema": SCHEMA,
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
