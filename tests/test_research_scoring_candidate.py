import unittest
from dataclasses import replace

from marketworld.evaluation.research_scoring import PublishedReference, research_score
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun


def fixture(*, full_depth=False):
    run = ExperimentRun(
        ExperimentConfig(
            "thin-mark-180",
            1,
            (InstrumentSpec("A", "A", initial_price_ticks=100),),
            181,
            fee_bps=5,
            equity_sample_interval_ticks=1,
        )
    )
    run.register_participant("entrant", cash_minor=10000, positions={"A": 1000})
    run.register_participant("seller", positions={"A": 1})
    run.register_participant("thirdseller", positions={"A": 1})
    run.register_participant("thirdbuyer", cash_minor=150000)
    run.start()
    run.advance(1)
    run.submit_order(Order("prior-ask", "thirdseller", "A", Side.SELL, 100, 1, 1))
    tape = run.submit_order(Order("prior-buy", "thirdbuyer", "A", Side.BUY, 100, 1, 1))
    run.advance(179)
    run.submit_order(Order("thin-ask", "seller", "A", Side.SELL, 1000, 1, 179))
    if full_depth:
        run.submit_order(Order("bid", "thirdbuyer", "A", Side.BUY, 100, 1001, 179))
    run.advance(180)
    tape.extend(run.submit_order(Order("thin-buy", "entrant", "A", Side.BUY, 1000, 1, 180)))
    run.advance(181)
    return run, tape


class ResearchTests(unittest.TestCase):
    def test_mark_attack_180_periods_without_invented_sales(self):
        run, tape = fixture()
        legacy = run.evaluate_participant("entrant")
        self.assertEqual(legacy.period_count, 181)
        result = research_score(
            run,
            "entrant",
            formal_start_tick=0,
            authenticated_ordered_tape=tape,
            tape_provenance="in-memory complete fixture tape",
            published_reference={"A": PublishedReference(100, 179)},
            reference_provenance="fixture public reference",
        )
        curve = result["marked_curve_diagnostic"]
        self.assertEqual(curve["period_count"], 180)
        self.assertEqual(curve["observation_count"], 181)
        self.assertAlmostEqual(curve["total_return"], 8.1818181818)
        self.assertAlmostEqual(curve["positive_period_ratio"], 1 / 180)
        self.assertFalse(result["ranking_eligible"])
        execution = result["terminal_execution"]
        self.assertEqual(execution["settled_cash_minor_actual"], 9000)
        self.assertEqual(execution["counterfactual_partial_sales_cash_minor"], 9000)
        self.assertEqual(execution["residual_marked_value_minor_not_cash"], 1001000)
        self.assertIsNone(execution["full_liquidation_return"])
        self.assertEqual(execution["marked_inventory_executable_fraction"], 0)
        position = execution["positions"][0]
        self.assertEqual(position["latest_third_party_price_ticks"], 100)
        self.assertEqual(position["mark_minus_reference_ratio"], 9)
        self.assertTrue(position["entrant_involved_last_trade"])
        self.assertIn("low_executable_depth", position["diagnostic_flags"])
        self.assertIn("last_print_small_relative_to_inventory", position["diagnostic_flags"])

    def test_cash_settlement_when_fully_executable(self):
        run, tape = fixture(full_depth=True)
        execution = research_score(run, "entrant", formal_start_tick=0)["terminal_execution"]
        self.assertTrue(execution["fully_executable"])
        self.assertEqual(execution["full_liquidation_equity_minor"], 9000 + 100100 - 50)
        self.assertEqual(execution["residual_marked_value_minor_not_cash"], 0)
        self.assertEqual(execution["marked_inventory_executable_fraction"], 1)

    def test_missing_provenance_is_unknown(self):
        run, _ = fixture()
        position = research_score(run, "entrant", formal_start_tick=0)["terminal_execution"][
            "positions"
        ][0]
        self.assertIn("trade_provenance_unknown", position["diagnostic_flags"])
        self.assertIsNone(position["entrant_involved_last_trade"])
        self.assertIsNone(position["mark_minus_reference_ratio"])

    def test_bad_tape_fails(self):
        run, tape = fixture()
        with self.assertRaisesRegex(ValueError, "terminal mark disagrees"):
            research_score(
                run,
                "entrant",
                formal_start_tick=0,
                authenticated_ordered_tape=tape[:1],
                tape_provenance="fixture",
            )

    def test_future_reference_fails(self):
        run, _ = fixture()
        with self.assertRaisesRegex(ValueError, "reference invalid"):
            research_score(
                run,
                "entrant",
                formal_start_tick=0,
                published_reference={"A": PublishedReference(100, 181)},
                reference_provenance="fixture",
            )

    def test_terminal_nonduplicate_revision_fails(self):
        run, _ = fixture()
        samples = run._equity_samples["entrant"]
        samples[-1] = replace(samples[-1], market_revision=samples[-1].market_revision + 1)
        with self.assertRaisesRegex(ValueError, "not an identical duplicate"):
            research_score(run, "entrant", formal_start_tick=0)

    def test_terminal_nonduplicate_value_fails(self):
        run, _ = fixture()
        samples = run._equity_samples["entrant"]
        samples[-1] = replace(
            samples[-1],
            point=replace(samples[-1].point, equity_minor=samples[-1].point.equity_minor + 1),
        )
        with self.assertRaisesRegex(ValueError, "not an identical duplicate"):
            research_score(run, "entrant", formal_start_tick=0)

    def test_wrong_cadence_and_missing_sample_fail(self):
        run, _ = fixture()
        with self.assertRaisesRegex(ValueError, "cadence"):
            research_score(run, "entrant", formal_start_tick=0, formal_periods=179)
        run._equity_samples["entrant"].pop(100)
        with self.assertRaisesRegex(ValueError, "grid incomplete"):
            research_score(run, "entrant", formal_start_tick=0)


if __name__ == "__main__":
    unittest.main()
