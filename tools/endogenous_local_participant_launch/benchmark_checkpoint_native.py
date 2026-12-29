"""Deterministic large checkpoint encode microbenchmark; no market or private snapshot."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import statistics
import sys
import threading
import time
import tracemalloc
from pathlib import Path
from typing import Any

import zstandard

from marketworld.control.resources import sample_process
from marketworld.runs import checkpoint as cp

POINTS_PER_ACCOUNT=838
N_ACCOUNTS=101
N_SEEN=76_000
N_RESERVATIONS=400
ORDER=("previous","fragment","bounded","bounded","fragment","previous")


def require(ok: object, reason: str) -> None:
    if not ok:
        raise RuntimeError(reason)


def canonical(obj: object) -> bytes:
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def synthetic_state() -> dict[str,Any]:
    """Approximate actual late 20/100 format (~7.7MB), all invented values."""
    pids=[f"background-{i:03}" for i in range(100)]+["entrant"]
    equity={pid:[{"tick":t,"equity_minor":100_000_000+i*82153+(((i+1)*(t+1)*17)%200_001)-100_000,
                  "market_revision":t*198+i%6} for t in range(POINTS_PER_ACCOUNT)]
            for i,pid in enumerate(pids)}
    market={
        "accounts":{pid:{"cash_minor":100_000_000-i*173,
                          "positions":{f"F{j:02}":(i+j)%41 for j in range(1,21)},
                          "reserved_cash_minor":i*300,"reserved_positions":{},"fee_remainder":i*67%10000}
                    for i,pid in enumerate(pids)},
        "seen_order_ids":[f"background-{i%100:03}:order:{i:07}" for i in range(N_SEEN)],
        "reservations":[{"order_id":f"background-{i%100:03}:live:{i:05}","participant_id":pids[i%101],
                          "side":"buy" if i%2 else "sell","instrument_id":f"F{i%20+1:02}",
                          "limit_price_ticks":1000+i%15000,"remaining_quantity":1+i%100,"cash_reserved_minor":i*101}
                         for i in range(N_RESERVATIONS)],
    }
    return {"run_state":{"schema_version":2,"status":"running","participant_ids":pids,
                         "equity_samples":equity,"market":market,
                         "kernel":{"now":837,"events_executed":837,"next_sequence":838,"pending_events":[]},
                         "random":{"python_state_version":3,"streams":{}},"next_equity_tick":838}}


def previous_reference(path:Path):
    spec=importlib.util.spec_from_file_location("exact_checkpoint_reference_fixture",path)
    require(spec is not None and spec.loader is not None,"reference fixture load unavailable")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.previous_zstd


def measured(encoder):
    pid=os.getpid()
    before=sample_process(pid)
    require(before is not None,"RSS sample unavailable")
    samples=[before.rss_bytes]
    stop=threading.Event()
    def track():
        while not stop.wait(.02):
            x=sample_process(pid)
            if x is not None:
                samples.append(x.rss_bytes)
    thread=threading.Thread(target=track,daemon=True)
    thread.start()
    try:
        start=time.perf_counter()
        result=encoder()
        wall=time.perf_counter()-start
        after=sample_process(pid)
        require(after is not None,"RSS tail sample unavailable")
        samples.append(after.rss_bytes)
    finally:
        stop.set();thread.join(2)
    require(not thread.is_alive(),"RSS sampling thread did not stop")
    return result,{"wall_seconds":wall,"rss_before_bytes":before.rss_bytes,
                   "peak_sampled_rss_bytes":max(samples),"rss_sampling_count":len(samples)}


def benchmark(reference_file:Path,host_commit:str,host_tree:str)->dict[str,Any]:
    state=synthetic_state()
    raw=canonical(state)
    require(len(raw)==7_728_020 and sha(raw)=="2435771be819f144fa8b0fbbf7daedcec489b18e98439362080eff726a027aef"
            and cp._checkpoint_json_size(state)==len(raw),
            "synthetic late checkpoint calibration/size differs")
    # Independently measure the candidate's actual allocated segment capacity
    # for this synthetic payload, outside the encode timing loop.
    tracemalloc.start()
    try:
        buffered=cp._try_checkpoint_buffers(state,cp._checkpoint_json_encoder())
        require(buffered is not None,"realistic synthetic payload unexpectedly fell back")
        segments,buffer_size=buffered
        segment_capacity=sum(len(segment) for segment in segments)
        _,peak_python_allocated=tracemalloc.get_traced_memory()
        require(buffer_size==len(raw) and segment_capacity<=cp.ZSTD_BUFFERED_CHECKPOINT_MAX_BYTES==16*1024*1024,
                "actual bounded segment capacity differs")
    finally:
        tracemalloc.stop()
    del buffered,segments
    previous=previous_reference(reference_file)
    encoders={
        "previous":lambda:previous(state,cp.ZSTD_CHECKPOINT_COMPRESSION),
        "fragment":lambda:cp.encode_checkpoint(state,cp.ZSTD_CHECKPOINT_COMPRESSION),
        "bounded":lambda:cp.encode_checkpoint(state,cp.ZSTD_CHECKPOINT_COMPRESSION,zstd_buffered=True),
    }
    reference=None
    observations=[]
    for variant in ORDER:
        compressed,metric=measured(encoders[variant])
        if reference is None:
            reference=compressed
        require(compressed==reference,"old/new exact compressed checkpoint bytes differ")
        magic,size=cp._ZSTD_CHECKPOINT_HEADER.unpack_from(compressed)
        require(magic==cp._ZSTD_CHECKPOINT_MAGIC and size==len(raw),"exact checkpoint header differs")
        decoded=zstandard.ZstdDecompressor().decompress(
            compressed[cp._ZSTD_CHECKPOINT_HEADER.size:],max_output_size=size)
        require(decoded==raw,"exact decompressed canonical checkpoint differs")
        observations.append({"encoder":variant,**metric,"compressed_bytes":len(compressed),
                             "compressed_sha256":sha(compressed),"raw_sha256":sha(decoded)})
    return {"version":"marketworld-native-large-checkpoint-fragment-timing-v1",
            "scope":"deterministic synthetic late-sized checkpoint encoding only; no market or private snapshot",
            "host_commit":host_commit,"host_tree":host_tree,
            "actual_market":False,"ranking_eligible":False,
            "synthetic_accounts":N_ACCOUNTS,"synthetic_equity_points":N_ACCOUNTS*POINTS_PER_ACCOUNT,
            "synthetic_seen_orders":N_SEEN,"synthetic_reservations":N_RESERVATIONS,
            "raw_canonical_bytes":len(raw),"raw_sha256":sha(raw),"compressed_bytes":len(reference),
            "compressed_sha256":sha(reference),"exact_all_compressed_decoded_bytes_equal":True,
            "bounded_raw_segment_capacity_bytes":segment_capacity,"bounded_raw_cap_bytes":cp.ZSTD_BUFFERED_CHECKPOINT_MAX_BYTES,
            "bounded_construction_tracemalloc_peak_bytes":peak_python_allocated,
            "rss_sampling_scope":"20ms process working-set sampling during each encoder; observed not hard peak",
            "results":observations,"median_wall_seconds":{k:statistics.median(
              x["wall_seconds"] for x in observations if x["encoder"]==k) for k in encoders}}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reference-test-file",type=Path,required=True)
    p.add_argument("--host-commit",required=True);p.add_argument("--host-tree",required=True)
    p.add_argument("--safe-output",type=Path,required=True)
    a=p.parse_args()
    require(sys.platform=="win32" and platform.machine().lower() in ("amd64","x86_64")
            and sys.version_info[:3]==(3,12,10) and sys.flags.isolated and sys.dont_write_bytecode,
            "exact isolated native Windows runtime required")
    require(not a.safe_output.exists(),"fresh safe output required")
    result=benchmark(a.reference_test_file,a.host_commit,a.host_tree)
    with a.safe_output.open("xb") as f:
        f.write(canonical(result)+b"\n")
