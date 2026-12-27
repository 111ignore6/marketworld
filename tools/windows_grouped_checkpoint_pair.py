"""Bounded native Windows grouped-checkpoint parity diagnostic.

Only aggregate evidence is retained. Actual original-scale matching stops at a
live prefix (no simulated terminal jump, no formal participant score).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from base64 import urlsafe_b64encode
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

import zstandard

from marketworld.control.resources import sample_process, workspace_size
from marketworld.participants.service import RunManager
from marketworld.runs import checkpoint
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
from marketworld.storage.hybrid_writer import open_hybrid_manager
from marketworld.storage.v10_init import initialize_v10

ARM_WALL_SECONDS = 300
ARM_SUBPROCESS_TIMEOUT_SECONDS = 320
ARM_BUDGET = TrialBudget(wall_seconds=ARM_WALL_SECONDS)
DIAGNOSTIC_WINDOWS = 60


def _write(path: Path, data: dict[str, Any]) -> None:
    """Replace the public progress report atomically, even if an arm fails."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False),
                         encoding="utf-8")
    temporary.replace(path)


def _runtime() -> dict[str, Any]:
    return {
        "native_windows": sys.platform == "win32",
        "python": list(sys.version_info[:3]),
        "python_zstandard": zstandard.__version__,
        "zstd": list(zstandard.ZSTD_VERSION),
        "backend": zstandard.backend,
        "supported_grouped_gate": checkpoint._checkpoint_grouped_writes_supported(zstandard),
    }


def _observe(root: Path, started: float, public: dict[str, Any]) -> None:
    _check_budget(root, started, ARM_BUDGET)
    measurement = sample_process(os.getpid())
    if measurement is None:
        raise RuntimeError("cannot sample diagnostic process")
    public["sampled_peak_rss_bytes"] = max(
        public["sampled_peak_rss_bytes"], measurement.rss_bytes,
    )
    public["sampled_peak_workspace_bytes"] = max(
        public["sampled_peak_workspace_bytes"], workspace_size(root),
    )


def _retained_oracle(
    db: Path, observe: Callable[[], None], *, check_frames: bool,
) -> dict[str, Any]:
    """Independent recovery, exact hot-chain digest and retained blob identity."""
    from contextlib import closing as close_store

    with close_store(_HybridReadStore(db)) as store:
        if store._connection.execute("PRAGMA user_version").fetchone()[0] != 14:
            raise RuntimeError("expected V14 online store")
        if not store.verify_hash_chain(RUN_ID):
            raise RuntimeError("invalid durable chain")
        observe()
        run = RunManager(store).get_run(RUN_ID)
        observe()
        state = stream_state_fingerprint(run)
        observe()
        head = store._connection.execute(
            "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (RUN_ID,),
        ).fetchone()
        prefix = store._connection.execute(
            "SELECT last_sequence,head_hash FROM sealed_prefix WHERE run_id=?", (RUN_ID,),
        ).fetchone()
        hot_digest = sha256()
        hot_count = 0
        for sequence, event_hash in store._connection.execute(
            "SELECT sequence,event_hash FROM timeline WHERE run_id=? ORDER BY sequence",
            (RUN_ID,),
        ):
            hot_digest.update(int(sequence).to_bytes(8, "big"))
            hot_digest.update(bytes(event_hash))
            hot_count += 1
        if int(prefix[0]) + hot_count != int(head[0]):
            raise RuntimeError("durable hot timeline is incomplete")
        durable_actions = store._connection.execute(
            "SELECT COUNT(*),SUM(accepted) FROM timeline WHERE run_id=? "
            "AND event_type IN ('submit_order','cancel_order')", (RUN_ID,),
        ).fetchone()
        durable_fills = store._connection.execute(
            "SELECT COUNT(*) FROM action_trades WHERE run_id=?", (RUN_ID,),
        ).fetchone()[0]
        checkpoints = []
        for sequence, blob, state_hash, compression in store._connection.execute(
            "SELECT sequence,state_blob,state_hash,compression FROM checkpoints "
            "WHERE run_id=? ORDER BY sequence", (RUN_ID,),
        ):
            blob = bytes(blob)
            digest = sha256(blob).hexdigest()
            if digest != bytes(state_hash).hex():
                raise RuntimeError("retained checkpoint hash mismatch")
            item: dict[str, Any] = {
                "sequence": int(sequence), "sha256": digest, "bytes": len(blob),
                "compression": str(compression),
            }
            if check_frames:
                if (
                    compression != checkpoint.RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
                    or not blob.startswith(checkpoint.RESERVATION_HISTORY_CHECKPOINT_MAGIC)
                ):
                    raise RuntimeError("expected retained reservation-history checkpoint")
                # Work on the exact stored compact envelope with its original base_hash.
                magic = checkpoint.RESERVATION_HISTORY_CHECKPOINT_MAGIC
                compact = checkpoint.decode_checkpoint(
                    blob[len(magic):], checkpoint.ZSTD_CHECKPOINT_COMPRESSION,
                )
                gate = checkpoint._checkpoint_grouped_writes_supported
                try:
                    checkpoint._checkpoint_grouped_writes_supported = lambda codec: False
                    t = time.perf_counter()
                    original = magic + checkpoint.encode_checkpoint(
                        compact, checkpoint.ZSTD_CHECKPOINT_COMPRESSION,
                    )
                    legacy_seconds = time.perf_counter() - t
                finally:
                    checkpoint._checkpoint_grouped_writes_supported = gate
                if not gate(zstandard):
                    raise RuntimeError("native grouped runtime gate inactive")
                t = time.perf_counter()
                grouped = magic + checkpoint.encode_checkpoint(
                    compact, checkpoint.ZSTD_CHECKPOINT_COMPRESSION,
                )
                grouped_seconds = time.perf_counter() - t
                if not original == grouped == blob:
                    raise RuntimeError("actual retained same-envelope frame changed bytes")
                item["same_envelope_oracle"] = {
                    "canonical_bytes": checkpoint._checkpoint_json_size(compact),
                    "exact_stored_legacy_grouped": True,
                    "legacy_seconds": legacy_seconds, "grouped_seconds": grouped_seconds,
                }
            checkpoints.append(item)
            observe()
        if not checkpoints:
            raise RuntimeError("missing retained checkpoints")
        return {
            "running_state_verified": True, "status": run.status.value,
            "current_tick": run.current_tick, "state_fingerprint": state,
            "head_sequence": int(head[0]), "head_hash": bytes(head[1]).hex(),
            "sealed_prefix_sequence": int(prefix[0]), "sealed_prefix_hash": bytes(prefix[1]).hex(),
            "hot_event_count": hot_count, "hot_event_digest": hot_digest.hexdigest(),
            "retained_checkpoints": checkpoints,
            "durable_actions": int(durable_actions[0]),
            "durable_accepted": int(durable_actions[1] or 0),
            "durable_fills": int(durable_fills),
        }


