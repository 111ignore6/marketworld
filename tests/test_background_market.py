"""Real finite background accounts in the existing V14 matching engine."""
from pathlib import Path

import pytest

from marketworld.market.accounting import AccountState
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.market.models import Side
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
from marketworld.scenarios.background_market import (
    background_intents,
    build_roster,
    execute_background_window,
)
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.v10_init import InitManifest, initialize_v10


def specs(count: int) -> tuple[InstrumentSpec, ...]:
    return tuple(InstrumentSpec(f"F{i:03}", f"Firm {i}", initial_price_ticks=1000)
                 for i in range(count))


@pytest.mark.parametrize(("firms", "count"), [(12, 50), (20, 100), (50, 500), (100, 1000)])
def test_real_roster_is_deterministic_and_finite(firms: int, count: int) -> None:
    instruments = specs(firms)
    roster = build_roster(instruments, count, 123)
    assert roster == build_roster(instruments, count, 123)
    assert roster != build_roster(instruments, count, 124)
    assert len(roster) == len({trader.participant_id for trader in roster}) == count
    assert {trader.symbol for trader in roster if trader.role == "maker"} == {
        item.instrument_id for item in instruments
    }
    assert all(trader.initial_cash_minor == 100_000_000 for trader in roster)
    assert all(trader.initial_quantity > 0 for trader in roster)


def test_halted_market_and_bounded_intents() -> None:
    spec = specs(1)[0]
    trader = build_roster((spec,), 1, 0)[0]
    public = MarketSnapshot(
        trader.symbol, "Firm", 0, None, None, 1000, 1000, 1000, 1000, 0, 0, None, True,
    )
    assert background_intents(trader, spec, public, 1000, 0, 1) == ()


@pytest.mark.parametrize(("group_traders", "maker_policy", "liquidity_profile"), [
    (1, "legacy", "legacy"), (16, "legacy", "legacy"),
    (16, "inventory-v1", "legacy"), (16, "inventory-v1", "notional-v1"),
])
def test_v14_background_orders_real_matching_and_independent_recovery(
    tmp_path: Path, group_traders: int, maker_policy: str, liquidity_profile: str,
) -> None:
    instruments = specs(12)
    roster = build_roster(instruments, 50, 7, liquidity_profile=liquidity_profile,
                          listed_shares={i.instrument_id: 100_000 for i in instruments})
    manifest = InitManifest.model_validate({
        "run_id": "market", "seed": 7, "duration_ticks": 4,
        "fee_bps": 5, "equity_sample_interval_ticks": 1,
        "instruments": [
            {"instrument_id": spec.instrument_id, "name": spec.name,
             "initial_price_ticks": 1000} for spec in instruments
        ],
        "participants": [item.participant().model_dump() for item in roster] + [
            {"participant_id": "entrant", "cash_minor": 100_000_000},
        ],
    })
    path = tmp_path / "world.sqlite3"
    initialized = initialize_v10(path, manifest, engine="v14-lab")
    tokens = initialized["participant_tokens"]
    assert isinstance(tokens, dict) and len(tokens) == 51
    reference = {spec.instrument_id: 1000 for spec in instruments}
    with open_hybrid_manager(
        path, checkpoint_layout=RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    ) as manager:
        principals = {t.participant_id: manager.authenticate("market", tokens[t.participant_id])
                      for t in roster}
        manager.advance_run("market", 1)
        first = execute_background_window(
            manager, "market", roster, principals, reference, 7, 1,
            group_traders=group_traders, maker_policy=maker_policy,
        )
        assert first.accepted >= len(instruments) * 2
        entrant = manager.authenticate("market", tokens["entrant"])
        # Some makers can be fully filled by background takers; never invent
        # liquidity. Pick a genuinely executable ask from the live market.
        quotes = [manager.get_run("market").snapshot(item.instrument_id) for item in instruments]
        quote = next(item for item in quotes if item.best_ask is not None)
        assert quote.best_ask is not None
        trade = manager.submit_order(
            entrant, "entry-buy", "entrant:entry-buy", quote.instrument_id,
            Side.BUY, quote.best_ask[0], 1,
        )
        assert trade.accepted and len(trade.trades) >= 1
        manager.advance_run("market", 2)
        second = execute_background_window(
            manager, "market", roster, principals, reference, 7, 2,
            group_traders=group_traders, maker_policy=maker_policy,
        )
        assert second.cancelled > 0 and second.cancelled_accepted == second.cancelled
        manager.advance_run("market", 4)
        head = manager.checkpoint_run("market")
    before = recover_hybrid(path)
    seal = seal_hybrid_hot(
        path, "market", through_sequence=head, codec="zstd-19", omit_chain_hashes=True,
        compact_hex_identifiers=True, reference_trade_order_ids=True,
    )
    assert seal["verified"]
    assert recover_hybrid(path) == before


