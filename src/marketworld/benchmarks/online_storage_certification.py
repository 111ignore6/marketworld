"""Million-action online V10/V11/V13 writes, sealing and storage certification."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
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
from typing import Any, Protocol, cast
from unittest.mock import patch

from marketworld.benchmarks.archive_scale import workspace_bytes
from marketworld.benchmarks.hybrid_advanced import RUN_ID
from marketworld.benchmarks.profile import _rss_peak_bytes
from marketworld.benchmarks.storage_metrics import storage_diagnostics
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import (
    DEFAULT_CHECKPOINT_INTERVAL_EVENTS,
    DEFAULT_CHECKPOINT_LAYOUT,
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    CheckpointSizeBudgetError,
)
from marketworld.runs.experiment import ExperimentConfig
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.action_locator import (
    FINGERPRINT_VERSION,
    K_WAY_SINGLE_RUN_VERSION,
    RUN_SLOT_LOCATOR_VERSION,
    SEGMENTED_SINGLE_RUN_VERSION,
    SINGLE_RUN_FINGERPRINT_VERSION,
    SINGLE_RUN_ROW_LOCATOR_VERSION,
)
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import (
    MAX_GROUP_ACTIONS,
    Cancel,
    Command,
    GroupWriter,
    Submit,
    open_group_writer,
)
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.stage_profile import StageProfiler, profile_stage

STAGES = (
    "online-v10", "online-v11", "online-v13", "online-v14", "online-v15",
    "online-v16",
    "generate-v8", "verify", "verify-v10", "verify-v11", "verify-v13",
    "verify-v14", "verify-v15", "verify-v16",
)
WORKLOADS = ("matched", "resting", "cancel", "multi", "mixed")
MIXED_WORKLOAD_CYCLE = ("matched", "resting", "cancel", "multi")
WORKLOAD_SHAPES = {
    "matched": (2, 1),
    "resting": (1, 0),
    "cancel": (2, 0),
    "multi": (2, 1),
}
ARM_NAMES = ("v10", "v11", "v13", "v14", "v15", "v16")
FINALIST_ARM_NAMES = ("v14", "v16")
SAMPLE_INTERVAL = 0.1
FILE_FAMILY_SUFFIXES = ("", "-wal", "-shm", "-journal")
MAX_SAMPLED_WORKSPACE_BYTES = 1_000_000_000
CHECKPOINT_LAYOUTS = (
    DEFAULT_CHECKPOINT_LAYOUT,
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
)
SEAL_CHUNK_PERCENT = 20
ONLINE_RANGE_CODECS = ("zstd-3", "zstd-5", "zstd-9", "zstd-19")
FIXED_TIMELINE_TIME = "20261203T000000Z"
FIXED_METADATA_TIME = "2026-12-03T00:00:00+00:00"


@contextmanager
def _deterministic_clock() -> Iterator[None]:
    # Plain functions, not Mock(return_value=...): a Mock records every call in
    # mock_calls, so the fixed clock grew a list entry for every timeline row and
    # that log, not the engine, was a large part of the measured resident set.
    with (
        patch.object(
            SQLiteStore, "_timeline_now",
            staticmethod(lambda: FIXED_TIMELINE_TIME),
        ),
        patch.object(
            SQLiteStore, "_now",
            staticmethod(lambda: FIXED_METADATA_TIME),
        ),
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
            # Streaming: the hash is identical, but the full state dictionary is
            # never materialised just to be hashed and dropped.
            "state_fingerprint": stream_state_fingerprint(run),
        }}
    finally:
        store.close()


def _json_values_equal_exact(left: Any, right: Any) -> bool:
    """Compare JSON values without Python's bool/int equivalence."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _json_values_equal_exact(left[key], right[key]) for key in left
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _json_values_equal_exact(left_item, right_item)
            for left_item, right_item in zip(left, right, strict=True)
        )
    return bool(left == right)


def _same_business_evidence_except_checkpoint_encoding(
    source: Path, candidate: Path,
) -> bool:
    """Compare exact logical event/trade bodies when checkpoint layout changes hashes.

    ``recover_hybrid`` independently verifies the candidate's complete chain.
    This comparison permits only checkpoint codec metadata and the resulting
    chain hashes to differ; other timeline values and normalized trade rows
    must remain identical. EvidenceReader includes rows already moved into
    immutable sealed blocks, so this check covers the complete logical history.
    """
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as left_db,
        closing(sqlite3.connect(candidate.as_uri() + "?mode=ro", uri=True)) as right_db,
    ):
        left_db.execute("BEGIN")
        right_db.execute("BEGIN")
        right_reader = EvidenceReader(right_db, RUN_ID)
        left_timeline = left_db.execute(
            "SELECT run_id,sequence,tick,event_type,participant_id,action_id,"
            "request_hash,payload_json,accepted,response_json,previous_hash,"
            "event_hash,hash_version,created_at FROM timeline "
            "WHERE run_id=? ORDER BY sequence",
            (RUN_ID,),
        )
        left_trade_cursor = left_db.execute(
            "SELECT run_id,sequence,trade_index,trade_id,instrument_id,buyer_id,"
            "seller_id,price_ticks,quantity,buy_order_id,sell_order_id,executed_at "
            "FROM action_trades WHERE run_id=? ORDER BY sequence,trade_index",
            (RUN_ID,),
        )

        def source_events() -> Iterator[
            tuple[tuple[object, ...], tuple[tuple[object, ...], ...]]
        ]:
            trade = left_trade_cursor.fetchone()
            for raw_event in left_timeline:
                event = tuple(raw_event)
                fills = []
                sequence = event[1]
                while trade is not None and trade[1] == sequence:
                    fills.append(tuple(trade))
                    trade = left_trade_cursor.fetchone()
                if trade is not None and trade[1] < sequence:
                    raise ValueError("source trade is orphaned")
                yield event, tuple(fills)
            if trade is not None:
                raise ValueError("source has trailing orphan trades")

        stable_indices = tuple(i for i in range(14) if i not in (10, 11))
        try:
            for left_pair, right_pair in zip(
                source_events(), right_reader.events(), strict=True,
            ):
                left, left_fills = left_pair
                right_raw, right_fills = right_pair
                # Hybrid rows add payload_blob after payload_json; it is an
                # encoding detail, while the decoded JSON and fills are exact.
                right = (
                    tuple(right_raw[:8])
                    + tuple(right_raw[9:])
                )
                if left[3] != "checkpoint_created":
                    if tuple(left[i] for i in stable_indices) != tuple(
                        right[i] for i in stable_indices
                    ):
                        return False
                else:
                    if right[3] != "checkpoint_created":
                        return False
                    marker_indices = (0, 1, 2, 3, 4, 5, 6, 8, 12, 13)
                    if tuple(left[i] for i in marker_indices) != tuple(
                        right[i] for i in marker_indices
                    ):
                        return False
                    try:
                        left_payload = json.loads(cast(str, left[7]))
                        right_payload = json.loads(cast(str, right[7]))
                        left_response = json.loads(cast(str, left[9]))
                        right_response = json.loads(cast(str, right[9]))
                    except (TypeError, json.JSONDecodeError):
                        return False
                    if not all(
                        isinstance(value, dict)
                        for value in (
                            left_payload, right_payload, left_response, right_response,
                        )
                    ):
                        return False
                    ignored_payload = {
                        "base_hash", "compression", "state_hash", "state_size_bytes",
                    }
                    normalized_left = {
                        key: value for key, value in left_payload.items()
                        if key not in ignored_payload
                    }
                    normalized_right = {
                        key: value for key, value in right_payload.items()
                        if key not in ignored_payload
                    }
                    if not _json_values_equal_exact(
                        normalized_left, normalized_right,
                    ):
                        return False
                    normalized_left_response = {
                        key: value for key, value in left_response.items()
                        if key != "state_hash"
                    }
                    normalized_right_response = {
                        key: value for key, value in right_response.items()
                        if key != "state_hash"
                    }
                    if not _json_values_equal_exact(
                        normalized_left_response, normalized_right_response,
                    ):
                        return False
                if left_fills != right_fills:
                    return False
        except (ValueError, sqlite3.Error):
            return False
        return True


