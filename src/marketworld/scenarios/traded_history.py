"""Optional predecessor exchange with actual matched daily OHLCV.

This is a separately initialized historical session, NOT a continuous exchange
or a participant backtest. Only daily public economic views enter its orders.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from typing import Any, Literal

from marketworld.market.instruments import InstrumentSpec
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import (
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    CheckpointSizeBudgetError,
)
from marketworld.runs.experiment import RunStatus
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market import (
    DEFAULT_BACKGROUND_ROLE_ALLOCATION,
    DEFAULT_MAKER_QUOTE_ANCHOR,
    DEFAULT_WILLINGNESS_POLICY,
    BackgroundRoleAllocationPolicy,
    LiquidityProfile,
    MakerPolicy,
    MakerQuoteAnchorPolicy,
    WillingnessPolicy,
    build_roster,
    execute_background_window,
)
from marketworld.scenarios.economic_world import PublicWindow
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.terminal_compaction import compact_completed_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10

HISTORY_RUN = "economic-prehistory"
HistoryMode = Literal["reference", "traded-v1", "continuous-v1"]


def audit_history(
    db: Path, manifest: InitManifest, days: Sequence[int],
) -> tuple[list[dict[str, Any]], str, int]:
    """Reconstruct bars solely from verified durable trade records in order."""
    if list(days) != list(range(-len(days), 0)):
        raise ValueError("history days must be contiguous and strictly negative")
    symbols = [item.instrument_id for item in manifest.instruments]
    bars: list[dict[str, Any]] = [
        {"day": day, "symbol": symbol, "open_ticks": None, "high_ticks": None,
         "low_ticks": None, "close_ticks": None, "volume": 0, "trade_count": 0}
        for day in days for symbol in symbols
    ]
    lookup = {(bar["day"], bar["symbol"]): bar for bar in bars}
    actions = 0
    with closing(_HybridReadStore(db)) as store:
        if store._connection.execute("PRAGMA user_version").fetchone()[0] != 14:
            raise ValueError("prehistory must use V14")
        run = RunManager(store).get_run(HISTORY_RUN)
        participants = {p.participant_id for p in manifest.participants}
        if (
            run.status is not RunStatus.COMPLETED
            or run._participant_ids != participants
            or run.config.seed != manifest.seed
            or run.config.duration_ticks != len(days) + 1
            or run.config.instruments != tuple(InstrumentSpec(**item.model_dump())
                                                for item in manifest.instruments)
            or run.config.fee_bps != manifest.fee_bps
            or len(store.list_runs()) != 1
        ):
            raise ValueError("invalid prehistory genesis or incomplete recovery")
        by_id = {row["participant_id"]: row for row in store.participants_for_run(HISTORY_RUN)}
        for participant in manifest.participants:
            row = by_id[participant.participant_id]
            if (row["initial_cash_minor"], row["initial_positions"]) != (
                participant.cash_minor, participant.positions,
            ):
                raise ValueError("prehistory opening assets differ")
        for record in store.iter_timeline(HISTORY_RUN, include_trades=True):
            if record["event_type"] not in ("submit_order", "cancel_order"):
                continue
            actions += 1
            tick = record["tick"]
            if (type(tick) is not int or not 1 <= tick <= len(days)
                or record["participant_id"] not in participants):
                raise ValueError("unexpected prehistory action")
            trades = record["trades"]
            if not isinstance(trades, (list, tuple)):
                raise ValueError("missing durable trade records")
            for trade in trades:
                if (not record["accepted"] or trade["buyer_id"] not in participants
                    or trade["seller_id"] not in participants
                    or trade["buyer_id"] == trade["seller_id"]):
                    raise ValueError("invalid prehistory counterparties")
                bar = lookup[(days[tick - 1], trade["instrument_id"])]
                price, quantity = trade["price_ticks"], trade["quantity"]
                if price <= 0 or quantity <= 0:
                    raise ValueError("invalid prehistory execution")
                if bar["open_ticks"] is None:
                    bar["open_ticks"] = bar["high_ticks"] = bar["low_ticks"] = price
                else:
                    bar["high_ticks"] = max(bar["high_ticks"], price)
                    bar["low_ticks"] = min(bar["low_ticks"], price)
                bar["close_ticks"] = price
                bar["volume"] += quantity
                bar["trade_count"] += 1
        return bars, stream_state_fingerprint(run), actions


def build_traded_history(
    root: Path, history: Sequence[PublicWindow], *, seed: int, background_traders: int,
    fee_bps: int, maker_depth_multiplier: int, maker_policy: MakerPolicy,
    group_traders: int, codec: Literal["zstd-3", "zstd-5", "zstd-9", "zstd-19"],
    check_budget: Callable[[], None], compact: bool,
    liquidity_profile: LiquidityProfile = "legacy",
    listed_shares: Mapping[str, int],
    on_committed_session: Callable[[int], None] | None = None,
    maker_quote_anchor_policy: MakerQuoteAnchorPolicy = DEFAULT_MAKER_QUOTE_ANCHOR,
    willingness_policy: WillingnessPolicy = DEFAULT_WILLINGNESS_POLICY,
    background_role_allocation_policy: BackgroundRoleAllocationPolicy = (
        DEFAULT_BACKGROUND_ROLE_ALLOCATION
    ),
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    days = [view.day for view in history]
    if days != list(range(-120, 0)) or any(view.window != 0 for view in history):
        raise ValueError("expected 120 negative-day public snapshots")
    started = perf_counter()
    db = root / "prehistory.sqlite3"
    history_seed = SeededRandomStreams(seed).stream("prehistory-exchange-v1").getrandbits(128)
    specs = tuple(InstrumentSpec(symbol, symbol, initial_price_ticks=mark)
                  for symbol, mark in history[0].reference_ticks)
    roster = build_roster(specs, background_traders, history_seed,
                          maker_depth_multiplier=maker_depth_multiplier,
                          liquidity_profile=liquidity_profile, listed_shares=listed_shares,
                          background_role_allocation_policy=background_role_allocation_policy)
    manifest = InitManifest.model_validate({
        "run_id": HISTORY_RUN, "seed": history_seed, "duration_ticks": len(days) + 1,
        "fee_bps": fee_bps, "equity_sample_interval_ticks": len(days) + 1,
        "instruments": [asdict(spec) for spec in specs],
        "participants": [item.participant().model_dump() for item in roster],
    })
    with (root / "prehistory-manifest.json").open("x", encoding="utf-8") as stream:
        stream.write(manifest.model_dump_json(indent=2))
    initialized = initialize_v10(db, manifest, engine="v14-lab", codec=codec)
    tokens = initialized["participant_tokens"]
    assert isinstance(tokens, dict)
    fills = actions = 0
    with open_hybrid_manager(
        db, checkpoint_layout=RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    ) as manager:
        principals = {t.participant_id: manager.authenticate(HISTORY_RUN, tokens[t.participant_id])
                      for t in roster}
        for number, public in enumerate(history, 1):
            check_budget()
            manager.advance_run(HISTORY_RUN, number)
            result = execute_background_window(
                manager, HISTORY_RUN, roster, principals, dict(public.reference_ticks),
                history_seed, number, group_traders=group_traders, maker_policy=maker_policy,
                maker_quote_anchor_policy=maker_quote_anchor_policy,
                willingness_policy=willingness_policy,
            )
            fills += result.fills_on_actions
            actions += result.submitted + result.cancelled
            if (on_committed_session is not None and manager._store is not None
                    and not manager._store._connection.in_transaction):
                on_committed_session(number)
        manager.advance_run(HISTORY_RUN, manifest.duration_ticks)
        fingerprint = stream_state_fingerprint(manager.get_run(HISTORY_RUN))
        try:
            manager.checkpoint_run(HISTORY_RUN)
        except CheckpointSizeBudgetError:
            pass
        assert manager._store is not None
        head = manager._store.timeline_head_sequence(HISTORY_RUN)
    check_budget()
    if seal_hybrid_hot(db, HISTORY_RUN, through_sequence=head, codec=codec,
                       omit_chain_hashes=True, compact_hex_identifiers=True,
                       reference_trade_order_ids=True).get("verified") is not True:
        raise RuntimeError("prehistory sealing failed")
    if compact:
        compact_completed_hybrid(db, HISTORY_RUN, expected_head=head, check_budget=check_budget)
    bars, recovered, observed_actions = audit_history(db, manifest, days)
    if recovered != fingerprint or observed_actions != actions or sum(
        bar["trade_count"] for bar in bars
    ) != fills:
        raise RuntimeError("live prehistory differs from durable recovery")
    check_budget()
    return bars, {
        "mode": "traded-v1", "liquidity_profile": liquidity_profile,
        "maker_quote_anchor_policy": maker_quote_anchor_policy,
        "willingness_policy": willingness_policy,
        "background_role_allocation_policy": background_role_allocation_policy,
        "continuous_with_formal_exchange": False,
        "sessions_per_day": 1, "history_days": len(days),
        "missing_bars_are_null": True,
        "formal_genesis_basis": "day-0 public reference valuation; fresh exchange and accounts",
        "volume_unit": "shares", "state_fingerprint": recovered, "recovery_verified": True,
        "trade_count": fills, "actions": actions,
        "bars_without_trades": sum(bar["trade_count"] == 0 for bar in bars),
        "database_bytes": db.stat().st_size, "wall_seconds": perf_counter() - started,
    }
