"""Versioned participant HTTP API."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import Context
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
from typing import Annotated, Any, cast

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from marketworld import __version__
from marketworld.api.admission import AdmissionFull
from marketworld.api.local_control import (
    LocalControlAuthority,
    create_local_control_router,
)
from marketworld.api.local_run_backend import LocalRunBackend
from marketworld.api.request_observations import (
    BoundedObservationWriter,
    RequestObservationMiddleware,
    SynchronousRequestObservationMiddleware,
)
from marketworld.api.schemas import (
    ActionReceiptResponse,
    ApiError,
    CheckpointResponse,
    ErrorCode,
    EvaluationResponse,
    HealthResponse,
    OperatorStateResponse,
    OperatorStatusResponse,
    ParticipantTradeView,
    ProtocolResponse,
    SealResponse,
)
from marketworld.api.v10_gateway import (
    ActionIdentity,
    ControlConflict,
    V10Gateway,
    open_v10_gateway,
)
from marketworld.control.api import build_control_router
from marketworld.control.registry import RunRegistry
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
from marketworld.storage.operator_lock import local_preview_lock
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


class ApiHTTPException(HTTPException):
    """HTTP error with a stable machine-readable code."""

    def __init__(
        self, status_code: int, code: ErrorCode, detail: str, *,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.code = code


_ERROR_DESCRIPTIONS = {
    500: "An unexpected service error occurred. Details are kept out of the response.",
    401: "Authentication is missing or invalid.",
    403: "The authenticated principal lacks the required permission.",
    404: "The requested run or resource was not found, or the API is disabled.",
    409: "The request conflicts with the durable run state or idempotency record.",
    422: "The request does not satisfy the API schema or domain constraints.",
    429: "The bounded action admission queue is full; the request was not executed.",
    503: "The service cannot safely serve this request until operator recovery.",
}
_REJECTED_ACTION_MESSAGE = "Action was rejected"
_INVALID_ACTION_DETAIL = "Invalid action"


def _error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    documented = set(statuses) | {500}
    return {
        status: {"model": ApiError, "description": _ERROR_DESCRIPTIONS[status]}
        for status in documented
    }


def _default_error_code(status_code: int) -> ErrorCode:
    codes: dict[int, ErrorCode] = {
        500: "internal_error",
        400: "bad_request",
        401: "authentication_required",
        403: "permission_denied",
        404: "resource_not_found",
        409: "request_conflict",
        422: "invalid_request",
        429: "action_queue_full",
        503: "service_unavailable",
    }
    return codes.get(status_code, "http_error")


def _participant_receipt(receipt: ActionReceipt) -> ActionReceiptResponse:
    """Remove counterparty identifiers from the public receipt representation."""
    participant_id = receipt.participant_id
    trades: list[ParticipantTradeView] = []
    for trade in receipt.trades:
        is_buyer = trade.buyer_id == participant_id
        is_seller = trade.seller_id == participant_id
        if not is_buyer and not is_seller:
            raise StorageError("action receipt trade does not belong to its participant")
        if is_buyer:
            trades.append(ParticipantTradeView(
                trade_id=trade.trade_id,
                instrument_id=trade.instrument_id,
                side=Side.BUY,
                order_id=trade.buy_order_id,
                price_ticks=trade.price_ticks,
                quantity=trade.quantity,
                executed_at=trade.executed_at,
            ))
        if is_seller:
            trades.append(ParticipantTradeView(
                trade_id=trade.trade_id,
                instrument_id=trade.instrument_id,
                side=Side.SELL,
                order_id=trade.sell_order_id,
                price_ticks=trade.price_ticks,
                quantity=trade.quantity,
                executed_at=trade.executed_at,
            ))
    return ActionReceiptResponse(
        action_id=receipt.action_id,
        run_id=receipt.run_id,
        participant_id=receipt.participant_id,
        action_type=receipt.action_type,
        accepted=receipt.accepted,
        accepted_tick=receipt.accepted_tick,
        market_revision=receipt.market_revision,
        trades=trades,
        cancelled_order_id=receipt.cancelled_order_id,
        remaining_quantity=receipt.remaining_quantity,
        released_cash_minor=receipt.released_cash_minor,
        error_code=receipt.error_code,
        error_message=(
            receipt.error_message if receipt.accepted else _REJECTED_ACTION_MESSAGE
        ),
    )


def create_app(
    manager: RunManager | None = None, *, v10_path: Path | None = None,
    operator_token: str | None = None,
    local_control_backend: LocalRunBackend | None = None,
    local_bootstrap_capability: str | None = None,
    local_control_authority: LocalControlAuthority | None = None,
    action_group_size: int = 32, action_wait_seconds: float = 0.0,
    async_action_wait: bool = True, experimental_wal: bool = False,
    admission_context: Context | None = None,
    request_observations_path: Path | None = None,
    request_observations_mode: str = "batched",
    control_root: Path | None = None,
    control_operator_token: str | None = None,
) -> FastAPI:
    """V10 is the sole deployed backend; manager injection is a test seam."""
    if sum((manager is not None, v10_path is not None, local_control_backend is not None)) > 1:
        raise ValueError("manager, V10 path, and local control backend are mutually exclusive")
    if (control_root is None) != (control_operator_token is None):
        raise ValueError("control_root and control_operator_token must be provided together")
    control_registry: RunRegistry | None = (
        RunRegistry(control_root) if control_root is not None else None
    )
    if local_control_backend is None:
        if local_bootstrap_capability is not None or local_control_authority is not None:
            raise ValueError("local control capability and authority require a backend")
    elif local_bootstrap_capability is None or local_control_authority is None:
        raise ValueError("local control backend requires capability and authority")
    if local_control_backend is not None and operator_token is not None:
        raise ValueError("local preview does not accept an operator bearer token")
    if manager is None and v10_path is None and local_control_backend is None:
        v10_path = Path(os.getenv("MARKETWORLD_DATABASE_PATH", "runtime/marketworld.sqlite3"))
    if request_observations_mode not in {"batched", "synchronous"}:
        raise ValueError("request_observations_mode must be 'batched' or 'synchronous'")

    if v10_path is not None and operator_token is None:
        operator_token = os.getenv("MARKETWORLD_OPERATOR_TOKEN")
    if operator_token is not None and (
        v10_path is None or not 32 <= len(operator_token) <= 512
    ):
        raise ValueError("operator token requires V10 and 32 to 512 characters")
    operator_digest = sha256(operator_token.encode("utf-8")).digest() if operator_token else None

    @asynccontextmanager
    async def _inner_lifespan(application: FastAPI) -> AsyncIterator[None]:
        if local_control_backend is not None:
            with local_preview_lock(local_control_backend.output_path):
                local_control_backend.start()
                application.state.run_manager = local_control_backend.gateway
                try:
                    yield
                finally:
                    local_control_backend.close()
                    application.state.run_manager = None
        elif v10_path is not None:
            with open_v10_gateway(
                v10_path, group_size=action_group_size, wait_seconds=action_wait_seconds,
                experimental_wal=experimental_wal, admission_context=admission_context,
            ) as gateway:
                application.state.run_manager = gateway
                try:
                    yield
                finally:
                    application.state.run_manager = None
        else:
            yield

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        try:
            async with _inner_lifespan(application):
                if control_registry is not None:
                    control_registry.recover(stale_after_seconds=300.0)
                yield
        finally:
            if control_registry is not None:
                control_registry.close()

    bearer = HTTPBearer(auto_error=False)
    app = FastAPI(
        title="MarketWorld",
        version=__version__,
        description="A deterministic market simulation benchmark for AI systems.",
        lifespan=lifespan,
    )
    app.state.run_manager = manager
    app.state.local_control_backend = local_control_backend
    if control_registry is not None:
        assert control_operator_token is not None
        app.include_router(
            build_control_router(control_registry, operator_token=control_operator_token)
        )
        app.state.control_registry = control_registry

    if local_control_backend is not None:
        assert local_bootstrap_capability is not None
        assert local_control_authority is not None
        app.include_router(create_local_control_router(
            local_control_backend, local_bootstrap_capability, local_control_authority,
        ))

    def gateway() -> RunManager | V10Gateway:
        selected = app.state.run_manager
        if selected is None and local_control_backend is not None:
            selected = local_control_backend.gateway
        if selected is None:
            raise StorageError("service is not ready")
        return cast(RunManager | V10Gateway, selected)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(
        request: Request, exc: StarletteHTTPException,
    ) -> JSONResponse:
        del request
        code = (
            exc.code if isinstance(exc, ApiHTTPException)
            else _default_error_code(exc.status_code)
        )
        detail = jsonable_encoder(exc.detail)
        if not isinstance(detail, (str, list)):
            detail = str(detail)
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": detail, "code": code},
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(
        request: Request, exc: RequestValidationError,
    ) -> JSONResponse:
        del request
        issues = [
            {
                "loc": [part if isinstance(part, (str, int)) else str(part)
                        for part in error.get("loc", ())],
                "message": str(error.get("msg", "invalid value")),
                "type": str(error.get("type", "validation_error")),
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"detail": issues, "code": "request_validation_error"},
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        del request
        # Do not include exception messages or trace locals that might contain credentials.
        logging.getLogger("marketworld.api").error(
            "Unhandled API error (%s)", type(exc).__name__,
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal service error", "code": "internal_error"},
        )

    @app.exception_handler(ControlConflict)
    async def control_conflict(request: Request, exc: ControlConflict) -> JSONResponse:
        del request
        return JSONResponse(
            status_code=409,
            content={"detail": str(exc), "code": "run_state_conflict"},
        )

    @app.exception_handler(AdmissionFull)
    async def admission_full(request: Request, exc: AdmissionFull) -> JSONResponse:
        del request
        return JSONResponse(
            status_code=429, content={"detail": str(exc), "code": "action_queue_full"},
        )

    @app.exception_handler(StorageError)
    async def storage_unavailable(request: Request, exc: StorageError) -> JSONResponse:
        del request, exc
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
            raise ApiHTTPException(
                401, "participant_authentication_required", "Bearer authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            return gateway().authenticate(run_id, credentials.credentials)
        except AuthenticationError as exc:
            raise ApiHTTPException(
                401, "participant_authentication_failed", str(exc),
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

    async def identity_for_action(
        run_id: str,
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(bearer)
        ],
    ) -> ParticipantPrincipal | ActionIdentity:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise ApiHTTPException(
                401, "participant_authentication_required", "Bearer authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        token = credentials.credentials
        if not 1 <= len(token) <= 4096:
            raise ApiHTTPException(
                401, "participant_authentication_failed", "invalid bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        selected = gateway()
        if isinstance(selected, V10Gateway):
            return ActionIdentity(run_id, token)
        # Reference-engine test seam; production V10 authenticates in the group.
        try:
            return await run_in_threadpool(selected.authenticate, run_id, token)
        except AuthenticationError as exc:
            raise ApiHTTPException(
                401, "participant_authentication_failed", str(exc),
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

    @app.get(
        "/health", tags=["system"], response_model=HealthResponse,
        responses=_error_responses(503),
    )
    def health() -> HealthResponse:
        if local_control_backend is not None and local_control_backend.gateway is None:
            # The loopback server is ready to receive its first create request;
            # run-scoped Participant operations remain unavailable until then.
            return HealthResponse(status="ok", version=__version__)
        selected = gateway()
        if isinstance(selected, V10Gateway):
            selected.ready()
        return HealthResponse(status="ok", version=__version__)

    @app.get(
        "/api/v1/protocol", tags=["participant"], response_model=ProtocolResponse,
        responses=_error_responses(),
    )
    def protocol() -> ProtocolResponse:
        return ProtocolResponse(
            protocol_version="1.1",
            authentication="Bearer token scoped to one run",
            idempotency="Idempotency-Key header required for mutating actions",
            operations=[
                "GET /api/v1/runs/{run_id}/observation",
                "GET /api/v1/runs/{run_id}/fills",
                "POST /api/v1/runs/{run_id}/orders",
                "GET /api/v1/runs/{run_id}/orders/{order_id}",
                "POST /api/v1/runs/{run_id}/orders/{order_id}/cancel",
                "GET /api/v1/runs/{run_id}/receipts/{action_id}",
            ],
        )

    @app.get(
        "/api/v1/runs/{run_id}/observation", response_model=ParticipantObservation,
        tags=["participant"], responses=_error_responses(401, 403, 404, 503),
    )
    def observation(
        run_id: str,
        principal: Annotated[ParticipantPrincipal, Depends(principal_for_run)],
    ) -> ParticipantObservation:
        try:
            return gateway().observation(principal)
        except AuthorizationError as exc:
            raise ApiHTTPException(403, "participant_scope_denied", str(exc)) from exc
        except RunNotFoundError as exc:
            raise ApiHTTPException(404, "run_not_found", str(exc)) from exc

    @app.get(
        "/api/v1/runs/{run_id}/fills", response_model=FillPage,
        tags=["participant"], responses=_error_responses(401, 403, 404, 422, 503),
    )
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
            raise ApiHTTPException(403, "participant_scope_denied", str(exc)) from exc
        except RunNotFoundError as exc:
            raise ApiHTTPException(404, "run_not_found", str(exc)) from exc
        except FillFeedUnavailableError as exc:
            raise ApiHTTPException(503, "fill_feed_unavailable", str(exc)) from exc
        except ValueError as exc:
            raise ApiHTTPException(422, "invalid_fill_cursor", str(exc)) from exc

    @app.post(
        "/api/v1/runs/{run_id}/orders", response_model=ActionReceiptResponse,
        tags=["participant"],
        responses=_error_responses(401, 403, 404, 409, 422, 429, 503),
    )
    async def submit_order(
        run_id: str,
        body: SubmitOrderBody,
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^\S+$")
        ],
        principal: Annotated[ParticipantPrincipal | ActionIdentity, Depends(identity_for_action)],
    ) -> ActionReceiptResponse:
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
                    receipt = await asyncio.wrap_future(future)
                else:
                    receipt = await run_in_threadpool(future.result)
            else:
                assert isinstance(principal, ParticipantPrincipal)
                receipt = await run_in_threadpool(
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
            return _participant_receipt(receipt)
        except AuthenticationError as exc:
            raise ApiHTTPException(
                401, "participant_authentication_failed", str(exc),
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        except AuthorizationError as exc:
            raise ApiHTTPException(403, "participant_scope_denied", str(exc)) from exc
        except IdempotencyConflictError as exc:
            raise ApiHTTPException(409, "idempotency_conflict", str(exc)) from exc
        except RunNotFoundError as exc:
            raise ApiHTTPException(404, "run_not_found", str(exc)) from exc
        except ValueError as exc:
            raise ApiHTTPException(422, "invalid_action", _INVALID_ACTION_DETAIL) from exc

    @app.get(
        "/api/v1/runs/{run_id}/orders/{order_id}",
        response_model=OwnOrderObservation,
        tags=["participant"],
        responses=_error_responses(401, 403, 404, 503),
    )
    def own_order(
        run_id: str,
        order_id: str,
        principal: Annotated[ParticipantPrincipal, Depends(principal_for_run)],
    ) -> OwnOrderObservation:
        try:
            return gateway().own_order(principal, order_id)
        except AuthorizationError as exc:
            raise ApiHTTPException(403, "participant_scope_denied", str(exc)) from exc
        except (OpenOrderNotFoundError, RunNotFoundError) as exc:
            raise ApiHTTPException(404, "live_order_not_found", "live order not found") from exc

    @app.post(
        "/api/v1/runs/{run_id}/orders/{order_id}/cancel",
        response_model=ActionReceiptResponse,
        tags=["participant"],
        responses=_error_responses(401, 403, 404, 409, 422, 429, 503),
    )
    async def cancel_order(
        run_id: str,
        order_id: str,
        body: CancelOrderBody,
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^\S+$")
        ],
        principal: Annotated[ParticipantPrincipal | ActionIdentity, Depends(identity_for_action)],
    ) -> ActionReceiptResponse:
        try:
            selected = gateway()
            if isinstance(selected, RunManager) and isinstance(principal, ActionIdentity):
                raise StorageError("action backend changed during request")
            if isinstance(selected, V10Gateway):
                future = selected.enqueue_cancel_order(
                    principal, idempotency_key, order_id, body.expected_revision
                )
                if async_action_wait:
                    receipt = await asyncio.wrap_future(future)
                else:
                    receipt = await run_in_threadpool(future.result)
            else:
                assert isinstance(principal, ParticipantPrincipal)
                receipt = await run_in_threadpool(
                    selected.cancel_order,
                    principal, idempotency_key, order_id, body.expected_revision
                )
            return _participant_receipt(receipt)
        except AuthenticationError as exc:
            raise ApiHTTPException(
                401, "participant_authentication_failed", str(exc),
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        except AuthorizationError as exc:
            raise ApiHTTPException(403, "participant_scope_denied", str(exc)) from exc
        except IdempotencyConflictError as exc:
            raise ApiHTTPException(409, "idempotency_conflict", str(exc)) from exc
        except RunNotFoundError as exc:
            raise ApiHTTPException(404, "run_not_found", str(exc)) from exc
        except ValueError as exc:
            raise ApiHTTPException(422, "invalid_action", _INVALID_ACTION_DETAIL) from exc

    @app.get(
        "/api/v1/runs/{run_id}/receipts/{action_id}",
        response_model=ActionReceiptResponse,
        tags=["participant"],
        responses=_error_responses(401, 403, 404, 503),
    )
    def get_receipt(
        run_id: str,
        action_id: str,
        principal: Annotated[ParticipantPrincipal, Depends(principal_for_run)],
    ) -> ActionReceiptResponse:
        try:
            return _participant_receipt(gateway().receipt(principal, action_id))
        except AuthorizationError as exc:
            raise ApiHTTPException(403, "participant_scope_denied", str(exc)) from exc
        except ReceiptNotFoundError as exc:
            raise ApiHTTPException(404, "receipt_not_found", str(exc)) from exc
        except RunNotFoundError as exc:
            raise ApiHTTPException(404, "run_not_found", str(exc)) from exc


    def operator_gateway(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> V10Gateway:
        if operator_digest is None:
            raise ApiHTTPException(404, "operator_api_disabled", "Operator API is disabled")
        if credentials is None or not compare_digest(
            sha256(credentials.credentials.encode("utf-8")).digest(), operator_digest,
        ):
            raise ApiHTTPException(
                401, "operator_authentication_required", "Operator authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        selected = gateway()
        if not isinstance(selected, V10Gateway):
            raise StorageError("operator backend unavailable")
        return selected

    @app.get(
        "/api/v1/operator/run", tags=["operator"], response_model=OperatorStatusResponse,
        responses=_error_responses(401, 404, 503),
    )
    def operator_status(
        selected: Annotated[V10Gateway, Depends(operator_gateway)],
    ) -> OperatorStatusResponse:
        return OperatorStatusResponse.model_validate(selected.status())

    @app.post(
        "/api/v1/operator/advance", tags=["operator"], response_model=AdvanceResult,
        responses=_error_responses(401, 409, 422, 503),
    )
    def operator_advance(
        body: AdvanceBody,
        selected: Annotated[V10Gateway, Depends(operator_gateway)],
    ) -> AdvanceResult:
        return selected.advance(body.until_tick, body.max_events)

    @app.post(
        "/api/v1/operator/pause", tags=["operator"], response_model=OperatorStateResponse,
        responses=_error_responses(401, 404, 409, 503),
    )
    def operator_pause(
        selected: Annotated[V10Gateway, Depends(operator_gateway)],
    ) -> OperatorStateResponse:
        selected.pause()
        return OperatorStateResponse(status="paused")

    @app.post(
        "/api/v1/operator/resume", tags=["operator"], response_model=OperatorStateResponse,
        responses=_error_responses(401, 404, 409, 503),
    )
    def operator_resume(
        selected: Annotated[V10Gateway, Depends(operator_gateway)],
    ) -> OperatorStateResponse:
        selected.resume()
        return OperatorStateResponse(status="running")

    @app.get(
        "/api/v1/operator/evaluation/{participant_id}", tags=["operator"],
        response_model=EvaluationResponse, responses=_error_responses(401, 404, 409, 422, 503),
    )
    def operator_evaluation(
        participant_id: str,
        selected: Annotated[V10Gateway, Depends(operator_gateway)],
    ) -> EvaluationResponse:
        try:
            return EvaluationResponse.model_validate(selected.evaluate(participant_id))
        except ValueError as exc:
            raise ApiHTTPException(
                422, "evaluation_unavailable", str(exc),
            ) from exc

    @app.post(
        "/api/v1/operator/seal", tags=["operator"], response_model=SealResponse,
        responses=_error_responses(401, 404, 503),
    )
    def operator_seal(
        selected: Annotated[V10Gateway, Depends(operator_gateway)],
    ) -> SealResponse:
        return SealResponse.model_validate(selected.seal())

    @app.post(
        "/api/v1/operator/checkpoint", tags=["operator"],
        response_model=CheckpointResponse, responses=_error_responses(401, 404, 503),
    )
    def operator_checkpoint(
        selected: Annotated[V10Gateway, Depends(operator_gateway)],
    ) -> CheckpointResponse:
        return CheckpointResponse(checkpoint_sequence=selected.checkpoint())

    observation_path = request_observations_path
    if observation_path is None:
        configured_path = os.getenv("MARKETWORLD_REQUEST_OBSERVATIONS_PATH")
        if configured_path:
            observation_path = Path(configured_path)
    if observation_path is not None:
        if request_observations_mode == "batched":
            writer = BoundedObservationWriter(observation_path)
            app.state.request_observation_writer = writer
            app.add_middleware(RequestObservationMiddleware, path=observation_path, writer=writer)
        else:
            app.add_middleware(SynchronousRequestObservationMiddleware, path=observation_path)

    return app


app = create_app()
