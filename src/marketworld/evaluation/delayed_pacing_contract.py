"""Verify a delayed-intent 720/180 paced product receipt, separate from simulator.

The caller must authenticate host-monotonic journal and independently replay
actual exchange/tape, including each snapshot and action payload. This module
checks timing/coordinate consistency, not clock authenticity or isolation.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Final

VERSION: Final = "marketworld-delayed-paced-exam-v1"
NS: Final = 1_000_000_000
MARKET_NS: Final = 5 * NS
DECISION_NS: Final = 20 * NS
REPLY_NS: Final = 12 * NS
APPLY_NS: Final = 18 * NS
RESERVE_NS: Final = 2 * NS
MARGIN_NS: Final = 200_000_000
LAG_NS: Final = 50_000_000
ACK_NS: Final = 5 * NS
HISTORY_TICKS: Final = 120
MARKET_WINDOWS: Final = 720
DECISIONS: Final = 180
FORMAL_NS: Final = 3600 * NS


def _uint(value: int) -> None:
    if type(value) is not int or value < 0:
        raise ValueError("nonnegative integer required")


def _sha(value: str) -> None:
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("invalid sha256")


def _hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class MarketCoordinate:
    market_window: int
    day: int
    subwindow: int
    tick: int
    start_ns: int


def market_coordinate(window: int) -> MarketCoordinate:
    if type(window) is not int or not 1 <= window <= MARKET_WINDOWS:
        raise ValueError("invalid market window")
    return MarketCoordinate(
        window,
        (window - 1) // 24,
        (window - 1) % 24,
        HISTORY_TICKS + window,
        (window - 1) * MARKET_NS,
    )


@dataclass(frozen=True, slots=True)
class DecisionCoordinate:
    round: int
    day: int
    slot: int
    origin: MarketCoordinate
    apply: MarketCoordinate
    apply_ns: int
    end_ns: int


def decision_coordinate(round_: int) -> DecisionCoordinate:
    if type(round_) is not int or not 1 <= round_ <= DECISIONS:
        raise ValueError("invalid decision round")
    return DecisionCoordinate(
        round_,
        (round_ - 1) // 6,
        (round_ - 1) % 6,
        market_coordinate(1 + 4 * (round_ - 1)),
        market_coordinate(4 * round_),
        (round_ - 1) * DECISION_NS + APPLY_NS,
        round_ * DECISION_NS,
    )


def completed_day_tick(day: int) -> int:
    """0-based calendar: day5 end has 144 formal ticks, logical tick264."""
    if type(day) is not int or not 0 <= day < 30:
        raise ValueError("invalid completed day")
    return HISTORY_TICKS + (day + 1) * 24


@dataclass(frozen=True, slots=True)
class MarketWindowReceipt:
    window: int
    tick: int
    started_ns: int
    background_completed_ns: int
    completed_ns: int
    post_background_revision: int
    final_revision: int
    snapshot_sha256: str
    durable_entrant_action_count: int


@dataclass(frozen=True, slots=True)
class IntentReceipt:
    round: int
    origin_window: int
    origin_tick: int
    origin_revision: int
    snapshot_sha256: str
    ticket_sha256: str
    published_ns: int
    deadline_ns: int
    received_ns: int
    apply_window: int
    apply_tick: int
    apply_started_ns: int
    apply_completed_ns: int
    apply_revision: int
    final_revision: int
    intent_sha256: str
    applied_intent_sha256: str
    action_count: int
    execution_receipts_count: int
    durable_actor_action_count: int
    # All entrant read events must be separately derived from the trusted
    # ingress/access journal; not merely claimed by the participant.
    delivered_snapshot_sha256s: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TerminalReceipt:
    formal_completed_ns: int
    terminal_delivered_ns: int
    ack_received_ns: int
    completed_market_windows: int
    completed_decision_rounds: int
    formal_close_tick: int
    terminal_tick: int
    final_revision: int
    terminal_sha256: str
    acknowledged_terminal_sha256: str


def ticket_sha256(
    edition_sha256: str,
    world_entrant_scope: str,
    round_: int,
    revision: int,
    snapshot_sha256: str,
) -> str:
    _sha(edition_sha256)
    _sha(snapshot_sha256)
    _uint(revision)
    if not world_entrant_scope or len(world_entrant_scope) > 256:
        raise ValueError("invalid run-entrant scope")
    coord = decision_coordinate(round_)
    return _hash(
        {
            "version": VERSION,
            "edition_sha256": edition_sha256,
            "world_entrant_scope": world_entrant_scope,
            "round": round_,
            "origin_window": coord.origin.market_window,
            "origin_tick": coord.origin.tick,
            "origin_revision": revision,
            "snapshot_sha256": snapshot_sha256,
            "apply_window": coord.apply.market_window,
            "apply_tick": coord.apply.tick,
            "apply_ns": coord.apply_ns,
        }
    )


@dataclass(frozen=True, slots=True)
class TimingDiagnostics:
    windows: int
    decisions: int
    holds: int
    formal_elapsed_ns: int
    maximum_start_lag_ns: int
    maximum_response_latency_ns: int
    p95_response_latency_ns: int
    maximum_apply_lag_ns: int
    maximum_execution_duration_ns: int


def verify_pacing(
    *,
    edition_sha256: str,
    world_entrant_scope: str,
    windows: Sequence[MarketWindowReceipt],
    intents: Sequence[IntentReceipt],
    terminal: TerminalReceipt,
) -> TimingDiagnostics:
    """Full-only verifier, not a partial trial or 180 synchronous windows."""
    if len(windows) != MARKET_WINDOWS or len(intents) != DECISIONS:
        raise ValueError("incomplete 720/180 coverage")
    _sha(edition_sha256)
    max_lag = 0
    previous_revision = 0
    previous_completed = 0
    for w, row in enumerate(windows, 1):
        c = market_coordinate(w)
        for name, value in asdict(row).items():
            if name != "snapshot_sha256":
                _uint(value)
        _sha(row.snapshot_sha256)
        if row.window != w or row.tick != c.tick:
            raise ValueError("market coordinates differ")
        if (
            not c.start_ns <= row.started_ns <= c.start_ns + LAG_NS
            or not row.started_ns
            <= row.background_completed_ns
            <= row.completed_ns
            <= c.start_ns + MARKET_NS
            or row.started_ns < previous_completed
        ):
            raise ValueError("market clock overrun or nonsequential start")
        if not previous_revision <= row.post_background_revision <= row.final_revision:
            raise ValueError("market revision reversed")
        if w % 4 and row.durable_entrant_action_count != 0:
            raise ValueError("entrant action before fixed apply window")
        previous_revision, previous_completed = row.final_revision, row.completed_ns
        max_lag = max(max_lag, row.started_ns - c.start_ns)

    response_latencies = []
    max_apply_lag = max_execution = holds = 0
    for n, intent in enumerate(intents, 1):
        coord = decision_coordinate(n)
        for name, value in asdict(intent).items():
            if name.endswith("_sha256"):
                _sha(value)
            elif name != "delivered_snapshot_sha256s":
                _uint(value)
        origin, apply = (
            windows[coord.origin.market_window - 1],
            windows[coord.apply.market_window - 1],
        )
        if (
            intent.round != n
            or intent.origin_window != coord.origin.market_window
            or intent.origin_tick != coord.origin.tick
            or intent.apply_window != coord.apply.market_window
            or intent.apply_tick != coord.apply.tick
            or intent.origin_revision != origin.post_background_revision
            or intent.apply_revision != apply.post_background_revision
            or intent.final_revision != apply.final_revision
            or intent.snapshot_sha256 != origin.snapshot_sha256
        ):
            raise ValueError("intent origin/apply coordinates disagree with actual tape")
        if intent.ticket_sha256 != ticket_sha256(
            edition_sha256,
            world_entrant_scope,
            n,
            intent.origin_revision,
            intent.snapshot_sha256,
        ):
            raise ValueError("ticket scope or snapshot mismatch")
        if (
            not origin.background_completed_ns <= intent.published_ns <= origin.completed_ns
            or intent.deadline_ns != intent.published_ns + REPLY_NS
            or not intent.published_ns <= intent.received_ns < intent.deadline_ns
            or intent.deadline_ns + MARGIN_NS > coord.apply_ns
        ):
            raise ValueError("invalid origin publication or strict response deadline")
        if (
            not coord.apply_ns <= intent.apply_started_ns <= coord.apply_ns + LAG_NS
            or not apply.background_completed_ns
            <= intent.apply_started_ns
            <= intent.apply_completed_ns
            <= apply.completed_ns
            <= coord.end_ns
            or coord.apply_ns + RESERVE_NS != coord.end_ns
        ):
            raise ValueError("fixed application slot or reserve missed")
        if intent.intent_sha256 != intent.applied_intent_sha256:
            raise ValueError("applied intent differs; no silent repricing")
        if (
            not 0 <= intent.action_count <= 16
            or intent.execution_receipts_count != intent.action_count
        ):
            raise ValueError("missing execution receipt (including stale no-op)")
        if (
            not 0 <= intent.durable_actor_action_count <= intent.action_count
            or intent.durable_actor_action_count != apply.durable_entrant_action_count
        ):
            raise ValueError("actual durable entrant actions differ")
        if not intent.delivered_snapshot_sha256s or any(
            x != intent.snapshot_sha256 for x in intent.delivered_snapshot_sha256s
        ):
            raise ValueError("entrant accessed non-origin or missing snapshot")
        holds += intent.action_count == 0
        response_latencies.append(intent.received_ns - intent.published_ns)
        max_apply_lag = max(max_apply_lag, intent.apply_started_ns - coord.apply_ns)
        max_execution = max(max_execution, intent.apply_completed_ns - intent.apply_started_ns)

    for name, value in asdict(terminal).items():
        if name.endswith("_sha256"):
            _sha(value)
        else:
            _uint(value)
    if (
        not FORMAL_NS <= terminal.formal_completed_ns <= FORMAL_NS + LAG_NS
        or not windows[-1].completed_ns
        <= terminal.formal_completed_ns
        <= terminal.terminal_delivered_ns
        <= terminal.ack_received_ns
        < terminal.terminal_delivered_ns + ACK_NS
        or terminal.completed_market_windows != MARKET_WINDOWS
        or terminal.completed_decision_rounds != DECISIONS
        or terminal.formal_close_tick != HISTORY_TICKS + MARKET_WINDOWS
        or terminal.terminal_tick
        not in (terminal.formal_close_tick, terminal.formal_close_tick + 1)
        or terminal.final_revision != windows[-1].final_revision
        or terminal.terminal_sha256 != terminal.acknowledged_terminal_sha256
    ):
        raise ValueError("formal close, terminal scope or ACK differs")
    latency = sorted(response_latencies)
    return TimingDiagnostics(
        MARKET_WINDOWS,
        DECISIONS,
        holds,
        terminal.formal_completed_ns,
        max_lag,
        max(latency),
        latency[(95 * len(latency) + 99) // 100 - 1],
        max_apply_lag,
        max_execution,
    )
