"""Independent synthetic policy/size/fresh-cap fixtures; no exchange or DB."""
from __future__ import annotations

from dataclasses import replace
import unittest

from marketworld.market.accounting import AccountState
from marketworld.market.fee_policy import unit_lot_buy_reserve
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.market.models import Side
from marketworld.scenarios import background_market_carry_actor_research as actor
from marketworld.scenarios.economic_world import Disclosure, PublicWindow
from marketworld.scenarios.endogenous_policy import EndogenousPolicy, actor_preference

# Same fixed unit fixture literal as the developer's tests, not a research seed.
FIXTURE = 0
SPEC = InstrumentSpec("F01", "fixture", initial_price_ticks=3500)
SHARES = {"F01": 1000}
FEE = 5


def snap(*, bid: int | None = None, ask: int | None = None,
         last: int = 3500, traded: int | None = None) -> MarketSnapshot:
    return MarketSnapshot(
        "F01", "fixture", 0,
        (bid, 100) if bid is not None else None,
        (ask, 100) if ask is not None else None,
        last, last, last, last, 0, 0, traded,
    )


def row(tick: int, *, mark: int = 3500, report: bool = False) -> PublicWindow:
    day, window = (tick - 121, 0) if tick <= 120 else (
        (tick - 121) // 24, (tick - 121) % 24,
    )
    reports = (Disclosure("F01", day - 2, day, 3_500_000, 0, 100_000, mark),) if report else ()
    return PublicWindow(day, window, 10000, reports, (), (("F01", mark),), (("composite", mark),))


def advance(policy: EndogenousPolicy, tick: int, cut: MarketSnapshot,
            *, mark: int = 3500, report: bool = False) -> None:
    policy.advance_public(row(tick, mark=mark, report=report))
    policy.start_market_window({"F01": SPEC}, {"F01": cut}, tick)


def trader(role: actor.Role) -> actor.BackgroundTrader:
    return actor.BackgroundTrader("bg-" + role, "F01", role, 8, 100_000_000, 20_000)


def pipeline(policy: EndogenousPolicy, t: actor.BackgroundTrader,
             cut: MarketSnapshot, tick: int, account: AccountState,
             fresh: AccountState) -> tuple[object, ...]:
    intents = policy.intentions(t, SPEC, cut, FIXTURE, tick, account, FEE, 0, None)
    scale = policy.reserve_scale(t, SPEC, cut, FIXTURE, tick)
    audit: dict[str, dict[str, int]] = {}
    cap = policy.passive_quantity_cap(t, cut, account, intents[0], FIXTURE) if intents else None
    sized = actor._size_nonmaker_intents(
        intents, t, SPEC, scale, FIXTURE, account, FEE, audit, quantity_cap=cap,
    )
    actual = []
    for intent in sized:
        emitted = actor._fresh_cash_submission(intent, t, SPEC, FEE, lambda _: fresh)
        actor._record_final_role_intent(t.role, intents[0].quantity, intent, emitted, audit)
        actual.append(emitted)
    return intents, scale, cap, sized, tuple(actual), audit


