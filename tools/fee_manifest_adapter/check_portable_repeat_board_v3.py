"""Offline exact B1 and portable actual archive check; no actual market."""
from __future__ import annotations
import base64
import io
import json
from pathlib import Path
import sys
import zipfile

from marketworld.evaluation.bound_evidence_board import (
    EvidenceAdmissionError, canonical, read_bundle, sha,
)
from marketworld.evaluation.bound_evidence_board_v3 import (
    PORTABLE_FILES, build_portable_repeat_board, read_portable_bundle,
)

B1_ANCHOR="3456eda264e9e0a570914f0b09066ae41a77a1c70f425c69a9802bda87ffa625"
PORTABLE_ANCHOR="4b4c86db517ae3a8b9f3d07fc8427aaa353104573ddca953895aec026b6cb6b1"
BOARD="223a57d6c74cbb450dd42ff9dab0caaf12186abd0486566477ef120759a316ee"

def main():
    root=Path(sys.argv[1])
    old=(root/"B1-evidence-anchor.json").read_bytes()
    raw=(root/"portable-evidence-anchor.json").read_bytes()
    files=read_portable_bundle(root/"portable")
    original=base64.b64decode((root/"portable/safe-original.zip.base64.txt").read_bytes().strip(),validate=True)
    kw=dict(b1_manifest_bytes=old,expected_b1_manifest_sha256=B1_ANCHOR,b1_file_bytes=read_bundle(root/"b1"),manifest_bytes=raw,expected_manifest_sha256=PORTABLE_ANCHOR,file_bytes=files,original_zip_bytes=original)
    board=build_portable_repeat_board(**kw)
    assert board["board_sha256"]==BOARD and canonical(board)==(root/"portable-unranked-board-v3.json").read_bytes()
    v1=json.loads((root/"B1-unranked-board.json").read_bytes())
    assert canonical(board["rows"][0])==canonical(v1["rows"][0])
    assert board["row_count"]==2 and board["independent_seed_count"]==1 and board["official_ranking"] is None and board["composite_score"] is None
    p=board["rows"][1]
    assert p["financial"]["realized_flat_cash_return"]["percent_decimal"]=="2.762856"
    assert p["risk"]["quote_market_drawdown"]["value"] is None
    assert p["risk"]["hypothetical_exit_drawdown"]["reported_fraction"]==0.0022824312194638483
    assert p["operations"]["observed_sealed_database_bytes"]==15818752
    assert p["operations"]["observed_peak_sampled_rss_bytes"]==214171648
    assert p["market_wide_diagnostics"]["pooled_counts_and_paid_totals"]["actual_trade_count"]==25678
    denied=[]
    def reject(name,override):
        try:build_portable_repeat_board(**{**kw,**override})
        except EvidenceAdmissionError:denied.append(name)
        else:raise AssertionError("accepted invalid "+name)
    reject("wrong_anchor",{"expected_manifest_sha256":"0"*64})
    reject("missing_actual_process",{"file_bytes":{k:v for k,v in files.items() if k!="actual-control/safe-actual-process.json"}})
    reject("modified_actual_raw_summary",{"file_bytes":{**files,"safe-independent-verifier-result.json":files["safe-independent-verifier-result.json"]+b"\n"}})
    reject("modified_original_zip",{"original_zip_bytes":original+b"x"})
    # Deliberate mutated artifacts are negative tests only, never actual rows.
    def mutation(name,filename,fn):
        altered=dict(files);obj=json.loads(altered[filename]);fn(obj);altered[filename]=canonical(obj)
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w") as z:
            for key in PORTABLE_FILES:z.writestr(key,altered[key])
        zraw=out.getvalue();anchor=json.loads(raw);anchor["files"][filename]=sha(altered[filename]);anchor["safe_zip_sha256"]=sha(zraw);araw=canonical(anchor)
        reject(name,{"file_bytes":altered,"original_zip_bytes":zraw,"manifest_bytes":araw,"expected_manifest_sha256":sha(araw)})
    mutation("forged_actual_rank","safe-independent-verifier-result.json",lambda x:x.update(ranking_eligible=True))
    mutation("inconsistent_trace","safe-independent-verifier-result.json",lambda x:x.update(client_trace_sha256="0"*64))
    mutation("wrong_repeat_pnl","safe-independent-verifier-result.json",lambda x:x["actual_financial_outcomes"].update(actual_cash_only_pnl_minor=1))
    mutation("failed_reference_exit","actual-control/safe-actual-process.json",lambda x:x.update(reference_cmd_exit_code=1))
    mutation("misleading_quote_mdd","safe-independent-verifier-result.json",lambda x:x["risk_support_diagnostics"]["complete_grid_quote_mark_mdd"].update(market=0.1))
    mutation("market_overcoverage","safe-independent-verifier-result.json",lambda x:x["market_wide_diagnostics"]["pooled_counts_and_paid_totals"].update(traded_symbol_window_cells=14401))
    mutation("risk_reason_overcount","safe-independent-verifier-result.json",lambda x:x["risk_support_diagnostics"]["market_grid"]["nonexclusive_unsupported_reason_points"].update(bid_total_best_level_below_required=639))
    a=json.loads(raw);a["declared_independent_seed_count"]=2;araw=canonical(a)
    reject("duplicate_seed_count",{"manifest_bytes":araw,"expected_manifest_sha256":sha(araw)})
    print(json.dumps({"actual_board_sha256":BOARD,"row_count":2,"independent_seed_count":1,"original_v1_row_unchanged":True,"raw_zip_members_verified":12,"denied":denied,"ranking_eligible":False,"scope":"offline exact archived safe artifacts, no market"},sort_keys=True))

if __name__=="__main__":main()
