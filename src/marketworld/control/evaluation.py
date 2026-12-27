"""Recompute independent scores from one completed, audited market database."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass

from marketworld.control.artifacts import ArtifactError, ArtifactManager
from marketworld.control.registry import ControlError, RunRecord, RunRegistry, RunState
from marketworld.evaluation.audit import audit_metrics
from marketworld.evaluation.liquidation import TerminalLiquidation, evaluate_terminal_liquidation
from marketworld.evaluation.metrics import EvaluationResult
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentRun, RunStatus
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.sqlite import StorageError


class EvaluationUnavailable(ControlError):
    """A control run has no verifiable, completed result."""


@dataclass(frozen=True, slots=True)
class RunEvaluation:
    run_id: str
    market_run_id: str
    config_fingerprint: str
    head_sequence: int
    state_fingerprint: str
    metrics: dict[str, EvaluationResult]


@dataclass(frozen=True, slots=True)
class TerminalRunEvaluation:
    run_id: str
    market_run_id: str
    config_fingerprint: str
    head_sequence: int
    state_fingerprint: str
    participants: dict[str, TerminalLiquidation]


@contextmanager
def _completed_market(
    registry: RunRegistry, run_id: str,
) -> Iterator[tuple[RunRecord, _HybridReadStore, ExperimentRun]]:
    """Shared independently recovered completed market, never worker report JSON."""
    record = registry.get(run_id)
    if record.state is not RunState.COMPLETED:
        raise EvaluationUnavailable("evaluation requires a completed run")
    name = record.config.get("result_database", "market.sqlite3")
    if not isinstance(name, str) or not name.endswith(".sqlite3"):
        raise EvaluationUnavailable("result_database must name a workspace SQLite file")
    try:
        database = ArtifactManager(registry).open_artifact(run_id, name)
        if not database.is_relative_to(registry.runs_dir.resolve() / run_id):
            raise EvaluationUnavailable("database is outside the run workspace")
        with closing(_HybridReadStore(database)) as store:
            manager = RunManager(store)
            runs = store.list_runs()
            if len(runs) != 1:
                raise EvaluationUnavailable("expected one market run per workspace")
            market_id = str(runs[0]["run_id"])
            run = manager.get_run(market_id)
            if run.status is not RunStatus.COMPLETED:
                raise EvaluationUnavailable("market run has not completed")
            yield record, store, run
    except (ArtifactError, StorageError, sqlite3.Error, OSError, ValueError) as exc:
        raise EvaluationUnavailable("cannot verify and evaluate the market database") from exc


def evaluate_run(registry: RunRegistry, run_id: str) -> RunEvaluation:
    """Existing equity-curve contract; score availability rules unchanged."""
    if registry.get(run_id).config.get("kind") == "economic-v1":
        raise EvaluationUnavailable("use economic-evaluation for formal-only economic scoring")
    with _completed_market(registry, run_id) as (record, store, run):
        market_id = run.config.run_id
        metrics = {
            participant: run.evaluate_participant(participant)
            for participant in sorted(run._participant_ids)
        }
        for participant, score in metrics.items():
            audit_metrics([s.point for s in run.equity_samples(participant)], score)
        if not metrics:
            raise EvaluationUnavailable("no participants to evaluate")
        return RunEvaluation(
            run_id=record.run_id, market_run_id=market_id,
            config_fingerprint=record.config_fingerprint,
            head_sequence=store.timeline_head_sequence(market_id),
            state_fingerprint=stream_state_fingerprint(run), metrics=metrics,
        )


def evaluate_terminal_run(registry: RunRegistry, run_id: str) -> TerminalRunEvaluation:
    """Score terminal depth independently, even when equity return is undefined."""
    if registry.get(run_id).config.get("kind") == "economic-v1":
        raise EvaluationUnavailable("use economic-evaluation for typed economic scoring")
    with _completed_market(registry, run_id) as (record, store, run):
        market_id = run.config.run_id
        participants = {
            participant: evaluate_terminal_liquidation(run, participant)
            for participant in sorted(run._participant_ids)
        }
        if not participants:
            raise EvaluationUnavailable("no participants to evaluate")
        return TerminalRunEvaluation(
            run_id=record.run_id, market_run_id=market_id,
            config_fingerprint=record.config_fingerprint,
            head_sequence=store.timeline_head_sequence(market_id),
            state_fingerprint=stream_state_fingerprint(run), participants=participants,
        )
