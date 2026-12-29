"""One exact final delivered-runtime legacy V14 million-action engineering run.

No new endogenous-participant qualification, no policy changes, no synthetic
actions, no reroll. Use the existing exact source stress driver from the
delivered package's retained source archive. This wrapper adds only outer
lifetime/resource supervision and safe measured latency summaries.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from zipfile import ZipFile

from marketworld.control.process import bind_windows_job, terminate_tree
from marketworld.control.resources import sample_tree, workspace_size

SOURCE = "2d1b98c4c33e10dd36eae12406fc0207dd77ea10"
SOURCE_TREE = "45ca96ce07317fed2455ac56f73234b463af8368"
PACKAGE_SHA = "b0ecb168d08edaf0d92ce68122079f96adb833841f92dd03e57ce93b6face01d"
SOURCE_ZIP_SHA = "a5ad7d2ae33427e2cdf6c481f063862db7f19e135a4a6ee0f8f49b72b9a189ee"
TOOLS = {
    "tools/economic_extended_million_acceptance.py": "c77d8a4f12ff7cebbd91b4c5cf230ac563559a4925e39bcdfb0cf76f2316f313",
    "examples/entrants/economic_execution_probe.py": "05c09bfae3eae4adcfd701f9baffd40df0a0fe607e49493b2f07342b1bdfbb74",
}
HISTORICAL_ACTIONS = 1_086_713
HISTORICAL_FP = "5cbdf7fcb3daa7f6ac17cc1351066640305ae702bbfb006902b6fe44cf079765"
GIB = 1 << 30
MIB = 1 << 20
CREATE_SUSPENDED = 0x00000004


def need(ok: object, detail: str) -> None:
    if not ok:
        raise RuntimeError(detail)


def sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_latency(path: Path, timing: dict) -> dict:
    """600 actual external decision timings only; never upload raw window log."""
    rows = []
    with path.open("rb") as f:
        for n in range(1, 601):
            line = f.readline(64 * 1024 + 1)
            need(bool(line) and len(line) <= 64 * 1024 and line.endswith(b"\n"),
                 "missing/oversized actual window evidence")
            obj = json.loads(line)
            value = obj["decision_wall_seconds"]
            need(obj["round"] == n and type(value) in (float, int)
                 and math.isfinite(value) and value >= 0,
                 "invalid numeric decision timing record")
            rows.append(float(value))
        need(f.read(1) == b"", "unexpected extra actual windows")
    ordered = sorted(rows)
    total = sum(rows)
    need(math.isclose(total, timing["completed_decision_wall_seconds"], abs_tol=1e-6),
         "actual decision timing sum differs from report")
    def nearest(p: float) -> float:
        return ordered[math.ceil(len(ordered)*p)-1]
    return {"scope": "external ProcessDecider response wall time, not total window/matching",
            "count": len(rows), "total_seconds": total,
            "mean_ms": statistics.fmean(rows)*1000,
            "p50_ms": nearest(.5)*1000, "p95_ms": nearest(.95)*1000,
            "p99_ms": nearest(.99)*1000, "max_ms": max(rows)*1000,
            "formal_window_phase_mean_ms": timing["formal_window_seconds"]*1000/600,
            "full_window_percentiles_measured": False}


def partial_phase(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as f:raw=f.read(64*1024+1)
        if len(raw)>64*1024:return {}
        obj=json.loads(raw);rows=obj.get("milestones")
        if obj.get("schema")!="economic-phase-progress-v1" or not isinstance(rows,list) or not rows:return {}
        row=rows[-1]
        allowed=("elapsed_seconds","completed_windows","execution_receipt_submit_cancel_actions",
                 "committed_hot_submit_cancel_actions","committed_head_sequence",
                 "checkpoint_due_automatic","checkpoint_committed_automatic")
        result={k:row[k] for k in allowed if type(row.get(k)) in (float,int)
                and math.isfinite(row[k]) and row[k]>=0}
        phase=row.get("phase")
        if isinstance(phase,str) and phase in ("initializing","matching_started","matching_window_milestone",
            "terminal_finalize_started","matching_committed","seal_started","seal_verified",
            "compaction_started","compaction_finished","independent_replay_started",
            "independent_replay_matched","final_report_ready"):
            result["phase"]=phase
        return result
    except (OSError,TypeError,ValueError,KeyError):
        return {}


def run(app: Path, archive: Path, output: Path) -> None:
    need(os.name=="nt" and platform.machine().lower() in ("amd64","x86_64")
         and sys.version_info[:3]==(3,12,10) and sys.flags.isolated and sys.dont_write_bytecode,
         "actual isolated Windows x64 CPython3.12.10 required")
    need(sha(archive)==PACKAGE_SHA and archive.stat().st_size==54059940,
         "exact delivered package ZIP differs")
    need(Path(sys.executable).resolve()==(app/"runtime/python.exe").resolve(),
         "must use exact delivered legacy runtime, not system or new participant runtime")
    output.mkdir()
    safe=output/"safe-delivered-million.json"
    state={"version":"marketworld-delivered-legacy-million-requalification-v1",
           "status":"incomplete","scope":"one legacy/reference-history economic engine stress, not new fixed20/100 account-carry participant benchmark",
           "ranking_eligible":False,"package_sha256":PACKAGE_SHA,"package_bytes":archive.stat().st_size,
           "source_commit":SOURCE,"source_tree":SOURCE_TREE,"seed":42,"scenario":"supply_crisis",
           "companies":100,"background_traders":1000,"formal_windows":600,"trade_days":100,
           "required_durable_submit_cancel_actions":1_000_000,"worker_wall_limit_seconds":900,
           "outer_wall_limit_seconds":960,"workspace_limit_bytes":GIB,"sampled_tree_rss_limit_bytes":GIB,
           "background_group_traders":256,"durability":{"synchronous":"FULL","journal_mode":"delete"},
           "range_codec":"zstd-9","checkpoint_layout":"lab-equity-history-v1","verified_count_fusion":True,
           "terminal_copy_seal":False,"history_mode":"reference","liquidity_profile":"legacy"}

    def save(phase:str, **extra):
        state.update(phase=phase,**extra)
        tmp=safe.with_suffix(".tmp")
        tmp.write_text(json.dumps(state,sort_keys=True,indent=2,allow_nan=False),encoding="utf-8")
        tmp.replace(safe)

    save("package-preflight")
    meta=json.loads((app/"PRODUCT-SOURCE.json").read_bytes())
    need(meta["host_source_commit"]==SOURCE and meta["host_source_tree"]==SOURCE_TREE
         and meta["host_package_tree"]=="013346dfea40429b242a9c877b603f9f87a69bda",
         "delivered exact host metadata differs")
    for n,v in meta["source_file_sha256"].items():
        need(sha(app/"runtime/packages/marketworld"/n)==v,"legacy installed package source differs")
    source_zip=app/"endogenous-artifacts/source.zip"
    need(sha(source_zip)==SOURCE_ZIP_SHA,"exact retained source archive differs")
    root=output/"exact-tools"
    with ZipFile(source_zip) as z:
        for name,expected in TOOLS.items():
            raw=z.read(name)
            need(hashlib.sha256(raw).hexdigest()==expected,"exact stress tool or participant differs")
            path=root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw)
    need(shutil.disk_usage(output).free>=2*GIB,"insufficient runner disk headroom")
    save("exact-tools-ready",tool_sha256=TOOLS,
         installed_package_bytes=sum(p.stat().st_size for p in app.rglob("*") if p.is_file()))
    trial=output/"experiment"
    stdout=output/"private-supervisor.stdout";stderr=output/"private-supervisor.stderr"
    monitor={"samples":0,"sampled_peak_tree_rss_bytes":0,"sampled_peak_run_workspace_bytes":0,
             "sampled_max_live_tree_cpu_seconds":0.0,"guard_failure":None,
             "scope":"1s observed entire live process-tree RSS/CPU and run-dir workspace incl logs; sampled, not hard quota or exact total CPU"}
    started=time.perf_counter();proc=None;exit_code=None
    with stdout.open("xb") as out,stderr.open("xb") as err:
        try:
            proc=subprocess.Popen([sys.executable,"-I","-B","-X","utf8",
                 str(root/"tools/economic_extended_million_acceptance.py"),"--output",str(trial)],
                 cwd=root,stdout=out,stderr=err,stdin=subprocess.DEVNULL,
                 creationflags=CREATE_SUSPENDED,close_fds=True)
            close=bind_windows_job(proc.pid)
            try:
                while proc.poll() is None:
                    elapsed=time.perf_counter()-started
                    if elapsed>960:
                        monitor["guard_failure"]="outer_wall";break
                    s=sample_tree(proc.pid)
                    if s is None:
                        if proc.poll() is None:monitor["guard_failure"]="rss_unavailable"
                        break
                    disk=workspace_size(output)
                    monitor["samples"]+=1
                    monitor["sampled_peak_tree_rss_bytes"]=max(monitor["sampled_peak_tree_rss_bytes"],s.rss_bytes)
                    monitor["sampled_peak_run_workspace_bytes"]=max(monitor["sampled_peak_run_workspace_bytes"],disk)
                    monitor["sampled_max_live_tree_cpu_seconds"]=max(monitor["sampled_max_live_tree_cpu_seconds"],s.cpu_seconds)
                    if max(disk,s.rss_bytes)>GIB:
                        monitor["guard_failure"]="resource_limit";break
                    time.sleep(1.0)
                if monitor["guard_failure"] is not None and proc.poll() is None:
                    terminate_tree(proc.pid)
                exit_code=proc.wait(timeout=30)
            finally:
                close()  # Windows Job kills any remaining descendant
        except BaseException:
            if proc is not None and proc.poll() is None:
                terminate_tree(proc.pid);proc.wait(timeout=30)
            monitor["guard_failure"]=monitor["guard_failure"] or "supervision_failure"
    elapsed=time.perf_counter()-started
    monitor["sampled_peak_run_workspace_bytes"]=max(monitor["sampled_peak_run_workspace_bytes"],workspace_size(output))
    save("outer-complete",outer_monitor=monitor,process_exit_code=exit_code,outer_elapsed_seconds=elapsed)
    evidence=trial/"public-evidence.json"
    need(evidence.is_file(),"existing stress driver did not publish safe report")
    raw=evidence.read_bytes();need(len(raw)<=512*1024,"existing public evidence exceeds bound")
    d=json.loads(raw)
    save("driver-readback",existing_public_evidence_sha256=hashlib.sha256(raw).hexdigest(),
         existing_driver_status=d.get("status"),
         last_partial_phase=partial_phase(trial/"world/phase-progress.json"))
    need(exit_code==0 and monitor["guard_failure"] is None and monitor["samples"]>0
         and elapsed<=960 and monitor["sampled_peak_tree_rss_bytes"]<=GIB
         and monitor["sampled_peak_run_workspace_bytes"]<=GIB,"native outer resource or process gate")
    need(d["native_windows"] is True and d["profile"]=="extended-million-fused-v1"
         and d["status"]=="completed_recovered" and d["million_actions_verified"] is True
         and d["process_exit_code"]==0 and all(d["acceptance_checks"].values()),
         "existing exact native 1m independent recovery gate")
    need((d["companies"],d["background_traders"],d["formal_windows"],d["engineering_seed"],d["scenario"])
         ==(100,1000,600,42,"supply_crisis"),"actual workload differs")
    r=d["completed_report"];storage=r["storage_profile"];timing=r["timing"]
    action_count=storage["durable_submit_cancel_actions"]
    need(type(action_count) is int and action_count>=1_000_000 and action_count==(
         r["background_submitted"]+r["background_cancelled"]+r["entrant_actions"]),
         "actual single durable submit/cancel count differs")
    need(r["recovery_verified"] is True and r["experimental_durability"]=={
        "synchronous":"FULL","journal_mode":"delete"} and
        r["terminal_compaction"]["fully_reclaimed"] is True and r["checkpoint_skipped"] is False
        and r["experimental_checkpoint_cadence"]["committed_automatic"]==
            r["experimental_checkpoint_cadence"]["due_automatic"]==599
        and r["experimental_checkpoint_cadence"]["terminal_written"] is True
        and r["independent_metrics"]["observation_count"]==602
        and r["independent_metrics"]["start_tick"]==0 and r["independent_metrics"]["end_tick"]==601,
         "actual independent recovery/checkpoint/score/compaction gate")
    need(r["observed_resource_budget"]=={"wall_seconds":900,"rss_bytes":GIB,"workspace_bytes":GIB}
         and storage["sampled_peak_workspace_bytes"]<=GIB and storage["sampled_peak_rss_bytes"]<=GIB,
         "existing worker fixed budget differs")
    db=trial/"world/market.sqlite3"
    need(db.is_file() and db.stat().st_size==storage["retained_database_bytes"],"retained actual sealed database size differs")
    latency=read_latency(trial/"world/public-window-evidence.jsonl",timing)
    same=action_count==HISTORICAL_ACTIONS and r["state_fingerprint"]==HISTORICAL_FP
    phase_cpu={}
    for k in ("matching_and_decisions","seal_and_independent_replay","sqlite_commit_sync",
              "sqlite_transaction_body","hash_verification","checkpoint_prefix_restore"):
        v=r["resource_samples"].get(k)
        if v is not None:phase_cpu[k]={x:v[x] for x in ("calls","cpu_seconds","wall_seconds")}
    save("actual-recovered",status="verified-current-legacy-million-engineering" if same else "verified-million-semantic-divergence-review",
         actual_durable_submit_cancel_actions=action_count,actual_background_actions=r["background_submitted"]+r["background_cancelled"],
         actual_entrant_actions=r["entrant_actions"],actual_filling_actions=r["background_fills_on_actions"]+r["entrant_fills_on_actions"],
         independent_recovery_state_fingerprint=r["state_fingerprint"],historical_exact_semantics_match=same,
         independent_score_observation_count=r["independent_metrics"]["observation_count"],
         actual_completed_automatic_checkpoints=599,actual_terminal_checkpoint=True,
         retained_database_bytes=db.stat().st_size,retained_database_sha256=sha(db),
         retained_workspace_bytes=workspace_size(output),
         worker_storage_profile=storage,terminal_compaction=r["terminal_compaction"],
         worker_timing=timing,external_decision_latency=latency,
         phase_cpu_wall_nested_not_additive=phase_cpu,
         sampled_active_workspace_512mib_research_target_met=max(monitor["sampled_peak_run_workspace_bytes"],storage["sampled_peak_workspace_bytes"])<=512*MIB,
         retained_database_256mib_research_target_met=db.stat().st_size<=256*MIB)
    # Distinct fail-closed parity signal, no reroll on mismatch.
    need(same,"legacy same known workload semantic divergence requires review")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app",type=Path,required=True)
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    try:run(a.app.resolve(),a.archive.resolve(),a.output.resolve())
    except BaseException as exc:
        path=a.output/"safe-delivered-million.json"
        if path.is_file():
            d=json.loads(path.read_bytes())
            if d.get("status")!="verified-million-semantic-divergence-review":
                d["status"]="failed"
            d["failure_class"]=type(exc).__name__
            path.write_text(json.dumps(d,sort_keys=True,indent=2),encoding="utf-8")
        raise
