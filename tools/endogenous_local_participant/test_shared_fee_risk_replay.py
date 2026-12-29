"""Actual short sealed 20/100 engineering paid+risk parity, not economic qualification.

120 sequential history advances (background quotes every fourth tick) and 24
formal windows with deterministic real background orders/trades. HOLD vs active
probe (not entrant A). Explicit fixture-only decision-count override of the
actual live-paid audit for six formal decisions; all actual page/receipt/cut,
sealed DB, risk replay, all-account fee and market validators remain real.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import statistics
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from marketworld.evaluation import intraday_bound_quote_risk_v2 as risk_mod
from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2
from marketworld.evaluation.intraday_bound_quote_risk_v2 import (
    BoundQuoteRiskPolicyV2, replay_fee_bound_quote_risk_v2, risk_execution_identity,
)
from marketworld.evaluation.intraday_independent_valuation_research import digest
from marketworld.market.models import Side
from marketworld.participants.bound_fee_live_projection import BoundFeeLiveProjection
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios import bound_operator_runtime as host
from marketworld.scenarios.bound_formal_engine import DurableCut, FormalFinal
from marketworld.storage.fee_execution_init import PreparedFeeExecution, initialize_fee_execution_v2
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.terminal_compaction import compact_completed_hybrid
from marketworld.storage.v10_init import InitManifest

HISTORY = 120
FORMAL = 24
END = HISTORY + FORMAL
DECISIONS = FORMAL // 4


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def make_context(active):
    instruments = [{"instrument_id":f"F{i+1:02d}", "name":f"fixture {i+1}",
                    "initial_price_ticks":1000+10*i} for i in range(20)]
    participants = [{"participant_id":"entrant","cash_minor":100_000_000}]
    participants.extend(
        {"participant_id":f"actor-{i:02d}-{j}", "cash_minor":10_000_000,
         "positions":{f"F{i+1:02d}":10_000}}
        for i in range(20) for j in range(5)
    )
    manifest = FeePolicyInitManifestV2(
        schema_version=2, fee_policy="account-carry-fee-v1",
        genesis=InitManifest.model_validate({
            "run_id": f"shared-trace-fixture-{active}", "seed": 17, "duration_ticks": END+1,
            "fee_bps": 5, "equity_sample_interval_ticks": 1,
            "instruments": instruments, "participants": participants,
        }),
    )
    raw=canonical_manifest(manifest)
    plan=hashlib.sha256(b"synthetic exact protected engineering plan").hexdigest()
    source=hashlib.sha256(b"synthetic exact protected engineering source").hexdigest()
    edition=canonical_edition(build_fee_execution_edition(
        manifest,economic_plan_sha256=plan,actual_source_sha256=source))
    args=dict(manifest_bytes=raw,edition_bytes=edition,
              expected_edition_sha256=hashlib.sha256(edition).hexdigest(),
              expected_economic_plan_sha256=plan,expected_actual_source_sha256=source)
    return PreparedFeeExecution(**args),args


def fixture(path, active):
    context,args=make_context(active)
    tokens=initialize_fee_execution_v2(path,codec="zstd-9",**args)["participant_tokens"]
    rid=context.config.run_id
    pages=[]; cursor=(1,0); traded=0; own_fills=0
    rest={}; own_rest=None; held=0
    with open_hybrid_manager(path,checkpoint_zstd_buffered=True) as manager:
        all_principals={pid:manager.authenticate(rid,token) for pid,token in tokens.items()}
        entrant=all_principals["entrant"]
        live=BoundFeeLiveProjection(manager,context,entrant)
        def current():
            run=manager.get_run(rid)
            seq=manager._store.timeline_head_sequence(rid)
            row=manager._store.timeline_record(rid,seq,include_trades=False)
            return DurableCut(run.current_tick,seq,row["event_hash"].hex(),run.market_revision)
        def pay_cut():
            nonlocal cursor
            group=host._pages(live,entrant,current(),cursor)
            pages.append(group)
            cursor=group[-1].next_cursor
        def submit(who,oid,symbol,side,price,qty):
            nonlocal traded
            r=manager.submit_order(all_principals[who],oid,oid,symbol,side,price,qty)
            check(r.accepted,"fixture actual order rejected")
            traded+=len(r.trades)
            return r
        for tick in range(1,END+2):
            manager.advance_run(rid,tick)
            if tick==END+1:
                pay_cut();break
            if tick<=HISTORY and tick%4:
                continue
            for i in range(20):
                sym=f"F{i+1:02d}"; px=1000+10*i+(tick%7)
                if sym in rest:
                    for who,oid in rest[sym]:
                        manager.cancel_order(all_principals[who],f"cancel-{tick}-{oid}",oid)
                # All five background accounts participate over the rotating roles.
                roles=[f"actor-{i:02d}-{(j+tick)%5}" for j in range(5)]
                b=f"bid-{tick}-{i}";a=f"ask-{tick}-{i}"
                submit(roles[0],b,sym,Side.BUY,px-2,100)
                submit(roles[1],a,sym,Side.SELL,px+2,100)
                submit(roles[2],f"takeb-{tick}-{i}",sym,Side.BUY,px+2,10)
                submit(roles[3],f"takes-{tick}-{i}",sym,Side.SELL,px-2,10)
                rest[sym]=[(roles[0],b),(roles[1],a)]
            if tick>HISTORY and (tick-HISTORY-1)%4==0:
                pay_cut()
                if active:
                    # Real immediately executable fills, an own recent print
                    # while flat, a second held symbol and a passive order.
                    p0=1000+tick%7; p1=1010+tick%7
                    for side,px in ((Side.BUY,p0+2),(Side.SELL,p0-2)):
                        own_fills+=len(submit("entrant",f"own-{tick}-{side.value}","F01",side,px,5).trades)
                    if held:
                        own_fills+=len(submit("entrant",f"own2-sell-{tick}","F02",Side.SELL,p1-2,held).trades);held=0
                    else:
                        own_fills+=len(submit("entrant",f"own2-buy-{tick}","F02",Side.BUY,p1+2,5).trades);held=5
                    if own_rest is not None:
                        manager.cancel_order(entrant,f"cancel-own-{tick}",own_rest)
                    own_rest=f"own-rest-{tick}"
                    submit("entrant",own_rest,"F03",Side.BUY,1,1)
        final=FormalFinal(current(),stream_state_fingerprint(manager.get_run(rid)),b"",b"")
    check(len(pages)==DECISIONS+1 and traded>0 and own_fills==(18 if active else 0),"fixture trade/page coverage")
    seal_hybrid_hot(path,rid,through_sequence=final.cut.head_sequence,codec="zstd-9",
                    omit_chain_hashes=True,compact_hex_identifiers=True,reference_trade_order_ids=True)
    compact_completed_hybrid(path,rid,expected_head=final.cut.head_sequence)
    return context,tokens["entrant"],tuple(pages),final,traded,own_fills


def replay(path, context, token, pages, final, shared):
    policy=BoundQuoteRiskPolicyV2(HISTORY,FORMAL,4,500,4,100)
    rex=digest(risk_execution_identity(context,"entrant",policy))
    counts={"trace_constructors":0,"fee_full_scans":0,"top_calls":0}
    init=FeeSettlementTraceV2.__init__;scan=FeeSettlementTraceV2._scan;top=risk_mod._top
    def count_init(self,*a,**k):
        counts["trace_constructors"]+=1
        return init(self,*a,**k)
    def count_scan(self,*a,**k):
        counts["fee_full_scans"]+=1
        yield from scan(self,*a,**k)
    def count_top(*a,**k):
        counts["top_calls"]+=1
        return top(*a,**k)
    start=perf_counter()
    with patch.object(host,"DECISIONS",DECISIONS),patch.object(FeeSettlementTraceV2,"__init__",count_init),patch.object(
        FeeSettlementTraceV2,"_scan",count_scan),patch.object(risk_mod,"_top",count_top):
        if shared:
            with FeeSettlementTraceV2(path,context,reusable_snapshot=True) as trace:
                paid=host._verify_live_fee_pages(path,SimpleNamespace(fee=context),token,pages,final,
                                                  local_stream=True,shared_verified_trace=trace)
                risk=replay_fee_bound_quote_risk_v2(
                    path,context,"entrant",policy,expected_risk_policy_sha256=policy.commitment,
                    expected_risk_execution_sha256=rex,shared_verified_trace=trace,skip_unheld_quote_projection=True)
        else:
            paid=host._verify_live_fee_pages(path,SimpleNamespace(fee=context),token,pages,final,local_stream=True)
            risk=replay_fee_bound_quote_risk_v2(
                path,context,"entrant",policy,expected_risk_policy_sha256=policy.commitment,
                expected_risk_execution_sha256=rex)
    counts["wall_seconds"]=perf_counter()-start
    return paid,risk,counts


class SharedTraceParity(unittest.TestCase):
    def test_reuse_rejects_changed_or_corrupt_file(self):
        # A separate disposable genesis-only V14 copy: no full experiment.
        with tempfile.TemporaryDirectory(prefix="mw-shared-trace-negative-") as tmp:
            path=Path(tmp)/"identity.db"
            context,args=make_context(False)
            initialize_fee_execution_v2(path,codec="zstd-9",**args)
            original_sha=sha(path)
            with FeeSettlementTraceV2(path,context,reusable_snapshot=True) as trace:
                st=path.stat()
                os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns+1_000_000_000))
                with self.assertRaises(ValueError):
                    trace.require_reusable_snapshot(path,context)
                with self.assertRaises(FileNotFoundError):
                    trace.require_reusable_snapshot(Path(tmp)/"missing.db",context)
            self.assertEqual(sha(path),original_sha)
            corrupt=Path(tmp)/"corrupt.db"
            shutil.copyfile(path,corrupt)
            with corrupt.open("r+b") as f:
                f.write(b"not SQLite data!")
            with self.assertRaises(Exception):
                FeeSettlementTraceV2(corrupt,context,reusable_snapshot=True)
            self.assertEqual(sha(path),original_sha)

    def test_actual_hold_and_active(self):
        with tempfile.TemporaryDirectory(prefix="mw-shared-trace-") as tmp:
            root=Path(tmp)
            for active in (False,True):
                db=root/f"actual-{active}.db"
                context,token,pages,final,count,own=fixture(db,active)
                raw=sha(db);results=[]
                for shared in (False,True,True,False):
                    paid,risk,stats=replay(db,context,token,pages,final,shared)
                    self.assertEqual(stats["trace_constructors"],1 if shared else 2)
                    self.assertEqual(stats["fee_full_scans"],3 if shared else 4)
                    self.assertEqual(sha(db),raw)
                    self.assertEqual(paid["verified_own_receipts"],own)
                    self.assertEqual(risk["coverage"]["expected_market_points"],FORMAL+1)
                    if results:
                        self.assertEqual((paid,risk),results[0][:2])
                    results.append((paid,risk,stats))
                med=lambda flag: statistics.median(r[2]["wall_seconds"] for i,r in enumerate(results) if (i in (1,2))==flag)
                print(f"active={active} real_all_trades={count} own_receipts={own} db_bytes={db.stat().st_size} "
                      f"old_median={med(False):.3f}s shared_median={med(True):.3f}s "
                      f"old_top={results[0][2]['top_calls']} new_top={results[1][2]['top_calls']}")
                self.assertLess(results[1][2]["top_calls"],results[0][2]["top_calls"])
                if active:
                    policy=BoundQuoteRiskPolicyV2(HISTORY,FORMAL,4,500,4,100)
                    rex=digest(risk_execution_identity(context,"entrant",policy))
                    duplicate=root/"same-bytes-different-file.db";shutil.copyfile(db,duplicate)
                    with FeeSettlementTraceV2(db,context,reusable_snapshot=True) as trace:
                        with self.assertRaises(ValueError):
                            trace.require_reusable_snapshot(duplicate,context)
                        other,_=make_context(False)
                        with self.assertRaises(ValueError):
                            trace.require_reusable_snapshot(db,other)
                        with patch.object(host,"DECISIONS",DECISIONS):
                            bad=replace(pages[0][0],own_cash_minor=pages[0][0].own_cash_minor+1)
                            with self.assertRaises(RuntimeError):
                                host._verify_live_fee_pages(db,SimpleNamespace(fee=context),token,
                                    ((bad,*pages[0][1:]),*pages[1:]),final,local_stream=True,shared_verified_trace=trace)
                            with self.assertRaises(RuntimeError):
                                host._verify_live_fee_pages(db,SimpleNamespace(fee=context),token,pages[:-1],
                                    final,local_stream=True,shared_verified_trace=trace)
                        with self.assertRaises(ValueError):
                            replay_fee_bound_quote_risk_v2(db,context,"entrant",policy,
                                expected_risk_policy_sha256="0"*64,expected_risk_execution_sha256=rex,
                                shared_verified_trace=trace,skip_unheld_quote_projection=True)
                    with self.assertRaises(Exception):
                        trace.require_reusable_snapshot(db,context)
                    with FeeSettlementTraceV2(db,context) as old:
                        with self.assertRaises(ValueError):
                            old.require_reusable_snapshot(db,context)
                self.assertEqual(sha(db),raw)


if __name__=="__main__":
    unittest.main()
