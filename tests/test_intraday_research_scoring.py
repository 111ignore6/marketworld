"""Independent intraday cadence grids; actual engineering artifact is opt-in."""

from __future__ import annotations

import copy
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from marketworld.evaluation import intraday_research_scoring as i
from marketworld.evaluation.research_scoring import PublishedReference
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun
from marketworld.scenarios.economic_world import WorldConfig, generate_world


def run_fixture():
    run = ExperimentRun(
        ExperimentConfig(
            "intraday-cadence-fixture",
            7,
            (InstrumentSpec("A", "A", initial_price_ticks=100),),
            841,
            fee_bps=5,
            equity_sample_interval_ticks=1,
        )
    )
    run.register_participant("entrant", cash_minor=10000, positions={"A": 100})
    run.register_participant("seller", positions={"A": 2})
    run.register_participant("buyer", cash_minor=10000)
    run.start()
    run.advance(121)
    run.submit_order(Order("ask-1", "seller", "A", Side.SELL, 50, 1, 121))
    tape = run.submit_order(Order("buy-1", "buyer", "A", Side.BUY, 50, 1, 121))
    run.advance(124)
    run.submit_order(Order("ask-2", "seller", "A", Side.SELL, 100, 1, 124))
    tape.extend(run.submit_order(Order("buy-2", "buyer", "A", Side.BUY, 100, 1, 124)))
    run.advance(840)
    run.advance(841)
    return run, tape


def valuation(run, tape):
    return i.cadence_valuation(
        run,
        iter(tape),
        {"A": PublishedReference(100, 840)},
        tape_provenance="complete fixture tape",
    )


class CadenceTests(unittest.TestCase):
    def test_exact_180_and_720_nested_curves_and_single_settlement(self):
        run, tape = run_fixture()
        r = valuation(run, tape)
        decision = r["decision_close_mark_curve"]
        market = r["market_time_mark_curve"]
        self.assertEqual(decision["period_count"], 180)
        self.assertEqual(decision["observation_count"], 181)
        self.assertEqual(decision["period_ticks"], 4)
        self.assertEqual(market["period_count"], 720)
        self.assertEqual(market["observation_count"], 721)
        self.assertEqual(market["period_ticks"], 1)
        self.assertEqual(decision["total_return"], market["total_return"])
        self.assertEqual(decision["maximum_drawdown"], 0)
        self.assertEqual(market["maximum_drawdown"], 0.25)
        self.assertEqual(
            r["formal_cadence"]["decision_close_sample_ticks"], list(range(120, 841, 4))
        )
        self.assertTrue(r["formal_cadence"]["terminal_duplicate_verified_same_equity_and_revision"])
        self.assertFalse(r["ranking_eligible"])
        self.assertIsNone(r["terminal_execution"]["full_liquidation_return"])
        self.assertEqual(r["terminal_execution"]["residual_marked_value_minor_not_cash"], 10000)

    def test_terminal_duplicate_equity_and_revision_and_missing_samples_fail(self):
        for change in ("equity", "revision", "missing"):
            with self.subTest(change=change):
                run, tape = run_fixture()
                samples = run._equity_samples["entrant"]
                if change == "equity":
                    samples[-1] = replace(
                        samples[-1], point=replace(samples[-1].point, equity_minor=5)
                    )
                elif change == "revision":
                    samples[-1] = replace(
                        samples[-1], market_revision=samples[-1].market_revision + 1
                    )
                else:
                    samples.pop(500)
                with self.assertRaises(ValueError):
                    valuation(run, tape)

    def test_schedule_exact_stride_4_and_bounds(self):
        self.assertEqual(
            [i.decision_round_for_window(w) for w in range(1, 721, 4)], list(range(1, 181))
        )
        self.assertEqual(sum(i.decision_round_for_window(w) is None for w in range(1, 721)), 540)
        for w in (0, 721, True, 1.0):
            with self.assertRaises(ValueError):
                i.decision_round_for_window(w)

    def test_untrusted_commitment_and_missing_records(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            for name in i.FILES:
                (root / name).write_bytes(b"fixture")
            frozen = i.cadence_artifact_commitment(root)
            (root / i.TRANSCRIPT).write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "commitment differs"):
                i.verify_intraday_engineering(root, frozen)
            (root / i.TRANSCRIPT).unlink()
            with self.assertRaisesRegex(ValueError, "regular artifact"):
                i.cadence_artifact_commitment(root)

    def test_durable_response_action_payload_not_untrusted(self):
        action = {
            "kind": "submit",
            "order_id": "x",
            "instrument_id": "A",
            "side": "buy",
            "price_ticks": 100,
            "quantity": 2,
        }
        durable = {
            "tick": 121,
            "event_type": "submit_order",
            "payload": {
                "action_type": "submit_order",
                "order_id": "entrant:x",
                "instrument_id": "A",
                "side": "buy",
                "price_ticks": 100,
                "quantity": 2,
                "expected_revision": None,
            },
        }
        i._match_action(durable, [action, {"tick": 121}])
        wrong = copy.deepcopy(durable)
        wrong["payload"]["quantity"] = 3
        with self.assertRaisesRegex(ValueError, "payload differs"):
            i._match_action(wrong, [action, {"tick": 121}])
        with self.assertRaisesRegex(ValueError, "coordinate differs"):
            i._match_action(durable, [action, {"tick": 125}])


