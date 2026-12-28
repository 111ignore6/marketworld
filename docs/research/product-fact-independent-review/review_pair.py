"""Read-only comparison of original sanitized HTTP and direct native artifacts."""
import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

CONTROL_SHA="860823793041a48892e8ad4f965cb2aa53712cb0d6a68040e5bdd86b42433f29"
SELECTIVE_SHA="9bc7e8db23d02e11a7b6062a58c54f000ab6b4b1ef6d34c2a4c3d11d344ad8d7"
DIRECT_SHA="15c4503a2bf648aef72bc32932de833bc2a6da323873e71efb4e886190645f5a"
HEAD="3d3d62372dedb30d8da13854183c10a8849643fb"

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def parse(raw,expected):
    assert hashlib.sha256(raw).hexdigest()==expected
    b=raw; z=zipfile.ZipFile(io.BytesIO(b)); assert z.testzip() is None
    summary=json.loads(z.read("summary.json"));report=summary["report"];proof=report["product_proof"];trace=json.loads(z.read("entrant.json"))["trace"];seen=[json.loads(l) for l in z.read("entrant.fact.jsonl").splitlines()]
    journal=[json.loads(l) for l in z.read("market/private-product-journal.jsonl").splitlines()];prev="0"*64;factbound=[]
    for i,row in enumerate(journal,1):
     h=row.pop("sha256"); assert row["seq"]==i and row["prev"]==prev and digest(row)==h;prev=h
     if row["kind"]=="boundary" and "private_fact_sha256" in row["data"]: factbound.append(row["data"])
    assert prev==proof["journal"]["journal_sha256"] and len(journal)==proof["journal"]["rows"]
    assert [x["round"] for x in trace]==list(range(1,181))==[x["round"] for x in seen]
    assert [x["tick"] for x in trace]==list(range(121,301))==[x["tick"] for x in seen]
    packets=[x for x in seen if x["private_fact"] is not None];tpackets=[{"round":x["round"],"tick":x["tick"],"private_fact":x["private_physical_fact"]} for x in trace if "private_physical_fact" in x];assert packets==tpackets
    pub=[json.loads(l) for l in z.read("market/public-window-evidence.jsonl").splitlines()]; assert len(pub)==180
    t=report["live_operator_receipt"];assert t["before"]==t["after"]==t["request"]["boundary"];assert hashlib.sha256(b"".join(z.read("market/public-window-evidence.jsonl").splitlines(keepends=True)[:36])).hexdigest()==t["before"]["consumed_public_log_sha256"]
    term=json.loads(z.read("market/participant-result.json")); assert term==summary["participant_result"]
    reaction=[f for x in trace for f in x["own_fills"] if "physical-reduce-" in f.get("order_id","")];operator=json.loads(z.read("operator.json"))
    return {"sha256":hashlib.sha256(b).hexdigest(),"head":summary["source"],"platform":summary["platform"],"arm":summary["arm"],"prefix_count":summary["pre_d6_action_count"],"prefix_sha":summary["pre_d6_action_sha256"],"db_bytes":summary["database_bytes"],"market_chain_verified":summary["market_chain_verified"],"market":proof["market"],"journal":proof["journal"],"factbound":factbound,"fact_receipt":report.get("private_physical_fact_evidence"),"packet":packets,"public_pre_D6_sha":digest([r["public_window_sha256"] for r in pub[:36]]),"public_pre_D10_sha":digest([r["public_window_sha256"] for r in pub[:60]]),"public_all_sha":digest([r["public_window_sha256"] for r in pub]),"public_day6_news":trace[36]["public_news"],"public_day10_news":trace[60]["public_news"],"operator":operator,"receipt":t,"ledger":report["network_accounting"]["ledger_sha256"],"marked_return":report["research_metrics"]["total_return"],"executable":report["research_terminal_liquidation"]["full_liquidation_return"],"fully_executable":report["research_terminal_liquidation"]["fully_executable"],"decision_mode":report["product_mode"],"participant_terminal_ack":report["http_terminal_acknowledged"],"reaction":reaction,"wall":report["wall_seconds"]}

