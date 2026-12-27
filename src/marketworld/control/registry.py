"""Durable multi-run registry for the local control plane.

The registry keeps one SQLite database per workspace. Every run row records its
configuration fingerprint, workspace directory, owning process, heartbeat and
lifecycle state. State changes are compare-and-set on the persisted state, so
two operators cannot start the same run twice and a stale worker cannot
overwrite a newer decision.

This module deliberately owns only control metadata. Market data, evidence and
report artifacts stay in the per-run workspace created here, which is what keeps
one experiment's failure from touching another experiment's files.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

from marketworld.control.process import process_alive

CONTROL_DB_NAME: Final = "control.sqlite3"
GENESIS_HASH: Final = "0" * 64
RUNS_DIR_NAME: Final = "runs"
REGISTRY_SCHEMA_VERSION: Final = 3
MAX_REQUEST_ID_LENGTH: Final = 128
_REQUEST_ID_RE: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


class ControlError(RuntimeError):
    """Base class for control-plane failures."""


class InvalidRequest(ControlError):
    """A control request is malformed or missing required fields."""


class RequestConflict(ControlError):
    """A request id was reused with a different configuration."""


class RunNotFound(ControlError):
    """No run row exists for the requested identifier."""


class UnknownTransition(ControlError):
    """The requested action is not legal from the run's current state."""


class AuditChainBroken(ControlError):
    """The append-only event chain no longer verifies."""


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    INTERRUPTED = "interrupted"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATES: Final[frozenset[RunState]] = frozenset(
    {RunState.COMPLETED, RunState.FAILED, RunState.CANCELLED}
)
ACTIVE_STATES: Final[frozenset[RunState]] = frozenset(
    {RunState.QUEUED, RunState.RUNNING, RunState.PAUSED, RunState.INTERRUPTED}
)

ACTION_TRANSITIONS: Final[dict[str, dict[RunState, RunState]]] = {
    "start": {RunState.QUEUED: RunState.RUNNING},
    "pause": {RunState.RUNNING: RunState.PAUSED},
    # An interrupted run has no process left, so resuming it must return it to
    # the queue; RUNNING would claim a worker that does not exist.
    "resume": {RunState.PAUSED: RunState.RUNNING, RunState.INTERRUPTED: RunState.QUEUED},
    "cancel": {
        RunState.QUEUED: RunState.CANCELLED,
        RunState.RUNNING: RunState.CANCELLED,
        RunState.PAUSED: RunState.CANCELLED,
        RunState.INTERRUPTED: RunState.CANCELLED,
    },
    "complete": {RunState.RUNNING: RunState.COMPLETED},
    "fail": {
        RunState.QUEUED: RunState.FAILED,
        RunState.RUNNING: RunState.FAILED,
        RunState.PAUSED: RunState.FAILED,
    },
}
ACTIONS: Final[tuple[str, ...]] = tuple(ACTION_TRANSITIONS)


