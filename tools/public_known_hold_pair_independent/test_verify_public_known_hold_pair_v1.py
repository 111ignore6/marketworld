"""Pure independent verifier boundary tests; no MarketWorld import/DB/market."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import verify_public_known_hold_pair_v1 as v
from public_known_hold_pair_metrics_v1 import canonical,sha

class VerifyBoundaryTests(unittest.TestCase):
    def test_exact_external_precommit_and_wrong_source_or_verifier(self):
        with TemporaryDirectory() as td:
            p=Path(td)/"pre.json";m=Path(v.__file__).with_name("public_known_hold_pair_metrics_v1.py")
            obj={"version":v.PRECOMMIT,"pair_sha256":"a"*64,"stimulus_sha256":"b"*64,"source_lock_sha256":"c"*64,
              "source_artifacts":{"source_commit":v.SOURCE,"source_tree":v.TREE,"source_zip_sha256":"d"*64,"host_wheel_sha256":"e"*64,"runtime_hash_lock_sha256":"f"*64},
              "arms":{"H":{"arm_commitment":"0"*64,"manifest_sha256":"1"*64,"fee_edition_sha256":"2"*64},"H0":{"arm_commitment":"3"*64,"manifest_sha256":"1"*64,"fee_edition_sha256":"4"*64}},
              "verifier_sha256":v._sha_file(Path(v.__file__)),"metrics_sha256":v._sha_file(m)}
            def check(o):
                p.write_bytes(canonical(o));return v._precommit(p,v._sha_file(p),m)
            self.assertEqual(check(obj),obj)
            for field,value in (("source_commit","0"*40),("source_tree","1"*40)):
                x={**obj,"source_artifacts":{**obj["source_artifacts"],field:value}}
                with self.assertRaises(ValueError):check(x)
            with self.assertRaises(ValueError):check({**obj,"verifier_sha256":"0"*64})
    def test_external_inventory_rejects_changed_extra_or_failed_exit(self):
        with TemporaryDirectory() as td:
            root=Path(td)/"pair";root.mkdir();p=Path(td)/"inventory.json"
            names={v.PAIR_EVIDENCE,v.PAIR_ATTEMPT}
            for k in ("H","H0"):
                names|={k+"/"+n for n in v.COMMON_ARTIFACTS|{v.DB,v.EVIDENCE}|(v.SHOCK_ARTIFACTS if k=="H" else v.NULL_ARTIFACTS)}
            for n in names:
                f=root/n;f.parent.mkdir(exist_ok=True);f.write_bytes(b"synthetic")
            obj={"version":v.INVENTORY,"pair_sha256":"a"*64,"actual_host_exit_code":0,
                 "files":{n:{"bytes":9,"sha256":sha(b"synthetic")} for n in names}}
            def check(o):
                p.write_bytes(canonical(o));return v._inventory(root,{"pair_sha256":"a"*64},p,v._sha_file(p))
            self.assertEqual(check(obj),obj)
            with self.assertRaises(ValueError):check({**obj,"actual_host_exit_code":1})
            f=root/"H0"/"private-known-own-fact.json";f.write_bytes(b"extra")
            with self.assertRaises(ValueError):check(obj)
            f.unlink();(root/v.PAIR_EVIDENCE).write_bytes(b"tampered!")
            with self.assertRaises(ValueError):check(obj)
    def test_independent_page_receipt_cut_and_no_fill(self):
        cut=SimpleNamespace(sequence=5,event_hash_sha256="b"*64,tick=121,fee_policy="account",fee_bps=5,fee_denominator=10000)
        fee=SimpleNamespace(config=SimpleNamespace(run_id="fixture",fee_execution_binding=SimpleNamespace(record=lambda:{"fixture":True})))
        own=SimpleNamespace(cash_minor=100,reserved_cash_minor=0,fee_remainder=0,cumulative_paid_fee_minor=0)
        identity={"run_id":"fixture","fee_execution_binding":{"fixture":True},"fee_policy":"account","fee_bps":5,"fee_denominator":10000,
          "reserve_rule":"unit-share-ceil-v1","settlement_provenance":"authoritative-committed-journal-projection-v2",
          "current_tick":121,"market_revision":8,"head_sequence":5,"head_sha256":"b"*64,
          "own_cash_minor":100,"reserved_cash_minor":0,"available_cash_minor":100,"own_fee_remainder":0,"own_cumulative_paid_fee_minor":0}
        def page(i,rcpt,request):
            wire={**i,"cut_identity_sha256":sha(canonical(i)),"receipts":rcpt,"request_cursor":request,"next_cursor":[6,0],"has_more":False}
            return {**wire,"cut_sha256":sha(canonical(wire)),"participant_id":"entrant"}
        self.assertEqual(v._fee_page_verify(page(identity,[],[1,0]),cut,(1,0),own,fee,{"revision":8}),(6,0))
        for bad in (page({**identity,"own_cash_minor":101},[],[1,0]),page(identity,[{"fake":1}],[1,0]),page(identity,[],[2,0]),page({**identity,"market_revision":9},[],[1,0])):
            with self.assertRaises(ValueError):v._fee_page_verify(bad,cut,(1,0),own,fee,{"revision":8})
    def test_external_output_paths_rejected_before_verification(self):
        from unittest.mock import patch
        with TemporaryDirectory() as td:
            base=Path(td);root=base/"pair";root.mkdir()
            nested=root/"H";nested.mkdir()
            files={}
            for key in ("precommit","inventory","source_zip","host_wheel","runtime_hash_lock"):
                path=base/key;path.write_bytes(b"fixture");files[key]=path
            wheelhouse=base/"wheelhouse";wheelhouse.mkdir();files["wheelhouse"]=wheelhouse
            args=SimpleNamespace(pair_root=root,output=base/"result.json",**files)
            self.assertEqual(v._external_paths(args),base.resolve()/"result.json")
            for output in (root/"result.json",nested/"result.json",base/"pair"/".."/"pair"/"result.json",files["precommit"]):
                args.output=output
                with self.subTest(output=output),self.assertRaises(ValueError):v._external_paths(args)
            args.output=root/"result.json"
            argv=["verify"]
            for k,val in vars(args).items():argv.extend(["--"+k.replace("_","-"),str(val)])
            argv.extend(["--expected-precommit-sha256","a"*64,"--expected-inventory-sha256","b"*64])
            with patch("sys.argv",argv),patch.object(v,"actual_verify",side_effect=AssertionError("must reject before market replay")):
                with self.assertRaisesRegex(ValueError,"outside retained pair root"):v.main()
            self.assertFalse(args.output.exists())
            args.output=base/"outside.json"
            inside=root/"precommit";inside.write_bytes(b"fixture")
            wrong=SimpleNamespace(**{**vars(args),"precommit":inside})
            with self.assertRaises(ValueError):v._external_paths(wrong)
            alias=base/"alias"
            try:alias.symlink_to(root,target_is_directory=True)
            except OSError:return # Windows standard users may not create links.
            args.output=alias/"alias-result.json"
            with self.assertRaises(ValueError):v._external_paths(args)
if __name__=="__main__":unittest.main(verbosity=2)
