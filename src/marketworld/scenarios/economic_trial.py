"""Run a causal synthetic economic world through the actual V14 Lab exchange.

New explicit experimental protocol. Existing v1.1/v2.1 worlds and committed
batches remain unchanged. Only public economic windows are given to an
entrant; the complete generated world must remain operator-owned. Fast-forward
is an engineering/decision test; opt-in paced/budgeted modes have separate timing evidence.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import statistics
import sys
import time
from collections.abc import Mapping, Sequence
from contextlib import ExitStack, closing, nullcontext
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Literal

from pydantic import Field

from marketworld.control.economic_progress import PROGRESS_ENV, EconomicProgressWriter
from marketworld.control.resources import sample_process, workspace_size
from marketworld.evaluation.audit import audit_metrics
from marketworld.evaluation.liquidation import evaluate_terminal_liquidation
from marketworld.evaluation.metrics import EvaluationInputError, evaluate_equity_curve
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import (
    ParticipantPrincipal,
    RunManager,
    experimental_checkpoint_registration_projection,
)
from marketworld.runs.checkpoint import (
    DEFAULT_CHECKPOINT_INTERVAL_EVENTS,
    EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    CheckpointSizeBudgetError,
)
from marketworld.runs.experiment import RunStatus
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios import live_physical_operator as live_operator_protocol
from marketworld.scenarios import physical_selective_fact as fact_protocol
from marketworld.scenarios.background_market import (
    BACKGROUND_ROLE_ALLOCATION_POLICIES,
    DEFAULT_BACKGROUND_ROLE_ALLOCATION,
    DEFAULT_MAKER_QUOTE_ANCHOR,
    DEFAULT_WILLINGNESS_POLICY,
    MAKER_QUOTE_ANCHOR_POLICIES,
    WILLINGNESS_POLICIES,
    BackgroundRoleAllocationPolicy,
    LiquidityProfile,
    MakerPolicy,
    MakerQuoteAnchorPolicy,
    WillingnessPolicy,
    build_roster,
    execute_background_window,
)
from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.continuous_history import (
    HISTORY_MODE,
    HISTORY_TICKS,
    execute_continuous_history,
    verify_continuous_history,
)
from marketworld.scenarios.economic_storage import storage_profile
from marketworld.scenarios.economic_world import (
    EconomicWorld,
    PublicSentiment,
    WorldConfig,
    generate_world,
)
from marketworld.scenarios.financial_statements import (
    STATEMENT_VERSION,
    FinancialStatementProjector,
    statement_release_bytes,
)
from marketworld.scenarios.http_decider import (
    HTTPDecisionBridge,
    HTTPReadyTimeout,
    HTTPTerminalAckTimeout,
)
from marketworld.scenarios.information_host import InformationHost
from marketworld.scenarios.intraday_audit import audit_market_tape
from marketworld.scenarios.native_paced_research_contract import NativePacedResearchPlan
from marketworld.scenarios.network_statements import (
    NETWORK_STATEMENT_VERSION,
    NetworkStatementProjector,
)
from marketworld.scenarios.network_world import WORLD_MODEL as NETWORK_MODEL
from marketworld.scenarios.network_world import (
    NetworkWorld,
    generate_network_world,
    verify_network_ledger,
    write_network_ledger,
)
from marketworld.scenarios.paced_research_contract import PacedResearchPlan
from marketworld.scenarios.pacing import (
    PacingBoundaryMissed,
    PacingClockError,
    TrialTiming,
    WindowPacer,
)
from marketworld.scenarios.physical_research_world import (
    branch_physical_world,
    verify_physical_ledger,
    write_physical_ledger,
)
from marketworld.scenarios.physical_shock_contract import (
    PHYSICAL_DIRECTOR_VERSION,
    PhysicalShock,
)
from marketworld.scenarios.process_decider import DecisionTimeout, ProcessDecider
from marketworld.scenarios.public_catalog import PublicCompany
from marketworld.scenarios.research_edition_contract import ResearchEditionPlan
from marketworld.scenarios.research_service_world import RESEARCH_VERSION as SERVICE_RESEARCH_MODEL
from marketworld.scenarios.research_service_world import Severity as ServiceResearchSeverity
from marketworld.scenarios.research_service_world import (
    generate_research_service_world,
    verify_research_service_ledger,
    write_research_service_ledger,
)
from marketworld.scenarios.traded_history import HistoryMode, build_traded_history
from marketworld.scenarios.windows import (
    ENTRANT,
    MAX_ACTIONS,
    MAX_REPLY_CHARS,
    DecisionProvider,
    Submit,
    WindowAction,
    WindowModel,
    _public_receipt,
)
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.stage_profile import StageProfiler
from marketworld.storage.terminal_compaction import compact_completed_hybrid
from marketworld.storage.terminal_copy_seal_experiment import (
    build_terminal_copy_candidate,
    verify_retained_terminal_copy,
)
from marketworld.storage.v10_init import InitManifest, initialize_v10

PROTOCOL = "marketworld-economic-window-v1"
RUN_ID = "economic-trial"
MIB = 1024 * 1024
DEFAULT_TIMING = TrialTiming()
DEFAULT_WORLD_MODEL = "economic-world-v1"
SERVICE_MARKET_COMPOSITION = "service-cost-market-composition-v1"
SERVICE_MARKET_FACTORIAL = "service-cost-market-factorial-v1"
TrialWorld = EconomicWorld | NetworkWorld


@dataclass(frozen=True, slots=True)
class TrialBudget:
    """Observed resource limits; samples are not hard OS quotas."""

    wall_seconds: int = 900
    rss_bytes: int = 1024 * MIB
    workspace_bytes: int = 1024 * MIB

    def __post_init__(self) -> None:
        if (
            type(self.wall_seconds) is not int or not 1 <= self.wall_seconds <= 28_800
            or type(self.rss_bytes) is not int or not 1 <= self.rss_bytes <= 4 * 1024 * MIB
            or type(self.workspace_bytes) is not int
            or not 1 <= self.workspace_bytes <= 4 * 1024 * MIB
        ):
            raise ValueError("invalid bounded economic trial budget")


class TrialBudgetExceeded(RuntimeError):
    def __init__(self, resource: str, observed: int | float, limit: int | float):
        super().__init__(f"observed {resource} exceeded configured budget")
        self.resource = resource
        self.observed = observed
        self.limit = limit


class TerminalAckBudgetInsufficient(RuntimeError):
    """The fixed terminal acknowledgement interval cannot fit in the trial wall budget."""

    def __init__(self, remaining: float, required: float):
        super().__init__("insufficient remaining wall budget for terminal acknowledgement")
        self.remaining = remaining
        self.required = required


def _check_terminal_ack_budget(
    root: Path, started: float, budget: TrialBudget, required: float,
) -> None:
    _check_budget(root, started, budget)
    remaining = budget.wall_seconds - (time.perf_counter() - started)
    if remaining < required:
        raise TerminalAckBudgetInsufficient(remaining, required)


def _check_budget(root: Path, started: float, budget: TrialBudget) -> None:
    elapsed = time.perf_counter() - started
    if elapsed > budget.wall_seconds:
        raise TrialBudgetExceeded("wall_seconds", elapsed, budget.wall_seconds)
    measured = sample_process(os.getpid())
    if measured is None:
        raise RuntimeError("cannot observe experimental process RSS")
    if measured.rss_bytes > budget.rss_bytes:
        raise TrialBudgetExceeded("rss_bytes", measured.rss_bytes, budget.rss_bytes)
    disk = workspace_size(root)
    if disk > budget.workspace_bytes:
        raise TrialBudgetExceeded("workspace_bytes", disk, budget.workspace_bytes)


class EconomicDecision(WindowModel):
    protocol: Literal["marketworld-economic-window-v1"]
    round: Annotated[int, Field(gt=0)]
    observed_revision: Annotated[int, Field(ge=0)]
    actions: Annotated[tuple[WindowAction, ...], Field(max_length=MAX_ACTIONS)]


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _write_private(path: Path, value: object) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)


def _specs(
    world: TrialWorld, history_mode: HistoryMode = "reference",
) -> tuple[InstrumentSpec, ...]:
    # Genesis valuation is public at that session, not a trade. A continuous
    # market opens at the first historical day, not at the future day-0 mark.
    opening = world.history[0] if history_mode == HISTORY_MODE else world.trading[0]
    marks = dict(opening.reference_ticks)
    return tuple(InstrumentSpec(
        firm.symbol, firm.symbol, initial_price_ticks=marks[firm.symbol],
    ) for firm in world.firms)


def _init_manifest(
    world: TrialWorld, maker_depth_multiplier: int = 1,
    liquidity_profile: LiquidityProfile = "legacy",
    history_mode: HistoryMode = "reference",
    *,
    background_role_allocation_policy: BackgroundRoleAllocationPolicy = (
        DEFAULT_BACKGROUND_ROLE_ALLOCATION
    ),
) -> InitManifest:
    specs = _specs(world, history_mode)
    offset = HISTORY_TICKS if history_mode == HISTORY_MODE else 0
    config = world.config
    roster = build_roster(
        specs, config.background_traders, config.seed,
        maker_depth_multiplier=maker_depth_multiplier, liquidity_profile=liquidity_profile,
        listed_shares={firm.symbol: firm.shares for firm in world.firms},
        background_role_allocation_policy=background_role_allocation_policy,
    )
    return InitManifest.model_validate({
        "run_id": RUN_ID, "seed": config.seed, "duration_ticks": offset + len(world.trading) + 1,
        "fee_bps": config.fee_bps, "equity_sample_interval_ticks": 1,
        "instruments": [asdict(item) for item in specs],
        "participants": [
            *(item.participant().model_dump() for item in roster),
            {"participant_id": ENTRANT, "cash_minor": config.initial_participant_cash_minor},
        ],
    })


def _live_boundary(
    manager: RunManager, entrant: ParticipantPrincipal, manifest: InitManifest,
    completed_decisions: int, root: Path,
) -> dict[str, Any]:
    store = manager._store
    if store is None:
        raise RuntimeError("live operator requires a durable market store")
    current = manager.observation(entrant)
    return {
        "manifest_sha256": sha256(_canonical(manifest.model_dump(mode="json"))).hexdigest(),
        "completed_decisions": completed_decisions,
        "tick": current.current_tick,
        "revision": current.market_revision,
        "durable_head": store.timeline_head_sequence(RUN_ID),
        "state_sha256": stream_state_fingerprint(
            manager.get_run(RUN_ID), include_journal=True,
        ),
        "consumed_public_log_sha256": sha256((
            root / "public-window-evidence.jsonl"
        ).read_bytes()).hexdigest(),
    }


def _score(
    manager: RunManager, formal_tick_offset: int = 0,
) -> tuple[str, dict[str, Any] | None, str | None, dict[str, Any]]:
    run = manager.get_run(RUN_ID)
    if run.status is not RunStatus.COMPLETED:
        raise ValueError("economic world has not completed")
    fingerprint = stream_state_fingerprint(run)
    liquidation = asdict(evaluate_terminal_liquidation(run, ENTRANT))
    points = [sample.point for sample in run.equity_samples(ENTRANT)
              if sample.point.tick >= formal_tick_offset]
    if formal_tick_offset and (
        not points or points[0].tick != formal_tick_offset
        or points[-1].tick != run.config.duration_ticks
        or len(points) != run.config.duration_ticks - formal_tick_offset + 1
        or points[0].equity_minor != liquidation["initial_marked_equity_minor"]
    ):
        raise ValueError("continuous trial formal opening samples differ")
    try:
        metrics = (evaluate_equity_curve(points) if formal_tick_offset
                   else run.evaluate_participant(ENTRANT))
        audit_metrics(points, metrics)
        return fingerprint, asdict(metrics), None, liquidation
    except EvaluationInputError as exc:
        return fingerprint, None, str(exc), liquidation


def _audit_recovered_economic(
    store: _HybridReadStore, manager: RunManager, world: TrialWorld,
    expected: InitManifest, history_mode: HistoryMode, offset: int,
    expected_actions: Mapping[str, int] | None,
    expected_checkpoint_layout: str, verified_count_fusion: bool,
) -> tuple[str, dict[str, Any] | None, str | None, dict[str, Any]]:
    """Unchanged independent layout/genesis/count/score audit on restored state."""
    if verified_count_fusion and expected_actions is None:
        raise ValueError("verified count fusion requires expected action counts")
    run = manager.get_run(RUN_ID)
    # The ordinary matrix/control evidence must never silently admit an
    # opt-in checkpoint layout (even if its report flags were stripped).
    # The manager independently recovered and verified immutable deltas.
    if expected_checkpoint_layout not in (
        RESERVATION_HISTORY_CHECKPOINT_COMPRESSION, EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
    ) or (RUN_ID in manager._equity_prefixes) != (
        expected_checkpoint_layout == EQUITY_HISTORY_CHECKPOINT_COMPRESSION
    ):
        raise ValueError("replayed economic checkpoint layout differs")
    if (
        run.config.seed != expected.seed
        or run.config.instruments != _specs(world, history_mode)
        or run.config.fee_bps != expected.fee_bps
        or run.config.duration_ticks != expected.duration_ticks
        or run.config.equity_sample_interval_ticks != expected.equity_sample_interval_ticks
        or len(store.list_runs()) != 1
        or run._participant_ids != {item.participant_id for item in expected.participants}
    ):
        raise ValueError("replayed economic world does not match private manifest")
    by_id = {row["participant_id"]: row for row in store.participants_for_run(RUN_ID)}
    for participant in expected.participants:
        row = by_id.get(participant.participant_id)
        if (
            row is None or row["initial_cash_minor"] != participant.cash_minor
            or row["initial_positions"] != participant.positions
            or not isinstance(row["scopes"], list)
            or sorted(row["scopes"]) != sorted(participant.scopes)
        ):
            raise ValueError("economic trial opening assets differ")
    if expected_actions is not None:
        observed = {
            "background_submitted": 0, "background_accepted": 0,
            "background_cancelled": 0, "background_cancelled_accepted": 0,
            "background_rejected": 0, "background_fills_on_actions": 0,
            "entrant_actions": 0, "entrant_accepted": 0, "entrant_fills_on_actions": 0,
        }
        if verified_count_fusion:
            # These counts were admitted by the complete independent
            # chain/locator audit of this read-only snapshot. Genesis and
            # state/journal/score validation still run on the same evidence.
            by_actor = store.take_verified_action_counts(RUN_ID)
            if set(by_actor) != set(by_id):
                raise ValueError("verified action count roster differs from genesis")
            for pid, count in by_actor.items():
                if pid == ENTRANT:
                    observed["entrant_actions"] += count.submitted + count.cancelled
                    observed["entrant_accepted"] += count.accepted + count.cancelled_accepted
                    observed["entrant_fills_on_actions"] += count.fills
                else:
                    observed["background_submitted"] += count.submitted
                    observed["background_accepted"] += count.accepted
                    observed["background_cancelled"] += count.cancelled
                    observed["background_cancelled_accepted"] += count.cancelled_accepted
                    observed["background_rejected"] += (
                        count.submitted + count.cancelled
                        - count.accepted - count.cancelled_accepted
                    )
                    observed["background_fills_on_actions"] += count.fills
        else:
            for record in store.iter_timeline(RUN_ID, include_trades=True):
                event_type = record["event_type"]
                if event_type not in ("submit_order", "cancel_order"):
                    continue
                action_tick = record["tick"]
                if type(action_tick) is not int:
                    raise ValueError("invalid action evidence tick")
                if offset and action_tick <= offset:
                    # The separately audited historical action counts are not
                    # part of formal entrant performance or formal background counts.
                    if record["participant_id"] == ENTRANT:
                        raise ValueError("entrant action exists in preformal history")
                    continue
                accepted = record["accepted"] is True
                trades = record.get("trades")
                if not isinstance(trades, (tuple, list)):
                    raise ValueError("economic action is missing its trade evidence")
                if record["participant_id"] == ENTRANT:
                    observed["entrant_actions"] += 1
                    observed["entrant_accepted"] += int(accepted)
                    observed["entrant_fills_on_actions"] += len(trades)
                elif record["participant_id"] in by_id:
                    if event_type == "submit_order":
                        observed["background_submitted"] += 1
                        observed["background_accepted"] += int(accepted)
                    else:
                        observed["background_cancelled"] += 1
                        observed["background_cancelled_accepted"] += int(accepted)
                    observed["background_rejected"] += int(not accepted)
                    observed["background_fills_on_actions"] += len(trades)
                else:
                    raise ValueError("economic action participant is not in genesis")
        if any(observed[key] != expected_actions[key] for key in observed):
            raise ValueError("live action counts differ from durable replay evidence")
    return _score(manager, offset)


def _replay(
    db: Path, world: TrialWorld, maker_depth_multiplier: int = 1,
    expected_actions: Mapping[str, int] | None = None,
    liquidity_profile: LiquidityProfile = "legacy",
    *, history_mode: HistoryMode = "reference",
    expected_history: Mapping[str, Any] | None = None,
    expected_market_tape_sha256: str | None = None,
    expected_checkpoint_layout: str = RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    verified_count_fusion: bool = False,
    background_role_allocation_policy: BackgroundRoleAllocationPolicy = (
        DEFAULT_BACKGROUND_ROLE_ALLOCATION
    ),
) -> tuple[str, dict[str, Any] | None, str | None, dict[str, Any]]:
    if type(verified_count_fusion) is not bool:
        raise ValueError("invalid independent count proof option")
    if verified_count_fusion and expected_actions is None:
        raise ValueError("verified count fusion requires expected action counts")
    offset = HISTORY_TICKS if history_mode == HISTORY_MODE else 0
    if offset and expected_history is None:
        raise ValueError("continuous trial lacks committed prehistory evidence")
    with closing(_HybridReadStore(db)) as store:
        if store._connection.execute("PRAGMA user_version").fetchone()[0] != 14:
            raise ValueError("economic world must use V14")
        expected = None
        if verified_count_fusion:
            expected = _init_manifest(
                world, maker_depth_multiplier, liquidity_profile, history_mode,
                background_role_allocation_policy=background_role_allocation_policy,
            )
            store.arm_verified_action_counts(
                RUN_ID, frozenset(item.participant_id for item in expected.participants),
                ENTRANT, formal_tick_offset=offset,
            )
        # The native-proven projection is scoped only to the already explicit
        # reference/equity-lab fusion recovery on this owned, pinned snapshot.
        # Ordinary v1/v2, continuous history, writer and matrix recovery retain
        # their existing registration scan.
        projection = (
            verified_count_fusion and history_mode == "reference"
            and expected_checkpoint_layout == EQUITY_HISTORY_CHECKPOINT_COMPRESSION
            and isinstance(world, EconomicWorld)
        )
        with experimental_checkpoint_registration_projection() if projection else nullcontext():
            manager = RunManager(store)
        if expected is None:
            expected = _init_manifest(
                world, maker_depth_multiplier, liquidity_profile, history_mode,
                background_role_allocation_policy=background_role_allocation_policy,
            )
        result = _audit_recovered_economic(
            store, manager, world, expected, history_mode, offset,
            expected_actions, expected_checkpoint_layout, verified_count_fusion,
        )
        # Do not retain the complete reconstructed market while independently
        # reconstructing its preformal prefix.
        del manager
        if world.config.windows_per_day == 24:
            if expected_market_tape_sha256 is None:
                raise ValueError("intraday trial lacks committed market tape evidence")
            audit_market_tape(
                store, expected, ENTRANT, offset=offset,
                path=db.parent / "public-market-tape.jsonl",
                expected_digest=expected_market_tape_sha256,
                market_windows=len(world.trading),
            )
        elif expected_market_tape_sha256 is not None:
            raise ValueError("unexpected market tape for six-window cadence")
        if offset:
            assert expected_history is not None
            verify_continuous_history(store, expected, ENTRANT, expected_history)
            with (db.parent / "public-traded-history.json").open("rb") as stream:
                payload = stream.read(8 * MIB + 1)
            if len(payload) > 8 * MIB or sha256(
                _canonical(json.loads(payload))
            ).hexdigest() != expected_history.get("public_bars_sha256"):
                raise ValueError("retained public traded history differs")
        return result


def run_economic_trial(
    config: WorldConfig, root: Path, decide: DecisionProvider, *,
    background_group_traders: int = 16, budget: TrialBudget = TrialBudget(),
    maker_depth_multiplier: int = 1, enable_public_sentiment: bool = True,
    maker_policy: MakerPolicy = "legacy",
    maker_quote_anchor_policy: MakerQuoteAnchorPolicy = DEFAULT_MAKER_QUOTE_ANCHOR,
    willingness_policy: WillingnessPolicy = DEFAULT_WILLINGNESS_POLICY,
    background_role_allocation_policy: BackgroundRoleAllocationPolicy = (
        DEFAULT_BACKGROUND_ROLE_ALLOCATION
    ),
    liquidity_profile: LiquidityProfile = "legacy",
    compact_terminal_storage: bool = True,
    history_mode: HistoryMode = "reference",
    range_codec: Literal["zstd-3", "zstd-5", "zstd-9", "zstd-19"] = "zstd-19",
    timing: TrialTiming = DEFAULT_TIMING,
    public_information_http: bool = False,
    public_statements_http: bool = False,
    http_ready_timeout: float = 30.0,
    world_model: str = DEFAULT_WORLD_MODEL,
    research_edition_plan: ResearchEditionPlan | None = None,
    physical_director_trial: bool = False,
    physical_shock: PhysicalShock | None = None,
    live_physical_operator: live_operator_protocol.LiveOperatorChannel | None = None,
    paced_research_plan: PacedResearchPlan | None = None,
    native_paced_research_plan: NativePacedResearchPlan | None = None,
    physical_fact_grant: fact_protocol.PhysicalFactGrant | None = None,
    research_schedule_version: str | None = None,
    research_joint_version: str | None = None,
    service_cost_research: ServiceResearchSeverity | None = None,
    service_market_composition: Literal["service-cost-market-composition-v1"] | None = None,
    service_market_factorial: Literal["service-cost-market-factorial-v1"] | None = None,
    checkpoint_layout: str = RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    experimental_large_background_groups: bool = False,
    experimental_verified_count_fusion: bool = False,
    experimental_phase_progress: bool = False,
    experimental_terminal_copy_seal: bool = False,
    operator_progress: bool = False,
) -> dict[str, Any]:
    """A complete new economic trial. A failed or interrupted trial has no score."""
    if type(operator_progress) is not bool:
        raise ValueError("invalid operator progress option")
    if world_model not in (DEFAULT_WORLD_MODEL, NETWORK_MODEL):
        raise ValueError("unsupported economic world model")
    from marketworld.scenarios.product_research import ProductBridge
    product = decide if type(decide) is ProductBridge else None
    if product is not None:
        if (
            product.root != root.resolve() or product.channel is not live_physical_operator
            or physical_director_trial != (live_physical_operator is not None)
            or research_edition_plan is not None or native_paced_research_plan is not None
            or paced_research_plan is not None or research_schedule_version is not None
            or research_joint_version is not None or service_cost_research is not None
            or service_market_composition is not None or service_market_factorial is not None
            or world_model != NETWORK_MODEL or config.scenario != "normal"
            or (config.firms, config.background_traders, config.history_days,
                config.trading_days, config.windows_per_day) != (20, 100, 120, 30, 6)
            or timing.mode != "fast-forward" or history_mode != HISTORY_MODE
            or maker_policy != "inventory-v1" or liquidity_profile != "notional-v1"
            or maker_quote_anchor_policy != "reference-on-untraded-v1"
            or background_role_allocation_policy != "seeded-stratified-v1"
            or willingness_policy != "bounded-willingness-v1"
            or background_group_traders != 16 or maker_depth_multiplier != 1
            or range_codec != "zstd-19" or not compact_terminal_storage
            or enable_public_sentiment is not True or operator_progress is not False
            or checkpoint_layout != RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
            or public_information_http or public_statements_http
            or experimental_large_background_groups or experimental_verified_count_fusion
            or experimental_phase_progress or experimental_terminal_copy_seal
        ):
            raise ValueError("product integration requires explicit isolated standard market")
    if physical_fact_grant is not None:
        if (
            type(physical_fact_grant) is not fact_protocol.PhysicalFactGrant
            or live_physical_operator is None
        ):
            raise ValueError("selective physical fact requires actual live operator")
        physical_fact_grant.validate()
    if product is not None and product.exam_plan is not None:
        plan = product.exam_plan
        if (
            config != plan.world_config() or physical_fact_grant != plan.fact_grant
            or physical_director_trial != (plan.physical_command is not None)
            or product.timeout_seconds != 30 or budget.wall_seconds != 600
            or budget.rss_bytes != 1024 * MIB or budget.workspace_bytes != 1024 * MIB
        ):
            raise ValueError("scripted exam runtime differs from approved plan")
    if live_physical_operator is not None and (
        type(live_physical_operator) is not live_operator_protocol.LiveOperatorChannel
        or not physical_director_trial or physical_shock is not None
    ):
        raise ValueError("live operator requires isolated initially canonical physical trial")
    if type(physical_director_trial) is not bool or (
        physical_shock is not None and not physical_director_trial
    ):
        raise ValueError("physical director requires explicit research trial opt-in")
    if physical_director_trial:
        if (
            research_edition_plan is not None or paced_research_plan is not None
            or native_paced_research_plan is not None or research_schedule_version is not None
            or research_joint_version is not None or service_cost_research is not None
            or service_market_composition is not None or service_market_factorial is not None
            or world_model != NETWORK_MODEL or config.scenario != "normal"
            or (config.firms, config.background_traders, config.history_days,
                config.trading_days, config.windows_per_day) != (20, 100, 120, 30, 6)
            or (product is None and not isinstance(decide, ProcessDecider))
            or getattr(decide, "timeout_seconds", None) != 30.0
            or timing.mode != "fast-forward" or history_mode != HISTORY_MODE
            or maker_policy != "inventory-v1" or liquidity_profile != "notional-v1"
            or maker_quote_anchor_policy != "reference-on-untraded-v1"
            or background_role_allocation_policy != "seeded-stratified-v1"
            or willingness_policy != "bounded-willingness-v1"
            or background_group_traders != 16 or maker_depth_multiplier != 1
            or range_codec != "zstd-19" or not compact_terminal_storage
            or enable_public_sentiment is not True or operator_progress is not False
            or checkpoint_layout != RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
            or public_information_http or public_statements_http
            or experimental_large_background_groups or experimental_verified_count_fusion
            or experimental_phase_progress or experimental_terminal_copy_seal
        ):
            raise ValueError("physical director requires isolated standard research market")
        if physical_shock is not None:
            if type(physical_shock) is not PhysicalShock:
                raise ValueError("exact physical director command required")
            from marketworld.scenarios.economic_world import build_firms
            physical_shock.validate(config, build_firms(config))
    if paced_research_plan is not None and native_paced_research_plan is not None:
        raise ValueError("native and injected pacing cannot compose")
    if research_edition_plan is not None and (
        paced_research_plan is not None or native_paced_research_plan is not None
    ):
        raise ValueError("unified six-window and paced research cannot compose")
    if native_paced_research_plan is not None:
        from marketworld.scenarios.native_paced_research_contract import validate_native_entry
        validate_native_entry(
            native_paced_research_plan, config=asdict(config), runtime=locals(),
            process_decider=type(decide) is ProcessDecider,
            decision_timeout=decide.timeout_seconds if isinstance(decide, ProcessDecider) else None,
            timing=timing,
        )
    if paced_research_plan is not None:
        from marketworld.scenarios.paced_research_contract import validate_paced_entry
        validate_paced_entry(
            paced_research_plan, config=asdict(config), runtime=locals(),
            process_decider=isinstance(decide, ProcessDecider),
            decision_timeout=(
                decide.timeout_seconds if isinstance(decide, ProcessDecider) else None
            ),
            timing=timing,
        )
    if research_edition_plan is not None:
        from marketworld.scenarios.research_edition_contract import validate_unified_entry
        validate_unified_entry(
            research_edition_plan, config=asdict(config), runtime=locals(),
            process_decider=isinstance(decide, ProcessDecider),
            decision_timeout=(
                decide.timeout_seconds if isinstance(decide, ProcessDecider) else None
            ),
            timing_mode=timing.mode,
        )
    if research_schedule_version is not None and any(
        value is not None for value in (
            service_cost_research, service_market_composition, service_market_factorial
        )
    ):
        raise ValueError("stochastic and service-cost research cannot compose")
    if research_joint_version is not None:
        from marketworld.scenarios.research_joint import (
            JOINT_ANCHOR,
            JOINT_ROLES,
            JOINT_VERSION,
            JOINT_WILLINGNESS_VERSION,
        )
        expected_joint_version = (
            JOINT_WILLINGNESS_VERSION if research_edition_plan is not None else JOINT_VERSION
        )
        if (
            research_joint_version != expected_joint_version or research_schedule_version is None
            or (research_edition_plan is None and willingness_policy != DEFAULT_WILLINGNESS_POLICY)
            or maker_quote_anchor_policy != JOINT_ANCHOR
            or background_role_allocation_policy != JOINT_ROLES
            or history_mode != HISTORY_MODE or not isinstance(decide, ProcessDecider)
            or maker_policy != "inventory-v1" or liquidity_profile != "notional-v1"
        ):
            raise ValueError("joint research requires explicit schedule+anchor+roles and process")
    if research_schedule_version is not None:
        from marketworld.scenarios.stochastic_schedule import SCHEDULE_VERSION
        if research_schedule_version != SCHEDULE_VERSION:
            raise ValueError("unsupported standalone research schedule")
        if (experimental_terminal_copy_seal or experimental_verified_count_fusion
                or experimental_phase_progress or experimental_large_background_groups):
            raise ValueError("research schedule excludes experimental storage shortcuts")
        if (
            (research_joint_version is None and (
                maker_quote_anchor_policy != DEFAULT_MAKER_QUOTE_ANCHOR
                or background_role_allocation_policy != DEFAULT_BACKGROUND_ROLE_ALLOCATION
                or willingness_policy != DEFAULT_WILLINGNESS_POLICY
            ))
            or timing.mode != "fast-forward"
            or public_information_http or public_statements_http
            or history_mode not in ("reference", HISTORY_MODE)
        ):
            raise ValueError("research schedule requires isolated six-window baseline policy")
    schedule = research_schedule_version or "fixed-engineering-v1"
    if service_market_composition is not None and (
        service_market_composition != SERVICE_MARKET_COMPOSITION
        or maker_quote_anchor_policy != "reference-on-untraded-v1"
        or background_role_allocation_policy != "seeded-stratified-v1"
        or willingness_policy != "bounded-willingness-v1"
        or maker_policy != "inventory-v1"
        or liquidity_profile != "notional-v1"
        or history_mode != HISTORY_MODE
    ):
        raise ValueError(
            "service market composition requires exactly the committed market policies"
        )
    if service_market_factorial is not None and (
        service_market_factorial != SERVICE_MARKET_FACTORIAL
        or maker_policy != "inventory-v1"
        or liquidity_profile != "notional-v1"
        or history_mode != HISTORY_MODE
        or (service_market_composition is None and (
            maker_quote_anchor_policy != DEFAULT_MAKER_QUOTE_ANCHOR
            or background_role_allocation_policy != DEFAULT_BACKGROUND_ROLE_ALLOCATION
            or willingness_policy != DEFAULT_WILLINGNESS_POLICY
        ))
    ):
        raise ValueError("service market factorial requires the exact committed market arms")
    research_trial = (
        service_cost_research is not None or service_market_composition is not None
        or service_market_factorial is not None or physical_director_trial
    )
    if research_trial and not physical_director_trial and (
        service_cost_research not in (None, "elevated", "severe")
        or world_model != NETWORK_MODEL
        or config.scenario != "normal"
        or timing.mode != "fast-forward"
        or (service_market_composition is None and (
            maker_quote_anchor_policy != DEFAULT_MAKER_QUOTE_ANCHOR
            or background_role_allocation_policy != DEFAULT_BACKGROUND_ROLE_ALLOCATION
            or willingness_policy != DEFAULT_WILLINGNESS_POLICY
        ))
    ):
        raise ValueError("service research requires canonical normal V2 and isolated policy")
    actual_world_model = (
        PHYSICAL_DIRECTOR_VERSION if physical_shock is not None else
        SERVICE_RESEARCH_MODEL if service_cost_research else world_model
    )

    intraday = timing.mode == "paced-intraday"
    if config.windows_per_day != timing.market_windows_per_day:
        raise ValueError("world market cadence must match timing policy")
    if intraday and (
        not public_information_http or config.firms > 20
        or config.background_traders > 100 or config.trading_days != 30
    ):
        raise ValueError(
            "intraday mode requires public information and a 30-day standard-scale world"
        )
    if type(experimental_terminal_copy_seal) is not bool or (
        experimental_terminal_copy_seal and (
            world_model != DEFAULT_WORLD_MODEL or history_mode != "reference"
            or not compact_terminal_storage or not experimental_verified_count_fusion
            or not experimental_phase_progress or not experimental_large_background_groups
            or background_group_traders not in (128, 256)
            or checkpoint_layout != EQUITY_HISTORY_CHECKPOINT_COMPRESSION
            or not isinstance(decide, ProcessDecider) or timing.mode != "fast-forward"
            or config.windows_per_day != 6
            or public_information_http or public_statements_http
        )
    ):
        raise ValueError("terminal copy seal requires explicit v1 reference fused lab process mode")
    if type(experimental_phase_progress) is not bool:
        raise ValueError("invalid phase progress experiment option")
    if type(experimental_verified_count_fusion) is not bool:
        raise ValueError("invalid verified count fusion experiment option")
    if type(experimental_large_background_groups) is not bool or (
        type(background_group_traders) is not int
        or not 1 <= background_group_traders <= (
            256 if experimental_large_background_groups else 64
        )
    ):
        raise ValueError("invalid background transaction group size")
    if experimental_large_background_groups and history_mode != "reference":
        raise ValueError("large background transaction experiment requires reference history")
    if checkpoint_layout not in (
        RESERVATION_HISTORY_CHECKPOINT_COMPRESSION, EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
    ):
        raise ValueError("unsupported economic trial checkpoint layout")
    experimental_history = checkpoint_layout == EQUITY_HISTORY_CHECKPOINT_COMPRESSION
    if experimental_history and history_mode != "reference":
        raise ValueError("external equity checkpoint lab requires reference history")
    if (experimental_verified_count_fusion or experimental_phase_progress) and not (
        experimental_history and history_mode == "reference"
    ):
        raise ValueError("verified count fusion and phase progress require reference equity lab")
    if (experimental_history or experimental_large_background_groups) and (
        world_model != DEFAULT_WORLD_MODEL or timing.mode != "fast-forward"
    ):
        raise ValueError("experimental storage options require v1 fast-forward timing")
    if public_statements_http and not public_information_http:
        raise ValueError("public statements require the public information HTTP service")
    if maker_policy not in ("legacy", "inventory-v1"):
        raise ValueError("invalid maker policy")
    if maker_quote_anchor_policy not in MAKER_QUOTE_ANCHOR_POLICIES:
        raise ValueError("invalid maker quote anchor policy")
    if willingness_policy not in WILLINGNESS_POLICIES:
        raise ValueError("invalid background willingness policy")
    if willingness_policy != DEFAULT_WILLINGNESS_POLICY and (
        experimental_history or experimental_large_background_groups or
        experimental_terminal_copy_seal
    ):
        raise ValueError("research willingness policy requires ordinary storage settings")
    if background_role_allocation_policy not in BACKGROUND_ROLE_ALLOCATION_POLICIES:
        raise ValueError("invalid background role allocation policy")
    if background_role_allocation_policy != DEFAULT_BACKGROUND_ROLE_ALLOCATION and (
        experimental_history or experimental_large_background_groups or
        experimental_terminal_copy_seal
    ):
        raise ValueError("research role allocation requires ordinary storage settings")
    if history_mode not in ("reference", "traded-v1", HISTORY_MODE):
        raise ValueError("invalid history mode")
    if liquidity_profile not in ("legacy", "notional-v1") or (
        liquidity_profile == "notional-v1" and (
            maker_policy != "inventory-v1" or maker_depth_multiplier != 1
        )
    ):
        raise ValueError("notional-v1 requires inventory-v1 and depth multiplier 1")
    if timing.externally_budgeted and not isinstance(decide, (ProcessDecider, HTTPDecisionBridge)):
        raise ValueError("paced or budgeted trials require an externally timed transport")
    nominal = timing.nominal_formal_seconds(config.trading_days * config.windows_per_day)
    if nominal is not None and budget.wall_seconds <= nominal:
        raise ValueError("trial wall budget must allow paced duration plus setup and replay")
    formal_tick_offset = HISTORY_TICKS if history_mode == HISTORY_MODE else 0
    decision_limit = (
        timing.decision_budget_seconds if timing.decision_budget_seconds is not None
        else decide.timeout_seconds if isinstance(decide, (ProcessDecider, HTTPDecisionBridge))
        else None
    )
    if timing.externally_budgeted and (
        decision_limit is None or budget.wall_seconds <= decision_limit
    ):
        raise ValueError("trial wall budget must exceed the external decision budget")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    if product is not None:
        product.initialize_exam()
    construction_started = time.perf_counter()
    operator_sample = (
        EconomicProgressWriter(
            root, history_planned=0 if history_mode == "reference" else config.history_days,
            market_planned=config.trading_days * config.windows_per_day,
            decision_stride=timing.decision_stride,
        ) if operator_progress else None
    )

    def history_committed(number: int) -> None:
        assert operator_sample is not None
        operator_sample.sample("history", history_completed=number)

    db = root / "market.sqlite3"
    evidence_db = db
    terminal_copy_report: dict[str, object] | None = None
    latencies: list[float] = []
    completed_decisions = 0
    quote_digest = sha256()
    totals = {
        "background_submitted": 0, "background_accepted": 0,
        "background_cancelled": 0, "background_cancelled_accepted": 0,
        "background_rejected": 0, "background_fills_on_actions": 0,
        "entrant_actions": 0, "entrant_accepted": 0, "entrant_fills_on_actions": 0,
        "windows_without_full_two_sided_book": 0,
        "instrument_windows": 0, "two_sided_instrument_windows": 0,
        "missing_bid_windows": 0, "missing_ask_windows": 0,
        "empty_book_windows": 0, "halted_instrument_windows": 0,
    }
    checkpoint_committed_count = 0
    checkpoint_expected_count = 0
    checkpoint_terminal_written = False
    prior: list[dict[str, Any]] = []
    product_order_ids: set[str] = set()
    product_final: dict[str, Any] | None = None
    product_proof: dict[str, Any] | None = None
    fill_sequence, fill_index = 1, 0
    profiler = StageProfiler(root, sample_interval_seconds=0.2)
    pacer: WindowPacer | None = None
    information_host: InformationHost | None = None
    http_ready_wait_seconds: float | None = None
    active_window: int | None = None
    preformal_seconds: float | None = None
    formal_seconds: float | None = None
    formal_started: float | None = None
    finalize_seconds: float | None = None
    seal_replay_seconds: float | None = None
    decision_wall_seconds = 0.0
    decision_started: float | None = None
    network_sha: str | None = None
    network_recovery_verified = False
    live_receipt: dict[str, Any] | None = None
    live_baseline: NetworkWorld | None = None
    fact_session: fact_protocol.PhysicalFactSession | None = None
    fact_evidence: dict[str, Any] | None = None
    verified_fact_packet: dict[str, Any] | None = None

    milestones: list[dict[str, Any]] = []
    diagnostic_genesis_prefix: int | None = None

    def progress(phase: str, **details: Any) -> None:
        if not experimental_phase_progress:
            return
        milestones.append({
            "phase": phase, "elapsed_seconds": time.perf_counter() - construction_started,
            "completed_windows": len(latencies),
            "execution_receipt_submit_cancel_actions": (
                totals["background_submitted"] + totals["background_cancelled"]
                + totals["entrant_actions"]
            ),
            "execution_receipt_fills": (
                totals["background_fills_on_actions"] + totals["entrant_fills_on_actions"]
            ),
            "checkpoint_due_automatic": checkpoint_expected_count,
            "checkpoint_committed_automatic": checkpoint_committed_count,
            "checkpoint_terminal_written": checkpoint_terminal_written,
            **details,
        })
        temporary = root / "phase-progress.tmp"
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump({
                "schema": "economic-phase-progress-v1",
                "scope": "execution diagnostics only; not a completed independent trial report",
                "milestones": milestones,
            }, stream, allow_nan=False)
        temporary.replace(root / "phase-progress.json")

    def timing_evidence() -> dict[str, Any]:
        return {
            "mode": timing.mode, "decision_budget_seconds": decision_limit,
            **({
                "market_window_period_seconds": timing.period_seconds,
                "decision_stride": timing.decision_stride,
                "decision_period_seconds": 20.0,
            } if intraday else {}),
            "external_decision_enforced": isinstance(decide, (ProcessDecider, HTTPDecisionBridge)),
            "transport": (
                "process" if isinstance(decide, ProcessDecider)
                else "http" if isinstance(decide, HTTPDecisionBridge) else "in-process"
            ),
            "process_spawn_seconds": (
                decide.spawn_seconds if isinstance(decide, ProcessDecider) else None
            ),
            "http_listener_start_seconds": (
                decide.startup_seconds if isinstance(decide, HTTPDecisionBridge) else None
            ),
            "http_ready_wait_seconds": http_ready_wait_seconds,
            "preformal_setup_seconds": preformal_seconds,
            "formal_window_seconds": formal_seconds,
            "elapsed_since_formal_start_including_failure_cleanup": (
                time.perf_counter() - formal_started
                if formal_started is not None and formal_seconds is None else None
            ),
            "terminal_finalize_seconds": finalize_seconds,
            "seal_and_independent_replay_seconds": seal_replay_seconds,
            "completed_decision_wall_seconds": decision_wall_seconds,
            "schedule": pacer.snapshot() if pacer is not None else None,
        }

    try:
        if operator_sample is not None:
            operator_sample.sample("initializing")
        progress("initializing")
        with profiler:
            _check_budget(root, construction_started, budget)
            with profiler.measure("world_and_genesis"):
                world: TrialWorld
                if physical_shock is not None:
                    physical_world = branch_physical_world(config, physical_shock)
                    world = physical_world._projection
                    network_sha = write_physical_ledger(
                        physical_world, root / "private-network-ledger.jsonl"
                    )
                elif service_cost_research is not None:
                    research_world = generate_research_service_world(config, service_cost_research)
                    world = research_world._projection
                    network_sha = write_research_service_ledger(
                        research_world, root / "private-network-ledger.jsonl"
                    )
                else:
                    if research_schedule_version is None:
                        world = (
                            generate_network_world(config) if world_model == NETWORK_MODEL
                            else generate_world(config)
                        )
                    else:
                        world = (
                            generate_network_world(config, schedule_version=schedule)
                            if world_model == NETWORK_MODEL
                            else generate_world(config, schedule_version=schedule)
                        )
                    if isinstance(world, NetworkWorld):
                        network_sha = write_network_ledger(
                            world, root / "private-network-ledger.jsonl"
                        )
                if isinstance(world, NetworkWorld):
                    _check_budget(root, construction_started, budget)
                if len(world.trading) != config.trading_days * config.windows_per_day:
                    raise RuntimeError("economic world omitted formal decision windows")
                manifest = _init_manifest(
                    world, maker_depth_multiplier, liquidity_profile, history_mode,
                    background_role_allocation_policy=background_role_allocation_policy,
                )
                _write_private(root / "world-config.json", asdict(config))
                if research_schedule_version is not None:
                    from marketworld.scenarios.research_schedule import schedule_commitment
                    schedule_proof = schedule_commitment(world)
                    _write_private(root / "private-research-schedule.json", schedule_proof)
                _write_private(root / "market-manifest.json", manifest.model_dump(mode="json"))
                if research_joint_version is not None:
                    from marketworld.scenarios.research_joint import joint_manifest
                    joint_settings: dict[str, Any] = {
                        "maker_quote_anchor_policy": maker_quote_anchor_policy,
                        "background_role_allocation_policy": background_role_allocation_policy,
                        "maker_policy": maker_policy, "liquidity_profile": liquidity_profile,
                        "background_group_traders": background_group_traders,
                        "maker_depth_multiplier": maker_depth_multiplier,
                        "enable_public_sentiment": enable_public_sentiment,
                        "history_mode": history_mode, "range_codec": range_codec,
                        "timing_mode": timing.mode,
                        "compact_terminal_storage": compact_terminal_storage,
                        "decision_timeout_seconds": decision_limit,
                    }
                    if research_edition_plan is not None:
                        joint_settings.update(
                            willingness_policy=willingness_policy,
                            research_edition_plan_sha256=research_edition_plan.commitment,
                        )
                    joint_proof = joint_manifest(
                        world, joint_settings, manifest.model_dump(mode="json"),
                        joint_version=research_joint_version,
                    )
                    _write_private(root / "private-research-joint.json", joint_proof)
                public_digest = sha256(_canonical({
                    "history": [asdict(view) for view in world.history],
                    "trading": [asdict(view) for view in world.trading],
                })).hexdigest()
                if research_edition_plan is not None:
                    from marketworld.scenarios.research_edition_contract import edition_manifest
                    unified_manifest = edition_manifest(
                        research_edition_plan, manifest.model_dump(mode="json"), public_digest,
                    )
                    _write_private(root / "private-unified-edition.json", unified_manifest)
                if paced_research_plan is not None:
                    from marketworld.scenarios.paced_research_contract import (
                        MANIFEST_FILE,
                        paced_manifest,
                    )
                    paced_proof = paced_manifest(
                        paced_research_plan, manifest.model_dump(mode="json"), public_digest,
                    )
                    _write_private(root / MANIFEST_FILE, paced_proof)
                if native_paced_research_plan is not None:
                    from marketworld.scenarios.native_paced_research_contract import (
                        native_paced_manifest,
                    )
                    paced_proof = native_paced_manifest(
                        native_paced_research_plan, manifest.model_dump(mode="json"),
                        public_digest,
                    )
                    _write_private(root / "private-paced-edition.json", paced_proof)
                initialized = initialize_v10(
                    db, manifest, engine="v14-lab", codec=range_codec,
                    checkpoint_layout=checkpoint_layout if experimental_history else None,
                )
                if experimental_phase_progress:
                    with closing(sqlite3.connect(
                        db.resolve().as_uri() + "?mode=ro", uri=True,
                    )) as diagnostic:
                        # initialize_v10 independently verified the sealed
                        # genesis (registration only, before any market action).
                        prefix = diagnostic.execute(
                            "SELECT last_sequence FROM sealed_prefix WHERE run_id=?", (RUN_ID,),
                        ).fetchone()
                        diagnostic_genesis_prefix = prefix[0] if prefix is not None else 0
                tokens = initialized["participant_tokens"]
                assert isinstance(tokens, dict)
                roster = build_roster(
                    _specs(world, history_mode), config.background_traders, config.seed,
                    maker_depth_multiplier=maker_depth_multiplier,
                    liquidity_profile=liquidity_profile,
                    listed_shares={firm.symbol: firm.shares for firm in world.firms},
                    background_role_allocation_policy=background_role_allocation_policy,
                )
                sentiment = PublicSentiment(config.windows_per_day)
                industries = {firm.symbol: firm.industry for firm in world.firms}
                genesis_seconds = time.perf_counter() - construction_started
            history_report = None
            traded_bars = None
            if history_mode == "traded-v1":
                if operator_sample is not None:
                    operator_sample.sample("history")
                with profiler.measure("traded_prehistory"):
                    traded_bars, history_report = build_traded_history(
                        root, world.history, seed=config.seed,
                        background_traders=config.background_traders, fee_bps=config.fee_bps,
                        maker_depth_multiplier=maker_depth_multiplier, maker_policy=maker_policy,
                        maker_quote_anchor_policy=maker_quote_anchor_policy,
                        willingness_policy=willingness_policy,
                        background_role_allocation_policy=background_role_allocation_policy,
                        liquidity_profile=liquidity_profile,
                        listed_shares={firm.symbol: firm.shares for firm in world.firms},
                        group_traders=background_group_traders, codec=range_codec,
                        check_budget=lambda: _check_budget(root, construction_started, budget),
                        compact=compact_terminal_storage,
                        on_committed_session=history_committed if operator_sample else None,
                    )
                    _write_private(root / "public-traded-history.json", traded_bars)
                    history_report["public_bars_sha256"] = sha256(
                        _canonical(traded_bars)
                    ).hexdigest()
            with profiler.measure("matching_and_decisions"):
                with (
                    open_hybrid_manager(
                        db, checkpoint_layout=checkpoint_layout,
                    ) as manager,
                    (root / "public-window-evidence.jsonl").open("x", encoding="utf-8") as log,
                    ExitStack() as services,
                ):
                    principals = {
                        t.participant_id: manager.authenticate(RUN_ID, tokens[t.participant_id])
                        for t in roster
                    }
                    entrant = manager.authenticate(RUN_ID, tokens[ENTRANT])
                    run = manager.get_run(RUN_ID)
                    assert manager._store is not None
                    # No group policy can weaken the actual connection's
                    # FULL/DELETE durability, including ordinary typed runs.
                    if (
                        manager._store._connection.execute("PRAGMA synchronous").fetchone()[0] != 2
                        or manager._store._connection.execute("PRAGMA journal_mode").fetchone()[0]
                        != "delete"
                    ):
                        raise RuntimeError("economic matching requires FULL DELETE durability")
                    if history_mode == HISTORY_MODE:
                        if operator_sample is not None:
                            operator_sample.sample("history")
                        with profiler.measure("continuous_traded_prehistory"):
                            traded_bars, history_report = execute_continuous_history(
                                manager, manifest, ENTRANT, world.history, roster, principals,
                                maker_policy=maker_policy, group_traders=background_group_traders,
                                maker_quote_anchor_policy=maker_quote_anchor_policy,
                                willingness_policy=willingness_policy,
                                background_role_allocation_policy=background_role_allocation_policy,
                                sentiment=sentiment, industries=industries,
                                enable_public_sentiment=enable_public_sentiment,
                                check_budget=lambda: _check_budget(
                                    root, construction_started, budget,
                                ),
                                on_committed_session=history_committed if operator_sample else None,
                            )
                            history_report["liquidity_profile"] = liquidity_profile
                            _write_private(root / "public-traded-history.json", traded_bars)
                            # Start private execution feed at the already committed
                            # historical boundary, with no preformal entrant fills.
                            fill_sequence = history_report["boundary_head_sequence"] + 1

                    def require_idle_transaction(current: RunManager) -> None:
                        if current._store is None or current._store._connection.in_transaction:
                            raise RuntimeError("timed or network wait must not hold a transaction")

                    def advance_verified(current: RunManager, tick: int) -> None:
                        nonlocal checkpoint_expected_count, checkpoint_committed_count
                        if not experimental_history:
                            current.advance_run(RUN_ID, tick)
                            return
                        # Same committed advance and checkpoint policy; fail
                        # closed rather than silently defer a due snapshot.
                        last = current._checkpoint_sequences.get(RUN_ID)
                        assert current._store is not None
                        due = current._store.timeline_head_sequence(RUN_ID) + 1 - (last or 1) >= (
                            DEFAULT_CHECKPOINT_INTERVAL_EVENTS
                        )
                        checkpoint_expected_count += int(due)
                        current.advance_run(RUN_ID, tick)
                        wrote = current._checkpoint_sequences.get(RUN_ID) != last
                        checkpoint_committed_count += int(wrote)
                        if wrote != due or RUN_ID in current._checkpoint_errors:
                            raise CheckpointSizeBudgetError(
                                "experimental equity checkpoint cadence differed",
                            )

                    if operator_sample is not None:
                        operator_sample.sample(
                            "preparing",
                            history_completed=(
                                0 if history_mode == "reference" else config.history_days
                            ),
                        )
                    if public_information_http:
                        with profiler.measure("public_information_catalog_setup"):
                            information_host = services.enter_context(InformationHost(
                                [PublicCompany(firm.symbol, firm.industry, firm.shares)
                                 for firm in world.firms],
                                world.history, traded_bars,
                                continuous_history=bool(formal_tick_offset),
                                windows_per_day=config.windows_per_day,
                                statement_provider=(
                                    (NetworkStatementProjector(world).release
                                     if isinstance(world, NetworkWorld)
                                     else FinancialStatementProjector(world).release)
                                    if public_statements_http else None
                                ),
                                statement_version=(
                                    NETWORK_STATEMENT_VERSION if isinstance(world, NetworkWorld)
                                    else STATEMENT_VERSION
                                ),
                            ))
                    if isinstance(decide, HTTPDecisionBridge):
                        if operator_sample is not None:
                            operator_sample.sample("waiting_for_entrant")
                        require_idle_transaction(manager)
                        ready_started = time.perf_counter()
                        decide.wait_ready(http_ready_timeout)
                        http_ready_wait_seconds = time.perf_counter() - ready_started

                    _check_budget(root, construction_started, budget)
                    started = time.perf_counter()
                    formal_started = started
                    preformal_seconds = started - construction_started
                    progress("matching_started")
                    if operator_sample is not None:
                        operator_sample.sample("market")
                    if timing.period_seconds is not None:
                        if paced_research_plan is not None:
                            from marketworld.scenarios.paced_research_contract import injected_pacer
                            pacer = injected_pacer(
                                paced_research_plan, timing.period_seconds, len(world.trading),
                            )
                        elif native_paced_research_plan is not None:
                            from marketworld.scenarios.native_paced_research_contract import (
                                native_pacer,
                            )
                            pacer = native_pacer(
                                native_paced_research_plan, timing.period_seconds,
                                len(world.trading),
                            )
                        else:
                            pacer = WindowPacer(timing.period_seconds, len(world.trading))
                    paced_transcript = (
                        services.enter_context(
                            (root / "private-operator-decision-exchanges.jsonl").open(
                                "x", encoding="utf-8", newline="\n",
                            )
                        ) if (
                            paced_research_plan is not None
                            or native_paced_research_plan is not None
                        ) else None
                    )
                    paced_transcript_digest = sha256()
                    native_clock_log = (
                        services.enter_context((root / "native-decision-clock.jsonl").open(
                            "x", encoding="utf-8", newline="\n",
                        )) if native_paced_research_plan is not None else None
                    )
                    native_clock_digest = sha256()
                    market_tape = (services.enter_context(
                        (root / "public-market-tape.jsonl").open(
                            "x", encoding="utf-8", newline="\n",
                        )
                    ) if intraday else None)
                    for number in range(1, len(world.trading) + 1):
                        public = world.trading[number - 1]
                        active_window = number
                        if pacer is not None:
                            require_idle_transaction(manager)
                            pacer.begin(number)
                        _check_budget(root, construction_started, budget)
                        before = time.perf_counter()
                        absolute_tick = formal_tick_offset + number
                        advance_verified(manager, absolute_tick)
                        if product is not None:
                            public = product.release(public, number, absolute_tick)
                        public_sentiment = dict(sentiment.update(public))
                        signals = {
                            symbol: public_sentiment[industry] if enable_public_sentiment else 0
                            for symbol, industry in industries.items()
                        }
                        background = execute_background_window(
                            manager, RUN_ID, roster, principals, dict(public.reference_ticks),
                            config.seed, absolute_tick, group_traders=background_group_traders,
                            sentiments=signals, maker_policy=maker_policy,
                            maker_quote_anchor_policy=maker_quote_anchor_policy,
                            willingness_policy=willingness_policy,
                            experimental_large_groups=experimental_large_background_groups,
                        )
                        for key, value in asdict(background).items():
                            totals["background_" + key] += value
                        observation = manager.observation(entrant)
                        for item in observation.instruments:
                            totals["instrument_windows"] += 1
                            totals["two_sided_instrument_windows"] += int(
                                item.best_bid is not None and item.best_ask is not None
                            )
                            totals["missing_bid_windows"] += int(item.best_bid is None)
                            totals["missing_ask_windows"] += int(item.best_ask is None)
                            totals["empty_book_windows"] += int(
                                item.best_bid is None and item.best_ask is None
                            )
                            totals["halted_instrument_windows"] += int(item.trading_halted)
                        if any(
                            item.best_bid is None or item.best_ask is None
                            for item in observation.instruments
                        ):
                            totals["windows_without_full_two_sided_book"] += 1
                        is_decision = (number - 1) % timing.decision_stride == 0
                        decision_round = (number - 1) // timing.decision_stride + 1
                        information_metadata = None
                        if intraday:
                            assert information_host is not None and market_tape is not None
                            require_idle_transaction(manager)
                            information_metadata = information_host.release(
                                public, market_quotes=observation.instruments,
                                market_tick=absolute_tick,
                            )
                            # Store a bounded, public-only tape; account/own order/credential
                            # fields never enter it. The independent replay audits exact quotes.
                            tape_row = {
                                "market_window": number, "logical_tick": absolute_tick,
                                "market_revision": observation.market_revision,
                                "quotes": [asdict(quote) for quote in observation.instruments],
                            }
                            payload = _canonical(tape_row) + b"\n"
                            quote_digest.update(payload)
                            market_tape.write(payload.decode("utf-8"))
                            market_tape.flush()
                        window_evidence: dict[str, Any] = {
                            "round": number,
                            "public_window_sha256": sha256(_canonical(asdict(public))).hexdigest(),
                            "background": asdict(background),
                            "public_sentiment_bps": public_sentiment,
                        }
                        if formal_tick_offset:
                            window_evidence["logical_tick"] = absolute_tick
                        if intraday:
                            window_evidence["decision_round"] = (
                                decision_round if is_decision else None
                            )
                        if not is_decision:
                            if public_statements_http:
                                assert information_metadata is not None
                                window_evidence["financial_statement_release_sha256"] = (
                                    information_metadata["financial_statement_release_sha256"]
                                )
                            assert pacer is not None
                            window_evidence["paced_window"] = pacer.window_evidence(number)
                            log.write(json.dumps(window_evidence, separators=(",", ":")) + "\n")
                            pacer.complete(number)
                            latencies.append((time.perf_counter() - before) * 1000)
                            if (
                                operator_sample is not None
                                and not manager._store._connection.in_transaction
                            ):
                                operator_sample.sample(
                                    "market", market_completed=len(latencies),
                                    decisions_completed=completed_decisions,
                                )
                            continue
                        page = manager.fills(entrant, fill_sequence, fill_index, limit=256)
                        private_fills = [asdict(fill) for fill in page.fills]
                        for fill in private_fills:
                            fill["order_id"] = fill["order_id"].removeprefix("entrant:")
                        fill_sequence, fill_index = page.next_sequence, page.next_trade_index
                        request: dict[str, Any] = {
                            "protocol": PROTOCOL, "round": decision_round, "tick": absolute_tick,
                            "max_actions": MAX_ACTIONS, "observation": asdict(observation),
                            "world": asdict(public), "previous_receipts": prior,
                            "public_sentiment_bps": public_sentiment,
                            "execution_updates": {
                                "fills": private_fills, "has_more": page.has_more,
                                "next_sequence": fill_sequence, "next_trade_index": fill_index,
                            },
                        }
                        if isinstance(world, NetworkWorld):
                            # Both physical experiment arms use the identical public model label.
                            request["world_model"] = (
                                NETWORK_MODEL if physical_director_trial else actual_world_model
                            )
                        if fact_session is not None and (
                            public.day, public.window
                        ) == (fact_session.grant.release_day, fact_session.grant.release_window):
                            packet = fact_session.deliver(
                                entrant.participant_id, public.day, public.window,
                            )
                            if packet is None:
                                raise RuntimeError("authorized physical fact recipient differs")
                            request["private_physical_fact"] = packet
                            fact_evidence = fact_session.audit_evidence()
                            _write_private(root / "private-physical-fact.json", fact_evidence)
                        request["trading_rules"] = {
                            "fee_bps": run.config.fee_bps,
                            "lot_sizes": {item.instrument_id: item.lot_size
                                          for item in run.config.instruments},
                        }
                        if information_host is not None:
                            require_idle_transaction(manager)
                            request["public_information_http"] = (
                                information_metadata if intraday
                                else information_host.release(public)
                            )
                        if formal_tick_offset:
                            request["formal_tick_offset"] = formal_tick_offset
                        if number == 1:
                            request["public_reference_history"] = [
                                {"day": view.day, "reference_ticks": view.reference_ticks,
                                 "index_levels": view.index_levels} for view in world.history
                            ]
                            if traded_bars is not None:
                                request["public_traded_history"] = traded_bars
                                request["public_traded_history_basis"] = {
                                    "continuous_with_formal_exchange": bool(formal_tick_offset),
                                    "sessions_per_day": 1, "volume_unit": "shares",
                                    "missing_bars_are_null": True,
                                    "formal_genesis_basis": (
                                        "same exchange, retained accounts, orders and traded marks"
                                        if formal_tick_offset else
                                        "day-0 public reference valuation; "
                                        "fresh exchange and accounts"
                                    ),
                                }
                                if formal_tick_offset:
                                    request["public_traded_history_basis"].update({
                                        "formal_tick_offset": formal_tick_offset,
                                        "market_snapshot_price_counters": (
                                            "run-lifetime including prehistory"
                                        ),
                                    })
                            request["public_company_profiles"] = [
                                {"symbol": firm.symbol, "industry": firm.industry,
                                 "shares": firm.shares} for firm in world.firms
                            ]
                        if product is not None:
                            from marketworld.participants.service import OpenOrderNotFoundError
                            own_orders = []
                            for oid in sorted(product_order_ids):
                                try:
                                    order = asdict(manager.own_order(entrant, "entrant:" + oid))
                                except OpenOrderNotFoundError:
                                    continue
                                order["order_id"] = oid
                                own_orders.append(order)
                            request["own_orders"] = own_orders
                            product.enrich(request)
                        if isinstance(decide, (ProcessDecider, HTTPDecisionBridge)):
                            require_idle_transaction(manager)
                        if timing.externally_budgeted:
                            request["timing"] = {
                                "mode": timing.mode, "decision_budget_seconds": decision_limit,
                                "window_period_seconds": timing.period_seconds,
                                **({"market_window_period_seconds": timing.period_seconds,
                                    "decision_stride": timing.decision_stride,
                                    "decision_period_seconds": 20.0} if intraday else {}),
                            }
                            if intraday:
                                request["market_window"] = number
                        if pacer is not None:
                            assert decision_limit is not None
                            pacer.admit_decision(number, decision_limit)
                        native_start_ns = (
                            time.perf_counter_ns() - pacer.anchor_ns
                            if native_clock_log is not None and pacer is not None else None
                        )
                        decision_started = time.perf_counter()
                        native_process_started_ns = native_process_response_ns = None
                        if native_clock_log is not None:
                            from marketworld.scenarios.native_paced_research_contract import (
                                measure_monotonic_exchange,
                            )

                            assert pacer is not None and isinstance(decide, ProcessDecider)
                            assert decision_limit is not None and native_start_ns is not None
                            if native_start_ns > (number * 5_000_000_000 - 2_000_000_000):
                                raise DecisionTimeout(
                                    "native high-resolution admission deadline missed"
                                )
                            reply, native_process_started_ns, native_process_response_ns, (
                                decision_elapsed
                            ) = measure_monotonic_exchange(
                                decide.decide_with_timeout, pacer.anchor_ns,
                                request, decision_limit,
                            )
                        else:
                            if timing.externally_budgeted:
                                assert isinstance(decide, (ProcessDecider, HTTPDecisionBridge))
                                assert decision_limit is not None
                                reply = decide.decide_with_timeout(request, decision_limit)
                            else:
                                reply = decide(request)
                            decision_elapsed = time.perf_counter() - decision_started
                        native_end_ns = (
                            time.perf_counter_ns() - pacer.anchor_ns
                            if native_clock_log is not None and pacer is not None else None
                        )
                        if native_clock_log is not None:
                            assert native_start_ns is not None and native_end_ns is not None
                            assert native_process_started_ns is not None
                            assert native_process_response_ns is not None
                            payload = _canonical({
                                "round": decision_round, "market_window": number,
                                "logical_tick": absolute_tick,
                                "scheduled_start_ns": (number - 1) * 5_000_000_000,
                                "deadline_ns": number * 5_000_000_000,
                                "admitted_ns": native_start_ns, "response_ns": native_end_ns,
                                "process_started_ns": native_process_started_ns,
                                "process_response_ns": native_process_response_ns,
                                "budget_ns": 2_000_000_000,
                            }) + b"\n"
                            native_clock_log.write(payload.decode("utf-8"))
                            native_clock_log.flush()
                            native_clock_digest.update(payload)
                            # Strict actual high-resolution outer interval. Never apply
                            # a response that exceeded the original whole 2s budget.
                            if not (
                                native_start_ns <= native_process_started_ns
                                < native_process_response_ns <= native_end_ns
                                and native_end_ns - native_start_ns <= 2_000_000_000
                                and native_end_ns <= number * 5_000_000_000
                            ):
                                raise DecisionTimeout(
                                    "native high-resolution response deadline missed"
                                )
                        decision_wall_seconds += decision_elapsed
                        decision_started = None
                        if not isinstance(reply, str) or len(reply) > MAX_REPLY_CHARS:
                            raise ValueError("economic decision response exceeds budget")
                        decision = EconomicDecision.model_validate_json(reply)
                        if decision_round != decision.round or observation.market_revision != (
                            decision.observed_revision
                        ):
                            raise ValueError("stale economic decision")
                        if paced_transcript is not None:
                            # Actual operator-observed response, no tokens/URLs/private accounts.
                            assert information_metadata is not None and decision_limit is not None
                            transcript_row = {
                                "schema": "marketworld-intraday-operator-exchange-v1",
                                "round": decision_round, "market_window": number,
                                "logical_tick": absolute_tick,
                                "observed_revision": observation.market_revision,
                                "public_window_sha256": window_evidence["public_window_sha256"],
                                "quote_cohort_sha256": sha256(_canonical(
                                    [asdict(quote) for quote in observation.instruments]
                                )).hexdigest(),
                                "public_information_through": information_metadata["through"],
                                "decision_budget_seconds": decision_limit,
                                "transport_elapsed_seconds": decision_elapsed,
                                "decision": decision.model_dump(mode="json"),
                            }
                            transcript_payload = _canonical(transcript_row) + b"\n"
                            paced_transcript.write(transcript_payload.decode("utf-8"))
                            paced_transcript.flush()
                            paced_transcript_digest.update(transcript_payload)
                        if pacer is not None:
                            pacer.check_active(number, "action_admission")
                        prior = []
                        for slot, action in enumerate(decision.actions):
                            if pacer is not None:
                                pacer.check_active(number, "action_admission")
                            action_id = f"world-decision:{decision_round}:{slot}"
                            order_id = "entrant:" + action.order_id
                            if isinstance(action, Submit):
                                receipt = manager.submit_order(
                                    entrant, action_id, order_id, action.instrument_id,
                                    Side(action.side), action.price_ticks, action.quantity,
                                )
                            else:
                                receipt = manager.cancel_order(entrant, action_id, order_id)
                            totals["entrant_actions"] += 1
                            totals["entrant_accepted"] += int(receipt.accepted)
                            totals["entrant_fills_on_actions"] += len(receipt.trades)
                            public_receipt = _public_receipt(receipt)
                            if (
                                product is not None and isinstance(action, Submit)
                                and receipt.accepted
                            ):
                                product_order_ids.add(action.order_id)
                                from marketworld.participants.service import OpenOrderNotFoundError
                                try:
                                    resting_own = manager.own_order(entrant, order_id)
                                    public_receipt["actual_remaining_quantity"] = (
                                        resting_own.remaining_quantity
                                    )
                                except OpenOrderNotFoundError:
                                    public_receipt["actual_remaining_quantity"] = 0
                            prior.append(public_receipt)
                        if public_statements_http:
                            window_evidence["financial_statement_release_sha256"] = request[
                                "public_information_http"
                            ]["financial_statement_release_sha256"]
                        if timing.externally_budgeted:
                            window_evidence["decision_wall_seconds"] = decision_elapsed
                        if pacer is not None:
                            window_evidence["paced_window"] = pacer.window_evidence(number)
                        log.write(json.dumps(window_evidence, separators=(",", ":")) + "\n")
                        if pacer is not None:
                            pacer.complete(number)
                        latencies.append((time.perf_counter() - before) * 1000)
                        completed_decisions += 1
                        if (
                            live_physical_operator is not None
                            and completed_decisions == live_operator_protocol.CUTOFF
                        ):
                            require_idle_transaction(manager)
                            log.flush()
                            if (
                                not isinstance(world, NetworkWorld)
                                or (public.day, public.window) != (5, 5)
                            ):
                                raise RuntimeError("live operator cutoff differs")

                            before_boundary = _live_boundary(
                                manager, entrant, manifest, completed_decisions, root,
                            )
                            physical_shock = live_physical_operator.receive(before_boundary)
                            if product is not None and product.exam_plan is not None and (
                                physical_shock != product.exam_plan.physical_command
                            ):
                                raise RuntimeError("actual physical command differs from approved exam")
                            live_baseline = world
                            physical_world = branch_physical_world(config, physical_shock)
                            candidate = physical_world._projection
                            if (
                                candidate.history != live_baseline.history
                                or candidate.trading[:number] != live_baseline.trading[:number]
                                or _init_manifest(
                                    candidate, maker_depth_multiplier, liquidity_profile,
                                    history_mode,
                                    background_role_allocation_policy=(
                                        background_role_allocation_policy
                                    ),
                                ) != manifest
                            ):
                                raise RuntimeError(
                                    "live physical branch changed consumed projection",
                                )
                            prior_network_sha = network_sha
                            network_sha = write_physical_ledger(
                                physical_world, root / "private-live-physical-ledger.jsonl",
                            )
                            after_boundary = _live_boundary(
                                manager, entrant, manifest, completed_decisions, root,
                            )
                            if after_boundary != before_boundary:
                                raise RuntimeError("live physical branch changed matching state")
                            live_receipt = {
                                "version": live_operator_protocol.VERSION,
                                "request": live_physical_operator.request,
                                "authenticated_response_sha256":
                                    live_physical_operator.response_sha256,
                                "command": asdict(physical_shock),
                                "before": before_boundary, "after": after_boundary,
                                "baseline_ledger_sha256": prior_network_sha,
                                "candidate_ledger_sha256": network_sha,
                                "prefix_truth_sha256": physical_world.prefix_truth_sha256,
                                "prefix_public_sha256": physical_world.prefix_public_sha256,
                            }
                            _write_private(
                                root / "private-live-operator-receipt.json", live_receipt,
                            )
                            if physical_fact_grant is not None:
                                fact_session = fact_protocol.bind_accepted_fact(
                                    physical_fact_grant, physical_shock, live_receipt,
                                    live_physical_operator,
                                )
                            world = candidate
                            actual_world_model = PHYSICAL_DIRECTOR_VERSION
                            public_digest = sha256(_canonical({
                                "history": [asdict(view) for view in world.history],
                                "trading": [asdict(view) for view in world.trading],
                            })).hexdigest()
                        if (
                            operator_sample is not None
                            and not manager._store._connection.in_transaction
                        ):
                            operator_sample.sample(
                                "market", market_completed=len(latencies),
                                decisions_completed=completed_decisions,
                            )
                        if experimental_phase_progress and (number % 30 == 0):
                            require_idle_transaction(manager)
                            progress("matching_window_milestone")
                    if pacer is not None:
                        require_idle_transaction(manager)
                        pacer.finish()
                    formal_finished = time.perf_counter()
                    formal_seconds = formal_finished - started
                    active_window = None
                    progress("terminal_finalize_started")
                    if operator_sample is not None:
                        operator_sample.sample(
                            "finalizing", market_completed=len(latencies),
                            decisions_completed=completed_decisions,
                        )
                    advance_verified(manager, manifest.duration_ticks)
                    fingerprint, scores, evaluation_error, liquidation = _score(
                        manager, formal_tick_offset,
                    )
                    if product is not None:
                        from marketworld.participants.service import OpenOrderNotFoundError
                        _, mark = manager.get_run(RUN_ID).value_portfolio(ENTRANT)
                        final_own: list[dict[str, Any]] = []
                        for oid in sorted(product_order_ids):
                            try:
                                order = asdict(manager.own_order(entrant, "entrant:" + oid))
                            except OpenOrderNotFoundError:
                                continue
                            order["order_id"] = oid
                            final_own.append(order)
                        final_fill_rows = []
                        for _ in range(64):
                            final_page = manager.fills(
                                entrant, fill_sequence, fill_index, limit=256,
                            )
                            for terminal_fill in final_page.fills:
                                data = asdict(terminal_fill)
                                data["order_id"] = data["order_id"].removeprefix("entrant:")
                                final_fill_rows.append(data)
                            fill_sequence, fill_index = (
                                final_page.next_sequence, final_page.next_trade_index
                            )
                            if not final_page.has_more:
                                break
                        else:
                            raise RuntimeError("terminal private fill feed not caught up")
                        product_final = {
                            "mode": product.mode, "research_only": True,
                            "score_eligible": False, "ranking_eligible": False,
                            "completed_rounds": completed_decisions, "liquidated": False,
                            "valuation": asdict(mark), "own_orders": final_own,
                            "final_receipts": prior, "final_unseen_fills": final_fill_rows,
                            "final_fill_cursor": [fill_sequence, fill_index],
                            "status": "independent-market-replay-verified",
                            "note": "Actual last-trade/initial marks; no forced liquidation, "
                                    "no official ranking.",
                        }
                    matching_seconds = time.perf_counter() - started
                    checkpoint_skipped = False
                    try:
                        manager.checkpoint_run(RUN_ID)
                        checkpoint_terminal_written = True
                    except CheckpointSizeBudgetError:
                        if experimental_history:
                            raise
                        checkpoint_skipped = True
                    head = manager._store.timeline_head_sequence(RUN_ID)
                del manager, run
                finalize_seconds = time.perf_counter() - formal_finished
            if experimental_phase_progress:
                # Standalone reference run has no earlier sealed actions. Audit
                # actual committed action rows after closing the matching writer,
                # before sealing removes them. Never infer count from head/logs.
                with closing(sqlite3.connect(
                    db.resolve().as_uri() + "?mode=ro", uri=True,
                )) as diagnostic:
                    prefix = diagnostic.execute(
                        "SELECT last_sequence FROM sealed_prefix WHERE run_id=?", (RUN_ID,),
                    ).fetchone()
                    durable_head = diagnostic.execute(
                        "SELECT head_sequence FROM runs WHERE run_id=?", (RUN_ID,),
                    ).fetchone()
                    durable_actions = diagnostic.execute(
                        "SELECT COUNT(*) FROM timeline WHERE run_id=? AND event_type IN "
                        "('submit_order','cancel_order')", (RUN_ID,),
                    ).fetchone()[0]
                    if ((prefix[0] if prefix is not None else 0) != diagnostic_genesis_prefix
                        or durable_head != (head,)
                        or durable_actions != totals["background_submitted"]
                        + totals["background_cancelled"] + totals["entrant_actions"]):
                        raise RuntimeError("preseal committed action diagnostic differs")
                progress("matching_committed", committed_hot_submit_cancel_actions=durable_actions,
                         committed_head_sequence=head,
                         genesis_only_prefix=diagnostic_genesis_prefix,
                         count_scope="read-only committed hot SQL rows, matched to live receipts; "
                                     "independent replay not yet completed")
            _check_budget(root, construction_started, budget)
            seal_started = time.perf_counter()
            with profiler.measure("seal_and_independent_replay"):
                if operator_sample is not None:
                    operator_sample.sample("sealing")
                compaction = None
                replay_world = world
                if experimental_terminal_copy_seal:
                    evidence_db = root / "market-sealed-candidate.sqlite3"
                    expected_copy_manifest = _init_manifest(
                        world, maker_depth_multiplier, liquidity_profile, history_mode,
                    )
                    expected_roster = frozenset(
                        item.participant_id for item in expected_copy_manifest.participants
                    )

                    def prepare_candidate(store: _HybridReadStore) -> None:
                        store.arm_verified_action_counts(RUN_ID, expected_roster, ENTRANT)

                    def audit_candidate(store: _HybridReadStore, manager: RunManager) -> None:
                        # Same complete verified economic audit, on candidate's
                        # single independent recovery in the pinned snapshot.
                        audited = _audit_recovered_economic(
                            store, manager, world, expected_copy_manifest, history_mode, 0, totals,
                            checkpoint_layout, True,
                        )
                        if audited != (fingerprint, scores, evaluation_error, liquidation):
                            raise RuntimeError("economic trial independent copy replay differs")

                    progress("copy_seal_started")
                    terminal_copy_report = build_terminal_copy_candidate(
                        db, evidence_db, RUN_ID, codec=range_codec,
                        check_budget=lambda: _check_budget(root, construction_started, budget),
                        prepare_candidate_recovery=prepare_candidate,
                        audit_candidate_recovered=audit_candidate,
                        phase_progress=progress,
                    )
                    if (
                        terminal_copy_report.get("verified") is not True
                        or terminal_copy_report.get("source_unchanged") is not True
                        or terminal_copy_report.get("head_sequence") != head
                        or terminal_copy_report.get("state_fingerprint") != fingerprint
                    ):
                        raise RuntimeError("economic terminal copy seal differs")
                    progress("independent_replay_matched")
                else:
                    progress("seal_started")
                    seal = seal_hybrid_hot(
                        db, RUN_ID, through_sequence=head, codec=range_codec,
                        omit_chain_hashes=True, compact_hex_identifiers=True,
                        reference_trade_order_ids=True,
                    )
                    if seal.get("verified") is not True:
                        raise RuntimeError("economic trial sealing failed")
                    progress("seal_verified", sealed_through=seal["sealed_through"],
                             sealed_head_sequence=seal["head_sequence"],
                             sealed_blocks=seal["new_blocks"])
                    compaction = None
                    if compact_terminal_storage:
                        if operator_sample is not None:
                            operator_sample.sample("compacting")
                        progress("compaction_started")
                        compaction = asdict(compact_completed_hybrid(
                            db, RUN_ID, expected_head=head,
                            check_budget=lambda: _check_budget(root, construction_started, budget),
                        ))
                        progress(
                            "compaction_finished", fully_reclaimed=compaction["fully_reclaimed"],
                        )
                    if operator_sample is not None:
                        operator_sample.sample("verifying")
                    progress("independent_replay_started")
                    if research_schedule_version is not None:
                        from marketworld.scenarios.research_schedule import independently_regenerate
                        replay_world = independently_regenerate(world, root / "world-config.json",
                            root / "private-research-schedule.json")
                    if research_joint_version is not None:
                        from marketworld.scenarios.research_joint import verify_joint_manifest
                        replay_manifest = _init_manifest(
                            replay_world, maker_depth_multiplier, liquidity_profile, history_mode,
                            background_role_allocation_policy=background_role_allocation_policy,
                        )
                        verified_joint = verify_joint_manifest(
                            replay_world, joint_settings, replay_manifest.model_dump(mode="json"),
                            root / "private-research-joint.json", root / "market-manifest.json",
                            joint_version=research_joint_version,
                        )
                        if verified_joint != joint_proof:
                            raise RuntimeError("joint research commitment differs")
                    if isinstance(world, NetworkWorld):
                        if physical_shock is not None:
                            ledger_path = root / "private-network-ledger.jsonl"
                            if live_physical_operator is not None:
                                if live_baseline is None or live_receipt is None:
                                    raise RuntimeError("live acceptance evidence missing")
                                baseline_sha, baseline = verify_network_ledger(
                                    live_baseline, ledger_path,
                                )
                                if (
                                    baseline != live_baseline
                                    or baseline_sha != live_receipt["baseline_ledger_sha256"]
                                    or json.loads((root / "private-live-operator-receipt.json")
                                                  .read_text()) != live_receipt
                                    or live_receipt["before"] != live_receipt["after"]
                                    or sha256(b"".join((
                                        root / "public-window-evidence.jsonl"
                                    ).read_bytes().splitlines(keepends=True)[
                                        :live_operator_protocol.CUTOFF
                                    ]))
                                    .hexdigest() != live_receipt["before"][
                                        "consumed_public_log_sha256"
                                    ]
                                ):
                                    raise RuntimeError("retained live operator prefix differs")
                                ledger_path = root / "private-live-physical-ledger.jsonl"
                            replay_sha, regenerated_physical = verify_physical_ledger(
                                config, physical_shock, ledger_path,
                            )
                            replay_world = regenerated_physical._projection
                            if replay_world != world:
                                raise RuntimeError("regenerated physical projection differs")
                            if physical_fact_grant is not None:
                                if live_receipt is None or fact_evidence is None:
                                    raise RuntimeError("selective fact evidence missing")
                                retained = json.loads(
                                    (root / "private-physical-fact.json").read_text(),
                                )
                                if retained != fact_evidence:
                                    raise RuntimeError("retained selective fact differs")
                                verified_fact_packet = fact_protocol.verify_fact_evidence(
                                    physical_fact_grant, physical_shock, live_receipt, retained,
                                )
                        elif service_cost_research is not None:
                            replay_sha, regenerated_research = verify_research_service_ledger(
                                config, service_cost_research, root / "private-network-ledger.jsonl"
                            )
                            replay_world = regenerated_research._projection
                            if (
                                replay_world.summary != world.summary
                                or replay_world.history != world.history
                                or replay_world.trading != world.trading
                            ):
                                raise RuntimeError("regenerated research public projection differs")
                        else:
                            replay_sha, replay_world = verify_network_ledger(
                                world, root / "private-network-ledger.jsonl",
                            )
                        if replay_sha != network_sha:
                            raise RuntimeError("independent network ledger commitment differs")
                        network_recovery_verified = True
                    if _replay(
                        db, replay_world, maker_depth_multiplier, totals, liquidity_profile,
                        history_mode=history_mode,
                        expected_history=history_report if formal_tick_offset else None,
                        expected_market_tape_sha256=quote_digest.hexdigest() if intraday else None,
                        expected_checkpoint_layout=checkpoint_layout,
                        verified_count_fusion=experimental_verified_count_fusion,
                        background_role_allocation_policy=background_role_allocation_policy,
                    ) != (fingerprint, scores, evaluation_error, liquidation):
                        raise RuntimeError("economic trial independent replay differs")
                    progress("independent_replay_matched")
                if formal_tick_offset:
                    assert history_report is not None
                    history_report["recovery_verified"] = True
                if public_statements_http:
                    assert information_host is not None
                    verify_statements = (
                        NetworkStatementProjector(replay_world)
                        if isinstance(replay_world, NetworkWorld)
                        else FinancialStatementProjector(replay_world)
                    )
                    digest = sha256()
                    count = 0
                    for public in (*world.history, *world.trading):
                        statements = verify_statements.release(public)
                        count += len(statements)
                        digest.update(statement_release_bytes(public, statements))
                    summary = information_host.public_summary()
                    if (
                        summary["financial_statement_release_sha256"] != digest.hexdigest()
                        or summary["published_financial_statements"] != count
                    ):
                        raise RuntimeError("independent financial statement projection differs")
            seal_replay_seconds = time.perf_counter() - seal_started
        _check_budget(root, construction_started, budget)
        resource_samples = profiler.report()
        for resource, field, limit in (
            ("rss_bytes", "sampled_peak_rss_bytes", budget.rss_bytes),
            ("workspace_bytes", "sampled_peak_workspace_bytes", budget.workspace_bytes),
        ):
            observed = max(int(row.get(field) or 0) for row in resource_samples.values())
            if observed > limit:
                raise TrialBudgetExceeded(resource, observed, limit)
        ordered = sorted(latencies)
        storage = storage_profile(
            evidence_db, resource_samples,
            totals["background_submitted"] + totals["background_cancelled"]
            + totals["entrant_actions"] + (
                history_report["actions"]
                if formal_tick_offset and history_report is not None else 0
            ),
        )
        _check_budget(root, construction_started, budget)
        report = {
            "protocol": PROTOCOL, "status": "completed", "storage_engine": "v14-lab",
            **({
                "world_model": actual_world_model,
                "network_accounting": {
                    **world.summary, "ledger_sha256": network_sha,
                    "independent_recovery_verified": network_recovery_verified,
                },
            } if isinstance(world, NetworkWorld) else {}),
            **({
                "research_only": True,
                "score_eligible": False,
                "service_cost_research": service_cost_research,
                "research_world_model": actual_world_model,
                "research_diagnostic_metrics": scores,
            } if research_trial else {}),
            **({"service_market_composition": service_market_composition}
               if service_market_composition is not None else {}),
            **({"service_market_factorial": service_market_factorial}
               if service_market_factorial is not None else {}),
            "scenario": config.scenario, "companies": config.firms,
            "background_traders": config.background_traders,
            "background_group_traders": background_group_traders,
            "maker_depth_multiplier": maker_depth_multiplier,
            "maker_policy": maker_policy,
            "maker_quote_anchor_policy": maker_quote_anchor_policy,
            "willingness_policy": willingness_policy,
            "background_role_allocation_policy": background_role_allocation_policy,
            "liquidity_profile": liquidity_profile,
            "background_uses_public_sentiment": enable_public_sentiment,
            "trade_days": config.trading_days, "decision_windows": completed_decisions,
            "history_basis": (
                "120 continuous predecessor exchange days, matched OHLCV; no account reset"
                if formal_tick_offset else
                "120 separate predecessor exchange days, matched OHLCV; formal exchange reset"
                if history_mode == "traded-v1" else
                "120 actual economic days; public reference marks, not traded OHLC"
            ),
            "history_mode": history_mode, "traded_prehistory": history_report,
            "formal_tick_offset": formal_tick_offset,
            "public_information_http": (
                information_host.public_summary() if information_host is not None else None
            ),
            "paced": pacer is not None, "timing": timing_evidence(),
            "public_projection_sha256": public_digest,
            "state_fingerprint": fingerprint, "recovery_verified": True,
            "checkpoint_skipped": checkpoint_skipped,
            "independent_metrics": None if research_trial else scores,
            **({
                "checkpoint_layout": checkpoint_layout,
                "experimental_checkpoint_cadence": {
                    "scope": "formal_advances_and_terminal",
                    "due_automatic": checkpoint_expected_count,
                    "committed_automatic": checkpoint_committed_count,
                    "terminal_written": checkpoint_terminal_written,
                },
            } if experimental_history else {}),
            **({
                "experimental_large_background_groups": True,
                "experimental_durability": {"synchronous": "FULL", "journal_mode": "delete"},
            } if experimental_large_background_groups else {}),
            **({"experimental_verified_count_fusion": True}
               if experimental_verified_count_fusion else {}),
            **({"experimental_phase_progress": True} if experimental_phase_progress else {}),
            "evaluation_error": evaluation_error, "terminal_liquidation": liquidation,
            "database_bytes": evidence_db.stat().st_size,
            "storage_profile": storage,
            "terminal_compaction": compaction,
            **({
                "experimental_terminal_copy_seal": True,
                "terminal_copy_seal": terminal_copy_report,
                "retained_authoritative_database_bytes": db.stat().st_size,
                "retained_candidate_database_bytes": evidence_db.stat().st_size,
                "retained_total_workspace_before_report_bytes": workspace_size(root),
            } if experimental_terminal_copy_seal else {}),
            "range_codec": range_codec,
            "wall_seconds": time.perf_counter() - construction_started,
            "genesis_seconds": genesis_seconds, "matching_and_decisions_seconds": matching_seconds,
            "window_p50_ms": statistics.median(latencies),
            "window_p95_ms": ordered[(95 * len(ordered) + 99) // 100 - 1],
            "window_p99_ms": ordered[(99 * len(ordered) + 99) // 100 - 1],
            "resource_samples": resource_samples,
            "observed_resource_budget": asdict(budget),
            **totals,
        }
        if intraday:
            report["market_windows"] = len(latencies)
            report["market_quote_tape_sha256"] = quote_digest.hexdigest()
        if product is not None:
            from marketworld.evaluation.unified_research_scoring import audit_market_snapshot
            from marketworld.scenarios.product_research import VERSION as PRODUCT_VERSION
            product_world, journal = product.verify_projection(replay_world, verified_fact_packet)
            report["public_projection_sha256"] = sha256(_canonical({
                "history": [asdict(view) for view in product_world.history],
                "trading": [asdict(view) for view in product_world.trading],
            })).hexdigest()
            proof = audit_market_snapshot(root, product_world, manifest, report)
            product_proof = {"journal": journal, "market": proof["provenance"]}
            assert product_final is not None
            product.terminal_view = product_final
            _write_private(root / "participant-result.json", product_final)
            diagnostic = proof["research_report"]
            for key in ("independent_metrics", "terminal_liquidation",
                        "research_diagnostic_metrics", "evaluation_error"):
                report.pop(key, None)
            report.update({
                "status": "research-completed", "research_only": True,
                "score_eligible": False, "ranking_eligible": False,
                "product_version": PRODUCT_VERSION, "product_mode": product.mode,
                "product_proof": product_proof,
                **({"exam_commitment": {**product.exam_plan.public_commitment(),
                                        "launch_edition_sha256": product.launch_edition_sha256},
                    "exam_invocation": product.exam_invocation}
                   if product.exam_plan is not None else {}),
                "research_metrics": diagnostic["marked_curve_diagnostic"],
                "research_terminal_liquidation": diagnostic["terminal_execution"],
                "research_evaluation_error": diagnostic.get("marked_curve_error"),
                **({"physical_command": asdict(physical_shock),
                    "live_operator_receipt": live_receipt}
                   if physical_shock is not None else {}),
                **({"private_physical_fact_evidence": fact_evidence}
                   if physical_fact_grant is not None else {}),
            })
        if isinstance(decide, HTTPDecisionBridge):
            if operator_sample is not None:
                operator_sample.sample("awaiting_terminal_ack")
            # Market completion and independent retained replay are verified;
            # keep the listener open for negotiated terminal acknowledgement.
            terminal_started = time.perf_counter()
            report["http_terminal_acknowledged"] = decide.finish(
                completed_decisions,
                check_ack_budget=lambda required: _check_terminal_ack_budget(
                    root, construction_started, budget, required,
                ),
            )
            if product is not None and not report["http_terminal_acknowledged"]:
                if product.mode in ("benchmark-rehearsal", "scripted-exam-demo"):
                    raise RuntimeError("benchmark rehearsal requires actual terminal ACK")
                report["status"] = "research-market-completed-no-terminal-ack"
            if product is not None:
                report["participant_terminal_delivery_confirmed"] = report[
                    "http_terminal_acknowledged"
                ]
            report["http_terminal_ack_seconds"] = time.perf_counter() - terminal_started
            _check_budget(root, construction_started, budget)
            report["wall_seconds"] = time.perf_counter() - construction_started
        progress("final_report_ready")
        if experimental_phase_progress:
            _check_budget(root, construction_started, budget)
            report["wall_seconds"] = time.perf_counter() - construction_started
        if product is not None:
            if (root / "report.json").exists() or (root / "report.json").is_symlink():
                raise ValueError("official report forbidden in product research")
            _write_private(root / "product-research-report.json", report)
        elif physical_director_trial:
            from marketworld.evaluation.unified_research_scoring import audit_market_snapshot
            proof = audit_market_snapshot(root, world, manifest, report)
            diagnostic = proof["research_report"]
            for key in ("independent_metrics", "terminal_liquidation",
                        "research_diagnostic_metrics", "evaluation_error"):
                report.pop(key, None)
            report.update({
                "status": "research-completed", "research_only": True,
                "score_eligible": False, "ranking_eligible": False,
                "physical_director_trial_version": PHYSICAL_DIRECTOR_VERSION,
                "physical_command": asdict(physical_shock) if physical_shock is not None else None,
                **({"live_operator_version": live_operator_protocol.VERSION,
                    "live_operator_receipt": live_receipt}
                   if live_physical_operator is not None else {}),
                "research_metrics": diagnostic["marked_curve_diagnostic"],
                "research_terminal_liquidation": diagnostic["terminal_execution"],
                "research_evaluation_error": diagnostic.get("marked_curve_error"),
                "physical_tape_audit": proof["provenance"],
                **({"private_physical_fact_evidence": fact_evidence}
                   if physical_fact_grant is not None else {}),
            })
            if (root / "report.json").exists() or (root / "report.json").is_symlink():
                raise ValueError("official report forbidden in physical director research")
            _write_private(root / "physical-research-report.json", report)
        elif paced_research_plan is not None:
            from marketworld.evaluation.unified_intraday_snapshot import audit_paced_market_snapshot
            from marketworld.scenarios.paced_research_contract import (
                CLOCK_MODE,
                MANIFEST_FILE,
                PROFILE,
                REPORT_SCHEMA,
                VERSION,
                paced_manifest,
                validate_paced_report,
            )
            replay_paced_world = generate_world(config)
            if replay_paced_world != world:
                raise RuntimeError("independent paced world regeneration differs")
            replay_paced_manifest = _init_manifest(
                replay_paced_world, maker_depth_multiplier, liquidity_profile, history_mode,
                background_role_allocation_policy=background_role_allocation_policy,
            )
            verified_paced_proof = paced_manifest(
                paced_research_plan, replay_paced_manifest.model_dump(mode="json"), public_digest,
            )
            if verified_paced_proof != paced_proof or json.loads(
                (root / MANIFEST_FILE).read_text(encoding="utf-8")
            ) != paced_proof:
                raise RuntimeError("independently regenerated paced provenance differs")
            report.pop("independent_metrics", None)
            report.pop("terminal_liquidation", None)
            report.pop("evaluation_error", None)
            report.update({
                "status": "research-completed", "research_only": True,
                "score_eligible": False, "ranking_eligible": False,
                "paced_research_version": VERSION, "paced_research_profile": PROFILE,
                "paced_research_report_schema": REPORT_SCHEMA,
                "paced_edition_plan": paced_research_plan.identity(),
                "paced_edition_plan_sha256": paced_research_plan.commitment,
                "paced_edition_manifest": paced_proof,
                "world_model": DEFAULT_WORLD_MODEL, "real_time_qualified": False,
                "research_clock_provenance": {
                    "clock_mode": CLOCK_MODE,
                    "actual_wall_elapsed_seconds": time.perf_counter()-construction_started,
                    "external_transport": "operator-recorded-process",
                    "transcript_sha256": paced_transcript_digest.hexdigest(),
                    "market_windows": len(latencies), "decision_windows": completed_decisions,
                    "real_time_qualified": False, "ranking_eligible": False,
                    "nominal_formal_seconds": 3600,
                },
            })
            paced_audit = audit_paced_market_snapshot(
                root, replay_paced_world, replay_paced_manifest, report,
            )
            value = paced_audit["valuation"]
            report.update(
                research_decision_close_metrics=value["decision_close_mark_curve"],
                research_decision_close_error=value["decision_close_mark_error"],
                research_market_time_metrics=value["market_time_mark_curve"],
                research_market_time_error=value["market_time_mark_error"],
                research_terminal_liquidation=value["terminal_execution"],
                research_formal_cadence=value["formal_cadence"],
                research_paced_audit_provenance=paced_audit["provenance"],
            )
            validate_paced_report(paced_research_plan, report)
            if (root / "report.json").exists() or (root / "report.json").is_symlink():
                raise ValueError("official report forbidden in paced research")
            _write_private(root / "research-report.json", report)
        elif native_paced_research_plan is not None:
            from marketworld.evaluation.native_intraday_snapshot import (
                audit_native_paced_market_snapshot,
            )
            from marketworld.scenarios.native_paced_research_contract import (
                CLOCK_MODE,
                DECISION_CLOCK_SCHEMA,
                PROFILE,
                REPORT_SCHEMA,
                VERSION,
                native_clock_properties,
                native_paced_manifest,
                validate_native_timing,
            )
            replay_paced_world = generate_world(config)
            if replay_paced_world != world:
                raise RuntimeError("independent paced world regeneration differs")
            replay_paced_manifest = _init_manifest(
                replay_paced_world, maker_depth_multiplier, liquidity_profile, history_mode,
                background_role_allocation_policy=background_role_allocation_policy,
            )
            verified_paced_proof = native_paced_manifest(
                native_paced_research_plan, replay_paced_manifest.model_dump(mode="json"),
                public_digest,
            )
            if verified_paced_proof != paced_proof or json.loads(
                (root / "private-paced-edition.json").read_text(encoding="utf-8")
            ) != paced_proof:
                raise RuntimeError("independently regenerated paced provenance differs")
            report.pop("independent_metrics", None)
            report.pop("terminal_liquidation", None)
            report.pop("evaluation_error", None)
            report.update({
                "status": "research-completed", "research_only": True,
                "score_eligible": False, "ranking_eligible": False,
                "paced_research_version": VERSION, "paced_research_profile": PROFILE,
                "paced_research_report_schema": REPORT_SCHEMA,
                "paced_edition_plan": native_paced_research_plan.identity(),
                "paced_edition_plan_sha256": native_paced_research_plan.commitment,
                "paced_edition_manifest": paced_proof,
                "world_model": DEFAULT_WORLD_MODEL, "real_time_qualified": False,
                "research_clock_provenance": {
                    "clock_mode": CLOCK_MODE,
                    "decision_clock_schema": DECISION_CLOCK_SCHEMA,
                    **native_clock_properties(), "sleeper": "time.sleep",
                    "actual_unpatched_clock_verified": True,
                    "formal_monotonic_elapsed_seconds": (
                        pacer.snapshot()["observed_formal_seconds"] if pacer else None
                    ),
                    "formal_perf_counter_elapsed_seconds": formal_seconds,
                    "decision_clock_sha256": native_clock_digest.hexdigest(),
                    "actual_wall_elapsed_seconds": time.perf_counter()-construction_started,
                    "external_transport": "operator-recorded-process",
                    "transcript_sha256": paced_transcript_digest.hexdigest(),
                    "market_windows": len(latencies), "decision_windows": completed_decisions,
                    "real_time_qualified": False, "ranking_eligible": False,
                    "nominal_formal_seconds": 3600,
                },
            })
            try:
                validate_native_timing(report, final=False)
                paced_audit = audit_native_paced_market_snapshot(
                    root, replay_paced_world, replay_paced_manifest, report,
                )
            except BaseException:
                # Private only: retain the exact unqualified draft for hash commitment.
                _write_private(root / "private-native-failed-draft-report.json", report)
                raise
            value = paced_audit["valuation"]
            report.update(
                research_decision_close_metrics=value["decision_close_mark_curve"],
                research_decision_close_error=value["decision_close_mark_error"],
                research_market_time_metrics=value["market_time_mark_curve"],
                research_market_time_error=value["market_time_mark_error"],
                research_terminal_liquidation=value["terminal_execution"],
                research_formal_cadence=value["formal_cadence"],
                research_paced_audit_provenance=paced_audit["provenance"],
            )
            if paced_audit.get("real_time_qualified") is not True:
                raise ValueError("independent native replay did not qualify actual timing")
            report["real_time_qualified"] = True
            native_clock_report = report["research_clock_provenance"]
            assert isinstance(native_clock_report, dict)
            native_clock_report["real_time_qualified"] = True
            report["wall_seconds"] = time.perf_counter() - construction_started
            native_clock_report["actual_wall_elapsed_seconds"] = report["wall_seconds"]
            validate_native_timing(report, final=True)
            _check_budget(root, construction_started, budget)
            if (root / "report.json").exists() or (root / "report.json").is_symlink():
                raise ValueError("official report forbidden in paced research")
            _write_private(root / "research-report.json", report)
        elif research_edition_plan is not None:
            from marketworld.evaluation.unified_research_scoring import audit_market_snapshot
            from marketworld.scenarios.research_edition_contract import (
                EDITION_VERSION,
                REPORT_SCHEMA,
                edition_manifest,
                validate_quarantined_payload,
            )
            # The runtime independently replayed retained market and economic
            # evidence above. Bind its sealed state to the new research scorer,
            # not the old 181-period diagnostic or legacy liquidation view.
            proof = audit_market_snapshot(root, world, manifest, report)
            diagnostic = proof["research_report"]
            report.pop("independent_metrics", None)
            report.pop("terminal_liquidation", None)
            report.pop("research_diagnostic_metrics", None)
            report.pop("evaluation_error", None)
            report.update({
                "status": "research-completed", "research_only": True,
                "score_eligible": False, "ranking_eligible": False,
                "research_edition_version": EDITION_VERSION,
                "research_edition_profile": research_edition_plan.profile,
                "research_report_schema": REPORT_SCHEMA,
                "research_edition_plan": research_edition_plan.identity(),
                "research_edition_plan_sha256": research_edition_plan.commitment,
                "world_model": actual_world_model,
                "research_metrics": diagnostic["marked_curve_diagnostic"],
                "research_terminal_liquidation": diagnostic["terminal_execution"],
                "research_evaluation_error": diagnostic.get("marked_curve_error"),
            })
            if research_schedule_version is not None:
                from marketworld.scenarios.research_schedule import eligibility_diagnostic
                report.update(
                    research_schedule_version=research_schedule_version,
                    research_schedule_commitment=schedule_proof,
                    research_schedule_regeneration_verified=True,
                    research_eligibility=eligibility_diagnostic(world),
                    research_joint_version=research_joint_version,
                    research_joint_manifest=verified_joint,
                    research_joint_manifest_verified=True,
                )
            manifest_path = root / "private-unified-edition.json"
            if json.loads(manifest_path.read_text(encoding="utf-8")) != unified_manifest:
                raise RuntimeError("unified edition commitment modified")
            if edition_manifest(
                research_edition_plan, manifest.model_dump(mode="json"), public_digest,
            ) != unified_manifest:
                raise RuntimeError("unified edition source or market provenance differs")
            report["research_edition_manifest"] = unified_manifest
            validate_quarantined_payload(research_edition_plan, report)
            if (root / "report.json").exists() or (root / "report.json").is_symlink():
                raise ValueError("official report forbidden in unified research edition")
            _write_private(root / "research-report.json", report)
        elif research_schedule_version is not None:
            from marketworld.scenarios.research_schedule import eligibility_diagnostic
            report["status"] = "research-completed"
            report["research_schedule_version"] = research_schedule_version
            report["research_schedule_commitment"] = schedule_proof
            report["research_schedule_regeneration_verified"] = True
            report["research_eligibility"] = eligibility_diagnostic(world)
            report["research_metrics"] = report.pop("independent_metrics")
            report["research_terminal_liquidation"] = report.pop("terminal_liquidation")
            if research_joint_version is not None:
                report["research_joint_version"] = research_joint_version
                report["research_joint_manifest"] = verified_joint
                report["research_joint_manifest_verified"] = True
            _write_private(root / "research-report.json", report)
        else:
            _write_private(root / "report.json", report)
        if operator_sample is not None:
            operator_sample.sample("report_written")
        return report
    except BaseException as exc:
        if operator_sample is not None:
            operator_sample.sample("failed")
        failure = {
            "status": "failed", "error_type": type(exc).__name__,
            **({
                "research_only": True,
                "score_eligible": False,
                "service_cost_research": service_cost_research,
                "world_model": actual_world_model,
            } if research_trial else {}),
            **({"service_market_composition": service_market_composition}
               if service_market_composition is not None else {}),
            **({"service_market_factorial": service_market_factorial}
               if service_market_factorial is not None else {}),
            "completed_windows": completed_decisions if intraday else len(latencies),
            **({"completed_market_windows": len(latencies),
                "completed_decisions": completed_decisions} if intraday else {}),
            "totals": totals,
            "wall_seconds": time.perf_counter() - construction_started,
            "resource_samples": profiler.report(), "observed_resource_budget": asdict(budget),
            "timing": timing_evidence(),
            "public_information_http": (
                information_host.public_summary() if information_host is not None else None
            ),
        }
        if product is not None:
            failure.update(research_only=True, score_eligible=False, ranking_eligible=False,
                           product_mode=product.mode)
        if physical_director_trial:
            failure.update(research_only=True,score_eligible=False,ranking_eligible=False,
                           physical_director_trial_version=PHYSICAL_DIRECTOR_VERSION)
        if paced_research_plan is not None:
            failure.update(research_only=True,score_eligible=False,ranking_eligible=False,
                           paced_edition_plan_sha256=paced_research_plan.commitment,
                           real_time_qualified=False)
        if native_paced_research_plan is not None:
            failure.update(research_only=True, score_eligible=False, ranking_eligible=False,
                           paced_edition_plan_sha256=native_paced_research_plan.commitment,
                           real_time_qualified=False)
        if research_edition_plan is not None:
            failure.update(research_only=True, score_eligible=False, ranking_eligible=False,
                           research_edition_plan_sha256=research_edition_plan.commitment)
        if experimental_terminal_copy_seal:
            failure["experimental_terminal_copy_seal"] = True
        if experimental_verified_count_fusion:
            failure["experimental_verified_count_fusion"] = True
        if experimental_phase_progress:
            failure["experimental_phase_progress"] = True
        if experimental_history:
            failure["experimental_checkpoint_cadence"] = {
                "scope": "formal_advances_and_terminal",
                "due_automatic": checkpoint_expected_count,
                "committed_automatic": checkpoint_committed_count,
                "terminal_written": checkpoint_terminal_written,
            }
        if experimental_large_background_groups:
            failure["experimental_large_background_groups"] = True
        if isinstance(exc, PacingBoundaryMissed):
            failure["timing_failure"] = exc.detail()
        elif isinstance(exc, PacingClockError):
            failure["timing_failure"] = {"window": active_window, "stage": "monotonic_clock"}
        elif isinstance(exc, HTTPReadyTimeout):
            failure["timing_failure"] = {"window": None, "stage": "http_entrant_readiness_timeout"}
        elif isinstance(exc, TerminalAckBudgetInsufficient):
            failure["timing_failure"] = {
                "window": None, "stage": "http_terminal_ack_budget_insufficient",
                "remaining_wall_seconds": exc.remaining, "required_wall_seconds": exc.required,
            }
        elif isinstance(exc, HTTPTerminalAckTimeout):
            failure["timing_failure"] = {"window": None, "stage": "http_terminal_ack_timeout"}
        elif isinstance(exc, DecisionTimeout):
            failure["timing_failure"] = {
                "window": active_window, "stage": "external_decision_timeout",
                "decision_budget_seconds": decision_limit,
                "observed_seconds_including_timeout_cleanup": (
                    None if decision_started is None else time.perf_counter() - decision_started
                ),
            }
        if isinstance(exc, TrialBudgetExceeded):
            failure["budget_exceeded"] = {
                "resource": exc.resource, "observed": exc.observed, "limit": exc.limit,
            }
        _write_private(root / "failure.json", failure)
        raise


def cash_baseline(request: dict[str, Any]) -> str:
    return json.dumps({
        "protocol": PROTOCOL, "round": request["round"],
        "observed_revision": request["observation"]["market_revision"], "actions": [],
    })


def verify_terminal_copy_trial(root: Path) -> dict[str, Any]:
    """Explicit offline standalone verification, never typed/matrix admission."""
    root = root.resolve(strict=True)
    original_inputs: dict[str, bytes] = {}

    def load_private(name: str) -> Any:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("terminal copy evidence requires regular operator-owned files")
        with path.open("rb") as stream:
            raw = stream.read(8 * MIB + 1)
        if len(raw) > 8 * MIB:
            raise ValueError("terminal copy metadata exceeds budget")
        original_inputs[name] = raw
        return json.loads(raw)

    report = load_private("report.json")
    config_payload = load_private("world-config.json")
    if not isinstance(report, dict) or not isinstance(config_payload, dict):
        raise ValueError("terminal copy metadata differs")
    config = WorldConfig(**config_payload)
    if (
        report.get("status") != "completed" or report.get("recovery_verified") is not True
        or report.get("protocol") != PROTOCOL or report.get("storage_engine") != "v14-lab"
        or report.get("world_model", DEFAULT_WORLD_MODEL) != DEFAULT_WORLD_MODEL
        or report.get("history_mode") != "reference" or report.get("formal_tick_offset") != 0
        or config.windows_per_day != 6
        or report.get("checkpoint_layout") != EQUITY_HISTORY_CHECKPOINT_COMPRESSION
        or report.get("experimental_verified_count_fusion") is not True
        or report.get("experimental_phase_progress") is not True
        or report.get("experimental_terminal_copy_seal") is not True
        or report.get("experimental_large_background_groups") is not True
        or report.get("background_group_traders") not in (128, 256)
        or report.get("experimental_durability")
        != {"synchronous": "FULL", "journal_mode": "delete"}
        or report.get("terminal_compaction") is not None
        or report.get("public_information_http") is not None
        or report.get("timing", {}).get("mode") != "fast-forward"
        or report.get("timing", {}).get("transport") != "process"
        or report.get("decision_windows") != config.trading_days * config.windows_per_day
        or report.get("companies") != config.firms
        or report.get("background_traders") != config.background_traders
        or report.get("trade_days") != config.trading_days
        or report.get("scenario") != config.scenario
        or report.get("checkpoint_skipped") is not False
    ):
        raise ValueError("report is not a completed standalone terminal copy experiment")
    cadence = report.get("experimental_checkpoint_cadence")
    if (
        not isinstance(cadence, dict) or cadence.get("terminal_written") is not True
        or type(cadence.get("due_automatic")) is not int or cadence["due_automatic"] < 0
        or cadence.get("committed_automatic") != cadence["due_automatic"]
    ):
        raise ValueError("terminal copy checkpoint cadence differs")
    copy = report.get("terminal_copy_seal")
    if (
        not isinstance(copy, dict)
        or any(copy.get(flag) is not True for flag in (
            "verified", "candidate_only", "candidate_compact", "source_retained",
            "source_unchanged", "exact_metadata_match", "exact_existing_blocks_match",
        ))
        or copy.get("authoritative_source") != "market.sqlite3"
        or copy.get("candidate_database") != "market-sealed-candidate.sqlite3"
        or copy.get("durability") != {"journal_mode": "delete", "synchronous": "FULL"}
    ):
        raise ValueError("terminal copy report lacks retained-file proof")
    depth = report.get("maker_depth_multiplier")
    liquidity = report.get("liquidity_profile")
    if type(depth) is not int or not 1 <= depth <= 16 or liquidity not in ("legacy", "notional-v1"):
        raise ValueError("terminal copy report has unsupported liquidity settings")
    world = generate_world(config)
    manifest = _init_manifest(world, depth, liquidity, "reference")
    if load_private("market-manifest.json") != manifest.model_dump(mode="json"):
        raise ValueError("terminal copy private manifest differs")
    projection = sha256(_canonical({
        "history": [asdict(view) for view in world.history],
        "trading": [asdict(view) for view in world.trading],
    })).hexdigest()
    if projection != report.get("public_projection_sha256"):
        raise ValueError("terminal copy public world projection differs")
    expected_result = (
        report.get("state_fingerprint"), report.get("independent_metrics"),
        report.get("evaluation_error"), report.get("terminal_liquidation"),
    )

    def prepare(store: _HybridReadStore) -> None:
        store.arm_verified_action_counts(
            RUN_ID, frozenset(item.participant_id for item in manifest.participants), ENTRANT,
        )

    def audit(store: _HybridReadStore, manager: RunManager) -> None:
        recovered = _audit_recovered_economic(
            store, manager, world, manifest, "reference", 0, report,
            EQUITY_HISTORY_CHECKPOINT_COMPRESSION, True,
        )
        if _canonical(recovered) != _canonical(expected_result):
            raise ValueError("retained terminal copy score or count differs")

    for key in ("source_sha256", "candidate_sha256"):
        if not isinstance(copy.get(key), str) or len(copy[key]) != 64:
            raise ValueError("terminal copy database fingerprint missing")
    result = verify_retained_terminal_copy(
        root / "market.sqlite3", root / "market-sealed-candidate.sqlite3", RUN_ID,
        source_sha256=copy["source_sha256"], candidate_sha256=copy["candidate_sha256"],
        prepare_candidate_recovery=prepare, audit_candidate_recovered=audit,
    )
    for key in (
        "head_sequence", "state_fingerprint", "journal_digest", "journal_entry_count",
        "source_database_bytes", "candidate_database_bytes",
        "source_hot_submit_cancel_actions", "verified_locator_identities",
        "verified_sealed_fill_count",
    ):
        if result[key] != copy.get(key):
            raise ValueError("terminal copy retained verification differs from report")
    action_count = result["verified_locator_identities"]
    storage = report["storage_profile"]
    if (
        action_count != storage["durable_submit_cancel_actions"]
        or action_count != (
            report["background_submitted"] + report["background_cancelled"]
            + report["entrant_actions"]
        )
        or result["verified_sealed_fill_count"] != (
            report["background_fills_on_actions"] + report["entrant_fills_on_actions"]
        )
        or result["source_database_bytes"] != report["retained_authoritative_database_bytes"]
        or result["candidate_database_bytes"] != report["retained_candidate_database_bytes"]
        or result["candidate_database_bytes"] != report["database_bytes"]
        or result["candidate_database_bytes"] != storage["retained_database_bytes"]
    ):
        raise ValueError("terminal copy report count or retained storage differs")
    for name, before in original_inputs.items():
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("terminal copy report metadata changed during verification")
        with path.open("rb") as stream:
            if stream.read(8 * MIB + 1) != before:
                raise ValueError("terminal copy report metadata changed during verification")
    return {
        **result, "status": "verified_terminal_copy", "standalone_only": True,
        "independent_score_verified": report["evaluation_error"] is None,
        "durable_submit_cancel_actions": action_count,
        "retained_total_workspace_bytes": workspace_size(root),
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify-terminal-copy", action="store_true",
                        help="read-only verify an existing standalone terminal copy file pair")
    parser.add_argument("--scenario", choices=(
        "normal", "speculation", "supply_crisis", "information_noise", "transition",
    ), default="supply_crisis")
    parser.add_argument("--profile", choices=("phase4", "standard", "pressure", "extreme"),
                        default="phase4")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--world-model", choices=(DEFAULT_WORLD_MODEL, NETWORK_MODEL),
                        default=DEFAULT_WORLD_MODEL)
    parser.add_argument("--service-cost-research", choices=("elevated", "severe"),
                        help="research-only V2 cost regime, not score-eligible")
    parser.add_argument(
        "--service-market-composition", choices=(SERVICE_MARKET_COMPOSITION,),
        help="research-only matched market composition; no official score",
    )
    parser.add_argument(
        "--service-market-factorial", choices=(SERVICE_MARKET_FACTORIAL,),
        help="explicit factorial research profile; all arms reject official score",
    )
    transport = parser.add_mutually_exclusive_group()
    transport.add_argument("--entrant-command", help="trusted command as a JSON string array")
    transport.add_argument("--http-entrant-session", type=Path,
                           help="new operator-private file for the loopback entrant session")
    parser.add_argument("--http-ready-timeout", type=float, default=30.0)
    parser.add_argument("--decision-timeout", type=float,
                        help="whole external decision deadline in seconds")
    parser.add_argument("--timing-mode", choices=(
        "fast-forward", "paced-standard", "paced-accelerated", "paced-intraday", "budgeted",
    ), default="fast-forward")
    groups = parser.add_mutually_exclusive_group()
    groups.add_argument("--background-group-traders", type=int, default=16, choices=range(1, 65))
    groups.add_argument(
        "--experimental-background-group-traders", type=int, choices=(128, 256),
        help="unpromoted reference-history background transaction experiment",
    )
    parser.add_argument("--maker-depth-multiplier", type=int, default=1, choices=range(1, 17))
    parser.add_argument("--maker-policy", choices=("legacy", "inventory-v1"), default="legacy")
    parser.add_argument(
        "--maker-quote-anchor-policy", choices=MAKER_QUOTE_ANCHOR_POLICIES,
        default=DEFAULT_MAKER_QUOTE_ANCHOR,
        help="experimental research opt-in; default preserves accepted maker behavior",
    )
    parser.add_argument(
        "--background-role-allocation-policy", choices=BACKGROUND_ROLE_ALLOCATION_POLICIES,
        default=DEFAULT_BACKGROUND_ROLE_ALLOCATION,
        help="experimental research opt-in; default preserves accepted role allocation",
    )
    parser.add_argument(
        "--willingness-policy", choices=WILLINGNESS_POLICIES,
        default=DEFAULT_WILLINGNESS_POLICY,
        help="experimental research opt-in; default preserves accepted price-taking",
    )
    parser.add_argument("--history-mode", choices=("reference", "traded-v1", HISTORY_MODE),
                        default="reference")
    parser.add_argument("--public-info-http", action="store_true",
                        help="serve authenticated released public information on loopback")
    parser.add_argument("--public-statements-http", action="store_true",
                        help="opt in to detailed T+2 statements via --public-info-http")
    parser.add_argument("--liquidity-profile", choices=("legacy", "notional-v1"), default="legacy")
    parser.add_argument("--no-public-sentiment", action="store_true")
    parser.add_argument("--no-terminal-compaction", action="store_true",
                        help="retain reusable SQLite pages for a paired diagnostic run")
    parser.add_argument("--experimental-verified-count-fusion", action="store_true",
                        help="opt-in verified action count projection (reference equity lab only)")
    parser.add_argument("--experimental-terminal-copy-seal", action="store_true",
                        help="retain hot authority and separate verified compact candidate")
    parser.add_argument("--experimental-phase-progress", action="store_true",
                        help="private diagnostic phase milestones (reference equity lab only)")
    parser.add_argument("--experimental-equity-checkpoints", action="store_true",
                        help="opt in to the unpromoted append-only equity checkpoint layout")
    parser.add_argument("--range-codec", choices=("zstd-3", "zstd-5", "zstd-9", "zstd-19"),
                        default="zstd-19")
    parser.add_argument("--max-wall-seconds", type=int)
    parser.add_argument("--max-rss-mib", type=int, default=1024)
    parser.add_argument("--max-workspace-mib", type=int, default=1024)
    args = parser.parse_args(argv)
    if args.verify_terminal_copy:
        if (
            args.entrant_command or args.http_entrant_session
            or args.experimental_terminal_copy_seal
        ):
            parser.error("terminal copy verification is read-only; do not supply an entrant")
        try:
            verified = verify_terminal_copy_trial(args.output)
        except (
            OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError, sqlite3.Error,
        ):
            parser.error("retained terminal copy verification failed")
        print(json.dumps(verified, indent=2, allow_nan=False))
        return
    companies, background, days = {
        "phase4": (12, 50, 30), "standard": (20, 100, 30),
        "pressure": (50, 500, 60), "extreme": (100, 1000, 60),
    }[args.profile]
    config = WorldConfig(
        args.seed, args.scenario, firms=companies, background_traders=background,
        trading_days=days, real_seconds=days * 120,
        windows_per_day=24 if args.timing_mode == "paced-intraday" else 6,
    )
    try:
        timing = TrialTiming(args.timing_mode, args.decision_timeout)
        if args.experimental_terminal_copy_seal and (
            not args.entrant_command or args.http_entrant_session is not None
            or not args.experimental_equity_checkpoints
            or not args.experimental_verified_count_fusion
            or not args.experimental_phase_progress
            or args.experimental_background_group_traders is None
            or args.world_model != DEFAULT_WORLD_MODEL or args.history_mode != "reference"
            or timing.mode != "fast-forward" or args.no_terminal_compaction
            or args.public_info_http or args.public_statements_http
        ):
            raise ValueError(
                "terminal copy seal requires explicit v1 reference fused lab process mode",
            )
        if (args.experimental_verified_count_fusion or args.experimental_phase_progress) and not (
            args.experimental_equity_checkpoints and args.history_mode == "reference"
        ):
            raise ValueError(
                "verified count fusion and phase progress require reference equity lab",
            )
        if (args.experimental_equity_checkpoints or args.experimental_background_group_traders
                is not None) and (
            args.world_model != DEFAULT_WORLD_MODEL or timing.mode != "fast-forward"
            or args.history_mode != "reference"
        ):
            raise ValueError(
                "experimental storage options require v1 fast-forward reference history",
            )
        if timing.mode == "paced-intraday" and (
            not args.public_info_http or args.profile not in ("phase4", "standard")
        ):
            raise ValueError("intraday mode requires --public-info-http and phase4 or standard")
        nominal = timing.nominal_formal_seconds(config.trading_days * config.windows_per_day)
        default_wall = 900
        if nominal is not None:
            default_wall += int(nominal)
        elif timing.mode == "budgeted":
            assert timing.decision_budget_seconds is not None
            default_wall += int(config.trading_days * config.windows_per_day
                                * timing.decision_budget_seconds)
        budget = TrialBudget(
            default_wall if args.max_wall_seconds is None else args.max_wall_seconds,
            args.max_rss_mib * MIB, args.max_workspace_mib * MIB,
        )
        if nominal is not None and budget.wall_seconds <= nominal:
            raise ValueError("trial wall budget must allow paced duration plus setup and replay")
    except ValueError as exc:
        parser.error(str(exc))

    def execute(decide: DecisionProvider) -> dict[str, Any]:
        return run_economic_trial(
            config, args.output, decide,
            background_group_traders=(args.experimental_background_group_traders
                                      or args.background_group_traders), budget=budget,
            experimental_large_background_groups=args.experimental_background_group_traders
            is not None,
            maker_depth_multiplier=args.maker_depth_multiplier,
            maker_policy=args.maker_policy, liquidity_profile=args.liquidity_profile,
            maker_quote_anchor_policy=args.maker_quote_anchor_policy,
            willingness_policy=args.willingness_policy,
            background_role_allocation_policy=args.background_role_allocation_policy,
            history_mode=args.history_mode, enable_public_sentiment=not args.no_public_sentiment,
            compact_terminal_storage=not args.no_terminal_compaction,
            range_codec=args.range_codec, timing=timing,
            public_information_http=args.public_info_http,
            public_statements_http=args.public_statements_http,
            http_ready_timeout=args.http_ready_timeout,
            world_model=args.world_model,
            service_cost_research=args.service_cost_research,
            service_market_composition=args.service_market_composition,
            service_market_factorial=args.service_market_factorial,
            experimental_verified_count_fusion=args.experimental_verified_count_fusion,
            experimental_phase_progress=args.experimental_phase_progress,
            experimental_terminal_copy_seal=args.experimental_terminal_copy_seal,
            operator_progress=os.environ.get(PROGRESS_ENV) == "1",
            checkpoint_layout=(EQUITY_HISTORY_CHECKPOINT_COMPRESSION
                               if args.experimental_equity_checkpoints
                               else RESERVATION_HISTORY_CHECKPOINT_COMPRESSION),
        )

    if args.http_entrant_session is not None:
        session = args.http_entrant_session.resolve()
        if session.is_relative_to(args.output.resolve()):
            parser.error("HTTP entrant session file must be outside the trial evidence directory")
        if not 0 < args.http_ready_timeout <= 300:
            parser.error("HTTP entrant readiness timeout must be within 0..300 seconds")
        session.parent.mkdir(parents=True, exist_ok=True)
        with HTTPDecisionBridge(timing.decision_budget_seconds or 30.0) as bridge:
            # Operator-owned handoff file. Only the new file gets the
            # run-scoped credential; no token is written to the trial report.
            fd = os.open(session, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump({
                    "protocol": PROTOCOL, "url": bridge.url, "entrant_token": bridge.token,
                    "readiness_timeout_seconds": args.http_ready_timeout,
                }, stream, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                report = execute(bridge)
            finally:
                # The handoff is run-scoped, never a durable result. If a hard
                # stop prevents cleanup, the listener credential still expires.
                try:
                    session.unlink(missing_ok=True)
                except OSError:
                    pass
    elif args.entrant_command or timing.externally_budgeted:
        # The no-trade comparator also traverses real external deadlines in
        # timed modes; it does not receive an in-process timing exemption.
        command = json.loads(args.entrant_command) if args.entrant_command else [
            # Use the running interpreter, including the portable Windows
            # embedded runtime; the trusted comparator cannot assume PATH Python.
            sys.executable, "-I", "-S", "-c",
            "import json,sys\nfor line in sys.stdin:\n"
            " r=json.loads(line)\n"
            " print(json.dumps({'protocol':r['protocol'],'round':r['round'],"
            "'observed_revision':r['observation']['market_revision'],'actions':[]}),flush=True)",
        ]
        if (
            not isinstance(command, list) or not command
            or any(not isinstance(part, str) or not part for part in command)
        ):
            parser.error("--entrant-command requires a nonempty JSON string array")
        # The agent workspace is separate and the environment is sanitized.
        # This is a trusted local subprocess, NOT an OS-level sandbox.
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="economic-entrant-", dir=args.output.parent) as agent:
            with ProcessDecider(
                command, Path(agent), timing.decision_budget_seconds or 30.0,
                env=_agent_environment(Path(agent), {}),
            ) as decide:
                report = execute(decide)
    else:
        report = execute(cash_baseline)
    if args.experimental_terminal_copy_seal:
        report = {
            **report, "retained_total_workspace_after_report_bytes": workspace_size(args.output),
        }
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
