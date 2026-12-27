"""HTTP control-plane routes for creating and supervising independent runs.

The router is a thin adapter: every rule about legal state changes lives in
:mod:`marketworld.control.registry`, so the same rules apply to CLI callers and
to future scheduler workers. Routes are mounted under ``/control/runs`` and are
kept separate from the participant protocol.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Response, status
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from marketworld.control.artifacts import (
    ArtifactError,
    ArtifactManager,
    ArtifactMismatch,
    ArtifactNotFound,
)
from marketworld.control.batches import (
    BatchEvaluation,
    BatchProgress,
    batch_progress,
    evaluate_batch,
    register_batch,
)
from marketworld.control.economic_matrix import (
    ECONOMIC_MATRIX_KIND,
    EconomicMatrixEvaluation,
    EconomicMatrixProgress,
    economic_matrix_progress,
    evaluate_economic_matrix,
    register_economic_matrix,
)
from marketworld.control.economic_progress import EconomicProgressView, economic_progress
from marketworld.control.economic_series import EconomicSeriesView, SeriesBasis, economic_series
from marketworld.control.economics import (
    ECONOMIC_KIND,
    EconomicEvaluationView,
    EconomicSessionView,
    EconomicSettings,
    LiveMarketView,
    economic_market,
    economic_session,
    evaluate_economic,
    register_economic,
)
from marketworld.control.evaluation import (
    EvaluationUnavailable,
    RunEvaluation,
    TerminalRunEvaluation,
    evaluate_run,
    evaluate_terminal_run,
)
from marketworld.control.registry import (
    ACTIONS,
    AuditChainBroken,
    ControlError,
    InvalidRequest,
    RequestConflict,
    RunEvent,
    RunNotFound,
    RunRecord,
    RunRegistry,
    RunState,
    UnknownTransition,
)
from marketworld.control.resources import RunResources, read_resources
from marketworld.control.worker import Supervisor

TransitionAction = Literal["start", "pause", "resume", "cancel", "complete", "fail"]
MIN_OPERATOR_TOKEN_LENGTH = 16

_ERROR_STATUS: tuple[tuple[type[ControlError], int], ...] = (
    (RunNotFound, status.HTTP_404_NOT_FOUND),
    (EvaluationUnavailable, status.HTTP_409_CONFLICT),
    (RequestConflict, status.HTTP_409_CONFLICT),
    (UnknownTransition, status.HTTP_409_CONFLICT),
    (InvalidRequest, status.HTTP_400_BAD_REQUEST),
)


def _isoformat(value: float | None) -> str | None:
    if value is None:
        return None
    return datetime.fromtimestamp(value, UTC).isoformat()


class CreateRunRequest(BaseModel):
    """One idempotent request to register an experiment run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str = Field(min_length=1, max_length=128)
    config: dict[str, Any]
    label: str | None = Field(default=None, max_length=200)
    seed: int | None = None


class CreateBatchRequest(BaseModel):
    """Register a trusted operator's plan after preflighting its private inputs."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: str = Field(min_length=1, max_length=128)
    plan_path: str = Field(min_length=1, max_length=4096)
    label: str | None = Field(default=None, max_length=200)


class CreateEconomicRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: str = Field(min_length=1, max_length=128)
    label: str | None = Field(default=None, max_length=200)
    settings: EconomicSettings


class CreateEconomicMatrixRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: str = Field(min_length=1, max_length=128)
    label: str | None = Field(default=None, max_length=200)
    plan_path: str = Field(min_length=1, max_length=4096)
    expected_plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    pair_ids: list[str] = Field(min_length=1, max_length=14)
    strategies: list[str] = Field(min_length=1, max_length=7)


class EvaluateEconomicMatrixRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    run_ids: list[str] = Field(min_length=1, max_length=160)


class TransitionRequest(BaseModel):
    """One guarded lifecycle action."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: TransitionAction
    request_id: str | None = Field(default=None, min_length=1, max_length=128)


