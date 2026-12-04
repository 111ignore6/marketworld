"""Compare complete re-verification with externally anchored incremental sealing."""

from __future__ import annotations

import argparse
import json
import secrets
import sqlite3
import tempfile
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any, cast

from marketworld.benchmarks.profile import run_profile
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.compact_locator import RANGE_LOCATOR_SQL, prepare_locator_range_index
from marketworld.storage.hybrid_anchored import (
    extend_sealed_prefix_anchored,
    sync_hybrid_suffix_anchored,
)
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_incremental import extend_sealed_prefix
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_sync import sync_hybrid_suffix
from marketworld.storage.incremental_anchor import (
    audit_incremental_anchor,
    create_incremental_anchor,
)
from marketworld.storage.sqlite import SQLiteStore

RUN_ID = "incremental-evidence-profile"


def _timed(callable_: Any) -> tuple[float, float, Any]:
    wall_start = time.perf_counter()
    cpu_start = time.process_time()
    result = callable_()
    return time.perf_counter() - wall_start, time.process_time() - cpu_start, result


def compare(
    workdir: Path, *, pairs: int = 50000, rounds: int = 4,
    workload: str = "matched", block_rows: int = 1024,
) -> dict[str, Any]:
    """Run a same-source multi-round seal comparison and remove DB copies after.

    ``pairs`` is bounded to the established 100k-action profile. The output
    directory must not exist; only the compact JSON result is retained there.
    """
    if not 1 <= pairs <= 50000 or not 2 <= rounds <= 16:
        raise ValueError("pairs must be 1..50000 and rounds must be 2..16")
    if workload not in ("matched", "cancel", "multi"):
        raise ValueError("workload must be matched, cancel, or multi")
    if type(block_rows) is not int or not 1 <= block_rows <= 16384:
        raise ValueError("invalid block row count")
    root = workdir.resolve()
    root.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="incremental-evidence-", dir=root) as raw_lab:
        lab = Path(raw_lab)
        source = lab / "source.sqlite3"
        profile = run_profile(source, pairs=pairs, workload=workload)
        profile_workload = cast(dict[str, object], profile["workload"])
        action_count = profile_workload["actions"]
        if type(action_count) is not int:
            raise RuntimeError("profile returned an invalid action count")
        actions = action_count
        with closing(sqlite3.connect(source)) as db:
            head = int(db.execute(
                "SELECT head_sequence FROM runs WHERE run_id=?", ("profile-persisted",),
            ).fetchone()[0])
        if head < actions or head <= rounds:
            raise RuntimeError("committed history is shorter than the generated workload")
        initial = max(1, head // (rounds + 1))
        targets = [initial + ((head - initial) * index // rounds) for index in range(1, rounds + 1)]
        if any(
            left >= right
            for left, right in zip([initial, *targets], targets, strict=False)
        ):
            raise RuntimeError("seal targets are not strictly increasing")

        full_path = lab / "full.sqlite3"
        anchored_path = lab / "anchored.sqlite3"
        build_hybrid_direct(
            source, full_path, "profile-persisted", through_sequence=initial,
            block_rows=block_rows, codec="zstd", compact=True,
        )
        build_hybrid_direct(
            source, anchored_path, "profile-persisted", through_sequence=initial,
            block_rows=block_rows, codec="zstd", compact=True,
        )
        # Both arms start from a full-verified candidate; the anchored arm's
        # bootstrap cost is measured separately and included in its total.
        benchmark_key = secrets.token_bytes(32)
        setup_wall, setup_cpu, token = _timed(lambda: create_incremental_anchor(
            source, anchored_path, "profile-persisted", key=benchmark_key,
        ))
        full_samples: list[dict[str, float | int]] = []
        anchored_samples: list[dict[str, float | int]] = []
        round_rows: list[dict[str, Any]] = []
        anchor_token = token
        for index, target in enumerate(targets):
            order = ("full", "anchored") if index % 2 == 0 else ("anchored", "full")
            row: dict[str, Any] = {"round": index + 1, "through_sequence": target}
            for arm in order:
                if arm == "full":
                    wall, cpu, report = _timed(lambda target=target: extend_sealed_prefix(
                        source, full_path, "profile-persisted",
                        through_sequence=target, block_rows=block_rows,
                        codec="zstd", reuse_pages=True,
                    ))
                    if report["exact_raw_evidence_match"] is not True:
                        raise RuntimeError("full verification did not report exact evidence match")
                    sample = {"through_sequence": target, "wall_seconds": wall, "cpu_seconds": cpu}
                    full_samples.append(sample)
                else:
                    wall, cpu, report = _timed(lambda target=target, anchor_token=anchor_token:
                        extend_sealed_prefix_anchored(
                        source, anchored_path, "profile-persisted",
                        through_sequence=target, anchor_token=anchor_token,
                        key=benchmark_key, block_rows=block_rows,
                        codec="zstd", reuse_pages=True,
                    ))
                    next_anchor = report["anchor_token"]
                    if not isinstance(next_anchor, bytes):
                        raise RuntimeError("incremental verifier did not return an anchor")
                    anchor_token = next_anchor
                    if report["incremental_suffix_exact_match"] is not True:
                        raise RuntimeError("anchored verifier did not validate its new suffix")
                    sample = {
                        "through_sequence": target, "wall_seconds": wall,
                        "cpu_seconds": cpu,
                        "verified_suffix_rows": int(report["verified_suffix_rows"]),
                    }
                    anchored_samples.append(sample)
                row[arm] = sample
            round_rows.append(row)

        final_full = recover_hybrid(full_path)["runs"]
        final_anchored = recover_hybrid(anchored_path)["runs"]
        if final_full != final_anchored:
            raise RuntimeError("full and anchored candidates recovered different states")
        final_audit_wall, final_audit_cpu, final_audit = _timed(lambda: audit_incremental_anchor(
            source, anchored_path, "profile-persisted", anchor_token, key=benchmark_key,
        ))
        if final_audit["verified"] is not True:
            raise RuntimeError("final complete audit rejected the anchored candidate")

        full_total_wall = sum(float(row["wall_seconds"]) for row in full_samples)
        full_total_cpu = sum(float(row["cpu_seconds"]) for row in full_samples)
        anchored_round_wall = sum(float(row["wall_seconds"]) for row in anchored_samples)
        anchored_round_cpu = sum(float(row["cpu_seconds"]) for row in anchored_samples)
        result = {
            "actions": actions,
            "timeline_head_sequence": head,
            "workload": workload,
            "rounds": rounds,
            "block_rows": block_rows,
            "initial_prefix": initial,
            "targets": targets,
            "exact_recovered_state_match": True,
            "equal_final_database_bytes": full_path.stat().st_size == anchored_path.stat().st_size,
            "database_bytes": {
                "full": full_path.stat().st_size,
                "anchored": anchored_path.stat().st_size,
            },
            "full_verification": {
                "rounds": full_samples,
                "total_wall_seconds": full_total_wall,
                "total_cpu_seconds": full_total_cpu,
            },
            "per_round_wall_speedup": (
                full_total_wall / anchored_round_wall if anchored_round_wall else None
            ),
            "anchored_verification": {
                "anchor_bootstrap_wall_seconds": setup_wall,
                "anchor_bootstrap_cpu_seconds": setup_cpu,
                "rounds": anchored_samples,
                "rounds_wall_seconds": anchored_round_wall,
                "rounds_cpu_seconds": anchored_round_cpu,
                "total_with_bootstrap_wall_seconds": setup_wall + anchored_round_wall,
                "total_with_bootstrap_cpu_seconds": setup_cpu + anchored_round_cpu,
                "final_full_audit_wall_seconds": final_audit_wall,
                "final_full_audit_cpu_seconds": final_audit_cpu,
                "total_with_bootstrap_and_final_audit_wall_seconds": (
                    setup_wall + anchored_round_wall + final_audit_wall
                ),
                "full_rounds_vs_bootstrap_rounds_and_audit_speedup": (
                    full_total_wall / (setup_wall + anchored_round_wall + final_audit_wall)
                ),
            },
            "rounds_detail": round_rows,
            "notes": [
                "Same V8 source and identical initial V10 prefix for both arms.",
                "Candidates use compact V10 locators, 1024-row-or-requested Zstandard blocks.",
                "The full path rechecks every historical range and locator each round.",
                "Anchored path authenticates the external token and verifies newly admitted rows.",
                "Bootstrap and complete audit costs are reported separately.",
                "Candidate databases are temporary and removed after the JSON report is written.",
                "Wall/CPU timings only; no process RSS or allocated-disk claim.",
            ],
        }
    (root / "incremental-evidence.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def _catalog_query_stats(path: Path, run_id: str, first: int, last: int) -> dict[str, Any]:
    """Measure catalog queries after the timed maintenance rounds."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        results = {}
        for label, sql, params in (
            ("block_count", "SELECT COUNT(*) FROM sealed_blocks WHERE run_id=?", (run_id,)),
            ("locator_range", RANGE_LOCATOR_SQL, (run_id, first, last)),
        ):
            plan = [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql, params)]
            steps = 0

            def progress() -> int:
                nonlocal steps
                steps += 1
                return 0

            db.set_progress_handler(progress, 1)
            try:
                rows = db.execute(sql, params).fetchall()
            finally:
                db.set_progress_handler(None, 0)
            wall, cpu, _ = _timed(lambda sql=sql, params=params: db.execute(sql, params).fetchall())
            results[label] = {
                "plan": plan, "vm_steps": steps, "wall_seconds": wall, "cpu_seconds": cpu,
                "blocks_or_locator_rows": rows[0][0] if label == "block_count" else len(rows),
            }
        return results


def compare_growing_source(
    workdir: Path, *, pairs: int = 50000, rounds: int = 4,
    block_rows: int = 1024, locator_range_index: bool = False, fixed_delta_pairs: int | None = None,
) -> dict[str, Any]:
    """Compare repeated source growth, suffix sync, and sealing on one run.

    Each round appends matched actions and a checkpoint to a live V8 source,
    then synchronizes and seals two isolated V10 replicas. The normal arm uses
    the existing full verifier; the candidate arm uses the external anchor.
    Fixed-delta mode begins fully sealed and adds a third, indexed anchor arm.
    """
    max_pairs = 125000 if fixed_delta_pairs is not None else 50000
    if not 2 <= pairs <= max_pairs or not 2 <= rounds <= 16 or pairs < rounds:
        raise ValueError(f"pairs must be 2..{max_pairs}, rounds 2..16, and pairs >= rounds")
    if fixed_delta_pairs is not None and (
        type(fixed_delta_pairs) is not int or not 1 <= fixed_delta_pairs <= 2500
    ):
        raise ValueError("fixed_delta_pairs must be 1..2500")
    if fixed_delta_pairs is not None and pairs <= rounds * fixed_delta_pairs:
        raise ValueError("fixed increments must leave a nonempty history")
    if type(block_rows) is not int or not 1 <= block_rows <= 16384:
        raise ValueError("invalid block row count")
    root = workdir.resolve()
    root.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="incremental-growth-", dir=root) as raw_lab:
        lab = Path(raw_lab)
        source = lab / "source.sqlite3"
        full_path = lab / "full.sqlite3"
        anchored_path = lab / "anchored.sqlite3"
        indexed_path = lab / "indexed.sqlite3"
        store = SQLiteStore(source)
        try:
            manager = RunManager(store, checkpoint_interval_events=None)
            manager.create_run(ExperimentConfig(
                "profile-persisted", 42,
                (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),),
                rounds + 10,
            ))
            buyer = manager.authenticate("profile-persisted", manager.register_participant(
                "profile-persisted", "buyer", cash_minor=pairs * 100 + 1,
            ))
            seller = manager.authenticate("profile-persisted", manager.register_participant(
                "profile-persisted", "seller", positions={"ACME": pairs},
            ))
            manager.start_run("profile-persisted")
            benchmark_key = secrets.token_bytes(32)
            generated_pairs = 0

            def add_pairs(count: int) -> None:
                nonlocal generated_pairs
                for _ in range(count):
                    index = generated_pairs
                    ask = manager.submit_order(
                        seller, f"ask-{index}", f"ask-order-{index}",
                        "ACME", Side.SELL, 100, 1,
                    )
                    bid = manager.submit_order(
                        buyer, f"bid-{index}", f"bid-order-{index}",
                        "ACME", Side.BUY, 100, 1,
                    )
                    if not ask.accepted or not bid.accepted or len(bid.trades) != 1:
                        raise RuntimeError("growing matched workload changed economic semantics")
                    generated_pairs += 1

            base_pairs = pairs // 2
            if fixed_delta_pairs is not None:
                base_pairs = pairs - rounds * fixed_delta_pairs
            remaining = pairs - base_pairs
            per_round = [remaining // rounds] * rounds
            for index in range(remaining % rounds):
                per_round[index] += 1
            generation_started = time.perf_counter()
            generation_cpu_started = time.process_time()
            add_pairs(base_pairs)
            manager.checkpoint_run("profile-persisted")
            initial_head = store.timeline_head_sequence("profile-persisted")
            generation_seconds = time.perf_counter() - generation_started
            generation_cpu_seconds = time.process_time() - generation_cpu_started
            append_generation_seconds = 0.0
            append_generation_cpu_seconds = 0.0

            initial_prefix = max(1, initial_head // 2)
            if fixed_delta_pairs is not None:
                initial_prefix = initial_head
                build_hybrid_direct(
                    source, indexed_path, "profile-persisted",
                    through_sequence=initial_prefix, block_rows=block_rows,
                    codec="zstd", compact=True,
                )
            build_hybrid_direct(
                source, full_path, "profile-persisted",
                through_sequence=initial_prefix, block_rows=block_rows,
                codec="zstd", compact=True,
            )
            build_hybrid_direct(
                source, anchored_path, "profile-persisted",
                through_sequence=initial_prefix, block_rows=block_rows,
                codec="zstd", compact=True,
            )
            index_wall = index_cpu = 0.0
            if locator_range_index:
                index_wall, index_cpu, _ = _timed(
                    lambda: prepare_locator_range_index(anchored_path),
                )
            bootstrap_wall, bootstrap_cpu, anchor_token = _timed(
                lambda: create_incremental_anchor(
                    source, anchored_path, "profile-persisted", key=benchmark_key,
                ),
            )

            indexed_token = anchor_token
            if fixed_delta_pairs is not None:
                index_wall, index_cpu, _ = _timed(
                    lambda: prepare_locator_range_index(indexed_path),
                )
            indexed_samples: list[dict[str, Any]] = []
            full_samples: list[dict[str, Any]] = []
            anchored_samples: list[dict[str, Any]] = []
            round_details: list[dict[str, Any]] = []
            for index, pair_count in enumerate(per_round):
                append_started = time.perf_counter()
                append_cpu_started = time.process_time()
                add_pairs(pair_count)
                manager.advance_run("profile-persisted", index + 1)
                manager.checkpoint_run("profile-persisted")
                append_generation_seconds += time.perf_counter() - append_started
                append_generation_cpu_seconds += time.process_time() - append_cpu_started
                head = store.timeline_head_sequence("profile-persisted")
                order: tuple[str, ...] = ("full", "anchored") if index % 2 == 0 else (
                    "anchored", "full",
                )
                if fixed_delta_pairs is not None:
                    arms = ("full", "anchored", "indexed")
                    rotation = index % len(arms)
                    order = arms[rotation:] + arms[:rotation]
                detail: dict[str, Any] = {
                    "round": index + 1, "new_pairs": pair_count,
                    "through_sequence": head,
                }
                for arm in order:
                    if arm == "full":
                        sync_wall, sync_cpu, sync_report = _timed(lambda:
                            sync_hybrid_suffix(source, full_path, "profile-persisted"))
                        seal_wall, seal_cpu, seal_report = _timed(lambda head=head:
                            extend_sealed_prefix(
                                source, full_path, "profile-persisted",
                                through_sequence=head, block_rows=block_rows,
                                codec="zstd", reuse_pages=True,
                            ))
                        if seal_report["exact_raw_evidence_match"] is not True:
                            raise RuntimeError("full verification rejected growing source evidence")
                        sample = {
                            "through_sequence": head,
                            "sync_wall_seconds": sync_wall,
                            "sync_cpu_seconds": sync_cpu,
                            "seal_wall_seconds": seal_wall,
                            "seal_cpu_seconds": seal_cpu,
                            "sync_appended_rows": int(sync_report["appended_timeline_rows"]),
                        }
                        full_samples.append(sample)
                    else:
                        path = indexed_path if arm == "indexed" else anchored_path
                        token = indexed_token if arm == "indexed" else anchor_token
                        sync_wall, sync_cpu, sync_report = _timed(
                            lambda token=token, path=path:
                                sync_hybrid_suffix_anchored(
                                    source, path, "profile-persisted",
                                    anchor_token=token, key=benchmark_key,
                                ),
                        )
                        next_anchor = sync_report["anchor_token"]
                        if not isinstance(next_anchor, bytes):
                            raise RuntimeError("anchored sync did not return an external token")
                        seal_wall, seal_cpu, seal_report = _timed(
                            lambda head=head, next_anchor=next_anchor, path=path:
                                extend_sealed_prefix_anchored(
                                    source, path, "profile-persisted",
                                    through_sequence=head, anchor_token=next_anchor,
                                    key=benchmark_key, block_rows=block_rows,
                                    codec="zstd", reuse_pages=True,
                                ),
                        )
                        token = seal_report["anchor_token"]
                        if (
                            not isinstance(token, bytes)
                            or seal_report["incremental_suffix_exact_match"] is not True
                        ):
                            raise RuntimeError("anchored verifier rejected growing source evidence")
                        sample = {
                            "through_sequence": head,
                            "sync_wall_seconds": sync_wall,
                            "sync_cpu_seconds": sync_cpu,
                            "seal_wall_seconds": seal_wall,
                            "seal_cpu_seconds": seal_cpu,
                            "sync_appended_rows": int(sync_report["appended_timeline_rows"]),
                            "sync_verified_suffix_rows": int(
                                sync_report["verified_suffix_rows"]
                            ),
                            "seal_verified_suffix_rows": int(
                                seal_report["verified_suffix_rows"]
                            ),
                        }
                        if arm == "indexed":
                            indexed_token = token
                            indexed_samples.append(sample)
                        else:
                            anchor_token = token
                            anchored_samples.append(sample)
                    sample.update({
                        "new_blocks": seal_report["new_blocks"],
                        "database_bytes": seal_report["candidate_bytes_after"],
                        "free_page_bytes": seal_report["reusable_free_page_bytes"],
                    })
                    detail[arm] = sample
                round_details.append(detail)

            full_state = recover_hybrid(full_path)["runs"]
            anchored_state = recover_hybrid(anchored_path)["runs"]
            if full_state != anchored_state:
                raise RuntimeError("growing source candidates recovered different states")
            audit_wall, audit_cpu, audit = _timed(lambda: audit_incremental_anchor(
                source, anchored_path, "profile-persisted", anchor_token,
                key=benchmark_key,
            ))
            if audit["verified"] is not True:
                raise RuntimeError("final complete audit rejected the growing candidate")

            indexed_report = None
            if fixed_delta_pairs is not None:
                if recover_hybrid(indexed_path)["runs"] != full_state:
                    raise RuntimeError("indexed state differs")
                indexed_audit_wall, indexed_audit_cpu, _ = _timed(
                    lambda: audit_incremental_anchor(
                        source, indexed_path, "profile-persisted", indexed_token,
                        key=benchmark_key,
                    ),
                )
                last = int(round_details[-1]["through_sequence"])
                first = int(round_details[-2]["through_sequence"]) + 1
                indexed_report = {
                    "rounds": indexed_samples,
                    "final_audit_wall_seconds": indexed_audit_wall,
                    "final_audit_cpu_seconds": indexed_audit_cpu,
                    "database_bytes": indexed_path.stat().st_size,
                    "catalog_queries": {
                        arm: _catalog_query_stats(path, "profile-persisted", first, last)
                        for arm, path in (("anchored", anchored_path), ("indexed", indexed_path))
                    },
                }

            full_wall = sum(
                row["sync_wall_seconds"] + row["seal_wall_seconds"]
                for row in full_samples
            )
            full_cpu = sum(
                row["sync_cpu_seconds"] + row["seal_cpu_seconds"]
                for row in full_samples
            )
            anchored_wall = sum(
                row["sync_wall_seconds"] + row["seal_wall_seconds"]
                for row in anchored_samples
            )
            anchored_cpu = sum(
                row["sync_cpu_seconds"] + row["seal_cpu_seconds"]
                for row in anchored_samples
            )
            result = {
                "workload": "matched-source-growth",
                "actions": pairs * 2,
                "initial_history_actions": base_pairs * 2,
                "fixed_delta_actions": None if fixed_delta_pairs is None else fixed_delta_pairs * 2,
                "indexed_verification": indexed_report,
                "final_state": full_state,
                "rounds": rounds,
                "block_rows": block_rows,
                "locator_range_index": {
                    "enabled": locator_range_index or fixed_delta_pairs is not None,
                    "build_wall_seconds": index_wall,
                    "build_cpu_seconds": index_cpu,
                },
                "initial_head_sequence": initial_head,
                "initial_sealed_prefix": initial_prefix,
                "timeline_head_sequence": store.timeline_head_sequence("profile-persisted"),
                "source_generation": {
                    "initial_wall_seconds": generation_seconds,
                    "initial_cpu_seconds": generation_cpu_seconds,
                    "appended_rounds_wall_seconds": append_generation_seconds,
                    "appended_rounds_cpu_seconds": append_generation_cpu_seconds,
                },
                "full_verification": {
                    "rounds": full_samples,
                    "total_sync_and_seal_wall_seconds": full_wall,
                    "total_sync_and_seal_cpu_seconds": full_cpu,
                },
                "anchored_verification": {
                    "anchor_bootstrap_wall_seconds": bootstrap_wall,
                    "anchor_bootstrap_cpu_seconds": bootstrap_cpu,
                    "rounds": anchored_samples,
                    "total_sync_and_seal_wall_seconds": anchored_wall,
                    "total_sync_and_seal_cpu_seconds": anchored_cpu,
                    "total_with_bootstrap_wall_seconds": bootstrap_wall + anchored_wall,
                    "total_with_bootstrap_cpu_seconds": bootstrap_cpu + anchored_cpu,
                    "final_full_audit_wall_seconds": audit_wall,
                    "final_full_audit_cpu_seconds": audit_cpu,
                    "total_with_bootstrap_and_audit_wall_seconds": (
                        bootstrap_wall + anchored_wall + audit_wall
                    ),
                    "full_rounds_vs_anchored_rounds_speedup": (
                        full_wall / anchored_wall if anchored_wall else None
                    ),
                    "full_rounds_vs_anchored_with_bootstrap_and_audit_speedup": (
                        full_wall / (bootstrap_wall + anchored_wall + audit_wall)
                    ),
                },
                "exact_recovered_state_match": True,
                "equal_final_database_bytes": (
                    full_path.stat().st_size == anchored_path.stat().st_size
                ),
                "database_bytes": {
                    "full": full_path.stat().st_size,
                    "anchored": anchored_path.stat().st_size,
                },
                "rounds_detail": round_details,
                "notes": [
                    "A live V8 source grows after each paired sync/seal round.",
                    "Full arm runs full suffix sync and full-prefix verification each round.",
                    "Anchored arm checks new source hash suffixes and seals new rows.",
                    "Bootstrap and final audit are separately reported and included in the total.",
                    "Candidate databases are temporary and removed after reporting.",
                    "Wall/CPU timings only; no process RSS or allocated-disk claim.",
                ],
            }
        finally:
            store.close()
    (root / "incremental-evidence.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=50000)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--workload", choices=("matched", "cancel", "multi"), default="matched")
    parser.add_argument("--block-rows", type=int, default=1024)
    parser.add_argument(
        "--growing-source", action="store_true",
        help="append committed V8 evidence before every sync/seal round",
    )
    parser.add_argument("--locator-range-index", action="store_true")
    parser.add_argument("--fixed-delta-pairs", type=int)
    args = parser.parse_args(argv)
    if args.fixed_delta_pairs is not None and (not args.growing_source or args.locator_range_index):
        parser.error("--fixed-delta-pairs requires growth mode and controls its own index arm")
    if args.locator_range_index and not args.growing_source:
        parser.error("--locator-range-index requires --growing-source")
    if args.growing_source:
        if args.workload != "matched":
            parser.error("--growing-source currently supports only matched workload")
        result = compare_growing_source(
            args.workdir, pairs=args.pairs, rounds=args.rounds,
            block_rows=args.block_rows, locator_range_index=args.locator_range_index,
            fixed_delta_pairs=args.fixed_delta_pairs,
        )
    else:
        result = compare(
            args.workdir, pairs=args.pairs, rounds=args.rounds,
            workload=args.workload, block_rows=args.block_rows,
        )
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
