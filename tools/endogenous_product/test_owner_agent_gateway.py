"""Pure/equivalence and real local JSONL child checks; not market acceptance."""
from __future__ import annotations
import importlib.util
import io
import json
import os
from unittest.mock import patch
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("owner_agent_gateway",HERE/"owner_agent_gateway.py")
g=importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

class GatewayTests(unittest.TestCase):
    def test_duplicate_nonfinite_refused(self):
        for raw in (b'{"a":1,"a":2}',b'{"a":NaN}'):
            with self.subTest(raw=raw),self.assertRaises(ValueError):g.parse(raw)
    def test_exact_round_and_bounded_reply(self):
        def read(raw):
            return g.read_actions(types.SimpleNamespace(stdout=io.BytesIO(raw)),1)
        self.assertEqual(read(g.canonical({"version":g.PROTOCOL,"round":1,"actions":[]})+b"\n"),[])
        for raw in (b'',b'x'*(g.MAX_REPLY+1),b'{"version":"marketworld-owner-agent-jsonl-v1","round":true,"actions":[]}\n',
                    b'{"version":"marketworld-owner-agent-jsonl-v1","round":2,"actions":[]}\n',
                    b'{"version":"marketworld-owner-agent-jsonl-v1","round":1,"actions":[null]}\n'):
            with self.subTest(raw=raw[:100]),self.assertRaises(ValueError):read(raw)
    def test_bearer_and_commitments_never_in_external_agent_environment(self):
        with patch.dict(os.environ,{"MW_PRODUCT_ENTRANT_TOKEN":"secret-test-token",
            "mw_product_expected_transport_commitment":"private-commitment",
            "MW_LOCAL_NATIVE_HOST_CHILD":"1","PATH":"public-path"},clear=True):
            self.assertEqual(g.env_for_agent(),{"PATH":"public-path"})
    def test_external_child_exit_and_malformed_reply_is_not_hold(self):
        p=subprocess.Popen([sys.executable,"-I","-B","-c","raise SystemExit(9)"],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        try:
            with self.assertRaises(ValueError):g.read_actions(p,1)
            self.assertEqual(p.wait(timeout=10),9)
        finally:
            p.stdin.close();p.stdout.close()
            if p.poll() is None:p.kill();p.wait()
    def test_external_process_open_buy_sell_terminal(self):
        p=subprocess.Popen([sys.executable,"-I","-B",str(HERE/"owner_agent_example.py")],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        try:
            g.send(p,"open",{"local_scope":"test-no-market"})
            q={"instrument_id":"F01","trading_halted":False,"best_ask":[1000,100],"best_bid":[1100,100]}
            def window(n,positions):return {"window":{"round":n,"observation":{"instruments":[q],"account":{"positions":positions}}}}
            g.send(p,"window",window(1,[]))
            self.assertEqual(g.read_actions(p,1),[{"kind":"submit","order_id":"owner-example-buy","instrument_id":"F01",
                "side":"buy","price_ticks":1000,"quantity":10}])
            g.send(p,"window",window(2,[{"instrument_id":"F01","available_quantity":10}]))
            action=g.read_actions(p,2)[0]
            self.assertEqual((action["side"],action["quantity"],action["price_ticks"]),("sell",10,1100))
            g.send(p,"terminal",{});p.stdin.close()
            self.assertEqual(p.wait(timeout=10),0)
        finally:
            if p.poll() is None:p.kill();p.wait()
            p.stdout.close()
    def test_owner_executable_manifest_on_windows(self):
        if sys.platform!="win32":self.skipTest("native executable identity")
        exe=str(Path(sys.executable).absolute());sample=str(HERE/"owner_agent_example.py")
        m={"version":g.VERSION,"argv":[exe,"-I","-B",sample],
            "files":{exe:g.sha_file(Path(exe)),sample:g.sha_file(Path(sample))}}
        self.assertEqual(g.validate_manifest(g.canonical(m)),m)
        m["files"][sample]="0"*64
        with self.assertRaises(ValueError):g.validate_manifest(g.canonical(m))

class OwnerGateTests(unittest.TestCase):
    def setUp(self):
        spec=importlib.util.spec_from_file_location("operator_local_product",HERE/"operator_local_product.py")
        self.r=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.r)
        self.a=types.SimpleNamespace(precommit_sha256="a"*64,activation_sha256="b"*64)
    def test_stale_forged_gate_refusal(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);path=root/"private-stop-or-complete.json";path.write_bytes(b"{}")
            acl=types.SimpleNamespace(no_reparse=lambda p:None)
            def probe(raw):
                return types.SimpleNamespace(_protected_record=lambda *args:("validated-shape",raw))
            self.assertEqual(self.r.gate_decision(self.a,probe(self.r.gate_record(self.a,"stop")),root,acl,"owner"),"stop")
            self.assertEqual(self.r.gate_decision(self.a,probe(self.r.gate_record(self.a,"complete")),root,acl,"owner"),"complete")
            for raw in ({},self.r.gate_record(types.SimpleNamespace(precommit_sha256="f"*64,activation_sha256="b"*64),"stop"),
                self.r.gate_record(self.a,"forged"),{**self.r.gate_record(self.a,"stop"),"unexpected":True}):
                with self.subTest(raw=raw),self.assertRaises(ValueError):
                    self.r.gate_decision(self.a,probe(raw),root,acl,"owner")
    @unittest.skipUnless(sys.platform=="win32","native Windows atomic no-replace rename")
    def test_one_stop_or_complete_winner_duplicate_idempotence(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            acl=types.SimpleNamespace(no_reparse=lambda p:None,read_acl=lambda *a,**k:None,
                inherited_file_acl_ok=lambda *a:True)
            h=types.SimpleNamespace(native=lambda:None,record=lambda p,r:p.write_bytes(g.canonical(r)),
                _protected_record=lambda p,*a:("validated-shape",g.parse(p.read_bytes())))
            self.assertEqual(self.r.claim_gate(self.a,h,root,acl,"owner","stop"),"stop")
            self.assertEqual(self.r.claim_gate(self.a,h,root,acl,"owner","stop"),"stop")
            self.assertEqual(self.r.claim_gate(self.a,h,root,acl,"owner","complete"),"stop")
            # Actual Win32 rename of new file to occupied destination fails.
            other=root/"different.tmp";other.write_bytes(b"different")
            with self.assertRaises(FileExistsError):os.rename(other,root/"private-stop-or-complete.json")
            self.assertEqual(self.r.gate_decision(self.a,h,root,acl,"owner"),"stop")

if __name__=="__main__":unittest.main()