def test_public_belief_changes_quotes_but_not_reference_or_value_role() -> None:
    spec = specs(1)[0]
    roster = build_roster((spec,), 5, 7)
    maker = roster[0]
    value = next(item for item in roster if item.role == "value")
    public = MarketSnapshot(
        maker.symbol, "Firm", 0, (980, 2), (1020, 2), 1000, 1000, 1000, 1000, 0, 0, None,
    )
    # The same public reference can lead to different real submitted limits in
    # a belief-driven market. A value trader does not use that signal.
    neutral = background_intents(maker, spec, public, 1000, 7, 1, sentiment_bps=0)
    positive = background_intents(maker, spec, public, 1000, 7, 1, sentiment_bps=2200)
    assert positive[0].price_ticks > neutral[0].price_ticks
    assert positive[1].price_ticks > neutral[1].price_ticks
    assert background_intents(value, spec, public, 1000, 7, 1, sentiment_bps=2200) == (
        background_intents(value, spec, public, 1000, 7, 1, sentiment_bps=0)
    )


def test_explicit_maker_depth_allocates_finite_inventory() -> None:
    baseline = build_roster(specs(12), 50, 7)
    deeper = build_roster(specs(12), 50, 7, maker_depth_multiplier=4)
    for old, new in zip(baseline, deeper, strict=True):
        assert old.participant_id == new.participant_id
        if old.role == "maker":
            assert new.initial_quantity == old.initial_quantity * 4
            assert new.lots == old.lots * 4
        else:
            assert new == old

def test_inventory_maker_limits_quotes_using_own_finite_capital() -> None:
    spec = InstrumentSpec("M", "Maker stock", initial_price_ticks=100, lot_size=10)
    maker = build_roster((spec,), 1, 5, maker_depth_multiplier=4)[0]
    snap = MarketSnapshot("M", "Maker stock", 0, (99, 100), (101, 100),
                          100, 100, 100, 100, 0, 0, None)
    account = AccountState(maker.participant_id, cash_minor=100_000_000,
                           positions={"M": maker.initial_quantity})
    neutral = background_intents(maker, spec, snap, 100, 42, 1,
                                 maker_policy="inventory-v1", account=account, fee_bps=5)
    assert {i.side for i in neutral} == {Side.BUY, Side.SELL}
    assert all(i.quantity % spec.lot_size == 0 for i in neutral)
    # Strong positive sentiment cannot make the maker an aggressive taker
    # through a known existing offer.
    positive = background_intents(maker, spec, snap, 1000, 42, 1, sentiment_bps=10_000,
                                  maker_policy="inventory-v1", account=account, fee_bps=5)
    assert all(i.price_ticks < snap.best_ask[0] if i.side is Side.BUY
               else i.price_ticks > snap.best_bid[0] for i in positive)
    # Depleted inventory does not magically create sell quotes; bids increase.
    empty = AccountState(maker.participant_id, cash_minor=100_000_000)
    scarce = background_intents(maker, spec, snap, 100, 42, 1,
                                maker_policy="inventory-v1", account=empty, fee_bps=5)
    assert [i.side for i in scarce] == [Side.BUY]
    assert scarce[0].quantity > neutral[0].quantity
    # Zero available cash and reserved shares prevent both sides.
    reserved = AccountState(maker.participant_id, cash_minor=1_000, reserved_cash_minor=1_000,
                            positions={"M": 100}, reserved_positions={"M": 100})
    assert background_intents(maker, spec, snap, 100, 42, 1,
                              maker_policy="inventory-v1", account=reserved, fee_bps=5) == ()
    # Exact fee rounding: cash covers one lot at 99 and fee floor(990*5/10000)=0.
    one_lot = AccountState(maker.participant_id, cash_minor=990,
                           positions={"M": maker.initial_quantity})
    items = background_intents(maker, spec, snap, 100, 42, 1,
                               maker_policy="inventory-v1", account=one_lot, fee_bps=5)
    buy = next(i for i in items if i.side is Side.BUY)
    assert buy.quantity == 10
    assert buy.price_ticks * buy.quantity <= one_lot.available_cash_minor
    # Overweight inventory steers/size quotes in opposite directions.
    excess = AccountState(maker.participant_id, cash_minor=100_000_000,
                          positions={"M": maker.initial_quantity * 2})
    items = background_intents(maker, spec, snap, 100, 42, 1,
                               maker_policy="inventory-v1", account=excess, fee_bps=5)
    assert items[0].quantity < neutral[0].quantity
    assert items[1].quantity > neutral[1].quantity


