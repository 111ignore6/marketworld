"""Opt-in research report, not an official score or an admission/ranking API.

Use only a replay-authenticated completed run. The caller is responsible for
authenticating a supplied trade tape and published reference against that run.
Absent tape/reference is represented as unknown; we never invent provenance.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from math import isfinite
from typing import Any

from marketworld.evaluation.audit import audit_metrics
from marketworld.evaluation.liquidation import evaluate_terminal_liquidation
from marketworld.evaluation.metrics import EvaluationInputError, evaluate_equity_curve
from marketworld.market.models import Trade
from marketworld.runs.experiment import ExperimentRun, RunStatus
from marketworld.runs.state_stream import stream_state_fingerprint

SCHEMA = "marketworld-research-scoring-audit-v1"


@dataclass(frozen=True)
class PublishedReference:
    price_ticks: int
    available_at_tick: int


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    try:
        result = numerator / denominator
    except OverflowError:
        return None
    return result if isfinite(result) else None


def _return(equity: int | None, initial: int) -> float | None:
    return None if equity is None else _ratio(equity - initial, initial)


def research_score(
    run: ExperimentRun,
    participant_id: str,
    *,
    formal_start_tick: int,
    formal_periods: int = 180,
    authenticated_ordered_tape: Iterable[Trade] | None = None,
    tape_provenance: str | None = None,
    published_reference: Mapping[str, PublishedReference] | None = None,
    reference_provenance: str | None = None,
    low_depth_threshold_bps: int = 5000,
    small_print_to_inventory_threshold_bps: int = 100,
) -> dict[str, Any]:
    """Report exact one-market-tick-per-decision formal cadence only.

    A replay verifier must authenticate the run and, optionally, complete tape.
    For a paced market (e.g. 720 market windows and 180 decision windows) a
    different explicit schedule is required; this function fails closed.
    This is a read-only diagnostic. It cannot return a winner, rank, or composite.
    """
    if (
        type(formal_start_tick) is not int
        or formal_start_tick < 0
        or type(formal_periods) is not int
        or formal_periods < 1
        or run.status is not RunStatus.COMPLETED
        or run.config.equity_sample_interval_ticks != 1
    ):
        raise ValueError("completed one-tick-sampled formal run required")
    for threshold in (low_depth_threshold_bps, small_print_to_inventory_threshold_bps):
        if type(threshold) is not int or not 0 <= threshold <= 10000:
            raise ValueError("diagnostic threshold not in [0,10000]")
    terminal = formal_start_tick + formal_periods + 1
    if run.config.duration_ticks != terminal:
        raise ValueError("formal cadence and terminal settlement tick differ")
    samples = [s for s in run.equity_samples(participant_id) if s.point.tick >= formal_start_tick]
    if [s.point.tick for s in samples] != list(range(formal_start_tick, terminal + 1)):
        raise ValueError("formal equity grid incomplete or duplicated")
    if (
        samples[-1].point.equity_minor != samples[-2].point.equity_minor
        or samples[-1].market_revision != samples[-2].market_revision
        or samples[-1].market_revision != run.market_revision
    ):
        raise ValueError("terminal settlement is not an identical duplicate")
    points = [s.point for s in samples[:-1]]
    initial = points[0].equity_minor
    marked = None
    evaluation_error = None
    try:
        score = evaluate_equity_curve(points)
        audit_metrics(points, score)
        marked = asdict(score)
    except EvaluationInputError as exc:
        evaluation_error = str(exc)
    fingerprint = stream_state_fingerprint(run)
    liquidation = evaluate_terminal_liquidation(run, participant_id)
    if (
        liquidation.initial_marked_equity_minor != initial
        or liquidation.terminal_marked_equity_minor != points[-1].equity_minor
        or liquidation.market_revision != samples[-1].market_revision
    ):
        raise ValueError("formal curve disagrees with liquidation evidence")

    if (authenticated_ordered_tape is None) != (tape_provenance is None):
        raise ValueError("complete tape and its external provenance must accompany each other")
    if (published_reference is None) != (reference_provenance is None):
        raise ValueError(
            "published reference and its external provenance must accompany each other"
        )
    if tape_provenance == "" or reference_provenance == "":
        raise ValueError("empty provenance")
    latest: dict[str, Trade] = {}
    latest_third_party: dict[str, Trade] = {}
    if authenticated_ordered_tape is not None:
        last_tick = -1
        for trade in authenticated_ordered_tape:
            if (
                trade.executed_at < last_tick
                or trade.executed_at > terminal
                or trade.price_ticks <= 0
                or trade.quantity <= 0
                or trade.buyer_id == trade.seller_id
            ):
                raise ValueError("invalid ordering or trade evidence")
            last_tick = trade.executed_at
            latest[trade.instrument_id] = trade
            if participant_id not in (trade.buyer_id, trade.seller_id):
                latest_third_party[trade.instrument_id] = trade

    provenance_rows = []
    for row in liquidation.positions:
        symbol = row.instrument_id
        last_trade = latest.get(symbol)
        independent_trade = latest_third_party.get(symbol)
        if authenticated_ordered_tape is not None:
            if (
                row.mark_source == "last_trade"
                and (
                    last_trade is None
                    or last_trade.executed_at != row.mark_tick
                    or last_trade.price_ticks != row.mark_price_ticks
                )
            ) or (row.mark_source != "last_trade" and last_trade is not None):
                raise ValueError("terminal mark disagrees with supplied complete tape")
        ref = (published_reference or {}).get(symbol)
        if ref is not None and (
            type(ref.price_ticks) is not int
            or ref.price_ticks <= 0
            or type(ref.available_at_tick) is not int
            or not 0 <= ref.available_at_tick <= terminal - 1
        ):
            raise ValueError("reference invalid or unavailable at formal close")
        involvement = (
            None
            if last_trade is None
            else participant_id in (last_trade.buyer_id, last_trade.seller_id)
        )
        flags = []
        if row.executable_quantity * 10000 < row.held_quantity * low_depth_threshold_bps:
            flags.append("low_executable_depth")
        if row.trading_halted:
            flags.append("halted")
        if last_trade is not None:
            if involvement:
                flags.append("entrant_involved_last_trade_not_proof_of_manipulation")
            if (
                last_trade.quantity * 10000
                <= row.held_quantity * small_print_to_inventory_threshold_bps
            ):
                flags.append("last_print_small_relative_to_inventory")
        if row.mark_source != "last_trade":
            flags.append("not_trade_mark")
        if authenticated_ordered_tape is None:
            flags.append("trade_provenance_unknown")
        provenance_rows.append(
            {
                **asdict(row),
                "last_mark_age_ticks_at_formal_close": None
                if row.mark_tick is None
                else terminal - 1 - row.mark_tick,
                "last_trade_id": None if last_trade is None else last_trade.trade_id,
                "last_trade_quantity": None if last_trade is None else last_trade.quantity,
                "entrant_involved_last_trade": involvement,
                "latest_third_party_trade_id": None
                if independent_trade is None
                else independent_trade.trade_id,
                "latest_third_party_trade_tick": None
                if independent_trade is None
                else independent_trade.executed_at,
                "latest_third_party_price_ticks": None
                if independent_trade is None
                else independent_trade.price_ticks,
                "mark_minus_third_party_ratio": None
                if independent_trade is None or row.mark_price_ticks is None
                else _ratio(
                    row.mark_price_ticks - independent_trade.price_ticks,
                    independent_trade.price_ticks,
                ),
                "published_reference": None if ref is None else asdict(ref),
                "mark_minus_reference_ratio": None
                if ref is None or row.mark_price_ticks is None
                else _ratio(row.mark_price_ticks - ref.price_ticks, ref.price_ticks),
                "diagnostic_flags": flags,
            }
        )
    if stream_state_fingerprint(run) != fingerprint:
        raise ValueError("research evaluation changed run state")

    # Executable partial sales and marked residual are different evidence. This
    # is not an interval: bids may move; marks may be above or below later sales.
    cash = liquidation.partial_liquidation_cash_minor
    residual = liquidation.residual_marked_value_minor
    sensitivity = None if residual is None else cash + residual
    return {
        "schema": SCHEMA,
        "scope": "read-only direct research; no ranking, admission, or replacement of stable score",
        "ranking_eligible": False,
        "provenance": {
            "run_id": run.config.run_id,
            "state_fingerprint": fingerprint,
            "market_revision": liquidation.market_revision,
            "tape_provenance": tape_provenance,
            "reference_provenance": reference_provenance,
            "tape_external_authentication_required": True,
        },
        "formal_cadence": {
            "start_tick": formal_start_tick,
            "formal_close_tick": terminal - 1,
            "formal_periods": formal_periods,
            "terminal_duplicate_tick": terminal,
            "terminal_duplicate_verified_same_equity_and_revision": True,
        },
        "marked_curve_diagnostic": marked,
        "marked_curve_error": evaluation_error,
        "terminal_execution": {
            "policy": liquidation.policy_version,
            "settled_cash_minor_actual": liquidation.settled_cash_minor,
            "counterfactual_partial_sales_cash_minor": cash,
            "net_counterfactual_sales_minor": liquidation.gross_proceeds_minor
            - liquidation.fees_minor,
            "partial_cash_only_sensitivity_return": _return(cash, initial),
            "residual_marked_value_minor_not_cash": residual,
            "partial_cash_plus_residual_mark_sensitivity_minor_not_bound": sensitivity,
            "partial_cash_plus_residual_mark_sensitivity_return_not_bound": _return(
                sensitivity, initial
            ),
            "fully_executable": liquidation.fully_executable,
            "full_liquidation_equity_minor": liquidation.full_liquidation_equity_minor,
            "full_liquidation_return": liquidation.full_liquidation_return,
            "marked_inventory_executable_fraction": (
                liquidation.marked_inventory_executable_fraction
            ),
            "book_mark_return_not_executable": liquidation.terminal_marked_return,
            "sensitivity_warning": (
                "No valuation interval or guaranteed liquidation proceeds. Cancel own orders "
                "and sell at current third-party depth only; remaining inventory is not sold. "
                "Different participant counterfactuals are not simultaneous."
            ),
            "positions": provenance_rows,
        },
        "diagnostic_thresholds": {
            "low_depth_threshold_bps": low_depth_threshold_bps,
            "small_print_to_inventory_threshold_bps": small_print_to_inventory_threshold_bps,
            "not_calibrated_acceptance_gates": True,
        },
    }
