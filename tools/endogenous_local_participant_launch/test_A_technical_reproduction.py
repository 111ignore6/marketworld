"""Pure versioned A reproduction admission; never derive seed or generate a market."""
import hashlib
import unittest
from pathlib import Path
from unittest.mock import patch
import local_launch as l

def h(v):return hashlib.sha256(v.encode()).hexdigest()
def d_raw():
    return l.diagnostic_design_bytes(source_commit=l.DIAGNOSTIC_HOST_COMMIT,source_tree=l.DIAGNOSTIC_HOST_TREE,
        profile_policy_sha256="a82d565696e19124ce9ddd2eba797e5d8f6f515b8d5dc89940ad34b0eb74450d",
        launcher_sha256=h("launcher"),participant_client_sha256=h("client"),sdk_sha256=h("sdk"),
        base_sdk_sha256=h("base"),verifier_sha256=h("primary"),selector_verifier_sha256=h("selector"),
        bootstrap_sha256=h("bootstrap"),local_operational_policy_sha256=l.LOCAL_FORMAL_GROUP_POLICY_SHA256)
def approval(d,sha):
    return {"version":l.DIAGNOSTIC_APPROVAL_VERSION,"scope":l.DIAGNOSTIC_SCOPE,"design_commit":"a"*40,
            "design_sha256":sha,"source_commit":d["source_commit"],"source_tree":d["source_tree"],
            "approved_material":dict(l.ORIGINAL_MATERIAL),"runner_files_sha256":{},"verifier_files_sha256":{},
            "verifier_entrypoint":"verify_endogenous_local_external_v1.py","no_exchange_no_DB":True,"no_launch":True,
            "original_A_safe_status_sha256":l.ORIGINAL_REPRODUCTION["original_A_safe_status_sha256"],
            "no_new_seed_or_key":True,"no_original_cohort_replacement":True,"technical_reproduction_only":True}
def activation(d,sha):
    slots=[{**l.ORIGINAL_A_POLICY,"precommit_sha256":h("new-A-precommit")}]
    block={"design_sha256":sha,"slots":slots}
    a={"version":l.DIAGNOSTIC_ACTIVATION_VERSION,"scope":l.DIAGNOSTIC_SCOPE,
       "block_sha256":h("block"),"design_sha256":sha,"bundle_zip_sha256":h("zip"),"bundle_manifest_sha256":h("manifest"),
       "slots":slots,"no_reroll":True,"separate_sessions":True,"ranking_eligible":False,"score_eligible":False,
       "original_A_safe_status_sha256":l.ORIGINAL_REPRODUCTION["original_A_safe_status_sha256"],
       "technical_reproduction_only":True,"no_new_seed_or_key":True,"no_original_cohort_replacement":True,"new_independent_sample":False}
    return a,block
class Tests(unittest.TestCase):
    def test_original_not_new_seed_or_other_entrant(self):
        raw=d_raw();d=l.validate_design(raw,l.sha(raw))
        self.assertEqual(l.admitted_labels(d),("A",))
        self.assertEqual(d["known_material"],l.ORIGINAL_MATERIAL)
        self.assertEqual(d["local_operational_policy_sha256"],l.LOCAL_FORMAL_GROUP_POLICY_SHA256)
        self.assertEqual(d["original"]["prior_integrated_confirmation_run_id"],52527015226)
        self.assertEqual(d["original"]["prior_group_checkpoint_confirmation_run_id"],52536323144)
        self.assertEqual(d["policies"],[l.ORIGINAL_A_POLICY])
        self.assertFalse(d["rules"]["ranking_eligible"])
        self.assertEqual(d["rules"]["host_internal_budget_seconds"],1200)
        with self.assertRaises(ValueError):l.derive_material(raw,l.sha(raw))
        for mutation in ({"known_material":dict(l.ORIGINAL_MATERIAL,seed=1)},{"policies":[l.ORIGINAL_A_POLICY,l.ORIGINAL_A_POLICY]},
                         {"source_commit":"7f7a5beed4af0a8c42a8d1e3096720893ec3455b"},{"local_operational_policy_sha256":"0"*64},{"original":dict(l.ORIGINAL_REPRODUCTION,original_A_state="verified")}):
            poison=l.canonical(dict(d,**mutation))
            with self.assertRaises(ValueError):l.validate_design(poison,l.sha(poison))
    def test_separate_approval_and_no_derivation_calls(self):
        raw=d_raw();sha=l.sha(raw);d=l.validate_design(raw,sha);a=approval(d,sha)
        l._validate_freeze_approval(a,d,sha)
        with patch.object(l,"_validate_original_files",return_value=None) as proof,patch.object(l,"derive_material",side_effect=AssertionError("new seed forbidden")),patch.object(l,"expected_control_key",side_effect=AssertionError("new key forbidden")):
            self.assertEqual(l._freeze_material(raw,sha,d,a,{n:b"synthetic" for n in l.ORIGIN_FILES}),(l.ORIGINAL_MATERIAL,None,None))
            proof.assert_called_once()
            with self.assertRaises(ValueError):l._freeze_material(raw,sha,d,a,None)
        for update in ({"version":l.APPROVAL_VERSION},{"no_new_seed_or_key":False},{"approved_material":dict(l.ORIGINAL_MATERIAL,seed=42)},{"approved_control_key_hex":"0"*64}):
            with self.assertRaises(ValueError):l._validate_freeze_approval(dict(a,**update),d,sha)
    def test_activation_exact_only_A_no_old_replacement(self):
        raw=d_raw();sha=l.sha(raw);d=l.validate_design(raw,sha);a,b=activation(d,sha)
        l._validate_activation(a,d,b,h("block"),h("zip"),h("manifest"))
        for update in ({"version":l.ACTIVATION_VERSION},{"new_independent_sample":True},{"no_original_cohort_replacement":False},
                       {"slots":[{**a["slots"][0],"label":"B"}]},{"original_A_safe_status_sha256":"0"*64}):
            with self.assertRaises(ValueError):l._validate_activation(dict(a,**update),d,b,h("block"),h("zip"),h("manifest"))
    def test_original_proof_tamper_rejected_and_source_files_A_only(self):
        with self.assertRaises(ValueError):l._validate_original_files({n:b"tamper" for n in l.ORIGIN_FILES})
        self.assertNotIn("random-control-key.bin",l.DIAGNOSTIC_FILES)
        self.assertEqual({x for x in l.DIAGNOSTIC_CODE_NAMES if x.startswith("policy-")},{"policy-A.py"})
        p=Path(l.__file__).parent
        freeze=(p/"native_diagnostic_freeze_workflow_inert.yml.txt").read_text()
        session=(p/"native_diagnostic_session_workflow_inert.yml.txt").read_text()
        self.assertIn("if: ${{ false }}",freeze);self.assertIn("if: ${{ false }}",session)
        self.assertNotIn("policy-B.py",freeze);self.assertNotIn("policy-HOLD.py",freeze);self.assertNotIn("policy-RANDOM.py",freeze)
        self.assertIn("FIXED_LABEL: A",session);self.assertNotIn("matrix:",session);self.assertNotIn("second-wave:",session)
        self.assertIn('ValidateSet("A")',(p/"native_diagnostic_session.ps1").read_text())
if __name__=="__main__":unittest.main()
