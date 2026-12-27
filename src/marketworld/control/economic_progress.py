"""Bounded operator-only economic progress; not score or durable market evidence."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from marketworld.control.registry import RunRegistry, RunState

PROGRESS_ENV = "MARKETWORLD_TYPED_ECONOMIC_PROGRESS"
PROGRESS_NAME = "economic-progress.json"
PROGRESS_TEMP_NAME = "economic-progress.tmp"
MAX_PROGRESS_BYTES = 4096
SAMPLE_INTERVAL_SECONDS = 1.0
# Ordinary paced decisions can be separated by 20 seconds. A stale sample
# means no recent observation, not necessarily a dead or stalled worker.
STALE_AFTER_SECONDS = 30.0
Count = Annotated[int, Field(ge=0, le=1_000_000)]
Elapsed = Annotated[int, Field(ge=0, le=2**63 - 1)]
SampleSeq = Annotated[int, Field(gt=0, le=2**63 - 1)]
ProgressPhase = Literal[
    "initializing", "history", "preparing", "waiting_for_entrant", "market",
    "finalizing", "sealing", "compacting", "verifying", "awaiting_terminal_ack",
    "report_written", "failed",
]
_PHASE_ORDER: tuple[ProgressPhase, ...] = (
    "initializing", "history", "preparing", "waiting_for_entrant", "market",
    "finalizing", "sealing", "compacting", "verifying", "awaiting_terminal_ack",
    "report_written", "failed",
)
_AFTER_MARKET = frozenset({
    "finalizing", "sealing", "compacting", "verifying", "awaiting_terminal_ack",
    "report_written",
})


class EconomicProgressSnapshot(BaseModel):
    """Private single-worker snapshot; deliberately no account/world/request fields."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal[1] = 1
    worker_pid: Annotated[int, Field(gt=0, le=2**63 - 1)]
    phase: ProgressPhase
    history_completed: Count
    history_planned: Count
    market_completed: Count
    market_planned: Count
    decisions_completed: Count
    decisions_planned: Count
    elapsed_ms: Elapsed
    sample_seq: SampleSeq

    @model_validator(mode="after")
    def valid_counts(self) -> EconomicProgressSnapshot:
        if (
            self.history_completed > self.history_planned
            or self.market_completed > self.market_planned
            or self.decisions_completed > self.decisions_planned
            or self.decisions_completed > self.market_completed
            or not 0 < self.decisions_planned <= self.market_planned
            or (self.market_completed > 0 and self.history_completed != self.history_planned)
        ):
            raise ValueError("economic progress counts invalid")
        if self.phase == "initializing" and (
            self.history_completed or self.market_completed or self.decisions_completed
        ):
            raise ValueError("initializing progress cannot contain committed windows")
        if self.phase in ("history", "preparing", "waiting_for_entrant") and (
            self.market_completed or self.decisions_completed
        ):
            raise ValueError("preformal progress cannot contain formal windows")
        if self.phase not in ("initializing", "history", "failed") and (
            self.history_completed != self.history_planned
        ):
            raise ValueError("formal progress requires completed planned predecessor sessions")
        if self.phase in _AFTER_MARKET and (
            self.market_completed != self.market_planned
            or self.decisions_completed != self.decisions_planned
        ):
            raise ValueError("post-market progress requires completed planned formal work")
        return self


