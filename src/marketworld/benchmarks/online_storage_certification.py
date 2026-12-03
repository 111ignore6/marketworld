"""Million-action online V10/V11/V13 writes, sealing and storage certification."""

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
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager, nullcontext
from hashlib import sha512
from pathlib import Path
from threading import RLock
from typing import Any, cast
from unittest.mock import patch

from marketworld.benchmarks.archive_scale import workspace_bytes
from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.benchmarks.hybrid_advanced import RUN_ID
from marketworld.benchmarks.profile import _rss_peak_bytes
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.action_locator import (
    FINGERPRINT_VERSION,
    SEGMENTED_SINGLE_RUN_VERSION,
    SINGLE_RUN_FINGERPRINT_VERSION,
)
from marketworld.storage.group_commit import (
    MAX_GROUP_ACTIONS,
    GroupWriter,
    Submit,
    open_group_writer,
)
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager
from marketworld.storage.sqlite import SQLiteStore

STAGES = (
    "online-v10", "online-v11", "online-v13", "generate-v8", "verify",
    "verify-v10", "verify-v11", "verify-v13",
)
SAMPLE_INTERVAL = 0.1
FILE_FAMILY_SUFFIXES = ("", "-wal", "-shm", "-journal")
MAX_SAMPLED_WORKSPACE_BYTES = 1_000_000_000
SEAL_FRACTION_PERCENT = 50
FIXED_TIMELINE_TIME = "20261203T000000Z"
FIXED_METADATA_TIME = "2026-12-03T00:00:00+00:00"


@contextmanager
def _deterministic_clock() -> Iterator[None]:
    with (
        patch.object(SQLiteStore, "_timeline_now", return_value=FIXED_TIMELINE_TIME),
        patch.object(SQLiteStore, "_now", return_value=FIXED_METADATA_TIME),
    ):
        yield


class _ReadOnlyV8Store(SQLiteStore):
    """SQLiteStore read API without WAL/configuration writes to the source file."""

    def __init__(self, path: Path) -> None:
        resolved = path.resolve(strict=True)
        self.path = str(resolved)
        self._lock = RLock()
        self._closed = False
        self._connection = sqlite3.connect(
            resolved.as_uri() + "?mode=ro", uri=True, isolation_level=None,
            check_same_thread=False,
        )
        self._connection.row_factory = sqlite3.Row

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._connection.close()
                self._closed = True


def _recover_v8_readonly(path: Path) -> dict[str, Any]:
    store = _ReadOnlyV8Store(path)
    try:
        manager = RunManager(store)
        run = manager.get_run(RUN_ID)
        return {RUN_ID: {
            "status": run.status.value,
            "current_tick": run.current_tick,
            "market_revision": run.market_revision,
            "head_sequence": store.timeline_head_sequence(RUN_ID),
            "state_fingerprint": _state_fingerprint(
                run.export_state(include_journal=False)
            ),
        }}
    finally:
        store.close()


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
        "v10_online_file_family_le_20pct_of_v8": (
            int(arms["v10"]["retained_file_family_bytes"]) <= v8_bytes * 0.2
        ),
        "v11_online_file_family_le_20pct_of_v8": (
            int(arms["v11"]["retained_file_family_bytes"]) <= v8_bytes * 0.2
        ),
        "v13_online_file_family_le_20pct_of_v8": (
            int(arms["v13"]["retained_file_family_bytes"]) <= v8_bytes * 0.2
        ),
        "v10_exact_independent_v8_state_match": (
            arms["v10"]["exact_independent_v8_state_match"] is True
        ),
        "v11_exact_independent_v8_state_match": (
            arms["v11"]["exact_independent_v8_state_match"] is True
        ),
        "v13_exact_independent_v8_state_match": (
            arms["v13"]["exact_independent_v8_state_match"] is True
        ),
        "v8_source_unchanged_during_audit": (
            arms["v13"]["source_bytes_unchanged"] is True
        ),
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


