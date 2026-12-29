"""Real loopback paged-window idle scheduling parity (transport fixture only).

No market, decision policy, new seed, formal local admission or 720/180 claim.
The shared real product /window, /decision and count-ACK routes are exercised
over TCP, with the old immediate path and exact trusted-local wait constant.
"""
from __future__ import annotations

import http.client
import json
import statistics
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from marketworld.scenarios.endogenous_local_participant import EndogenousLocalParticipantBridge
from marketworld.scenarios.http_decider import HTTPDecisionBridge
from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge

ROUNDS=12
IDLE_SECONDS=.35
PROTOCOL="marketworld-economic-window-v1"


class TrustedLocalTransportProbe(ProductPacedSessionBridge):
    _idle_window_wait_seconds=EndogenousLocalParticipantBridge._idle_window_wait_seconds


def connection(bridge):
    endpoint=urlsplit(bridge.url)
    return http.client.HTTPConnection(endpoint.hostname,endpoint.port,timeout=5)


def call(conn,bridge,method,path,body=None,auth=True):
    headers={"Authorization":"Bearer "+bridge.token} if auth else {}
    if body is not None:
        headers["Content-Type"]="application/json"
    conn.request(method,path,body=body,headers=headers)
    r=conn.getresponse()
    return r.status,r.read()


def make_bridge(root,local):
    cls=TrustedLocalTransportProbe if local else ProductPacedSessionBridge
    return cls(root,"economic-network-accounting-v2","1"*64,private_fill_paging_v1=True)


def ready_fixture(bridge):
    # Transport fixture only, not actual market readiness/history evidence.
    with bridge._lock:
        bridge._ready=True
        bridge.clock_anchor_ns=time.perf_counter_ns()


