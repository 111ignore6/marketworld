"""Bounded actual same-input FULL/DELETE terminal seal vs compact candidate."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import time
from base64 import urlsafe_b64encode
from collections import Counter
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.control.resources import sample_process, workspace_size
from marketworld.runs.checkpoint import DEFAULT_CHECKPOINT_INTERVAL_EVENTS
from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION as LAYOUT
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market import build_roster, execute_background_window
from marketworld.scenarios.economic_trial import TrialBudget, _check_budget, _init_manifest, _specs
from marketworld.scenarios.economic_world import PublicSentiment, WorldConfig, generate_world
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.stage_profile import StageProfiler
from marketworld.storage.terminal_compaction import compact_completed_hybrid
from marketworld.storage.terminal_copy_seal_experiment import (
    _verify_compact_source_or_target,
    build_terminal_copy_candidate,
)
from marketworld.storage.v10_init import InitManifest, initialize_v10

CAP = 1024**3
SECONDS = 300
FIXTURE_SECONDS = 420
FIXTURE_WINDOWS = 120
FIELDS = ("head", "state_fingerprint", "journal_digest", "journal_entry_count",
          "metadata_sha256", "sealed_blocks_sha256", "locator_sha256", "source_sha256",
          "verified_locator_identities", "verified_sealed_fill_count")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _typed_digest(db: sqlite3.Connection, queries: tuple[str, ...]) -> str:
    result = hashlib.sha256()
    for query in queries:
        result.update(query.encode())
        for row in db.execute(query):
            for value in row:
                if type(value) is bytes:
                    tag, raw = b"B", value
                elif type(value) is int:
                    tag, raw = b"I", str(value).encode()
                elif type(value) is str:
                    tag, raw = b"T", value.encode("utf-8")
                elif value is None:
                    tag, raw = b"N", b""
                else:
                    raise RuntimeError("unexpected database scalar type")
                result.update(tag + len(raw).to_bytes(8, "big"))
                result.update(raw)
    return result.hexdigest()


def _sidecars(root: Path) -> int:
    total = 0
    for path in root.rglob("*"):
        if path.name.endswith(("-journal", "-wal", "-shm")):
            try:
                total += path.stat().st_size
            except FileNotFoundError:
                pass
    return total


def _worker(root: Path, mode: str, run_id: str, output: Path) -> int:
    source = root / "market.sqlite3"
    target = source if mode == "inplace" else root / "candidate.sqlite3"
    start = time.perf_counter()
    wall_budget = TrialBudget(wall_seconds=SECONDS)
    before = digest(source)
    profiler = StageProfiler(root, sample_interval_seconds=0.1)
    report: dict[str, Any] = {"status": "failed", "mode": mode, "source_sha256": before}
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            head = db.execute(
                "SELECT head_sequence FROM runs WHERE run_id=?", (run_id,),
            ).fetchone()[0]
        with profiler:
            if mode == "inplace":
                with profiler.measure("ordinary_seal"):
                    sealed = seal_hybrid_hot(
                        source, run_id, through_sequence=head, codec="zstd-9",
                        omit_chain_hashes=True, compact_hex_identifiers=True,
                        reference_trade_order_ids=True,
                    )
                if sealed.get("verified") is not True:
                    raise RuntimeError("ordinary seal failed")
                with profiler.measure("ordinary_compaction"):
                    compacted = compact_completed_hybrid(
                        source, run_id, expected_head=head,
                        check_budget=lambda: _check_budget(root, start, wall_budget),
                    )
                if not compacted.fully_reclaimed:
                    raise RuntimeError("ordinary compaction incomplete")
                with profiler.measure("ordinary_final_recovery"):
                    with closing(_HybridReadStore(source)) as store:
                        proof = _verify_compact_source_or_target(store, run_id)
                        report["verified_locator_identities"] = (
                            store._reader(run_id).locator_count()
                        )
                        report["verified_sealed_fill_count"] = store._connection.execute(
                            "SELECT COALESCE(SUM(trade_count),0) FROM sealed_blocks"
                        ).fetchone()[0]
                report.update(head=proof[0], state_fingerprint=proof[2],
                              journal_digest=proof[3], journal_entry_count=proof[4])
            else:
                with profiler.measure("copy_construct_and_verify"):
                    candidate = build_terminal_copy_candidate(
                        source, target, run_id,
                        check_budget=lambda: _check_budget(root, start, wall_budget),
                    )
                if candidate.get("verified") is not True:
                    raise RuntimeError("terminal copy failed")
                report.update(
                    head=candidate["head_sequence"],
                    state_fingerprint=candidate["state_fingerprint"],
                    journal_digest=candidate["journal_digest"],
                    journal_entry_count=candidate["journal_entry_count"],
                    verified_locator_identities=candidate["verified_locator_identities"],
                    verified_sealed_fill_count=candidate["verified_sealed_fill_count"],
                )
                if digest(source) != before:
                    raise RuntimeError("copy experiment modified source")
            report["wall_seconds"] = time.perf_counter() - start
            _check_budget(root, start, wall_budget)
        with closing(sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            report.update(
                metadata_sha256=_typed_digest(db, (
                    "SELECT * FROM runs ORDER BY run_id",
                    "SELECT * FROM participants ORDER BY run_id,participant_id",
                    "SELECT * FROM checkpoints ORDER BY run_id,sequence",
                    "SELECT * FROM archived_runs ORDER BY run_id",
                    "SELECT * FROM sealed_prefix ORDER BY run_id",
                )),
                sealed_blocks_sha256=_typed_digest(db, (
                    "SELECT * FROM sealed_blocks ORDER BY run_id,first_sequence",
                )),
                locator_sha256=_typed_digest(db, (
                    "SELECT * FROM sealed_locator_kway_config ORDER BY slot",
                    "SELECT * FROM sealed_locator_kway_segments ORDER BY first_sequence",
                )),
                hot_rows=db.execute("SELECT COUNT(*) FROM timeline").fetchone()[0],
                hot_fills=db.execute("SELECT COUNT(*) FROM action_trades").fetchone()[0],
                freelist_pages=db.execute("PRAGMA freelist_count").fetchone()[0],
            )
        report["stages"] = profiler.report()
        report["output_bytes"] = target.stat().st_size
        report["final_total_workspace_bytes"] = workspace_size(root)
        report["copy_source_unchanged"] = mode == "copy" and digest(source) == before
        _check_budget(root, start, wall_budget)
        report["status"] = "verified"
        return 0
    except Exception as exc:
        report["error_type"] = type(exc).__name__
        return 1
    finally:
        output.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")


def _fixture(root: Path, output: Path, windows: int, run_id: str) -> int:
    """Generate real completed shorter engineering horizon, never jump to end."""
    if windows not in (6, FIXTURE_WINDOWS):
        raise ValueError("unsupported fixed fixture horizon")
    started = time.perf_counter()
    budget = TrialBudget(wall_seconds=FIXTURE_SECONDS)
    public: dict[str, Any] = {
        "status": "partial", "completed_windows": 0, "target_windows": windows,
        "terminal_tick": windows + 1, "companies": 100, "background_traders": 1000,
        "scenario": "supply_crisis", "seed": 42, "formal_score": None,
    }
    totals: Counter[str] = Counter()

    def save() -> None:
        temporary = output.with_suffix(".tmp")
        temporary.write_text(json.dumps(public, indent=2, allow_nan=False), encoding="utf-8")
        temporary.replace(output)

    save()
    try:
        world = generate_world(WorldConfig(
            42, "supply_crisis", firms=100, background_traders=1000,
            trading_days=60, real_seconds=7200,
        ))
        # Declared before matching; all actual windows are executed, terminal
        # advance exactly one tick. Never claim original 360-window score.
        manifest = InitManifest.model_validate({
            **_init_manifest(world, 4, "legacy").model_dump(),
            "run_id": run_id, "duration_ticks": windows + 1,
        })
        db = root / "market.sqlite3"
        credentials = {
            p.participant_id: urlsafe_b64encode(hashlib.sha256(
                ("terminal-copy-fixture:" + p.participant_id).encode(),
            ).digest()).decode().rstrip("=")
            for p in manifest.participants
        }
        initialized = initialize_v10(
            db, manifest, engine="v14-lab", codec="zstd-9",
            participant_tokens=credentials, checkpoint_layout=LAYOUT,
        )
        tokens = initialized["participant_tokens"]
        assert isinstance(tokens, dict)
        roster = build_roster(
            _specs(world), 1000, 42, maker_depth_multiplier=4,
            listed_shares={firm.symbol: firm.shares for firm in world.firms},
        )
        sentiment = PublicSentiment(world.config.windows_per_day)
        industries = {firm.symbol: firm.industry for firm in world.firms}
        checkpoints = 0
        with open_hybrid_manager(db, checkpoint_layout=LAYOUT) as manager:
            store = manager._store
            assert store is not None
            if (
                store._connection.execute("PRAGMA synchronous").fetchone()[0] != 2
                or store._connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete"
            ):
                raise RuntimeError("fixture requires FULL DELETE durability")
            principals = {
                trader.participant_id: manager.authenticate(run_id, tokens[trader.participant_id])
                for trader in roster
            }
            entrant = manager.authenticate(run_id, tokens["entrant"])
            for number, window in enumerate(world.trading[:windows], 1):
                _check_budget(root, started, budget)
                prior = manager._checkpoint_sequences.get(run_id)
                due = store.timeline_head_sequence(run_id) + 1 - (prior or 1) >= (
                    DEFAULT_CHECKPOINT_INTERVAL_EVENTS
                )
                manager.advance_run(run_id, number)
                wrote = manager._checkpoint_sequences.get(run_id) != prior
                if wrote != due or run_id in manager._checkpoint_errors:
                    raise RuntimeError("fixture skipped a due checkpoint")
                checkpoints += int(wrote)
                signal = dict(sentiment.update(window))
                result = execute_background_window(
                    manager, run_id, roster, principals, dict(window.reference_ticks),
                    42, number, group_traders=256, experimental_large_groups=True,
                    sentiments={
                        symbol: signal[industry] for symbol, industry in industries.items()
                    },
                    maker_policy="inventory-v1",
                )
                totals.update(asdict(result))
                manager.observation(entrant)
                public["completed_windows"] = number
                public["live_counts"] = dict(totals)
                public["committed_automatic_checkpoints"] = checkpoints
                save()
            prior = manager._checkpoint_sequences.get(run_id)
            due = store.timeline_head_sequence(run_id) + 1 - (prior or 1) >= (
                DEFAULT_CHECKPOINT_INTERVAL_EVENTS
            )
            manager.advance_run(run_id, windows + 1)
            wrote = manager._checkpoint_sequences.get(run_id) != prior
            if wrote != due or run_id in manager._checkpoint_errors:
                raise RuntimeError("fixture skipped a final due checkpoint")
            checkpoints += int(wrote)
            manager.checkpoint_run(run_id)
            run = manager.get_run(run_id)
            if run.status.value != "completed" or run.current_tick != windows + 1:
                raise RuntimeError("fixture did not complete declared horizon")
            journal = run._market._exchange._ledger._journal
            sample_count = sum(len(rows) for rows in run._equity_samples.values())
            if sample_count != (windows + 2) * 1001:
                raise RuntimeError("fixture equity sample count differs")
            public.update(
                live_state_fingerprint=stream_state_fingerprint(run),
                live_journal_digest=journal.fingerprint(), live_journal_entry_count=len(journal),
                head=store.timeline_head_sequence(run_id), equity_samples=sample_count,
                committed_automatic_checkpoints=checkpoints, terminal_checkpoint=True,
            )
        del manager, run, journal
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            count = source.execute(
                "SELECT COUNT(*) FROM timeline WHERE event_type IN ('submit_order','cancel_order')"
            ).fetchone()[0]
            fills = source.execute("SELECT COUNT(*) FROM action_trades").fetchone()[0]
            if (count != totals["submitted"] + totals["cancelled"]
                    or fills != totals["fills_on_actions"]):
                raise RuntimeError("actual hot action/fill counts disagree with execution receipts")
            public.update(committed_hot_actions=count, committed_hot_fills=fills)
        _check_budget(root, started, budget)
        public["database_sha256"] = digest(db)
        public["database_bytes"] = db.stat().st_size
        public["status"] = "fixture_completed"
        return 0
    except Exception as exc:
        public["status"] = "failed"
        public["error_type"] = type(exc).__name__
        return 1
    finally:
        public["elapsed_seconds"] = time.perf_counter() - started
        save()


def _monitor(
    parent: Path, root: Path, mode: str, run_id: str, *,
    seconds: int, windows: int = FIXTURE_WINDOWS,
) -> dict[str, Any]:
    report_file = parent / f"{mode}.json"
    args = [sys.executable, str(Path(__file__).resolve()), "--worker", mode,
            "--root", str(root), "--run-id", run_id, "--output", str(report_file),
            "--fixture-windows", str(windows)]
    started = time.perf_counter()
    monitor: dict[str, Any] = {"samples": 0, "rss_bytes": 0, "workspace_bytes": 0,
                               "entire_experiment_workspace_bytes": 0,
                               "sidecar_bytes": 0, "failure": None}
    child = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while child.poll() is None:
            if time.perf_counter() - started > seconds:
                monitor["failure"] = "wall"
                break
            sample = sample_process(child.pid)
            if sample is None:
                if child.poll() is None:
                    monitor["failure"] = "rss_unavailable"
                break
            monitor["samples"] += 1
            monitor["rss_bytes"] = max(monitor["rss_bytes"], sample.rss_bytes)
            disk = workspace_size(root)
            global_disk = workspace_size(parent)
            monitor["workspace_bytes"] = max(monitor["workspace_bytes"], disk)
            monitor["entire_experiment_workspace_bytes"] = max(
                monitor["entire_experiment_workspace_bytes"], global_disk,
            )
            monitor["sidecar_bytes"] = max(monitor["sidecar_bytes"], _sidecars(root))
            if disk > CAP or global_disk > CAP or sample.rss_bytes > CAP:
                monitor["failure"] = "resource"
                break
            time.sleep(0.1)
    finally:
        if child.poll() is None:
            child.kill()
        exit_code = child.wait(timeout=15)
    monitor["elapsed_seconds"] = time.perf_counter() - started
    monitor["workspace_bytes"] = max(monitor["workspace_bytes"], workspace_size(root))
    monitor["entire_experiment_workspace_bytes"] = max(
        monitor["entire_experiment_workspace_bytes"], workspace_size(parent),
    )
    result = (json.loads(report_file.read_text()) if report_file.is_file()
              else {"status": "missing_report"})
    result.update(monitor=monitor, exit_code=exit_code)
    return result


def _attempt(parent: Path, original: Path, mode: str, run_id: str) -> dict[str, Any]:
    root = parent / mode
    root.mkdir()
    try:
        shutil.copyfile(original, root / "market.sqlite3")
        return _monitor(parent, root, mode, run_id, seconds=SECONDS)
    finally:
        # Only our own isolated diagnostic clone; never the input fixture/master.
        shutil.rmtree(root)


def _guard(arm: dict[str, Any], seconds: int) -> bool:
    monitor = arm["monitor"]
    return (
        monitor["failure"] is None and monitor["samples"] > 0 and arm["exit_code"] == 0
        and monitor["elapsed_seconds"] <= seconds and monitor["workspace_bytes"] <= CAP
        and monitor["entire_experiment_workspace_bytes"] <= CAP and monitor["rss_bytes"] <= CAP
    )

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run-id", default="economic-trial")
    parser.add_argument("--native-fixture", action="store_true")
    parser.add_argument("--local-smoke", action="store_true")
    parser.add_argument("--worker", choices=("fixture", "inplace", "copy"), help=argparse.SUPPRESS)
    parser.add_argument("--root", type=Path, help=argparse.SUPPRESS)
    parser.add_argument(
        "--fixture-windows", type=int, default=FIXTURE_WINDOWS, help=argparse.SUPPRESS,
    )
    args = parser.parse_args()
    if args.worker:
        if args.worker == "fixture":
            return _fixture(args.root, args.output, args.fixture_windows, args.run_id)
        return _worker(args.root, args.worker, args.run_id, args.output)
    if (args.source is None) == (not args.native_fixture):
        parser.error("require either --source or --native-fixture")
    if args.local_smoke and not args.native_fixture:
        parser.error("local smoke only applies to generated fixture")
    if args.native_fixture and not args.local_smoke and sys.platform != "win32":
        parser.error("native fixture requires Windows (local smoke is separate)")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "status": "partial", "scope": "same actual completed immutable source; no score claim",
        "platform": sys.platform, "native_fixture": args.native_fixture,
        "local_smoke": args.local_smoke, "wall_cap_seconds_per_arm": SECONDS,
        "fixture_wall_cap_seconds": FIXTURE_SECONDS, "workspace_and_rss_cap_bytes": CAP,
        "footprint_scope": "each isolated arm's identical input clone plus outputs and sidecars; "
                           "original master outside both arms; separately monitored whole trial",
        "arms": [],
    }
    with TemporaryDirectory(prefix=".mw-copy-pair-", dir=args.output.parent.resolve()) as private:
        parent = Path(private)
        if args.native_fixture:
            fixture_root = parent / "fixture"
            fixture_root.mkdir()
            fixture = _monitor(
                parent, fixture_root, "fixture", args.run_id, seconds=FIXTURE_SECONDS,
                windows=6 if args.local_smoke else FIXTURE_WINDOWS,
            )
            summary["fixture"] = fixture
            args.output.write_text(json.dumps(summary, indent=2), encoding="utf-8")
            if fixture["status"] != "fixture_completed" or not _guard(fixture, FIXTURE_SECONDS):
                summary["status"] = "fixture_failed"
                args.output.write_text(json.dumps(summary, indent=2), encoding="utf-8")
                return 1
            source = fixture_root / "market.sqlite3"
        else:
            source = args.source.resolve(strict=True)
        before = digest(source)
        summary.update(input_bytes=source.stat().st_size, source_sha256=before)
        for name in ("inplace", "copy"):
            summary["arms"].append(_attempt(parent, source, name, args.run_id))
            args.output.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        a, b = summary["arms"]
        if all(arm["status"] == "verified" for arm in (a, b)):
            gates = {key: a[key] == b[key] for key in FIELDS}
            gates.update(
                monitor=all(_guard(arm, SECONDS) for arm in (a, b)),
                all_compacted=all(arm["hot_rows"] == arm["hot_fills"] == arm["freelist_pages"] == 0
                                  for arm in (a, b)),
                source_unchanged=b["copy_source_unchanged"] and digest(source) == before,
            )
            if args.native_fixture:
                fixture = summary["fixture"]
                gates["live_fixture_proof"] = (
                    fixture["database_sha256"] == before
                    and fixture["head"] == a["head"]
                    and fixture["live_state_fingerprint"] == a["state_fingerprint"]
                    and fixture["live_journal_digest"] == a["journal_digest"]
                    and fixture["live_journal_entry_count"] == a["journal_entry_count"]
                    and fixture["committed_hot_actions"] == a["verified_locator_identities"] > 0
                    and fixture["committed_hot_fills"] == a["verified_sealed_fill_count"] > 0
                    and fixture["terminal_checkpoint"] is True
                )
            summary["parity"] = gates
            summary["status"] = "verified" if all(gates.values()) else "failed"
        else:
            summary["status"] = "failed"
        if summary["status"] == "verified" and args.native_fixture:
            summary["status"] = (
                "local_smoke_verified" if args.local_smoke else "verified_native_pair"
            )
        args.output.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    passed = ("verified", "local_smoke_verified", "verified_native_pair")
    return 0 if summary["status"] in passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
