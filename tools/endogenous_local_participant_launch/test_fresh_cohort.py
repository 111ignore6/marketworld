"""Pure prospective cohort gates; no entropy draw, seed derivation or exchange."""
import copy
import hashlib
import unittest
from unittest.mock import patch

import local_launch as l


def h(x):
    return hashlib.sha256(x.encode()).hexdigest()


def gate():
    return {"run_id":l.FRESH_A_REQUIRED_RUN_ID,"run_head":l.FRESH_A_REQUIRED_RUN_HEAD,
            "design_sha256":l.FRESH_A_REQUIRED_DESIGN_SHA256,"block_sha256":l.FRESH_A_REQUIRED_BLOCK_SHA256,
            "readback_commit":"1"*40,"safe_status_sha256":h("fixture status"),
            "primary_sha256":h("fixture primary"),"selector_sha256":h("fixture selector")}


def design():
    return l.fresh_design_bytes(
        a_confirmation=gate(),
        source_commit=l.DIAGNOSTIC_HOST_COMMIT, source_tree=l.DIAGNOSTIC_HOST_TREE,
        profile_policy_sha256="a82d565696e19124ce9ddd2eba797e5d8f6f515b8d5dc89940ad34b0eb74450d",
        launcher_sha256=h("launcher"), participant_client_sha256=h("client"),
        sdk_sha256=l.FRESH_SDK_SHA256,base_sdk_sha256=h("base"),verifier_sha256=l.FRESH_PRIMARY_BUNDLE_SHA256,
        selector_verifier_sha256="40dfbd75577737485e908927992a467eadee6b1b2ca14378decf7d5d3d674296",
        local_operational_policy_sha256=l.LOCAL_FORMAL_GROUP_POLICY_SHA256,bootstrap_sha256=h("bootstrap"),
        policies=copy.deepcopy(l.FRESH_FIXED_POLICIES))


def approval(d,raw):
    entropy="ab"*32  # fixed synthetic test bytes, never an actual draw
    return {"version":l.APPROVAL_VERSION,"scope":"one-fresh-public-H-block-four-fixed-policies",
            "design_commit":"1"*40,"design_sha256":l.sha(raw),"source_commit":d["source_commit"],
            "source_tree":d["source_tree"],"approved_material":{"fixture":True},
            "runner_files_sha256":{},"verifier_files_sha256":{},"verifier_entrypoint":"fixture.py",
            "approved_control_key_hex":"cd"*32,"approved_control_key_commitment":h("key"),
            "public_entropy_hex":entropy,"public_entropy_sha256":l.sha(bytes.fromhex(entropy)),
            "no_exchange_no_DB":True,"no_launch":True}


class FreshCohort(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(l,"FRESH_A_GREEN",gate()).start()

    def test_inert_actual_confirmation_required(self):
        with patch.object(l,"FRESH_A_GREEN",None):
            with self.assertRaisesRegex(ValueError,"blocked until"):
                design()

    def test_preseed_design_requires_corrected_sdk_and_frozen_policies(self):
        raw=design();d=l.validate_design(raw,l.sha(raw))
        self.assertEqual(l.admitted_labels(d),l.LABELS)
        self.assertEqual(d["rules"]["fixed_native_waves"],[["HOLD","A"],["B","RANDOM"]])
        self.assertNotIn("public_entropy_hex",d)
        self.assertFalse(d["rules"]["old_cohort_replacement"])
        self.assertFalse(d["rules"]["ranking_eligible"])
        self.assertIn(l.ORIGINAL_MATERIAL["seed"],d["rules"]["seed_rule"]["reject"])
        for change in ("sdk","policy","confirmation","rules","local","red","primary","selector"):
            bad=copy.deepcopy(d)
            if change=="sdk":bad["sdk_sha256"]=h("old sdk")
            elif change=="policy":bad["policies"][1]["policy_sha256"]=h("changed strategy")
            elif change=="confirmation":bad["a_confirmation"].pop("selector_sha256")
            elif change=="rules":bad["rules"]["old_cohort_replacement"]=True
            elif change=="local":bad.pop("local_operational_policy_sha256")
            elif change=="red":bad["prior_red_lineage"].pop("prior_group_checkpoint_confirmation_run_id")
            elif change=="primary":bad["verifier_sha256"]=h("wrong primary")
            else:bad["selector_verifier_sha256"]=h("wrong selector")
            r=l.canonical(bad)
            with self.assertRaises(ValueError):l.validate_design(r,l.sha(r))

    def test_approval_requires_postdesign_public_draw_commitment(self):
        raw=design();d=l.parse(raw);a=approval(d,raw)
        l._validate_freeze_approval(a,d,l.sha(raw))
        for field,bad in (("public_entropy_hex","0"),("public_entropy_sha256",h("wrong")),
                          ("design_sha256",h("other design")),("no_launch",False)):
            with self.assertRaises(ValueError):l._validate_freeze_approval(dict(a,**{field:bad}),d,l.sha(raw))
        a.pop("public_entropy_hex")
        with self.assertRaises(ValueError):l._validate_freeze_approval(a,d,l.sha(raw))

    def test_freeze_recomputes_material_and_control_key_from_same_draw(self):
        raw=design();d=l.parse(raw);a=approval(d,raw)
        with patch.object(l,"derive_material",return_value=a["approved_material"]) as m, \
             patch.object(l,"expected_control_key",return_value=(bytes.fromhex(a["approved_control_key_hex"]),
                                                                 a["approved_control_key_commitment"])) as k:
            l._freeze_material(raw,l.sha(raw),d,a,None)
            m.assert_called_once_with(raw,l.sha(raw),a["public_entropy_hex"])
            k.assert_called_once_with(l.sha(raw),a["public_entropy_hex"])
        with patch.object(l,"derive_material",return_value={"other":True}):
            with self.assertRaises(ValueError):l._freeze_material(raw,l.sha(raw),d,a,None)


if __name__=="__main__":
    unittest.main()
