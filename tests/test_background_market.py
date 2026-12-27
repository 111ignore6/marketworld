"""Real finite background accounts in the existing V14 matching engine."""
from pathlib import Path

import pytest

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


@pytest.mark.parametrize("group_traders", [1, 16])
def test_v14_background_orders_real_matching_and_independent_recovery(
    tmp_path: Path, group_traders: int,
) -> None:
    instruments = specs(12)
    roster = build_roster(instruments, 50, 7)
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
            group_traders=group_traders,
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
            group_traders=group_traders,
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
