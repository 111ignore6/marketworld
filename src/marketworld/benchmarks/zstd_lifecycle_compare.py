"""Compare Zstandard range levels through full sealing and independent recovery."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any, cast

from marketworld.benchmarks.hybrid_advanced import RUN_ID
from marketworld.benchmarks.online_storage_certification import (
    _generate_reference,
    _recover_v8_readonly,
)
from marketworld.benchmarks.profile import _rss_peak_bytes
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.stage_profile import StageProfiler, profile_stage

CODECS = ("zstd-3", "zstd-5", "zstd-9", "zstd-19")
FILE_SUFFIXES = ("", "-wal", "-shm", "-journal")
SAMPLE_INTERVAL_SECONDS = 0.1


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _file_family(path: Path) -> dict[str, int]:
    result: dict[str, int] = {}
    for suffix in FILE_SUFFIXES:
        member = path.with_name(path.name + suffix)
        try:
            result[member.name] = member.stat().st_size
        except FileNotFoundError:
            continue
    return result


def _family_bytes(path: Path) -> int:
    return sum(_file_family(path).values())


def _remove_file_family(path: Path) -> None:
    for suffix in FILE_SUFFIXES:
        path.with_name(path.name + suffix).unlink(missing_ok=True)


def _range_payload(path: Path) -> dict[str, Any]:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        mode = str(db.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        synchronous = int(db.execute("PRAGMA synchronous").fetchone()[0])
        codecs = {
            str(codec): int(count)
            for codec, count in db.execute(
                "SELECT codec,COUNT(*) FROM sealed_blocks GROUP BY codec ORDER BY codec"
            )
        }
        row = db.execute(
            "SELECT COUNT(*),COALESCE(SUM(timeline_raw_bytes+trades_raw_bytes),0),"
            "COALESCE(SUM(length(timeline)+length(trades)),0) FROM sealed_blocks"
        ).fetchone()
    if row is None:
        raise RuntimeError("range block summary is missing")
    return {
        "journal_mode": mode,
        "synchronous_pragma": synchronous,
        "codec_counts": codecs,
        "block_count": int(row[0]),
        "raw_payload_bytes": int(row[1]),
        "compressed_payload_bytes": int(row[2]),
        "payload_compression_ratio": int(row[2]) / max(1, int(row[1])),
    }


def _resource_summary(profile: dict[str, dict[str, Any]], name: str) -> dict[str, int]:
    stage = profile.get(name, {})
    return {
        key: int(stage.get(key, 0))
        for key in (
            "resource_samples",
            "sampled_peak_rss_bytes",
            "sampled_peak_workspace_bytes",
            "sampled_peak_sqlite_sidecar_bytes",
        )
    }


def _worker(
    *, codec: str, source_path: Path, expected_path: Path,
    workdir: Path, through_sequence: int,
) -> dict[str, Any]:
    if codec not in CODECS:
        raise ValueError("unsupported Zstandard range level")
    expected = cast(dict[str, Any], json.loads(expected_path.read_text(encoding="utf-8")))
    candidate = workdir / "candidate.sqlite3"
    if candidate.exists():
        raise FileExistsError("candidate path already exists")
    with StageProfiler(workdir, sample_interval_seconds=SAMPLE_INTERVAL_SECONDS) as seal_profiler:
        seal_wall_started = time.perf_counter()
        seal_cpu_started = time.thread_time()
        with profile_stage("full_seal_build"):
            built = build_hybrid_direct(
                source_path, candidate, RUN_ID,
                through_sequence=through_sequence,
                block_rows=1024,
                codec=codec,
                compact=True,
                omit_chain_hashes=True,
                compact_hex_identifiers=True,
                reference_trade_order_ids=True,
                kway_locator_fanout=8,
            )
        seal_wall = time.perf_counter() - seal_wall_started
        seal_cpu = time.thread_time() - seal_cpu_started
        schema_version = built.get("version")
        range_block_version = built.get("range_block_version")
        if (
            type(schema_version) is not int or schema_version != 14
            or type(range_block_version) is not int
            or built.get("exact_raw_evidence_match") is not True
            or built.get("exact_metadata_match") is not True
        ):
            raise RuntimeError("candidate sealing failed source evidence checks")
        file_family = _file_family(candidate)
        file_bytes = sum(file_family.values())
        candidate_hash_before = _sha256(candidate)
        payload = _range_payload(candidate)
        if payload["codec_counts"] != {codec: payload["block_count"]}:
            raise RuntimeError("candidate contains an unexpected range codec")
        if payload["journal_mode"] != "delete" or payload["synchronous_pragma"] != 2:
            raise RuntimeError("candidate durability differs from DELETE/FULL")
        seal_profile = seal_profiler.report()

    with StageProfiler(
        workdir, sample_interval_seconds=SAMPLE_INTERVAL_SECONDS,
    ) as recovery_profiler:
        recovery_wall_started = time.perf_counter()
        recovery_cpu_started = time.thread_time()
        with profile_stage("independent_recovery") as sample:
            if sample is not None:
                sample.input_bytes = file_bytes
            recovered = recover_hybrid(candidate)
        recovery_wall = time.perf_counter() - recovery_wall_started
        recovery_cpu = time.thread_time() - recovery_cpu_started
        if recovered.get("verified") is not True or recovered.get("runs") != expected:
            raise RuntimeError("independent V14 recovery differs from the V8 state")
        candidate_unchanged = candidate_hash_before == _sha256(candidate)
        if not candidate_unchanged:
            raise RuntimeError("independent recovery modified the candidate")
        recovery_profile = recovery_profiler.report()

    phase_profiles = (seal_profile, recovery_profile)

    _remove_file_family(candidate)
    return {
        "codec": codec,
        "schema_version": schema_version,
        "range_block_version": range_block_version,
        "durability": {
            "journal_mode": payload["journal_mode"],
            "synchronous_pragma": payload["synchronous_pragma"],
        },
        "seal": {
            "wall_seconds": seal_wall,
            "thread_cpu_seconds": seal_cpu,
            "sampled_resources": _resource_summary(seal_profile, "full_seal_build"),
            "stages": seal_profile,
        },
        "recovery": {
            "wall_seconds": recovery_wall,
            "thread_cpu_seconds": recovery_cpu,
            "exact_v8_state_match": True,
            "candidate_bytes_unchanged": candidate_unchanged,
            "sampled_resources": _resource_summary(
                recovery_profile, "independent_recovery",
            ),
            "stages": recovery_profile,
        },
        "complete_seal_and_recovery": {
            "wall_seconds": seal_wall + recovery_wall,
            "thread_cpu_seconds": seal_cpu + recovery_cpu,
        },
        "payload": payload,
        "candidate_file_family": file_family,
        "candidate_file_family_bytes": file_bytes,
        "process_peak_rss_bytes": _rss_peak_bytes(),
        "sampled_peak_workspace_bytes": max(
            (
                int(stage["sampled_peak_workspace_bytes"])
                for profile in phase_profiles
                for stage in profile.values()
            ),
            default=0,
        ),
        "build_report": {
            "exact_raw_evidence_match": built["exact_raw_evidence_match"],
            "exact_metadata_match": built["exact_metadata_match"],
            "action_locators": built["action_locators"],
        },
    }


def _run_worker_process(
    *, codec: str, source: Path, expected_path: Path, workdir: Path,
    through_sequence: int,
) -> dict[str, Any]:
    command = [
        sys.executable, "-m", "marketworld.benchmarks.zstd_lifecycle_compare",
        "--worker", "--codec", codec,
        "--source", str(source), "--expected", str(expected_path),
        "--worker-dir", str(workdir), "--through-sequence", str(through_sequence),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode:
        raise RuntimeError(
            f"{codec} worker exited {completed.returncode}: {completed.stderr[-4000:]}"
        )
    try:
        result = cast(dict[str, Any], json.loads(completed.stdout))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{codec} worker returned invalid JSON") from exc
    if result.get("codec") != codec:
        raise RuntimeError("Zstandard worker result does not match its requested codec")
    return result


def compare(
    root: Path, *, pairs: int = 50_000, identifiers: str = "long", repeats: int = 3,
) -> dict[str, Any]:
    """Build and independently recover the same V14 data at all four Zstd levels."""
    if (
        type(pairs) is not int or not 1 <= pairs <= 500_000
        or identifiers not in ("short", "long")
        or type(repeats) is not int or not 2 <= repeats <= 5
    ):
        raise ValueError("invalid Zstandard lifecycle screen settings")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    reports: dict[str, list[dict[str, Any]]] = {codec: [] for codec in CODECS}
    run_orders: list[list[str]] = []
    with tempfile.TemporaryDirectory(prefix="zstd-lifecycle-", dir=root) as raw_lab:
        lab = Path(raw_lab)
        source = lab / "source.sqlite3"
        generation = _generate_reference(source, pairs, identifiers)
        through_sequence = int(generation["head_sequence"])
        expected = _recover_v8_readonly(source)
        source_hash = _sha256(source)
        if (
            expected[RUN_ID]["head_sequence"] != through_sequence
            or expected[RUN_ID]["state_fingerprint"]
            != generation["live_state_fingerprint"]
        ):
            raise RuntimeError("generated V8 source differs from its independent recovery")
        expected_path = lab / "expected-state.json"
        expected_path.write_text(
            json.dumps(expected, sort_keys=True, allow_nan=False), encoding="utf-8",
        )

        for repeat in range(repeats):
            order = list(CODECS if repeat % 2 == 0 else reversed(CODECS))
            run_orders.append(order)
            for codec in order:
                worker_dir = lab / f"repeat-{repeat + 1}-{codec}"
                worker_dir.mkdir()
                result = _run_worker_process(
                    codec=codec,
                    source=source,
                    expected_path=expected_path,
                    workdir=worker_dir,
                    through_sequence=through_sequence,
                )
                result["repeat"] = repeat + 1
                reports[codec].append(result)

        if source_hash != _sha256(source):
            raise RuntimeError("Zstandard comparison modified the V8 source")
        source_file_family_bytes = _family_bytes(source)
        expected_state_bytes = expected_path.stat().st_size

    arms: dict[str, Any] = {}
    for codec, samples in reports.items():
        for sample in samples:
            sample["source_file_family_bytes"] = source_file_family_bytes
            sample["expected_state_bytes"] = expected_state_bytes
            sample["sampled_peak_experiment_workspace_bytes"] = (
                source_file_family_bytes
                + expected_state_bytes
                + int(sample["sampled_peak_workspace_bytes"])
            )
        complete_wall = [
            float(sample["complete_seal_and_recovery"]["wall_seconds"])
            for sample in samples
        ]
        complete_cpu = [
            float(sample["complete_seal_and_recovery"]["thread_cpu_seconds"])
            for sample in samples
        ]
        arms[codec] = {
            "median_complete_wall_seconds": statistics.median(complete_wall),
            "median_complete_thread_cpu_seconds": statistics.median(complete_cpu),
            "median_seal_wall_seconds": statistics.median(
                float(sample["seal"]["wall_seconds"]) for sample in samples
            ),
            "median_recovery_wall_seconds": statistics.median(
                float(sample["recovery"]["wall_seconds"]) for sample in samples
            ),
            "median_payload_bytes": statistics.median(
                int(sample["payload"]["compressed_payload_bytes"]) for sample in samples
            ),
            "median_candidate_file_family_bytes": statistics.median(
                int(sample["candidate_file_family_bytes"]) for sample in samples
            ),
            "median_process_peak_rss_bytes": statistics.median(
                int(sample["process_peak_rss_bytes"]) for sample in samples
            ),
            "median_sampled_peak_workspace_bytes": statistics.median(
                int(sample["sampled_peak_workspace_bytes"]) for sample in samples
            ),
            "median_sampled_peak_experiment_workspace_bytes": statistics.median(
                int(sample["sampled_peak_experiment_workspace_bytes"])
                for sample in samples
            ),
            "repeats": samples,
        }
    baseline_bytes = arms["zstd-19"]["median_candidate_file_family_bytes"]
    result = {
        "report_version": 2,
        "experiment": "same-v8-source-v14-zstd-lifecycle",
        "levels": CODECS,
        "pairs": pairs,
        "durable_actions": int(generation["durable_actions"]),
        "fills": int(generation["fills"]),
        "identifiers": identifiers,
        "through_sequence": through_sequence,
        "block_rows": 1024,
        "locator": "V14 8-way",
        "durability": "DELETE journal / FULL synchronous",
        "source_generation": generation,
        "source_sha256_before_and_after": source_hash,
        "source_file_family_bytes": source_file_family_bytes,
        "expected_state_bytes": expected_state_bytes,
        "same_v8_state_across_all_candidates": True,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "logical_cpu_count": os.cpu_count(),
        "python_version": sys.version.split()[0],
        "sqlite_version": sqlite3.sqlite_version,
        "repeats": repeats,
        "alternating_run_order": run_orders,
        "arms": arms,
        "candidate_file_size_delta_percent_vs_zstd19": {
            codec: 100 * (
                arms[codec]["median_candidate_file_family_bytes"] - baseline_bytes
            ) / max(1, baseline_bytes)
            for codec in CODECS
        },
        "all_recoveries_exact_and_immutable": all(
            sample["recovery"]["exact_v8_state_match"]
            and sample["recovery"]["candidate_bytes_unchanged"]
            and sample["build_report"]["exact_raw_evidence_match"]
            and sample["build_report"]["exact_metadata_match"]
            for samples in reports.values() for sample in samples
        ),
        "notes": [
            "The V8 source is generated once and shared read-only by all codec arms.",
            "Each codec builds a fresh isolated V14 candidate, then runs full independent "
            "integrity/hash validation and state replay.",
            "Each arm runs in a new process; process peak RSS and sampled workspace are "
            "reported per repeat.",
            "The comparison changes range compression only; it does not alter V13/V14 "
            "default codecs or promote an experimental candidate.",
            "Stage timings are instrumented software-boundary measurements; nested stages "
            "overlap and are not additive. Seal and recovery use separate profilers, so "
            "every nested stage retains phase-local wall, CPU, byte, RSS, workspace and "
            "SQLite-sidecar metrics, including stages present in both phases. Per-run "
            "experiment workspace adds the shared V8 source and expected-state file to "
            "the worker's sampled candidate workspace. Sampling is a lower bound.",
            "The JSON retains summaries only; the synthetic SQLite source and candidates "
            "are deleted after the comparison.",
        ],
    }
    (root / "zstd-lifecycle-compare.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path)
    parser.add_argument("--pairs", type=int, default=50_000)
    parser.add_argument("--identifiers", choices=("short", "long"), default="long")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--codec", choices=CODECS)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--expected", type=Path)
    parser.add_argument("--worker-dir", type=Path)
    parser.add_argument("--through-sequence", type=int)
    args = parser.parse_args(argv)
    if args.worker:
        if (
            args.codec is None or args.source is None or args.expected is None
            or args.worker_dir is None or args.through_sequence is None
        ):
            parser.error("worker mode requires codec, source, expected state and workdir")
        result = _worker(
            codec=args.codec,
            source_path=args.source,
            expected_path=args.expected,
            workdir=args.worker_dir,
            through_sequence=args.through_sequence,
        )
    else:
        if args.workdir is None:
            parser.error("--workdir is required")
        result = compare(
            args.workdir,
            pairs=args.pairs,
            identifiers=args.identifiers,
            repeats=args.repeats,
        )
    print(json.dumps(result, sort_keys=True, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
