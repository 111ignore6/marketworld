"""No market. Test real negotiated terminal timeout and exact retention helper."""
import hashlib,json,pathlib,sys,tempfile,time
from marketworld.scenarios.paced_http_full_runtime import finish_with_retention,retain_terminal_failure
from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge
from marketworld.scenarios.http_decider import HTTPTerminalAckTimeout,TERMINAL_ACK_TIMEOUT_SECONDS

def arm(root, enabled):
    bridge=ProductPacedSessionBridge(root,"economic-world-v1","a"*64,terminal_receipt_v2=True)
    with bridge:
        with bridge._lock:
            bridge._round=180;bridge._ready=True;bridge._terminal_ack_required=True
            bridge._last_accepted_key=("marketworld-economic-window-v1",180,42)
        check=[];start=time.monotonic()
        try:
            r=finish_with_retention(bridge,check.append,enabled)
        except HTTPTerminalAckTimeout:
            assert not enabled
            r="raised-missing-ack"
        elapsed=time.monotonic()-start
        assert check==[TERMINAL_ACK_TIMEOUT_SECONDS]
        assert elapsed>=TERMINAL_ACK_TIMEOUT_SECONDS-.05
        assert not bridge._terminal_acknowledged
    return r,elapsed
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td);default=root/"legacy";default.mkdir();opt=root/"retained";opt.mkdir()
    old,old_seconds=arm(default,False);new,new_seconds=arm(opt,True)
    assert old=="raised-missing-ack" and new is False
    assert not list(default.glob("*.json"))
    fixture={"terminal_ack":False,"recovery_verified":True,"full_logical_session_completed":True,"score_eligible":False,"ranking_eligible":False,"private_fixture":"not real market"}
    retain_terminal_failure(opt,fixture)
    p=opt/"private-terminal-failure-evidence.json";raw=p.read_bytes()
    result=json.loads(raw);assert result["terminal_ack"] is False and result["score_eligible"] is False and result["ranking_eligible"] is False
    assert result["retention_protocol"]=="terminal-failure-private-v1" and result["private_fixture"]=="not real market"
    for altered in [fixture,{**fixture,"terminal_ack":True},{**fixture,"recovery_verified":False},{**fixture,"full_logical_session_completed":False}]:
        try:retain_terminal_failure(opt,altered)
        except RuntimeError:pass
        else:raise AssertionError("invalid or duplicate retention accepted")
        assert p.read_bytes()==raw
    assert not (opt/"public-result.json").exists() and not (opt/"full-evidence.json").exists()
    out={"scope":"real loopback server with synthetic terminal state, no market or actual replay; fixture retention only","old_timeout_seconds":old_seconds,"new_timeout_seconds":new_seconds,"same_negotiated_deadline":TERMINAL_ACK_TIMEOUT_SECONDS,"legacy_raised":True,"optin_false":True,"private_evidence_sha256":hashlib.sha256(raw).hexdigest(),"no_public_result":True,"duplicate_invalid_rejected":True}
    pathlib.Path(sys.argv[1]).write_text(json.dumps(out,indent=2),encoding="utf8");print(json.dumps(out))