def _arm(root: Path, report: Path, name: str, windows: int, *, local_smoke: bool) -> int:
    """One isolated bounded process. No raw diagnostics or credentials are published."""
    started = time.perf_counter()
    public: dict[str, Any] = {
        "arm": name, "status": "partial", "target_windows": windows, "completed_windows": 0,
        "runtime": _runtime(), "resource_budget": asdict(ARM_BUDGET),
        "sampled_peak_rss_bytes": 0, "sampled_peak_workspace_bytes": 0,
        "counts": {}, "formal_score": None, "windows": [],
    }
    root.mkdir(exist_ok=False)
    counts: Counter[str] = Counter()
    gate = checkpoint._checkpoint_grouped_writes_supported
    gate_calls = grouped_calls = 0

    def track_gate(codec: Any) -> bool:
        nonlocal gate_calls, grouped_calls
        gate_calls += 1
        enabled = name == "grouped" and gate(codec)
        grouped_calls += int(enabled)
        return enabled

    try:
        if not local_smoke and sys.platform != "win32":
            raise RuntimeError("native Windows runtime required")
        if not gate(zstandard):
            raise RuntimeError("verified grouped runtime not installed")
        checkpoint._checkpoint_grouped_writes_supported = track_gate
        world = generate_world(WorldConfig(
            42, "supply_crisis", firms=100, background_traders=1000,
            trading_days=60, real_seconds=7200,
        ))
        manifest = _init_manifest(world, 4, "legacy")
        # Deterministic isolated diagnostic credentials only; never persisted as
        # plaintext or sent outside the child. No server or deployment exists.
        credentials = {
            p.participant_id: urlsafe_b64encode(sha256(
                ("grouped-native-diagnostic:" + p.participant_id).encode(),
            ).digest()).decode().rstrip("=")
            for p in manifest.participants
        }
        db = root / "market.sqlite3"
        initialized = initialize_v10(
            db, manifest, engine="v14-lab", codec="zstd-9", participant_tokens=credentials,
        )
        tokens = initialized["participant_tokens"]
        assert isinstance(tokens, dict)
        roster = build_roster(
            _specs(world), world.config.background_traders, world.config.seed,
            maker_depth_multiplier=4,
            listed_shares={firm.symbol: firm.shares for firm in world.firms},
        )
        sentiment = PublicSentiment(world.config.windows_per_day)
        industries = {firm.symbol: firm.industry for firm in world.firms}
        _observe(root, started, public)
        with open_hybrid_manager(
            db, checkpoint_layout=checkpoint.RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
        ) as manager:
            principals = {
                t.participant_id: manager.authenticate(RUN_ID, tokens[t.participant_id])
                for t in roster
            }
            entrant = manager.authenticate(RUN_ID, tokens["entrant"])
            fill_sequence, fill_index = 1, 0
            matching_gate_start = gate_calls
            matching_grouped_start = grouped_calls
            matching_start = time.perf_counter()
            cpu_start = time.process_time()
            for number, window in enumerate(world.trading[:windows], 1):
                _observe(root, started, public)
                window_start = time.perf_counter()
                window_cpu = time.process_time()
                previous_checkpoint = manager._checkpoint_sequences.get(RUN_ID)
                manager.advance_run(RUN_ID, number)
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
                # The cash baseline still reads its real private observation
                # and committed fill feed each decision window.
                manager.observation(entrant)
                page = manager.fills(entrant, fill_sequence, fill_index, limit=256)
                if page.fills:
                    raise RuntimeError("cash-only diagnostic entered a trade")
                fill_sequence, fill_index = page.next_sequence, page.next_trade_index
                public["windows"].append({
                    "window": number,
                    "wall_seconds": time.perf_counter() - window_start,
                    "cpu_seconds": time.process_time() - window_cpu,
                    "advance_seconds": advance_seconds,
                    "background_seconds": background_seconds,
                    "observation_seconds": time.perf_counter() - observation_start,
                    "actions": result.submitted + result.cancelled,
                    "fills": result.fills_on_actions,
                    "checkpoint_written": manager._checkpoint_sequences.get(RUN_ID)
                    != previous_checkpoint,
                    "checkpoint_error": RUN_ID in manager._checkpoint_errors,
                })
                public["completed_windows"] = number
                public["counts"] = dict(counts)
                public["checkpoint_gate_calls"] = gate_calls
                public["grouped_gate_calls"] = grouped_calls
                _observe(root, started, public)
                _write(report, public)
                if public["windows"][-1]["checkpoint_error"]:
                    raise RuntimeError("ordinary automatic checkpoint was deferred")
            public["matching_wall_seconds"] = time.perf_counter() - matching_start
            public["matching_gate_calls"] = gate_calls - matching_gate_start
            public["matching_grouped_calls"] = grouped_calls - matching_grouped_start
            subset_size = min(10, windows // 2)

            def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
                return {
                    "first_window": rows[0]["window"], "last_window": rows[-1]["window"],
                    **{key: median(row[key] for row in rows) for key in (
                        "wall_seconds", "cpu_seconds", "advance_seconds",
                        "background_seconds", "observation_seconds",
                    )},
                }

            public["early_window_medians"] = summarize(public["windows"][:subset_size])
            public["late_window_medians"] = summarize(public["windows"][-subset_size:])
            public["matching_cpu_seconds"] = time.process_time() - cpu_start
            public["live_state_fingerprint"] = stream_state_fingerprint(manager.get_run(RUN_ID))
        public["checkpoint_gate_calls"] = gate_calls
        public["grouped_gate_calls"] = grouped_calls
        if (
            public["matching_gate_calls"] == 0
            or (public["matching_grouped_calls"] == 0) != (name == "reference")
        ):
            raise RuntimeError("diagnostic did not exercise requested checkpoint stream")
        # The grouped writer was actually exercised above. Reset compatibility
        # gate for recovery and direct frame comparison.
        checkpoint._checkpoint_grouped_writes_supported = gate
        before = sha256()
        with db.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                before.update(chunk)
        public["database_bytes"] = db.stat().st_size
        public["database_sha256"] = before.hexdigest()
        public["oracle"] = _retained_oracle(
            db, lambda: _observe(root, started, public), check_frames=name == "grouped",
        )
        if (
            public["oracle"]["current_tick"] != windows
            or public["oracle"]["status"] != "running"
            or public["oracle"]["state_fingerprint"] != public["live_state_fingerprint"]
            or public["oracle"]["durable_actions"] != counts["submitted"] + counts["cancelled"]
            or public["oracle"]["durable_accepted"] != (
                counts["accepted"] + counts["cancelled_accepted"]
            )
            or public["oracle"]["durable_fills"] != counts["fills_on_actions"]
        ):
            raise RuntimeError("independently recovered prefix differs from live state")
        after = sha256()
        with db.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                after.update(chunk)
        if after.digest() != before.digest():
            raise RuntimeError("read-only proof changed database")
        _observe(root, started, public)
        public["status"] = "bounded_prefix_verified"
        return 0
    except Exception as exc:
        public["status"] = "failed"
        public["error_type"] = type(exc).__name__
        if isinstance(exc, TrialBudgetExceeded):
            public["budget_exceeded"] = {
                "resource": exc.resource, "observed": exc.observed, "limit": exc.limit,
            }
        return 1
    finally:
        checkpoint._checkpoint_grouped_writes_supported = gate
        public["wall_seconds"] = time.perf_counter() - started
        _write(report, public)


def _compare(reference: dict[str, Any], grouped: dict[str, Any]) -> dict[str, bool]:
    """Raw SQLite bytes may contain timestamps: compare durable contents instead."""
    a, b = reference["oracle"], grouped["oracle"]
    # Oracle timing appears only in grouped arm; compare all checkpoint identities.
    def checkpoints(r: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {k: x[k] for k in ("sequence", "sha256", "bytes", "compression")}
            for x in r["retained_checkpoints"]
        ]
    flags = {
        "counts": reference["counts"] == grouped["counts"],
        "durable_counts": all(a[k] == b[k] for k in (
            "durable_actions", "durable_accepted", "durable_fills",
        )),
        "live_state": reference["live_state_fingerprint"] == grouped["live_state_fingerprint"],
        "recovery": a["state_fingerprint"] == b["state_fingerprint"],
        "running_prefix": a["current_tick"] == b["current_tick"] and a["status"] == b["status"],
        "sealed_prefix": (
            a["sealed_prefix_sequence"], a["sealed_prefix_hash"],
        ) == (b["sealed_prefix_sequence"], b["sealed_prefix_hash"]),
        "hot_timeline": (
            a["hot_event_count"], a["hot_event_digest"],
        ) == (b["hot_event_count"], b["hot_event_digest"]),
        "head": (a["head_sequence"], a["head_hash"]) == (b["head_sequence"], b["head_hash"]),
        "retained_checkpoint_blobs": checkpoints(a) == checkpoints(b),
        "database_size": reference["database_bytes"] == grouped["database_bytes"],
        "same_envelope_frames": all(
            x["same_envelope_oracle"]["exact_stored_legacy_grouped"]
            for x in b["retained_checkpoints"]
        ),
    }
    return flags


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local-smoke", action="store_true",
                        help="six windows on development machine; never native acceptance")
    parser.add_argument("--arm", choices=("reference", "grouped"), help=argparse.SUPPRESS)
    parser.add_argument("--work", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    windows = 6 if args.local_smoke else DIAGNOSTIC_WINDOWS
    if args.arm is not None:
        if args.work is None:
            parser.error("child arm needs private work directory")
        return _arm(args.work, args.output, args.arm, windows, local_smoke=args.local_smoke)
    args.output.mkdir(exist_ok=False, parents=True)
    result: dict[str, Any] = {
        "status": "partial", "native_windows_required": not args.local_smoke,
        "scope": "bounded online matched prefix; no formal score or extreme acceptance",
        "target_windows": windows, "runtime": _runtime(), "arms": {},
    }
    output = args.output / "summary.json"
    _write(output, result)
    if (not args.local_smoke and sys.platform != "win32") or not _runtime()[
        "supported_grouped_gate"
    ]:
        result.update(status="unsupported_runtime")
        _write(output, result)
        return 1
    for name in ("reference", "grouped"):
        with TemporaryDirectory(prefix=f"mw-grouped-{name}-") as private:
            report = Path(private) / "progress.json"
            command = [
                sys.executable, str(Path(__file__).resolve()), "--arm", name,
                "--output", str(report), "--work", str(Path(private) / "run"),
                *(["--local-smoke"] if args.local_smoke else []),
            ]
            try:
                process = subprocess.run(
                    command, timeout=ARM_SUBPROCESS_TIMEOUT_SECONDS,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, check=False,
                )
                returncode = process.returncode
            except subprocess.TimeoutExpired:
                returncode = -1
            data = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
            result["arms"][name] = {"child_returncode": returncode, **data}
            if returncode != 0 or data.get("status") != "bounded_prefix_verified":
                result.update(status="bounded_arm_failed")
                _write(output, result)
                return 1
            _write(output, result)
    checks = _compare(result["arms"]["reference"], result["arms"]["grouped"])
    result["strict_parity"] = checks
    result["status"] = "verified_native_pair" if all(checks.values()) else "parity_failed"
    if args.local_smoke and all(checks.values()):
        result["status"] = "local_smoke_verified"
    _write(output, result)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
