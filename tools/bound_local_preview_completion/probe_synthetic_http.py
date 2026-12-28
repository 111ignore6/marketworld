"""One real loopback route diagnostic with dummy typed cuts; NEVER a market.

Reuse the earlier no-market fixture for its synthetic prepared base only. One
actual hold POST, manually staged terminal (not 180 runs or independent replay).
No DB/genesis/market generator, no real seed draw, no external model, no rank.
"""
from __future__ import annotations
import copy,json,time,threading,tempfile
from pathlib import Path
from marketworld.scenarios.bound_local_preview_admission_v1 import (
    LocalCompletionSessionBridge,FrozenLocalCompletionAdmission
)
from marketworld.scenarios.bound_local_preview_completion_v1 import (
    CONTRACT,PROFILE,POLICY,INITIAL,CompletionRejected,canonical,digest,raw_sha,
    derive_local_admission_records
)
from bound_admission_sdk import HTTP, BoundAdmissionSDK
from no_market_sdk_probe import synthetic_genesis, make_cut, rejected

def run():
    base=synthetic_genesis()
    co,a=derive_local_admission_records(
        base_contract_bytes=base.public_contract_core_bytes,base_contract_sha256=base.public_contract_core_sha256,
        base_admission_bytes=base.admission_envelope_bytes,base_admission_sha256=base.admission_commitment,
        base_transport_bytes=base.transport_identity_bytes,base_transport_sha256=base.transport_commitment)
    expected=FrozenLocalCompletionAdmission(co,raw_sha(co),a,raw_sha(a))
    with tempfile.TemporaryDirectory(prefix="mw-local-bound-synthetic-") as temp:
        root=Path(temp)
        assert rejected(lambda:LocalCompletionSessionBridge(root,base,
            FrozenLocalCompletionAdmission(co,base.public_contract_core_sha256,a,raw_sha(a))))
        bridge=LocalCompletionSessionBridge(root,base,expected)
        h={"reference_history":[{"day":i} for i in range(-120,0)],"traded_history":[],
           "history_sessions":120,"basis":{"synthetic":True}}
        bridge.history_view={**h,"history_sha256":digest(h)}
        bridge.set_operator_phase("history");bridge.set_operator_phase("waiting_ready")
        ACCOUNT={"cash_minor":INITIAL,"reserved_cash_minor":0,"available_cash_minor":INITIAL,"positions":[]}
        with bridge:
            http=HTTP(bridge.url,bridge.token)
            try:
                code,contract=http.call("/contract",auth=False)
                assert code==200 and contract["version"]==CONTRACT
                assert contract["admission_envelope"]["qualification_only"] is False
                assert contract["terminal_completion_profile"]==POLICY
                assert contract["admission_commitment"]==expected.admission_commitment
                assert contract["public_contract_core_sha256"]==expected.public_contract_core_sha256
                old=BoundAdmissionSDK(bridge.url,bridge.token,base.transport_commitment,
                                      expected.admission_commitment,expected.public_contract_core_sha256)
                try:assert rejected(lambda:old._contract(contract))
                finally:old.close()
                code,hist=http.call("/history",auth=False)
                assert code==200 and hist["admission_commitment"]==expected.admission_commitment
                headers={"X-MarketWorld-Bound-Fee":"v2","X-MarketWorld-Transport-Commitment":base.transport_commitment,
                         "X-MarketWorld-Terminal-Ack":"v1","X-MarketWorld-Admission":base.admission_commitment,
                         "X-MarketWorld-Contract-Core":base.public_contract_core_sha256}
                wrong_ready=http.call("/ready","POST",extra=headers)[0];assert wrong_ready==409
                assert not bridge._ready
                headers.update({"X-MarketWorld-Admission":expected.admission_commitment,
                                "X-MarketWorld-Contract-Core":expected.public_contract_core_sha256})
                code,ready=http.call("/ready","POST",extra=headers)
                assert code==200 and ready["status"]=="ready" and ready["admission_commitment"]==expected.admission_commitment
                bridge.set_operator_phase("formal_windows")
                bridge.clock_anchor_ns=time.perf_counter_ns()
                bridge.market_feed=[{"logical_tick":121,"market_revision":4,"projection_sha256":"e"*64}]
                fields=bridge.freeze_bound_fee_pages(1,[make_cut(base,(1,0),(9,0),False,(),cash=INITIAL,paid=0,remainder=0)])
                request={"protocol":"marketworld-economic-window-v1","round":1,"tick":121,
                    "market_window":1,"plan_commitment":base.genesis.core.expected_core_sha256,
                    "observation":{"market_revision":4,"account":ACCOUNT},"max_actions":16,**fields}
                accepted=[];errors=[]
                def decide():
                    try:accepted.append(bridge.decide_with_timeout(request,2.0))
                    except BaseException as exc:errors.append(type(exc).__name__)
                worker=threading.Thread(target=decide);worker.start()
                try:
                    w=http.wait("/window",timeout=1)
                    assert w["admission_commitment"]==expected.admission_commitment and w["round"]==1
                    assert w["execution_updates"]["fills"]==[] and w["execution_updates"]["has_more"] is False
                    hold={"protocol":"marketworld-economic-window-v1","round":1,"observed_revision":4,"actions":[]}
                    code,result=http.call("/decision","POST",hold)
                    assert code==202 and result=={"status":"received"}
                    retry=http.call("/decision","POST",hold);assert retry==(202,{"status":"already_received"})
                finally:worker.join(3)
                assert not errors and len(accepted)==1 and json.loads(accepted[0])==hold
                with bridge._lock:
                    # This is an explicit transport-only fixture shortcut, NOT actual 180 calls.
                    bridge._round=180;bridge._last_accepted_key=("marketworld-economic-window-v1",180,4)
                bridge.set_operator_phase("sealing");bridge.set_operator_phase("independent_engine_replay")
                bridge.set_operator_phase("independent_paid_risk_replay")
                bridge.prepare_bound_terminal([make_cut(base,(9,0),(13,0),False,(),head=12,tick=841,revision=9,cash=INITIAL,paid=0,remainder=0)])
                settlement={"initial_cash_minor":INITIAL,"settled_cash_minor":INITIAL,"settled_cash_change_minor_not_pnl":0,
                    "positions":{},"holdings_flat":True,"orders_flat":True,"fully_flat":True,"forced_liquidation_performed":False,
                    "actual_cash_only_pnl_minor":0,"actual_cash_only_return":0.0,"paid_fee_minor":0,"fee_remainder":0}
                body={**bridge.terminal_transport_fields(),"actual_account":ACCOUNT,"actual_final_tick":841,
                    "actual_mark_valuation":{"equity_minor":INITIAL},"actual_terminal_settlement":settlement,
                    "own_orders":[],"status":"bound-local-preview-independently-replayed",
                    "terminal_completion_profile":PROFILE,"completed_rounds":180,"market_windows":720,
                    "ranking_eligible":False,"score_eligible":False,"full_hour_completed":False,
                    "full_logical_session_completed":True,"recovery_verified":True}
                # Synthetic summary deliberately not from a replay. Only test local wire gate.
                audit={"verified_cut_count":181,"verified_own_receipts":0,"positive_paid_receipts":0,
                       "active_own_receipts":0,"passive_own_receipts":0,"actual_entrant_paid_fee_minor":0,
                       "actual_entrant_remainder":0,"actual_system_fee_minor":17,
                       "independent_terminal_fee_state_sha256":"a"*64,"own_receipts_sha256":digest([])}
                assert rejected(lambda:bridge.set_actual_terminal(body))
                bad=copy.deepcopy(body);bad["actual_account"]["cash_minor"]-=1
                assert rejected(lambda:bridge.set_local_terminal(bad,independent_receipts=[],independent_paid_audit=audit))
                outcome=bridge.set_local_terminal(body,independent_receipts=[],independent_paid_audit=audit)
                assert outcome["category"]=="no-own-fills" and outcome["actual_own_paid_fee_minor"]==0
                assert rejected(bridge.actual_local_host_completion_after_ack)
                bridge.set_operator_phase("terminal_ready")
                finished=[]
                fin=threading.Thread(target=lambda:finished.append(bridge.finish(180)));fin.start()
                try:
                    terminal=http.wait("/terminal",timeout=3)
                    assert terminal["execution_outcome"]==outcome
                    td=terminal["terminal_receipt_sha256"]
                    assert http.call("/terminal-ack?completed_rounds=180&terminal_sha256="+"0"*64,"POST")[0]==409
                    code,ack=http.call("/terminal-ack?completed_rounds=180&terminal_sha256="+td,"POST")
                    assert code==200 and ack=={"status":"acknowledged","terminal_receipt_sha256":td}
                finally:fin.join(6)
                assert finished==[True]
                host=bridge.actual_local_host_completion_after_ack()
                assert host["status"]=="completed-local-preview-unranked" and host["qualification_only"] is False
                assert host["execution_outcome"]==outcome
            finally:http.close()
    return {"scope":"one actual Linux local HTTP loopback with dummy prepared base, one synthetic hold decision; manually staged final coordinates and synthetic paid audit, no actual market/DB/180-round/replay/qualification",
            "old_contract_rejected":True,"old_ready_status":wrong_ready,"actual_hold_status":202,
            "actual_exact_retry_status":202,"fake_cash_rejected":True,"missing_ack_rejected":True,
            "wrong_ack_status":409,"actual_ack_status":200,"local_outcome_category":outcome["category"],
            "ranking_eligible":False,"score_eligible":False}
if __name__=="__main__":
    print(json.dumps(run(),sort_keys=True))
