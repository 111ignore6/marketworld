"""Million-action V10-to-V12 migration, anchor and 80% storage certification.

Uses one deterministic synthetic V8 source, builds a fully sealed hashless V10,
migrates it to a new V11 file, and independently compares recovered state.
Each phase runs in a fresh process so its RSS and disk peak remain attributable.
"""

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
from tempfile import TemporaryDirectory
from typing import Any, cast

from marketworld.benchmarks.archive_scale import workspace_bytes
from marketworld.benchmarks.hybrid_advanced import (
    RUN_ID,
    _generate,
    _recover_v8,
    _source_head_hash,
)
from marketworld.benchmarks.profile import _rss_peak_bytes
from marketworld.benchmarks.storage_metrics import storage_diagnostics
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.incremental_anchor import (
    audit_incremental_anchor,
    create_incremental_anchor,
    decode_anchor,
)
from marketworld.storage.locator_migration import migrate_v10_to_v11
from marketworld.storage.packed_locator_migration import migrate_v11_to_v12

STAGES = (
    "generate", "build-v10", "migrate-v11", "recover-v11", "anchor-v11",
    "migrate-v12", "recover-v12", "anchor-v12",
)
SAMPLE_INTERVAL = 0.1


def _file_family(path: Path) -> dict[str, int]:
    family: dict[str, int] = {}
    for suffix in ("", "-wal", "-shm", "-journal"):
        member = path.with_name(path.name + suffix)
        try:
            family[member.name] = member.stat().st_size
        except FileNotFoundError:
            continue
    return family


def _file_family_bytes(path: Path) -> int:
    return sum(_file_family(path).values())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _require_scale_gates(
    pairs: int, *, v8_size: int, v11_size: int, v12_size: int,
    peak_workspace: int, v11_anchor_verified: bool, v12_anchor_verified: bool,
) -> None:
    if pairs != 500_000:
        return
    if not (v11_size <= v8_size * 0.2 and v12_size <= v8_size * 0.2 and v12_size < v11_size):
        raise RuntimeError("million-scale 80% storage reduction gate failed")
    if peak_workspace > 1_000_000_000:
        raise RuntimeError("million-scale sampled workspace exceeded 1 GB")
    if not v11_anchor_verified or not v12_anchor_verified:
        raise RuntimeError("million-scale V11/V12 external anchor audit gate failed")


def _write_private(path: Path, payload: bytes) -> None:
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(payload)


