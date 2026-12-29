"""Pure source falsification fixtures. These tests never open a market or DB."""
from __future__ import annotations

import hashlib
import json
import unittest
from dataclasses import asdict, replace

from marketworld.market.accounting import AccountState
from marketworld.market.fee_policy import unit_lot_buy_reserve
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.market.models import Side
from marketworld.scenarios import background_market_carry_actor_research as actor
from marketworld.scenarios.economic_world import Disclosure, PublicWindow
from marketworld.scenarios.endogenous_policy import (
    ALLOCATION, EndogenousPolicy, actor_preference, observed_anchor,
)

SPEC = InstrumentSpec("F01", "fixture", initial_price_ticks=3500)
SHARES = {"F01": 1000}
FIXTURE_SEED = 0  # fixed unit-test literal, not a public research seed


def snapshot(*, last: int | None = 999999, tick: int | None = None,
             bid: int | None = None, ask: int | None = None,
             halted: bool = False) -> MarketSnapshot:
    return MarketSnapshot(
        "F01", "fixture", 0, (bid, 10) if bid is not None else None,
        (ask, 10) if ask is not None else None, last, 3500, last, last,
        0, 0, tick, halted,
    )


def row(day: int, report: Disclosure | None = None, *, mark: int = 3500) -> PublicWindow:
    return PublicWindow(day, 0, 10000, (report,) if report is not None else (), (),
                        (("F01", mark),), (("composite", mark),))


def report(day: int, *, equity: int = 3_500_000, income: int = 0,
           mark: int = 3500) -> Disclosure:
    return Disclosure("F01", day - 2, day, equity, income, 100_000, mark)


def actor_row(role: actor.Role, pid: str | None = None) -> actor.BackgroundTrader:
    return actor.BackgroundTrader(pid or f"bg-{role}", "F01", role, 4, 100_000, 10)


def inputs(policy: EndogenousPolicy, trader: actor.BackgroundTrader,
           snap: MarketSnapshot, logical: int, *, cash: int = 100_000,
           inventory: int = 10, reserved: int = 0) -> tuple[actor.Intent, ...]:
    account = AccountState(trader.participant_id, cash, {"F01": inventory}, reserved)
    return policy.intentions(trader, SPEC, snap, FIXTURE_SEED, logical, account, 5, 0, None)


def advance(policy: EndogenousPolicy, public: PublicWindow,
            snap: MarketSnapshot) -> None:
    policy.advance_public(public)
    policy.start_market_window({"F01": SPEC}, {"F01": snap}, public.day + 121)


