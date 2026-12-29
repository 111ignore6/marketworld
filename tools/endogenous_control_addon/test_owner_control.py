"""Owner add-on focused API/lifecycle fixtures; no exchange, native Job or market claim."""
from __future__ import annotations

from pathlib import Path,PureWindowsPath
import subprocess
import sys
import types
import threading
import unittest
from fastapi.testclient import TestClient
from marketworld.control.api import control_app
from owner_control_addon import (Activation,BridgeError,OwnerControl,Prepare,INDEX_VERSION,PREFIX,
    classify_safe_state,extend_app,local_absolute,new_view,validate_index,session_id)

TOKEN="fixture-token-1234567890"
A="a"*64
B="b"*64
SID="1"*32
def record(phase="prepared"):
    return {"version":INDEX_VERSION,"session_id":SID,"request_sha256":"c"*64,"manifest_sha256":"d"*64,
        "seed":123,"phase":phase,"precommit_sha256":A if phase in {"prepared","start-issued"} else None,
        "activation_sha256":B if phase in {"prepared","start-issued"} else None}

def safe(state="owner-session-running"):
    return {"version":"marketworld-owner-local-participant-status-v1","status":state,
        "precommit_sha256":A,"activation_sha256":B,
        "scope":"owner-local-trusted-process-not-hostile-sandbox",
        "ranking_eligible":False,"score_eligible":False,"blind_seed":False,"selector_verified":False,
        "independent_policy_selection":"not-verified-arbitrary-owner-agent",
        "actual_terminal_ack":False,"independent_actual_settlement_verified":False,
        "credential_cleanup_verified":False,"owner_stop_requested":False}

class FakeBridge:
    def __init__(self):self.closed=False;self.prepares=[]
    def list(self):return [self.status(SID)]
    def prepare(self,payload):self.prepares.append(payload);return {"session_id":SID,"state":"preparing"}
    def status(self,sid):
        if sid!=SID:raise BridgeError(404,"owner-session-not-found")
        return new_view(sid,"prepared",record())
    def start(self,sid,payload):
        if payload.precommit_sha256!=A:raise BridgeError(409,"activation-identity-mismatch")
        return new_view(sid,"starting",record("start-issued"))
    def stop(self,sid,payload):return new_view(sid,"running",record("start-issued"))
    def result(self,sid):raise BridgeError(409,"verified-owner-result-not-available")
    def shutdown(self):self.closed=True

class OwnerApiTests(unittest.TestCase):
    def test_real_legacy_router_auth_redaction_and_additive_contract(self):
        # No registry methods invoked except manual health; old routes remain.
        existing=control_app(types.SimpleNamespace(),token=TOKEN)
        before=set(existing.openapi()["paths"])
        bridge=FakeBridge()
        app=extend_app(existing,bridge,TOKEN)
        self.assertEqual(set(app.openapi()["paths"])-before,
            {PREFIX,PREFIX+"/{sid}",PREFIX+"/{sid}/start",PREFIX+"/{sid}/stop",
             PREFIX+"/{sid}/artifacts",PREFIX+"/{sid}/result"})
        with TestClient(app,client=("127.0.0.1",50000)) as client:
            header={"Authorization":"Bearer "+TOKEN}
            for url in (PREFIX,PREFIX+"/"+SID,PREFIX+"/"+SID+"/artifacts",PREFIX+"/"+SID+"/result"):
                self.assertEqual(client.get(url).status_code,401)
            for url,body in ((PREFIX,{"request_id":"x","seed":1,"manifest_path":"C:\\my-private-agent.json"}),
                (PREFIX+"/"+SID+"/start",{"precommit_sha256":A,"activation_sha256":B}),
                (PREFIX+"/"+SID+"/stop",{"precommit_sha256":A,"activation_sha256":B})):
                self.assertEqual(client.post(url,json=body).status_code,401)
            self.assertEqual(client.get("/control/health",headers=header).json()["scheduler"],"manual")
            invalid=client.post(PREFIX,headers=header,json={"request_id":"r","seed":1,
                "manifest_path":"C:\\private-secret-manifest.json","unexpected":"private-secret-value"})
            self.assertEqual(invalid.status_code,422)
            self.assertEqual(invalid.json(),{"detail":"invalid-owner-request"})
            self.assertNotIn("private-secret",invalid.text)
            result=client.post(PREFIX,headers=header,json={"request_id":"x","seed":1,"manifest_path":"C:\\manifest.json"})
            self.assertEqual(result.status_code,202);self.assertNotIn("manifest.json",result.text)
            status=client.get(PREFIX+"/"+SID,headers=header)
            self.assertEqual(status.headers["cache-control"],"no-store")
            self.assertEqual(status.json()["state"],"prepared")
            bad=client.post(PREFIX+"/"+SID+"/start",headers=header,json={"precommit_sha256":"f"*64,"activation_sha256":B})
            self.assertEqual(bad.status_code,409)
            self.assertEqual(client.get(PREFIX+"/"+SID+"/result",headers=header).status_code,409)
            self.assertEqual(client.get(PREFIX+"/"+SID+"/artifacts/private-session.json",headers=header).status_code,404)
            self.assertIsNone(client.get(PREFIX+"/"+SID+"/artifacts",headers=header).json()["verified_result"])
        self.assertTrue(bridge.closed)
        with TestClient(app,client=("192.0.2.1",50000)) as remote:
            self.assertEqual(remote.get(PREFIX,headers={"Authorization":"Bearer "+TOKEN}).status_code,403)

