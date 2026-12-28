"""Opt-in 24×6 logical-clock engineering evidence and dual-grid valuation.

Independent market/decision evidence, not real-time qualification or rank.
Existing 6-window and official scoring remain unchanged.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from math import isfinite
from pathlib import Path
from typing import Any, Final, cast

from marketworld.evaluation.audit import audit_metrics
from marketworld.evaluation.metrics import EquityPoint, EvaluationInputError, evaluate_equity_curve
from marketworld.evaluation.research_durable import _file, _parse, _read
from marketworld.evaluation.research_scoring import PublishedReference, research_score
from marketworld.market.market import MarketSnapshot
from marketworld.market.models import Trade
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
from marketworld.runs.experiment import ExperimentRun
from marketworld.scenarios.continuous_history import verify_continuous_history
from marketworld.scenarios.economic_trial import (
    RUN_ID,
    EconomicDecision,
    _audit_recovered_economic,
    _canonical,
    _init_manifest,
)
from marketworld.scenarios.economic_world import (
    EconomicWorld,
    PublicSentiment,
    WorldConfig,
    generate_world,
)
from marketworld.scenarios.intraday_audit import MAX_TAPE_ROW, audit_market_tape
from marketworld.scenarios.public_catalog import PublicCompany, PublicInformationCatalog, TradedBar
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.v10_init import InitManifest

SCHEMA: Final = "marketworld-intraday-independent-research-valuation-v1"
OFFSET: Final = 120
MARKET_WINDOWS: Final = 720
DECISIONS: Final = 180
STRIDE: Final = 4
MARKET_SECONDS: Final = 5
DECISION_SECONDS: Final = 20
TRANSCRIPT: Final = "private-operator-decision-exchanges.jsonl"
CLOCK_PROOF: Final = "private-engineering-clock-provenance.json"
FILES: Final = {
    "market.sqlite3",
    "report.json",
    "world-config.json",
    "market-manifest.json",
    "public-window-evidence.jsonl",
    "public-traded-history.json",
    "public-market-tape.jsonl",
    TRANSCRIPT,
    CLOCK_PROOF,
}
COUNTS: Final = (
    "background_submitted",
    "background_accepted",
    "background_cancelled",
    "background_cancelled_accepted",
    "background_rejected",
    "background_fills_on_actions",
    "entrant_actions",
    "entrant_accepted",
    "entrant_fills_on_actions",
)


def _sha(value: Any) -> str:
    return sha256(_canonical(value)).hexdigest()


def _same(a: Any, b: Any, message: str) -> None:
    if _canonical(a) != _canonical(b):
        raise ValueError(message)


def _integer(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("invalid integer count or coordinate")
    return value


def _number(value: Any) -> float:
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError("invalid timing evidence")
    return float(value)


def _keys(value: Any, expected: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != expected:
        raise ValueError("unexpected or missing evidence fields")
    return value


def _hash(path: Path, max_bytes: int) -> str:
    digest = sha256()
    total = 0
    with path.open("rb") as f:
        while block := f.read(1024**2):
            total += len(block)
            if total > max_bytes:
                raise ValueError("evidence exceeds byte limit")
            digest.update(block)
    return digest.hexdigest()


def cadence_artifact_commitment(root: Path) -> dict[str, str]:
    """Capture original operator-owned complete evidence, never external signature."""
    if not root.is_dir() or root.is_symlink():
        raise ValueError("regular evidence directory required")
    for name in (
        "failure.json",
        "research-report.json",
        "market.sqlite3-wal",
        "market.sqlite3-shm",
        "market.sqlite3-journal",
        "private-network-ledger.jsonl",
    ):
        p = root / name
        if p.exists() or p.is_symlink():
            raise ValueError("unsupported, failed or unsealed evidence")
    return {
        name: _hash(_file(root, name), 1024**3 if name == "market.sqlite3" else 256 * 1024**2)
        for name in sorted(FILES)
    }


def _rows(path: Path, count: int, maximum: int) -> list[dict[str, Any]]:
    output = []
    with path.open("rb") as f:
        for _ in range(count):
            line = f.readline(maximum + 1)
            if not line or len(line) > maximum:
                raise ValueError("evidence row missing or too large")
            row = _parse(line)
            if not isinstance(row, dict):
                raise ValueError("evidence row not object")
            output.append(row)
        if f.read(1):
            raise ValueError("evidence has extra or repeated rows")
    return output


def decision_round_for_window(window: int) -> int | None:
    if type(window) is not int or not 1 <= window <= MARKET_WINDOWS:
        raise ValueError("invalid market window")
    return (window - 1) // STRIDE + 1 if (window - 1) % STRIDE == 0 else None


def _curve(points: Sequence[EquityPoint]) -> tuple[dict[str, Any] | None, str | None]:
    try:
        score = evaluate_equity_curve(list(points))
        audit_metrics(list(points), score)
        return asdict(score), None
    except EvaluationInputError as exc:
        return None, str(exc)


def cadence_valuation(
    run: ExperimentRun,
    tape: Iterator[Trade],
    refs: Mapping[str, PublishedReference],
    *,
    tape_provenance: str,
) -> dict[str, Any]:
    """Compute two named sample grids from one recovered market, one terminal book."""
    market = research_score(
        run,
        ENTRANT,
        formal_start_tick=OFFSET,
        formal_periods=MARKET_WINDOWS,
        authenticated_ordered_tape=tape,
        tape_provenance=tape_provenance,
        published_reference=refs,
        reference_provenance="720 regenerated public windows matched sequential release digests",
    )
    # Existing scorer authenticates complete market grid, terminal duplicate
    # equality/revision and terminal settlement. Now select actual block closes.
    grid = [
        s.point
        for s in run.equity_samples(ENTRANT)
        if OFFSET <= s.point.tick <= OFFSET + MARKET_WINDOWS
    ]
    if [p.tick for p in grid] != list(range(OFFSET, OFFSET + MARKET_WINDOWS + 1)):
        raise ValueError("market sample grid differs")
    decision_grid = grid[::STRIDE]
    if [p.tick for p in decision_grid] != list(range(OFFSET, OFFSET + MARKET_WINDOWS + 1, STRIDE)):
        raise ValueError("decision block sample grid differs")
    decision, error = _curve(decision_grid)
    market_curve = market["marked_curve_diagnostic"]
    if decision is not None and market_curve is not None:
        if (
            decision["period_count"] != DECISIONS
            or decision["period_ticks"] != STRIDE
            or market_curve["period_count"] != MARKET_WINDOWS
            or market_curve["period_ticks"] != 1
            or decision["total_return"] != market_curve["total_return"]
            or decision["maximum_drawdown"] > market_curve["maximum_drawdown"]
        ):
            raise ValueError("decision and market curve invariant differs")
    return {
        "decision_close_mark_curve": decision,
        "decision_close_mark_error": error,
        "market_time_mark_curve": market_curve,
        "market_time_mark_error": market["marked_curve_error"],
        "terminal_execution": market["terminal_execution"],
        "research_score_provenance": market["provenance"],
        "formal_cadence": {
            "start_tick": OFFSET,
            "market_close_tick": OFFSET + MARKET_WINDOWS,
            "terminal_duplicate_tick": OFFSET + MARKET_WINDOWS + 1,
            "terminal_duplicate_verified_same_equity_and_revision": True,
            "market_windows": MARKET_WINDOWS,
            "decision_intervals": DECISIONS,
            "market_tick_seconds": MARKET_SECONDS,
            "decision_block_seconds": DECISION_SECONDS,
            "decision_close_sample_ticks": [p.tick for p in decision_grid],
        },
        "ranking_eligible": False,
    }


def _check_exchange_rows(
    world: EconomicWorld,
    windows: Sequence[dict[str, Any]],
    tape_rows: Sequence[dict[str, Any]],
    decisions: Sequence[dict[str, Any]],
    bars: Sequence[dict[str, Any]],
    report: Mapping[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    """Validate exact public release, decision metadata, quote/cursor and response.

    Real durable replay authenticates quote tape separately. Transport records
    are captured by the trusted operator wrapper; this is not an external
    signed participant transcript or proof of access timing.
    """
    if (
        len(windows) != MARKET_WINDOWS
        or len(tape_rows) != MARKET_WINDOWS
        or len(decisions) != DECISIONS
    ):
        raise ValueError("market/release/decision coverage incomplete")
    projection = _sha(
        {
            "history": [asdict(v) for v in world.history],
            "trading": [asdict(v) for v in world.trading],
        }
    )
    if report.get("public_projection_sha256") != projection:
        raise ValueError("regenerated public projection differs")
    catalog = PublicInformationCatalog(
        [PublicCompany(f.symbol, f.industry, f.shares) for f in world.firms],
        continuous_history=True,
        windows_per_day=24,
    )
    grouped: dict[int, list[TradedBar]] = defaultdict(list)
    for bar in bars:
        item = TradedBar(**bar)
        grouped[item.day].append(item)
    sentiment = PublicSentiment(24)
    for public in world.history:
        catalog.release(public, traded_bars=grouped.pop(public.day, []))
        sentiment.update(public)
    if grouped:
        raise ValueError("unreleased predecessor bars")
    actions: dict[str, list[dict[str, Any]]] = {}
    decision_index = 0
    decision_elapsed_sum = 0.0
    prior_revision = -1
    decision_budget = _number(report["timing"]["decision_budget_seconds"])
    if not 0 < decision_budget < MARKET_SECONDS:
        raise ValueError("inadmissible inference budget")
    for window, (public, row, quote_row) in enumerate(
        zip(world.trading, windows, tape_rows, strict=True), 1
    ):
        tick = OFFSET + window
        decision_round = decision_round_for_window(window)
        if (
            _integer(row.get("round")) != window
            or _integer(row.get("logical_tick")) != tick
            or row.get("public_window_sha256") != _sha(asdict(public))
            or "decision_round" not in row
            or row["decision_round"] != decision_round
            or (decision_round is not None and type(row["decision_round"]) is not int)
        ):
            raise ValueError("public release or decision cadence differs")
        _same(
            row.get("public_sentiment_bps"),
            dict(sentiment.update(public)),
            "public sentiment release differs",
        )
        background = _keys(
            row.get("background"),
            {
                "submitted",
                "accepted",
                "cancelled",
                "cancelled_accepted",
                "rejected",
                "fills_on_actions",
            },
        )
        for value in background.values():
            _integer(value)
        if "financial_statement_release_sha256" in row:
            raise ValueError("statement release requires separate as-of projector")
        paced = _keys(
            row.get("paced_window"),
            {
                "scheduled_start_seconds",
                "scheduled_end_seconds",
                "observed_start_seconds",
                "observed_actions_completed_seconds",
            },
        )
        start = (window - 1) * MARKET_SECONDS
        end = window * MARKET_SECONDS
        if (
            _number(paced["scheduled_start_seconds"]) != start
            or _number(paced["scheduled_end_seconds"]) != end
            or not start <= _number(paced["observed_start_seconds"]) <= start + 0.05
            or not _number(paced["observed_start_seconds"])
            <= _number(paced["observed_actions_completed_seconds"])
            <= end
        ):
            raise ValueError("logical pacing record differs")
        quote = _keys(quote_row, {"market_window", "logical_tick", "market_revision", "quotes"})
        revision = _integer(quote["market_revision"])
        if (
            _integer(quote["market_window"]) != window
            or _integer(quote["logical_tick"]) != tick
            or revision < prior_revision
        ):
            raise ValueError("quote tape cadence/revision differs")
        prior_revision = revision
        if not isinstance(quote["quotes"], list) or len(quote["quotes"]) != world.config.firms:
            raise ValueError("market quote cohort differs")
        snapshots = tuple(MarketSnapshot(**x) for x in quote["quotes"])
        through = catalog.release(public, market_quotes=snapshots, market_tick=tick)
        if decision_round is None:
            if "decision_wall_seconds" in row:
                raise ValueError("response observed outside decision window")
            continue
        if "decision_wall_seconds" not in row:
            raise ValueError("missing completed decision evidence")
        decision_elapsed_sum += _number(row["decision_wall_seconds"])
        entry = _keys(
            decisions[decision_index],
            {
                "schema",
                "round",
                "market_window",
                "logical_tick",
                "observed_revision",
                "public_window_sha256",
                "quote_cohort_sha256",
                "public_information_through",
                "decision_budget_seconds",
                "transport_elapsed_seconds",
                "decision",
            },
        )
        decision_index += 1
        if (
            entry["schema"] != "marketworld-intraday-operator-exchange-v1"
            or _integer(entry["round"]) != decision_round
            or _integer(entry["market_window"]) != window
            or _integer(entry["logical_tick"]) != tick
            or _integer(entry["observed_revision"]) != revision
            or entry["public_window_sha256"] != row["public_window_sha256"]
            or entry["quote_cohort_sha256"] != _sha(quote["quotes"])
            or _integer(entry["public_information_through"]) != through
            or _number(entry["decision_budget_seconds"]) != decision_budget
            or not 0 <= _number(entry["transport_elapsed_seconds"]) <= decision_budget
            or _number(entry["transport_elapsed_seconds"]) > _number(row["decision_wall_seconds"])
        ):
            raise ValueError("decision transport coordinates, release cursor or budget differ")
        response = EconomicDecision.model_validate_json(_canonical(entry["decision"]))
        _same(
            response.model_dump(mode="json"), entry["decision"], "decision response schema differs"
        )
        if response.round != decision_round or response.observed_revision != revision:
            raise ValueError("stale or missing decision response")
        for slot, action in enumerate(response.actions):
            key = f"world-decision:{decision_round}:{slot}"
            actions[key] = [action.model_dump(mode="json"), {"tick": tick}]
    if decision_index != DECISIONS:
        raise ValueError("decision response count differs")
    from math import isclose

    if not isclose(
        decision_elapsed_sum,
        _number(report["timing"]["completed_decision_wall_seconds"]),
        rel_tol=1e-12,
        abs_tol=1e-9,
    ):
        raise ValueError("decision wall evidence summary differs")
    info = report.get("public_information_http")
    if not isinstance(info, Mapping) or (
        _integer(info.get("published_windows")) != OFFSET + MARKET_WINDOWS
        or _integer(info.get("published_records")) != through
        or set(info) != {"published_windows", "published_records"}
    ):
        raise ValueError("public information release summary differs or statements unsupported")
    return actions


def _match_action(row: Mapping[str, Any], expected: list[dict[str, Any]]) -> None:
    action, coordinates = expected
    payload = row["payload"]
    if not isinstance(payload, Mapping) or row["tick"] != coordinates["tick"]:
        raise ValueError("durable decision action coordinate differs")
    if action["kind"] == "submit":
        expected_payload = {
            "action_type": "submit_order",
            "order_id": "entrant:" + action["order_id"],
            "instrument_id": action["instrument_id"],
            "side": action["side"],
            "price_ticks": action["price_ticks"],
            "quantity": action["quantity"],
            "expected_revision": None,
        }
    else:
        expected_payload = {
            "action_type": "cancel_order",
            "order_id": "entrant:" + action["order_id"],
            "expected_revision": None,
        }
    if row["event_type"] != expected_payload["action_type"]:
        raise ValueError("durable decision action type differs")
    _same(dict(payload), expected_payload, "durable action payload differs from recorded decision")


def verify_intraday_engineering(root: Path, expected_sha256: Mapping[str, str]) -> dict[str, Any]:
    """Strict actual recorded logical-clock V1 engineering artifact; no official result."""
    frozen = dict(expected_sha256)
    if cadence_artifact_commitment(root) != frozen:
        raise ValueError("intraday artifact commitment differs")
    report = _read(root, "report.json")
    config = WorldConfig(**_read(root, "world-config.json"))
    clock = _read(root, CLOCK_PROOF)
    if (
        report.get("status") != "completed"
        or report.get("storage_engine") != "v14-lab"
        or report.get("world_model", "economic-world-v1") != "economic-world-v1"
        or report.get("history_mode") != "continuous-v1"
        or report.get("paced") is not True
        or report.get("recovery_verified") is not True
        or _integer(report.get("formal_tick_offset")) != OFFSET
        or _integer(report.get("market_windows")) != MARKET_WINDOWS
        or _integer(report.get("decision_windows")) != DECISIONS
        or config.history_days != 120
        or config.trading_days != 30
        or config.windows_per_day != 24
        or config.firms != 20
        or config.background_traders != 100
    ):
        raise ValueError("unsupported intraday engineering scope")
    if any(
        key in report
        for key in (
            "research_schedule_version",
            "service_market_composition",
            "network_accounting",
            "research_joint_version",
        )
    ):
        raise ValueError("research/V2 profile requires separate versioned proof")
    timing = report.get("timing")
    if not isinstance(timing, Mapping) or (
        timing.get("mode") != "paced-intraday"
        or timing.get("transport") != "process"
        or timing.get("external_decision_enforced") is not True
        or _integer(timing.get("decision_stride")) != STRIDE
        or _number(timing.get("market_window_period_seconds")) != MARKET_SECONDS
        or _number(timing.get("decision_period_seconds")) != DECISION_SECONDS
    ):
        raise ValueError("unsupported transport or timing metadata")
    schedule = timing.get("schedule")
    if not isinstance(schedule, Mapping) or (
        _integer(schedule.get("completed_windows")) != MARKET_WINDOWS
        or _integer(schedule.get("scheduled_windows")) != MARKET_WINDOWS
        or schedule.get("schedule_finished") is not True
        or schedule.get("active_window") is not None
        or _number(schedule.get("nominal_formal_seconds")) != 3600
        or _number(schedule.get("period_seconds")) != MARKET_SECONDS
    ):
        raise ValueError("incomplete schedule metadata")
    if not isinstance(clock, Mapping) or (
        clock.get("clock_mode") != "injected-logical-clock-not-realtime"
        or clock.get("source_commit") != "f954e4ad16809e992b684d7beb8bfda09c67987b"
        or clock.get("real_time_qualified") is not False
        or clock.get("ranking_eligible") is not False
        or clock.get("external_transport") != "operator-recorded-process"
        or clock.get("observation_http_probe") is not True
        or clock.get("transcript_sha256") != frozen[TRANSCRIPT]
        or _integer(clock.get("market_windows")) != MARKET_WINDOWS
        or _integer(clock.get("decision_windows")) != DECISIONS
    ):
        raise ValueError("missing honest engineering clock/transcript provenance")
    # Hash the explicit probe source inputs against the local exact reviewed source.
    source_dir = Path(__file__).resolve().parents[3] / "examples" / "entrants"
    required_scripts = {
        "economic_intraday_probe.py",
        "economic_information_probe.py",
        "economic_execution_probe.py",
    }
    script_hashes = clock.get("entrant_artifacts")
    if not isinstance(script_hashes, dict) or set(script_hashes) != required_scripts:
        raise ValueError("missing probe artifact commitment")
    if any(
        _hash(_file(source_dir, name), 1024**2) != script_hashes[name] for name in required_scripts
    ):
        raise ValueError("local probe artifact bytes differ")
    # Scope the earlier supported fixed-world runner; never accept arbitrary
    # research labels as verified policy provenance.
    if (
        report.get("maker_policy") != "inventory-v1"
        or report.get("liquidity_profile") != "notional-v1"
        or report.get("maker_depth_multiplier") != 1
        or report.get("background_role_allocation_policy", "cyclic-v1") != "cyclic-v1"
        or report.get("maker_quote_anchor_policy", "initial-or-last-v1") != "initial-or-last-v1"
        or report.get("willingness_policy", "unbounded") != "unbounded"
        or report.get("background_uses_public_sentiment") is not True
    ):
        raise ValueError("unsupported intraday engineering policy")
    world = generate_world(config)
    manifest = _init_manifest(
        world, 1, "notional-v1", "continuous-v1", background_role_allocation_policy="cyclic-v1"
    )
    if InitManifest.model_validate(_read(root, "market-manifest.json")) != manifest:
        raise ValueError("independently regenerated market genesis differs")
    windows = _rows(_file(root, "public-window-evidence.jsonl"), MARKET_WINDOWS, 65536)
    quotes = _rows(_file(root, "public-market-tape.jsonl"), MARKET_WINDOWS, MAX_TAPE_ROW)
    decisions = _rows(_file(root, TRANSCRIPT), DECISIONS, 65536)
    bars = _read(root, "public-traded-history.json")
    expected_actions = _check_exchange_rows(world, windows, quotes, decisions, bars, report)
    if frozen["public-market-tape.jsonl"] != report.get("market_quote_tape_sha256"):
        raise ValueError("market tape digest differs")
    refs = {
        symbol: PublishedReference(price, OFFSET + MARKET_WINDOWS)
        for symbol, price in world.trading[-1].reference_ticks
    }
    stats = {key: _integer(report.get(key)) for key in COUNTS}
    history = report.get("traded_prehistory")
    if not isinstance(history, dict):
        raise ValueError("missing continuous history")
    with closing(_HybridReadStore(_file(root, "market.sqlite3"))) as store:
        if store._connection.execute("PRAGMA user_version").fetchone()[0] != 14:
            raise ValueError("V14 required")
        manager = RunManager(store)
        legacy = _audit_recovered_economic(
            store,
            manager,
            world,
            manifest,
            "continuous-v1",
            OFFSET,
            stats,
            RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
            False,
        )
        _same(
            legacy,
            (
                report["state_fingerprint"],
                report["independent_metrics"],
                report["evaluation_error"],
                report["terminal_liquidation"],
            ),
            "old durable diagnostics differ",
        )
        if not store.verify_hash_chain(RUN_ID):
            raise ValueError("market chain invalid")
        reader = store._reader(RUN_ID)
        if reader.prefix != reader.head or reader.prefix_hash != reader.head_hash:
            raise ValueError("market chain not fully sealed")
        head = reader.head_hash.hex()
        audit_market_tape(
            store,
            manifest,
            ENTRANT,
            offset=OFFSET,
            path=_file(root, "public-market-tape.jsonl"),
            expected_digest=frozen["public-market-tape.jsonl"],
            market_windows=MARKET_WINDOWS,
            decision_stride=STRIDE,
        )
        verify_continuous_history(store, manifest, ENTRANT, history)
        if _sha(bars) != history.get("public_bars_sha256"):
            raise ValueError("retained historical bars differ")
        action_count = trade_count = actual_buys = actual_sells = actual_fees = 0
        background_by_tick = {
            tick: dict.fromkeys(
                (
                    "submitted",
                    "accepted",
                    "cancelled",
                    "cancelled_accepted",
                    "rejected",
                    "fills_on_actions",
                ),
                0,
            )
            for tick in range(OFFSET + 1, OFFSET + MARKET_WINDOWS + 1)
        }
        positions: dict[str, int] = defaultdict(int)
        tape_sha = sha256()

        def tape() -> Iterator[Trade]:
            nonlocal action_count, trade_count, actual_buys, actual_sells, actual_fees
            for row in store.iter_timeline(RUN_ID, include_trades=True):
                if row["event_type"] in ("submit_order", "cancel_order"):
                    action_count += 1
                    tape_sha.update(
                        _canonical(
                            {
                                k: row[k]
                                for k in (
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
                    if row["participant_id"] == ENTRANT:
                        key = cast(str, row["action_id"])
                        action = expected_actions.pop(key, None)
                        if action is None:
                            raise ValueError("extra or repeated durable entrant decision action")
                        _match_action(row, action)
                    elif OFFSET < cast(int, row["tick"]) <= OFFSET + MARKET_WINDOWS:
                        count = background_by_tick[cast(int, row["tick"])]
                        accepted = row["accepted"] is True
                        if row["event_type"] == "submit_order":
                            count["submitted"] += 1
                            count["accepted"] += int(accepted)
                        else:
                            count["cancelled"] += 1
                            count["cancelled_accepted"] += int(accepted)
                        count["rejected"] += int(not accepted)
                        count["fills_on_actions"] += len(cast(list[Any], row["trades"]))
                for t in cast(list[dict[str, Any]], row["trades"]):
                    trade = Trade(**t)
                    trade_count += 1
                    notional = trade.price_ticks * trade.quantity
                    if trade.buyer_id == ENTRANT:
                        actual_buys += notional
                        actual_fees += notional * manifest.fee_bps // 10000
                        positions[trade.instrument_id] += trade.quantity
                    if trade.seller_id == ENTRANT:
                        actual_sells += notional
                        actual_fees += notional * manifest.fee_bps // 10000
                        positions[trade.instrument_id] -= trade.quantity
                    yield trade

        run = manager.get_run(RUN_ID)
        valuation = cadence_valuation(
            run, tape(), refs, tape_provenance=f"fully sealed head {reader.head}:{head}"
        )
        if expected_actions:
            raise ValueError("recorded response action missing from durable ledger")
        for window, row in enumerate(windows, 1):
            _same(
                background_by_tick[OFFSET + window],
                row["background"],
                "per-window background action evidence differs",
            )
        account = run.account(ENTRANT)
        if (
            account.cash_minor
            != config.initial_participant_cash_minor - actual_buys + actual_sells - actual_fees
            or {k: v for k, v in account.positions.items() if v}
            != {k: v for k, v in positions.items() if v}
        ):
            raise ValueError("actual trade cash, fees or inventory reconciliation differs")
        if action_count != _integer(report["storage_profile"]["durable_submit_cancel_actions"]):
            raise ValueError("durable actions differ from old report")
    if cadence_artifact_commitment(root) != frozen:
        raise ValueError("intraday artifact evidence changed")
    return {
        "schema": SCHEMA,
        "scope": "logical-clock engineering evidence; not real-hour or ranking proof",
        "ranking_eligible": False,
        "real_time_qualified": False,
        "artifact_commitment": frozen,
        "legacy_721_period_diagnostic_not_official_research": legacy[1],
        "valuation": valuation,
        "actual_trade_cash_and_fees": {
            "buy_notional_minor": actual_buys,
            "sell_notional_minor": actual_sells,
            "actual_fees_paid_minor": actual_fees,
            "actual_settled_cash_minor": account.cash_minor,
            "positions": dict(positions),
            "independent_cash_and_inventory_reconciled": True,
        },
        "provenance": {
            "durable_action_count": action_count,
            "durable_trade_count": trade_count,
            "ordered_actions_and_trades_sha256": tape_sha.hexdigest(),
            "complete_sealed_head_sha256": head,
            "all_artifact_hashes_unchanged": True,
            "injected_clock_declared": True,
            "external_signature_verified": False,
            "operator_recorded_180_decision_responses": True,
            "public_release_and_quote_tape_replayed": True,
            "actual_wall_clock_certified": False,
            "sandbox_certified": False,
        },
    }
