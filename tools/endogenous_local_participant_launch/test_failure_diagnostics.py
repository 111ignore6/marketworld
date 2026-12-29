"""Pure private metadata projection fixtures; no actual market/seed or log reads."""
import tempfile
import unittest
from pathlib import Path
import local_launch as l

class FakeACL:
    def __init__(self,allowed=True):
        self.allowed=allowed;self.reads=[]
    def current_sid(self):return "synthetic-sid"
    def no_reparse(self,p):
        if p.is_symlink():raise ValueError("synthetic reparse point")
    def read_acl(self,p,sid,file=False):
        self.reads.append(p.name)
        return {"file":file}
    def inherited_file_acl_ok(self,record,sid):return self.allowed and record["file"]

def op(phase="actual-formal-windows",error="TimeoutError"):
    return {"phase":phase,"exception_type":error,"admission_commitment":"b"*64,
            "recovery_verified":False,"terminal_ack":False,"ranking_eligible":False,"score_eligible":False}
def sdk():
    return {"version":"marketworld-endogenous-local-policy-trace-v1","status":"failed","entrant":"A","phase":"submit",
            "failure_class":"ProtocolError","sdk_trace_sha256":"c"*64,"selector_trace_sha256":"d"*64,"sdk_rows":27,
            "selector_rows":8,"admitted_decisions":3,"terminal_ack":False,"policy_sha256":"a"*64,
            "directional_fact_mapping":"unmapped-no-inference","ranking_eligible":False}
def launch():
    return {"version":"marketworld-endogenous-local-private-launch-status-v1","precommit_sha256":"e"*64,
            "actual_participant_exit_code":1,"actual_operator_completed":False,"actual_callback_once":True,
            "handoff_removed_after_listener":True,"selector_trace_sha256":"d"*64,
            "exception_type":"RuntimeError","ranking_eligible":False}
def summary(root,acl,boundary="host-failed-retained-no-retry",cleanup=True):
    state,a=l._protected_record(root/"private-launch-status.json",acl,acl.current_sid(),lambda r:l._launch_record(r,"e"*64))
    return l._failure_diagnostics(root,acl,{"admission_commitment":"b"*64,"policy_sha256":"a"*64},"e"*64,"A",boundary,cleanup,state,a)
def fixture(root,operator=None,client=None,launcher=None):
    (root/"operator").mkdir();(root/"participant").mkdir()
    if operator is not None:(root/"operator"/"private-operator-failure.json").write_bytes(l.canonical(operator)+b"\n")
    if client is not None:(root/"participant"/"private-sdk-status.json").write_bytes(l.canonical(client))
    if launcher is not None:(root/"private-launch-status.json").write_bytes(l.canonical(launcher))

