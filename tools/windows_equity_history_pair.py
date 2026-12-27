"""Opt-in native original-scale equity-history checkpoint diagnostic, no formal score."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from base64 import urlsafe_b64encode
from collections import Counter
from collections.abc import Callable
from contextlib import ExitStack, closing
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

import zstandard

from marketworld.control.resources import sample_process, workspace_size
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import (
    DEFAULT_CHECKPOINT_INTERVAL_EVENTS,
    EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
)
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market import build_roster, execute_background_window
from marketworld.scenarios.economic_trial import (
    RUN_ID,
    TrialBudget,
    TrialBudgetExceeded,
    _check_budget,
    _init_manifest,
    _specs,
)
from marketworld.scenarios.economic_world import PublicSentiment, WorldConfig, generate_world
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.stage_profile import StageProfiler
from marketworld.storage.v10_init import initialize_v10

LAYOUTS = {
    "reference": RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    "equity-history": EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
}
# A's fixed 60-window benchmark uses 300s for matching. Offline evidence is a
# separate bounded stage, not a reason to move the original matching deadline.
WALL = {6: 300, 60: 300, 360: 900}


def _write(path: Path, data: dict[str, Any]) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False),
                         encoding="utf-8")
    temporary.replace(path)


def _runtime() -> dict[str, Any]:
    return {
        "native_windows": sys.platform == "win32",
        "python": list(sys.version_info[:3]), "python_zstandard": zstandard.__version__,
        "zstd": list(zstandard.ZSTD_VERSION), "backend": zstandard.backend,
    }


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _observe(
    root: Path, started: float, budget: TrialBudget, public: dict[str, Any],
    profiler: StageProfiler,
) -> None:
    _check_budget(root, started, budget)
    measurement = sample_process(os.getpid())
    if measurement is None:
        raise RuntimeError("cannot sample diagnostic process")
    public["sampled_peak_rss_bytes"] = max(
        public["sampled_peak_rss_bytes"], measurement.rss_bytes,
    )
    public["sampled_peak_workspace_bytes"] = max(
        public["sampled_peak_workspace_bytes"], workspace_size(root),
    )
    sampled = profiler.report().get("diagnostic_arm", {})
    public["sampled_peak_rss_bytes"] = max(
        public["sampled_peak_rss_bytes"], int(sampled.get("sampled_peak_rss_bytes") or 0),
    )
    public["sampled_peak_workspace_bytes"] = max(
        public["sampled_peak_workspace_bytes"],
        int(sampled.get("sampled_peak_workspace_bytes") or 0),
    )
    for resource, field, limit in (
        ("rss_bytes", "sampled_peak_rss_bytes", budget.rss_bytes),
        ("workspace_bytes", "sampled_peak_workspace_bytes", budget.workspace_bytes),
    ):
        if public[field] > limit:
            raise TrialBudgetExceeded(resource, public[field], limit)


def domain_event(event: dict[str, Any]) -> bytes | None:
    """Different layout marker hashes are intentional; compare business events."""
    if event["event_type"] == "checkpoint_created":
        return None
    fields = {
        "tick", "event_type", "participant_id", "action_id", "request_hash", "payload",
        "accepted", "response", "trades",
    }
    if set(event) != fields | {"sequence", "previous_hash", "event_hash", "hash_version"}:
        raise ValueError("unexpected durable event projection")
    return _canonical({field: event[field] for field in fields})


def _oracle(db: Path, layout: str, observe: Callable[[], None]) -> dict[str, Any]:
    """Independent read-only chain/state and canonical domain event proof."""
    before = _digest(db)
    started = time.perf_counter()
    with closing(_HybridReadStore(db)) as store:
        if store._connection.execute("PRAGMA user_version").fetchone()[0] != 14:
            raise RuntimeError("expected V14")
        if not store.verify_hash_chain(RUN_ID):
            raise RuntimeError("invalid durable chain")
        observe()
        recovery_start = time.perf_counter()
        run = RunManager(store).get_run(RUN_ID)
        recovery_seconds = time.perf_counter() - recovery_start
        state = stream_state_fingerprint(run)
        samples = sum(len(curve) for curve in run._equity_samples.values())
        observe()
        head = store._connection.execute(
            "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (RUN_ID,),
        ).fetchone()
        chain = sha256()
        domain = sha256()
        count = Counter()
        markers = []
        for event in store.iter_timeline(RUN_ID, include_trades=True):
            count["events"] += 1
            chain.update(int(event["sequence"]).to_bytes(8, "big"))
            chain.update(bytes(event["event_hash"]))
            if event["event_type"] == "checkpoint_created":
                payload = event["payload"]
                if payload["compression"] != layout:
                    raise RuntimeError("mixed checkpoint layouts")
                history = payload.get("equity_history")
                if (history is not None) != (layout == EQUITY_HISTORY_CHECKPOINT_COMPRESSION):
                    raise RuntimeError("checkpoint marker layout differs")
                markers.append({
                    "sequence": event["sequence"], "tick": event["tick"],
                    "blob_bytes": payload["state_size_bytes"],
                    "marker_payload_bytes": len(_canonical(payload)),
                    "delta_text_bytes": len(history["zstd_base64"]) if history else 0,
                    "new_sample_ticks": (
                        history["end_tick_index"] - history["first_tick_index"] if history else None
                    ),
                })
                continue
            encoded = domain_event(event)
            assert encoded is not None
            domain.update(len(encoded).to_bytes(8, "big"))
            domain.update(encoded)
            count["domain_events"] += 1
            if event["event_type"] in ("submit_order", "cancel_order"):
                count["actions"] += 1
                count["accepted"] += int(event["accepted"] is True)
                count["fills"] += len(event["trades"])
        if count["events"] != head[0] or not markers:
            raise RuntimeError("incomplete checkpoint timeline")
        retained = []
        for sequence, blob, state_hash, compression in store._connection.execute(
            "SELECT sequence,state_blob,state_hash,compression FROM checkpoints "
            "WHERE run_id=? ORDER BY sequence", (RUN_ID,),
        ):
            if sha256(blob).digest() != state_hash or compression != layout:
                raise RuntimeError("retained checkpoint proof differs")
            retained.append({"sequence": sequence, "bytes": len(blob)})
        if len(retained) != 2:
            raise RuntimeError("expected ordinary two-snapshot retention")
        if layout == EQUITY_HISTORY_CHECKPOINT_COMPRESSION and (
            sum(row["new_sample_ticks"] for row in markers) * len(run._equity_samples) != samples
        ):
            raise RuntimeError("cumulative immutable sample coverage differs")
        result = {
            "chain_independently_verified": True, "state_fingerprint": state,
            "status": run.status.value, "current_tick": run.current_tick,
            "equity_samples": samples, "head_sequence": head[0], "head_hash": bytes(head[1]).hex(),
            "raw_chain_sha256": chain.hexdigest(), "domain_evidence_sha256": domain.hexdigest(),
            "counts": dict(count), "checkpoint_markers": markers,
            "retained_checkpoints": retained, "retained_checkpoint_bytes": sum(
                row["bytes"] for row in retained
            ), "all_checkpoint_blob_bytes_written": sum(row["blob_bytes"] for row in markers),
            "all_marker_payload_bytes": sum(row["marker_payload_bytes"] for row in markers),
            "all_delta_text_bytes": sum(row["delta_text_bytes"] for row in markers),
            "independent_recovery_seconds": recovery_seconds,
        }
    if _digest(db) != before:
        raise RuntimeError("independent read-only oracle modified database")
    observe()
    return {**result, "database_sha256": before, "database_bytes": db.stat().st_size,
            "oracle_wall_seconds": time.perf_counter() - started}


def _genesis_copy(db: Path, expected: str, observe: Callable[[], None]) -> dict[str, Any]:
    """Delete only disposable snapshots on a private copy; replay every marker."""
    before = _digest(db)
    copy = db.with_name("private-genesis-proof.sqlite3")
    shutil.copyfile(db, copy)
    try:
        with closing(sqlite3.connect(copy)) as conn:
            snapshots = conn.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0]
            conn.execute("DELETE FROM checkpoints")
            conn.commit()
        observe()
        start = time.perf_counter()
        with closing(_HybridReadStore(copy)) as store:
            run = RunManager(store).get_run(RUN_ID)
            fingerprint = stream_state_fingerprint(run)
            if fingerprint != expected:
                raise RuntimeError("genesis replay semantic state differs")
            observe()
        if _digest(db) != before:
            raise RuntimeError("genesis copy proof touched original")
        return {"verified": True, "removed_disposable_snapshots": snapshots,
                "state_fingerprint": fingerprint, "seconds": time.perf_counter() - start}
    finally:
        copy.unlink(missing_ok=True)


def _arm(root: Path, report: Path, name: str, windows: int, *, local_smoke: bool) -> int:
    started = time.perf_counter()
    budget = TrialBudget(wall_seconds=WALL[windows])
    layout = LAYOUTS[name]
    public: dict[str, Any] = {
        "arm": name, "status": "partial", "target_windows": windows, "completed_windows": 0,
        "runtime": _runtime(), "matching_and_evidence_stage_budget": asdict(budget),
        "sampled_peak_rss_bytes": 0, "sampled_peak_workspace_bytes": 0,
        "counts": {}, "formal_score": None, "windows": [],
    }
    root.mkdir(exist_ok=False)
    counts: Counter[str] = Counter()
    checkpoint_times: list[dict[str, float]] = []
    original = RunManager.checkpoint_run

    def measured_checkpoint(manager: RunManager, run_id: str) -> int:
        t, cpu = time.perf_counter(), time.process_time()
        sequence = original(manager, run_id)
        checkpoint_times.append({
            "wall_seconds": time.perf_counter() - t, "cpu_seconds": time.process_time() - cpu,
        })
        return sequence

    RunManager.checkpoint_run = measured_checkpoint
    result_code = 1
    sampling = ExitStack()
    profiler = sampling.enter_context(StageProfiler(root, sample_interval_seconds=0.1))
    sampling.enter_context(profiler.measure("diagnostic_arm"))
    try:
        if not local_smoke and sys.platform != "win32":
            raise RuntimeError("native Windows runtime required")
        world = generate_world(WorldConfig(
            42, "supply_crisis", firms=100, background_traders=1000,
            trading_days=60, real_seconds=7200,
        ))
        manifest = _init_manifest(world, 4, "legacy")
        credentials = {
            p.participant_id: urlsafe_b64encode(sha256(
                ("grouped-native-diagnostic:" + p.participant_id).encode(),
            ).digest()).decode().rstrip("=")
            for p in manifest.participants
        }
        db = root / "market.sqlite3"
        initialized = initialize_v10(
            db, manifest, engine="v14-lab", codec="zstd-9", participant_tokens=credentials,
            checkpoint_layout=layout if name == "equity-history" else None,
        )
        tokens = initialized["participant_tokens"]
        roster = build_roster(
            _specs(world), world.config.background_traders, world.config.seed,
            maker_depth_multiplier=4,
            listed_shares={firm.symbol: firm.shares for firm in world.firms},
        )
        sentiment = PublicSentiment(world.config.windows_per_day)
        industries = {firm.symbol: firm.industry for firm in world.firms}
        _observe(root, started, budget, public, profiler)
        with open_hybrid_manager(db, checkpoint_layout=layout) as manager:
            principals = {
                t.participant_id: manager.authenticate(RUN_ID, tokens[t.participant_id])
                for t in roster
            }
            entrant = manager.authenticate(RUN_ID, tokens["entrant"])
            fill_sequence, fill_index = 1, 0
            matching_start, cpu_start = time.perf_counter(), time.process_time()
            for number, window in enumerate(world.trading[:windows], 1):
                _observe(root, started, budget, public, profiler)
                window_start, window_cpu = time.perf_counter(), time.process_time()
                previous = manager._checkpoint_sequences[RUN_ID]
                assert previous is not None and manager._store is not None
                before = manager._store.timeline_head_sequence(RUN_ID)
                due = before + 1 - previous >= DEFAULT_CHECKPOINT_INTERVAL_EVENTS
                before_measurements = len(checkpoint_times)
                manager.advance_run(RUN_ID, number)
                wrote = manager._checkpoint_sequences[RUN_ID] != previous
                if due != wrote or RUN_ID in manager._checkpoint_errors:
                    raise RuntimeError("automatic checkpoint omitted or deferred")
                advance_seconds = time.perf_counter() - window_start
                signal = dict(sentiment.update(window))
                background_start = time.perf_counter()
                result = execute_background_window(
                    manager, RUN_ID, roster, principals, dict(window.reference_ticks),
                    world.config.seed, number, group_traders=64,
                    sentiments={s: signal[i] for s, i in industries.items()},
                    maker_policy="inventory-v1",
                )
                background_seconds = time.perf_counter() - background_start
                observation_start = time.perf_counter()
                counts.update(asdict(result))
                manager.observation(entrant)
                page = manager.fills(entrant, fill_sequence, fill_index, limit=256)
                if page.fills:
                    raise RuntimeError("cash-only diagnostic entered a trade")
                fill_sequence, fill_index = page.next_sequence, page.next_trade_index
                public["windows"].append({
                    "window": number, "wall_seconds": time.perf_counter() - window_start,
                    "cpu_seconds": time.process_time() - window_cpu,
                    "advance_seconds": advance_seconds, "background_seconds": background_seconds,
                    "observation_seconds": time.perf_counter() - observation_start,
                    "actions": result.submitted + result.cancelled,
                    "fills": result.fills_on_actions, "checkpoint_written": wrote,
                    "checkpoint_seconds": sum(
                        row["wall_seconds"] for row in checkpoint_times[before_measurements:]
                    ),
                })
                public["completed_windows"] = number
                public["counts"] = dict(counts)
                _observe(root, started, budget, public, profiler)
                _write(report, public)
            public["matching_wall_seconds"] = time.perf_counter() - matching_start
            public["matching_cpu_seconds"] = time.process_time() - cpu_start
            # Explicit final matching-prefix snapshot, no synthetic terminal advance.
            manager.checkpoint_run(RUN_ID)
            run = manager.get_run(RUN_ID)
            public["live_state_fingerprint"] = stream_state_fingerprint(run)
            public["live_equity_samples"] = sum(
                len(curve) for curve in run._equity_samples.values()
            )
            if (len(run._equity_samples) != len(manifest.participants)
                or public["live_equity_samples"] != len(manifest.participants) * windows):
                raise RuntimeError("live equity sample coverage differs")
            head = manager._store.timeline_head_sequence(RUN_ID)
            _observe(root, started, budget, public, profiler)
        del manager, run
        public["checkpoint_wall_seconds"] = sum(x["wall_seconds"] for x in checkpoint_times)
        public["checkpoint_cpu_seconds"] = sum(x["cpu_seconds"] for x in checkpoint_times)
        public["checkpoint_writes"] = len(checkpoint_times)
        public["matching_stage_wall_seconds"] = time.perf_counter() - started
        public["matching_stage_profile"] = profiler.report()
        public["matching_stage_sampled_peak_rss_bytes"] = public["sampled_peak_rss_bytes"]
        public["matching_stage_sampled_peak_workspace_bytes"] = public[
            "sampled_peak_workspace_bytes"
        ]
        subset_size = min(10, windows // 2)

        def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
            return {"first_window": rows[0]["window"], "last_window": rows[-1]["window"],
                    **{key: median(row[key] for row in rows) for key in (
                        "wall_seconds", "cpu_seconds", "advance_seconds", "background_seconds",
                        "observation_seconds", "checkpoint_seconds",
                    )}}

        public["early_window_medians"] = summarize(public["windows"][:subset_size])
        public["late_window_medians"] = summarize(public["windows"][-subset_size:])
        proof_start = time.perf_counter()

        def observe() -> None:
            _observe(root, proof_start, budget, public, profiler)

        public["hot_oracle"] = _oracle(db, layout, observe)
        hot = public["hot_oracle"]
        if (
            hot["state_fingerprint"] != public["live_state_fingerprint"]
            or hot["equity_samples"] != public["live_equity_samples"]
            or hot["current_tick"] != windows or hot["status"] != "running"
            or hot["counts"]["actions"] != counts["submitted"] + counts["cancelled"]
            or hot["counts"]["accepted"] != counts["accepted"] + counts["cancelled_accepted"]
            or hot["counts"]["fills"] != counts["fills_on_actions"]
            or len(hot["checkpoint_markers"]) != public["checkpoint_writes"]
        ):
            raise RuntimeError("hot independent state/counts differ")
        seal_start = time.perf_counter()
        seal = seal_hybrid_hot(
            db, RUN_ID, through_sequence=head, codec="zstd-9", omit_chain_hashes=True,
            compact_hex_identifiers=True, reference_trade_order_ids=True,
        )
        if seal.get("verified") is not True:
            raise RuntimeError("prefix seal was not independently verified")
        public["seal_wall_seconds"] = time.perf_counter() - seal_start
        observe()
        public["sealed_oracle"] = _oracle(db, layout, observe)
        sealed = public["sealed_oracle"]
        for key in (
            "state_fingerprint", "equity_samples", "head_sequence", "head_hash", "raw_chain_sha256",
            "domain_evidence_sha256", "counts", "checkpoint_markers", "retained_checkpoints",
        ):
            if sealed[key] != hot[key]:
                raise RuntimeError("sealed evidence differs from verified hot prefix")
        # Both arms independently replay from genesis. No retained snapshot is
        # allowed to hide a different prefix; new marker deltas compare live.
        public["genesis_copy_replay"] = _genesis_copy(
            db, public["live_state_fingerprint"], observe,
        )
        observe()
        public["evidence_stage_wall_seconds"] = time.perf_counter() - proof_start
        public["status"] = "bounded_prefix_verified"
        result_code = 0
    except Exception as exc:
        public["status"] = "failed"
        public["error_type"] = type(exc).__name__
        if isinstance(exc, TrialBudgetExceeded):
            public["budget_exceeded"] = {
                "resource": exc.resource, "observed": exc.observed, "limit": exc.limit,
            }
        result_code = 1
    finally:
        public["checkpoint_writes"] = len(checkpoint_times)
        public["checkpoint_wall_seconds"] = sum(x["wall_seconds"] for x in checkpoint_times)
        public["checkpoint_cpu_seconds"] = sum(x["cpu_seconds"] for x in checkpoint_times)
        RunManager.checkpoint_run = original
        sampling.close()
        public["stage_profile"] = profiler.report()
        sampled = public["stage_profile"].get("diagnostic_arm", {})
        public["sampled_stage_resources"] = sampled
        for resource, field, limit in (
            ("rss_bytes", "sampled_peak_rss_bytes", budget.rss_bytes),
            ("workspace_bytes", "sampled_peak_workspace_bytes", budget.workspace_bytes),
        ):
            public[field] = max(public[field], int(sampled.get(field) or 0))
            if public[field] > limit and result_code == 0:
                public["status"] = "failed"
                public["budget_exceeded"] = {
                    "resource": resource, "observed": public[field], "limit": limit,
                }
                result_code = 1
        public["wall_seconds"] = time.perf_counter() - started
        _write(report, public)
    return result_code


def compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, bool]:
    reference, lab = a["sealed_oracle"], b["sealed_oracle"]
    return {
        "counts": a["counts"] == b["counts"] and reference["counts"] == lab["counts"],
        "domain_evidence": reference["domain_evidence_sha256"] == lab["domain_evidence_sha256"],
        "live_state": a["live_state_fingerprint"] == b["live_state_fingerprint"],
        "independent_state": reference["state_fingerprint"] == lab["state_fingerprint"],
        "all_equity_samples": reference["equity_samples"] == lab["equity_samples"],
        "same_checkpoint_boundaries": [
            (x["sequence"], x["tick"]) for x in reference["checkpoint_markers"]
        ] == [(x["sequence"], x["tick"]) for x in lab["checkpoint_markers"]],
        "separate_verified_chains": (
            reference["chain_independently_verified"] and lab["chain_independently_verified"]
            and reference["head_hash"] != lab["head_hash"]
        ),
        "full_genesis_replay": (
            a["genesis_copy_replay"]["verified"] and b["genesis_copy_replay"]["verified"]
            and a["genesis_copy_replay"]["state_fingerprint"]
            == b["genesis_copy_replay"]["state_fingerprint"]
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--windows", type=int, choices=(60, 360), default=60)
    parser.add_argument("--source-commit", default=os.environ.get("GITHUB_SHA"))
    parser.add_argument("--local-smoke", action="store_true",
                        help="six windows; never native acceptance")
    parser.add_argument("--arm", choices=LAYOUTS, help=argparse.SUPPRESS)
    parser.add_argument("--work", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.local_smoke and not re.fullmatch(r"[0-9a-f]{40}", args.source_commit or ""):
        parser.error("native experiment requires an exact source commit")
    windows = 6 if args.local_smoke else args.windows
    if args.arm is not None:
        if args.work is None:
            parser.error("child arm needs private directory")
        return _arm(args.work, args.output, args.arm, windows, local_smoke=args.local_smoke)
    args.output.mkdir(exist_ok=False, parents=True)
    result: dict[str, Any] = {
        "status": "partial", "native_windows_required": not args.local_smoke,
        "scope": "bounded original-scale online matched prefix; no formal score or promotion",
        "target_windows": windows, "runtime": _runtime(), "arms": {},
        "source_commit": args.source_commit,
    }
    output = args.output / "summary.json"
    _write(output, result)
    if not args.local_smoke and sys.platform != "win32":
        result["status"] = "unsupported_runtime"
        _write(output, result)
        return 1
    for name in LAYOUTS:
        with TemporaryDirectory(prefix=f"mw-equity-{name}-") as private:
            report = Path(private) / "progress.json"
            command = [
                sys.executable, "-IB", "-X", "utf8", str(Path(__file__).resolve()), "--arm", name,
                "--output", str(report), "--work", str(Path(private) / "run"),
                "--windows", str(args.windows),
                *(["--source-commit", args.source_commit] if args.source_commit else []),
                *(["--local-smoke"] if args.local_smoke else []),
            ]
            try:
                process = subprocess.run(
                    command, timeout=2 * WALL[windows] + 20, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
                )
                returncode = process.returncode
            except subprocess.TimeoutExpired:
                returncode = -1
            data = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
            result["arms"][name] = {"child_returncode": returncode, **data}
            # Never turn an early failure into evidence for the other arm.
            # Independent private directories mean the second still runs.
            _write(output, result)
    if any(
        arm["child_returncode"] != 0 or arm.get("status") != "bounded_prefix_verified"
        for arm in result["arms"].values()
    ):
        result["status"] = "bounded_arm_failed"
        _write(output, result)
        return 1
    checks = compare(result["arms"]["reference"], result["arms"]["equity-history"])
    result["strict_parity"] = checks
    result["status"] = "verified_native_pair" if all(checks.values()) else "parity_failed"
    if args.local_smoke and all(checks.values()):
        result["status"] = "local_smoke_verified"
    _write(output, result)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
