"""Standardized diagnostic edge cases and one real fee-bound V14 book, no market run."""
from __future__ import annotations

import hashlib
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2
from marketworld.evaluation.standardized_book_liquidity_research import (
    LiquidityDiagnostic, LiquidityPolicy, StaticBook, project_book,
)
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.fee_execution_init import PreparedFeeExecution, initialize_fee_execution_v2
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager
from marketworld.storage.v10_init import InitManifest


def order(n: int, side: Side, px: int, quantity: int, age: int = 0, owner: str = "maker"):
    return Order(f"o{n}", owner, "F01", side, px, quantity, 10-age), quantity, n


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.spec = InstrumentSpec("F01", "one", lot_size=5, initial_price_ticks=100)
        self.policy = LiquidityPolicy(10, 10, 1, (("F01", 100),), (975, 2000, 3000), 4)
        self.book = StaticBook(self.spec, 10, False, (
            order(1, Side.BUY, 99, 5, 5),
            order(2, Side.BUY, 99, 5, 1),
            order(3, Side.BUY, 90, 10),
            order(4, Side.SELL, 101, 5, 5),
            order(5, Side.SELL, 110, 10),
            order(6, Side.SELL, 100, 5, owner="entrant"),
        ))

    def test_real_fifo_and_lot_rounding(self):
        # First bid FIFO stale; second fresh. Larger orders traverse prices;
        # each tier starts again from the same intact book, not previous fill.
        before = self.book
        r = project_book(self.book, "entrant", self.policy, 5)
        self.assertEqual(self.book, before)
        self.assertEqual(r["independent_ask"]["price_ticks"], 101)
        self.assertEqual(r["own_order_count_excluded"], 1)
        self.assertEqual(r["spread_ticks"], 2)
        self.assertTrue(r["two_sided_quoted"])
        self.assertFalse(r["two_sided_fresh"])  # only stale ask at best
        self.assertEqual(r["independent_bid"]["fresh_quantity"], 5)
        self.assertEqual(r["independent_bid"]["oldest_age_ticks"], 5)
        b, s, b2, s2, b3, s3 = r["probes"]
        self.assertEqual(b["target_quantity"], 10)  # 975 rounds to 10 unit lot
        self.assertEqual(b["hypothetical_gross_minor"], 1055)
        self.assertEqual(b["vwap_ticks"], (1055, 10))
        self.assertEqual(b["filled_age_ticks"], (25, 10))
        self.assertEqual(b["slippage_vs_best_bps"], (450000, 1010))
        self.assertEqual(b["slippage_vs_midpoint_bps"], (1100000, 2000))
        self.assertEqual(s["hypothetical_gross_minor"], 990)
        self.assertEqual(s["fresh_filled_quantity"], 5)
        self.assertEqual(s["hypothetical_fee_remainder"], 4950)
        self.assertEqual(s["slippage_vs_best_bps"], (0, 990))
        self.assertEqual(b2["fill_fraction"], (15, 20))
        self.assertEqual(s2["fill_fraction"], (20, 20))
        self.assertEqual(b3["fill_fraction"], (15, 30))
        self.assertEqual(s3["fill_fraction"], (20, 30))
        self.assertEqual(s3["hypothetical_fee_remainder"], 9450)
        self.assertEqual(s3["hypothetical_fee_minor"], 0)
        # Carry across multiple fills, not separate per-order flooring.
        b4 = project_book(self.book, "entrant", self.policy, 25)["probes"][2]
        self.assertEqual(b4["hypothetical_gross_minor"], 1605)
        self.assertEqual(b4["hypothetical_fee_minor"], 4)
        self.assertEqual(b4["hypothetical_fee_remainder"], 125)
        self.assertEqual(b4["hypothetical_cash_cost_or_proceeds_minor"], 1609)
        # Probe narrower than entire level: FIFO within the price controls age.
        half = replace(self.policy, notional_tiers_minor=(100,))
        fifo = project_book(self.book, "entrant", half, 0)["probes"][1]
        self.assertEqual(fifo["filled_quantity"], 5)
        self.assertEqual(fifo["fresh_filled_quantity"], 0)
        self.assertEqual(fifo["filled_age_ticks"], (25, 5))

    def test_empty_one_sided_halt(self):
        one = replace(self.book, orders=(self.book.orders[0], self.book.orders[1]))
        r = project_book(one, "entrant", self.policy, 5)
        self.assertFalse(r["two_sided_quoted"])
        self.assertEqual(r["probes"][0]["filled_quantity"], 0)
        self.assertIsNone(r["probes"][0]["vwap_ticks"])
        self.assertTrue(r["probes"][1]["full_static_fill"])
        self.assertIsNone(r["probes"][1]["slippage_vs_midpoint_bps"])
        for book in (replace(one, halted=True), replace(one, orders=())):
            p = project_book(book, "entrant", self.policy, 5)
            self.assertTrue(all(x["filled_quantity"] == 0 for x in p["probes"]))
            self.assertTrue(all(not x["opposite_top_fresh_support"] for x in p["probes"]))
            self.assertTrue(all(x["residual_quantity"] == x["target_quantity"] for x in p["probes"]))

    def test_invalid_state_and_policy_fail_closed(self):
        for bad in (
            replace(self.book, orders=(self.book.orders[0], self.book.orders[0])),
            replace(self.book, orders=(order(1, Side.BUY, 101, 5), order(2, Side.SELL, 101, 5))),
            replace(self.book, orders=(order(1, Side.BUY, 99, 5, -1),)),
            replace(self.book, orders=((self.book.orders[0][0], 4, 1),)),
            replace(self.book, tick=11),
        ):
            with self.assertRaises(ValueError):
                project_book(bad, "entrant", self.policy, 5)
        with self.assertRaises(ValueError):
            project_book(self.book, "entrant", replace(self.policy, reference_prices_ticks=(("F01", 99),)), 5)
        with self.assertRaises(ValueError):
            replace(self.policy, notional_tiers_minor=(100, 100))


