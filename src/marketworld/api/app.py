"""Versioned participant HTTP API."""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
from typing import Annotated, cast

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from marketworld import __version__
from marketworld.api.admission import AdmissionFull
from marketworld.api.v10_gateway import (
    ActionIdentity,
    ControlConflict,
    V10Gateway,
    open_v10_gateway,
)
from marketworld.market.models import Side
from marketworld.participants.service import (
    ActionReceipt,
    AuthenticationError,
    AuthorizationError,
    FillFeedUnavailableError,
    FillPage,
    IdempotencyConflictError,
    OpenOrderNotFoundError,
    OwnOrderObservation,
    ParticipantObservation,
    ParticipantPrincipal,
    ReceiptNotFoundError,
    RunManager,
    RunNotFoundError,
)
from marketworld.runs.experiment import AdvanceResult
from marketworld.storage.sqlite import StorageError


class SubmitOrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(min_length=1)
    instrument_id: str = Field(min_length=1)
    side: Side
    price_ticks: int = Field(gt=0)
    quantity: int = Field(gt=0)
    expected_revision: int | None = Field(default=None, ge=0)


class CancelOrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int | None = Field(default=None, ge=0)


class AdvanceBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    until_tick: int = Field(ge=0, le=2**63 - 1)
    max_events: int = Field(default=1000, ge=1, le=10000)