@unittest.skipUnless(
    os.environ.get("MARKETWORLD_INTRADAY_ARTIFACT"), "actual engineering input needed"
)
class ActualEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["MARKETWORLD_INTRADAY_ARTIFACT"])
        cls.report = i._read(cls.root, "report.json")
        cls.world = generate_world(WorldConfig(**i._read(cls.root, "world-config.json")))
        cls.windows = i._rows(cls.root / "public-window-evidence.jsonl", 720, 65536)
        cls.quotes = i._rows(cls.root / "public-market-tape.jsonl", 720, i.MAX_TAPE_ROW)
        cls.decisions = i._rows(cls.root / i.TRANSCRIPT, 180, 65536)
        cls.bars = i._read(cls.root, "public-traded-history.json")

    def check(self, windows=None, quotes=None, decisions=None, report=None):
        return i._check_exchange_rows(
            self.world,
            self.windows if windows is None else windows,
            self.quotes if quotes is None else quotes,
            self.decisions if decisions is None else decisions,
            self.bars,
            self.report if report is None else report,
        )

    def test_actual_valid_release_probe_and_complete_dual_valuation(self):
        frozen = i.cadence_artifact_commitment(self.root)
        result = i.verify_intraday_engineering(self.root, frozen)
        self.assertEqual(i.cadence_artifact_commitment(self.root), frozen)
        self.assertEqual(result["valuation"]["decision_close_mark_curve"]["period_count"], 180)
        self.assertEqual(result["valuation"]["market_time_mark_curve"]["period_count"], 720)
        self.assertTrue(
            result["actual_trade_cash_and_fees"]["independent_cash_and_inventory_reconciled"]
        )
        self.assertFalse(result["real_time_qualified"])
        self.assertFalse(result["ranking_eligible"])

    def test_actual_missing_repeated_or_misaligned_releases_fail(self):
        with self.assertRaisesRegex(ValueError, "coverage incomplete"):
            self.check(windows=self.windows[:-1])
        repeated = list(self.windows)
        repeated[7] = repeated[6]
        with self.assertRaisesRegex(ValueError, "release or decision cadence"):
            self.check(windows=repeated)
        misaligned = list(self.windows)
        misaligned[1] = {**misaligned[1], "decision_round": 1}
        with self.assertRaisesRegex(ValueError, "release or decision cadence"):
            self.check(windows=misaligned)
        wrong = list(self.quotes)
        wrong[1] = {**wrong[1], "logical_tick": 123}
        with self.assertRaisesRegex(ValueError, "quote tape cadence"):
            self.check(quotes=wrong)

    def test_actual_missing_repeat_stale_decision_and_summary_fail(self):
        with self.assertRaisesRegex(ValueError, "coverage incomplete"):
            self.check(decisions=self.decisions[:-1])
        repeated = list(self.decisions)
        repeated[1] = repeated[0]
        with self.assertRaisesRegex(ValueError, "transport coordinates"):
            self.check(decisions=repeated)
        stale = list(self.decisions)
        stale[0] = {**stale[0], "observed_revision": stale[0]["observed_revision"] + 1}
        with self.assertRaisesRegex(ValueError, "transport coordinates"):
            self.check(decisions=stale)
        bad_cursor = list(self.decisions)
        bad_cursor[0] = {**bad_cursor[0], "public_information_through": 0}
        with self.assertRaisesRegex(ValueError, "transport coordinates"):
            self.check(decisions=bad_cursor)
        claim = {
            **self.report,
            "public_information_http": {
                **self.report["public_information_http"],
                "published_records": 0,
            },
        }
        with self.assertRaisesRegex(ValueError, "public information release summary"):
            self.check(report=claim)
        bad_timing = {
            **self.report,
            "timing": {**self.report["timing"], "completed_decision_wall_seconds": 0},
        }
        with self.assertRaisesRegex(ValueError, "decision wall evidence summary"):
            self.check(report=bad_timing)


if __name__ == "__main__":
    unittest.main()
