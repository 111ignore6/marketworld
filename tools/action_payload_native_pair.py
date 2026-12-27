"""Bounded two-source matching experiment; never a completed economic score.

Run on the dedicated Windows experiment branch. One exact parent/candidate
source pair, one Python/dependency installation, fresh private directories.
The only allowed runtime-source delta is the compact SQLite encoder.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import sqlite3
import statistics
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Any

MARKET_WINDOWS = 60
MATCHING_LIMIT = 300
PROOF_LIMIT = 180


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def _source(root: Path, revision: str) -> None:
    if _git(root, "rev-parse", "HEAD") != revision or _git(root, "status", "--porcelain"):
        raise ValueError("source commit differs or source is not clean")
    sys.path.insert(0, str(root / "src"))
    import marketworld
    if not Path(marketworld.__file__).resolve().is_relative_to(root / "src"):
        raise RuntimeError("runtime imported from wrong source")


def _write(path: Path, value: dict[str, Any]) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)


def _run_arm(root: Path, source: Path, windows: int) -> None:
    from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION
    from marketworld.scenarios import economic_trial as trial
    from marketworld.scenarios.batch import _agent_environment
    from marketworld.scenarios.economic_world import WorldConfig
    from marketworld.scenarios.process_decider import ProcessDecider

    root.mkdir()
    agent = root / "agent"
    agent.mkdir()
    probe = source / "examples/entrants/economic_execution_probe.py"
    script_hash = _digest(probe)
    config = WorldConfig(
        42, "supply_crisis", firms=100, background_traders=1000,
        trading_days=60, real_seconds=7200,
    )
    old = trial.execute_background_window
    durability: dict[str, Any] = {}

    class PrefixStop(RuntimeError):
        pass

    def bounded_background(*args: Any, **kwargs: Any):
        manager, tick = args[0], args[6]
        if tick > windows:
            raise PrefixStop("explicit bounded prefix reached")
        if tick == 1:
            db = manager._store._connection
            if db.in_transaction:
                raise RuntimeError("unexpected write transaction before background window")
            durability.update(
                synchronous=db.execute("PRAGMA synchronous").fetchone()[0],
                journal_mode=db.execute("PRAGMA journal_mode").fetchone()[0],
            )
            if durability != {"synchronous": 2, "journal_mode": "delete"}:
                raise RuntimeError("matching arm requires FULL DELETE")
        return old(*args, **kwargs)

    trial.execute_background_window = bounded_background
    try:
        with ProcessDecider(
            [sys.executable, "-I", "-S", str(probe)], agent, 10,
            env=_agent_environment(agent, {}),
        ) as decide:
            trial.run_economic_trial(
                config, root / "world", decide, maker_depth_multiplier=4,
                maker_policy="inventory-v1", background_group_traders=256,
                experimental_large_background_groups=True,
                checkpoint_layout=EQUITY_HISTORY_CHECKPOINT_COMPRESSION, range_codec="zstd-9",
                budget=trial.TrialBudget(MATCHING_LIMIT, 1024**3, 1024**3),
            )
    except PrefixStop:
        pass
    finally:
        trial.execute_background_window = old
    failure = json.loads((root / "world/failure.json").read_text(encoding="utf-8"))
    cadence = failure["experimental_checkpoint_cadence"]
    if (
        failure["error_type"] != "PrefixStop" or failure["completed_windows"] != windows
        or failure["wall_seconds"] > MATCHING_LIMIT
        or (root / "world/report.json").exists()
        or not cadence["due_automatic"]
        or cadence["due_automatic"] != cadence["committed_automatic"]
        or cadence["terminal_written"] or durability != {"synchronous": 2, "journal_mode": "delete"}
        or _digest(probe) != script_hash
    ):
        raise RuntimeError("matching prefix did not meet engineering gates")
    stages = failure["resource_samples"]
    if any(
        int(stage.get("sampled_peak_rss_bytes") or 0) > 1024**3
        or stage["sampled_peak_workspace_bytes"] > 1024**3 for stage in stages.values()
    ):
        raise RuntimeError("matching prefix sampled resource budget exceeded")
    _write(root / "matching.json", {
        "status": "completed_prefix_not_scored", "completed_windows": windows,
        "wall_seconds": failure["wall_seconds"], "totals": failure["totals"],
        "checkpoints": cadence, "durability": durability, "entrant_sha256": script_hash,
        "stages": {key: stages[key] for key in (
            "matching_and_decisions", "sqlite_transaction_body",
            "sqlite_commit_sync", "sqlite_write",
        )},
    })


def _prove(root: Path, windows: int) -> None:
    from marketworld.participants.service import RunManager
    from marketworld.runs.state_stream import stream_state_fingerprint
    from marketworld.scenarios.economic_trial import RUN_ID
    from marketworld.storage.hybrid_recovery import _HybridReadStore

    world = root / "world"
    db = world / "market.sqlite3"
    before = _digest(db)
    started = time.perf_counter()
    action_digest, raw_digest = hashlib.sha256(), hashlib.sha256()
    actions = fills = raw_count = 0
    with closing(_HybridReadStore(db)) as store:
        manager = RunManager(store)
        run = manager.get_run(RUN_ID)
        if run.current_tick != windows + 1:
            raise RuntimeError("recovered prefix cursor differs")
        fingerprint = stream_state_fingerprint(run)
        for row in store.iter_timeline(RUN_ID, include_trades=True):
            if row["event_type"] in ("submit_order", "cancel_order"):
                selected = {k: row[k] for k in (
                    "event_type", "tick", "participant_id", "action_id", "request_hash",
                    "payload", "accepted", "response", "trades",
                )}
                action_digest.update(json.dumps(
                    selected, sort_keys=True, separators=(",", ":"),
                ).encode())
                actions += 1
                fills += len(selected["trades"])
        for row in store._connection.execute(
            "SELECT request_hash,payload_blob,response_json FROM timeline WHERE "
            "event_type IN ('submit_order','cancel_order') ORDER BY sequence"
        ):
            for value in row:
                value = b"S" + value.encode("utf-8") if isinstance(value, str) else b"B" + value
                raw_digest.update(len(value).to_bytes(8, "little"))
                raw_digest.update(value)
            raw_count += 1
    matching = json.loads((root / "matching.json").read_text())
    totals = matching["totals"]
    if (
        raw_count != actions
        or actions != totals["background_submitted"] + totals["background_cancelled"]
        + totals["entrant_actions"]
        or fills != totals["background_fills_on_actions"] + totals["entrant_fills_on_actions"]
        or totals["entrant_actions"] <= 0 or totals["entrant_fills_on_actions"] <= 0
        or before != _digest(db) or time.perf_counter() - started > PROOF_LIMIT
    ):
        raise RuntimeError("independently replayed prefix counts or budget differ")
    _write(root / "proof.json", {
        "status": "independently_verified_prefix", "actions": actions, "fills": fills,
        "domain_sha256": action_digest.hexdigest(), "raw_action_sha256": raw_digest.hexdigest(),
        "state_fingerprint": fingerprint, "database_sha256": before,
        "public_evidence_sha256": _digest(world / "public-window-evidence.jsonl"),
        "database_bytes": db.stat().st_size, "proof_wall_seconds": time.perf_counter() - started,
    })


def _component(root: Path, database: Path, windows: int) -> None:
    from marketworld.storage.sqlite import SQLiteStore

    before = _digest(database)
    # Late matching window input; bound bytes/rows before running repetitions.
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        raw = db.execute(
            "SELECT event_type,payload_blob FROM timeline WHERE tick BETWEEN ? AND ? "
            "AND event_type IN ('submit_order','cancel_order') ORDER BY sequence LIMIT 50001",
            (max(1, windows - 19), windows),
        ).fetchall()
    if not 0 < len(raw) <= 50000 or sum(len(blob) for _, blob in raw) > 16 * 1024**2:
        raise ValueError("component fixture exceeds bounded rows or bytes")
    rows = [(event, SQLiteStore._decode_action_payload(event, blob), blob) for event, blob in raw]
    output_hash = hashlib.sha256()
    for event, payload, blob in rows:
        if SQLiteStore._encode_action_payload(event, payload) != blob:
            raise RuntimeError("actual compact bytes differ")
        output_hash.update(blob)
    times = []
    for _ in range(2):
        started = time.process_time()
        digest = hashlib.sha256()
        for event, payload, _ in rows:
            digest.update(SQLiteStore._encode_action_payload(event, payload))
        times.append(time.process_time() - started)
        if digest.hexdigest() != output_hash.hexdigest():
            raise RuntimeError("repeated component output differs")
    if before != _digest(database):
        raise RuntimeError("component read modified source evidence")
    _write(root, {
        "rows": len(rows), "payload_bytes": sum(len(blob) for _, _, blob in rows),
        "sha256": output_hash.hexdigest(), "input_database_sha256": before,
        "cpu_seconds": times,
    })


def _launch(command: list[str], timeout: int) -> dict[str, Any]:
    started = time.monotonic()
    process = subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL, shell=False, start_new_session=os.name != "nt",
    )
    timed_out = False
    cleanup = True
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            if os.name == "nt":
                result = subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                )
                cleanup = result.returncode == 0
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            cleanup = False
    return {
        "returncode": process.poll(), "timed_out": timed_out,
        "cleanup_completed": cleanup, "wall_seconds": time.monotonic() - started,
    }


def _passed(result: dict[str, Any]) -> bool:
    return result["returncode"] == 0 and not result["timed_out"] and result["cleanup_completed"]


def pair(reference: Path, candidate: Path, output: Path, windows: int) -> None:
    reference, candidate = reference.resolve(strict=True), candidate.resolve(strict=True)
    a, b = (_git(reference, "rev-parse", "HEAD"), _git(candidate, "rev-parse", "HEAD"))
    if _git(candidate, "rev-parse", "HEAD^") != a or a == b:
        raise ValueError("reference is not exact candidate parent")
    if _git(candidate, "diff", "--name-only", a, b, "--", "src") != (
        "src/marketworld/storage/sqlite.py"
    ):
        raise ValueError("runtime source delta is not the isolated compact encoder")
    output.mkdir(parents=True, exist_ok=False)
    evidence: dict[str, Any] = {
        "status": "not_completed", "matching_order": ["reference", "candidate"],
        "component_order": ["reference", "candidate", "candidate", "reference"],
        "reference_commit": a, "candidate_commit": b, "actual_windows": windows,
        "matching_wall_limit_seconds": MATCHING_LIMIT, "proof_wall_limit_seconds": PROOF_LIMIT,
        "arms": {}, "component": [],
    }

    def persist() -> None:
        (output / "public-evidence.json").write_text(
            json.dumps(evidence, indent=2, allow_nan=False), encoding="utf-8",
        )

    paths = {"reference": (reference, a), "candidate": (candidate, b)}

    def child(name: str, command: str, directory: Path, timeout: int, *extra: str):
        source, revision = paths[name]
        return _launch([
            sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
            command, "--source", str(source), "--revision", revision,
            "--output", str(directory), "--windows", str(windows), *extra,
        ], timeout)

    try:
        for name in ("reference", "candidate"):
            directory = output / name
            item: dict[str, Any] = {"status": "failed"}
            evidence["arms"][name] = item
            try:
                item["matching_process"] = child(name, "arm", directory, MATCHING_LIMIT + 30)
                if _passed(item["matching_process"]):
                    item["matching"] = json.loads((directory / "matching.json").read_text())
                    item["proof_process"] = child(name, "proof", directory, PROOF_LIMIT + 10)
                    if _passed(item["proof_process"]):
                        item["proof"] = json.loads((directory / "proof.json").read_text())
                        item["status"] = "independently_verified_prefix"
            except (OSError, ValueError, KeyError):
                item["error_type"] = "arm_evidence_unavailable"
            persist()
        if any(
            evidence["arms"][name]["status"] != "independently_verified_prefix" for name in paths
        ):
            raise RuntimeError("one or more matching prefixes failed")
        left, right = (evidence["arms"][name] for name in ("reference", "candidate"))
        for key in ("actions", "fills", "domain_sha256", "raw_action_sha256",
                    "state_fingerprint", "public_evidence_sha256"):
            if left["proof"][key] != right["proof"][key]:
                raise RuntimeError("paired prefix evidence differs")
        for key in ("totals", "checkpoints", "durability", "entrant_sha256"):
            if left["matching"][key] != right["matching"][key]:
                raise RuntimeError("paired matching settings/evidence differs")
        for index, name in enumerate(evidence["component_order"]):
            target = output / f"component-{index}.json"
            result = child(name, "component", target, 120, "--database",
                           str(output / "reference/world/market.sqlite3"))
            item = {"arm": name, "process": result}
            evidence["component"].append(item)
            if _passed(result):
                item["evidence"] = json.loads(target.read_text())
            persist()
        if any("evidence" not in item for item in evidence["component"]):
            raise RuntimeError("one or more component arms failed")
        keys = ("rows", "payload_bytes", "sha256", "input_database_sha256")
        identities = {
            tuple(item["evidence"][key] for key in keys) for item in evidence["component"]
        }
        if len(identities) != 1:
            raise RuntimeError("component exact byte fixture differs")
        evidence["component_cpu_median_seconds"] = {
            name: statistics.median(
                x for item in evidence["component"] if item["arm"] == name
                for x in item["evidence"]["cpu_seconds"]
            ) for name in paths
        }
        evidence["status"] = "verified_matching_prefix_pair_not_scored"
    finally:
        persist()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("pair")
    run.add_argument("--reference", type=Path, required=True)
    run.add_argument("--candidate", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--local-smoke", action="store_true", help="three-window Linux harness only")
    for name in ("arm", "proof", "component"):
        item = commands.add_parser(name)
        item.add_argument("--source", type=Path, required=True)
        item.add_argument("--revision", required=True)
        item.add_argument("--output", type=Path, required=True)
        item.add_argument("--windows", type=int, choices=(3, MARKET_WINDOWS), required=True)
        if name == "component":
            item.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "pair":
        if not args.local_smoke and os.name != "nt":
            parser.error("original native screen requires Windows")
        pair(args.reference, args.candidate, args.output.resolve(),
             3 if args.local_smoke else MARKET_WINDOWS)
    else:
        _source(args.source.resolve(), args.revision)
        if args.command == "arm":
            _run_arm(args.output.resolve(), args.source.resolve(), args.windows)
        elif args.command == "proof":
            _prove(args.output.resolve(), args.windows)
        else:
            _component(args.output.resolve(), args.database.resolve(), args.windows)


if __name__ == "__main__":
    main()
