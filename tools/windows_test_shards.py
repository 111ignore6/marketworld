"""Deterministic full-inventory pytest sharding; no test may disappear."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import platform
import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from typing import Any


def digest(ids: list[str]) -> str:
    return sha256(("\n".join(sorted(ids)) + "\n").encode()).hexdigest()


def slot(nodeid: str, count: int) -> int:
    # The deadline-sensitive, previously failed real independent
    # worker tests have dedicated fresh Windows runners. The rest still
    # form an exact deterministic partition, never a filtered subset.
    normalized = nodeid.replace("\\", "/")
    if count in (6, 7, 8):
        if normalized == (
            "tests/test_control_economic.py::test_economic_control_dispatch_and_replay_actual_worker"
        ):
            return 4
        if normalized == (
            "tests/test_http_decider.py::"
            "test_actual_separate_http_entrant_continuous_market_and_information"
        ):
            return 5
        if count >= 7 and normalized == (
            "tests/test_control_intraday_market.py::test_real_worker_live_market_poll_and_cancel"
        ):
            return 6
        if count == 8 and normalized == (
            "tests/test_control_economic_matrix.py::test_real_worker_committed_groups_independently_aggregate"
        ):
            return 7
        return int.from_bytes(sha256(nodeid.encode()).digest()[:8], "big") % 4
    return int.from_bytes(sha256(nodeid.encode()).digest()[:8], "big") % count


def runtime_identity() -> dict[str, Any]:
    packages = (
        "marketworld", "pytest", "fastapi", "pydantic", "pydantic-core", "uvicorn",
        "starlette", "httpx", "anyio", "zstandard", "lz4",
    )
    return {
        "python": platform.python_version(), "architecture": platform.machine(),
        "packages": {name: importlib.metadata.version(name) for name in packages},
    }


def collect() -> list[str]:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    ids = []
    for line in result.stdout.splitlines():
        if line.startswith(("tests/", "tests\\")) and "::" in line:
            ids.append(line.strip())
    totals = re.findall(r"(?m)^(\d+) tests? collected\b", result.stdout)
    if not totals or int(totals[-1]) != len(ids) or not ids or len(set(ids)) != len(ids):
        raise RuntimeError("pytest collection inventory could not be reconciled")
    return sorted(ids)


def run(count: int, index: int, output: Path, dry: bool) -> int:
    if count < 2 or count > 8 or not 0 <= index < count:
        raise ValueError("invalid explicit test shard")
    output.mkdir(parents=True, exist_ok=False)
    ids = collect()
    selected = [node for node in ids if slot(node, count) == index]
    if not selected:
        raise RuntimeError("empty shard")
    manifest: dict[str, Any] = {
        "shard_count": count, "index": index, "inventory_count": len(ids),
        "inventory_sha256": digest(ids), "selected_nodeids": selected,
        "runtime_identity": runtime_identity(),
        "selected_sha256": digest(selected), "status": "dry-run" if dry else "running",
        "exit_code": None,
    }
    manifest_path = output / "inventory.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if dry:
        print(f"Inventory {len(ids)}, selected {len(selected)}, dry run only")
        return 0
    args = output / "pytest-args.txt"
    args.write_text("\n".join(selected) + "\n", encoding="utf-8")
    outcomes_path = output / "outcomes.json"
    environment = os.environ.copy()
    environment["MW_TEST_SHARD_REPORT"] = str(outcomes_path.resolve())
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "tools.windows_test_shard_report",
         "@" + str(args.resolve())], env=environment,
    )
    if outcomes_path.is_file():
        outcomes = json.loads(outcomes_path.read_text(encoding="utf-8"))
        if result.returncode != 0:
            manifest["failed_or_partial_nodeids"] = sorted(
                node for node, row in outcomes.items() if "failed" in row.values()
            )
            manifest["actual_reported_nodes"] = len(outcomes)
    if result.returncode == 0:
        outcomes = json.loads(outcomes_path.read_text(encoding="utf-8"))
        if set(outcomes) != set(selected):
            raise RuntimeError("executed node outcomes differ from selected inventory")
        counts = {"passed": 0, "skipped": 0}
        for node, row in outcomes.items():
            if row.get("teardown") != "passed" or "failed" in row.values():
                raise RuntimeError(f"nonpassing or incomplete outcome: {node}")
            if row.get("setup") == "skipped" or row.get("call") == "skipped":
                counts["skipped"] += 1
            elif row == {"setup": "passed", "call": "passed", "teardown": "passed"}:
                counts["passed"] += 1
            else:
                raise RuntimeError(f"unexpected outcome: {node}")
        manifest["actual_outcomes"] = counts
        manifest["actual_nodeids_sha256"] = digest(list(outcomes))
    manifest["exit_code"] = result.returncode
    manifest["status"] = "passed" if result.returncode == 0 else "failed"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return result.returncode


def verify(count: int, root: Path) -> None:
    paths = list(root.rglob("inventory.json"))
    manifests = [json.loads(p.read_text(encoding="utf-8")) for p in paths]
    if len(manifests) != count or {m["index"] for m in manifests} != set(range(count)):
        raise RuntimeError("missing or duplicate test shard")
    runtime = {json.dumps(m["runtime_identity"], sort_keys=True) for m in manifests}
    if len(runtime) != 1:
        raise RuntimeError("shards used different runtime dependencies")
    common = {(m["inventory_count"], m["inventory_sha256"]) for m in manifests}
    if len(common) != 1:
        raise RuntimeError("shards collected different test inventories")
    total, expected = common.pop()
    all_ids = []
    for m in manifests:
        if m["shard_count"] != count:
            raise RuntimeError("incorrect shard count")
        if m["status"] != "passed" or m["exit_code"] != 0:
            raise RuntimeError("shard did not pass")
        ids = m["selected_nodeids"]
        if (
            m.get("actual_nodeids_sha256") != digest(ids)
            or sum(m.get("actual_outcomes", {}).values()) != len(ids)
        ):
            raise RuntimeError("actual executed node coverage differs")
        if digest(ids) != m["selected_sha256"] or any(slot(i, count) != m["index"] for i in ids):
            raise RuntimeError("shard selection differs")
        all_ids.extend(ids)
    if len(all_ids) != total or len(set(all_ids)) != total or digest(all_ids) != expected:
        raise RuntimeError("tests omitted or duplicated across shards")
    passed = sum(m["actual_outcomes"]["passed"] for m in manifests)
    skipped = sum(m["actual_outcomes"]["skipped"] for m in manifests)
    print(f"Verified {total} unique executed/skip outcomes across {count} successful shards: "
          f"{passed} passed, {skipped} skipped")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("run")
    start.add_argument("--count", type=int, required=True)
    start.add_argument("--index", type=int, required=True)
    start.add_argument("--output", type=Path, required=True)
    start.add_argument("--dry-run", action="store_true")
    gate = commands.add_parser("verify")
    gate.add_argument("--count", type=int, required=True)
    gate.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "verify":
        verify(args.count, args.root)
    else:
        raise SystemExit(run(args.count, args.index, args.output, args.dry_run))


if __name__ == "__main__":
    main()
