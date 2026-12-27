"""Actual native Windows sealed-prefix reference/fused recovery-count pair."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from base64 import urlsafe_b64encode
from collections import Counter
from contextlib import closing, nullcontext
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

import zstandard

from marketworld.control.resources import sample_process, workspace_size
from marketworld.participants.service import (
    RunManager,
    experimental_checkpoint_registration_projection,
)
from marketworld.runs.checkpoint import DEFAULT_CHECKPOINT_INTERVAL_EVENTS
from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION as LAYOUT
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

FIXTURE_WINDOWS = 120
JOURNAL_SHORT_WINDOWS = 60
FIXTURE_SECONDS = 420
ARM_SECONDS = 180
BYTE_CAP = 1024**3
POLL_SECONDS = 0.25
NATIVE_ORDER = ("reference", "fused", "fused", "reference")
JOURNAL_ORDER = (
    "journal-reference", "journal-projection", "journal-projection", "journal-reference",
)
PARITY_FIELDS = (
    "database_sha256", "sample_count", "tick", "run_status", "state_fingerprint",
    "participant_count", "action_count", "accepted_count", "fill_count",
    "per_participant_counts_sha256", "head_sequence",
)


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _write(path: Path, data: dict[str, Any]) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")
    temporary.replace(path)


def _runtime() -> dict[str, Any]:
    return {
        "native_windows": sys.platform == "win32",
        "python": list(sys.version_info[:3]),
        "zstandard": zstandard.__version__, "zstd": list(zstandard.ZSTD_VERSION),
        "zstd_backend": zstandard.backend,
    }


def _observe(root: Path, started: float, budget: TrialBudget,
             public: dict[str, Any]) -> None:
    _check_budget(root, started, budget)
    sample = sample_process(os.getpid())
    if sample is None:
        raise RuntimeError("diagnostic process RSS unavailable")
    public["sampled_peak_rss_bytes"] = max(public["sampled_peak_rss_bytes"], sample.rss_bytes)
    public["sampled_peak_workspace_bytes"] = max(
        public["sampled_peak_workspace_bytes"], workspace_size(root),
    )


def _fixture(root: Path, report: Path, windows: int, *, journal_proof: bool = False) -> int:
    started = time.perf_counter()
    budget = TrialBudget(wall_seconds=FIXTURE_SECONDS)
    public: dict[str, Any] = {
        "status": "partial", "phase": "world_and_genesis", "target_windows": windows,
        "completed_windows": 0, "sampled_peak_rss_bytes": 0, "sampled_peak_workspace_bytes": 0,
        "formal_score": None, "resource_budget": asdict(budget),
    }
    db = root / "market.sqlite3"
    counts: Counter[str] = Counter()
    _write(report, public)
    try:
        config = WorldConfig(42, "supply_crisis", firms=100, background_traders=1000,
                             trading_days=60, real_seconds=7200)
        world = generate_world(config)
        manifest = _init_manifest(world, 4, "legacy")
        tokens = initialize_v10(
            db, manifest, engine="v14-lab", codec="zstd-9", checkpoint_layout=LAYOUT,
            participant_tokens={
                p.participant_id: urlsafe_b64encode(sha256(
                    ("isolated-late-profile:" + p.participant_id).encode(),
                ).digest()).decode().rstrip("=")
                for p in manifest.participants
            },
        )["participant_tokens"]
        assert isinstance(tokens, dict)
        roster = build_roster(
            _specs(world), 1000, 42, maker_depth_multiplier=4,
            listed_shares={firm.symbol: firm.shares for firm in world.firms},
        )
        sentiment = PublicSentiment(config.windows_per_day)
        industries = {firm.symbol: firm.industry for firm in world.firms}
        _observe(root, started, budget, public)
        public["phase"] = "actual_matching_prefix"
        matching_start = time.perf_counter()
        with open_hybrid_manager(db, checkpoint_layout=LAYOUT) as manager:
            store = manager._store
            assert store is not None
            if (
                store._connection.execute("PRAGMA synchronous").fetchone()[0] != 2
                or store._connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete"
            ):
                raise RuntimeError("diagnostic requires FULL DELETE durability")
            public["durability"] = {"synchronous": "FULL", "journal_mode": "delete"}
            principals = {
                trader.participant_id: manager.authenticate(RUN_ID, tokens[trader.participant_id])
                for trader in roster
            }
            entrant = manager.authenticate(RUN_ID, tokens["entrant"])
            fill_sequence, fill_index = 1, 0
            for number, window in enumerate(world.trading[:windows], 1):
                _observe(root, started, budget, public)
                last = manager._checkpoint_sequences.get(RUN_ID)
                due = store.timeline_head_sequence(RUN_ID) + 1 - (last or 1) >= (
                    DEFAULT_CHECKPOINT_INTERVAL_EVENTS
                )
                manager.advance_run(RUN_ID, number)
                wrote = manager._checkpoint_sequences.get(RUN_ID) != last
                if wrote != due or RUN_ID in manager._checkpoint_errors:
                    raise RuntimeError("automatic checkpoint omitted or deferred")
                signal = dict(sentiment.update(window))
                result = execute_background_window(
                    manager, RUN_ID, roster, principals, dict(window.reference_ticks),
                    config.seed, number, group_traders=256, experimental_large_groups=True,
                    sentiments={
                        symbol: signal[industry] for symbol, industry in industries.items()
                    },
                    maker_policy="inventory-v1",
                )
                counts.update(asdict(result))
                # A genuine cash-only participant observes the current market
                # and committed fill feed. Never invent fills or a terminal score.
                manager.observation(entrant)
                page = manager.fills(entrant, fill_sequence, fill_index, limit=256)
                if page.fills:
                    raise RuntimeError("cash fixture unexpectedly owns a fill")
                fill_sequence, fill_index = page.next_sequence, page.next_trade_index
                public["completed_windows"] = number
                public["live_counts"] = dict(counts)
                public["matching_wall_seconds"] = time.perf_counter() - matching_start
                _observe(root, started, budget, public)
                _write(report, public)
            manager.checkpoint_run(RUN_ID)
            run = manager.get_run(RUN_ID)
            public["live_state_fingerprint"] = stream_state_fingerprint(run)
            if journal_proof:
                journal = run._market._exchange._ledger._journal
                public["live_journal_entry_count"] = len(journal)
                public["live_journal_digest"] = journal.fingerprint()
                del journal
            public["live_sample_count"] = sum(len(curve) for curve in run._equity_samples.values())
            public["head_sequence"] = store.timeline_head_sequence(RUN_ID)
            if (
                run.current_tick != windows or run.status.value != "running"
                or public["live_sample_count"] != windows * 1001
            ):
                raise RuntimeError("matching did not retain the declared live prefix")
        del manager, run
        public["phase"] = "independent_seal"
        _observe(root, started, budget, public)
        _write(report, public)
        seal_started = time.perf_counter()
        sealed = seal_hybrid_hot(
            db, RUN_ID, through_sequence=public["head_sequence"], codec="zstd-9",
            omit_chain_hashes=True, compact_hex_identifiers=True, reference_trade_order_ids=True,
        )
        if sealed["verified"] is not True:
            raise RuntimeError("fixture seal failed")
        public["seal_wall_seconds"] = time.perf_counter() - seal_started
        with closing(_HybridReadStore(db)) as store:
            head = store._connection.execute(
                "SELECT last_sequence FROM sealed_prefix WHERE run_id=?", (RUN_ID,),
            ).fetchone()[0]
            hot = store._connection.execute("SELECT COUNT(*) FROM timeline").fetchone()[0]
            if head != public["head_sequence"] or hot != 0:
                raise RuntimeError("fixture is not fully sealed")
        public["database_sha256"] = _digest(db)
        public["database_bytes"] = db.stat().st_size
        _observe(root, started, budget, public)
        public["status"] = "sealed_fixture_verified"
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
        public["wall_seconds"] = time.perf_counter() - started
        _write(report, public)


def _arm(root: Path, report: Path, mode: str) -> int:
    started = time.perf_counter()
    budget = TrialBudget(wall_seconds=ARM_SECONDS)
    db = root / "market.sqlite3"
    public: dict[str, Any] = {
        "status": "partial", "phase": "open_read_only", "mode": mode,
        "sampled_peak_rss_bytes": 0, "sampled_peak_workspace_bytes": 0,
        "formal_score": None, "resource_budget": asdict(budget),
    }
    profiler = StageProfiler(root, sample_interval_seconds=0.25)
    _write(report, public)
    try:
        before = _digest(db)
        public["database_sha256"] = before
        _observe(root, started, budget, public)
        open_wall, open_cpu = time.perf_counter(), time.process_time()
        with profiler, closing(_HybridReadStore(db)) as store:
            participants = frozenset(str(row["participant_id"])
                                     for row in store.participants_for_run(RUN_ID))
            public["reader_open_wall_seconds"] = time.perf_counter() - open_wall
            public["reader_open_cpu_seconds"] = time.process_time() - open_cpu
            public["phase"] = "independent_restore"
            _write(report, public)
            wall, cpu = time.perf_counter(), time.process_time()
            with profiler.measure("independent_restore_and_count"):
                if mode != "reference":
                    store.arm_verified_action_counts(RUN_ID, participants, "entrant")
                # Both journal experiment arms already enable identical count fusion.
                # Restrict the one new opt-in to checkpoint registration projection.
                with (
                    experimental_checkpoint_registration_projection()
                    if mode == "journal-projection" else nullcontext()
                ):
                    manager = RunManager(store)
                    run = manager.get_run(RUN_ID)
                public["recovery_wall_seconds"] = time.perf_counter() - wall
                public["recovery_cpu_seconds"] = time.process_time() - cpu
                public["phase"] = "verified_count_summary"
                _observe(root, started, budget, public)
                _write(report, public)
                count_wall, count_cpu = time.perf_counter(), time.process_time()
                if mode != "reference":
                    raw = store.take_verified_action_counts(RUN_ID)
                    counts = {pid: list(count) for pid, count in raw.items()}
                else:
                    counts = {pid: [0, 0, 0, 0, 0] for pid in participants}
                    events = store.iter_timeline(RUN_ID, include_trades=True)
                    for record in events:
                        if record["event_type"] not in ("submit_order", "cancel_order"):
                            continue
                        pid = str(record["participant_id"])
                        kind = 0 if record["event_type"] == "submit_order" else 2
                        counts[pid][kind] += 1
                        counts[pid][kind + 1] += int(record["accepted"] is True)
                        trades = record["trades"]
                        if not isinstance(trades, (list, tuple)):
                            raise RuntimeError("reference action evidence has no fill list")
                        counts[pid][4] += len(trades)
                public["count_wall_seconds"] = time.perf_counter() - count_wall
                public["count_cpu_seconds"] = time.process_time() - count_cpu
                public["restore_count_wall_seconds"] = time.perf_counter() - wall
                public["restore_count_cpu_seconds"] = time.process_time() - cpu
            # Proof evaluation and summary overhead are outside the timed
            # restore/count component but inside the fixed arm budget.
            public.update(
                sample_count=sum(len(curve) for curve in run._equity_samples.values()),
                tick=run.current_tick, run_status=run.status.value,
                state_fingerprint=stream_state_fingerprint(run),
                participant_count=len(participants),
                action_count=sum(count[0] + count[2] for count in counts.values()),
                accepted_count=sum(count[1] + count[3] for count in counts.values()),
                fill_count=sum(count[4] for count in counts.values()),
                per_participant_counts_sha256=sha256(json.dumps(
                    counts, sort_keys=True, separators=(",", ":"),
                ).encode()).hexdigest(),
                head_sequence=store.timeline_head_sequence(RUN_ID),
            )
            if mode.startswith("journal-"):
                journal = run._market._exchange._ledger._journal
                public["journal_entry_count"] = len(journal)
                public["journal_digest"] = journal.fingerprint()
                del journal
            del manager, run
        if _digest(db) != before:
            raise RuntimeError("read-only proof changed source database")
        public["source_unchanged"] = True
        _observe(root, started, budget, public)
        public["resource_samples"] = profiler.report()
        for row in public["resource_samples"].values():
            for field, limit in (
                ("sampled_peak_rss_bytes", budget.rss_bytes),
                ("sampled_peak_workspace_bytes", budget.workspace_bytes),
            ):
                observed = int(row.get(field) or 0)
                public[field] = max(public[field], observed)
                if observed > limit:
                    raise TrialBudgetExceeded(field, observed, limit)
        public["status"] = "independent_restore_count_verified"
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
        public["wall_seconds"] = time.perf_counter() - started
        _write(report, public)


def _execute_child(
    root: Path, report: Path, mode: str, seconds: int, local_smoke: bool,
    *, journal_proof: bool = False, journal_short60: bool = False,
) -> dict[str, Any]:
    """Monitor the actual child during long blocking recovery/seal calls."""
    command = [
        sys.executable, str(Path(__file__).resolve()), "--worker", mode,
        "--root", str(root), "--output", str(report),
        *(["--local-smoke"] if local_smoke else []),
        *(["--journal-projection-pair"] if journal_proof else []),
        *(["--journal-projection-short60"] if journal_short60 else []),
    ]
    start = time.perf_counter()
    monitor: dict[str, Any] = {
        "wall_limit_seconds": seconds, "rss_limit_bytes": BYTE_CAP,
        "workspace_limit_bytes": BYTE_CAP,
        "sampled_peak_rss_bytes": 0, "sampled_peak_workspace_bytes": 0,
        "samples": 0, "guard_failure": None,
    }
    exit_code: int | None = None
    child = None
    try:
        child = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        while child.poll() is None:
            elapsed = time.perf_counter() - start
            if elapsed > seconds:
                monitor["guard_failure"] = {"resource": "wall_seconds", "observed": elapsed}
                break
            sample = sample_process(child.pid)
            if sample is None:
                if child.poll() is None:
                    monitor["guard_failure"] = {"resource": "rss_unavailable"}
                break
            disk = workspace_size(root)
            monitor["samples"] += 1
            monitor["sampled_peak_rss_bytes"] = max(
                monitor["sampled_peak_rss_bytes"], sample.rss_bytes,
            )
            monitor["sampled_peak_workspace_bytes"] = max(
                monitor["sampled_peak_workspace_bytes"], disk,
            )
            if sample.rss_bytes > BYTE_CAP or disk > BYTE_CAP:
                monitor["guard_failure"] = {
                    "resource": "rss_bytes" if sample.rss_bytes > BYTE_CAP else "workspace_bytes",
                    "observed": sample.rss_bytes if sample.rss_bytes > BYTE_CAP else disk,
                }
                break
            time.sleep(POLL_SECONDS)
    except OSError as exc:
        monitor["guard_failure"] = {
            "resource": "monitor_unavailable", "error_type": type(exc).__name__,
        }
    finally:
        if child is not None:
            if child.poll() is None:
                child.kill()
            exit_code = child.wait(timeout=15)
        monitor["wall_seconds"] = time.perf_counter() - start
    if monitor["wall_seconds"] > seconds and monitor["guard_failure"] is None:
        monitor["guard_failure"] = {
            "resource": "wall_seconds", "observed": monitor["wall_seconds"],
        }
    try:
        public = json.loads(report.read_text(encoding="utf-8"))
        if not isinstance(public, dict):
            raise ValueError("invalid child report")
    except (OSError, ValueError):
        public = {"status": "no_readable_progress"}
    return {"child_returncode": exit_code, "parent_monitor": monitor, **public}


def _passed(arm: dict[str, Any], status: str) -> bool:
    monitor = arm["parent_monitor"]
    return (
        arm["child_returncode"] == 0 and arm["status"] == status
        and monitor["guard_failure"] is None and monitor["samples"] > 0
        and monitor["sampled_peak_rss_bytes"] <= BYTE_CAP
        and monitor["sampled_peak_workspace_bytes"] <= BYTE_CAP
    )


def compare(
    fixture: dict[str, Any], arms: list[dict[str, Any]], order: tuple[str, ...],
) -> dict[str, bool]:
    if len(arms) != len(order) or tuple(arm.get("mode") for arm in arms) != order:
        return {"all_arms_verified": False}
    journal_proof = order[0].startswith("journal-")
    fields = (
        (*PARITY_FIELDS, "journal_entry_count", "journal_digest")
        if journal_proof else PARITY_FIELDS
    )
    if not all(
        _passed(arm, "independent_restore_count_verified")
        and all(key in arm for key in fields)
        for arm in arms
    ):
        return {"all_arms_verified": False}
    reference = arms[0]
    flags: dict[str, bool] = {
        "all_arms_verified": True,
        **{key: all(arm[key] == reference[key] for arm in arms) for key in fields},
        "same_fixture_and_source_unchanged": all(
            arm["database_sha256"] == fixture["database_sha256"] and arm["source_unchanged"] is True
            for arm in arms
        ),
        "live_state_and_recovery": (
            reference["state_fingerprint"] == fixture["live_state_fingerprint"]
            and reference["sample_count"] == fixture["live_sample_count"]
            and reference["head_sequence"] == fixture["head_sequence"]
            and reference["tick"] == fixture["target_windows"]
            and reference["run_status"] == "running" and reference["participant_count"] == 1001
        ),
        "live_action_counts": (
            reference["action_count"] == fixture["live_counts"]["submitted"]
            + fixture["live_counts"]["cancelled"]
            and reference["accepted_count"] == fixture["live_counts"]["accepted"]
            + fixture["live_counts"]["cancelled_accepted"]
            and reference["fill_count"] == fixture["live_counts"]["fills_on_actions"]
            and reference["action_count"] > 0 and reference["fill_count"] > 0
        ),
    }
    if journal_proof:
        flags["live_journal_and_recovery"] = (
            reference["journal_entry_count"] == fixture["live_journal_entry_count"]
            and reference["journal_digest"] == fixture["live_journal_digest"]
            and reference["journal_entry_count"] > 0
        )
        flags["all_complete_hash_verification"] = all(
            arm.get("resource_samples", {}).get("hash_verification", {}).get("calls", 0) > 0
            and arm.get("resource_samples", {}).get("journal_source_apply", {}).get("calls", 0) > 0
            for arm in arms
        )
    return flags


def fixture_windows(*, local_smoke: bool, journal_proof: bool, journal_short60: bool) -> int:
    """Explicit distinct native diagnostic; ordinary 120-window scope unchanged."""
    if journal_short60 and not journal_proof:
        raise ValueError("short60 requires the journal projection pair")
    return 6 if local_smoke else JOURNAL_SHORT_WINDOWS if journal_short60 else FIXTURE_WINDOWS


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local-smoke", action="store_true")
    parser.add_argument("--journal-projection-pair", action="store_true")
    parser.add_argument("--journal-projection-short60", action="store_true")
    parser.add_argument(
        "--worker", choices=("fixture", "reference", "fused", *JOURNAL_ORDER[:2]),
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--root", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        windows = fixture_windows(
            local_smoke=args.local_smoke, journal_proof=args.journal_projection_pair,
            journal_short60=args.journal_projection_short60,
        )
    except ValueError as exc:
        parser.error(str(exc))
    if args.worker:
        if args.root is None:
            parser.error("child worker requires private root")
        if args.worker == "fixture":
            return _fixture(
                args.root, args.output, windows, journal_proof=args.journal_projection_pair,
            )
        return _arm(args.root, args.output, args.worker)

    args.output.mkdir(parents=True, exist_ok=False)
    output = args.output / "summary.json"
    native_order = JOURNAL_ORDER if args.journal_projection_pair else NATIVE_ORDER
    order = native_order[:2] if args.local_smoke else native_order
    result: dict[str, Any] = {
        "status": "partial", "runtime": _runtime(), "target_windows": windows,
        "scope": "real sealed running prefix and exact read-only counts; no formal score",
        "registration_projection_experiment": args.journal_projection_pair,
        "native_fixture_windows": JOURNAL_SHORT_WINDOWS if args.journal_projection_short60
                                  else FIXTURE_WINDOWS,
        "local_smoke": args.local_smoke,
        "fixture_profile": "journal-projection-short60" if args.journal_projection_short60
                           else "original-sealed120",
        "arm_order": list(order), "fixture_limit_seconds": FIXTURE_SECONDS,
        "arm_limit_seconds": ARM_SECONDS, "rss_limit_bytes": BYTE_CAP,
        "workspace_limit_bytes": BYTE_CAP, "arms": [],
    }
    _write(output, result)
    if not args.local_smoke and sys.platform != "win32":
        result["status"] = "unsupported_runtime"
        _write(output, result)
        return 1
    with TemporaryDirectory(prefix="mw-native-count-pair-") as private:
        root = Path(private)
        fixture = _execute_child(
            root, root / "fixture.json", "fixture", FIXTURE_SECONDS, args.local_smoke,
            journal_proof=args.journal_projection_pair,
            journal_short60=args.journal_projection_short60,
        )
        result["fixture"] = fixture
        _write(output, result)
        if (
            not _passed(fixture, "sealed_fixture_verified")
            or fixture.get("target_windows") != windows
            or fixture.get("completed_windows") != windows
        ):
            result["status"] = "fixture_failed"
            _write(output, result)
            return 1
        for index, name in enumerate(order):
            arm = _execute_child(
                root, root / f"arm-{index+1}.json", name, ARM_SECONDS, args.local_smoke,
                journal_proof=args.journal_projection_pair,
                journal_short60=args.journal_projection_short60,
            )
            result["arms"].append(arm)
            _write(output, result)
        flags = compare(fixture, result["arms"], order)
        flags["final_source_unchanged"] = (
            _digest(root / "market.sqlite3") == fixture["database_sha256"]
        )
        result["strict_parity"] = flags
        if all(flags.values()):
            result["status"] = (
                "local_smoke_verified" if args.local_smoke else
                "verified_native_short60_pair" if args.journal_projection_short60 else
                "verified_native_pair"
            )
            result["medians"] = {
                mode: {
                    field: median(arm[field] for arm in result["arms"] if arm["mode"] == mode)
                    for field in (
                        "recovery_wall_seconds", "recovery_cpu_seconds",
                        "count_wall_seconds", "count_cpu_seconds",
                        "restore_count_wall_seconds", "restore_count_cpu_seconds",
                    )
                }
                for mode in native_order[:2]
            }
            if args.journal_projection_pair:
                for mode in native_order[:2]:
                    for stage in ("journal_source_apply", "hash_verification"):
                        for field in ("wall_seconds", "cpu_seconds"):
                            result["medians"][mode][f"{stage}_{field}"] = median(
                                arm["resource_samples"][stage][field]
                                for arm in result["arms"] if arm["mode"] == mode
                            )
        else:
            result["status"] = "arm_or_parity_failed"
        _write(output, result)
    passed = ("local_smoke_verified", "verified_native_pair", "verified_native_short60_pair")
    return 0 if result["status"] in passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