def _certification_gates(
    *, v8_bytes: int, arms: dict[str, dict[str, Any]], peak_workspace: int,
    stage_peak_rss_bytes: Sequence[object], million_scale: bool,
) -> dict[str, bool]:
    if not million_scale:
        return {}
    gates: dict[str, bool] = {}
    if "v10" in arms:
        gates["v10_online_full_prefix_le_50pct_of_v8"] = (
            int(arms["v10"]["retained_file_family_bytes"]) <= v8_bytes * 0.5
        )
    for name in ARM_NAMES:
        if name not in arms:
            continue
        arm = arms[name]
        gates[f"{name}_online_file_family_le_20pct_of_v8"] = (
            int(arm["retained_file_family_bytes"]) <= v8_bytes * 0.2
        )
        gates[f"{name}_exact_independent_v8_state_match"] = (
            arm["exact_independent_v8_state_match"] is True
        )
        gates[f"{name}_exact_evidence_equivalence"] = (
            arm.get("exact_raw_evidence_match") is True
            or arm.get("exact_semantic_evidence_match") is True
        )
    gates["v8_source_unchanged_during_audit"] = bool(arms) and all(
        arm["source_bytes_unchanged"] is True for arm in arms.values()
    )
    gates["sampled_workspace_peak_le_1gb"] = (
        peak_workspace <= MAX_SAMPLED_WORKSPACE_BYTES
    )
    # One generator stage plus an online/independent-verify pair per arm.
    gates["all_worker_stage_peak_rss_available"] = (
        len(stage_peak_rss_bytes) == 1 + 2 * len(arms)
        and all(type(value) is int and value > 0 for value in stage_peak_rss_bytes)
    )
    return gates


def _validate_arm_selection(
    arm_names: Sequence[str], *, expected_actions: int, finalist_pair: bool,
) -> None:
    if type(finalist_pair) is not bool:
        raise ValueError("finalist-pair mode must be a boolean")
    if (
        not arm_names or len(set(arm_names)) != len(arm_names)
        or any(name not in ARM_NAMES for name in arm_names)
    ):
        raise ValueError("arm names must be a non-empty unique supported subset")
    selected = set(arm_names)
    if finalist_pair and selected != set(FINALIST_ARM_NAMES):
        raise ValueError("finalist-pair mode requires exactly V14 and V16")
    if (
        expected_actions >= 1_000_000
        and selected != set(ARM_NAMES)
        and not finalist_pair
    ):
        raise ValueError(
            "million-action certification requires every storage arm or the "
            "explicit V14/V16 finalist-pair mode"
        )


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
                positions={spec.instrument_id: pairs + 1 for spec in specs},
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


def _cancel_action_id(index: int, identifiers: str) -> str:
    label = f"cancel-action-{index}"
    return sha512(label.encode()).hexdigest() if identifiers == "long" else label


def _order_id(side: Side, index: int, identifiers: str) -> str:
    label = f"{side.value}-order-{index}"
    return hashlib.sha256(label.encode()).hexdigest()[:32] if identifiers == "long" else label


def _submit_pair(
    manager: RunManager, buyer_token: str, seller_token: str,
    index: int, identifiers: str, workload: str,
) -> int:
    receipts = []
    for command in _commands_for_pair(index, buyer_token, seller_token, identifiers, workload):
        principal = manager.authenticate(RUN_ID, command.token)
        if isinstance(command, Submit):
            receipt = manager.submit_order(
                principal, command.action_id, command.order_id,
                command.instrument_id, command.side, command.price_ticks,
                command.quantity,
            )
        else:
            receipt = manager.cancel_order(
                principal, command.action_id, command.order_id,
            )
        receipts.append(receipt)
    if any(not receipt.accepted for receipt in receipts):
        raise RuntimeError("synthetic reference action was rejected")
    return sum(len(receipt.trades) for receipt in receipts)


def _commands_for_pair(
    index: int, buyer_token: str, seller_token: str, identifiers: str,
    workload: str,
) -> tuple[Command, ...]:
    scenario = _scenario_for_index(index, workload)
    instrument = (
        f"asset-{index % 4}"
        if scenario in {"multi", "resting", "cancel"}
        else "asset-0"
    )
    sell_order = _order_id(Side.SELL, index, identifiers)
    ask = Submit(
        seller_token, _action_id(Side.SELL, index, identifiers),
        sell_order, instrument, Side.SELL, 100, 1,
    )
    if scenario == "resting":
        return (ask,)
    if scenario == "cancel":
        return (
            ask,
            Cancel(seller_token, _cancel_action_id(index, identifiers), sell_order),
        )
    bid = Submit(
        buyer_token, _action_id(Side.BUY, index, identifiers),
        _order_id(Side.BUY, index, identifiers), instrument, Side.BUY, 100, 1,
    )
    return ask, bid


def _scenario_for_index(index: int, workload: str) -> str:
    if workload == "mixed":
        return MIXED_WORKLOAD_CYCLE[index % len(MIXED_WORKLOAD_CYCLE)]
    if workload not in WORKLOAD_SHAPES:
        raise ValueError("unsupported online certification workload")
    return workload


def _workload_totals(pairs: int, workload: str) -> tuple[int, int]:
    if workload == "mixed":
        cycles, tail = divmod(pairs, len(MIXED_WORKLOAD_CYCLE))
        cycle_actions = sum(WORKLOAD_SHAPES[name][0] for name in MIXED_WORKLOAD_CYCLE)
        cycle_fills = sum(WORKLOAD_SHAPES[name][1] for name in MIXED_WORKLOAD_CYCLE)
        tail_shapes = [
            WORKLOAD_SHAPES[name] for name in MIXED_WORKLOAD_CYCLE[:tail]
        ]
        return (
            cycles * cycle_actions + sum(shape[0] for shape in tail_shapes),
            cycles * cycle_fills + sum(shape[1] for shape in tail_shapes),
        )
    try:
        actions_per_pair, fills_per_pair = WORKLOAD_SHAPES[workload]
    except KeyError as exc:
        raise ValueError("unsupported online certification workload") from exc
    return actions_per_pair * pairs, fills_per_pair * pairs


