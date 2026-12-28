"""Versioned bound carry participant transport. Operator-owned; no writer access."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from hashlib import sha256
from pathlib import Path
from secrets import compare_digest
from typing import Any, cast

from fastapi import FastAPI, HTTPException, Request
from fastapi.routing import APIRoute

from marketworld.evaluation.fee_settlement_trace_v2 import FeeReceiptV2
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, FEE_DENOMINATOR
from marketworld.participants.bound_fee_live_projection import (
    RESERVE_RULE,
    SOURCE,
    BoundFeeWindowCutV2,
)
from marketworld.runs.experiment import FeeExecutionBinding
from marketworld.scenarios.economic_trial import RUN_ID, EconomicDecision
from marketworld.scenarios.paced_http_full_research import DECISIONS
from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge
from marketworld.scenarios.product_research import canonical, digest, require
from marketworld.scenarios.windows import ENTRANT

VERSION = "marketworld-bound-carry-paced-http-research-v2"
TRANSPORT_VERSION = "marketworld-bound-carry-paced-transport-v2"
FEE_CUT_VERSION = "own-actual-bound-fee-cut-v2"
READINESS_VERSION = "v2"
MAX_PAGES = 64


def _hash(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _int(value: object, minimum: int = 0) -> bool:
    return type(value) is int and value >= minimum


def _detached(value: Any) -> Any:
    import json

    return json.loads(canonical(value))


def _source_identity() -> dict[str, str]:
    package = Path(__file__).resolve().parents[1]
    names = (
        "scenarios/paced_bound_fee_product.py",
        "scenarios/paced_http_product.py",
        "scenarios/paced_http_full_research.py",
        "scenarios/paced_http_research.py",
        "scenarios/paced_response_completion.py",
        "scenarios/http_decider.py",
        "participants/bound_fee_live_projection.py",
        "evaluation/fee_settlement_trace_v2.py",
        "market/fee_policy.py",
        "scenarios/product_research.py",
    )
    return {n: sha256((package / n).read_bytes()).hexdigest() for n in names}


def bound_fee_transport_identity(
    plan_commitment: str,
    fee_execution_binding: FeeExecutionBinding,
    fee_bps: int,
    reserve_rule: str,
) -> dict[str, Any]:
    require(_hash(plan_commitment), "invalid bound fee plan commitment")
    require(
        type(fee_execution_binding) is FeeExecutionBinding, "missing exact fee execution binding"
    )
    require(_int(fee_bps) and fee_bps <= FEE_DENOMINATOR, "invalid fee rate")
    require(reserve_rule == RESERVE_RULE, "unexpected committed reserve rule")
    return {
        "version": TRANSPORT_VERSION,
        "plan_commitment": plan_commitment,
        "fee_execution_binding": fee_execution_binding.record(),
        "fee_policy": ACCOUNT_CARRY_FEE_POLICY,
        "fee_bps": fee_bps,
        "fee_denominator": FEE_DENOMINATOR,
        "reserve_rule": reserve_rule,
        "aggregate_top_depth": "aggregate-top-depth-v1",
        "private_fill_paging": "same-window-private-fill-v1",
        "private_fee_cut": FEE_CUT_VERSION,
        "settlement_provenance": SOURCE,
        "cutoff_identity": "committed-head-sha-tick-revision-inclusive-request-exclusive-next-v2",
        "terminal_receipt": "terminal-receipt-v2",
        "completion_evidence": "outer-asgi-final-body-success-v1",
        "readiness_capability": READINESS_VERSION,
        "decision_protocol": "marketworld-economic-window-v1",
        "actual_decision_budget_seconds": 2,
        "source_sha256": _source_identity(),
    }


class BoundFeePacedSessionBridge(ProductPacedSessionBridge):
    """Strictly separate research profile, carrying only trusted immutable own cuts."""

    endpoint_version = VERSION

    def __init__(
        self,
        root: Path,
        model: str,
        plan_commitment: str,
        *,
        fee_execution_binding: FeeExecutionBinding,
        fee_bps: int,
        reserve_rule: str,
        expected_transport_commitment: str,
        role_sizing: dict[str, Any] | None = None,
        momentum_anchor: dict[str, Any] | None = None,
    ) -> None:
        require(model == "economic-network-accounting-v2", "bound fee requires V2")
        identity = bound_fee_transport_identity(
            plan_commitment, fee_execution_binding, fee_bps, reserve_rule
        )
        require(
            _hash(expected_transport_commitment)
            and digest(identity) == expected_transport_commitment,
            "bound fee transport does not match external commitment",
        )
        self._bound_identity = _detached(identity)
        self._fee_binding = fee_execution_binding
        self._fee_bps = fee_bps
        self._reserve_rule = reserve_rule
        self._accepted_fee_cursor = (1, 0)
        self._accepted_fee_remainder = 0
        self._accepted_fee_paid = 0
        self._accepted_fee_head = 0
        self._accepted_fee_tick = 0
        self._accepted_fee_revision = 0
        self._bound_pending: dict[str, Any] | None = None
        self._bound_terminal: dict[str, Any] | None = None
        super().__init__(
            root,
            model,
            plan_commitment,
            aggregate_top_depth=True,
            role_sizing=role_sizing,
            momentum_anchor=momentum_anchor,
            terminal_receipt_v2=True,
            private_fill_paging_v1=True,
        )
        self.transport_identity = _detached(identity)
        self.transport_commitment = expected_transport_commitment

    def _app(self) -> FastAPI:
        app = super()._app()
        contract_routes = [
            r for r in app.router.routes if isinstance(r, APIRoute) and r.path == "/contract"
        ]
        ready_routes = [
            r for r in app.router.routes if isinstance(r, APIRoute) and r.path == "/ready"
        ]
        require(len(contract_routes) == len(ready_routes) == 1, "unexpected parent route surface")
        original_contract = contract_routes[0].endpoint
        ready_route = ready_routes[0]
        original_ready = ready_route.endpoint
        dependencies = ready_route.dependencies
        app.router.routes.remove(contract_routes[0])
        app.router.routes.remove(ready_route)

        @app.get("/contract")
        def bound_contract() -> dict[str, Any]:
            require(
                digest(self._bound_identity) == self.transport_commitment,
                "bound transport identity changed",
            )
            old = original_contract()
            return {
                **old,
                "version": VERSION,
                "mode": "bound-carry-paced-accelerated-research",
                "transport_identity": self._bound_identity,
                "transport_commitment": self.transport_commitment,
                "fee_execution": {
                    "binding": self._fee_binding.record(),
                    "fee_policy": ACCOUNT_CARRY_FEE_POLICY,
                    "fee_bps": self._fee_bps,
                    "fee_denominator": FEE_DENOMINATOR,
                    "reserve_rule": self._reserve_rule,
                    "settlement": SOURCE,
                    "settlement_note": "actual own durable settlement; no estimated fee",
                    "private_window": (
                        "execution_fee_state and exact fee fields in execution_updates/fills"
                    ),
                    "private_terminal": "execution_fee_state and exact final_unseen_fills",
                    "private_fill_cut_version": FEE_CUT_VERSION,
                },
                "entrant": {
                    **old["entrant"],
                    "ready": (
                        "POST /ready with X-MarketWorld-Bound-Fee:v2, "
                        "X-MarketWorld-Transport-Commitment:<approved digest>, "
                        "X-MarketWorld-Terminal-Ack:v1"
                    ),
                },
            }

        @app.post("/ready", dependencies=dependencies)
        def bound_ready(request: Request) -> dict[str, str]:
            if request.headers.get("X-MarketWorld-Bound-Fee") != READINESS_VERSION:
                raise HTTPException(400, "explicit bound fee v2 readiness capability required")
            commitment = request.headers.get("X-MarketWorld-Transport-Commitment", "")
            if not commitment.isascii() or not compare_digest(
                commitment, self.transport_commitment or ""
            ):
                raise HTTPException(409, "bound fee transport commitment mismatch")
            if request.headers.get("X-MarketWorld-Terminal-Ack") != "v1":
                raise HTTPException(400, "terminal receipt acknowledgement capability required")
            return {
                **original_ready(request),
                "bound_fee": READINESS_VERSION,
                "transport_commitment": self.transport_commitment or "",
            }

        return app

    def freeze_fill_pages(
        self, number: int, revision: int, head: int, pages: list[dict[str, Any]]
    ) -> dict[str, Any]:
        raise ValueError("legacy private fills forbidden on bound fee transport")

    def _project_cuts(
        self, cuts: Sequence[BoundFeeWindowCutV2]
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        require(
            digest(self._bound_identity) == self.transport_commitment
            and self.transport_identity == self._bound_identity,
            "bound transport identity changed",
        )
        require(1 <= len(cuts) <= MAX_PAGES, "invalid bound fee page count")
        first = cuts[0]
        require(type(first) is BoundFeeWindowCutV2, "actual typed bound fee cut required")
        require(
            first.head_sequence > self._accepted_fee_head
            and first.current_tick > self._accepted_fee_tick
            and first.market_revision >= self._accepted_fee_revision,
            "stale committed fee cutoff",
        )
        require(
            _hash(first.head_sha256)
            and _hash(first.cut_identity_sha256)
            and _int(first.current_tick, 1)
            and _int(first.market_revision)
            and _int(first.head_sequence, 1),
            "invalid fee cutoff",
        )
        cursor = self._accepted_fee_cursor
        paid = self._accepted_fee_paid
        remainder = self._accepted_fee_remainder
        pages = []
        cut_hashes = []
        previous_receipt = None
        for i, cut in enumerate(cuts):
            require(
                type(cut) is BoundFeeWindowCutV2 and cut.verify() is True,
                "actual typed bound fee cut or source digest differs",
            )
            require(
                cut.run_id == RUN_ID
                and cut.participant_id == ENTRANT
                and cut.fee_execution_binding == self._fee_binding
                and cut.fee_policy == ACCOUNT_CARRY_FEE_POLICY
                and cut.fee_bps == self._fee_bps
                and cut.fee_denominator == FEE_DENOMINATOR
                and cut.reserve_rule == self._reserve_rule
                and cut.settlement_provenance == SOURCE,
                "fee cut authority or participant scope differs",
            )
            require(
                (cut.current_tick, cut.market_revision, cut.head_sequence, cut.head_sha256)
                == (
                    first.current_tick,
                    first.market_revision,
                    first.head_sequence,
                    first.head_sha256,
                ),
                "fee cut boundary changed within same window",
            )
            require(
                (
                    cut.own_cash_minor,
                    cut.reserved_cash_minor,
                    cut.available_cash_minor,
                    cut.own_fee_remainder,
                    cut.own_cumulative_paid_fee_minor,
                )
                == (
                    first.own_cash_minor,
                    first.reserved_cash_minor,
                    first.available_cash_minor,
                    first.own_fee_remainder,
                    first.own_cumulative_paid_fee_minor,
                ),
                "fee cut own account changed within same window",
            )
            require(
                _hash(cut.cut_sha256)
                and cut.cut_identity_sha256 == first.cut_identity_sha256
                and tuple(cut.request_cursor) == cursor
                and cut.has_more is (i < len(cuts) - 1),
                "fee cut cursor or continuation differs",
            )
            next_cursor = cut.next_cursor
            require(
                len(next_cursor) == 2
                and _int(next_cursor[0], 1)
                and _int(next_cursor[1])
                and next_cursor > cursor
                and next_cursor[0] <= cut.head_sequence + 1,
                "invalid bound fee next cursor",
            )
            entries = []
            require(len(cut.receipts) <= 256, "bound fee page overflow")
            for receipt in cut.receipts:
                require(type(receipt) is FeeReceiptV2, "unexpected actual fee receipt type")
                coordinate = (receipt.sequence, receipt.trade_index)
                require(
                    _int(receipt.sequence, 1)
                    and _int(receipt.trade_index)
                    and cursor <= coordinate < next_cursor
                    and receipt.sequence <= cut.head_sequence
                    and (previous_receipt is None or previous_receipt < coordinate),
                    "bound fee receipt outside committed cursor",
                )
                require(
                    receipt.side in ("buy", "sell")
                    and _int(receipt.price_ticks, 1)
                    and _int(receipt.quantity, 1)
                    and _int(receipt.notional_minor, 1)
                    and receipt.notional_minor == receipt.price_ticks * receipt.quantity
                    and type(receipt.trade_id) is str
                    and bool(receipt.trade_id)
                    and type(receipt.instrument_id) is str
                    and bool(receipt.instrument_id)
                    and _int(receipt.executed_at)
                    and receipt.executed_at <= cut.current_tick
                    and _int(receipt.paid_fee_minor)
                    and type(receipt.passive) is bool
                    and _int(receipt.remainder_before)
                    and _int(receipt.remainder_after)
                    and receipt.remainder_before == remainder,
                    "invalid actual bound fee receipt",
                )
                expected_paid, expected_remainder = divmod(
                    remainder + receipt.notional_minor * self._fee_bps, FEE_DENOMINATOR
                )
                require(
                    receipt.paid_fee_minor == expected_paid
                    and receipt.remainder_after == expected_remainder,
                    "actual own fee receipt contradicts committed fee law",
                )
                paid += receipt.paid_fee_minor
                remainder = receipt.remainder_after
                previous_receipt = coordinate
                require(
                    type(receipt.order_id) is str and receipt.order_id.startswith("entrant:"),
                    "bound fee order identity outside entrant scope",
                )
                entries.append(
                    {
                        "sequence": receipt.sequence,
                        "trade_index": receipt.trade_index,
                        "trade_id": receipt.trade_id,
                        "instrument_id": receipt.instrument_id,
                        "order_id": receipt.order_id.removeprefix("entrant:"),
                        "side": receipt.side,
                        "price_ticks": receipt.price_ticks,
                        "quantity": receipt.quantity,
                        "executed_at": receipt.executed_at,
                        "notional_minor": receipt.notional_minor,
                        "paid_fee_minor": receipt.paid_fee_minor,
                        "remainder_before": receipt.remainder_before,
                        "remainder_after": receipt.remainder_after,
                        "passive": receipt.passive,
                    }
                )
            pages.append(
                {
                    "fills": entries,
                    "has_more": cut.has_more,
                    "next_sequence": next_cursor[0],
                    "next_trade_index": next_cursor[1],
                }
            )
            cut_hashes.append(cut.cut_sha256)
            cursor = next_cursor
        require(
            cursor == (first.head_sequence + 1, 0),
            "bound fee page chain does not cover committed head",
        )
        require(
            all(
                _int(v)
                for v in (
                    first.own_cash_minor,
                    first.reserved_cash_minor,
                    first.available_cash_minor,
                    first.own_fee_remainder,
                    first.own_cumulative_paid_fee_minor,
                )
            )
            and first.own_cash_minor == first.reserved_cash_minor + first.available_cash_minor
            and first.own_fee_remainder == remainder
            and first.own_cumulative_paid_fee_minor == paid,
            "actual own account or cumulative fee reconciliation differs",
        )
        body = {
            "version": FEE_CUT_VERSION,
            "plan_commitment": self.plan_commitment,
            "transport_commitment": self.transport_commitment,
            "fee_execution_binding": self._fee_binding.record(),
            "fee_policy": ACCOUNT_CARRY_FEE_POLICY,
            "fee_bps": self._fee_bps,
            "fee_denominator": FEE_DENOMINATOR,
            "reserve_rule": self._reserve_rule,
            "settlement_provenance": SOURCE,
            "current_tick": first.current_tick,
            "market_revision": first.market_revision,
            "committed_head": first.head_sequence,
            "committed_head_sha256": first.head_sha256,
            "request_cursor": list(self._accepted_fee_cursor),
            "next_cursor": list(cursor),
            "own_cash_minor": first.own_cash_minor,
            "reserved_cash_minor": first.reserved_cash_minor,
            "available_cash_minor": first.available_cash_minor,
            "own_fee_remainder": remainder,
            "own_cumulative_paid_fee_minor": paid,
            "source_cut_identity_sha256": first.cut_identity_sha256,
            "source_cut_sha256": cut_hashes,
            "pages_sha256": digest(pages),
        }
        return _detached(pages), _detached({**body, "fee_state_sha256": digest(body)})

    def freeze_bound_fee_pages(
        self, number: int, cuts: Sequence[BoundFeeWindowCutV2]
    ) -> dict[str, Any]:
        with self._lock:
            require(
                self._bound_pending is None and self._bound_terminal is None,
                "bound fee snapshot already staged",
            )
            pages, fee_state = self._project_cuts(cuts)
            require(
                1 <= number <= DECISIONS
                and len(self.market_feed) == 1 + 4 * (number - 1)
                and fee_state["current_tick"] == self.market_feed[-1]["logical_tick"]
                and fee_state["market_revision"] == self.market_feed[-1]["market_revision"],
                "bound fee cut differs from published decision coordinate",
            )
            identity = super().freeze_fill_pages(
                number, fee_state["market_revision"], fee_state["committed_head"], pages
            )
            assert self._fill_snapshot is not None
            self._fill_snapshot["fee_state_sha256"] = fee_state["fee_state_sha256"]
            self._fill_snapshot["committed_head_sha256"] = fee_state["committed_head_sha256"]
            identity = dict(self._fill_snapshot)
            pending = {
                "execution_updates": {**pages[0], "snapshot": identity},
                "execution_fee_state": fee_state,
                "transport_commitment": self.transport_commitment,
            }
            self._bound_pending = _detached(pending)
            return cast(dict[str, Any], _detached(pending))

    @staticmethod
    def _assert_account(account: dict[str, Any], fee_state: dict[str, Any]) -> None:
        require(
            account["cash_minor"] == fee_state["own_cash_minor"]
            and account["reserved_cash_minor"] == fee_state["reserved_cash_minor"]
            and account["available_cash_minor"] == fee_state["available_cash_minor"],
            "observation and authoritative own fee account differ",
        )

    def decide_with_timeout(self, request: dict[str, Any], timeout_seconds: float) -> str:
        with self._lock:
            require(self._bound_pending is not None, "missing actual bound fee snapshot")
            pending = self._bound_pending
            assert pending is not None
            fee_state = pending["execution_fee_state"]
            require(
                request["plan_commitment"] == self.plan_commitment
                and request["transport_commitment"] == self.transport_commitment
                and request["tick"] == fee_state["current_tick"]
                and request["observation"]["market_revision"] == fee_state["market_revision"]
                and canonical(request["execution_updates"])
                == canonical(pending["execution_updates"])
                and canonical(request["execution_fee_state"]) == canonical(fee_state),
                "bound fee observation differs from frozen actual own cut",
            )
            self._assert_account(request["observation"]["account"], fee_state)
        return super().decide_with_timeout(request, timeout_seconds)

    def _validate_new_submit_ids(self, decision: EconomicDecision) -> tuple[str, ...]:
        if self._bound_pending is None:
            raise HTTPException(409, "bound fee admission without pending cut")
        return super()._validate_new_submit_ids(decision)

    def _record_new_submit_ids(self, ids: tuple[str, ...]) -> None:
        require(self._bound_pending is not None, "bound fee acceptance without staged cut")
        assert self._bound_pending is not None
        state = self._bound_pending["execution_fee_state"]
        super()._record_new_submit_ids(ids)
        self._accepted_fee_cursor = (state["next_cursor"][0], state["next_cursor"][1])
        self._accepted_fee_paid = state["own_cumulative_paid_fee_minor"]
        self._accepted_fee_remainder = state["own_fee_remainder"]
        self._accepted_fee_head = state["committed_head"]
        self._accepted_fee_tick = state["current_tick"]
        self._accepted_fee_revision = state["market_revision"]
        self._bound_pending = None

    def prepare_bound_terminal(self, cuts: Sequence[BoundFeeWindowCutV2]) -> dict[str, Any]:
        with self._lock:
            require(
                self._bound_pending is None
                and self._bound_terminal is None
                and self._round == DECISIONS
                and self._pending is None,
                "terminal bound fee cut requires completed decisions",
            )
            pages, state = self._project_cuts(cuts)
            require(
                state["current_tick"] == 841, "bound fee terminal cut is not final logical tick"
            )
            self._bound_terminal = _detached(
                {
                    "execution_fee_state": state,
                    "final_unseen_fills": [r for page in pages for r in page["fills"]],
                    "final_fill_cursor": state["next_cursor"],
                    "final_fee_page_boundaries": [
                        {
                            "fill_count": len(page["fills"]),
                            "has_more": page["has_more"],
                            "next_sequence": page["next_sequence"],
                            "next_trade_index": page["next_trade_index"],
                        }
                        for page in pages
                    ],
                }
            )
            return cast(dict[str, Any], _detached(self._bound_terminal))

    def terminal_transport_fields(self) -> dict[str, Any]:
        require(self._bound_terminal is not None, "terminal bound fee cut not prepared")
        return {**super().terminal_transport_fields(), **_detached(self._bound_terminal)}

    def finish(
        self, completed_rounds: int, *, check_ack_budget: Callable[[float], None] | None = None
    ) -> bool:
        with self._lock:
            require(
                self._bound_terminal is not None and self.terminal_view is not None,
                "terminal replay missing actual bound fee evidence",
            )
            assert self._bound_terminal is not None and self.terminal_view is not None
            require(
                all(
                    canonical(self.terminal_view.get(k)) == canonical(v)
                    for k, v in self._bound_terminal.items()
                ),
                "terminal fee cut differs",
            )
            require(
                self.terminal_view["transport_commitment"] == self.transport_commitment
                and self.terminal_view["actual_final_tick"]
                == self._bound_terminal["execution_fee_state"]["current_tick"],
                "terminal bound fee commitment/cutoff differs",
            )
            self._assert_account(
                self.terminal_view["actual_account"], self._bound_terminal["execution_fee_state"]
            )
        return super().finish(completed_rounds, check_ack_budget=check_ack_budget)