def _create_market(
    path: Path, pairs: int,
) -> tuple[SQLiteStore, RunManager, str, str, int]:
    store = SQLiteStore(path)
    try:
        db = store._connection
        if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
            raise RuntimeError("could not configure DELETE journal mode")
        db.execute("PRAGMA synchronous=FULL")
        specs = tuple(InstrumentSpec(
            instrument_id=f"asset-{index}", name=f"Asset {index}",
            initial_price_ticks=100,
        ) for index in range(4))
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(RUN_ID, 42, specs, 2))
        with patch(
            "marketworld.participants.service.token_urlsafe",
            side_effect=("synthetic-buyer-token", "synthetic-seller-token"),
        ):
            buyer_token = manager.register_participant(
                RUN_ID, "buyer", cash_minor=100 * pairs + 1,
            )
            seller_token = manager.register_participant(
                RUN_ID, "seller",
                positions={spec.instrument_id: pairs // 4 + 1 for spec in specs},
            )
        manager.start_run(RUN_ID)
        head = store.timeline_head_sequence(RUN_ID)
        return store, manager, buyer_token, seller_token, head
    except BaseException:
        store.close()
        raise


def _action_id(side: Side, index: int, identifiers: str) -> str:
    label = f"{side.value}-action-{index}"
    return sha512(label.encode()).hexdigest() if identifiers == "long" else label


def _order_id(side: Side, index: int, identifiers: str) -> str:
    label = f"{side.value}-order-{index}"
    return hashlib.sha256(label.encode()).hexdigest()[:32] if identifiers == "long" else label


def _submit_pair(
    manager: RunManager, buyer_token: str, seller_token: str,
    index: int, identifiers: str,
) -> int:
    receipts = tuple(
        manager.submit_order(
            manager.authenticate(RUN_ID, command.token), command.action_id,
            command.order_id, command.instrument_id, command.side,
            command.price_ticks, command.quantity,
        )
        for command in _commands_for_pair(
            index, buyer_token, seller_token, identifiers,
        )
    )
    if any(not receipt.accepted for receipt in receipts):
        raise RuntimeError("synthetic reference action was rejected")
    return sum(len(receipt.trades) for receipt in receipts)


def _commands_for_pair(
    index: int, buyer_token: str, seller_token: str, identifiers: str,
) -> tuple[Submit, Submit]:
    instrument = f"asset-{index % 4}"
    return (
        Submit(
            seller_token, _action_id(Side.SELL, index, identifiers),
            _order_id(Side.SELL, index, identifiers), instrument, Side.SELL, 100, 1,
        ),
        Submit(
            buyer_token, _action_id(Side.BUY, index, identifiers),
            _order_id(Side.BUY, index, identifiers), instrument, Side.BUY, 100, 1,
        ),
    )


def _commit_online_actions(
    writer: GroupWriter, pairs: int, buyer_token: str, seller_token: str, identifiers: str,
    *, start_pair: int = 0,
) -> tuple[int, int]:
    if pairs < 0 or start_pair < 0:
        raise ValueError("online action pair range must be non-negative")
    commands: list[Submit] = []
    actions = fills = 0

    def commit_pending() -> None:
        nonlocal actions, fills
        receipts = writer.commit(tuple(commands))
        if any(not receipt.accepted for receipt in receipts):
            raise RuntimeError("synthetic online action was rejected")
        actions += len(receipts)
        fills += sum(len(receipt.trades) for receipt in receipts)
        commands.clear()

    for index in range(start_pair, start_pair + pairs):
        commands.extend(_commands_for_pair(index, buyer_token, seller_token, identifiers))
        if len(commands) == MAX_GROUP_ACTIONS:
            commit_pending()
    if commands:
        commit_pending()
    return actions, fills


def _incremental_vacuum(
    path: Path, *, connection: sqlite3.Connection | None = None,
) -> dict[str, int | float]:
    before_bytes = path.stat().st_size
    if connection is not None and connection.in_transaction:
        raise RuntimeError("incremental vacuum requires an idle SQLite connection")
    context = (
        closing(sqlite3.connect(path, isolation_level=None))
        if connection is None else nullcontext(connection)
    )
    with context as db:
        auto_vacuum = int(db.execute("PRAGMA auto_vacuum").fetchone()[0])
        if auto_vacuum != 2:
            raise RuntimeError("online candidate lacks incremental-vacuum support")
        before_free = int(db.execute("PRAGMA freelist_count").fetchone()[0])
        initial_free = before_free
        passes = 0
        while before_free:
            db.execute("PRAGMA incremental_vacuum(2000)").fetchall()
            after_free = int(db.execute("PRAGMA freelist_count").fetchone()[0])
            if after_free >= before_free:
                raise RuntimeError("incremental vacuum stopped reclaiming pages")
            before_free = after_free
            passes += 1
        if [tuple(row) for row in db.execute("PRAGMA integrity_check")] != [("ok",)]:
            raise RuntimeError("incremental vacuum failed SQLite integrity check")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError("incremental vacuum found a foreign key violation")
        remaining_free = int(db.execute("PRAGMA freelist_count").fetchone()[0])
    return {
        "bytes_before": before_bytes,
        "bytes_after": path.stat().st_size,
        "bytes_reclaimed": before_bytes - path.stat().st_size,
        "free_pages_before": initial_free,
        "free_pages_after": remaining_free,
        "passes": passes,
    }


def _seal_online_prefix(
    writer: GroupWriter, through_sequence: int,
) -> dict[str, int | bool | bytes]:
    return writer.seal(
        through_sequence=through_sequence, block_rows=1024, codec="zstd-19",
        omit_chain_hashes=True, compact_hex_identifiers=True,
        reference_trade_order_ids=True,
    )


def _run_online_arm(
    root: Path, pairs: int, identifiers: str, *, version: int,
    omit_locator_run_id: bool, segmented_locator: bool = False,
) -> dict[str, Any]:
    bootstrap = root / f"bootstrap-v{version}.sqlite3"
    candidate = root / f"online-v{version}.sqlite3"
    with _deterministic_clock():
        store, _manager, buyer_token, seller_token, initial_head = _create_market(
            bootstrap, pairs,
        )
        store.close()
        bootstrap_hash = _sha256(bootstrap)
        build = build_hybrid_direct(
            bootstrap, candidate, RUN_ID, through_sequence=initial_head,
            codec="zstd-19", block_rows=1024, compact=True,
            omit_chain_hashes=True, compact_hex_identifiers=True,
            reference_trade_order_ids=True,
            omit_locator_run_id=omit_locator_run_id,
            segmented_locator=segmented_locator,
        )
        if (
            build.get("version") != version
            or build.get("exact_raw_evidence_match") is not True
            or build.get("exact_metadata_match") is not True
            or _sha256(bootstrap) != bootstrap_hash
        ):
            raise RuntimeError("online bootstrap did not retain exact source evidence")
        for suffix in FILE_FAMILY_SUFFIXES:
            bootstrap.with_name(bootstrap.name + suffix).unlink(missing_ok=True)

        write_started = time.perf_counter()
        first_seal: dict[str, int | bool | bytes] | None = None
        first_seal_seconds = 0.0
        first_vacuum: dict[str, int | float] = {
            "bytes_before": candidate.stat().st_size,
            "bytes_after": candidate.stat().st_size,
            "bytes_reclaimed": 0,
            "free_pages_before": 0,
            "free_pages_after": 0,
            "passes": 0,
            "seconds": 0.0,
        }
        first_pairs = (
            max(1, min(pairs - 1, pairs * SEAL_FRACTION_PERCENT // 100))
            if pairs >= 2 else pairs
        )
        with open_group_writer(candidate, RUN_ID, required_version=version) as writer:
            writer._batch_absence = True
            if 0 < first_pairs < pairs:
                first_actions, first_fills = _commit_online_actions(
                    writer, first_pairs, buyer_token, seller_token, identifiers,
                )
                boundary = initial_head + first_actions
                seal_started = time.perf_counter()
                first_seal = _seal_online_prefix(writer, boundary)
                first_seal_seconds = time.perf_counter() - seal_started
                vacuum_started = time.perf_counter()
                first_vacuum = _incremental_vacuum(
                    candidate, connection=writer._store._connection,
                )
                first_vacuum["seconds"] = time.perf_counter() - vacuum_started
                second_actions, second_fills = _commit_online_actions(
                    writer, pairs - first_pairs, buyer_token, seller_token, identifiers,
                    start_pair=first_pairs,
                )
                actions, fills = first_actions + second_actions, first_fills + second_fills
            else:
                actions, fills = _commit_online_actions(
                    writer, pairs, buyer_token, seller_token, identifiers,
                )
        write_seconds = (
            time.perf_counter() - write_started
            - first_seal_seconds - float(first_vacuum["seconds"])
        )
        if actions != pairs * 2 or fills != pairs:
            raise RuntimeError("online V10 workload shape differs")

        advance_started = time.perf_counter()
        with open_hybrid_manager(candidate) as manager:
            manager.advance_run(RUN_ID, 2)
            advance_seconds = time.perf_counter() - advance_started
            checkpoint_started = time.perf_counter()
            manager.checkpoint_run(RUN_ID)
            checkpoint_seconds = time.perf_counter() - checkpoint_started
            expected_state_fingerprint = _state_fingerprint(
                manager.get_run(RUN_ID).export_state(include_journal=False)
            )

        with closing(sqlite3.connect(candidate.as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (RUN_ID,),
            ).fetchone()
        if row is None or type(row[0]) is not int or not isinstance(row[1], bytes):
            raise RuntimeError("online V10 run head is invalid")
        head, head_hash = int(row[0]), bytes(row[1])
        hot_rows = head - initial_head
        if hot_rows < 2:
            raise RuntimeError("online V10 run has no hot suffix")
        if first_seal is None:
            boundary = initial_head + max(1, hot_rows * SEAL_FRACTION_PERCENT // 100)
            boundary = min(boundary, head - 1)
            seal_started = time.perf_counter()
            with open_group_writer(candidate, RUN_ID, required_version=version) as writer:
                first_seal = _seal_online_prefix(writer, boundary)
            first_seal_seconds = time.perf_counter() - seal_started
            vacuum_started = time.perf_counter()
            first_vacuum = _incremental_vacuum(candidate)
            first_vacuum["seconds"] = time.perf_counter() - vacuum_started
        if first_seal is None:
            raise RuntimeError("online V10 first seal did not run")

        seal_started = time.perf_counter()
        with open_group_writer(candidate, RUN_ID, required_version=version) as writer:
            final_seal = _seal_online_prefix(writer, head)
        final_seal_seconds = time.perf_counter() - seal_started
        vacuum_started = time.perf_counter()
        final_vacuum = _incremental_vacuum(candidate)
        final_vacuum["seconds"] = time.perf_counter() - vacuum_started

    range_block_version_4_count = (
        int(first_seal.get("range_block_version_4_count", 0))
        + int(final_seal.get("range_block_version_4_count", 0))
    )
    range_block_version_5_count = (
        int(first_seal.get("range_block_version_5_count", 0))
        + int(final_seal.get("range_block_version_5_count", 0))
    )
    result = {
        "schema_version": version,
        "range_block_version": (
            5 if range_block_version_5_count else
            4 if range_block_version_4_count else 3
        ),
        "range_codec": "zstd-19",
        "online_write_verified": True,
        "group_max_actions": MAX_GROUP_ACTIONS,
        "batch_absence_prefetch": True,
        "seal_schedule": "write-and-seal-first-half-before-second-half",
        "first_seal_through_sequence": int(first_seal["sealed_through"]),
        "online_seal_verified": (
            first_seal.get("verified") is True and final_seal.get("verified") is True
        ),
        # The separate V8 audit stage fills these fields in the top-level
        # certification report; do not encode "not checked yet" as failure.
        "exact_independent_v8_state_match": None,
        "exact_raw_evidence_match": None,
        "exact_metadata_match": build.get("exact_metadata_match") is True,
        "source_bytes_unchanged": None,
        "head_sequence": head,
        "source_head_hash": head_hash.hex(),
        "pre_seal_live_state_fingerprint": expected_state_fingerprint,
        "durable_actions": actions,
        "fills": fills,
        "write_seconds": write_seconds,
        "write_actions_per_second": actions / write_seconds,
        "advance_seconds": advance_seconds,
        "checkpoint_seconds": checkpoint_seconds,
        "initial_build_seconds": build.get("build_seconds"),
        "first_online_seal_seconds": first_seal_seconds,
        "final_online_seal_seconds": final_seal_seconds,
        "online_seal_seconds": first_seal_seconds + final_seal_seconds,
        "first_incremental_vacuum": first_vacuum,
        "final_incremental_vacuum": final_vacuum,
        "file_family": _file_family(candidate),
        "retained_file_family_bytes": _family_bytes(candidate),
        "sealed_blocks": int(first_seal.get("new_blocks", 0))
        + int(final_seal.get("new_blocks", 0)),
        "locator_segment_count": int(final_seal.get("locator_segment_count", 0)),
        "locator_payload_bytes": int(final_seal.get("locator_payload_bytes", 0)),
        "locator_fingerprint_bits": int(
            final_seal.get("locator_fingerprint_bits", 0),
        ),
        "locator_segment_bytes_written": (
            int(first_seal.get("locator_segment_bytes_written", 0))
            + int(final_seal.get("locator_segment_bytes_written", 0))
        ),
        "range_block_version_4_count": range_block_version_4_count,
        "range_block_version_5_count": range_block_version_5_count,
        "candidate_database": candidate.name,
    }
    if result["online_seal_verified"] is not True:
        raise RuntimeError("online V10 seal stage did not verify")
    return result


def _generate_reference(path: Path, pairs: int, identifiers: str) -> dict[str, Any]:
    with _deterministic_clock():
        store, manager, buyer_token, seller_token, _ = _create_market(path, pairs)
        write_started = time.perf_counter()
        fills = sum(
            _submit_pair(manager, buyer_token, seller_token, index, identifiers)
            for index in range(pairs)
        )
        write_seconds = time.perf_counter() - write_started
        advance_started = time.perf_counter()
        manager.advance_run(RUN_ID, 2)
        advance_seconds = time.perf_counter() - advance_started
        checkpoint_started = time.perf_counter()
        manager.checkpoint_run(RUN_ID)
        checkpoint_seconds = time.perf_counter() - checkpoint_started
        if fills != pairs:
            raise RuntimeError("V8 reference workload differs")
        run = manager.get_run(RUN_ID)
        state_fingerprint = _state_fingerprint(run.export_state(include_journal=False))
        head = store.timeline_head_sequence(RUN_ID)
        head_row = store._connection.execute(
            "SELECT head_hash FROM runs WHERE run_id=?", (RUN_ID,),
        ).fetchone()
        if head_row is None or not isinstance(head_row[0], bytes):
            raise RuntimeError("V8 reference head hash is invalid")
        source_head_hash = bytes(head_row[0]).hex()
        store.close()

    return {
        "durable_actions": pairs * 2,
        "fills": fills,
        "head_sequence": head,
        "source_head_hash": source_head_hash,
        "live_state_fingerprint": state_fingerprint,
        "write_seconds": write_seconds,
        "write_actions_per_second": pairs * 2 / write_seconds,
        "advance_seconds": advance_seconds,
        "checkpoint_seconds": checkpoint_seconds,
        "file_family": _file_family(path),
        "file_family_bytes": _family_bytes(path),
    }


def _verify_reference(
    root: Path, pairs: int, identifiers: str,
    arms: Sequence[str] = ("v10", "v11", "v13"),
) -> dict[str, Any]:
    source = root / "v8.sqlite3"
    generated = cast(
        dict[str, Any],
        json.loads((root / "generate-v8.json").read_text(encoding="utf-8")),
    )["result"]
    source_before = _sha256(source)
    expected = _recover_v8_readonly(source)
    if source_before != _sha256(source):
        raise RuntimeError("independent V8 recovery modified the source database")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        source_row = db.execute(
            "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (RUN_ID,),
        ).fetchone()
    if source_row is None or not isinstance(source_row[1], bytes):
        raise RuntimeError("V8 reference source head is invalid")
    reference_head_hash = bytes(source_row[1]).hex()
    if (
        expected[RUN_ID]["head_sequence"] != source_row[0]
        or expected[RUN_ID]["state_fingerprint"] is None
        or expected[RUN_ID]["head_sequence"] != generated["head_sequence"]
        or expected[RUN_ID]["state_fingerprint"] != generated["live_state_fingerprint"]
        or reference_head_hash != generated["source_head_hash"]
    ):
        raise RuntimeError("independent V8 reference differs from its live state")
    results: dict[str, dict[str, Any]] = {}
    for arm in arms:
        if arm not in ("v10", "v11", "v13"):
            raise RuntimeError("invalid online candidate verification request")
        candidate = root / f"online-{arm}.sqlite3"
        before = _sha256(candidate)
        recovery_started = time.perf_counter()
        recovered = recover_hybrid(candidate)
        recovery_seconds = time.perf_counter() - recovery_started
        actual = recovered.get("runs")
        exact = recovered.get("verified") is True and actual == expected
        with closing(sqlite3.connect(candidate.as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (RUN_ID,),
            ).fetchone()
        if row is None or not isinstance(row[1], bytes):
            raise RuntimeError(f"{arm} candidate head is invalid")
        candidate_head_hash = bytes(row[1]).hex()
        results[arm] = {
            "exact_independent_v8_state_match": exact,
            "exact_raw_evidence_match": candidate_head_hash == reference_head_hash,
            "source_head_hash": candidate_head_hash,
            "live_state_fingerprint": actual[RUN_ID]["state_fingerprint"]
            if isinstance(actual, dict) and RUN_ID in actual else None,
            "independent_recovery_seconds": recovery_seconds,
            "candidate_bytes_unchanged": before == _sha256(candidate),
        }
        online_report = cast(
            dict[str, Any],
            json.loads((root / f"online-{arm}.json").read_text(encoding="utf-8")),
        )["result"]
        if (
            not exact or candidate_head_hash != reference_head_hash
            or results[arm]["live_state_fingerprint"]
            != online_report["pre_seal_live_state_fingerprint"]
            or not results[arm]["candidate_bytes_unchanged"]
        ):
            raise RuntimeError(f"{arm} online candidate differs from V8 reference")
    source_unchanged = source_before == _sha256(source)
    if not source_unchanged:
        raise RuntimeError("V8 reference source changed during independent audit")
    if pairs <= 0 or identifiers not in ("short", "long"):
        raise RuntimeError("invalid verification workload declaration")
    return {
        "verified": True,
        "exact_raw_evidence_match": True,
        "source_bytes_unchanged": source_unchanged,
        "source_head_hash": reference_head_hash,
        "live_state_fingerprint": expected[RUN_ID]["state_fingerprint"],
        "arms": results,
    }


def _worker(stage: str, root: Path, pairs: int, identifiers: str) -> None:
    started = time.perf_counter()
    if stage in ("online-v10", "online-v11", "online-v13"):
        version, omit_locator_run_id = (
            (FINGERPRINT_VERSION, False) if stage == "online-v10" else
            (SINGLE_RUN_FINGERPRINT_VERSION, True) if stage == "online-v11" else
            (SEGMENTED_SINGLE_RUN_VERSION, False)
        )
        result = _run_online_arm(
            root, pairs, identifiers, version=version,
            omit_locator_run_id=omit_locator_run_id,
            segmented_locator=stage == "online-v13",
        )
    elif stage == "generate-v8":
        result = _generate_reference(root / "v8.sqlite3", pairs, identifiers)
    elif stage == "verify":
        result = _verify_reference(root, pairs, identifiers)
    elif stage.startswith("verify-"):
        result = _verify_reference(
            root, pairs, identifiers, (stage.removeprefix("verify-"),),
        )
    else:
        raise ValueError("unknown online storage stage")
    print(json.dumps({
        "stage": stage,
        "worker_seconds": time.perf_counter() - started,
        "peak_rss_bytes": _rss_peak_bytes(),
        "result": result,
    }, allow_nan=False))


def _run_stage(
    stage: str, root: Path, pairs: int, identifiers: str,
) -> dict[str, Any]:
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
    arm_order = ("online-v10", "online-v11", "online-v13")
    stages: dict[str, dict[str, Any]] = {}
    stages["generate-v8"] = _run_stage("generate-v8", root, pairs, identifiers)
    generated = stages["generate-v8"]["result"]
    arms: dict[str, dict[str, Any]] = {}
    checked_arms: dict[str, dict[str, Any]] = {}
    verification_stages: list[dict[str, Any]] = []
    for stage in arm_order:
        name = stage.removeprefix("online-")
        verify_stage = f"verify-{name}"
        stages[stage] = _run_stage(stage, root, pairs, identifiers)
        checked_stage = _run_stage(verify_stage, root, pairs, identifiers)
        verification_stages.append(checked_stage)
        arms[name] = stages[stage]["result"]
        checked_arms.update(checked_stage["result"]["arms"])
        if name != "v13":
            candidate = root / f"online-{name}.sqlite3"
            for suffix in FILE_FAMILY_SUFFIXES:
                candidate.with_name(candidate.name + suffix).unlink(missing_ok=True)

    verification = {
        "verified": all(stage["result"]["verified"] for stage in verification_stages),
        "exact_raw_evidence_match": all(
            stage["result"]["exact_raw_evidence_match"]
            for stage in verification_stages
        ),
        "source_bytes_unchanged": all(
            stage["result"]["source_bytes_unchanged"]
            for stage in verification_stages
        ),
        "source_head_hash": generated["source_head_hash"],
        "live_state_fingerprint": generated["live_state_fingerprint"],
        "arms": checked_arms,
    }
    for name, arm in arms.items():
        checked = checked_arms[name]
        arm["exact_independent_v8_state_match"] = checked[
            "exact_independent_v8_state_match"
        ]
        arm["exact_raw_evidence_match"] = checked["exact_raw_evidence_match"]
        arm["live_state_fingerprint"] = checked["live_state_fingerprint"]
        arm["candidate_bytes_unchanged"] = checked["candidate_bytes_unchanged"]
        arm["independent_recovery_seconds"] = checked["independent_recovery_seconds"]
        arm["source_bytes_unchanged"] = verification["source_bytes_unchanged"]

    # Keep only the newest writable candidate after each arm is audited.

    v8_bytes = int(generated["file_family_bytes"])
    reductions = {
        name: 100.0 * (v8_bytes - int(arm["retained_file_family_bytes"])) / v8_bytes
        for name, arm in arms.items()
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
        "report_version": 5,
        "range_block_version": max(
            int(arm["range_block_version"]) for arm in arms.values()
        ),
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
            "order_identifiers": (
                "sha256-128bit-hex" if identifiers == "long" else "short"
            ),
            "live_state_fingerprint": generated["live_state_fingerprint"],
            "source_head_hash": generated["source_head_hash"],
        },
        "v8_source_file_family_bytes": v8_bytes,
        "file_family_reduction_percent_vs_v8": reductions,
        "arms": arms,
        "exact_raw_evidence_match": verification["exact_raw_evidence_match"],
        "source_bytes_unchanged": verification["source_bytes_unchanged"],
        "million_action_scale": million_scale,
        "gates": gates,
        "sampled_workspace_peak_bytes": peak_workspace,
        "max_stage_peak_rss_bytes": max(rss) if rss else None,
        "stages": stages,
        "notes": [
            "All candidates are independently initialized from the same deterministic "
            "synthetic market state and write the complete workload through GroupWriter.",
            "The long identifier profile uses SHA-512 action IDs and 128-bit "
            "SHA-256-derived order IDs; the short profile uses readable synthetic IDs. "
            "Candidates use identical "
            "ordered actions, fixed synthetic timestamps, Zstandard level 19, same-range "
            "trade references with compact submit-order payloads, and FULL/DELETE durability.",
            "Each full prefix is sealed in two audited transactions with incremental "
            "vacuum between them to bound rollback-journal and retained-space peaks.",
            "The independent V8 source is generated first. Each candidate is then built, "
            "independently recovered and cleaned before the next candidate; V13 is retained "
            "as the final review database.",
            "This fixed matched-pair workload certifies online writing/sealing and storage; "
            "the complete mixed workload matrix remains a separate acceptance task.",
            "Workspace bytes are sampled every 100 ms and are a lower bound. Reports and "
            "uploaded artifacts contain JSON only; auth tokens are synthetic and omitted.",
            "Million-action gates require online V10, V11 and V13 candidates <=20% of V8 "
            "(at least 80% storage reduction), plus a V10 control <=50% and workspace "
            "<=1,000,000,000 bytes, with exact recovery and source retention.",
            "V13 stores appendable binary-carry locator segments in the same SQLite "
            "transaction as each newly sealed event range.",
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
