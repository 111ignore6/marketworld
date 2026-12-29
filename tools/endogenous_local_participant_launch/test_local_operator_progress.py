"""Local parent/child diagnostic protection and bounded projection regression."""
import unittest
from unittest.mock import MagicMock, Mock

import local_launch as l


class OperatorProgressTests(unittest.TestCase):
    def valid(self):
        return {"version":"marketworld-local-operator-progress-v1","status":"failed",
                "phase":"actual-formal-windows","exception_type":"TrialBudgetExceeded",
                "admission_commitment":"a"*64,"completed_windows":25,"completed_decisions":6,
                "elapsed_ms":1200001,"phase_elapsed_ms":{"actual-formal-windows":1199997,"bound-genesis":4},
                "budget_limits":{"wall_ms":1200000,"rss_bytes":2**30,"workspace_bytes":2**30},
                "budget_exceeded":{"resource":"wall_ms","observed":1200001,"limit":1200000},
                "recovery_verified":False,"terminal_ack":False,"ranking_eligible":False,"score_eligible":False}
    def test_failure_projection_bounded_and_red(self):
        raw=self.valid()
        result=l._operator_progress_diagnostic(raw,"a"*64)
        self.assertEqual(result["reported_completed_windows"],25)
        self.assertEqual(result["reported_completed_decisions"],6)
        self.assertFalse(result["reported_terminal_ack"])
        self.assertNotIn("admission_commitment",result)
        for change in ({"completed_windows":721},{"completed_decisions":26},
                       {"phase_elapsed_ms":{"actual-formal-windows":1200002}},
                       {"budget_exceeded":{"resource":"wall_ms","observed":1200000,"limit":1200000}},
                       {"admission_commitment":"b"*64},{"other":"private"}):
            with self.assertRaises(ValueError): l._operator_progress_diagnostic(dict(raw,**change),"a"*64)
    def test_stale_checkpoint_is_not_failure_or_completion(self):
        raw=dict(self.valid(),status="progress",exception_type=None,budget_exceeded=None)
        self.assertEqual(l._operator_progress_diagnostic(raw,"a"*64)["reported_status"],"progress")
        with self.assertRaises(ValueError): l._operator_progress_diagnostic(dict(raw,status="complete"),"a"*64)

    def test_fresh_empty_acl_failure_stops_before_private_probe(self):
        root=MagicMock();path=MagicMock()
        root.__truediv__.return_value=path
        path.exists.return_value=False;path.is_symlink.return_value=False
        acl=Mock();acl.directory_acl_ok.side_effect=[True,False]
        with self.assertRaises(ValueError): l._prepare_local_operator_root(path,root,acl,"S-1-5-21")
        path.mkdir.assert_called_once_with()
        acl.acl_command.assert_called_once_with(path,"S-1-5-21",acl.SET_DIRECT)
        path.__truediv__.assert_not_called()

    def test_untrusted_parent_never_creates_operator_path(self):
        root=MagicMock();path=MagicMock()
        root.__truediv__.return_value=path
        path.exists.return_value=False;path.is_symlink.return_value=False
        acl=Mock();acl.directory_acl_ok.return_value=False
        with self.assertRaises(ValueError): l._prepare_local_operator_root(path,root,acl,"S-1-5-21")
        path.mkdir.assert_not_called()

    def test_v2_formal_timings_are_strict_exclusive_and_legacy_still_valid(self):
        caps=("background_market","public_feed_observation","fee_cuts","participant_wait",
              "action_application","budget_resource_sample","audit_trace_io")
        timings={k:{"calls":0,"exclusive_ms":0} for k in caps}
        timings["background_market"]={"calls":25,"exclusive_ms":100}
        timings["budget_resource_sample"]={"calls":25,"exclusive_ms":7}
        raw=dict(self.valid(),version="marketworld-local-operator-progress-v2",formal_step_timings=timings)
        out=l._operator_progress_diagnostic(raw,"a"*64)
        self.assertEqual(out["reported_formal_step_timings"],timings)
        self.assertEqual(out["reported_formal_unclassified_ms"],1199997-107)
        self.assertNotIn("reported_formal_step_timings",l._operator_progress_diagnostic(self.valid(),"a"*64))
        for mutation in (
            dict(timings,invalid={"calls":1,"exclusive_ms":1}),
            dict(timings,background_market={"calls":721,"exclusive_ms":100}),
            dict(timings,background_market={"calls":25,"exclusive_ms":1199997}),
            dict(timings,background_market={"calls":0,"exclusive_ms":100}),
            dict(timings,background_market={"calls":True,"exclusive_ms":100}),
        ):
            with self.assertRaises(ValueError):
                l._operator_progress_diagnostic(dict(raw,formal_step_timings=mutation),"a"*64)


if __name__=="__main__": unittest.main()