@pytest.mark.parametrize(("firms", "count"), [(12, 50), (20, 100), (50, 500), (100, 1000)])
def test_notional_roster_respects_finite_listed_float(firms: int, count: int) -> None:
    from collections import Counter

    instruments = tuple(InstrumentSpec(f"F{i:03}", f"Firm {i}", initial_price_ticks=100)
                        for i in range(firms))
    shares = {s.instrument_id: 100_000 for s in instruments}
    original = build_roster(instruments, count, 7)
    roster = build_roster(instruments, count, 7, liquidity_profile="notional-v1",
                          listed_shares=shares)
    totals = Counter()
    for previous, item in zip(original, roster, strict=True):
        assert previous.initial_cash_minor == item.initial_cash_minor
        assert previous.role == item.role
        totals[item.symbol] += item.initial_quantity
        if item.role == "maker":
            assert item.initial_quantity * 100 <= item.initial_cash_minor
            assert 2 * item.lots <= 2**31 - 1
            assert item.lots <= max(1, item.initial_quantity // 10)
        else:
            assert item == previous
    assert all(0 < total <= shares[symbol] * 8 // 10 for symbol, total in totals.items())


def test_notional_roster_rejects_undeclared_float_and_compounded_depth() -> None:
    with pytest.raises(ValueError, match="listed shares"):
        build_roster(specs(1), 1, 7, liquidity_profile="notional-v1")
    with pytest.raises(ValueError):
        build_roster(specs(1), 1, 7, liquidity_profile="notional-v1",
                     listed_shares={"F000": 100_000}, maker_depth_multiplier=4)
    with pytest.raises(ValueError, match="insufficient"):
        build_roster(specs(1), 5, 7, liquidity_profile="notional-v1",
                     listed_shares={"F000": 1})


def test_custom_legacy_genesis_rejects_oversubscribed_shares() -> None:
    instruments = specs(5)
    shares = {s.instrument_id: 100_000 for s in instruments}
    with pytest.raises(ValueError, match="exceeds declared listed shares"):
        build_roster(instruments, 1000, 42, maker_depth_multiplier=4, listed_shares=shares)
    assert len(build_roster(instruments, 1000, 42, listed_shares=shares)) == 1000
    assert len(build_roster(instruments, 1000, 42, liquidity_profile="notional-v1",
                            listed_shares=shares)) == 1000


def test_grouped_prefetch_and_private_batch_lookup_preserve_durable_economic_trial(
    tmp_path: Path, monkeypatch,
) -> None:
    from contextlib import closing

    from marketworld.participants.service import OpenOrderNotFoundError, RunManager
    from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
    from marketworld.scenarios.economic_world import WorldConfig
    from marketworld.storage.hybrid_recovery import _HybridReadStore
    from marketworld.storage.hybrid_writer import _HybridWriteStore

    def legacy_lookup(manager, run_id, candidates):
        found = []
        for principal, order_id in candidates:
            try:
                manager.own_order(principal, order_id)
            except OpenOrderNotFoundError:
                continue
            found.append((principal, order_id))
        return tuple(found)

    cfg = WorldConfig(42, "supply_crisis", firms=5, background_traders=10)
    kwargs = {"background_group_traders": 16, "maker_policy": "inventory-v1"}
    candidate = run_economic_trial(cfg, tmp_path / "candidate", cash_baseline, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(_HybridWriteStore, "prefetch_absent_actions", lambda *_: None)
        patch.setattr(RunManager, "_own_live_order_pairs", legacy_lookup)
        legacy = run_economic_trial(cfg, tmp_path / "legacy", cash_baseline, **kwargs)
    for key in ("state_fingerprint", "independent_metrics", "terminal_liquidation",
                "public_projection_sha256", "background_submitted", "background_accepted",
                "background_cancelled", "background_cancelled_accepted",
                "background_rejected", "background_fills_on_actions"):
        assert candidate[key] == legacy[key]
    assert candidate["recovery_verified"] and legacy["recovery_verified"]

    def actions(root):
        with closing(_HybridReadStore(root / "market.sqlite3")) as store:
            return [
                {k: row[k] for k in (
                    "event_type", "sequence", "tick", "participant_id", "action_id",
                    "payload", "accepted", "response", "trades",
                )}
                for row in store.iter_timeline("economic-trial", include_trades=True)
                if row["event_type"] in ("submit_order", "cancel_order")
            ]

    assert actions(tmp_path / "candidate") == actions(tmp_path / "legacy")


def test_large_background_transactions_need_explicit_opt_in() -> None:
    # Validation is before accessing manager, so no exchange is needed.
    for group, experimental in ((128, False), (256, False), (257, True), (True, True)):
        with pytest.raises(ValueError, match="batch size"):
            execute_background_window(
                None, "run", (), {}, {}, 42, 1, group_traders=group,
                experimental_large_groups=experimental,
            )


def test_large_background_transaction_failure_rolls_back_entire_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import closing, contextmanager

    from marketworld.participants.service import RunManager
    from marketworld.runs.state_stream import stream_state_fingerprint
    from marketworld.storage.hybrid_recovery import _HybridReadStore
    from marketworld.storage.hybrid_writer import _HybridWriteStore

    instruments = specs(10)
    roster = build_roster(instruments, 1000, 42)
    path = tmp_path / "group-rollback.sqlite3"
    manifest = InitManifest.model_validate({
        "run_id": "market", "seed": 42, "duration_ticks": 4, "fee_bps": 5,
        "equity_sample_interval_ticks": 1,
        "instruments": [
            {"instrument_id": spec.instrument_id, "name": spec.name,
             "initial_price_ticks": 1000} for spec in instruments
        ],
        "participants": [item.participant().model_dump() for item in roster],
    })
    initialized = initialize_v10(path, manifest, engine="v14-lab")
    tokens = initialized["participant_tokens"]
    reference = {spec.instrument_id: 1000 for spec in instruments}
    prior = {}
    flushed_sizes = []
    attempted_size = 0

    class InjectedFailure(RuntimeError):
        pass

    with open_hybrid_manager(
        path, checkpoint_layout=RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    ) as manager:
        store = manager._store
        assert isinstance(store, _HybridWriteStore)
        assert store._connection.execute("PRAGMA synchronous").fetchone()[0] == 2
        principals = {t.participant_id: manager.authenticate("market", tokens[t.participant_id])
                      for t in roster}
        manager.advance_run("market", 1)
        original_group = store.action_group
        original_flush = store._flush_group_actions

        @contextmanager
        def record_previous_commit():
            prior["head"] = tuple(store._connection.execute(
                "SELECT head_sequence,head_hash FROM runs WHERE run_id='market'",
            ).fetchone())
            prior["state"] = stream_state_fingerprint(manager.get_run("market"))
            prior["actions"] = store._connection.execute(
                "SELECT COUNT(*) FROM timeline WHERE event_type IN ('submit_order','cancel_order')",
            ).fetchone()[0]
            with original_group():
                yield

        def fail_large_flush():
            nonlocal attempted_size
            attempted_size = len(store._group_timeline_rows)
            original_flush()
            flushed_sizes.append(attempted_size)
            if attempted_size > 128 and len(flushed_sizes) > 1:
                # SQLite has staged actual timeline and trade rows, but no
                # durable commit occurred. The complete transaction must roll back.
                raise InjectedFailure

        monkeypatch.setattr(store, "action_group", record_previous_commit)
        monkeypatch.setattr(store, "_flush_group_actions", fail_large_flush)
        with pytest.raises(InjectedFailure):
            execute_background_window(
                manager, "market", roster, principals, reference, 42, 1,
                group_traders=256, experimental_large_groups=True,
                maker_policy="inventory-v1",
            )
        # The speculative manager must not be reused after an aborted group.
    assert 128 < attempted_size <= 256
    assert len(flushed_sizes) >= 2  # Earlier maker transaction was actually committed.
    assert prior["actions"] > 0
    with closing(_HybridReadStore(path)) as recovered:
        assert recovered.verify_hash_chain("market")
        assert tuple(recovered._connection.execute(
            "SELECT head_sequence,head_hash FROM runs WHERE run_id='market'",
        ).fetchone()) == prior["head"]
        assert recovered._connection.execute(
            "SELECT COUNT(*) FROM timeline WHERE event_type IN ('submit_order','cancel_order')",
        ).fetchone()[0] == prior["actions"]
        assert stream_state_fingerprint(RunManager(recovered).get_run("market")) == prior["state"]