class RunView(BaseModel):
    """Persisted control metadata for one run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    request_id: str
    label: str | None
    seed: int | None
    state: str
    config: dict[str, Any]
    config_fingerprint: str
    workspace: str
    owner_pid: int | None
    created_at: str
    updated_at: str
    started_at: str | None
    finished_at: str | None
    heartbeat_at: str | None
    failure_code: str | None

    @classmethod
    def from_record(cls, record: RunRecord) -> RunView:
        return cls(
            run_id=record.run_id,
            request_id=record.request_id,
            label=record.label,
            seed=record.seed,
            state=record.state.value,
            config=record.config,
            config_fingerprint=record.config_fingerprint,
            workspace=record.workspace,
            owner_pid=record.owner_pid,
            created_at=_isoformat(record.created_at) or "",
            updated_at=_isoformat(record.updated_at) or "",
            started_at=_isoformat(record.started_at),
            finished_at=_isoformat(record.finished_at),
            heartbeat_at=_isoformat(record.heartbeat_at),
            failure_code=record.failure_code,
        )


class RunEventView(BaseModel):
    """One append-only registry event."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sequence: int
    kind: str
    at: str
    detail: dict[str, Any]

    @classmethod
    def from_event(cls, event: RunEvent) -> RunEventView:
        return cls(
            sequence=event.sequence,
            kind=event.kind,
            at=_isoformat(event.at) or "",
            detail=event.detail,
        )


def _translate(exc: ControlError) -> HTTPException:
    for error_type, code in _ERROR_STATUS:
        if isinstance(exc, error_type):
            return HTTPException(status_code=code, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


_BEARER = HTTPBearer(auto_error=False, scheme_name="ControlOperator")


def operator_guard(token: str) -> Callable[..., None]:
    """Build a dependency that requires the exact operator bearer token."""

    def require_operator(
        authorization: Annotated[HTTPAuthorizationCredentials | None, Depends(_BEARER)],
    ) -> None:
        if authorization is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="operator bearer token required",
            )
        presented = authorization.credentials
        if not hmac.compare_digest(presented.encode(), token.encode()):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="operator bearer token is invalid",
            )

    return require_operator