def _worker(stage: str, root: Path, pairs: int, identifiers: str) -> None:
    source = root / "v8.sqlite3"
    v10 = root / "v10.sqlite3"
    v11 = root / "v11-migrated.sqlite3"
    v12 = root / "v12-packed.sqlite3"
    started = time.perf_counter()
    result: dict[str, Any]
    if stage == "generate":
        result = {}
        head = _generate(source, pairs, identifiers, result)
        result["head_sequence"] = head
        result["source_head_hash"] = _source_head_hash(source)
        result["file_family_bytes"] = _file_family_bytes(source)
    elif stage == "build-v10":
        generated = json.loads((root / "generate.json").read_text(encoding="utf-8"))
        head = generated["result"]["head_sequence"]
        result = build_hybrid_direct(
            source, v10, RUN_ID, through_sequence=head, codec="zstd-19",
            compact=True, omit_chain_hashes=True, compact_hex_identifiers=True,
        )
    elif stage == "migrate-v11":
        before = _sha256(v10)
        result = migrate_v10_to_v11(v10, v11)
        after = _sha256(v10)
        result["source_bytes_identical"] = before == after
        # Keep local absolute paths out of benchmark artifacts and CI logs.
        result["database"] = v11.name
        if before != after:
            raise RuntimeError("migration changed source database bytes")
    elif stage == "recover-v11":
        recovered = recover_hybrid(v11)
        expected = _recover_v8(source)
        generated = json.loads((root / "generate.json").read_text(encoding="utf-8"))
        if (
            recovered["verified"] is not True
            or recovered["runs"] != expected
            or recovered["runs"][RUN_ID]["state_fingerprint"]
            != generated["result"]["live_state_fingerprint"]
        ):
            raise RuntimeError("migrated V11 recovery differs from source V8 state")
        result = {
            "verified": True,
            "exact_independent_state_match": True,
            "runs": recovered["runs"],
        }
    elif stage == "migrate-v12":
        before = _sha256(v11)
        result = migrate_v11_to_v12(v11, v12)
        after = _sha256(v11)
        result["source_bytes_identical"] = before == after
        result["database"] = v12.name
        if before != after:
            raise RuntimeError("packed-locator migration changed V11 source database bytes")
    elif stage == "recover-v12":
        recovered = recover_hybrid(v12)
        expected = _recover_v8(source)
        generated = json.loads((root / "generate.json").read_text(encoding="utf-8"))
        if (
            recovered["verified"] is not True
            or recovered["runs"] != expected
            or recovered["runs"][RUN_ID]["state_fingerprint"]
            != generated["result"]["live_state_fingerprint"]
        ):
            raise RuntimeError("migrated V12 recovery differs from source V8 state")
        result = {
            "verified": True,
            "exact_independent_state_match": True,
            "runs": recovered["runs"],
        }
    elif stage in ("anchor-v11", "anchor-v12"):
        candidate = v11 if stage == "anchor-v11" else v12
        expected_version = 11 if stage == "anchor-v11" else 12
        # Keep the authentication material outside the database and out of
        # reports. Exercise an external file handoff, then remove it before
        # the worker exits and before artifact collection.
        with TemporaryDirectory(prefix=f"{stage}-auth-", dir=root) as auth_dir:
            auth_root = Path(auth_dir)
            key = os.urandom(32)
            token = create_incremental_anchor(source, candidate, RUN_ID, key=key)
            _write_private(auth_root / "anchor.key", key)
            _write_private(auth_root / "anchor.token", token)
            external_key = (auth_root / "anchor.key").read_bytes()
            external_token = (auth_root / "anchor.token").read_bytes()
            decoded = decode_anchor(external_token, external_key)
            audit = audit_incremental_anchor(
                source, candidate, RUN_ID, external_token, key=external_key,
            )
            result = {
                "verified": audit["verified"] is True and audit["full_audit"] is True,
                "full_audit": audit["full_audit"],
                "version": decoded.version,
                "sealed_through": decoded.through_sequence,
                "blocks": decoded.block_count,
                "token_bytes": len(external_token),
            }
        result["external_auth_files_cleaned"] = not auth_root.exists()
        generated = json.loads((root / "generate.json").read_text(encoding="utf-8"))
        if (
            result["verified"] is not True
            or result["version"] != expected_version
            or result["sealed_through"] != generated["result"]["head_sequence"]
            or result["external_auth_files_cleaned"] is not True
        ):
            raise RuntimeError(f"{stage} external full audit did not verify")
    else:
        raise ValueError("unknown migration certification stage")

    print(json.dumps({
        "stage": stage,
        "worker_seconds": time.perf_counter() - started,
        "peak_rss_bytes": _rss_peak_bytes(),
        "result": result,
    }, allow_nan=False))