class TestEndogenousPublicValueSource(unittest.TestCase):
    def test_no_public_reference_or_unreleased_report_leak_all_roles(self) -> None:
        a, b = EndogenousPolicy(SHARES), EndogenousPolicy(SHARES)
        book = snapshot(last=3500, tick=1, bid=3490, ask=3510)
        advance(a, row(-120, mark=100), book)
        advance(b, row(-120, mark=900000), book)
        advance(a, row(-119, mark=200), book)
        advance(b, row(-119, mark=800000), book)
        # Same released accounting, different normative analyst marks, plus
        # distinct future rows held outside the policy. The future rows must not
        # be fed until their publication coordinate.
        future_a = report(-117, equity=1_000_000, mark=700)
        future_b = report(-117, equity=8_000_000, mark=9000)
        advance(a, row(-118, report(-118, mark=10), mark=10), book)
        advance(b, row(-118, report(-118, mark=100000), mark=100000), book)
        for role in actor.ROLES:
            trader = actor_row(role)
            self.assertEqual(inputs(a, trader, book, 3), inputs(b, trader, book, 3))
            self.assertEqual(a.reserve_scale(trader, SPEC, book, FIXTURE_SEED, 3),
                             b.reserve_scale(trader, SPEC, book, FIXTURE_SEED, 3))
        self.assertEqual(a.audit_record(), b.audit_record())
        # Positive control: the report becomes available, and a value actor
        # reacts differently to unchanged paid-price opportunity. Maker intent
        # remains identical when its observable book and own account are fixed.
        advance(a, row(-117, future_a), book)
        advance(b, row(-117, future_b), book)
        value = actor_row("value")
        self.assertEqual(inputs(a, value, book, 4)[0].side, Side.SELL)
        self.assertEqual(inputs(b, value, book, 4)[0].side, Side.BUY)
        maker = actor_row("maker")
        self.assertEqual(inputs(a, maker, book, 4), inputs(b, maker, book, 4))
        self.assertNotEqual(a.report_digest, b.report_digest)

    def test_report_chronology_bounded_and_transactional(self) -> None:
        p = EndogenousPolicy(SHARES, reports_only=True)
        p.advance_public(row(-120))
        before = p.audit_record()
        with self.assertRaises(ValueError):
            p.advance_public(row(-119, report(-118)))
        self.assertEqual(p.audit_record(), before)
        invalid_duplicate = replace(row(-119), disclosures=(report(-119), report(-119)))
        with self.assertRaises(ValueError):
            p.advance_public(invalid_duplicate)
        self.assertEqual(p.audit_record(), before)
        with self.assertRaises(ValueError):
            p.advance_public(row(-118))
        self.assertEqual(p.audit_record(), before)
        p.advance_public(row(-119))
        for day in range(-118, -91):
            p.advance_public(row(day, report(day)))
        self.assertEqual(p.audit_record()["report_counts"], {"F01": 20})
        with self.assertRaises(ValueError):
            p.advance_public(row(-91, replace(report(-91), effective_day=-94)))
        live = EndogenousPolicy(SHARES)
        live.advance_public(row(-120))
        with self.assertRaises(ValueError):
            live.advance_public(row(-119))
        with self.assertRaises(ValueError):
            p.start_market_window({"F01": SPEC}, {"F01": snapshot()}, 30)
        self.assertNotEqual(EndogenousPolicy({"F01": 999}).report_digest,
                            EndogenousPolicy(SHARES).report_digest)

    def test_no_trade_fallback_distinguishes_initial_price_and_actual_print(self) -> None:
        self.assertEqual(observed_anchor(SPEC, snapshot(last=999999), 2), (3500, "public-genesis"))
        self.assertEqual(observed_anchor(SPEC, snapshot(last=999999, bid=3300, ask=3500), 2),
                         (3400, "observed-book"))
        self.assertEqual(observed_anchor(SPEC, snapshot(last=3200, tick=1, bid=3300), 2),
                         (3200, "recent-print"))
        self.assertEqual(observed_anchor(SPEC, snapshot(last=3200, tick=1, bid=3300), 25),
                         (3200, "stale-print"))
        with self.assertRaises(ValueError):
            observed_anchor(SPEC, snapshot(last=3200, tick=25), 2)
        with self.assertRaises(ValueError):
            observed_anchor(SPEC, snapshot(bid=3600, ask=3500), 2)

    def test_real_quote_intentions_respect_price_capital_and_halt(self) -> None:
        p = EndogenousPolicy(SHARES)
        no_book = snapshot()
        advance(p, row(-120), no_book)
        for role in actor.ROLES:
            trader = actor_row(role)
            self.assertEqual(inputs(p, trader, no_book, 1, cash=0, inventory=0), ())
            self.assertEqual(inputs(p, trader, replace(no_book, trading_halted=True), 1), ())
            result = inputs(p, trader, no_book, 1, cash=9000, inventory=2, reserved=100)
            # Every intended order is individually affordable and finite;
            # the actual matching engine still rechecks fresh reserves.
            for intent in result:
                self.assertGreater(intent.quantity, 0)
                self.assertTrue(SPEC.min_price_ticks <= intent.price_ticks <= SPEC.max_price_ticks)
                if intent.side is Side.BUY:
                    self.assertLessEqual(unit_lot_buy_reserve(intent.price_ticks, intent.quantity, 5), 8900)
                else:
                    self.assertLessEqual(intent.quantity, 2)
        value = actor_row("value")
        buy = inputs(p, value, no_book, 1, cash=100_000, inventory=0)
        self.assertEqual(buy[0].side, Side.BUY)
        self.assertLess(buy[0].price_ticks, 3500)
        sell = inputs(p, value, no_book, 1, cash=0, inventory=100)
        self.assertEqual(sell[0].side, Side.SELL)
        self.assertGreater(sell[0].price_ticks, 3500)

    def test_maker_observed_passivity_spread_and_finite_inventory(self) -> None:
        p = EndogenousPolicy(SHARES)
        cut = snapshot(last=3500, tick=1, bid=3490, ask=3510)
        advance(p, row(-120), cut)
        maker = actor_row("maker")
        result = inputs(p, maker, cut, 1, cash=1_000_000, inventory=10)
        self.assertEqual([i.slot for i in result], ["bid", "ask"])
        self.assertLess(result[0].price_ticks, cut.best_ask[0])  # type: ignore[index]
        self.assertGreater(result[1].price_ticks, cut.best_bid[0])  # type: ignore[index]
        self.assertLess(result[0].price_ticks, result[1].price_ticks)
        self.assertEqual(inputs(p, maker, cut, 1, cash=0, inventory=0), ())

    def test_profiles_deterministic_heterogeneous_and_rostering_keeps_genesis(self) -> None:
        preferences = [actor_preference(FIXTURE_SEED, f"bg-{i:04d}") for i in range(100)]
        self.assertEqual(preferences,
                         [actor_preference(FIXTURE_SEED, f"bg-{i:04d}") for i in range(100)])
        self.assertEqual({p.horizon for p in preferences}, {5, 10, 20})
        self.assertEqual({p.earnings_multiplier for p in preferences}, {60, 90, 120})
        specs = [InstrumentSpec(f"F{i:02}", f"F{i:02}", initial_price_ticks=3500)
                 for i in range(20)]
        shares = {s.instrument_id: 10_000_000 for s in specs}
        old = actor.build_roster(specs, 100, FIXTURE_SEED, liquidity_profile="notional-v1",
                                 listed_shares=shares, background_role_allocation_policy="seeded-stratified-v1")
        new = actor.build_roster(specs, 100, FIXTURE_SEED, liquidity_profile="notional-v1",
                                 listed_shares=shares, background_role_allocation_policy=ALLOCATION)
        self.assertEqual([(t.participant_id, t.symbol, t.initial_cash_minor, t.initial_quantity) for t in old],
                         [(t.participant_id, t.symbol, t.initial_cash_minor, t.initial_quantity) for t in new])
        self.assertEqual({t.role for t in new}, set(actor.ROLES))
        for spec in specs:
            self.assertIn("maker", {t.role for t in new if t.symbol == spec.instrument_id})
            self.assertIn("value", {t.role for t in new if t.symbol == spec.instrument_id})
        self.assertEqual(sum(t.role == "maker" for t in new), 32)
        self.assertEqual(sum(t.role == "value" for t in new), 20)
        with self.assertRaises(ValueError):
            actor.build_roster(specs, 80, FIXTURE_SEED, liquidity_profile="notional-v1",
                               listed_shares=shares, background_role_allocation_policy=ALLOCATION)

    def test_legacy_pinned_source_trace(self) -> None:
        # Digest captured from the exact pre-change f807 actor source against
        # these fixed crafted snapshots; no simulated market was executed.
        rows = legacy_trace()
        self.assertEqual(hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":"))
                                        .encode()).hexdigest(), "bbc680c4a3909e7450e8024dfd09800dd122b968f17a7b5a143a4e57a737b66c")


def legacy_trace() -> list[object]:
    rows: list[object] = []
    for role in actor.ROLES:
        t = actor_row(role)
        account = AccountState(t.participant_id, 100_000, {"F01": 10})
        for snap in (snapshot(), snapshot(last=3540, tick=1, bid=3490, ask=3510)):
            for mark in (3300, 3700):
                rows.append([asdict(i) for i in actor.background_intents(
                    t, SPEC, snap, mark, FIXTURE_SEED, 2, sentiment_bps=20,
                    maker_policy="inventory-v1", account=account, fee_bps=5,
                    maker_quote_anchor_policy="reference-on-untraded-v1",
                    willingness_policy="bounded-willingness-v1",
                )])
    return rows


if __name__ == "__main__":
    unittest.main()