def compare(control_raw,selective_raw,direct_raw):
    c=parse(control_raw,CONTROL_SHA); t=parse(selective_raw,SELECTIVE_SHA)
    assert hashlib.sha256(direct_raw).hexdigest()==DIRECT_SHA
    with zipfile.ZipFile(io.BytesIO(direct_raw)) as z:
        assert z.testzip() is None
        direct=json.loads(z.read("fact-pair-result.json"))
    assert direct["status"]=="verified"
    assert c["head"]==t["head"]==HEAD
    assert c["platform"]==t["platform"]=="Windows"
    assert c["decision_mode"]==t["decision_mode"]=="simulator"
    assert c["participant_terminal_ack"] is t["participant_terminal_ack"] is True
    assert c["fully_executable"] is t["fully_executable"] is True
    assert c["market_chain_verified"] is t["market_chain_verified"] is True
    assert c["receipt"]["before"]==t["receipt"]["before"]
    assert c["prefix_count"]==t["prefix_count"]==31603
    assert c["prefix_sha"]==t["prefix_sha"]
    assert c["public_all_sha"]==t["public_all_sha"]
    assert c["ledger"]==t["ledger"]
    assert c["market"]["public_projection_sha256"]==t["market"]["public_projection_sha256"]
    assert c["public_day6_news"]==t["public_day6_news"]==[]
    assert c["public_day10_news"]==t["public_day10_news"]
    assert c["factbound"]==c["packet"]==[] and c["fact_receipt"] is None
    assert len(t["factbound"])==len(t["packet"])==1
    assert t["factbound"][0]["round"]==t["packet"][0]["round"]==37
    assert t["factbound"][0]["tick"]==t["packet"][0]["tick"]==157
    packet=t["packet"][0]["private_fact"]; fact=t["fact_receipt"]; rec=t["receipt"]
    assert packet==direct["rows"][1]["participant_private_packets"][0]["private_fact"]
    assert digest({k:v for k,v in packet.items() if k!="content_sha256"})==packet["content_sha256"]
    assert digest(packet)==fact["packet_sha256"]==t["factbound"][0]["private_fact_sha256"]
    assert digest(rec)==fact["acceptance_receipt_sha256"]
    assert rec["candidate_ledger_sha256"]==fact["candidate_ledger_sha256"]==t["ledger"]
    for current,old in zip((c,t),direct["rows"],strict=True):
        assert current["operator"][0]["request"]["command"]==current["receipt"]["command"]
        assert current["operator"][0]["request"]["request"]==current["receipt"]["request"]
        assert current["market"]["ledger_and_tape_replayed"] is True
        for key in current["market"]:
            if key!="complete_sealed_head_sha256":
                assert current["market"][key]==old["actual_tape"][key]
        assert current["ledger"]==old["ledger_sha256"]
        assert current["executable"]==old["valuation"]["full_liquidation_return"]
        assert current["marked_return"]==old["valuation"]["marked_return"]
        old_fills=old["reaction"]["reaction_fills"]
        own=current["reaction"]
        assert len(own)==len(old_fills)
        for f,g in zip(own,old_fills,strict=True):
            assert all(f[k]==g[k] for k in ("executed_at","instrument_id","price_ticks","quantity","trade_id"))
            assert f["order_id"]==g["sell_order_id"].removeprefix("entrant:")
    return {"status":"sanitized-evidence-independent-review-verified",
            "original_native_http_pair":True,"original_direct_pair":True,
            "raw_private_db_reverified_offline":False,
            "actual_HTTP_recipient_log_and_journal_match":True,
            "same_D5_state_and_pre_D6_tape":True,"same_180_public_economic_windows":True,
            "same_actual_semantic_tapes_as_direct_PR43":True,
            "control_first_sell_tick":c["reaction"][0]["executed_at"],
            "selective_first_sell_tick":t["reaction"][0]["executed_at"],
            "control_gross_minor":sum(f["price_ticks"]*f["quantity"] for f in c["reaction"]),
            "selective_gross_minor":sum(f["price_ticks"]*f["quantity"] for f in t["reaction"]),
            "executable_return_delta_bps":round(10000*(t["executable"]-c["executable"]),8),
            "control_raw_chain_head":c["market"]["complete_sealed_head_sha256"],
            "selective_raw_chain_head":t["market"]["complete_sealed_head_sha256"],
            "research_only":True,"ranking_eligible":False}

if __name__=="__main__":
    args=argparse.ArgumentParser(description=__doc__)
    for name in ("control","selective","direct"):
        args.add_argument(name,type=Path)
    a=args.parse_args()
    print(json.dumps(compare(a.control.read_bytes(),a.selective.read_bytes(),a.direct.read_bytes()),sort_keys=True))
