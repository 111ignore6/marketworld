"""Single-source million-action archive/hybrid scale certification.

All stages run in fresh processes. Every synthetic database is retained in the
exclusive workspace; only small JSON reports are uploaded by CI.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.benchmarks.archive_scale import workspace_bytes
from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate, _recover_v8
from marketworld.benchmarks.profile import _rss_peak_bytes
from marketworld.benchmarks.storage_metrics import storage_diagnostics
from marketworld.storage.archive_next import archive_next, restore_next
from marketworld.storage.compact_locator import build_compact_locator
from marketworld.storage.hybrid_candidate import build_hybrid
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid

STAGES = ("generate", "archive", "restore", "v9", "v10",
          "recover-v8", "recover-restored", "recover-v9", "recover-v10")
EXTRA_STAGES = ("v9-direct", "recover-v9-direct")


def _worker(
    stage: str, root: Path, pairs: int, codec: str, identifiers: str,
    construction: str = "clone", omit_chain_hashes: bool = False,
    seal_percent: int = 90, omit_locator_run_id: bool = False,
    vacuum_candidate: bool = False,
) -> None:
    source = root / "v8.sqlite3"
    cold = root / "full.mwn"
    restored = root / "restored.sqlite3"
    v9 = root / "v9.sqlite3"
    v10 = root / "v10.sqlite3"
    started = time.perf_counter()
    result: dict[str, Any]
    if stage == "generate":
        result = {}
        _generate(source, pairs, identifiers, result)
        result["database_bytes"] = source.stat().st_size
    elif stage == "archive":
        result = archive_next(source, cold, codec=codec)
    elif stage == "restore":
        result = restore_next(cold, restored)
    elif stage == "v9":
        generated = json.loads((root / "generate.json").read_text(encoding="utf-8"))
        builder = build_hybrid_direct if construction == "direct" else build_hybrid
        result = builder(
            source, v9, RUN_ID,
            through_sequence=max(1, generated["result"]["head_sequence"] * 9 // 10),
            codec=codec,
        )
    elif stage == "v9-direct":
        generated = json.loads((root / "generate.json").read_text(encoding="utf-8"))
        result = build_hybrid_direct(
            source, root / "v9-direct.sqlite3", RUN_ID,
            through_sequence=max(1, generated["result"]["head_sequence"] * 9 // 10),
            codec=codec,
        )
    elif stage == "recover-v9-direct":
        result = recover_hybrid(root / "v9-direct.sqlite3")
    elif stage == "v10":
        if construction == "direct":
            generated = json.loads((root / "generate.json").read_text(encoding="utf-8"))
            result = build_hybrid_direct(
                source, v10, RUN_ID,
                through_sequence=max(
                    1, generated["result"]["head_sequence"] * seal_percent // 100,
                ),
                codec=codec, compact=True, omit_chain_hashes=omit_chain_hashes,
                omit_locator_run_id=omit_locator_run_id,
                vacuum_candidate=vacuum_candidate,
            )
        else:
            result = build_compact_locator(v9, v10)
    elif stage in ("recover-v8", "recover-restored"):
        result = {"runs": _recover_v8(source if stage == "recover-v8" else restored)}
    elif stage in ("recover-v9", "recover-v10"):
        result = recover_hybrid(v9 if stage == "recover-v9" else v10)
    else:
        raise ValueError("unknown certification stage")
    print(json.dumps({
        "stage": stage, "seconds": time.perf_counter() - started,
        "peak_rss_bytes": _rss_peak_bytes(), "result": result,
    }, allow_nan=False))


def _stage(
    stage: str, root: Path, pairs: int, codec: str, identifiers: str,
    construction: str = "clone", omit_chain_hashes: bool = False,
    seal_percent: int = 90, omit_locator_run_id: bool = False,
    vacuum_candidate: bool = False,
) -> dict[str, Any]:
    report = root / f"{stage}.json"
    initial = workspace_bytes(root)
    peak = initial
    samples = 0
    started = time.perf_counter()
    # SQLite may create a temporary file during VACUUM/sort. Direct it into the
    # measured workspace where supported; sampling still cannot see every peak.
    env = {**os.environ, "SQLITE_TMPDIR": str(root), "TMPDIR": str(root)}
    print(f"starting {stage}", flush=True)
    command = [
        sys.executable, "-m", "marketworld.benchmarks.million_certification",
        "--workdir", str(root), "--pairs", str(pairs), "--codec", codec,
        "--identifiers", identifiers, "--worker", stage,
        "--construction", construction, "--seal-percent", str(seal_percent),
        *(["--omit-locator-run-id"] if omit_locator_run_id else []),
        *(["--vacuum-candidate"] if vacuum_candidate else []),
    ]
    if omit_chain_hashes:
        command.append("--omit-chain-hashes")
    with report.open("x", encoding="utf-8") as output:
        child = subprocess.Popen(command, stdout=output, env=env)
        try:
            while child.poll() is None:
                peak = max(peak, workspace_bytes(root))
                samples += 1
                time.sleep(0.1)
            code = child.wait()
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    if code:
        raise RuntimeError(f"stage {stage} exited {code}; partial reports retained")
    data: dict[str, Any] = json.loads(report.read_text(encoding="utf-8"))
    if data["stage"] != stage:
        raise RuntimeError("stage report mismatch")
    data["sampled_workspace_peak_bytes"] = max(peak, workspace_bytes(root))
    data["initial_workspace_bytes"] = initial
    data["sampled_additional_workspace_peak_bytes"] = (
        data["sampled_workspace_peak_bytes"] - initial
    )
    data["disk_samples"] = samples
    data["subprocess_wall_seconds"] = time.perf_counter() - started
    print(json.dumps(data, sort_keys=True, allow_nan=False), flush=True)
    return data


def run_certification(
    root: Path, pairs: int = 500_000, codec: str = "zstd", identifiers: str = "short",
    construction: str = "clone", omit_chain_hashes: bool = False,
    seal_percent: int = 90, omit_locator_run_id: bool = False,
    vacuum_candidate: bool = False,
) -> dict[str, Any]:
    if type(pairs) is not int or not 1 <= pairs <= 500_000:
        raise ValueError("pairs must be 1..500000")
    if codec not in ("zstd", "deflate", "lz4") or identifiers not in ("short", "long"):
        raise ValueError("invalid codec or identifier mode")
    if construction not in ("clone", "direct"):
        raise ValueError("invalid construction mode")
    if omit_chain_hashes and construction != "direct":
        raise ValueError("hashless range blocks require direct construction")
    if omit_locator_run_id and construction != "direct":
        raise ValueError("run-id-free fingerprint locators require direct construction")
    if vacuum_candidate and construction != "direct":
        raise ValueError("candidate VACUUM requires direct construction")
    if type(seal_percent) is not int or not 1 <= seal_percent <= 100:
        raise ValueError("seal_percent must be 1..100")
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    stages = {
        stage: _stage(
            stage, root, pairs, codec, identifiers, construction, omit_chain_hashes,
            seal_percent, omit_locator_run_id, vacuum_candidate,
        ) for stage in STAGES
    }
    generated = stages["generate"]["result"]
    archived = stages["archive"]["result"]
    restored = stages["restore"]["result"]
    expected = stages["recover-v8"]["result"]["runs"]
    if (
        archived["verified"] is not True or restored["verified"] is not True
        or archived["tables"] != restored["tables"] or archived["runs"] != restored["runs"]
        or expected[RUN_ID]["state_fingerprint"] != generated["live_state_fingerprint"]
        or any(stages[stage]["result"]["runs"] != expected for stage in (
            "recover-restored", "recover-v9", "recover-v10",
        ))
        or generated["durable_actions"] != 2 * pairs or generated["fills"] != pairs
    ):
        raise RuntimeError("million-action correctness gate failed")
    sizes = {name: (root / filename).stat().st_size for name, filename in (
        ("v8", "v8.sqlite3"), ("archive", "full.mwn"),
        ("restored", "restored.sqlite3"), ("v9", "v9.sqlite3"), ("v10", "v10.sqlite3"),
    )}
    storage = {
        name: storage_diagnostics(root / filename)
        for name, filename in (
            ("v8", "v8.sqlite3"), ("restored", "restored.sqlite3"),
            ("v9", "v9.sqlite3"), ("v10", "v10.sqlite3"),
        )
    }
    peak = max(stage["sampled_workspace_peak_bytes"] for stage in stages.values())
    rss_values = [stage["peak_rss_bytes"] for stage in stages.values()
                  if stage["peak_rss_bytes"] is not None]
    is_million = pairs == 500_000
    gates = {
        "v10_complete_file_family_le_20pct_of_v8": sizes["v10"] <= sizes["v8"] * 0.2,
        "cold_archive_le_100mb": sizes["archive"] <= 100_000_000,
        "cold_archive_stretch_le_70mb": sizes["archive"] <= 70_000_000,
        "v9_candidate_le_200mb": sizes["v9"] <= 200_000_000,
        "v10_candidate_stretch_le_150mb": sizes["v10"] <= 150_000_000,
        "v9_direct_recovery_le_60s": stages["recover-v9"]["seconds"] <= 60,
        "v10_direct_recovery_stretch_le_30s": stages["recover-v10"]["seconds"] <= 30,
        "durable_actions_per_second_ge_5000": generated["durable_actions_per_second"] >= 5000,
        "durable_actions_per_second_stretch_ge_10000": (
            generated["durable_actions_per_second"] >= 10000
        ),
        "sampled_lab_disk_peak_le_1gb": peak <= 1_000_000_000,
    } if is_million else {}
    result = {
        "report_version": 1, "github_sha": os.environ.get("GITHUB_SHA"),
        "platform": platform.platform(), "python": sys.version.split()[0],
        "block_kernel": os.environ.get("MARKETWORLD_BLOCK_KERNEL", "python"),
        "identifiers": identifiers, "codec": codec, "durable_actions": 2 * pairs,
        "construction": construction,
        "omitted_chain_hashes": omit_chain_hashes,
        "sealed_prefix_percent": seal_percent,
        "omitted_locator_run_id": omit_locator_run_id,
        "vacuum_candidate": vacuum_candidate,
        "fills": pairs, "million_action_scale": is_million,
        "exact_state_match": True, "exact_archive_tables_match": True,
        "database_bytes": sizes, "storage_diagnostics": storage,
        "archive_bytes_per_action": sizes["archive"] / (2 * pairs),
        "sampled_workspace_peak_bytes": peak,
        "max_stage_peak_rss_bytes": max(rss_values) if rss_values else None,
        "million_action_performance_gates": gates, "stages": stages,
        "notes": [
            "Single four-instrument synthetic source; one order pair = two actions and one fill.",
            "Generation times durable gateway commands without tracemalloc; sampled latency "
            "includes one pair in 128, not every action. No external AI latency.",
            "All variants share identical source; full archive restore and direct hybrid "
            "recovery compared to live state including journal digest.",
            "Fresh process per stage; per-stage RSS is not aggregate memory. "
            "Workspace disk sampling is a lower bound, includes retained copies and "
            "visible staging, excludes dependencies and unobserved/OS temp files.",
            "V9/V10 are offline candidates, not online writers. Performance misses "
            "are reported independently of correctness rather than hidden or imputed.",
            "Each gate applies only at one million actions; MB/GB are decimal.",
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
    parser.add_argument("--codec", choices=("zstd", "deflate", "lz4"), default="zstd")
    parser.add_argument("--identifiers", choices=("short", "long"), default="short")
    parser.add_argument("--construction", choices=("clone", "direct"), default="clone")
    parser.add_argument("--omit-chain-hashes", action="store_true")
    parser.add_argument("--seal-percent", type=int, choices=range(1, 101), default=90)
    parser.add_argument("--omit-locator-run-id", action="store_true")
    parser.add_argument("--vacuum-candidate", action="store_true")
    parser.add_argument("--worker", choices=STAGES + EXTRA_STAGES, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        _worker(args.worker, args.workdir, args.pairs, args.codec, args.identifiers,
                args.construction, args.omit_chain_hashes, args.seal_percent,
                args.omit_locator_run_id, args.vacuum_candidate)
    else:
        print(json.dumps(run_certification(
            args.workdir, args.pairs, args.codec, args.identifiers, args.construction,
            args.omit_chain_hashes, args.seal_percent,
            args.omit_locator_run_id,
            args.vacuum_candidate,
        ), indent=2, sort_keys=True, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