def _nearest_rank(values: Sequence[float], fraction: float) -> float:
    if not values or not 0 < fraction <= 1:
        raise ValueError("invalid latency percentile input")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def _commit_online_actions(
    writer: GroupWriter, pairs: int, buyer_token: str, seller_token: str, identifiers: str,
    workload: str, *, start_pair: int = 0,
    group_commit_latencies_ms: list[float] | None = None,
    group_commit_observations: list[dict[str, Any]] | None = None,
) -> tuple[int, int]:
    if pairs < 0 or start_pair < 0:
        raise ValueError("online action pair range must be non-negative")
    commands: list[Command] = []
    actions = fills = 0

    def commit_pending() -> None:
        nonlocal actions, fills
        batch = tuple(commands)
        started = time.perf_counter()
        try:
            receipts = writer.commit(batch)
        except BaseException as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000
            if group_commit_observations is not None:
                group_commit_observations.append({
                    "status": "failed",
                    "latency_ms": elapsed_ms,
                    "failure_type": _safe_failure_type(exc),
                })
            raise
        elapsed_ms = (time.perf_counter() - started) * 1000
        if group_commit_latencies_ms is not None:
            group_commit_latencies_ms.append(elapsed_ms)
        rejected_receipts = sum(not receipt.accepted for receipt in receipts)
        if group_commit_observations is not None:
            group_commit_observations.append({
                "status": "success",
                "latency_ms": elapsed_ms,
                "rejected_receipts": rejected_receipts,
            })
        if rejected_receipts:
            raise RuntimeError("synthetic online action was rejected")
        actions += len(receipts)
        fills += sum(len(receipt.trades) for receipt in receipts)
        commands.clear()

    for index in range(start_pair, start_pair + pairs):
        pair_commands = _commands_for_pair(
            index, buyer_token, seller_token, identifiers, workload,
        )
        if len(commands) + len(pair_commands) > MAX_GROUP_ACTIONS:
            commit_pending()
        commands.extend(pair_commands)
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
        with profile_stage("incremental_vacuum") as sample:
            while before_free:
                db.execute("PRAGMA incremental_vacuum(2000)").fetchall()
                after_free = int(db.execute("PRAGMA freelist_count").fetchone()[0])
                if after_free >= before_free:
                    raise RuntimeError("incremental vacuum stopped reclaiming pages")
                before_free = after_free
                passes += 1
            if sample is not None:
                sample.input_bytes = before_bytes
                sample.output_bytes = max(0, before_bytes - path.stat().st_size)
        with profile_stage("integrity_check") as sample:
            if sample is not None:
                sample.input_bytes = path.stat().st_size
            if [tuple(row) for row in db.execute("PRAGMA integrity_check")] != [("ok",)]:
                raise RuntimeError("incremental vacuum failed SQLite integrity check")
        with profile_stage("foreign_key_check") as sample:
            if sample is not None:
                sample.input_bytes = path.stat().st_size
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
    writer: GroupWriter, through_sequence: int, *, range_codec: str = "zstd-19",
) -> dict[str, int | bool | bytes]:
    return writer.seal(
        through_sequence=through_sequence, block_rows=1024, codec=range_codec,
        omit_chain_hashes=True, compact_hex_identifiers=True,
        reference_trade_order_ids=True,
    )


def _seal_and_reclaim(
    writer: GroupWriter, candidate: Path, through_sequence: int, *,
    range_codec: str = "zstd-19",
) -> dict[str, Any]:
    seal_started = time.perf_counter()
    seal = _seal_online_prefix(writer, through_sequence, range_codec=range_codec)
    seal_seconds = time.perf_counter() - seal_started
    vacuum_started = time.perf_counter()
    vacuum = _incremental_vacuum(
        candidate, connection=writer._store._connection,
    )
    vacuum["seconds"] = time.perf_counter() - vacuum_started
    return {
        "through_sequence": through_sequence,
        "seal_seconds": seal_seconds,
        "seal": seal,
        "vacuum": vacuum,
    }


def _run_online_arm(
    root: Path, pairs: int, identifiers: str, *, version: int,
    omit_locator_run_id: bool, segmented_locator: bool = False,
    run_slot_locator: bool = False, single_run_row_locator: bool = False,
    kway_locator_fanout: int | None = None,
    range_codec: str = "zstd-19", workload: str = "matched",
    checkpoint_layout: str = DEFAULT_CHECKPOINT_LAYOUT,
) -> dict[str, Any]:
    observations: list[dict[str, Any]] = []
    stage = f"online-v{version}"
    try:
        return _run_online_arm_impl(
            root, pairs, identifiers, version=version,
            omit_locator_run_id=omit_locator_run_id,
            segmented_locator=segmented_locator,
            run_slot_locator=run_slot_locator,
            single_run_row_locator=single_run_row_locator,
            kway_locator_fanout=kway_locator_fanout,
            range_codec=range_codec, workload=workload,
            checkpoint_layout=checkpoint_layout,
            group_commit_observations=observations,
        )
    except BaseException as exc:
        _write_worker_failure_artifact(
            root, stage, exc, group_commit_observations=observations,
        )
        raise