class OwnerStateTests(unittest.TestCase):
    def test_local_path_policy_and_id(self):
        for raw in ("C:\\agent\\manifest.json","D:\\my agent\\manifest.json"):
            self.assertTrue(local_absolute(PureWindowsPath(raw)))
        for raw in ("..\\x","C:relative.json","C:\\a\\..\\b","\\\\server\\share\\manifest.json","C:\\x.json:stream"):
            self.assertFalse(local_absolute(PureWindowsPath(raw)))
        self.assertEqual(session_id("same"),session_id("same"))
        self.assertNotEqual(session_id("same"),session_id("different"))
        validate_index(record(),SID)
        with self.assertRaises(BridgeError):validate_index({**record(),"session_id":"evil"},SID)
    def test_exit_alone_cannot_complete_or_adopt(self):
        r=record("start-issued")
        self.assertEqual(classify_safe_state(safe(),r,True,0),"interrupted-unverified")
        self.assertEqual(classify_safe_state(safe(),r,False,None),"unowned-active-observation")
        claim=safe("owner-session-independently-replayed-unranked")
        with self.assertRaises(BridgeError):classify_safe_state(claim,r,True,0)
        claim.update(actual_terminal_ack=True,independent_actual_settlement_verified=True,
            credential_cleanup_verified=True,independent_result_sha256="e"*64)
        self.assertEqual(classify_safe_state(claim,r,True,0),"completion-proof-pending")
        with self.assertRaises(BridgeError):classify_safe_state({**claim,"precommit_sha256":"f"*64},r,True,0)
        stopped=safe("owner-session-stopped-retained")
        with self.assertRaises(BridgeError):classify_safe_state(stopped,r,True,1)
        self.assertEqual(classify_safe_state({**stopped,"owner_stop_requested":True},r,True,1),"stopped-retained")
    def test_real_fixture_process_exit_zero_no_result_no_resume(self):
        # Test actual OwnerControl start/stop guards with a real external process,
        # not the real Windows package/market/ACL. Native adapter assertions are
        # covered separately once the opt-in addon receives a native smoke.
        class PathFixture:
            def __truediv__(self,k):return self
            def exists(self):return False
        c=OwnerControl.__new__(OwnerControl);c.lock=threading.RLock();c.closed=False;c.processes={}
        c.index=Path.cwd();c.h=types.SimpleNamespace(_clean_env=lambda:{})
        c.runner=types.SimpleNamespace(load=lambda *a:None,child_args=lambda *a:[])
        current=record()
        def write(r):
            nonlocal current
            current=r
        c.get_record=lambda sid:current
        c.write_record=write;c._idle=lambda **k:None;c._own_root=lambda sid:PathFixture()
        c.root=lambda sid:PathFixture()
        launches=[]
        def command(mode,*args):
            launches.append(mode)
            return [sys.executable,"-I","-B","-c","raise SystemExit(0)"]
        c.command=command
        with self.assertRaises(BridgeError):c.start(SID,Activation(precommit_sha256="f"*64,activation_sha256=B))
        self.assertEqual(launches,[])
        view=c.start(SID,Activation(precommit_sha256=A,activation_sha256=B))
        self.assertEqual(view["state"],"starting");self.assertEqual(current["phase"],"start-issued")
        p=c.processes[SID][1];self.assertEqual(p.wait(timeout=10),0)
        c._safe_and_pre=lambda r:(PathFixture(),{},None)
        self.assertEqual(c.status(SID)["state"],"interrupted-unverified")
        with self.assertRaises(BridgeError):c.start(SID,Activation(precommit_sha256=A,activation_sha256=B))
        with self.assertRaises(BridgeError):c.stop(SID,Activation(precommit_sha256="f"*64,activation_sha256=B))
        self.assertEqual(launches,["run"])

if __name__=="__main__":unittest.main()
