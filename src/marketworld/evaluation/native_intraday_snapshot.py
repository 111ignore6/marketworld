"""Independent native paced replay; separate from injected source evidence.

Shares the exact durable/tape/valuation primitives with the source adapter,
but admits only native plan evidence and verifies operator clock samples. An
authenticated native operator run is required for qualification; local fixture
tests do not establish an hour of actual execution.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Mapping
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import Any, Final, cast

from marketworld.evaluation.research_scoring import PublishedReference
from marketworld.market.models import Trade
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
from marketworld.scenarios.continuous_history import verify_continuous_history
from marketworld.scenarios.economic_world import EconomicWorld, generate_world
from marketworld.scenarios.intraday_audit import MAX_TAPE_ROW, audit_market_tape
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.v10_init import InitManifest

SCHEMA: Final = "marketworld-unified-paced-native-independent-snapshot-v1"
FILES: Final = {
    "market.sqlite3",
    "world-config.json",
    "market-manifest.json",
    "public-window-evidence.jsonl",
    "public-market-tape.jsonl",
    "public-traded-history.json",
    "private-operator-decision-exchanges.jsonl",
    "private-paced-edition.json",
    "native-decision-clock.jsonl",
}


def native_paced_snapshot_commitment(root: Path) -> dict[str, str]:
    """Freeze source evidence before report writing; external admission adds the report hash."""
    from marketworld.evaluation.intraday_research_scoring import _hash
    from marketworld.evaluation.research_durable import _file

    if not root.is_dir() or root.is_symlink():
        raise ValueError("regular research evidence directory required")
    for name in (
        "report.json",
        "failure.json",
        "market.sqlite3-wal",
        "market.sqlite3-shm",
        "market.sqlite3-journal",
        "private-network-ledger.jsonl",
        "private-research-joint.json",
        "private-research-schedule.json",
        "private-unified-edition.json",
        "private-engineering-clock-provenance.json",
    ):
        p = root / name
        if p.exists() or p.is_symlink():
            raise ValueError("official, failed, unsealed or alternate-profile evidence forbidden")
    return {
        name: _hash(_file(root, name), 1024**3 if name == "market.sqlite3" else 256 * 1024**2)
        for name in sorted(FILES)
    }


def _audit_native_clock_rows(
    windows: list[dict[str, Any]], decisions: list[dict[str, Any]],
    rows: list[dict[str, Any]], schedule: Mapping[str, Any],
) -> dict[str, int]:
    """Cross-check monotonic samples against the complete published schedule."""
    from marketworld.evaluation.intraday_research_scoring import _integer, _keys, _number

    if len(windows) != 720 or len(decisions) != 180 or len(rows) != 180:
        raise ValueError("native decision clock coverage incomplete")
    ns = 1_000_000_000
    budget = 2 * ns
    max_lag = max_duration = max_process_duration = 0
    for w, window in enumerate(windows, 1):
        paced = window["paced_window"]
        start = round(_number(paced["observed_start_seconds"]) * ns)
        completed = round(_number(paced["observed_actions_completed_seconds"]) * ns)
        scheduled = (w - 1) * 5 * ns
        deadline = w * 5 * ns
        if not scheduled <= start <= scheduled + 50_000_000 or not start <= completed <= deadline:
            raise ValueError("native window clock deadline differs")
        max_lag = max(max_lag, start - scheduled)
        if (w - 1) % 4:
            continue
        i = (w - 1) // 4
        item = _keys(rows[i], {
            "round", "market_window", "logical_tick", "scheduled_start_ns", "deadline_ns",
            "admitted_ns", "response_ns", "process_started_ns", "process_response_ns", "budget_ns",
        })
        expected = {"round": i + 1, "market_window": w, "logical_tick": 120 + w,
                    "scheduled_start_ns": scheduled, "deadline_ns": deadline, "budget_ns": budget}
        if any(_integer(item.get(k)) != v for k, v in expected.items()):
            raise ValueError("native decision clock coordinates or budget differ")
        admitted = _integer(item["admitted_ns"])
        response = _integer(item["response_ns"])
        duration = response - admitted
        if not start <= admitted <= deadline - budget or not admitted <= response <= completed \
                or duration > budget:
            raise ValueError("native decision admission, response or budget missed")
        process_started = _integer(item["process_started_ns"])
        process_response = _integer(item["process_response_ns"])
        if not admitted <= process_started <= process_response <= response:
            raise ValueError("native process interval not enclosed by actual monotonic bracket")
        # Same-clock nested evidence, exact integer elapsed conversion (no tolerance).
        transport = _number(decisions[i]["transport_elapsed_seconds"])
        wall = _number(window["decision_wall_seconds"])
        if transport != wall or transport != (process_response - process_started) / ns:
            raise ValueError("native process duration differs from exact nested monotonic samples")
        max_duration = max(max_duration, duration)
        max_process_duration = max(max_process_duration, process_response - process_started)
    if round(_number(schedule["max_start_lag_seconds"]) * ns) != max_lag:
        raise ValueError("native actual start lag summary differs")
    return {"windows": 720, "decisions": 180, "maximum_observed_start_lag_ns": max_lag,
            "maximum_observed_response_duration_ns": max_duration,
            "maximum_observed_process_duration_ns": max_process_duration}


def audit_native_paced_market_snapshot(
    root: Path,
    world: EconomicWorld,
    expected_manifest: InitManifest,
    report: Mapping[str, Any],
) -> dict[str, Any]:
    """Verify 720/180 actual native operator evidence and dual-grid valuation.

    Draft has no diagnostic fields and is not qualified; final binds all fields.
    Independent replay is not a cryptographic clock attestation or sandbox proof.
    Caller must authenticate the actual native operator source and artifact bytes.
    """
    # Lazy imports avoid economic_trial importing its own valuation dependency
    # before the runner module and separately versioned plan are initialized.
    from marketworld.evaluation.intraday_research_scoring import (
        COUNTS,
        DECISION_SECONDS,
        DECISIONS,
        MARKET_SECONDS,
        MARKET_WINDOWS,
        OFFSET,
        STRIDE,
        TRANSCRIPT,
        _check_exchange_rows,
        _integer,
        _match_action,
        _number,
        _rows,
        _same,
        _sha,
        cadence_valuation,
    )
    from marketworld.evaluation.research_durable import _file, _read
    from marketworld.scenarios.economic_trial import (
        RUN_ID,
        _audit_recovered_economic,
        _canonical,
        _init_manifest,
    )
    from marketworld.scenarios.native_paced_research_contract import (
        CLOCK_MODE,
        PROFILE,
        REPORT_SCHEMA,
        VERSION,
        NativePacedResearchPlan,
        native_paced_manifest,
        require_native_host,
        validate_exact_native_plan,
        validate_native_timing,
    )

    require_native_host()
    if type(world) is not EconomicWorld:
        raise ValueError("initial paced source supports exact V1 world only")
    config = world.config
    plan = NativePacedResearchPlan(config.seed)
    validate_exact_native_plan(plan)
    if asdict(config) != plan.config() or generate_world(config) != world:
        raise ValueError("actual canonical normal V1 world regeneration differs")
    options = plan.options()
    manifest = _init_manifest(
        world,
        options["maker_depth_multiplier"],
        options["liquidity_profile"],
        options["history_mode"],
        background_role_allocation_policy=options["background_role_allocation_policy"],
    )
    if (
        expected_manifest != manifest
        or InitManifest.model_validate(_read(root, "market-manifest.json")) != manifest
    ):
        raise ValueError("independent paced genesis differs")
    final = report.get("real_time_qualified") is True
    validate_native_timing(report, final=final)
    identity = {
        "status": "research-completed",
        "research_only": True,
        "score_eligible": False,
        "ranking_eligible": False,
        "real_time_qualified": final,
        "paced_research_version": VERSION,
        "paced_research_profile": PROFILE,
        "paced_research_report_schema": REPORT_SCHEMA,
        "paced_edition_plan": plan.identity(),
        "paced_edition_plan_sha256": plan.commitment,
        "world_model": "economic-world-v1",
        "scenario": "normal",
        "companies": 20,
        "background_traders": 100,
        "storage_engine": "v14-lab",
        "history_mode": "continuous-v1",
        "market_windows": MARKET_WINDOWS,
        "decision_windows": DECISIONS,
        "formal_tick_offset": OFFSET,
        "trade_days": 30,
        "paced": True,
        "recovery_verified": True,
        "maker_policy": options["maker_policy"],
        "liquidity_profile": options["liquidity_profile"],
        "maker_depth_multiplier": options["maker_depth_multiplier"],
        "background_group_traders": options["background_group_traders"],
        "background_role_allocation_policy": options["background_role_allocation_policy"],
        "maker_quote_anchor_policy": options["maker_quote_anchor_policy"],
        "willingness_policy": options["willingness_policy"],
        "range_codec": options["range_codec"],
        "background_uses_public_sentiment": True,
    }
    for key, value in identity.items():
        item = report.get(key)
        if type(item) is not type(value) or item != value:
            raise ValueError("paced research identity differs: " + key)
    if {
        "independent_metrics",
        "terminal_liquidation",
        "official_score",
        "research_metrics",
        "research_edition_plan",
        "network_accounting",
        "research_schedule_version",
        "service_cost_research",
    } & report.keys():
        raise ValueError("official, six-window or alternate profile report fields prohibited")
    frozen = native_paced_snapshot_commitment(root)
    _same(asdict(config), _read(root, "world-config.json"), "paced retained config differs")
    projection = _sha(
        {
            "history": [asdict(v) for v in world.history],
            "trading": [asdict(v) for v in world.trading],
        }
    )
    if report.get("public_projection_sha256") != projection:
        raise ValueError("paced regenerated public projection differs")
    edition = native_paced_manifest(plan, manifest.model_dump(mode="json"), projection)
    _same(
        edition,
        _read(root, "private-paced-edition.json"),
        "independently regenerated paced edition differs",
    )
    _same(edition, report.get("paced_edition_manifest"), "reported paced edition differs")
    clock = report.get("research_clock_provenance")
    if not isinstance(clock, Mapping) or (
        clock.get("clock_mode") != CLOCK_MODE
        or clock.get("external_transport") != "operator-recorded-process"
        or clock.get("transcript_sha256") != frozen[TRANSCRIPT]
        or _integer(clock.get("market_windows")) != MARKET_WINDOWS
        or _integer(clock.get("decision_windows")) != DECISIONS
        or _number(clock.get("nominal_formal_seconds")) != 3600
        or _number(clock.get("actual_wall_elapsed_seconds")) <= 0
        or clock.get("real_time_qualified") is not final
        or clock.get("decision_clock_sha256") != frozen["native-decision-clock.jsonl"]
        or clock.get("ranking_eligible") is not False
    ):
        raise ValueError("missing native paced clock/transport provenance")
    timing = report.get("timing")
    if not isinstance(timing, Mapping) or (
        timing.get("mode") != "paced-intraday"
        or timing.get("transport") != "process"
        or timing.get("external_decision_enforced") is not True
        or _integer(timing.get("decision_stride")) != STRIDE
        or _number(timing.get("market_window_period_seconds")) != MARKET_SECONDS
        or _number(timing.get("decision_period_seconds")) != DECISION_SECONDS
        or _number(timing.get("decision_budget_seconds")) != 2
    ):
        raise ValueError("unsupported paced transport or inference budget")
    schedule = timing.get("schedule")
    if not isinstance(schedule, Mapping) or (
        _integer(schedule.get("completed_windows")) != MARKET_WINDOWS
        or _integer(schedule.get("scheduled_windows")) != MARKET_WINDOWS
        or schedule.get("schedule_finished") is not True
        or schedule.get("active_window") is not None
        or _number(schedule.get("nominal_formal_seconds")) != 3600
        or _number(schedule.get("period_seconds")) != MARKET_SECONDS
        or not 3600 <= _number(schedule.get("observed_formal_seconds")) <= 3600.05
    ):
        raise ValueError("incomplete native schedule")
    windows = _rows(_file(root, "public-window-evidence.jsonl"), MARKET_WINDOWS, 65536)
    quotes = _rows(_file(root, "public-market-tape.jsonl"), MARKET_WINDOWS, MAX_TAPE_ROW)
    decisions = _rows(_file(root, TRANSCRIPT), DECISIONS, 65536)
    clock_rows = _rows(_file(root, "native-decision-clock.jsonl"), DECISIONS, 65536)
    clock_summary = _audit_native_clock_rows(windows, decisions, clock_rows, schedule)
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
        if report.get("state_fingerprint") != legacy[0]:
            raise ValueError("independently replayed paced state differs")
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
            raise ValueError("durable actions differ from research report")

    if native_paced_snapshot_commitment(root) != frozen:
        raise ValueError("paced research evidence changed during independent evaluation")
    provenance = {
        "durable_action_count": action_count,
        "durable_trade_count": trade_count,
        "ordered_actions_and_trades_sha256": tape_sha.hexdigest(),
        "complete_sealed_head_sha256": head,
        "all_artifact_hashes_unchanged": True,
        "source_artifact_commitment": frozen,
        "injected_clock_declared": False,
        "operator_native_clock_evidence": clock_summary,
        "external_signature_verified": False,
        "operator_recorded_180_decision_responses": True,
        "public_release_and_quote_tape_replayed": True,
        "actual_wall_clock_certified": True,
        "native_host_attested_by_operator": True,
        "sandbox_certified": False,
    }
    diagnostics = {
        "research_decision_close_metrics": valuation["decision_close_mark_curve"],
        "research_decision_close_error": valuation["decision_close_mark_error"],
        "research_market_time_metrics": valuation["market_time_mark_curve"],
        "research_market_time_error": valuation["market_time_mark_error"],
        "research_terminal_liquidation": valuation["terminal_execution"],
        "research_formal_cadence": valuation["formal_cadence"],
        "research_paced_audit_provenance": provenance,
    }
    # Draft writer legitimately supplies none. A final research report must
    # supply every computed field and match the independent replay exactly.
    present = set(diagnostics) & report.keys()
    if (final and present != set(diagnostics)) or (not final and present):
        raise ValueError("incomplete final paced diagnostics")
    for key in present:
        _same(report[key], diagnostics[key], "paced reported research diagnostic differs: " + key)
    return {
        "schema": SCHEMA,
        "scope": "native operator-recorded pacing qualification; no rank or sandbox proof",
        "ranking_eligible": False,
        "score_eligible": False,
        "real_time_qualified": True,
        "legacy_marked_curve_diagnostic": legacy[1],
        "valuation": valuation,
        "actual_trade_cash_and_fees": {
            "buy_notional_minor": actual_buys,
            "sell_notional_minor": actual_sells,
            "actual_fees_paid_minor": actual_fees,
            "actual_settled_cash_minor": account.cash_minor,
            "positions": dict(positions),
            "independent_cash_and_inventory_reconciled": True,
        },
        "provenance": provenance,
    }