class V14DiagnosticTests(unittest.TestCase):
    def test_actual_recovered_cut_no_mutation_and_aggregate(self):
        with tempfile.TemporaryDirectory(prefix="marketworld-liquidity-") as temp:
            db = Path(temp) / "market.db"
            manifest = FeePolicyInitManifestV2(
                schema_version=2, fee_policy="account-carry-fee-v1",
                genesis=InitManifest.model_validate({
                    "run_id": "liquidity-fixture", "seed": 11, "duration_ticks": 5,
                    "fee_bps": 5, "equity_sample_interval_ticks": 1,
                    "instruments": [{"instrument_id": "F01", "name": "one", "initial_price_ticks": 100}],
                    "participants": [
                        {"participant_id": "entrant", "cash_minor": 1000000},
                        {"participant_id": "maker", "cash_minor": 1000000, "positions": {"F01": 1000}},
                    ],
                }),
            )
            material = canonical_manifest(manifest)
            source = hashlib.sha256(b"liquidity engineering source").hexdigest()
            plan = hashlib.sha256(b"liquidity engineering plan").hexdigest()
            edition = canonical_edition(build_fee_execution_edition(
                manifest, economic_plan_sha256=plan, actual_source_sha256=source,
            ))
            args = dict(manifest_bytes=material, edition_bytes=edition,
                        expected_edition_sha256=hashlib.sha256(edition).hexdigest(),
                        expected_economic_plan_sha256=plan, expected_actual_source_sha256=source)
            context = PreparedFeeExecution(**args)
            tokens = initialize_fee_execution_v2(db, **args)["participant_tokens"]
            rid = context.config.run_id
            with open_hybrid_manager(db) as manager:
                maker = manager.authenticate(rid, tokens["maker"])
                entrant = manager.authenticate(rid, tokens["entrant"])
                manager.submit_order(maker, "ask", "ask", "F01", Side.SELL, 101, 50)
                manager.submit_order(maker, "bid", "bid", "F01", Side.BUY, 99, 20)
                receipt = manager.submit_order(entrant, "take", "take", "F01", Side.BUY, 101, 5)
                self.assertEqual(len(receipt.trades), 1)
                manager.submit_order(entrant, "own", "own", "F01", Side.BUY, 100, 10)
                fp = stream_state_fingerprint(manager.get_run(rid))
            raw_hash = hashlib.sha256(db.read_bytes()).hexdigest()
            with FeeSettlementTraceV2(db, context) as trace, closing(_HybridReadStore(db)) as store:
                run = RunManager(store).get_run(rid)
                self.assertEqual(stream_state_fingerprint(run), fp)
                policy = LiquidityPolicy(0, 0, 1, (("F01", 100),), (1000, 5000))
                diag = LiquidityDiagnostic(context.config, "entrant", policy,
                                           expected_policy_sha256=policy.commitment)
                with self.assertRaises(ValueError):
                    diag.result()
                cut = trace.cut_at(trace.head_sequence)
                timeline = list(store.iter_timeline(rid, include_trades=True))
                cursors = [(r["sequence"], i) for r in timeline for i, _ in enumerate(r["trades"])]
                self.assertEqual(len(cursors), 1)
                kwargs = dict(sequence=trace.head_sequence, event_hash_sha256=trace.head_sha256,
                              account_ids={"entrant", "maker"}, trade_count=len(cursors),
                              last_paid_cursor=cursors[-1])
                with self.assertRaises(ValueError):
                    diag.capture_verified_cut(run, replace(cut, trade_count=0), trace.identity, **kwargs)
                rows = diag.capture_verified_cut(run, cut, trace.identity, **kwargs)
                self.assertEqual(stream_state_fingerprint(run), fp)
                self.assertEqual(rows[0]["independent_bid"]["price_ticks"], 99)
                self.assertEqual(rows[0]["own_order_count_excluded"], 1)
                self.assertEqual(rows[0]["probes"][0]["filled_quantity"], 10)
                self.assertEqual(rows[0]["probes"][2]["filled_quantity"], 45)
                self.assertEqual(rows[0]["probes"][3]["filled_quantity"], 20)
                first = diag.result()
                self.assertFalse(first["ranking_eligible"])
                self.assertEqual(first["symbol_cells"], 1)
                self.assertEqual(first["two_sided_fresh_cells"], 1)
                self.assertEqual(first["mean_displayed_spread_ticks"], (2, 1))
                self.assertEqual(first["top_quote_age_by_side"][0]["mean_oldest_age_ticks"], (0, 1))
                self.assertEqual(first["top_quote_age_by_side"][1]["top_quantity"], 20)
                self.assertEqual(first["by_tier_and_side"][2]["mean_filled_age_ticks"], (0, 45))
                self.assertEqual(first["by_tier_and_side"][2]["partial_fill_cells"], 1)
                self.assertEqual(first["by_tier_and_side"][2]["reference_filled_minor"], 4500)
                second = LiquidityDiagnostic(context.config, "entrant", policy,
                                             expected_policy_sha256=policy.commitment)
                self.assertEqual(second.capture_verified_cut(run, cut, trace.identity, **kwargs), rows)
                self.assertEqual(second.result(), first)
                with self.assertRaises(ValueError):
                    diag.capture_verified_cut(run, cut, trace.identity, **kwargs)
                self.assertEqual(stream_state_fingerprint(run), fp)
            self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(), raw_hash)


if __name__ == "__main__":
    unittest.main()