class EconomicProgressView(BaseModel):
    """Safe typed operator view; registry lifecycle is always authoritative."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    run_id: str
    state: RunState
    phase: ProgressPhase | None = None
    history_completed: Count | None = None
    history_planned: Count | None = None
    market_completed: Count | None = None
    market_planned: Count | None = None
    decisions_completed: Count | None = None
    decisions_planned: Count | None = None
    elapsed_ms: Elapsed | None = None
    sample_seq: SampleSeq | None = None
    stale: bool = True


class EconomicProgressWriter:
    """Update after committed units only. Atomically sample at <=1Hz plus phase edges.

    No fsync, SQLite action, checkpoint, network request, or per-trade artifact.
    Internal counters advance even when the timed sample is skipped. Optional
    diagnostic I/O errors cannot fail the market or substitute for its report.
    """

    def __init__(
        self, root: Path, *, history_planned: int, market_planned: int, decision_stride: int,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        if (
            type(decision_stride) is not int or decision_stride < 1
            or type(market_planned) is not int or market_planned <= 0
            or market_planned % decision_stride != 0
        ):
            raise ValueError("invalid economic progress cadence")
        self.root = root
        self._clock = clock
        self._start = clock()
        self._last_attempt = float("-inf")
        self._decision_stride = decision_stride
        self._snapshot = EconomicProgressSnapshot(
            worker_pid=os.getpid(), phase="initializing", history_completed=0,
            history_planned=history_planned, market_completed=0, market_planned=market_planned,
            decisions_completed=0, decisions_planned=market_planned // decision_stride,
            elapsed_ms=0, sample_seq=1,
        )
        self._published_seq = 0

    def sample(
        self, phase: ProgressPhase, *,
        history_completed: int | None = None, market_completed: int | None = None,
        decisions_completed: int | None = None,
    ) -> bool:
        """Return True only when a complete replacement actually publishes."""
        old = self._snapshot
        if old.phase in ("failed", "report_written") and phase != old.phase:
            raise ValueError("terminal progress cannot change phase")
        if _PHASE_ORDER.index(phase) < _PHASE_ORDER.index(old.phase):
            raise ValueError("economic progress phase cannot regress")
        now = self._clock()
        data = old.model_dump()
        data.update(
            phase=phase,
            history_completed=old.history_completed if history_completed is None
            else history_completed,
            market_completed=old.market_completed if market_completed is None else market_completed,
            decisions_completed=old.decisions_completed if decisions_completed is None
            else decisions_completed,
            elapsed_ms=max(old.elapsed_ms, int((now - self._start) * 1000)),
            sample_seq=self._published_seq + 1,
        )
        candidate = EconomicProgressSnapshot.model_validate(data)
        if (
            candidate.history_completed < old.history_completed
            or candidate.market_completed < old.market_completed
            or candidate.decisions_completed < old.decisions_completed
            or candidate.decisions_completed != (
                candidate.market_completed + self._decision_stride - 1
            ) // self._decision_stride
        ):
            raise ValueError("economic progress must follow committed decision cadence")
        self._snapshot = candidate
        if phase == old.phase and now - self._last_attempt < SAMPLE_INTERVAL_SECONDS:
            return False
        self._last_attempt = now
        payload = candidate.model_dump_json().encode("utf-8")
        if len(payload) > MAX_PROGRESS_BYTES:
            return False
        temporary = self.root / PROGRESS_TEMP_NAME
        created = False
        try:
            # Fixed name belongs to a single isolated worker. Never follow or
            # overwrite an existing temporary file, even after an interrupted run.
            with temporary.open("xb") as stream:
                created = True
                stream.write(payload)
            temporary.replace(self.root / PROGRESS_NAME)
            self._published_seq += 1
            return True
        except OSError:
            # Windows readers can briefly hold a sharing lock during replace.
            # Keep the last complete sample; retry on the next timed/phase sample.
            return False
        finally:
            if created:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass


def _read_progress_file(world: Path) -> tuple[bytes, os.stat_result, os.stat_result] | None:
    """Read one complete sample, retry briefly only on transient sharing denial."""
    path = world / PROGRESS_NAME
    for attempt in range(3):
        try:
            if (
                world.is_symlink() or world.resolve(strict=True) != world
                or path.is_symlink() or path.resolve(strict=True).parent != world
                or not path.is_file()
            ):
                return None
            with path.open("rb") as stream:
                before = os.fstat(stream.fileno())
                raw = stream.read(MAX_PROGRESS_BYTES + 1)
                after = os.fstat(stream.fileno())
            return raw, before, after
        except PermissionError:
            # Windows can briefly deny opening the previous file during an
            # atomic replacement. Retry only that I/O failure, never invalid
            # content or other errors. Added sleep is bounded to 10 ms total.
            if attempt == 2:
                raise
            time.sleep(0.005)
    return None


def economic_progress(
    registry: RunRegistry, run_id: str, *, clock: Callable[[], float] = time.time,
) -> EconomicProgressView:
    """Operator read path for queued, running, failed, interrupted or completed runs."""
    # Lazy import keeps writer independent of the control API and its models.
    from marketworld.control.economics import settings_for
    from marketworld.scenarios.pacing import TrialTiming

    record = registry.get(run_id)
    settings = settings_for(record)
    blank = EconomicProgressView(run_id=run_id, state=record.state)
    if record.state is RunState.QUEUED:
        return blank
    try:
        root = Path(record.workspace).resolve(strict=True)
        if root != registry.runs_dir.resolve() / run_id:
            return blank
        read = _read_progress_file(root / "world")
        if read is None:
            return blank
        raw, before, after = read
        if (
            len(raw) > MAX_PROGRESS_BYTES or before.st_size != len(raw)
            or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns
        ):
            return blank
        snapshot = EconomicProgressSnapshot.model_validate_json(raw)
        config = settings.world_config()
        timing = TrialTiming(settings.timing_mode, settings.decision_timeout_seconds)
        if (
            snapshot.history_planned != (
                0 if settings.history_mode == "reference" else config.history_days
            )
            or snapshot.market_planned != config.trading_days * config.windows_per_day
            or snapshot.decisions_planned != snapshot.market_planned // timing.decision_stride
            or snapshot.decisions_completed != (
                snapshot.market_completed + timing.decision_stride - 1
            ) // timing.decision_stride
            or record.owner_pid is None or snapshot.worker_pid != record.owner_pid
        ):
            # A previous attempt or malformed diagnostic is not a sample of
            # this registry-owned worker.
            return blank
        # A concurrent registry transition is authoritative even if it took
        # place while reading the atomic sample. Never claim a stale worker
        # belongs to a new attempt or suppress a completed/cancelled state.
        latest = registry.get(run_id)
        if latest.state is RunState.QUEUED or latest.owner_pid != snapshot.worker_pid:
            return EconomicProgressView(run_id=run_id, state=latest.state)
        age = clock() - before.st_mtime
        if latest.state is RunState.RUNNING:
            stale = snapshot.phase == "failed" or age < -1.0 or age > STALE_AFTER_SECONDS
        elif latest.state is RunState.COMPLETED:
            stale = snapshot.phase != "report_written"
        else:
            stale = True
        fields = snapshot.model_dump(exclude={"schema_version", "worker_pid"})
        return EconomicProgressView(run_id=run_id, state=latest.state, stale=stale, **fields)
    except (OSError, ValueError, ValidationError, TypeError, OverflowError, RuntimeError):
        return blank