class TestFinalPipeline(unittest.TestCase):
    def test_reference_poison_through_actual_nonmaker_sizing_and_fresh_cap(self) -> None:
        a, b = EndogenousPolicy(SHARES), EndogenousPolicy(SHARES)
        book = snap(bid=3290, ask=3310, last=3330, traded=1)
        advance(a, 1, book, mark=10, report=True)
        advance(b, 1, book, mark=9_000_000, report=True)
        emitted_count = 0
        for role in ("value", "momentum", "noise", "liquidity"):
            t = trader(role)
            account = AccountState(t.participant_id, 100_000_000, {"F01": 10_000})
            fresh = replace(account, cash_minor=0)
            l = pipeline(a, t, book, 1, account, fresh)
            r = pipeline(b, t, book, 1, account, fresh)
            self.assertEqual(l, r)
            emitted_count += len(l[3])
        self.assertGreater(emitted_count, 0)  # not a vacuous all-no-intent twin
        t = trader("value")
        account = AccountState(t.participant_id, 100_000_000, {"F01": 10_000})
        self.assertEqual(pipeline(a, t, book, 1, account, replace(account, cash_minor=0))[4], (None,))
        available2 = 2 * unit_lot_buy_reserve(3310, 1, FEE)
        capped = pipeline(a, t, book, 1, account, replace(account, cash_minor=available2))
        self.assertGreater(capped[3][0].quantity, 2)
        self.assertEqual(capped[4][0].quantity, 2)
        self.assertEqual(capped[5]["value"]["fresh_cash_capped"], 1)

    def test_value_passive_final_target_cap_and_reservations_one_sided(self) -> None:
        p = EndogenousPolicy(SHARES)
        cut = snap(ask=3600)  # no buyable ask, no actual print
        advance(p, 1, cut, report=True)
        t = trader("value")
        target = t.initial_quantity * actor_preference(FIXTURE, t.participant_id).desired_inventory_bps // 10000
        account = AccountState(t.participant_id, 100_000_000, {"F01": target-1})
        result = pipeline(p, t, cut, 1, account, account)
        self.assertEqual(result[2], 1)
        self.assertEqual(result[3][0].quantity, 1)
        self.assertEqual(result[4][0].quantity, 1)
        self.assertEqual(result[5]["value"]["capped_passive_target"], 1)
        # One-sided bid below value-sale reservation: only passive sell, with
        # all inventory already reserved; no order may be invented.
        cut2 = snap(bid=3300)
        advance(p, 2, cut2)
        account2 = AccountState(t.participant_id, 0, {"F01": target+1},
                                reserved_positions={"F01": target+1})
        self.assertEqual(pipeline(p, t, cut2, 2, account2, account2)[0], ())

    def test_post_history_chronology_and_stale_maker_cut(self) -> None:
        p = EndogenousPolicy(SHARES)
        for tick in range(1, 122):
            # All synthetic initial price fields are poison, as no paid print.
            advance(p, tick, snap(last=999999), mark=1, report=tick == 121)
        before = p.audit_record()
        with self.assertRaises(ValueError):  # day 0 window 1 cannot disclose
            p.advance_public(row(122, report=True))
        self.assertEqual(p.audit_record(), before)
        cut = snap(last=3000, traded=1, bid=3400, ask=3600)
        advance(p, 122, cut)
        self.assertEqual(p._market["F01"].center_source, "observed-book")
        self.assertEqual(p._market["F01"].center, 3500)
        half_stale = p._market["F01"].half_spread
        t = trader("maker")
        # After prior orders are cancelled, current one-sided book is different;
        # stale pre-cancel center remains, but actual passivity must use live cut.
        one = snap(last=3000, traded=1, ask=3420)
        acct = AccountState(t.participant_id, 100_000_000, {"F01": t.initial_quantity})
        intents = p.intentions(t, SPEC, one, FIXTURE, 122, acct, FEE, 0, None)
        self.assertTrue(intents)
        self.assertTrue(all(i.price_ticks < 3420 for i in intents if i.side is Side.BUY))
        p.advance_public(row(123))
        bad = snap(last=3000, traded=124)
        with self.assertRaises(ValueError):
            p.start_market_window({"F01": SPEC}, {"F01": bad}, 123)
        self.assertEqual(p.audit_record()["market_tick"], 122)
        p.start_market_window({"F01": SPEC}, {"F01": snap(last=3500, traded=123)}, 123)
        self.assertEqual(p._market["F01"].center_source, "recent-print")
        self.assertLessEqual(p._market["F01"].half_spread, half_stale)
        # One-sided constrained capital: reserve all shares, cash remains zero.
        no_assets = AccountState(t.participant_id, 0, {"F01": 50},
                                 reserved_positions={"F01": 50})
        self.assertEqual(p.intentions(t, SPEC, one, FIXTURE, 123, no_assets, FEE, 0, None), ())


if __name__ == "__main__":
    unittest.main()
