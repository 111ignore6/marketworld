"""Bounded local progress metadata; no simulated financial claims."""
import unittest
from unittest.mock import patch

from marketworld.scenarios.economic_trial import TrialBudget, TrialBudgetExceeded
from marketworld.scenarios.local_operator_diagnostics import LocalOperatorProgress, PHASES


class LocalOperatorProgressTests(unittest.TestCase):
    def test_partial_window_and_budget_are_explicit(self):
        now = [0.0]
        records = []
        with patch("marketworld.scenarios.local_operator_diagnostics.time.perf_counter",
                   side_effect=lambda: now[0]):
            p = LocalOperatorProgress(started=0.0, admission="a"*64,
                                      budget=TrialBudget(wall_seconds=1200), notify=records.append)
            for i, phase in enumerate(PHASES[1:5], 1):
                now[0] = float(i)
                p.enter(phase)
            for i in range(25):
                p.completed_window(decision=(i+1)%4==0)
            now[0] = 1200.001
            p.report(exc=TrialBudgetExceeded("wall_seconds", now[0], 1200))
        record = records[-1]
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["phase"], "actual-formal-windows")
        self.assertEqual(record["completed_windows"], 25)
        self.assertEqual(record["completed_decisions"], 6)
        self.assertEqual(record["budget_exceeded"], {"resource":"wall_ms","observed":1200001,"limit":1200000})
        self.assertLessEqual(sum(record["phase_elapsed_ms"].values()), record["elapsed_ms"])
        self.assertFalse(record["terminal_ack"])
        self.assertFalse(record["ranking_eligible"])
        self.assertNotIn("observed wall_seconds", str(record))
        self.assertTrue(any(r["completed_windows"]==24 for r in records))

    def test_sink_failure_cannot_mask_original_budget(self):
        def fail(_):
            raise PermissionError("private details never emitted")
        p = LocalOperatorProgress(started=0., admission="a"*64,
                                  budget=TrialBudget(wall_seconds=1200), notify=fail)
        p.report(exc=TrialBudgetExceeded("rss_bytes", 2**30+1, 2**30))
        self.assertEqual(p.windows,0)

    def test_non_budget_error_has_no_budget_claim_or_message(self):
        records=[]
        p=LocalOperatorProgress(started=0.,admission="a"*64,budget=TrialBudget(wall_seconds=1200),notify=records.append)
        p.report(exc=RuntimeError("private payload"))
        self.assertIsNone(records[-1]["budget_exceeded"])
        self.assertEqual(records[-1]["exception_type"],"RuntimeError")
        self.assertNotIn("private payload",str(records[-1]))

    def test_formal_step_timers_exclusive_and_partial_failure(self):
        ns=[0]
        records=[]
        with patch("marketworld.scenarios.local_operator_diagnostics.time.perf_counter",
                   side_effect=lambda: ns[0]/1_000_000_000), patch(
                   "marketworld.scenarios.local_operator_diagnostics.time.perf_counter_ns",
                   side_effect=lambda: ns[0]):
            p=LocalOperatorProgress(started=0.,admission="a"*64,
                                    budget=TrialBudget(wall_seconds=1200),notify=records.append)
            with p.measure_formal_step("budget_resource_sample"):
                ns[0]=100_000_000
            p.enter("actual-formal-windows")
            with p.measure_formal_step("background_market"):
                ns[0]=120_000_000
                with p.measure_formal_step("budget_resource_sample"):
                    ns[0]=125_000_000
                ns[0]=145_000_000
            with self.assertRaises(RuntimeError):
                with p.measure_formal_step("participant_wait"):
                    ns[0]=152_000_000
                    raise RuntimeError("partial operation")
            p.report(exc=RuntimeError("not emitted"))
        safe=records[-1]
        self.assertEqual(safe["formal_step_timings"]["background_market"],{"calls":1,"exclusive_ms":40})
        self.assertEqual(safe["formal_step_timings"]["budget_resource_sample"],{"calls":1,"exclusive_ms":5})
        self.assertEqual(safe["formal_step_timings"]["participant_wait"],{"calls":1,"exclusive_ms":7})
        self.assertEqual(sum(v["exclusive_ms"] for v in safe["formal_step_timings"].values()),52)
        self.assertLessEqual(abs(safe["phase_elapsed_ms"]["actual-formal-windows"]-52),1)
        self.assertEqual(safe["completed_windows"],0)
        self.assertFalse(safe["terminal_ack"])