def create_app(
    manager: RunManager | None = None, *, v10_path: Path | None = None,
    operator_token: str | None = None,
    action_group_size: int = 32, action_wait_seconds: float = 0.0,
    async_action_wait: bool = True, experimental_wal: bool = False,
) -> FastAPI:
    """V10 is the sole deployed backend; manager injection is a test seam."""
    if manager is not None and v10_path is not None:
        raise ValueError("manager injection and V10 path are mutually exclusive")
    if manager is None and v10_path is None:
        v10_path = Path(os.getenv("MARKETWORLD_DATABASE_PATH", "runtime/marketworld.sqlite3"))

    if v10_path is not None and operator_token is None:
        operator_token = os.getenv("MARKETWORLD_OPERATOR_TOKEN")
    if operator_token is not None and (
        v10_path is None or not 32 <= len(operator_token) <= 512
    ):
        raise ValueError("operator token requires V10 and 32 to 512 characters")
    operator_digest = sha256(operator_token.encode("utf-8")).digest() if operator_token else None

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if v10_path is not None:
            with open_v10_gateway(
                v10_path, group_size=action_group_size, wait_seconds=action_wait_seconds,
                experimental_wal=experimental_wal,
            ) as gateway:
                application.state.run_manager = gateway
                try:
                    yield
                finally:
                    application.state.run_manager = None
        else:
            yield

    bearer = HTTPBearer(auto_error=False)
    app = FastAPI(
        title="MarketWorld",
        version=__version__,
        description="A deterministic market simulation benchmark for AI systems.",
        lifespan=lifespan,
    )
    app.state.run_manager = manager

    def gateway() -> RunManager | V10Gateway:
        selected = app.state.run_manager
        if selected is None:
            raise StorageError("service is not ready")
        return cast(RunManager | V10Gateway, selected)

    @app.exception_handler(AdmissionFull)
    async def admission_full(request: Request, exc: AdmissionFull) -> JSONResponse:
        return JSONResponse(
            status_code=429, content={"detail": str(exc), "code": "action_queue_full"},
        )

    @app.exception_handler(StorageError)
    async def storage_unavailable(request: Request, exc: StorageError) -> JSONResponse:
        # Never expose persistence internals or speculative action receipts.
        return JSONResponse(
            status_code=503,
            content={
                "detail": "Run storage unavailable; operator recovery required",
                "code": "run_storage_unavailable",
            },
        )

    def principal_for_run(
        run_id: str,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(bearer)
        ],
    ) -> ParticipantPrincipal:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Bearer authentication required")
        try:
            return gateway().authenticate(run_id, credentials.credentials)
        except AuthenticationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    async def identity_for_action(
        run_id: str,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(bearer)
        ],
    ) -> ParticipantPrincipal | ActionIdentity:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Bearer authentication required")
        token = credentials.credentials
        if not 1 <= len(token) <= 4096:
            raise HTTPException(status_code=401, detail="invalid bearer token")
        selected = gateway()
        if isinstance(selected, V10Gateway):
            return ActionIdentity(run_id, token)
        # Reference-engine test seam; production V10 authenticates in the group.
        try:
            return await run_in_threadpool(selected.authenticate, run_id, token)
        except AuthenticationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        selected = gateway()
        if isinstance(selected, V10Gateway):
            selected.ready()
        return {"status": "ok", "version": __version__}

    @app.get("/api/v1/protocol", tags=["participant"])
    def protocol() -> dict[str, object]:
        return {
            "protocol_version": "1.0",
            "authentication": "Bearer token scoped to one run",
            "idempotency": "Idempotency-Key header required for mutating actions",
            "operations": [
                "GET /api/v1/runs/{run_id}/observation",
                "GET /api/v1/runs/{run_id}/fills",
                "POST /api/v1/runs/{run_id}/orders",
                "GET /api/v1/runs/{run_id}/orders/{order_id}",
                "POST /api/v1/runs/{run_id}/orders/{order_id}/cancel",
                "GET /api/v1/runs/{run_id}/receipts/{action_id}",
            ],
        }

    @app.get("/api/v1/runs/{run_id}/observation", response_model=None, tags=["participant"])
    def observation(
        run_id: str,
        principal: Annotated[ParticipantPrincipal, Depends(principal_for_run)],
    ) -> ParticipantObservation:
        try:
            return gateway().observation(principal)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/runs/{run_id}/fills", response_model=None, tags=["participant"])
    def fills(
        run_id: str,
        principal: Annotated[ParticipantPrincipal, Depends(principal_for_run)],
        sequence: Annotated[int, Query(ge=1, le=2**63 - 1)] = 1,
        trade_index: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
        limit: Annotated[int, Query(ge=1, le=256)] = 128,
    ) -> FillPage:
        try:
            return gateway().fills(principal, sequence, trade_index, limit)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except FillFeedUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/runs/{run_id}/orders", response_model=None, tags=["participant"])
    async def submit_order(
        run_id: str,
        body: SubmitOrderBody,
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^\S+$")
        ],
        principal: Annotated[ParticipantPrincipal | ActionIdentity, Depends(identity_for_action)],
    ) -> ActionReceipt:
        try:
            selected = gateway()
            if isinstance(selected, RunManager) and isinstance(principal, ActionIdentity):
                raise StorageError("action backend changed during request")
            if isinstance(selected, V10Gateway):
                future = selected.enqueue_submit_order(
                    principal,
                    idempotency_key,
                    body.order_id,
                    body.instrument_id,
                    body.side,
                    body.price_ticks,
                    body.quantity,
                    body.expected_revision,
                )
                if async_action_wait:
                    return await asyncio.wrap_future(future)
                return await run_in_threadpool(future.result)
            assert isinstance(principal, ParticipantPrincipal)
            return await run_in_threadpool(
                selected.submit_order,
                principal,
                idempotency_key,
                body.order_id,
                body.instrument_id,
                body.side,
                body.price_ticks,
                body.quantity,
                body.expected_revision,
            )
        except AuthenticationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get(
        "/api/v1/runs/{run_id}/orders/{order_id}",
        response_model=None,
        tags=["participant"],
    )
    def own_order(
        run_id: str,
        order_id: str,
        principal: Annotated[ParticipantPrincipal, Depends(principal_for_run)],
    ) -> OwnOrderObservation:
        try:
            return gateway().own_order(principal, order_id)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (OpenOrderNotFoundError, RunNotFoundError) as exc:
            raise HTTPException(status_code=404, detail="live order not found") from exc

    @app.post(
        "/api/v1/runs/{run_id}/orders/{order_id}/cancel",
        response_model=None,
        tags=["participant"],
    )
    async def cancel_order(
        run_id: str,
        order_id: str,
        body: CancelOrderBody,
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^\S+$")
        ],
        principal: Annotated[ParticipantPrincipal | ActionIdentity, Depends(identity_for_action)],
    ) -> ActionReceipt:
        try:
            selected = gateway()
            if isinstance(selected, RunManager) and isinstance(principal, ActionIdentity):
                raise StorageError("action backend changed during request")
            if isinstance(selected, V10Gateway):
                future = selected.enqueue_cancel_order(
                    principal, idempotency_key, order_id, body.expected_revision
                )
                if async_action_wait:
                    return await asyncio.wrap_future(future)
                return await run_in_threadpool(future.result)
            assert isinstance(principal, ParticipantPrincipal)
            return await run_in_threadpool(
                selected.cancel_order,
                principal, idempotency_key, order_id, body.expected_revision
            )
        except AuthenticationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get(
        "/api/v1/runs/{run_id}/receipts/{action_id}",
        response_model=None,
        tags=["participant"],
    )
    def get_receipt(
        run_id: str,
        action_id: str,
        principal: Annotated[ParticipantPrincipal, Depends(principal_for_run)],
    ) -> ActionReceipt:
        try:
            return gateway().receipt(principal, action_id)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ReceiptNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


    if operator_digest is not None:
        def operator_gateway(
            credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
        ) -> V10Gateway:
            assert operator_digest is not None
            if credentials is None or not compare_digest(
                sha256(credentials.credentials.encode("utf-8")).digest(), operator_digest,
            ):
                raise HTTPException(status_code=401, detail="Operator authentication required")
            selected = gateway()
            if not isinstance(selected, V10Gateway):
                raise StorageError("operator backend unavailable")
            return selected

        @app.exception_handler(ControlConflict)
        async def control_conflict(request: Request, exc: ControlConflict) -> JSONResponse:
            return JSONResponse(status_code=409, content={"detail": str(exc)})

        @app.get("/api/v1/operator/run", tags=["operator"])
        def operator_status(
            selected: Annotated[V10Gateway, Depends(operator_gateway)],
        ) -> dict[str, object]:
            return selected.status()

        @app.post("/api/v1/operator/advance", tags=["operator"])
        def operator_advance(
            body: AdvanceBody,
            selected: Annotated[V10Gateway, Depends(operator_gateway)],
        ) -> AdvanceResult:
            return selected.advance(body.until_tick, body.max_events)

        @app.post("/api/v1/operator/pause", tags=["operator"])
        def operator_pause(
            selected: Annotated[V10Gateway, Depends(operator_gateway)],
        ) -> dict[str, str]:
            selected.pause()
            return {"status": "paused"}

        @app.post("/api/v1/operator/resume", tags=["operator"])
        def operator_resume(
            selected: Annotated[V10Gateway, Depends(operator_gateway)],
        ) -> dict[str, str]:
            selected.resume()
            return {"status": "running"}

        @app.get("/api/v1/operator/evaluation/{participant_id}", tags=["operator"])
        def operator_evaluation(
            participant_id: str,
            selected: Annotated[V10Gateway, Depends(operator_gateway)],
        ) -> dict[str, object]:
            try:
                return selected.evaluate(participant_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        @app.post("/api/v1/operator/seal", tags=["operator"])
        def operator_seal(
            selected: Annotated[V10Gateway, Depends(operator_gateway)],
        ) -> dict[str, object]:
            return selected.seal()

        @app.post("/api/v1/operator/checkpoint", tags=["operator"])
        def operator_checkpoint(
            selected: Annotated[V10Gateway, Depends(operator_gateway)],
        ) -> dict[str, int]:
            return {"checkpoint_sequence": selected.checkpoint()}

    return app


app = create_app()