def fingerprint_config(config: Mapping[str, Any]) -> str:
    """Return a stable SHA-256 fingerprint of a JSON-serializable configuration."""
    if not isinstance(config, Mapping):
        raise InvalidRequest("run configuration must be a JSON object")
    try:
        canonical = json.dumps(dict(config), sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise InvalidRequest("run configuration must be JSON-serializable") from exc
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return digest


def _event_payload(run_id: str, at: float, kind: str, detail_json: str) -> str:
    return json.dumps(
        {"run_id": run_id, "at": at, "kind": kind, "detail": detail_json},
        sort_keys=True, separators=(",", ":"),
    )


@dataclass(frozen=True, slots=True)
class RunRecord:
    """One persisted run and its control metadata."""

    run_id: str
    request_id: str
    label: str | None
    seed: int | None
    config: dict[str, Any]
    config_fingerprint: str
    state: RunState
    workspace: str
    owner_pid: int | None
    created_at: float
    updated_at: float
    started_at: float | None
    finished_at: float | None
    heartbeat_at: float | None
    failure_code: str | None

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES


@dataclass(frozen=True, slots=True)
class RunEvent:
    """One append-only registry event in the hash chain."""

    sequence: int
    run_id: str
    at: float
    kind: str
    detail: dict[str, Any]
    prev_hash: str
    entry_hash: str


def _require_request_id(request_id: object) -> str:
    if not isinstance(request_id, str) or not request_id:
        raise InvalidRequest("request_id must be a non-empty string")
    if len(request_id) > MAX_REQUEST_ID_LENGTH or not _REQUEST_ID_RE.fullmatch(request_id):
        raise InvalidRequest("request_id contains unsupported characters")
    return request_id


def _row_to_record(row: sqlite3.Row) -> RunRecord:
    return RunRecord(
        run_id=str(row["run_id"]),
        request_id=str(row["request_id"]),
        label=None if row["label"] is None else str(row["label"]),
        seed=None if row["seed"] is None else int(row["seed"]),
        config=json.loads(str(row["config_json"])),
        config_fingerprint=str(row["config_fingerprint"]),
        state=RunState(str(row["state"])),
        workspace=str(row["workspace"]),
        owner_pid=None if row["owner_pid"] is None else int(row["owner_pid"]),
        created_at=float(row["created_at"]),
        updated_at=float(row["updated_at"]),
        started_at=None if row["started_at"] is None else float(row["started_at"]),
        finished_at=None if row["finished_at"] is None else float(row["finished_at"]),
        heartbeat_at=None if row["heartbeat_at"] is None else float(row["heartbeat_at"]),
        failure_code=None if row["failure_code"] is None else str(row["failure_code"]),
    )


class RunRegistry:
    """Durable, single-writer registry for independent experiment runs."""

    def __init__(self, root: str | Path, *, clock: Callable[[], float] = time.time) -> None:
        self._root = Path(root).expanduser().resolve()
        self._runs_dir = self._root / RUNS_DIR_NAME
        self._runs_dir.mkdir(parents=True, exist_ok=True)
        self._clock = clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(
            self._root / CONTROL_DB_NAME,
            check_same_thread=False,
            isolation_level=None,
            timeout=30.0,
        )
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA busy_timeout = 10000")
        try:
            self._migrate()
        except BaseException:
            self._db.close()
            raise

    # -- lifecycle ---------------------------------------------------------

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> RunRegistry:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- queries -----------------------------------------------------------

    def get(self, run_id: str) -> RunRecord:
        with self._lock:
            row = self._db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise RunNotFound(f"unknown run: {run_id}")
        return _row_to_record(row)

    def get_by_request(self, request_id: str) -> RunRecord | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM runs WHERE request_id = ?", (request_id,)
            ).fetchone()
        return None if row is None else _row_to_record(row)

    def list_runs(
        self, *, states: frozenset[RunState] | None = None, limit: int = 100
    ) -> list[RunRecord]:
        if limit < 1 or limit > 1000:
            raise InvalidRequest("limit must be between 1 and 1000")
        query = "SELECT * FROM runs"
        parameters: list[object] = []
        if states:
            placeholders = ",".join("?" for _ in states)
            query += f" WHERE state IN ({placeholders})"
            parameters.extend(state.value for state in sorted(states))
        query += " ORDER BY created_at DESC, run_id DESC LIMIT ?"
        parameters.append(limit)
        with self._lock:
            rows = self._db.execute(query, parameters).fetchall()
        return [_row_to_record(row) for row in rows]

    def next_queued(self) -> RunRecord | None:
        """Use insertion order even when timestamps tie or the queue exceeds 1000."""
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM runs WHERE state = 'queued' ORDER BY rowid LIMIT 1"
            ).fetchone()
        return None if row is None else _row_to_record(row)

    def latest_resources(self, run_id: str) -> tuple[float, dict[str, Any]] | None:
        """Read one resource observation without materializing the full audit history."""
        with self._lock:
            row = self._db.execute(
                "SELECT at,detail_json FROM run_events WHERE run_id=? AND kind='resources' "
                "ORDER BY sequence DESC LIMIT 1", (run_id,),
            ).fetchone()
        if row is None:
            return None
        return float(row["at"]), json.loads(row["detail_json"])

    def events(self, run_id: str) -> list[RunEvent]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM run_events WHERE run_id = ? ORDER BY sequence", (run_id,)
            ).fetchall()
        return [
            RunEvent(
                sequence=int(row["sequence"]),
                run_id=str(row["run_id"]),
                at=float(row["at"]),
                kind=str(row["kind"]),
                detail=json.loads(str(row["detail_json"])),
                prev_hash=str(row["prev_hash"]),
                entry_hash=str(row["entry_hash"]),
            )
            for row in rows
        ]

    def counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute(
                "SELECT state, COUNT(*) AS total FROM runs GROUP BY state"
            ).fetchall()
        return {str(row["state"]): int(row["total"]) for row in rows}

    # -- mutations ---------------------------------------------------------

    def create(
        self,
        *,
        request_id: str,
        config: Mapping[str, Any],
        label: str | None = None,
        seed: int | None = None,
    ) -> RunRecord:
        """Create one run, or return the existing run for an identical request."""
        request_id = _require_request_id(request_id)
        fingerprint = fingerprint_config(config)
        canonical = json.dumps(dict(config), sort_keys=True, separators=(",", ":"))
        if label is not None and (not isinstance(label, str) or len(label) > 200):
            raise InvalidRequest("label must be a string of at most 200 characters")
        if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int)):
            raise InvalidRequest("seed must be an integer")

        with self._write() as db:
            existing = self._select_request(db, request_id)
            if existing is not None:
                return self._replay_create(existing, fingerprint)

            run_id = f"run-{secrets.token_hex(12)}"
            workspace = self._runs_dir / run_id
            workspace.mkdir(parents=True, exist_ok=False)
            now = self._clock()
            try:
                db.execute(
                    "INSERT INTO runs (run_id, request_id, label, seed, config_json,"
                    " config_fingerprint, state, workspace, owner_pid, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
                    (
                        run_id, request_id, label, seed, canonical, fingerprint,
                        RunState.QUEUED.value, str(workspace), now, now,
                    ),
                )
            except sqlite3.IntegrityError:
                # A concurrent creator won the unique request id; reuse its row.
                existing = self._select_request(db, request_id)
                if existing is None:
                    raise
                return self._replay_create(existing, fingerprint)
            self._append_event(db, run_id, now, "created", {"state": RunState.QUEUED.value})
            row = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        assert row is not None
        return _row_to_record(row)

    def transition(
        self,
        run_id: str,
        action: str,
        *,
        owner_pid: int | None = None,
        failure_code: str | None = None,
        request_id: str | None = None,
    ) -> RunRecord:
        """Apply one guarded lifecycle action."""
        if owner_pid is not None and (type(owner_pid) is not int or owner_pid <= 0):
            raise InvalidRequest("owner_pid must be positive")
        if request_id is not None:
            _require_request_id(request_id)
        if action not in ACTION_TRANSITIONS:
            raise UnknownTransition(f"unknown action: {action}")
        if failure_code is not None and not isinstance(failure_code, str):
            raise InvalidRequest("failure_code must be a short string")
        if failure_code is not None and len(failure_code) > 120:
            raise InvalidRequest("failure_code must be a short string")

        with self._write() as db:
            row = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise RunNotFound(f"unknown run: {run_id}")
            if action in ("pause", "resume") and json.loads(row["config_json"]).get(
                "kind"
            ) in ("economic-v1", "economic-matrix-v1"):
                raise UnknownTransition(
                    "economic transport deadlines cannot be paused or resumed; cancel instead"
                )
            if request_id is not None:
                prior = db.execute(
                    "SELECT kind, detail_json FROM run_events WHERE run_id = ?"
                    " AND json_extract(detail_json, '$.action_request_id') = ?",
                    (run_id, request_id),
                ).fetchone()
                if prior is not None:
                    saved = json.loads(prior["detail_json"])
                    if prior["kind"] != f"transition:{action}" or saved["arguments"] != [
                        owner_pid, failure_code,
                    ]:
                        raise RequestConflict("action request_id was reused with other arguments")
                    return replace(
                        _row_to_record(row), state=RunState(saved["to"]), **saved["receipt"],
                    )
            current = RunState(str(row["state"]))
            target = ACTION_TRANSITIONS[action].get(current)
            if target is None:
                raise UnknownTransition(
                    f"action {action!r} is not legal from state {current.value!r}"
                )
            now = self._clock()
            started_at = row["started_at"]
            finished_at = row["finished_at"]
            heartbeat_at = row["heartbeat_at"]
            if target is RunState.RUNNING:
                started_at = now if started_at is None else started_at
                heartbeat_at = now
            if target in TERMINAL_STATES:
                finished_at = now
            next_owner = owner_pid if owner_pid is not None else row["owner_pid"]
            next_failure = failure_code if failure_code is not None else row["failure_code"]
            if target is RunState.QUEUED:
                next_owner = next_failure = heartbeat_at = None
            updated = db.execute(
                "UPDATE runs SET state = ?, updated_at = ?, started_at = ?, finished_at = ?,"
                " heartbeat_at = ?, owner_pid = ?, failure_code = ?"
                " WHERE run_id = ? AND state = ?",
                (
                    target.value, now, started_at, finished_at, heartbeat_at,
                    next_owner, next_failure,
                    run_id, current.value,
                ),
            )
            if updated.rowcount != 1:
                raise UnknownTransition(f"run {run_id} changed state during the transition")
            row = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            detail: dict[str, Any] = {"from": current.value, "to": target.value}
            if request_id is not None:
                detail["action_request_id"] = request_id
                detail["arguments"] = [owner_pid, failure_code]
                detail["receipt"] = {
                    key: row[key] for key in (
                        "owner_pid", "updated_at", "started_at", "finished_at",
                        "heartbeat_at", "failure_code",
                    )
                }
            self._append_event(db, run_id, now, f"transition:{action}", detail)
        assert row is not None
        return _row_to_record(row)

    def record_resources(
        self,
        run_id: str,
        *,
        peak_rss_bytes: int,
        cpu_seconds: float,
        samples: int,
        peak_workspace_bytes: int | None = None,
    ) -> None:
        """Append one resource observation for a run to the audit chain."""
        for name, value in (("peak_rss_bytes", peak_rss_bytes), ("samples", samples)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise InvalidRequest(f"{name} must be a non-negative integer")
        if peak_workspace_bytes is not None and (
            type(peak_workspace_bytes) is not int or peak_workspace_bytes < 0
        ):
            raise InvalidRequest("peak_workspace_bytes must be a non-negative integer")
        if cpu_seconds < 0:
            raise InvalidRequest("cpu_seconds must not be negative")
        with self._write() as db:
            row = db.execute("SELECT run_id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise RunNotFound(f"unknown run: {run_id}")
            self._append_event(
                db, run_id, self._clock(), "resources",
                {
                    "peak_rss_bytes": peak_rss_bytes,
                    "cpu_seconds": round(float(cpu_seconds), 6),
                    "samples": samples,
                    **({"peak_workspace_bytes": peak_workspace_bytes}
                       if peak_workspace_bytes is not None else {}),
                },
            )

    def heartbeat(self, run_id: str, *, owner_pid: int | None = None) -> RunRecord:
        """Record worker liveness for one non-terminal run."""
        with self._write() as db:
            row = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise RunNotFound(f"unknown run: {run_id}")
            current = RunState(str(row["state"]))
            if current in TERMINAL_STATES:
                raise UnknownTransition(f"cannot heartbeat terminal run in state {current.value!r}")
            now = self._clock()
            db.execute(
                "UPDATE runs SET heartbeat_at = ?, updated_at = ?, owner_pid = ? WHERE run_id = ?",
                (now, now, owner_pid if owner_pid is not None else row["owner_pid"], run_id),
            )
            row = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        assert row is not None
        return _row_to_record(row)

    @property
    def runs_dir(self) -> Path:
        """Directory that holds one workspace per run."""
        return self._runs_dir

    def record_prune(self, run_id: str, *, freed_bytes: int) -> None:
        """Append a prune observation to the audit chain."""
        if isinstance(freed_bytes, bool) or not isinstance(freed_bytes, int) or freed_bytes < 0:
            raise InvalidRequest("freed_bytes must be a non-negative integer")
        with self._write() as db:
            if db.execute(
                "SELECT run_id FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone() is None:
                raise RunNotFound(f"unknown run: {run_id}")
            self._append_event(
                db, run_id, self._clock(), "pruned", {"freed_bytes": freed_bytes},
            )

    def stale_runs(self, *, stale_after_seconds: float) -> list[RunRecord]:
        """List running runs that recovery would mark interrupted (read-only)."""
        if not math.isfinite(stale_after_seconds) or stale_after_seconds <= 0:
            raise InvalidRequest("stale_after_seconds must be positive")
        cutoff = self._clock() - stale_after_seconds
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM runs WHERE state IN (?, ?)",
                (RunState.RUNNING.value, RunState.PAUSED.value),
            ).fetchall()
        stale: list[RunRecord] = []
        for row in rows:
            heartbeat = row["heartbeat_at"]
            last_seen = (
                float(heartbeat) if heartbeat is not None
                else float(row["started_at"] or row["updated_at"])
            )
            if last_seen <= cutoff and not (row["owner_pid"] and process_alive(row["owner_pid"])):
                stale.append(_row_to_record(row))
        return stale

    def mark_interrupted(self, run_id: str, *, failure_code: str) -> bool:
        """Move a running or paused run to interrupted because its worker is gone.

        Used when a supervisor shuts down: after it has terminated its workers the
        runs must not keep claiming to be running until the heartbeat goes stale.
        """
        if not failure_code:
            raise InvalidRequest("failure_code is required")
        now = self._clock()
        with self._write() as db:
            if db.execute(
                "SELECT run_id FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone() is None:
                raise RunNotFound(f"unknown run: {run_id}")
            updated = db.execute(
                "UPDATE runs SET state = ?, updated_at = ?, failure_code = ?"
                " WHERE run_id = ? AND state IN (?, ?)",
                (
                    RunState.INTERRUPTED.value, now, failure_code, run_id,
                    RunState.RUNNING.value, RunState.PAUSED.value,
                ),
            )
            if updated.rowcount != 1:
                return False
            self._append_event(
                db, run_id, now, "interrupted", {"failure_code": failure_code},
            )
            return True

    def recover(self, *, stale_after_seconds: float) -> list[RunRecord]:
        """Mark runs whose worker stopped heartbeating as interrupted."""
        if not math.isfinite(stale_after_seconds) or stale_after_seconds <= 0:
            raise InvalidRequest("stale_after_seconds must be positive")
        now = self._clock()
        cutoff = now - stale_after_seconds
        recovered: list[RunRecord] = []
        with self._write() as db:
            rows = db.execute(
                "SELECT * FROM runs WHERE state IN (?, ?)",
                (RunState.RUNNING.value, RunState.PAUSED.value),
            ).fetchall()
            for row in rows:
                heartbeat = row["heartbeat_at"]
                if heartbeat is not None:
                    last_seen = float(heartbeat)
                else:
                    last_seen = float(row["started_at"] or row["updated_at"])
                if last_seen > cutoff or (row["owner_pid"] and process_alive(row["owner_pid"])):
                    continue
                updated = db.execute(
                    "UPDATE runs SET state = ?, updated_at = ?, failure_code = ?"
                    " WHERE run_id = ? AND state = ?",
                    (
                        RunState.INTERRUPTED.value, now, "worker_heartbeat_lost",
                        row["run_id"], row["state"],
                    ),
                )
                if updated.rowcount != 1:
                    continue
                self._append_event(
                    db, str(row["run_id"]), now, "recovered",
                    {"from": row["state"], "to": RunState.INTERRUPTED.value,
                     "stale_seconds": round(now - last_seen, 3)},
                )
                refreshed = db.execute(
                    "SELECT * FROM runs WHERE run_id = ?", (row["run_id"],)
                ).fetchone()
                if refreshed is not None:
                    recovered.append(_row_to_record(refreshed))
        return recovered

    # -- internals ---------------------------------------------------------

    def _migrate(self) -> None:
        with self._lock:
            version = int(self._db.execute("PRAGMA user_version").fetchone()[0])
            if version > REGISTRY_SCHEMA_VERSION:
                raise ControlError(f"unsupported registry version {version}")
            self._db.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL UNIQUE,
                    label TEXT,
                    seed INTEGER,
                    config_json TEXT NOT NULL,
                    config_fingerprint TEXT NOT NULL,
                    state TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    owner_pid INTEGER,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL,
                    heartbeat_at REAL,
                    failure_code TEXT
                );
                CREATE INDEX IF NOT EXISTS runs_by_state ON runs(state, created_at);
                CREATE TABLE IF NOT EXISTS run_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    at REAL NOT NULL,
                    kind TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL DEFAULT '',
                    entry_hash TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS run_events_by_run ON run_events(run_id, sequence);
                CREATE UNIQUE INDEX IF NOT EXISTS action_requests
                    ON run_events(run_id, json_extract(detail_json, '$.action_request_id'))
                    WHERE json_extract(detail_json, '$.action_request_id') IS NOT NULL;
                CREATE INDEX IF NOT EXISTS runs_queue ON runs(state);
                """
            )
            if version < 2:
                self._backfill_audit_chain()
            self._db.execute(f"PRAGMA user_version = {REGISTRY_SCHEMA_VERSION}")

    def _backfill_audit_chain(self) -> None:
        """Fill hashes for rows written before the chain existed, and nothing else.

        Existing hashes are never recomputed: rewriting them would let a tampered
        log be silently re-signed on the next open.
        """
        rows = self._db.execute(
            "SELECT sequence, run_id, at, kind, detail_json, entry_hash FROM run_events"
            " ORDER BY sequence"
        ).fetchall()
        previous = GENESIS_HASH
        for row in rows:
            stored = str(row["entry_hash"])
            if stored:
                previous = stored
                continue
            payload = _event_payload(
                str(row["run_id"]), float(row["at"]), str(row["kind"]), str(row["detail_json"])
            )
            entry_hash = hashlib.sha256(
                (previous + chr(10) + payload).encode("utf-8")
            ).hexdigest()
            self._db.execute(
                "UPDATE run_events SET prev_hash = ?, entry_hash = ? WHERE sequence = ?",
                (previous, entry_hash, int(row["sequence"])),
            )
            previous = entry_hash

    def verify_audit_chain(self) -> str:
        """Recompute the append-only chain and return its head hash."""
        with self._lock:
            rows = self._db.execute(
                "SELECT sequence, run_id, at, kind, detail_json, prev_hash, entry_hash"
                " FROM run_events ORDER BY sequence"
            ).fetchall()
        previous = GENESIS_HASH
        for row in rows:
            payload = _event_payload(
                str(row["run_id"]), float(row["at"]), str(row["kind"]), str(row["detail_json"])
            )
            entry_hash = hashlib.sha256(
                (previous + chr(10) + payload).encode("utf-8")
            ).hexdigest()
            if str(row["prev_hash"]) != previous or str(row["entry_hash"]) != entry_hash:
                raise AuditChainBroken(f"event chain breaks at sequence {row['sequence']}")
            previous = entry_hash
        return previous

    def audit_summary(self) -> dict[str, object]:
        """Verify the chain and return its head with the event count."""
        head = self.verify_audit_chain()
        with self._lock:
            row = self._db.execute("SELECT COUNT(*) FROM run_events").fetchone()
        return {"intact": True, "head": head, "events": 0 if row is None else int(row[0])}

    def audit_head(self) -> str:
        """Return the head hash of the event chain without a full verification."""
        with self._lock:
            row = self._db.execute(
                "SELECT entry_hash FROM run_events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
        return GENESIS_HASH if row is None else str(row[0])

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            else:
                self._db.execute("COMMIT")

    @staticmethod
    def _select_request(db: sqlite3.Connection, request_id: str) -> RunRecord | None:
        row = db.execute("SELECT * FROM runs WHERE request_id = ?", (request_id,)).fetchone()
        return None if row is None else _row_to_record(row)

    @staticmethod
    def _replay_create(existing: RunRecord, fingerprint: str) -> RunRecord:
        if existing.config_fingerprint != fingerprint:
            raise RequestConflict(
                f"request_id {existing.request_id!r} was already used with a "
                "different configuration"
            )
        return existing

    @staticmethod
    def _append_event(
        db: sqlite3.Connection, run_id: str, at: float, kind: str, detail: Mapping[str, Any]
    ) -> None:
        detail_json = json.dumps(dict(detail), sort_keys=True)
        row = db.execute(
            "SELECT entry_hash FROM run_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        previous = GENESIS_HASH if row is None else str(row[0])
        payload = _event_payload(run_id, at, kind, detail_json)
        entry_hash = hashlib.sha256(
            (previous + chr(10) + payload).encode("utf-8")
        ).hexdigest()
        db.execute(
            "INSERT INTO run_events (run_id, at, kind, detail_json, prev_hash, entry_hash)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, at, kind, detail_json, previous, entry_hash),
        )


def default_run_registry(root: str | Path) -> RunRegistry:
    """Open the registry that lives beside the configured data directory."""
    return RunRegistry(os.fspath(root))
