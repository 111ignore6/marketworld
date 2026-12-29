"""Pure design and safe gate tests; never derive material or run a market."""
import ast
import hashlib
import unittest
import tempfile
from pathlib import Path
import local_launch as l

def h(x): return hashlib.sha256(x.encode()).hexdigest()
def design():
    return l.design_bytes(source_commit="1"*40,source_tree="2"*40,
        profile_policy_sha256=h("policy"),launcher_sha256=h("launcher"),participant_client_sha256=h("client"),
        sdk_sha256=h("sdk"),base_sdk_sha256=h("base"),verifier_sha256=h("verifier"),
        selector_verifier_sha256=h("selector verifier"),bootstrap_sha256=h("bootstrap"),
        policies=[{"label":x,"policy_commit":"3"*40,"policy_sha256":h(x)} for x in l.LABELS])
class Tests(unittest.TestCase):
    def test_group128_explicit_preseed_identity_old_absence_unchanged(self):
        d=l.parse(design())
        self.assertNotIn("local_operational_policy_sha256",d)
        self.assertEqual(l._local_operational_identity(d,b"{}",b"{}"),{})
        policy={"version":"marketworld-local-formal-durable-group-v1","history_group_traders":16,
                "formal_group_traders":128,"scope":"local-formal-durable-transaction-grouping-only"}
        sha=l.sha(l.canonical(policy))
        self.assertEqual(sha,l.LOCAL_FORMAL_GROUP_POLICY_SHA256)
        d["local_operational_policy_sha256"]=sha
        raw=l.canonical(d);self.assertEqual(l.validate_design(raw,l.sha(raw)),d)
        core=l.canonical({"local_operational_policy":policy})
        ad=l.canonical({"local_operational_policy_sha256":sha})
        self.assertEqual(l._local_operational_identity(d,core,ad),{"local_operational_policy_sha256":sha})
        with self.assertRaises(ValueError):l._local_operational_identity(l.parse(design()),core,ad)
        with self.assertRaises(ValueError):l._local_operational_identity(d,core,b"{}")
        d["local_operational_policy_sha256"]="0"*64;raw=l.canonical(d)
        with self.assertRaises(ValueError):l.validate_design(raw,l.sha(raw))
    def test_design_fixed_rules(self):
        raw=design();d=l.validate_design(raw,l.sha(raw))
        self.assertEqual(d["rules"]["fixed_native_waves"],[["HOLD","A"],["B","RANDOM"]])
        self.assertTrue(d["rules"]["scientific_return_or_no_fill_does_not_stop"])
        self.assertEqual(d["rules"]["paid_cuts"],181)
        d["rules"]["max_parallel_independent_jobs"]=4;raw=l.canonical(d)
        with self.assertRaises(ValueError):l.validate_design(raw,l.sha(raw))
    def test_exact_policy_hash_and_order(self):
        d=l.parse(design());d["policies"][1]["policy_sha256"]=d["policies"][0]["policy_sha256"];r=l.canonical(d)
        with self.assertRaises(ValueError):l.validate_design(r,l.sha(r))
        d=l.parse(design());d["policies"].reverse();r=l.canonical(d)
        with self.assertRaises(ValueError):l.validate_design(r,l.sha(r))
    def test_actual_loopback_handoff_only(self):
        pre={k:h(k) for k in ("core_sha256","transport_commitment","admission_commitment","public_contract_core_sha256")}
        m={**{k:pre[k] for k in ("transport_commitment","admission_commitment","public_contract_core_sha256")},
           "url":"http://127.0.0.1:12345","entrant_token":"synthetic-fixture-secret",
           "plan_commitment":pre["core_sha256"],"ranking_eligible":False,"qualification_only":False,
           "participant_profile":l.LOCAL_PROFILE}
        env,b=l._callback(m,pre,h("pre"))
        self.assertEqual(set(env),set(l.ENV_KEYS));self.assertNotIn(m["entrant_token"],str(b));self.assertEqual(b["bearer_sha256"],h(m["entrant_token"]))
        for url in ("http://localhost:12345","https://127.0.0.1:12345","http://127.0.0.1:12345/path"):
            with self.assertRaises(ValueError):l._callback(dict(m,url=url),pre,h("pre"))
    def test_selector_parity_ack_and_hold(self):
        pre={"policy_sha256":h("hold")};raw=b"synthetic primary result"
        args=dict(label="HOLD",pre=pre,pre_sha=h("pre"),primary_raw=raw,client_sha=h("trace"),selector_sha=h("selection"),selector_verifier_sha=h("verifier"))
        record={"version":"marketworld-endogenous-local-selector-parity-v1","status":"independent-normalized-policy-actions-match-actual-admissions-unranked",
                "entrant":"HOLD","precommit_sha256":h("pre"),"primary_result_sha256":l.sha(raw),
                "client_trace_sha256":h("trace"),"selector_trace_sha256":h("selection"),"policy_sha256":h("hold"),"selector_verifier_sha256":h("verifier"),
                "actual_decisions":180,"matched_normalized_inputs":180,"matched_regenerated_action_lists":180,
                "actual_action_count":0,"actual_explicit_hold_count":180,"actual_terminal_ack":True,"ranking_eligible":False,"score_eligible":False,
                "scope":"independent-as-of-observation-normalization-and-exact-frozen-policy-regeneration;actual-admitted-actions-not-model-cognition-or-economic-quality"}
        self.assertEqual(l.verify_selector_result(l.canonical(record)+b"\n",**args),record)
        for k,val in (("actual_action_count",1),("actual_terminal_ack",False),("matched_normalized_inputs",179),("ranking_eligible",True)):
            with self.assertRaises(ValueError):l.verify_selector_result(l.canonical(dict(record,**{k:val}))+b"\n",**args)
    def test_status_atomically_replaces_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"safe-local-slot-status.json"
            l.record(p,{"status":"primary-replayed-selector-parity-pending"})
            with self.assertRaises(FileExistsError):l.record(p,{"status":"independently-replayed-local-participant-unranked"})
            l.replace_status(p,{"status":"independently-replayed-local-participant-unranked"})
            self.assertEqual(l.parse(p.read_bytes()),{"status":"independently-replayed-local-participant-unranked"})
            self.assertFalse(p.with_name(p.name+".tmp").exists())
            red=Path(tmp)/"red.json"
            l.replace_status(red,{"status":"primary-replayed-selector-parity-pending"})
            l.replace_status(red,{"status":"selector-verifier-failed-retained-no-retry"})
            self.assertEqual(l.parse(red.read_bytes())["status"],"selector-verifier-failed-retained-no-retry")
    def test_source_freeze_preflight_and_inert_waves(self):
        root=Path(l.__file__).parent
        s=ast.unparse(next(n for n in ast.parse((root/"local_launch.py").read_text()).body if isinstance(n,ast.FunctionDef) and n.name=="freeze"))
        self.assertLess(s.index("_check_code("),s.index("_freeze_material("))
        self.assertLess(s.index("verify_runtime_source_lock_v1("),s.index("generate_nominal_physical_world(cfg)"))
        a=(root/"native_freeze_workflow_inert.yml.txt").read_text();b=(root/"native_session_workflow_inert.yml.txt").read_text()
        self.assertIn("if: ${{ false }}",a);self.assertIn("label: [HOLD, A]",b);self.assertIn("label: [B, RANDOM]",b)
        self.assertIn("if: ${{ false && needs.first-wave.result == 'success' }}",b)
        self.assertEqual(b.count("max-parallel: 2"),2);self.assertEqual(b.count("fail-fast: false"),2)
        self.assertNotIn("private-selector-trace.jsonl",b);self.assertNotIn("full.sqlite3",b)
if __name__=="__main__":unittest.main()
