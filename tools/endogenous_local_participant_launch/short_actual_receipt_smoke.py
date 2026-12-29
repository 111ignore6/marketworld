"""Native short paid receipt engineering smoke, NOT a full participant session.

One real V14 bound manager, two logical advances, three fills. Use actual
production fee wire projection and exact SDK's HTTP decoding/_pages through
an explicitly diagnostic-only scoped loopback route (never /ready or /terminal).
No formal world, policy execution, local terminal ACK, rank or score.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from secrets import compare_digest
from typing import Any

from fastapi import HTTPException, Request

from marketworld.evaluation.endogenous_local_fee_pages import iter_local_fee_cuts_with_receipts
from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.market.models import Side
from marketworld.participants.bound_fee_live_projection import BoundFeeLiveProjection, RESERVE_RULE
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.scenarios.paced_bound_fee_product import BoundFeePacedSessionBridge, bound_fee_transport_identity
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.fee_execution_init import PreparedFeeExecution, initialize_fee_execution_v2, verify_fee_execution_recovery
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.v10_init import InitManifest

SDK_SHA = "a7f9e96e1a1e8aa68ad6b463811bff3574092db0fe713692d838ddbe90003130"
BASE_SDK_SHA = "58bf7c2510bd2fe0c70a782708ffa66b29a59e11f288916830b261e2737a73b5"
SCOPE = "actual-short-bound-v14-receipts-diagnostic-only-not-full-session"
ACTIONS = [
    [1, "maker-b", "maker-b:sell", "sell", 1972, 2],
    [1, "maker-c", "maker-c:sell", "sell", 1972, 1],
    [1, ENTRANT, "entrant:entry", "buy", 1972, 3],
    [2, ENTRANT, "entrant:entrant:exit", "sell", 2000, 3],
    [2, "maker-b", "maker-b:buy", "buy", 2000, 3],
]


def require(ok: object, detail: str) -> None:
    if not ok:
        raise RuntimeError(detail)


def canonical(x: object) -> bytes:
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=True).encode()


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def run(sdk_file: Path, base_file: Path, source_commit: str, source_tree: str) -> dict[str, Any]:
    started = time.perf_counter()
    sdk_raw, base_raw = sdk_file.read_bytes(), base_file.read_bytes()
    require(sha(sdk_raw) == SDK_SHA and sha(base_raw) == BASE_SDK_SHA, "short exact corrected/base SDK differs")
    # Execute the precise approved adapter and independently identical base bytes.
    sdk_ns = {"__name__": "_short_exact_sdk"}
    exec(compile(sdk_raw, str(sdk_file), "exec"), sdk_ns)
    sdk_type = sdk_ns["load_sdk_bytes"](base_raw)
    plan = {"scope": SCOPE, "actions": ACTIONS, "ticks": 2, "expected_trades": 3,
            "fee_bps": 5, "expected_paid_own": 5, "expected_own_carry": 9580,
            "expected_cash": 100000079, "no_full_session": True, "no_reroll": True}
    plan_sha = sha(canonical(plan))
    source = {"host_commit":source_commit,"host_tree":source_tree,
              "sdk_sha256":SDK_SHA,"base_sdk_sha256":BASE_SDK_SHA,
              "diagnostic_driver_sha256":sha(Path(__file__).read_bytes())}
    source_sha = sha(canonical(source))
    genesis = InitManifest.model_validate({
        "run_id": RUN_ID, "seed": 20261229, "duration_ticks": 3,
        "fee_bps": 5, "equity_sample_interval_ticks": 1,
        "instruments": [{"instrument_id":"F01","name":"One","initial_price_ticks":1972}],
        "participants": [
            {"participant_id":ENTRANT,"cash_minor":100_000_000,"positions":{}},
            {"participant_id":"maker-b","cash_minor":100_000,"positions":{"F01":10}},
            {"participant_id":"maker-c","cash_minor":100_000,"positions":{"F01":10}},
        ],
        "events": [],
    })
    manifest = FeePolicyInitManifestV2(schema_version=2, fee_policy=ACCOUNT_CARRY_FEE_POLICY, genesis=genesis)
    manifest_bytes = canonical_manifest(manifest)
    edition = canonical_edition(build_fee_execution_edition(
        manifest, economic_plan_sha256=plan_sha, actual_source_sha256=source_sha))
    kw = dict(manifest_bytes=manifest_bytes, edition_bytes=edition, expected_edition_sha256=sha(edition),
              expected_economic_plan_sha256=plan_sha, expected_actual_source_sha256=source_sha)
    ctx = PreparedFeeExecution(**kw)
    with tempfile.TemporaryDirectory(prefix="mw-short-paid-") as temp:
        root = Path(temp)
        db = root / "short-actual.db"
        init = initialize_fee_execution_v2(db, **kw, codec="zstd-9")
        require(init["verified"] and init["version"] == 14 and init["head_sequence"] == 6, "actual V14 opening differs")
        tokens = init["participant_tokens"]
        own_pages = []
        heads = [init["head_sequence"]]
        trade_count = 0
        with open_hybrid_manager(db,checkpoint_layout=RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
                                 checkpoint_interval_events=None) as manager:
            principals = {pid:manager.authenticate(RUN_ID, token) for pid,token in tokens.items()}
            projector=BoundFeeLiveProjection(manager,ctx,principals[ENTRANT])
            def head() -> int:
                return manager._store.timeline_head_sequence(RUN_ID)
            for tick in (1,2):
                manager.advance_run(RUN_ID,tick)
                for action_tick,pid,oid,side,price,quantity in ACTIONS:
                    if action_tick!=tick:
                        continue
                    r=manager.submit_order(principals[pid],oid,oid,"F01",Side(side),price,quantity)
                    require(r.accepted,"fixed real short action rejected")
                    trade_count+=len(r.trades)
                manager.checkpoint_run(RUN_ID)
                heads.append(head())
            run_state=manager.get_run(RUN_ID)
            require(run_state.current_tick==2 and trade_count==3,"short actual logical/fill coverage differs")
            final_head=head()
            rec=manager._store.timeline_record(RUN_ID,final_head,include_trades=False)
            head_sha=rec["event_hash"].hex()
            cursor=(1,0)
            while True:
                p=projector.freeze_own_cut(principals[ENTRANT],cursor_sequence=cursor[0],cursor_trade_index=cursor[1],
                    expected_tick=2,expected_head_sequence=final_head,expected_head_sha256=head_sha,
                    expected_market_revision=run_state.market_revision,limit=1)
                require(p.verify() and p.request_cursor==cursor,"actual short private page/cursor differs")
                own_pages.append(p);cursor=p.next_cursor
                if not p.has_more:
                    break
                require(len(own_pages)<4,"short actual page budget exhausted")
            require(len(own_pages)==3 and cursor==(final_head+1,0),"actual multi-page coverage differs")
            live_rows=[r for p in own_pages for r in p.receipts]
            require([r.paid_fee_minor for r in live_rows]==[1,1,3] and [r.passive for r in live_rows]==[False,False,True],
                    "actual positive active/passive fee law differs")
            require(live_rows[-1].order_id=="entrant:entrant:exit","durable nested user scope fixture differs")

        # Use the actual production projection without falsifying its market
        # window/terminal coordinates. The real local full contract is 720/180.
        binding=ctx.config.fee_execution_binding
        transport=sha(canonical(bound_fee_transport_identity(plan_sha,binding,5,RESERVE_RULE)))
        bridge=BoundFeePacedSessionBridge(root,"economic-network-accounting-v2",plan_sha,
            fee_execution_binding=binding,fee_bps=5,reserve_rule=RESERVE_RULE,
            expected_transport_commitment=transport)
        wire_pages,wire_state=bridge._project_cuts(own_pages)
        require(wire_state["current_tick"]==2 and wire_state["committed_head"]==final_head
                and wire_state["own_cumulative_paid_fee_minor"]==5 and wire_state["own_fee_remainder"]==9580,
                "actual production projection differs")
        app=bridge._server.config.app
        @app.get("/diagnostic-short-own-receipts")
        def short_own(request: Request) -> dict[str, Any]:
            credential=request.headers.get("Authorization","")
            if not credential.isascii() or not compare_digest(credential,"Bearer "+bridge.token):
                raise HTTPException(401,"fixture owner credential required")
            return {"pages":wire_pages,"fee_state":wire_state}
        with bridge:
            require(bridge.url is not None and bridge.url.startswith("http://127.0.0.1:"),"short loopback socket missing")
            # This invokes the exact base SDK HTTP transport and local _pages,
            # not open/finish, no fake /window or /terminal proof.
            with sdk_type(bridge.url,bridge.token,transport,sha(b"short-diagnostic-admission"),sha(b"short-diagnostic-core")) as sdk:
                status,_=sdk.http.call("/diagnostic-short-own-receipts",auth=False)
                require(status==401,"short diagnostic route authorization failed")
                status,body=sdk.http.call("/diagnostic-short-own-receipts")
                require(status==200 and body=={"pages":wire_pages,"fee_state":wire_state},"actual short HTTP projection differs")
                sdk.plan,sdk.binding,sdk.rate=plan_sha,binding.record(),5
                received=sdk._pages(body["fee_state"],body["pages"])
                require(received==[r for p in wire_pages for r in p["fills"]]
                        and received[-1]["order_id"]=="entrant:exit","SDK returned wire IDs changed")
                receipt_hash=sdk._receipt_sha.copy();receipt_hash.update(b"]")
                sdk_digest=receipt_hash.hexdigest()
                wire_digest=sha(canonical(received))
                require(sdk._receipt_count==3 and sdk._paid==5 and sdk._carry==9580 and sdk._cash==100000079
                        and not {k:v for k,v in sdk._positions.items() if v},"SDK actual short receipt cash/carry/holdings differ")

        seal_hybrid_hot(db,RUN_ID,through_sequence=final_head,codec="zstd-9")
        before=sha(db.read_bytes())
        recovered=verify_fee_execution_recovery(db,**kw)
        require(recovered["verified"] and recovered["current_tick"]==2
                and recovered["head_sequence"]==final_head,"actual sealed independent recovery differs")
        with FeeSettlementTraceV2(db,ctx) as trace:
            cuts=list(trace.iter_cuts(heads))
            independent=trace.private_fee_receipts(tokens[ENTRANT],limit=256,
                expected_snapshot_head_sha256=trace.head_sha256)
            fused=list(iter_local_fee_cuts_with_receipts(trace,tokens[ENTRANT],heads,
                       expected_snapshot_head_sha256=trace.head_sha256))
            fused_cuts=[c for c,_ in fused if c is not None]
            fused_rows=[r for _,rs in fused for r in rs]
            require(fused_cuts==cuts and fused_rows==list(independent.receipts)==live_rows,
                    "actual fused paid cut/receipt parity differs")
            final=cuts[-1]
            own=next(a for a in final.accounts if a.account_id==ENTRANT)
            require(own.cash_minor==100000079 and not own.positions and own.cumulative_paid_fee_minor==5
                    and own.fee_remainder==9580,"actual sealed short own account differs")
            durable_digest=sha(canonical([asdict(r) for r in fused_rows]))
            require(sdk_digest==durable_digest and wire_digest!=durable_digest,
                    "actual corrected durable receipt digest fails or old wire digest not falsified")
        require(sha(db.read_bytes())==before,"actual short read-only audit changed sealed DB")
        result={"scope":SCOPE,"host_commit":source_commit,"host_tree":source_tree,"source_sha256":source_sha,
                "sdk_sha256":SDK_SHA,"base_sdk_sha256":BASE_SDK_SHA,"actual_db_sha256":before,
                "actual_db_bytes":db.stat().st_size,"actual_logical_advances":2,"actual_own_paid_receipts":3,
                "actual_trade_count":trade_count,"actual_active_receipts":2,"actual_passive_receipts":1,
                "actual_own_paid_fee_minor":5,"actual_own_fee_remainder":9580,"actual_flat_cash_minor":100000079,
                "actual_sealed_durable_head":final_head,"actual_independent_cut_count":len(cuts),
                "actual_private_pages":len(own_pages),"actual_production_fee_projection":True,
                "actual_diagnostic_loopback_http_sdk_decode":True,"actual_full_participant_http":False,
                "actual_local_terminal_ack":False,"actual_fused_receipt_replay_exact":True,
                "actual_read_only_db_unchanged":True,"durable_receipts_sha256":durable_digest,
                "sdk_receipts_sha256":sdk_digest,"old_wire_digest_differs":True,
                "ranking_eligible":False,"score_eligible":False,"actual_full_market":False,
                "wall_seconds":time.perf_counter()-started}
    return result


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-file",type=Path,required=True)
    parser.add_argument("--base-sdk-file",type=Path,required=True)
    parser.add_argument("--host-commit",required=True)
    parser.add_argument("--host-tree",required=True)
    parser.add_argument("--safe-output",type=Path,required=True)
    a=parser.parse_args()
    require(sys.platform=="win32" and platform.machine().lower() in ("amd64","x86_64")
            and sys.version_info[:3]==(3,12,10) and sys.flags.isolated and sys.dont_write_bytecode,
            "exact isolated native Windows runtime required")
    result=run(a.sdk_file,a.base_sdk_file,a.host_commit,a.host_tree)
    with a.safe_output.open("xb") as f:
        f.write(canonical(result)+b"\n")


if __name__=="__main__":
    main()
