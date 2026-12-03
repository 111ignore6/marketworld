"""Certify million-action V10/V11 online sealing and retained file size."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sqlite3
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

from marketworld.benchmarks.archive_scale import workspace_bytes
from marketworld.benchmarks.hybrid_advanced import (
    RUN_ID,
    _generate,
    _recover_v8,
    _source_head_hash,
)
from marketworld.benchmarks.profile import _rss_peak_bytes
from marketworld.storage.action_locator import (
    FINGERPRINT_VERSION,
    SINGLE_RUN_FINGERPRINT_VERSION,
)
from marketworld.storage.group_commit import open_group_writer
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid

STAGES = ("generate", "seal-v10", "seal-v11")
SAMPLE_INTERVAL = 0.1
FILE_FAMILY_SUFFIXES = ("", "-wal", "-shm", "-journal")
MAX_SAMPLED_WORKSPACE_BYTES = 1_000_000_000


def _certification_gates(
    *, v8_bytes: int, arms: dict[str, dict[str, Any]], peak_workspace: int,
    million_scale: bool,
) -> dict[str, bool]:
    if not million_scale:
        return {}
    return {
        "v10_online_full_prefix_le_50pct_of_v8": (
            int(arms["v10"]["retained_file_family_bytes"]) <= v8_bytes * 0.5
        ),
        "v11_online_file_family_le_20pct_of_v8": (
            int(arms["v11"]["retained_file_family_bytes"]) <= v8_bytes * 0.2
        ),
        "v11_exact_independent_v8_state_match": (
            arms["v11"]["exact_independent_v8_state_match"] is True
        ),
        "v11_source_unchanged": arms["v11"]["source_bytes_unchanged"] is True,
        "sampled_workspace_peak_le_1gb": (
            peak_workspace <= MAX_SAMPLED_WORKSPACE_BYTES
        ),
    }


def _file_family(path: Path) -> dict[str, int]:
    family: dict[str, int] = {}
    for suffix in FILE_FAMILY_SUFFIXES:
        member = path.with_name(path.name + suffix)
        try:
            family[member.name] = member.stat().st_size
        except FileNotFoundError:
            continue
    return family


def _family_bytes(path: Path) -> int:
    return sum(_file_family(path).values())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _worker(stage: str, root: Path, pairs: int, identifiers: str) -> None:
    source = root / "v8.sqlite3"
    started = time.perf_counter()
    if stage == "generate":
        metrics: dict[str, Any] = {}
        head = _generate(source, pairs, identifiers, metrics)
        metrics["source_head_hash"] = _source_head_hash(source)
        result = {
            **metrics,
            "head_sequence": head,
            "file_family_bytes": _family_bytes(source),
        }
    elif stage in ("seal-v10", "seal-v11"):
        generated = json.loads((root / "generate.json").read_text(encoding="utf-8"))
        head = int(generated["result"]["head_sequence"])
        expected = _recover_v8(source)
        source_hash_before = _sha256(source)
        version, omit_locator_run_id = (
            (FINGERPRINT_VERSION, False)
            if stage == "seal-v10"
            else (SINGLE_RUN_FINGERPRINT_VERSION, True)
        )
        candidate = root / f"online-v{version}.sqlite3"
        build_started = time.perf_counter()
        build = build_hybrid_direct(
            source, candidate, RUN_ID, through_sequence=1, block_rows=1024,
            codec="zstd-19", compact=True, omit_chain_hashes=True,
            compact_hex_identifiers=True,
            omit_locator_run_id=omit_locator_run_id,
        )
        build_seconds = time.perf_counter() - build_started
        if (
            build.get("version") != version
            or build.get("exact_raw_evidence_match") is not True
            or build.get("exact_metadata_match") is not True
        ):
            raise RuntimeError("online candidate failed exact source evidence checks")

        writer_open_started = time.perf_counter()
        with open_group_writer(candidate, RUN_ID, required_version=version) as writer:
            writer_open_seconds = time.perf_counter() - writer_open_started
            seal_started = time.perf_counter()
            seal = writer.seal(
                through_sequence=head, block_rows=1024, codec="zstd-19",
                omit_chain_hashes=True, compact_hex_identifiers=True,
            )
            seal_seconds = time.perf_counter() - seal_started
        if seal.get("verified") is not True or seal.get("sealed_through") != head:
            raise RuntimeError("online full-prefix seal did not verify")

        recovery_started = time.perf_counter()
        recovered = recover_hybrid(candidate)
        recovery_seconds = time.perf_counter() - recovery_started
        exact_match = recovered.get("verified") is True and recovered.get("runs") == expected
        source_unchanged = source_hash_before == _sha256(source)
        if not exact_match:
            raise RuntimeError("online sealed state differs from independent V8 recovery")
        if not source_unchanged:
            raise RuntimeError("online sealing modified the source V8 database")

        result = {
            "schema_version": version,
            "range_block_version": 3,
            "range_codec": "zstd-19",
            "online_seal_verified": True,
            "exact_independent_v8_state_match": True,
            "exact_raw_evidence_match": True,
            "exact_metadata_match": True,
            "source_bytes_unchanged": True,
            "head_sequence": head,
            "build_seconds": build_seconds,
            "writer_open_recovery_seconds": writer_open_seconds,
            "online_seal_seconds": seal_seconds,
            "independent_recovery_seconds": recovery_seconds,
            "file_family": _file_family(candidate),
            "retained_file_family_bytes": _family_bytes(candidate),
            "sealed_blocks": seal.get("new_blocks"),
        }
        # Keep the V11 result for final inspection. The V10 arm is a control;
        # remove its synthetic database after its measured size is recorded.
        if version == FINGERPRINT_VERSION:
            for suffix in FILE_FAMILY_SUFFIXES:
                member = candidate.with_name(candidate.name + suffix)
                if member.exists():
                    member.unlink()
    else:
        raise ValueError("unknown online storage certification stage")

    print(json.dumps({
        "stage": stage,
        "worker_seconds": time.perf_counter() - started,
        "peak_rss_bytes": _rss_peak_bytes(),
        "result": result,
    }, allow_nan=False))


def _run_stage(stage: str, root: Path, pairs: int, identifiers: str) -> dict[str, Any]:
    report_path = root / f"{stage}.json"
    peak = workspace_bytes(root)
    samples = 0
    command = [
        sys.executable, "-m", "marketworld.benchmarks.online_storage_certification",
        "--workdir", str(root), "--pairs", str(pairs), "--identifiers", identifiers,
        "--worker", stage,
    ]
    env = {**os.environ, "SQLITE_TMPDIR": str(root), "TMPDIR": str(root)}
    started = time.perf_counter()
    with report_path.open("x", encoding="utf-8") as output:
        process = subprocess.Popen(command, stdout=output, env=env)
        try:
            while process.poll() is None:
                peak = max(peak, workspace_bytes(root))
                samples += 1
                time.sleep(SAMPLE_INTERVAL)
            code = process.wait()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if code:
        raise RuntimeError(f"online storage stage {stage} failed with exit code {code}")
    data = cast(dict[str, Any], json.loads(report_path.read_text(encoding="utf-8")))
    if data.get("stage") != stage:
        raise RuntimeError("online storage stage report mismatch")
    data["sampled_workspace_peak_bytes"] = max(peak, workspace_bytes(root))
    data["disk_samples"] = samples
    data["subprocess_wall_seconds"] = time.perf_counter() - started
    return data


def certify(
    root: Path, *, pairs: int = 500_000, identifiers: str = "short",
) -> dict[str, Any]:
    if type(pairs) is not int or not 1 <= pairs <= 500_000:
        raise ValueError("pairs must be in 1..500000")
    if identifiers not in ("short", "long"):
        raise ValueError("identifiers must be short or long")
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    stage_order = (
        ("generate", "seal-v11", "seal-v10")
        if platform.system() == "Windows"
        else STAGES
    )
    stages = {
        stage: _run_stage(stage, root, pairs, identifiers)
        for stage in stage_order
    }
    generated = stages["generate"]["result"]
    v8_bytes = int(generated["file_family_bytes"])
    arms = {
        name: stages[f"seal-{name}"]["result"]
        for name in ("v10", "v11")
    }
    reductions = {
        name: 100.0 * (
            v8_bytes - int(result["retained_file_family_bytes"])
        ) / v8_bytes
        for name, result in arms.items()
    }
    million_scale = pairs == 500_000
    peak_workspace = max(
        int(stage["sampled_workspace_peak_bytes"]) for stage in stages.values()
    )
    gates = _certification_gates(
        v8_bytes=v8_bytes, arms=arms, peak_workspace=peak_workspace,
        million_scale=million_scale,
    )
    rss = [
        int(stage["peak_rss_bytes"])
        for stage in stages.values()
        if stage["peak_rss_bytes"] is not None
    ]
    result = {
        "report_version": 1,
        "range_block_version": 3,
        "range_codec": "zstd-19",
        "github_sha": os.environ.get("GITHUB_SHA"),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "workload": {
            "durable_actions": int(generated["durable_actions"]),
            "fills": int(generated["fills"]),
            "head_sequence": int(generated["head_sequence"]),
            "identifiers": identifiers,
            "live_state_fingerprint": generated["live_state_fingerprint"],
            "source_head_hash": generated["source_head_hash"],
        },
        "v8_source_file_family_bytes": v8_bytes,
        "file_family_reduction_percent_vs_v8": reductions,
        "arms": arms,
        "million_action_scale": million_scale,
        "gates": gates,
        "sampled_workspace_peak_bytes": peak_workspace,
        "max_stage_peak_rss_bytes": max(rss) if rss else None,
        "stages": stages,
        "notes": [
            "Both candidates use the same deterministic V8 source, Zstandard level 19, "
            "hashless compact-hex range block v3 and normal FULL/DELETE writer settings.",
            "Each candidate starts with only the first committed sequence sealed; "
            "the supported GroupWriter seals the complete remaining history online.",
            "This fixed matched-pair workload is a focused seal/size probe, not the "
            "complete workload matrix required for overall V10 acceptance.",
            "The V11 writer path is exercised at full history scale; existing small-scale "
            "tests separately cover appending new actions, idempotency and rollback.",
            "The source is independently recovered and byte-checked before and after "
            "candidate construction. Candidate state is compared to V8 recovery.",
            "The V10 control is deleted after measurement; the V11 candidate remains "
            "in the private workspace. Artifacts contain JSON reports only.",
            "Workspace bytes are sampled every 100 ms and are a lower bound; they include "
            "the V8 source and V11 candidate. File-family bytes include main/WAL/SHM/journal.",
            "Million-action acceptance fails if sampled workspace exceeds 1,000,000,000 bytes.",
            "There is one storage sample per arm. Arm order is reversed on Windows; "
            "seal-time differences are exploratory and are not a throughput conclusion.",
            "This certifies full-prefix online sealing, not million-action V11 ingestion "
            "or crash recovery; those remain separate gates.",
        ],
    }
    report_path = root / "online-storage-certification.json"
    with report_path.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
    if million_scale and not all(gates.values()):
        failed = ", ".join(name for name, passed in gates.items() if not passed)
        raise RuntimeError(f"million-action online storage/correctness gates failed: {failed}")
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=500_000)
    parser.add_argument("--identifiers", choices=("short", "long"), default="short")
    parser.add_argument("--worker", choices=STAGES, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        _worker(args.worker, args.workdir, args.pairs, args.identifiers)
    else:
        print(json.dumps(
            certify(args.workdir, pairs=args.pairs, identifiers=args.identifiers),
            indent=2, sort_keys=True, allow_nan=False,
        ), flush=True)


if __name__ == "__main__":
    main()