def _seal_pair_limit(pairs: int, workload: str) -> int:
    """Bound the live trade suffix and its WAL without changing commit groups."""
    target = max(1, min(pairs - 1, pairs * SEAL_CHUNK_PERCENT // 100)) if pairs >= 2 else pairs
    if workload in {"matched", "multi"}:
        # 100,000 long-ID pairs plus the V8 source exceeded the workspace gate.
        # Keep boundaries on complete 128-pair groups.
        return min(target, 60_032)
    return target


def _reference_skipped_checkpoint(root: Path) -> bool:
    """A paired lab must never introduce markers absent from the V8 workload."""
    evidence = root / "generate-v8.json"
    if not evidence.is_file():
        return False
    reference = json.loads(evidence.read_bytes())["result"]
    if reference.get("checkpoint_skipped") != "state_exceeds_budget":
        return False
    source = (root / "v8.sqlite3").resolve(strict=True)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute(
            "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (RUN_ID,),
        ).fetchone()
        marker = db.execute(
            "SELECT 1 FROM timeline WHERE run_id=? AND event_type='checkpoint_created' LIMIT 1",
            (RUN_ID,),
        ).fetchone()
    if (
        row is None or row[0] != reference["head_sequence"]
        or row[1].hex() != reference["source_head_hash"] or marker is not None
    ):
        raise RuntimeError("V8 checkpoint skip evidence does not match the source")
    return True


def _run_online_arm_impl(
    root: Path, pairs: int, identifiers: str, *, version: int,
    omit_locator_run_id: bool, segmented_locator: bool = False,
    run_slot_locator: bool = False, single_run_row_locator: bool = False,
    kway_locator_fanout: int | None = None,
    range_codec: str = "zstd-19", workload: str = "matched",
    checkpoint_layout: str = DEFAULT_CHECKPOINT_LAYOUT,
    group_commit_observations: list[dict[str, Any]],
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
            codec=range_codec, block_rows=1024, compact=True,
            omit_chain_hashes=True, compact_hex_identifiers=True,
            reference_trade_order_ids=True,
            omit_locator_run_id=omit_locator_run_id,
            segmented_locator=segmented_locator,
            run_slot_locator=run_slot_locator,
            single_run_row_locator=single_run_row_locator,
            kway_locator_fanout=kway_locator_fanout,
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
        seal_phases: list[dict[str, Any]] = []
        group_commit_latencies_ms: list[float] = []
        actions = fills = committed_pairs = 0
        seal_chunk_pairs = _seal_pair_limit(pairs, workload)
        with open_group_writer(candidate, RUN_ID, required_version=version) as writer:
            writer._batch_absence = True
            remaining_pairs = pairs
            while remaining_pairs > seal_chunk_pairs:
                chunk_pairs = min(seal_chunk_pairs, remaining_pairs - 1)
                chunk_actions, chunk_fills = _commit_online_actions(
                    writer, chunk_pairs, buyer_token, seller_token, identifiers,
                    workload,
                    start_pair=committed_pairs,
                    group_commit_latencies_ms=group_commit_latencies_ms,
                    group_commit_observations=group_commit_observations,
                )
                actions += chunk_actions
                fills += chunk_fills
                committed_pairs += chunk_pairs
                remaining_pairs -= chunk_pairs
                seal_phases.append(_seal_and_reclaim(
                    writer, candidate, initial_head + actions,
                    range_codec=range_codec,
                ))
            if remaining_pairs:
                chunk_actions, chunk_fills = _commit_online_actions(
                    writer, remaining_pairs, buyer_token, seller_token, identifiers,
                    workload,
                    start_pair=committed_pairs,
                    group_commit_latencies_ms=group_commit_latencies_ms,
                    group_commit_observations=group_commit_observations,
                )
                actions += chunk_actions
                fills += chunk_fills
                committed_pairs += remaining_pairs
        # Drop the writer before opening the next manager: the writer holds a full
        # run state of its own, and keeping it alive through the advance and
        # fingerprint phases would put two copies in the resident set at once.
        del writer
        write_seconds = (
            time.perf_counter() - write_started
            - sum(float(phase["seal_seconds"]) for phase in seal_phases)
            - sum(float(phase["vacuum"]["seconds"]) for phase in seal_phases)
        )
        expected_actions, expected_fills = _workload_totals(pairs, workload)
        if actions != expected_actions or fills != expected_fills:
            raise RuntimeError("online V10 workload shape differs")

        advance_started = time.perf_counter()
        # advance_run can emit a checkpoint before the explicit request below.
        # Match both decisions only when the immutable V8 has no checkpoint marker.
        skip_lab = (
            checkpoint_layout == "lab-reservation-history-v1"
            and _reference_skipped_checkpoint(root)
        )
        with open_hybrid_manager(
            candidate, checkpoint_layout=checkpoint_layout,
            checkpoint_interval_events=None if skip_lab else DEFAULT_CHECKPOINT_INTERVAL_EVENTS,
        ) as manager:
            manager.advance_run(RUN_ID, 2)
            advance_seconds = time.perf_counter() - advance_started
            # The default layout cannot checkpoint a large live state inside the
            # budget. Recovery replays the journal, so the arm stays verifiable;
            # record the limit instead of aborting a completed write phase.
            checkpoint_skipped: str | None
            if skip_lab:
                checkpoint_seconds, checkpoint_skipped = None, "reference_exceeds_budget"
            else:
                checkpoint_seconds, checkpoint_skipped = _take_checkpoint(manager, RUN_ID)
            expected_state_fingerprint = stream_state_fingerprint(
                manager.get_run(RUN_ID)
            )
        # Same reason as the writer: this manager holds a full run state, and the
        # seal phases below open writers that recover one of their own.
        del manager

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
        if not seal_phases:
            boundary = initial_head + max(1, hot_rows * SEAL_CHUNK_PERCENT // 100)
            boundary = min(boundary, head - 1)
            with open_group_writer(candidate, RUN_ID, required_version=version) as writer:
                seal_phases.append(_seal_and_reclaim(
                    writer, candidate, boundary, range_codec=range_codec,
                ))
        if not seal_phases:
            raise RuntimeError("online V10 first seal did not run")

        with open_group_writer(candidate, RUN_ID, required_version=version) as writer:
            final_phase = _seal_and_reclaim(
                writer, candidate, head, range_codec=range_codec,
            )

    first_phase = seal_phases[0]
    first_seal = first_phase["seal"]
    final_seal = final_phase["seal"]
    all_seal_phases = [*seal_phases, final_phase]
    seal_results = [phase["seal"] for phase in all_seal_phases]
    first_vacuum = first_phase["vacuum"]
    final_vacuum = final_phase["vacuum"]
    first_seal_seconds = float(first_phase["seal_seconds"])
    final_seal_seconds = float(final_phase["seal_seconds"])
    total_seal_seconds = sum(float(phase["seal_seconds"]) for phase in all_seal_phases)

    range_block_version_4_count = (
        sum(int(seal.get("range_block_version_4_count", 0)) for seal in seal_results)
    )
    range_block_version_5_count = (
        sum(int(seal.get("range_block_version_5_count", 0)) for seal in seal_results)
    )
    range_block_version_6_count = (
        sum(int(seal.get("range_block_version_6_count", 0)) for seal in seal_results)
    )
    result = {
        "schema_version": version,
        "range_block_version": (
            6 if range_block_version_6_count else
            5 if range_block_version_5_count else
            4 if range_block_version_4_count else 3
        ),
        "range_codec": range_codec,
        "online_write_verified": True,
        "group_max_actions": MAX_GROUP_ACTIONS,
        "batch_absence_prefetch": True,
        "seal_schedule": "write-and-seal-bounded-prefixes-with-final-hot-suffix",
        "seal_chunk_target_percent": SEAL_CHUNK_PERCENT,
        "seal_chunk_pairs": seal_chunk_pairs,
        "first_seal_through_sequence": int(first_seal["sealed_through"]),
        "online_seal_verified": (
            all(seal.get("verified") is True for seal in seal_results)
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
        "workload_scenario": workload,
        "write_seconds": write_seconds,
        "write_actions_per_second": actions / write_seconds,
        "write_trades_per_second": fills / write_seconds,
        "group_commit_latency_ms": {
            "p50": _nearest_rank(group_commit_latencies_ms, 0.50),
            "p95": _nearest_rank(group_commit_latencies_ms, 0.95),
            "p99": _nearest_rank(group_commit_latencies_ms, 0.99),
            "samples": len(group_commit_latencies_ms),
            "observations": group_commit_observations,
        },
        "advance_seconds": advance_seconds,
        "checkpoint_seconds": checkpoint_seconds,
        "checkpoint_skipped": checkpoint_skipped,
        "initial_build_seconds": build.get("build_seconds"),
        "first_online_seal_seconds": first_seal_seconds,
        "final_online_seal_seconds": final_seal_seconds,
        "online_seal_seconds": total_seal_seconds,
        "seal_phase_count": len(all_seal_phases),
        "online_seal_phases": [
            {
                "through_sequence": int(phase["through_sequence"]),
                "seal_seconds": float(phase["seal_seconds"]),
                "verified": phase["seal"].get("verified") is True,
                "new_blocks": int(phase["seal"].get("new_blocks", 0)),
                "vacuum_bytes_reclaimed": int(phase["vacuum"]["bytes_reclaimed"]),
                "vacuum_seconds": float(phase["vacuum"]["seconds"]),
            }
            for phase in all_seal_phases
        ],
        "first_incremental_vacuum": first_vacuum,
        "final_incremental_vacuum": final_vacuum,
        "file_family": _file_family(candidate),
        "retained_file_family_bytes": _family_bytes(candidate),
        "sealed_blocks": sum(int(seal.get("new_blocks", 0)) for seal in seal_results),
        "locator_segment_count": int(final_seal.get("locator_segment_count", 0)),
        "locator_payload_bytes": int(final_seal.get("locator_payload_bytes", 0)),
        "locator_fingerprint_bits": int(
            final_seal.get("locator_fingerprint_bits", 0),
        ),
        "kway_locator_fanout": kway_locator_fanout,
        "single_run_row_locator": single_run_row_locator,
        "locator_segment_bytes_written": sum(
            int(seal.get("locator_segment_bytes_written", 0)) for seal in seal_results
        ),
        "range_block_version_4_count": range_block_version_4_count,
        "range_block_version_5_count": range_block_version_5_count,
        "range_block_version_6_count": range_block_version_6_count,
        "candidate_database": candidate.name,
    }
    if result["online_seal_verified"] is not True:
        raise RuntimeError("online V10 seal stage did not verify")
    return result


class _CheckpointableManager(Protocol):
    def checkpoint_run(self, run_id: str) -> object: ...


def _take_checkpoint(
    manager: _CheckpointableManager, run_id: str,
) -> tuple[float | None, str | None]:
    """Take a checkpoint, or report that the live state exceeds the size budget."""
    started = time.perf_counter()
    try:
        manager.checkpoint_run(run_id)
    except CheckpointSizeBudgetError:
        return None, "state_exceeds_budget"
    return time.perf_counter() - started, None


def _generate_reference(
    path: Path, pairs: int, identifiers: str, workload: str = "matched",
) -> dict[str, Any]:
    with _deterministic_clock():
        store, manager, buyer_token, seller_token, _ = _create_market(path, pairs)
        write_started = time.perf_counter()
        fills = sum(
            _submit_pair(
                manager, buyer_token, seller_token, index, identifiers, workload,
            )
            for index in range(pairs)
        )
        write_seconds = time.perf_counter() - write_started
        advance_started = time.perf_counter()
        manager.advance_run(RUN_ID, 2)
        advance_seconds = time.perf_counter() - advance_started
        # A reference state larger than the checkpoint budget is a limit of the
        # default layout, not a measurement failure. Record the limit explicitly
        # instead of aborting the stage, so the comparison keeps a usable source.
        checkpoint_seconds, checkpoint_skipped = _take_checkpoint(manager, RUN_ID)
        expected_actions, expected_fills = _workload_totals(pairs, workload)
        actions = expected_actions
        if fills != expected_fills:
            raise RuntimeError("V8 reference workload differs")
        run = manager.get_run(RUN_ID)
        state_fingerprint = stream_state_fingerprint(run)
        head = store.timeline_head_sequence(RUN_ID)
        head_row = store._connection.execute(
            "SELECT head_hash FROM runs WHERE run_id=?", (RUN_ID,),
        ).fetchone()
        if head_row is None or not isinstance(head_row[0], bytes):
            raise RuntimeError("V8 reference head hash is invalid")
        source_head_hash = bytes(head_row[0]).hex()
        store.close()

    return {
        "durable_actions": actions,
        "fills": fills,
        "workload_scenario": workload,
        "head_sequence": head,
        "source_head_hash": source_head_hash,
        "live_state_fingerprint": state_fingerprint,
        "write_seconds": write_seconds,
        "write_actions_per_second": actions / write_seconds,
        "advance_seconds": advance_seconds,
        "checkpoint_seconds": checkpoint_seconds,
        "checkpoint_skipped": checkpoint_skipped,
        "file_family": _file_family(path),
        "file_family_bytes": _family_bytes(path),
    }


def _verify_reference(
    root: Path, pairs: int, identifiers: str,
    arms: Sequence[str] = ARM_NAMES,
    *, checkpoint_layout: str = "default",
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
        if arm not in ARM_NAMES:
            raise RuntimeError("invalid online candidate verification request")
        candidate = root / f"online-{arm}.sqlite3"
        before = _sha256(candidate)
        recovery_started = time.perf_counter()
        with profile_stage("independent_recovery") as sample:
            if sample is not None:
                sample.input_bytes = _family_bytes(candidate)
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
        raw_evidence_match = candidate_head_hash == reference_head_hash
        semantic_evidence_match = raw_evidence_match
        if (
            checkpoint_layout == "lab-reservation-history-v1"
            and arm == "v14"
            and not raw_evidence_match
        ):
            semantic_evidence_match = (
                _same_business_evidence_except_checkpoint_encoding(source, candidate)
            )
        results[arm] = {
            "exact_independent_v8_state_match": exact,
            "exact_raw_evidence_match": raw_evidence_match,
            "exact_semantic_evidence_match": semantic_evidence_match,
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
            not exact or not (raw_evidence_match or semantic_evidence_match)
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
        "exact_raw_evidence_match": all(
            result["exact_raw_evidence_match"] is True
            for result in results.values()
        ),
        "exact_semantic_evidence_match": all(
            result["exact_semantic_evidence_match"] is True
            for result in results.values()
        ),
        "source_bytes_unchanged": source_unchanged,
        "source_head_hash": reference_head_hash,
        "live_state_fingerprint": expected[RUN_ID]["state_fingerprint"],
        "arms": results,
    }


WORKER_FAILURE_SCHEMA = "marketworld-online-storage-worker-failure-v1"
_SAFE_FAILURE_TYPES = frozenset({
    "AssertionError", "FileNotFoundError", "IntegrityError", "MemoryError",
    "OperationalError", "OSError", "PermissionError", "RuntimeError",
    "TimeoutError", "TypeError", "ValueError",
})


def _safe_failure_type(error: BaseException) -> str:
    name = type(error).__name__
    return name if name in _SAFE_FAILURE_TYPES else "OtherError"


def _write_worker_failure_artifact(
    root: Path, stage: str, error: BaseException, *,
    group_commit_observations: list[dict[str, Any]] | None = None,
    worker_exit_code: int | None = None,
    suffix: str = "-failure",
) -> Path:
    """Persist failure status and safe measurement data without exception text."""
    path = root / f"{stage}{suffix}.json"
    temporary_path = root / f".{path.name}.{os.getpid()}.tmp"
    observations = group_commit_observations
    group_commit = None
    if observations is not None:
        group_commit = {
            "measurement_unit": "group_commit_acknowledgement",
            "observations": observations,
            "successful_commit_count": sum(
                item.get("status") == "success" for item in observations
            ),
            "failed_commit_call_count": sum(
                item.get("status") == "failed" for item in observations
            ),
            "rejected_receipt_count": sum(
                int(item.get("rejected_receipts", 0)) for item in observations
            ),
        }
    payload = {
        "schema": WORKER_FAILURE_SCHEMA,
        "stage": stage,
        "status": "failed",
        "failure_type": _safe_failure_type(error),
        "worker_exit_code": worker_exit_code,
        "group_commit_latency": group_commit,
    }
    try:
        root.mkdir(parents=True, exist_ok=True)
        if path.exists():
            return path
        with temporary_path.open("x", encoding="utf-8") as output:
            json.dump(payload, output, allow_nan=False, separators=(",", ":"))
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        if path.exists():
            return path
        os.replace(temporary_path, path)
    except FileExistsError:
        return path
    except Exception:
        # Preserve the original worker exception; the supervisor can emit a
        # minimal exit-status artifact if this best-effort write did not land.
        return path
    finally:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass
    return path


def _worker(
    stage: str, root: Path, pairs: int, identifiers: str, *, locator_fanout: int = 8,
    range_codec: str = "zstd-19", workload: str = "matched",
    checkpoint_layout: str = "default",
) -> None:
    started = time.perf_counter()
    try:
        with StageProfiler(root) as profiler:
            result = _worker_result(
                stage, root, pairs, identifiers, locator_fanout=locator_fanout,
                range_codec=range_codec, workload=workload,
                checkpoint_layout=checkpoint_layout,
            )
    except BaseException as exc:
        _write_worker_failure_artifact(root, stage, exc)
        raise
    print(json.dumps({
        "stage": stage,
        "compact_backends": os.environ.get("MARKETWORLD_COMPACT_BACKENDS") == "1",
        "worker_seconds": time.perf_counter() - started,
        "peak_rss_bytes": _rss_peak_bytes(),
        "profile_stages": profiler.report(),
        "result": result,
    }, allow_nan=False))


def _worker_result(
    stage: str, root: Path, pairs: int, identifiers: str, *, locator_fanout: int = 8,
    range_codec: str = "zstd-19", workload: str = "matched",
    checkpoint_layout: str = "default",
) -> dict[str, Any]:
    if checkpoint_layout not in CHECKPOINT_LAYOUTS:
        raise ValueError("unsupported checkpoint layout")
    if checkpoint_layout != DEFAULT_CHECKPOINT_LAYOUT:
        if stage not in ("online-v14", "verify-v14"):
            raise ValueError("checkpoint lab layout is restricted to V14 candidate workers")
    if stage in (
        "online-v10", "online-v11", "online-v13", "online-v14", "online-v15",
        "online-v16",
    ):
        version, omit_locator_run_id = (
            (FINGERPRINT_VERSION, False) if stage == "online-v10" else
            (SINGLE_RUN_FINGERPRINT_VERSION, True) if stage == "online-v11" else
            (K_WAY_SINGLE_RUN_VERSION, False) if stage == "online-v14" else
            (RUN_SLOT_LOCATOR_VERSION, False) if stage == "online-v15" else
            (SINGLE_RUN_ROW_LOCATOR_VERSION, False) if stage == "online-v16" else
            (SEGMENTED_SINGLE_RUN_VERSION, False)
        )
        result = _run_online_arm(
            root, pairs, identifiers, version=version,
            omit_locator_run_id=omit_locator_run_id,
            segmented_locator=stage == "online-v13",
            run_slot_locator=stage == "online-v15",
            single_run_row_locator=stage == "online-v16",
            kway_locator_fanout=locator_fanout if stage == "online-v14" else None,
            range_codec=range_codec, workload=workload,
            checkpoint_layout=checkpoint_layout,
        )
    elif stage == "generate-v8":
        result = _generate_reference(
            root / "v8.sqlite3", pairs, identifiers, workload,
        )
    elif stage == "verify":
        result = _verify_reference(root, pairs, identifiers)
    elif stage.startswith("verify-"):
        result = _verify_reference(
            root, pairs, identifiers, (stage.removeprefix("verify-"),),
            checkpoint_layout=checkpoint_layout,
        )
    else:
        raise ValueError("unknown online storage stage")
    return result


def _run_stage(
    stage: str, root: Path, pairs: int, identifiers: str, *, locator_fanout: int = 8,
    range_codec: str = "zstd-19", workload: str = "matched",
    checkpoint_layout: str = "default",
) -> dict[str, Any]:
    report_path = root / f"{stage}.json"
    failure_path = root / f"{stage}-failure.json"
    fallback_path = root / f"{stage}-supervisor-failure.json"
    if failure_path.exists() or fallback_path.exists():
        raise FileExistsError(
            f"online storage stage failure artifact already exists: {failure_path.name}"
        )
    peak = workspace_bytes(root)
    samples = 0
    command = [
        sys.executable, "-m", "marketworld.benchmarks.online_storage_certification",
        "--workdir", str(root), "--pairs", str(pairs), "--identifiers", identifiers,
        "--workload", workload, "--worker", stage,
        "--range-codec", range_codec,
    ]
    if stage == "online-v14":
        command.extend(("--locator-fanout", str(locator_fanout)))
    if stage in ("online-v14", "verify-v14") and checkpoint_layout != "default":
        command.extend(("--checkpoint-layout", checkpoint_layout))
    env = {
        key: value for key, value in os.environ.items()
        if key != "GITHUB_TOKEN"
    }
    env.update({"SQLITE_TMPDIR": str(root), "TMPDIR": str(root)})
    started = time.perf_counter()
    with report_path.open("x", encoding="utf-8") as output:
        process = subprocess.Popen(
            command, stdout=output, stderr=subprocess.DEVNULL, env=env,
        )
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
        if not failure_path.exists():
            _write_worker_failure_artifact(
                root, stage, RuntimeError("worker exited without a failure report"),
                worker_exit_code=code,
            )
        try:
            failure = cast(dict[str, Any], json.loads(
                failure_path.read_text(encoding="utf-8")
            ))
            if (
                failure.get("schema") != WORKER_FAILURE_SCHEMA
                or failure.get("stage") != stage
                or failure.get("status") != "failed"
            ):
                failure = {}
        except (OSError, UnicodeError, json.JSONDecodeError, AttributeError):
            failure = {}
        failure_artifact_available = bool(failure)
        if not failure:
            if failure_path.exists():
                invalid_path = failure_path.with_suffix(".invalid")
                try:
                    os.replace(failure_path, invalid_path)
                except OSError:
                    pass
            _write_worker_failure_artifact(
                root, stage,
                RuntimeError("worker failure artifact was unavailable"),
                worker_exit_code=code,
                suffix="-supervisor-failure",
            )
            try:
                fallback = json.loads(fallback_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                # Keep the stage result fail-closed even if the fallback write
                # also failed. Do not surface worker stderr or exception text.
                if fallback_path.exists():
                    try:
                        os.replace(
                            fallback_path, fallback_path.with_suffix(".invalid"),
                        )
                    except OSError:
                        pass
                fallback = {
                    "schema": WORKER_FAILURE_SCHEMA,
                    "stage": stage,
                    "status": "failed",
                    "failure_type": "OtherError",
                    "worker_exit_code": code,
                    "group_commit_latency": None,
                }
            failure = fallback
            failure_path = fallback_path
            failure_artifact_available = fallback_path.exists()
        report_path.write_text(json.dumps({
            "stage": stage,
            "status": "failed",
            "worker_exit_code": code,
            "failure_artifact": (
                failure_path.name if failure_artifact_available else None
            ),
            "failure": failure,
        }, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
        raise RuntimeError(
            f"online storage stage {stage} failed with exit code {code}; "
            f"failure details are in {failure_path.name}"
        )
    data = cast(dict[str, Any], json.loads(report_path.read_text(encoding="utf-8")))
    if data.get("stage") != stage:
        raise RuntimeError("online storage stage report mismatch")
    if env.get("MARKETWORLD_COMPACT_BACKENDS") == "1" and data.get("compact_backends") is not True:
        raise RuntimeError("worker did not confirm compact backend selection")
    data["sampled_workspace_peak_bytes"] = max(peak, workspace_bytes(root))
    data["disk_samples"] = samples
    data["subprocess_wall_seconds"] = time.perf_counter() - started
    return data


def certify(
    root: Path, *, pairs: int = 500_000, identifiers: str = "short",
    locator_fanout: int = 8, range_codec: str = "zstd-19",
    workload: str = "matched", arm_names: Sequence[str] = ARM_NAMES,
    checkpoint_layout: str = "default",
    finalist_pair: bool = False,
    screen_run_id: str | None = None,
    screen_validation_token: str | None = None,
) -> dict[str, Any]:
    if type(pairs) is not int or not 1 <= pairs <= 1_000_000:
        raise ValueError("pairs must be in 1..1000000")
    if identifiers not in ("short", "long"):
        raise ValueError("identifiers must be short or long")
    if workload not in WORKLOADS:
        raise ValueError("workload must be one of the supported scenarios")
    if type(locator_fanout) is not int or locator_fanout not in (4, 8, 16):
        raise ValueError("locator fanout must be 4, 8 or 16")
    if range_codec not in ONLINE_RANGE_CODECS:
        raise ValueError("range codec must be a supported explicit Zstandard level")
    if checkpoint_layout not in CHECKPOINT_LAYOUTS:
        raise ValueError("unsupported checkpoint layout")
    expected_actions, _ = _workload_totals(pairs, workload)
    if checkpoint_layout != "default":
        valid_lab_selection = (
            finalist_pair and set(arm_names) == set(FINALIST_ARM_NAMES)
        ) or (
            not finalist_pair and tuple(arm_names) == ("v14",)
            and expected_actions < 1_000_000
        )
        if not valid_lab_selection:
            raise ValueError(
                "checkpoint lab layout requires the V14/V16 finalist pair, or "
                "a small-scale V14-only run"
            )
    _validate_arm_selection(
        arm_names, expected_actions=expected_actions, finalist_pair=finalist_pair,
    )
    validated_screen_run_id: str | None = None
    screen_run_sha: str | None = None
    if expected_actions >= 1_000_000:
        from marketworld.benchmarks.online_storage_certification_request import (
            parse_request,
            validate_screen_run,
        )

        if not screen_validation_token:
            raise ValueError(
                "million-action certification requires a GitHub token to validate its 100k screen"
            )
        repository = os.environ.get("GITHUB_REPOSITORY")
        current_sha = os.environ.get("GITHUB_SHA")
        current_branch = os.environ.get("GITHUB_REF_NAME")
        if not repository or not current_sha or not current_branch:
            raise ValueError(
                "million-action certification requires its GitHub repository, SHA and branch"
            )
        request = parse_request(
            pairs=str(pairs),
            certification_mode=("finalist-pair" if finalist_pair else "all-arms"),
            workload=workload,
            screen_run_id=screen_run_id or "",
        )
        screen_validation = validate_screen_run(
            request,
            repository=repository,
            token=screen_validation_token,
            current_sha=current_sha,
            current_branch=current_branch,
            repository_root=Path.cwd(),
        )
        validated_screen_run_id = screen_validation.run_id
        screen_run_sha = screen_validation.screen_sha
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    arm_order = tuple(f"online-{name}" for name in arm_names)
    stages: dict[str, dict[str, Any]] = {}
    stages["generate-v8"] = _run_stage(
        "generate-v8", root, pairs, identifiers, workload=workload,
    )
    generated = stages["generate-v8"]["result"]
    arms: dict[str, dict[str, Any]] = {}
    checked_arms: dict[str, dict[str, Any]] = {}
    verification_stages: list[dict[str, Any]] = []
    for stage in arm_order:
        name = stage.removeprefix("online-")
        verify_stage = f"verify-{name}"
        stages[stage] = _run_stage(
            stage, root, pairs, identifiers,
            locator_fanout=locator_fanout if stage == "online-v14" else 8,
            range_codec=range_codec, workload=workload,
            checkpoint_layout=checkpoint_layout,
        )
        checked_stage = _run_stage(
            verify_stage, root, pairs, identifiers, workload=workload,
            checkpoint_layout=checkpoint_layout,
        )
        stages[verify_stage] = checked_stage
        verification_stages.append(checked_stage)
        arms[name] = dict(stages[stage]["result"])
        checked_arms.update(checked_stage["result"]["arms"])
        candidate = root / f"online-{name}.sqlite3"
        if not candidate.is_file():
            raise RuntimeError(f"online {name.upper()} candidate disappeared before diagnostics")
        # Collect page ownership only after independent recovery has finished,
        # so dbstat traversal cannot warm the candidate before its restore timer.
        arms[name]["sqlite_storage_diagnostics"] = storage_diagnostics(candidate)
        if name not in ("v15", "v16"):
            for suffix in FILE_FAMILY_SUFFIXES:
                candidate.with_name(candidate.name + suffix).unlink(missing_ok=True)

    verification = {
        "verified": all(stage["result"]["verified"] for stage in verification_stages),
        "exact_raw_evidence_match": all(
            stage["result"]["exact_raw_evidence_match"]
            for stage in verification_stages
        ),
        "exact_semantic_evidence_match": all(
            stage["result"]["exact_semantic_evidence_match"]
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
        arm["exact_semantic_evidence_match"] = checked[
            "exact_semantic_evidence_match"
        ]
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
    million_scale = int(generated["durable_actions"]) >= 1_000_000
    peak_workspace = max(
        int(stage["sampled_workspace_peak_bytes"]) for stage in stages.values()
    )
    gates = _certification_gates(
        v8_bytes=v8_bytes, arms=arms, peak_workspace=peak_workspace,
        stage_peak_rss_bytes=tuple(
            stage["peak_rss_bytes"] for stage in stages.values()
        ),
        million_scale=million_scale,
    )
    v8_storage_diagnostics = storage_diagnostics(root / "v8.sqlite3")
    rss = [
        int(stage["peak_rss_bytes"])
        for stage in stages.values()
        if stage["peak_rss_bytes"] is not None
    ]
    result = {
        "report_version": 9,
        "range_block_version": max(
            int(arm["range_block_version"]) for arm in arms.values()
        ),
        "range_codec": range_codec,
        "checkpoint_layouts": {
            name: checkpoint_layout if name == "v14" else "default"
            for name in arm_names
        },
        "selected_arms": list(arm_names),
        "certification_mode": (
            "million-action-v14-v16-finalists" if finalist_pair and million_scale else
            "small-scale-v14-v16-pair" if finalist_pair else
            "all-storage-arms" if set(arm_names) == set(ARM_NAMES) else
            "selected-subset"
        ),
        "prerequisite_100k_screen_run_id": validated_screen_run_id,
        "prerequisite_100k_screen_commit_sha": screen_run_sha,
        "github_sha": os.environ.get("GITHUB_SHA"),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "stage_profile": {
            "schema_version": 1,
            "resource_sample_interval_seconds": SAMPLE_INTERVAL,
            "byte_semantics": (
                "logical payload bytes at instrumented software boundaries; SQLite "
                "write and commit byte counts are not physical device writes"
            ),
            "timing_semantics": (
                "nested stage durations overlap; CPU is current-thread time"
            ),
            "resource_peak_semantics": (
                "stage peak_rss_bytes is the worker process high-water mark (Windows "
                "peak working set equivalent); nested sampled_peak_rss_bytes and "
                "sampled_workspace_peak_bytes are interval-sampled lower bounds"
            ),
        },
        "workload": {
            "durable_actions": int(generated["durable_actions"]),
            "fills": int(generated["fills"]),
            "pairs": pairs,
            "scenario": workload,
            "head_sequence": int(generated["head_sequence"]),
            "identifiers": identifiers,
            "order_identifiers": (
                "sha256-128bit-hex" if identifiers == "long" else "short"
            ),
            "live_state_fingerprint": generated["live_state_fingerprint"],
            "source_head_hash": generated["source_head_hash"],
        },
        "v8_source_file_family_bytes": v8_bytes,
        "v8_sqlite_storage_diagnostics": v8_storage_diagnostics,
        "file_family_reduction_percent_vs_v8": reductions,
        "arms": arms,
        "exact_raw_evidence_match": verification["exact_raw_evidence_match"],
        "exact_semantic_evidence_match": verification[
            "exact_semantic_evidence_match"
        ],
        "source_bytes_unchanged": verification["source_bytes_unchanged"],
        "million_action_scale": million_scale,
        "gates": gates,
        "sampled_workspace_peak_bytes": peak_workspace,
        "max_stage_peak_rss_bytes": max(rss) if rss else None,
        "stages": stages,
        "notes": [
            "Each worker includes opt-in stage profiles with wall time, current-thread CPU, "
            "logical input/output bytes and sampled RSS/workspace/SQLite sidecar peaks. "
            "Nested stage durations overlap and must not be summed. Row byte counts use "
            "bounded SQLite values; compression buffers use exact lengths. SQLite write "
            "and commit bytes are logical payload, not physical device writes. Samples run "
            "every 100 ms and may miss shorter resource peaks.",
            "All candidates are independently initialized from the same deterministic "
            "synthetic market state and write the complete workload through GroupWriter.",
            "The long identifier profile uses SHA-512 action IDs and 128-bit "
            "SHA-256-derived order IDs; the short profile uses readable synthetic IDs. "
            "Candidates use identical "
            f"ordered actions, fixed synthetic timestamps, {range_codec}, same-range "
            "trade references with compact submit-order payloads, and FULL/DELETE durability.",
            "Each prefix is sealed in bounded audited chunks targeted at "
            "20% of the pair workload. "
            "Incremental vacuum after each intermediate chunk bounds "
            "rollback-journal and retained-space peaks.",
            "The independent V8 source is generated first. Each candidate is then built, "
            "independently recovered and cleaned before the next candidate; V15 and V16 "
            "are retained for direct run-slot versus runless-row inspection.",
            f"The deterministic {workload} scenario certifies online writing/sealing and storage; "
            "a scenario matrix is required before general performance conclusions.",
            "Workspace bytes are sampled every 100 ms and are a lower bound. Reports and "
            "uploaded artifacts contain JSON only; auth tokens are synthetic and omitted.",
            "Million-action gates are generated for exactly the selected arms. Every "
            "selected candidate must reduce the complete V8 file family by at least "
            "80%, recover independently to the exact state, preserve source bytes, "
            "provide a nonzero worker-process peak RSS high-water value for every stage, "
            "and keep sampled workspace <=1,000,000,000 bytes. RSS availability is "
            "gated without an arbitrary memory ceiling; nested RSS/workspace samples "
            "and workspace totals are lower bounds. "
            "The default mode "
            "selects all six historical arms; explicit finalist-pair mode selects "
            "exactly V14 and V16 for same-source certification.",
            "V13 stores appendable binary-carry locator segments in the same SQLite "
            "transaction as each newly sealed event range.",
            "V14 stores appendable fixed-fanout 4/8/16 k-way locator segments in the same "
            "SQLite transaction as each newly sealed event range.",
            "V16 stores a single-run locator without per-row owner fields, compatibility "
            "views, or locator triggers; its owner is the one-run database metadata.",
        ],
    }
    if checkpoint_layout != "default":
        result["notes"].append(
            "The isolated checkpoint lab intentionally changes checkpoint marker payloads, "
            "so exact_raw_evidence_match and the V8 chain head may differ. Acceptance then "
            "requires exact semantic timeline/trade equality through EvidenceReader, a "
            "fully verified candidate hash chain, exact independent state recovery, and an "
            "unchanged V8 source; this does not promote the checkpoint layout."
        )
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
    parser.add_argument("--workload", choices=WORKLOADS, default="matched")
    parser.add_argument("--arms", choices=ARM_NAMES, nargs="+")
    parser.add_argument(
        "--finalist-pair", action="store_true",
        help=(
            "select exactly V14 and V16 for finalist certification; at million "
            "scale, each candidate retains the full acceptance gates"
        ),
    )
    parser.add_argument(
        "--screen-run-id",
        help="successful complete 100k V14/V16 screen run required by the million-action workflow",
    )
    parser.add_argument("--locator-fanout", type=int, choices=(4, 8, 16), default=8)
    parser.add_argument(
        "--range-codec", choices=ONLINE_RANGE_CODECS, default="zstd-19",
    )
    parser.add_argument(
        "--checkpoint-layout", choices=CHECKPOINT_LAYOUTS, default="default",
        help="isolated V14 checkpoint codec candidate; does not change the default format",
    )
    parser.add_argument("--worker", choices=STAGES, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        # Opt-in candidate structures. Off by default so a run without the variable
        # measures exactly what it measured before.
        if os.environ.get("MARKETWORLD_COMPACT_BACKENDS") == "1":
            from marketworld.market.exchange import use_compact_backends

            use_compact_backends(True)
        _worker(
            args.worker, args.workdir, args.pairs, args.identifiers,
            locator_fanout=args.locator_fanout, range_codec=args.range_codec,
            workload=args.workload, checkpoint_layout=args.checkpoint_layout,
        )
    else:
        arm_names = args.arms
        if arm_names is None:
            arm_names = FINALIST_ARM_NAMES if args.finalist_pair else ARM_NAMES
        token: str | None = None
        expected_actions, _ = _workload_totals(args.pairs, args.workload)
        if expected_actions >= 1_000_000:
            _validate_arm_selection(
                arm_names,
                expected_actions=expected_actions,
                finalist_pair=args.finalist_pair,
            )
            token = os.environ.pop("GITHUB_TOKEN", None)
            if not token:
                raise ValueError("million-action CLI execution requires a GitHub Actions token")
        try:
            result = certify(
                args.workdir, pairs=args.pairs, identifiers=args.identifiers,
                locator_fanout=args.locator_fanout, range_codec=args.range_codec,
                workload=args.workload, arm_names=arm_names,
                checkpoint_layout=args.checkpoint_layout,
                finalist_pair=args.finalist_pair,
                screen_run_id=args.screen_run_id,
                screen_validation_token=token,
            )
        finally:
            if token is not None:
                os.environ["GITHUB_TOKEN"] = token
        print(json.dumps(
            result,
            indent=2, sort_keys=True, allow_nan=False,
        ), flush=True)


if __name__ == "__main__":
    main()
