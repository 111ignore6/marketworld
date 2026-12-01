"""Versioned participant HTTP API."""

import os
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from marketworld import __version__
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
from marketworld.settings import checkpoint_interval_events_from_environment
from marketworld.storage.sqlite import SQLiteStore, StorageError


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


def create_app(manager: RunManager | None = None) -> FastAPI:
    if manager is None:
        database_path = os.environ.get(
            "MARKETWORLD_DATABASE_PATH", "runtime/marketworld.sqlite3"
        )
        run_manager = RunManager(
            SQLiteStore(database_path),
            checkpoint_interval_events=checkpoint_interval_events_from_environment(),
        )
    else:
        run_manager = manager
    bearer = HTTPBearer(auto_error=False)
    app = FastAPI(
        title="MarketWorld",
        version=__version__,
        description="A deterministic market simulation benchmark for AI systems.",
    )
    app.state.run_manager = run_manager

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
            return run_manager.authenticate(run_id, credentials.credentials)
        except AuthenticationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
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
            return run_manager.observation(principal)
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
            return run_manager.fills(principal, sequence, trade_index, limit)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except FillFeedUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/runs/{run_id}/orders", response_model=None, tags=["participant"])
    def submit_order(
        run_id: str,
        body: SubmitOrderBody,
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^\S+$")
        ],
        principal: Annotated[ParticipantPrincipal, Depends(principal_for_run)],
    ) -> ActionReceipt:
        try:
            return run_manager.submit_order(
                principal,
                idempotency_key,
                body.order_id,
                body.instrument_id,
                body.side,
                body.price_ticks,
                body.quantity,
                body.expected_revision,
            )
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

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
            return run_manager.own_order(principal, order_id)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (OpenOrderNotFoundError, RunNotFoundError) as exc:
            raise HTTPException(status_code=404, detail="live order not found") from exc

    @app.post(
        "/api/v1/runs/{run_id}/orders/{order_id}/cancel",
        response_model=None,
        tags=["participant"],
    )
    def cancel_order(
        run_id: str,
        order_id: str,
        body: CancelOrderBody,
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^\S+$")
        ],
        principal: Annotated[ParticipantPrincipal, Depends(principal_for_run)],
    ) -> ActionReceipt:
        try:
            return run_manager.cancel_order(
                principal, idempotency_key, order_id, body.expected_revision
            )
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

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
            return run_manager.receipt(principal, action_id)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ReceiptNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    return app


app = create_app()
