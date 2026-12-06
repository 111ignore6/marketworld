"""Stable OpenAPI response contracts for the single-run HTTP service."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from marketworld.evaluation.metrics import EvaluationResult
from marketworld.market.models import Side
from marketworld.runs.experiment import RunStatus

ErrorCode = Literal[
    "participant_authentication_required",
    "participant_authentication_failed",
    "participant_scope_denied",
    "run_not_found",
    "fill_feed_unavailable",
    "invalid_fill_cursor",
    "idempotency_conflict",
    "live_order_not_found",
    "receipt_not_found",
    "invalid_action",
    "operator_api_disabled",
    "operator_authentication_required",
    "run_state_conflict",
    "evaluation_unavailable",
    "action_queue_full",
    "run_storage_unavailable",
    "request_validation_error",
    "internal_error",
    "bad_request",
    "authentication_required",
    "permission_denied",
    "resource_not_found",
    "request_conflict",
    "invalid_request",
    "service_unavailable",
    "http_error",
]


class ApiValidationIssue(BaseModel):
    """Safe, machine-readable description of one request validation failure."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    loc: list[str | int]
    message: str
    type: str


class ApiError(BaseModel):
    """Common error envelope returned by every documented HTTP error."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detail: str | list[ApiValidationIssue]
    code: ErrorCode


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ok"]
    version: str


class ProtocolResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    protocol_version: Literal["1.1"]
    authentication: str
    idempotency: str
    operations: list[str]


class ParticipantTradeView(BaseModel):
    """One fill projected into the authenticated participant's own perspective."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    trade_id: str
    instrument_id: str
    side: Side
    order_id: str
    price_ticks: int
    quantity: int
    executed_at: int


class ActionReceiptResponse(BaseModel):
    """Participant-safe HTTP projection of a durable internal action receipt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str
    run_id: str
    participant_id: str
    action_type: str
    accepted: bool
    accepted_tick: int
    market_revision: int
    trades: list[ParticipantTradeView]
    cancelled_order_id: str | None
    remaining_quantity: int | None
    released_cash_minor: int | None
    error_code: str | None
    error_message: str | None


class CheckpointStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool
    interval_events: int | None
    last_checkpoint_sequence: int | None
    timeline_head_sequence: int | None
    events_since_checkpoint: int
    due: bool
    trigger_boundary: str | None
    last_error: str | None


class AdmissionStatsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    groups: int
    group_attempts: int
    group_commits: int
    groups_by_size: dict[str, int]
    actions: int
    largest_group: int
    queue_depth: int
    queue_rejections: int
    queue_wait_ns: int
    worker_execution_ns: int


class OperatorStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    status: RunStatus
    current_tick: int
    duration_ticks: int
    market_revision: int
    checkpoint: CheckpointStatusResponse
    admission: AdmissionStatsResponse
    writer_phase_ns: dict[str, int]


class EvaluationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    participant_id: str
    metrics: EvaluationResult


class OperatorStateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["paused", "running"]


class CheckpointResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    checkpoint_sequence: int


class SealResponse(BaseModel):
    """Optional catalog fields allow both a no-op and a newly sealed response."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    previous_prefix: int | None = None
    sealed_through: int
    head_sequence: int
    new_blocks: int
    reusable_free_page_bytes: int | None = None
    verified: bool
    omitted_chain_hashes: bool | None = None
    locator_segment_count: int | None = None
    locator_payload_bytes: int | None = None
    locator_fingerprint_bits: int | None = None
    locator_segment_bytes_written: int | None = None
    range_block_version_4_count: int | None = None
    range_block_version_5_count: int | None = None
    range_block_version_6_count: int | None = None