def _run_stage(stage: str, root: Path, pairs: int, identifiers: str) -> dict[str, Any]:
    report_path = root / f"{stage}.json"
    before = workspace_bytes(root)
    peak = before
    samples = 0
    command = [
        sys.executable, "-m", "marketworld.benchmarks.v11_migration_certification",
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
        raise RuntimeError(f"migration certification stage {stage} failed with exit code {code}")
    data = cast(dict[str, Any], json.loads(report_path.read_text(encoding="utf-8")))
    if data["stage"] != stage:
        raise RuntimeError("migration certification stage report mismatch")
    data["workspace_bytes_before"] = before
    data["sampled_workspace_peak_bytes"] = max(peak, workspace_bytes(root))
    data["sampled_workspace_growth_bytes"] = data["sampled_workspace_peak_bytes"] - before
    data["disk_sample_count"] = samples
    data["subprocess_wall_seconds"] = time.perf_counter() - started
    return data


def certify(
    root: Path, *, pairs: int = 500_000, identifiers: str = "short",
) -> dict[str, Any]:
    if type(pairs) is not int or not 1 <= pairs <= 500_000:
        raise ValueError("pairs must be 1..500000")
    if identifiers not in ("short", "long"):
        raise ValueError("identifiers must be short or long")
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    stages = {
        stage: _run_stage(stage, root, pairs, identifiers)
        for stage in STAGES
    }
    generated = stages["generate"]["result"]
    migration = stages["migrate-v11"]["result"]
    recovered = stages["recover-v11"]["result"]
    packed_migration = stages["migrate-v12"]["result"]
    packed_recovered = stages["recover-v12"]["result"]
    if (
        generated["durable_actions"] != 2 * pairs
        or generated["fills"] != pairs
        or migration["source_retained"] is not True
        or migration["source_bytes_identical"] is not True
        or migration["exact_independent_recovery_match"] is not True
        or migration["external_v10_anchor_reissue_required"] is not True
        or recovered["verified"] is not True
        or recovered["exact_independent_state_match"] is not True
        or packed_migration["source_retained"] is not True
        or packed_migration["source_bytes_identical"] is not True
        or packed_migration["exact_independent_recovery_match"] is not True
        or packed_migration["read_only_candidate"] is not True
        or packed_recovered["verified"] is not True
        or packed_recovered["exact_independent_state_match"] is not True
        or stages["anchor-v11"]["result"]["verified"] is not True
        or stages["anchor-v12"]["result"]["verified"] is not True
    ):
        raise RuntimeError("V10/V11/V12 migration correctness gate failed")

    paths = {
        "v8": root / "v8.sqlite3",
        "v10": root / "v10.sqlite3",
        "v11_migrated": root / "v11-migrated.sqlite3",
        "v12_packed": root / "v12-packed.sqlite3",
    }
    diagnostics = {name: storage_diagnostics(path) for name, path in paths.items()}
    # Read-only SQLite diagnostics may create zero-length WAL/SHM coordination
    # files. Capture all file families after every diagnostic connection closes.
    families = {name: _file_family(path) for name, path in paths.items()}
    for name, diagnostic in diagnostics.items():
        diagnostic["file_family_bytes"] = families[name]
    sizes = {name: sum(family.values()) for name, family in families.items()}
    for name, path in paths.items():
        if sizes[name] != _file_family_bytes(path):
            raise RuntimeError(f"{name} file-family measurement changed")
    v8_size = sizes["v8"]
    v11_size = sizes["v11_migrated"]
    v12_size = sizes["v12_packed"]
    million_scale = pairs == 500_000
    peak_workspace = max(
        int(stage["sampled_workspace_peak_bytes"]) for stage in stages.values()
    )
    _require_scale_gates(
        pairs, v8_size=v8_size, v11_size=v11_size, v12_size=v12_size,
        peak_workspace=peak_workspace,
        v11_anchor_verified=stages["anchor-v11"]["result"]["verified"],
        v12_anchor_verified=stages["anchor-v12"]["result"]["verified"],
    )
    rss = [
        int(stage["peak_rss_bytes"])
        for stage in stages.values()
        if stage["peak_rss_bytes"] is not None
    ]
    result = {
        "report_version": 3,
        "range_block_version": 3,
        "range_codec": "zstd-19",
        "environment": {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "sqlite": sqlite3.sqlite_version,
            "github_sha": os.environ.get("GITHUB_SHA"),
        },
        "workload": {
            "durable_actions": 2 * pairs,
            "matched_pairs": pairs,
            "fills": generated["fills"],
            "identifiers": identifiers,
            "head_sequence": generated["head_sequence"],
            "source_head_hash": generated["source_head_hash"],
            "live_state_fingerprint": generated["live_state_fingerprint"],
        },
        "storage": {
            "file_family_bytes": sizes,
            "diagnostics": diagnostics,
            "v11_reduction_percent_vs_v8": 100.0 * (v8_size - v11_size) / v8_size,
            "v12_reduction_percent_vs_v8": 100.0 * (v8_size - v12_size) / v8_size,
            "v12_bytes_saved_vs_v11": v11_size - v12_size,
            "v11_80_percent_ceiling_bytes": int(v8_size * 0.2),
            "v12_80_percent_ceiling_bytes": int(v8_size * 0.2),
        },
        "exact_state_match": True,
        "source_bytes_unchanged": True,
        "million_action_scale": million_scale,
        "gates": {
            "migrated_v11_file_family_le_20pct_of_v8": v11_size <= v8_size * 0.2,
            "packed_v12_file_family_le_20pct_of_v8": v12_size <= v8_size * 0.2,
            "packed_v12_smaller_than_v11": v12_size < v11_size,
            "sampled_workspace_peak_le_1gb": peak_workspace <= 1_000_000_000,
            "v11_external_anchor_full_audit": stages["anchor-v11"]["result"]["verified"],
            "v12_external_anchor_full_audit": stages["anchor-v12"]["result"]["verified"],
        } if million_scale else {},
        "sampled_workspace_peak_bytes": peak_workspace,
        "max_stage_peak_rss_bytes": max(rss) if rss else None,
        "stages": stages,
        "notes": [
            "One deterministic synthetic V8 source; V10 is fully sealed with Zstd level 19 "
            "and hashless compact-hex range v3 blocks.",
            "V10-to-V11 migration writes a new file, retains byte-identical V10 source, "
            "and verifies exact independent recovery before publication.",
            "V11-to-V12 migration writes a new packed-locator copy, retains byte-identical "
            "V11 source, and remains read-only pending append and crash certification.",
            "V11 and V12 external HMAC/MMR anchors are created and fully audited in isolated "
            "fresh-process stages; ephemeral key/token files stay outside databases and are "
            "deleted before artifact collection. Reports contain no secret material.",
            "File-family bytes include the SQLite main, WAL, SHM and rollback journal files.",
            "Each stage is a fresh process. Disk sampling is a 100 ms lower bound over visible "
            "workspace files; process RSS is stage-local.",
            "The 80% storage gates apply only to the pinned million-action workload; "
            "smaller runs report feasibility data.",
        ],
    }
    with (root / "certification.json").open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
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