class Tests(unittest.TestCase):
    def test_exact_operator_LF_sdk_and_launch_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);fixture(root,op(),sdk(),launch());acl=FakeACL()
            d=summary(root,acl)
            self.assertEqual(d["operator_record_state"],"validated-shape")
            self.assertEqual(d["operator_failure_record"],{"reported_phase":"actual-formal-windows","exception_category":"TimeoutError","reported_recovery_verified":False,"reported_terminal_ack":False})
            self.assertEqual(d["sdk_status_record"]["last_completed_admitted_decisions"],3)
            self.assertEqual(d["sdk_status_record"]["reported_phase"],"submit")
            self.assertEqual(d["launch_status_record"]["participant_exit_code"],1)
            self.assertTrue(d["launch_status_record"]["callback_once"])
            self.assertTrue(d["supervisor_handoff_cleanup_confirmed"])
            self.assertFalse(d["diagnostics_are_independent_market_verification"])
            self.assertEqual(set(acl.reads),{"private-launch-status.json","private-sdk-status.json","private-operator-failure.json"})
            self.assertNotIn("selector_trace_sha256",str(d))
            self.assertNotIn("admission_commitment",str(d))
    def test_exact_custom_timeout_budget_classes(self):
        for name in ("TrialBudgetExceeded","TerminalAckBudgetInsufficient","HTTPReadyTimeout","HTTPTerminalAckTimeout","DecisionTimeout"):
            self.assertEqual(l._operator_diagnostic(op(error=name),"b"*64)["exception_category"],name)
    def test_missing_null_invalid_shape_or_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);fixture(root,dict(op(),admission_commitment="f"*64),dict(sdk(),admitted_decisions=True),None)
            d=summary(root,FakeACL())
            self.assertEqual(d["launch_record_state"],"missing")
            self.assertIsNone(d["launch_status_record"])
            self.assertEqual(d["operator_record_state"],"invalid-or-unreadable")
            self.assertEqual(d["sdk_record_state"],"invalid-or-unreadable")
            self.assertIsNone(d["operator_failure_record"]);self.assertIsNone(d["sdk_status_record"])
    def test_reject_extra_sensitive_and_unknown_dynamic_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);fixture(root,op(error="SomeBearerEncodedAsClass"),dict(sdk(),raw_payload="SECRET_TOKEN"),dict(launch(),exception_type="a/path/private"))
            d=summary(root,FakeACL())
            self.assertEqual(d["operator_failure_record"]["exception_category"],"OtherException")
            self.assertIsNone(d["sdk_status_record"]);self.assertIsNone(d["launch_status_record"])
            self.assertNotIn("SomeBearer",str(d));self.assertNotIn("SECRET_TOKEN",str(d));self.assertNotIn("a/path",str(d))
    def test_no_acl_no_metadata_or_unbounded_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);fixture(root,op(),sdk(),launch())
            d=summary(root,FakeACL(False),cleanup=False)
            self.assertFalse(d["supervisor_handoff_cleanup_confirmed"])
            self.assertTrue(all(d[k] is None for k in ("operator_failure_record","sdk_status_record","launch_status_record")))
            self.assertTrue(all(d[k]=="invalid-or-unreadable" for k in ("operator_record_state","sdk_record_state","launch_record_state")))
    def test_post_verifier_boundary_retains_claim_not_economics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);done=dict(sdk(),status="complete",phase="complete",failure_class=None,admitted_decisions=180,terminal_ack=True,sdk_rows=2000,selector_rows=362)
            fixture(root,None,done,dict(launch(),actual_participant_exit_code=0,actual_operator_completed=True,exception_type=None))
            d=summary(root,FakeACL(),"selector-verifier-result-rejected-retained-no-retry")
            self.assertEqual(d["failure_boundary"],"selector-external-verifier-output-validation")
            self.assertEqual(d["operator_record_state"],"missing")
            self.assertTrue(d["sdk_status_record"]["reported_terminal_ack"])
            self.assertEqual(d["sdk_status_record"]["last_completed_admitted_decisions"],180)
            self.assertFalse(d["diagnostics_are_independent_market_verification"])
    def test_actual_helper_reparse_rejects_before_read(self):
        class ReparseACL(FakeACL):
            def no_reparse(self,p):
                if p.name=="private-sdk-status.json":raise ValueError("synthetic reparse")
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);fixture(root,op(),sdk(),launch());acl=ReparseACL()
            d=summary(root,acl)
            self.assertEqual(d["sdk_record_state"],"invalid-or-unreadable")
            self.assertNotIn("private-sdk-status.json",acl.reads)
            self.assertIsNone(d["sdk_status_record"])
    def test_oversize_and_multiline_private_records_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);fixture(root,op(),sdk(),launch());(root/"operator"/"private-operator-failure.json").write_bytes(b"x"*16385)
            (root/"participant"/"private-sdk-status.json").write_bytes(l.canonical(sdk())+b"\n")
            d=summary(root,FakeACL())
            self.assertEqual(d["operator_record_state"],"invalid-or-unreadable")
            self.assertEqual(d["sdk_record_state"],"invalid-or-unreadable")
if __name__=="__main__":unittest.main()