def run_variant(root,local):
    bridge=make_bridge(root,local)
    publish_ns={}
    expected_wire={}
    responses=[]
    latencies=[]
    errors=[]
    request_count=0
    client_ready=threading.Event()
    with bridge:
        ready_fixture(bridge)
        with bridge._lock:
            bridge._terminal_ack_required=True
        def client():
            nonlocal request_count
            conn=connection(bridge)
            try:
                client_ready.set()
                for n in range(1,ROUNDS+1):
                    while True:
                        status,raw=call(conn,bridge,"GET","/window")
                        request_count+=1
                        if status==204:
                            time.sleep(.025)
                            continue
                        assert status==200
                        arrived=time.perf_counter_ns()
                        assert raw==expected_wire[n] and json.loads(raw)["round"]==n
                        latencies.append((arrived-publish_ns[n])/1e6)
                        responses.append(raw)
                        break
                    body=json.dumps({"protocol":PROTOCOL,"round":n,"observed_revision":n,"actions":[]},
                                    separators=(",",":")).encode()
                    deadline=time.monotonic()+1.5
                    while True:
                        status,raw=call(conn,bridge,"POST","/decision",body)
                        if status==202:
                            assert json.loads(raw)["status"]=="received"
                            break
                        assert status==409 and time.monotonic()<deadline
                        time.sleep(.01)
                # Future or stale not-yet-served private continuation must fail.
                status,_=call(conn,bridge,"GET","/private-fills?snapshot_id=wrong&round=1&observed_revision=1&sequence=1&trade_index=0")
                assert status==409
                while True:
                    status,raw=call(conn,bridge,"GET","/window")
                    if status==204:
                        time.sleep(.025)
                        continue
                    assert status==200 and json.loads(raw)=={"terminal":"completed","completed_rounds":ROUNDS}
                    break
                # Real count ACK of this transport fixture only, not bound local
                # terminal-receipt-v2 or full-session ACK.
                status,_=call(conn,bridge,"POST",f"/terminal-ack?completed_rounds={ROUNDS}")
                assert status==200
            except BaseException as exc:
                errors.append(exc)
            finally:
                conn.close()
        t=threading.Thread(target=client,daemon=True)
        t.start()
        assert client_ready.wait(1)
        for n in range(1,ROUNDS+1):
            time.sleep(IDLE_SECONDS)
            bridge.freeze_fill_pages(n,n,n,[{"fills":[],"has_more":False,"next_sequence":n+1,"next_trade_index":0}])
            request={"protocol":PROTOCOL,"round":n,"observation":{"market_revision":n},"diagnostic_marker":"wire-fixture"}
            expected_wire[n]=json.dumps(request,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
            publish_ns[n]=time.perf_counter_ns()
            reply=HTTPDecisionBridge.decide_with_timeout(bridge,request,2.0)
            assert json.loads(reply)=={"protocol":PROTOCOL,"round":n,"observed_revision":n,"actions":[]}
        time.sleep(.05)
        assert HTTPDecisionBridge.finish(bridge,ROUNDS) is True
        t.join(5)
        assert not t.is_alive() and not errors, repr(errors)
        assert len(bridge.fill_coverage_trace)==ROUNDS
        assert all(x["first_page_served"] and x["continuation_pages_served"]==0 for x in bridge.fill_coverage_trace)
    return {"requests":request_count,"p50_publish_to_response_ms":statistics.median(latencies),
            "max_publish_to_response_ms":max(latencies)},responses


class LocalIdleWindowTests(unittest.TestCase):
    def test_actual_loopback_request_volume_and_wire_parity(self):
        self.assertEqual(ProductPacedSessionBridge._idle_window_wait_seconds,0.0)
        self.assertEqual(EndogenousLocalParticipantBridge._idle_window_wait_seconds,0.25)
        with tempfile.TemporaryDirectory(prefix="mw-window-wait-") as tmp:
            old,new=Path(tmp)/"old",Path(tmp)/"new"
            old.mkdir();new.mkdir()
            before,before_wire=run_variant(old,False)
            after,after_wire=run_variant(new,True)
        self.assertEqual(before_wire,after_wire)
        self.assertLess(after["requests"],before["requests"]/2)
        # No claim of universal latency performance from one fixture. Both
        # paths must still use the original actual two-second reply deadline.
        self.assertLess(after["max_publish_to_response_ms"],2000)
        print(json.dumps({"scope":"real-loopback-transport-only-no-market","rounds":ROUNDS,
                          "idle_seconds_per_round":IDLE_SECONDS,"legacy":before,"local":after,
                          "wire_bytes_equal":True,"count_ack_only":True},sort_keys=True),flush=True)

    def test_unauthorized_pre_ready_expired_and_close_wake(self):
        with tempfile.TemporaryDirectory(prefix="mw-window-wait-state-") as tmp:
            bridge=make_bridge(Path(tmp),True)
            with bridge:
                conn=connection(bridge)
                try:
                    self.assertEqual(call(conn,bridge,"GET","/window",auth=False)[0],401)
                    self.assertEqual(call(conn,bridge,"GET","/window")[0],204)
                    ready_fixture(bridge)
                    # An already expired pending decision is still inaccessible;
                    # the local wait only applies when pending is None.
                    with bridge._lock:
                        bridge._pending=b'{}'
                        bridge._deadline=time.monotonic()-1
                    self.assertEqual(call(conn,bridge,"GET","/window")[0],204)
                    with bridge._lock:
                        bridge._pending=None
                    # Spurious notifications cannot reset the fixed idle timeout.
                    stop=threading.Event()
                    def notify():
                        while not stop.wait(.01):
                            with bridge._lock:
                                bridge._lock.notify_all()
                    nt=threading.Thread(target=notify,daemon=True);nt.start()
                    started=time.perf_counter()
                    self.assertEqual(call(conn,bridge,"GET","/window")[0],204)
                    elapsed=time.perf_counter()-started
                    stop.set();nt.join(1)
                    self.assertLess(elapsed,.75) # scheduling overhead allowance
                    observed=[]
                    entered=threading.Event()
                    def idle_get():
                        c=connection(bridge)
                        try:
                            entered.set()
                            observed.append(call(c,bridge,"GET","/window")[0])
                        finally:
                            c.close()
                    worker=threading.Thread(target=idle_get,daemon=True);worker.start()
                    self.assertTrue(entered.wait(1))
                    time.sleep(.04)
                    bridge.close()
                    worker.join(1)
                    self.assertFalse(worker.is_alive())
                    self.assertEqual(observed,[410])
                finally:
                    conn.close()


if __name__=="__main__":
    unittest.main()