def build_control_router(
    registry: RunRegistry,
    *,
    artifacts: ArtifactManager | None = None,
    operator_token: str | None = None,
) -> APIRouter:
    """Build the control router bound to one registry instance.

    Without ``operator_token`` the router assumes a trusted local operator, which
    matches the loopback Preview today. Supplying a token makes every route
    require ``Authorization: Bearer <token>``; tokens shorter than
    ``MIN_OPERATOR_TOKEN_LENGTH`` are rejected instead of accepted quietly.
    """
    dependencies = []
    if operator_token is not None:
        if len(operator_token) < MIN_OPERATOR_TOKEN_LENGTH:
            raise ValueError("operator token must be at least 16 characters")
        dependencies.append(Depends(operator_guard(operator_token)))
    router = APIRouter(prefix="/control/runs", tags=["control"], dependencies=dependencies)
    manager = artifacts or ArtifactManager(registry)

    @router.post(
        "",
        response_model=RunView,
        status_code=status.HTTP_201_CREATED,
        summary="Register a run (idempotent on request_id)",
    )
    def create_run(payload: CreateRunRequest, response: Response) -> RunView:
        already_known = registry.get_by_request(payload.request_id) is not None
        try:
            record = registry.create(
                request_id=payload.request_id,
                config=payload.config,
                label=payload.label,
                seed=payload.seed,
            )
        except ControlError as exc:
            raise _translate(exc) from exc
        if already_known:
            response.status_code = status.HTTP_200_OK
        return RunView.from_record(record)

    @router.post(
        "/batches", response_model=RunView, status_code=status.HTTP_201_CREATED,
        summary="Register an independent batch by a private local plan",
    )
    def create_batch(payload: CreateBatchRequest, response: Response) -> RunView:
        already_known = registry.get_by_request(payload.request_id) is not None
        try:
            record = register_batch(registry, request_id=payload.request_id,
                                    plan_path=Path(payload.plan_path), label=payload.label)
        except ControlError as exc:
            raise _translate(exc) from exc
        if already_known:
            response.status_code = status.HTTP_200_OK
        return RunView.from_record(record)

    @router.post(
        "/economic", response_model=RunView, status_code=status.HTTP_201_CREATED,
        summary="Register a typed economic experiment without a command string",
    )
    def create_economic(payload: CreateEconomicRequest, response: Response) -> RunView:
        already_known = registry.get_by_request(payload.request_id) is not None
        try:
            record = register_economic(
                registry, request_id=payload.request_id, label=payload.label,
                settings=payload.settings,
            )
        except ControlError as exc:
            raise _translate(exc) from exc
        if already_known:
            response.status_code = status.HTTP_200_OK
        return RunView.from_record(record)

    @router.post(
        "/economic-matrix", response_model=RunView, status_code=status.HTTP_201_CREATED,
        summary="Register a bounded group of a committed private economic matrix",
    )
    def create_economic_matrix(
        payload: CreateEconomicMatrixRequest, response: Response,
    ) -> RunView:
        already_known = registry.get_by_request(payload.request_id) is not None
        try:
            record = register_economic_matrix(
                registry, request_id=payload.request_id, label=payload.label,
                plan_path=Path(payload.plan_path),
                expected_plan_sha256=payload.expected_plan_sha256,
                pair_ids=payload.pair_ids, strategies=payload.strategies,
            )
        except ControlError as exc:
            raise _translate(exc) from exc
        if already_known:
            response.status_code = status.HTTP_200_OK
        return RunView.from_record(record)

    @router.get(
        "/{run_id}/economic-matrix-status", response_model=EconomicMatrixProgress,
        summary="Inspect reported matrix coverage without replaying the live database",
    )
    def get_economic_matrix_status(run_id: str) -> EconomicMatrixProgress:
        try:
            return economic_matrix_progress(registry, run_id)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.post(
        "/economic-matrix/evaluate", response_model=EconomicMatrixEvaluation,
        summary="Independently aggregate explicit terminal groups",
    )
    def post_economic_matrix_evaluation(payload: EvaluateEconomicMatrixRequest) -> dict[str, Any]:
        try:
            return evaluate_economic_matrix(registry, payload.run_ids)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get(
        "/{run_id}/economic-session", response_model=EconomicSessionView,
        response_model_exclude_unset=True,
        summary="Read an active private loopback entrant handoff",
    )
    def get_economic_session(run_id: str, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return economic_session(registry, run_id)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get(
        "/{run_id}/economic-market", response_model=LiveMarketView,
        summary="Read latest complete public market quote cohort",
    )
    def get_economic_market(
        run_id: str, response: Response,
        after_window: Annotated[int, Query(ge=0, le=720)] = 0,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        try:
            return economic_market(registry, run_id, after_window)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get(
        "/{run_id}/economic-progress", response_model=EconomicProgressView,
        summary="Read sampled actual committed economic progress",
    )
    def get_economic_progress(run_id: str, response: Response) -> EconomicProgressView:
        response.headers["Cache-Control"] = "no-store"
        try:
            return economic_progress(registry, run_id)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get(
        "/{run_id}/economic-series", response_model=EconomicSeriesView,
        summary="Read bounded actual public historical bars or intraday quote series",
    )
    def get_economic_series(
        run_id: str, response: Response,
        symbol: Annotated[str, Query(min_length=3, max_length=4)],
        basis: SeriesBasis,
        after: Annotated[int, Query(ge=0, le=720)] = 0,
        limit: Annotated[int, Query(ge=1, le=128)] = 128,
    ) -> EconomicSeriesView:
        response.headers["Cache-Control"] = "no-store"
        try:
            return economic_series(registry, run_id, symbol, basis, after, limit)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get(
        "/{run_id}/economic-evaluation", response_model=EconomicEvaluationView,
        response_model_exclude_unset=True,
        summary="Independently verify formal economic score",
    )
    def get_economic_evaluation(run_id: str) -> dict[str, Any]:
        try:
            return evaluate_economic(registry, run_id)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get("", response_model=list[RunView], summary="List runs, newest first")
    def list_runs(
        state: Annotated[list[RunState] | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    ) -> list[RunView]:
        try:
            states = None if state is None else frozenset(state)
            records = registry.list_runs(states=states, limit=limit)
        except ControlError as exc:
            raise _translate(exc) from exc
        return [RunView.from_record(record) for record in records]

    @router.get("/summary", response_model=dict[str, int], summary="Run counts per state")
    def summarize() -> dict[str, int]:
        return registry.counts()

    @router.get(
        "/audit",
        response_model=dict[str, Any],
        summary="Verify the append-only audit chain",
    )
    def verify_audit() -> dict[str, Any]:
        try:
            return registry.audit_summary()
        except AuditChainBroken as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/{run_id}", response_model=RunView, summary="Read one run")
    def get_run(run_id: str) -> RunView:
        try:
            return RunView.from_record(registry.get(run_id))
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get(
        "/{run_id}/events",
        response_model=list[RunEventView],
        summary="Read the run event log",
    )
    def get_events(run_id: str) -> list[RunEventView]:
        try:
            registry.get(run_id)
            events = registry.events(run_id)
        except ControlError as exc:
            raise _translate(exc) from exc
        return [RunEventView.from_event(event) for event in events]

    @router.get(
        "/{run_id}/resources", response_model=RunResources,
        summary="Read live worker usage, workspace bytes and last recorded resources",
    )
    def resources(run_id: str) -> RunResources:
        try:
            return read_resources(registry, run_id)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get(
        "/{run_id}/batch-status", response_model=BatchProgress,
        summary="Read registered independent batch progress without exposing seeds",
    )
    def read_batch_status(run_id: str) -> BatchProgress:
        try:
            return batch_progress(registry, run_id)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get(
        "/{run_id}/batch-evaluation", response_model=BatchEvaluation,
        summary="Independently replay terminal batch scores and compare without exposing seeds",
    )
    def read_batch_evaluation(run_id: str) -> BatchEvaluation:
        try:
            return evaluate_batch(registry, run_id)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get(
        "/{run_id}/evaluation", response_model=RunEvaluation,
        summary="Replay a completed market and recompute each participant's five metrics",
    )
    def evaluation(run_id: str) -> RunEvaluation:
        try:
            return evaluate_run(registry, run_id)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.get(
        "/{run_id}/terminal-liquidation", response_model=TerminalRunEvaluation,
        summary="Replay a completed market and evaluate terminal executable depth",
    )
    def terminal_liquidation(run_id: str) -> TerminalRunEvaluation:
        try:
            return evaluate_terminal_run(registry, run_id)
        except ControlError as exc:
            raise _translate(exc) from exc

    @router.post(
        "/{run_id}/artifacts",
        response_model=dict[str, Any],
        status_code=status.HTTP_201_CREATED,
        summary="Collect and record the run workspace artifacts",
    )
    def collect_artifacts(run_id: str) -> dict[str, Any]:
        try:
            return manager.collect(run_id)
        except ArtifactNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ArtifactMismatch as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ArtifactError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get(
        "/{run_id}/artifacts",
        response_model=dict[str, Any],
        summary="Read the recorded artifact manifest",
    )
    def read_artifacts(run_id: str) -> dict[str, Any]:
        try:
            return manager.read_manifest(run_id)
        except ArtifactNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ArtifactError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get(
        "/{run_id}/artifacts/{name:path}",
        response_class=FileResponse,
        summary="Download one recorded artifact",
    )
    def download_artifact(run_id: str, name: str) -> FileResponse:
        try:
            path = manager.open_artifact(run_id, name)
        except ArtifactNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ArtifactMismatch as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ArtifactError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return FileResponse(path, filename=path.name)

    @router.post(
        "/{run_id}/actions",
        response_model=RunView,
        summary="Apply one guarded lifecycle action",
    )
    def apply_action(run_id: str, payload: TransitionRequest) -> RunView:
        if payload.action not in ACTIONS:
            raise HTTPException(status_code=400, detail=f"unknown action: {payload.action}")
        try:
            current = registry.get(run_id)
            if (
                current.config.get("kind") in {ECONOMIC_KIND, ECONOMIC_MATRIX_KIND}
                and payload.action != "cancel"
            ):
                raise UnknownTransition("typed economic workers can only be cancelled by operators")
            record = registry.transition(run_id, payload.action, request_id=payload.request_id)
        except ControlError as exc:
            raise _translate(exc) from exc
        return RunView.from_record(record)

    return router


class HostHealth(BaseModel):
    """Operator-visible service readiness without exposing token or private paths."""

    scheduler: Literal["manual", "running", "failed", "stopped"]
    active_runs: int


def control_app(
    registry: RunRegistry, *, token: str, supervisor: Supervisor | None = None,
) -> FastAPI:
    """Expose operator routes with optional continuous, lifetime-owned scheduling."""
    scheduler: Literal["manual", "running", "failed", "stopped"] = "manual"
    logger = logging.getLogger(__name__)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        nonlocal scheduler
        if supervisor is None:
            yield
            return
        stopped = asyncio.Event()
        scheduler = "running"

        async def dispatch() -> bool:
            nonlocal scheduler
            try:
                while not stopped.is_set():
                    await asyncio.to_thread(supervisor.tick)
                    try:
                        await asyncio.wait_for(stopped.wait(), timeout=0.1)
                    except TimeoutError:
                        pass
                return True
            except Exception:
                # On an unexpected scheduler fault, stop admitting work and
                # stop owned workers rather than pretending the host is healthy.
                scheduler = "failed"
                logger.exception("MarketWorld scheduler failed")
                return False
            finally:
                await asyncio.to_thread(supervisor.shutdown)

        task = asyncio.create_task(dispatch())
        try:
            yield
        finally:
            stopped.set()
            scheduler = "stopped" if await task else "failed"

    app = FastAPI(title="MarketWorld control", version="1.0.0", lifespan=lifespan)
    app.include_router(build_control_router(registry, operator_token=token))

    @app.get(
        "/control/health", response_model=HostHealth,
        responses={503: {"model": HostHealth}},
        dependencies=[Depends(operator_guard(token))],
    )
    def health(response: Response) -> HostHealth:
        if scheduler == "failed":
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HostHealth(
            scheduler=scheduler, active_runs=len(supervisor.active_run_ids) if supervisor else 0,
        )

    terminal_root = Path(__file__).resolve().parent / "terminal"
    terminal_assets = {
        "index.html": "text/html",
        "terminal.css": "text/css",
        "terminal.js": "text/javascript",
    }
    terminal_headers = {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": (
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        ),
    }

    def terminal_file(name: str) -> FileResponse:
        # This UI contains no credentials or run data. Only the fixed built-in
        # assets are public; every actual operator request remains bearer-guarded.
        if name not in terminal_assets:
            raise HTTPException(status_code=404, detail="terminal asset not found")
        path = terminal_root / name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="terminal asset not installed")
        return FileResponse(path, media_type=terminal_assets[name], headers=terminal_headers)

    @app.get("/terminal", include_in_schema=False)
    @app.get("/terminal/", include_in_schema=False)
    def terminal() -> FileResponse:
        return terminal_file("index.html")

    @app.get("/terminal/{asset}", include_in_schema=False)
    def terminal_asset(asset: str) -> FileResponse:
        return terminal_file(asset)

    return app
