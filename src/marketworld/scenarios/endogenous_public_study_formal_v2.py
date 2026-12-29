"""Private in-process Endogenous Public Study v2 formal engine.

Strict externally admitted matched H/H0 genesis, unchanged bound engine
advancement and paid settlement. Actual H D5 physical branch is compared to
the precommit; actual H0 D5 absence never manufactures a physical branch.
Only explicitly supplied typed hold decisions are accepted. No HTTP/LLM/rank.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.runs.experiment import FeeBoundExperimentConfig, RunStatus
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios import background_market_carry_actor_research as actor
from marketworld.scenarios.endogenous_policy import EndogenousPolicy
from marketworld.scenarios.public_study_cohort_v2 import (
    PreparedPublicStudyGenesisV2, PublicStudyNullEconomy, PublicStudyNullStimulus,
)
from marketworld.scenarios.stimulus_projection import StimulusProjectionV1
from marketworld.scenarios.economic_trial import EconomicDecision
from marketworld.scenarios.bound_fee_history_writer import verify_fee_bound_continuous_history
from marketworld.scenarios.bound_formal_engine import (
    DECISIONS, OFFSET, WINDOWS, AppliedDecision, BoundFormalEngine, DurableCut, FormalFinal,
    FormalWindow, canonical,
)
from marketworld.scenarios.carry_actor_refresh_evidence import verify_carry_actor_refresh_order
from marketworld.scenarios.economic_trial import _specs
from marketworld.scenarios.economic_world import PublicSentiment
from marketworld.scenarios.nominal_physical_adapter import NominalPhysicalAdapterV1, NominalPhysicalBranchV1
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.hybrid_writer import _HybridWriteStore

VERSION = "endogenous-public-study-hold-formal-v2"


@dataclass(frozen=True, slots=True)
class StudyNullControlBoundary:
    """Actual matched end-D5 H0 exchange cut, NOT physical acceptance."""
    cut: DurableCut
    market_window: int
    completed_decisions: int
    state_fingerprint: str
    has_physical_command: bool = False


class EndogenousPublicStudyFormalEngineV2(BoundFormalEngine):
    """Opt-in externally admitted study arm, not a product/default launcher."""

    def __init__(
        self, manager: RunManager, prepared: PreparedPublicStudyGenesisV2,
        principals: Mapping[str, ParticipantPrincipal], entrant: ParticipantPrincipal,
        sentiment: PublicSentiment, history_report: Mapping[str, Any],
        private_physical_path: Path | None, *, check_budget: Callable[[], None],
        endogenous: EndogenousPolicy,
    ) -> None:
        if type(prepared) is not PreparedPublicStudyGenesisV2:
            raise ValueError("exact prepared endogenous study hold arm required")
        context, adapter, roster = prepared.fee, prepared.economy, prepared.roster
        arm = prepared.arm
        if (arm.kind not in ("H0", "H")
                or prepared.cohort.arm(arm.nominal.material.slot, arm.kind) != arm):
            raise ValueError("endogenous study arm differs from externally admitted slot")
        if (type(context) is not PreparedFeeExecution
                or (arm.has_physical and (type(adapter) is not NominalPhysicalAdapterV1
                                          or adapter.core_sha256 != arm.commitment))
                or (not arm.has_physical and (type(adapter) is not PublicStudyNullEconomy or adapter.arm is not arm))
                or context.expected_economic_plan_sha256 != arm.commitment
                or context.expected_actual_source_sha256 != arm.source_lock_sha256
                or prepared.verified_runtime.lock_sha256 != arm.source_lock_sha256
                or any(getattr(prepared.verified_runtime, field) != value for field, value in (
                    ("source_commit", arm.artifacts.source_commit),
                    ("source_tree", arm.artifacts.source_tree),
                    ("source_zip_sha256", arm.artifacts.source_zip_sha256),
                    ("host_wheel_sha256", arm.artifacts.host_wheel_sha256),
                    ("runtime_hash_lock_sha256", arm.artifacts.runtime_hash_lock_sha256),
                ))):
            raise ValueError("endogenous study hold formal engine requires exact installed source and arm fee binding")
        if (arm.has_physical and (private_physical_path is None or private_physical_path.exists())
                or not arm.has_physical and private_physical_path is not None):
            raise ValueError("H requires new physical ledger path; H0 actual absence")
        stimulus = prepared.stimulus()
        if ((arm.has_physical and type(stimulus) is not StimulusProjectionV1)
                or (not arm.has_physical and type(stimulus) is not PublicStudyNullStimulus)
                or stimulus._adapter is not adapter or stimulus._last != 0
                or stimulus._branch is not None or stimulus._fact_origin is not None):
            raise ValueError("endogenous study hold formal engine requires exact fresh progressive stimulus")
        manifest = context.genesis()
        world = adapter.baseline()
        config = context.config
        run_id = config.run_id
        run = manager.get_run(run_id)
        store = manager._store
        if (type(config) is not FeeBoundExperimentConfig or config != run.config
                or not isinstance(store, _HybridWriteStore)
                or store._connection.in_transaction
                or store._connection.execute("PRAGMA user_version").fetchone()[0] != 14
                or run.status is not RunStatus.RUNNING or run.current_tick != OFFSET
                or config.duration_ticks != OFFSET + WINDOWS + 1
                or config.seed != world.config.seed or config.fee_bps != world.config.fee_bps
                or config.instruments != _specs(world, "continuous-v1")
                or type(entrant) is not ParticipantPrincipal
                or entrant.participant_id != ENTRANT or entrant.run_id != run_id
                or stimulus._run_id != run_id):
            raise ValueError("endogenous study hold formal engine requires exact live bound history and committed world")
        declared = {p.participant_id: p for p in manifest.participants}
        if (declared[ENTRANT].cash_minor != world.config.initial_participant_cash_minor
                or entrant.scopes != frozenset(declared[ENTRANT].scopes)):
            raise ValueError("endogenous study hold formal entrant differs from committed genesis")
        roster, principals = tuple(roster), dict(principals)
        industries = {f.symbol: f.industry for f in world.firms}
        listed_shares = {f.symbol: f.shares for f in world.firms}
        if (type(endogenous) is not EndogenousPolicy or endogenous._reports_only
                or endogenous._shares != listed_shares
                or endogenous.audit_record() != history_report.get("endogenous_actor_audit")
                or endogenous.report_digest
                != history_report.get("actor_history", {}).get("as_of_report_digest")):
            raise ValueError("endogenous formal continuation requires exact live historical audit")
        if (set(principals) != {a.participant_id for a in roster}
                or any(type(p) is not ParticipantPrincipal or p.run_id != run_id
                       or p.participant_id != pid or p.scopes != frozenset(declared[pid].scopes)
                       for pid, p in principals.items())):
            raise ValueError("endogenous study hold formal background principals differ from committed genesis")
        check_budget()
        verified = verify_fee_bound_continuous_history(
            store, context, ENTRANT, world.history, roster, history_report,
            industries=industries, listed_shares=listed_shares,
            endogenous_profile=True,
        )
        if (verified.prefix.head_sequence != store.timeline_head_sequence(run_id)
                or verified.prefix.state_fingerprint != stream_state_fingerprint(run)):
            raise ValueError("actual endogenous study hold historical state differs from independent boundary")
        independent_sentiment = PublicSentiment(24)
        for public in world.history:
            independent_sentiment.update(public)
        if (type(sentiment) is not PublicSentiment or sentiment.windows_per_day != 24
                or any(getattr(sentiment, field) != getattr(independent_sentiment, field)
                       for field in ("_position", "_signals", "_seen", "_corrected"))):
            raise ValueError("endogenous study hold formal sentiment differs from exact actual history")
        # The qualified base helper implementation is used unchanged. These
        # casts mark the explicitly validated structural adapter interface
        # (next_public, branch, write_branch, bind_accepted_branch, own_fact);
        # no arbitrary callback or legacy Plan is accepted. H0 overrides
        # branch-required closure and never calls the shock branch helpers.
        self._study_arm = arm
        self._study_adapter = adapter
        self._study_stimulus = stimulus
        self._manager, self._store = manager, store
        self._context, self._adapter = context, cast(Any, adapter)
        self._stimulus = cast(Any, stimulus)
        self._run_id = run_id
        self._roster, self._principals = roster, principals
        self._entrant, self._sentiment = entrant, sentiment
        self._endogenous = endogenous
        self._industries = industries
        self._private_physical_path = cast(Path, private_physical_path)
        self._check_budget = check_budget
        self._completed_windows = 0
        self._completed_decisions = 0
        self._pending: FormalWindow | None = None
        self._published = False
        self._poisoned = False
        self._finished = False
        self._used_orders: set[str] = set()
        self._prior_closes: dict[str, actor.PriorTradedClose] = {}
        self._prior_close_bytes = b""
        self._role_sizing_audit: dict[str, dict[str, int]] = {}
        self._branch: NominalPhysicalBranchV1 | None = None
        self._hold_count = 0
        self._null_control_boundary: StudyNullControlBoundary | None = None
        self._entrant_initial_cash = declared[ENTRANT].cash_minor
        self._last_cut = self._cut()

    @property
    def is_control(self) -> bool:
        return True

    @property
    def requires_positive_paid_research_gate(self) -> bool:
        """Explicit real control zero fills/paid, not known B0 positive-paid gate."""
        return False

    @property
    def null_control_boundary(self) -> StudyNullControlBoundary | None:
        """Private matched H0 cut; never a fake physical acceptance receipt."""
        return self._null_control_boundary

    def apply_decision(self, decision_bytes: bytes) -> AppliedDecision:
        """Refuse nonempty H/H0 BEFORE any durable mutation or parent apply."""
        pending = self._pending
        if pending is None or not self._published or pending.decision_round is None:
            raise RuntimeError("endogenous study hold decision requires exact published designated window")
        self._require_cut(pending.cut)
        if type(decision_bytes) is not bytes:
            raise ValueError("actual explicit typed endogenous study hold bytes required")
        validated = EconomicDecision.model_validate_json(decision_bytes)
        if (validated.round != pending.decision_round or validated.observed_revision != pending.cut.revision
                or validated.actions):
            raise ValueError("endogenous study H/H0 requires exact explicitly empty current decision")
        # Parent revalidates exact original bytes and performs actual action
        # application. Never replace a bad control action with an empty list.
        result = super().apply_decision(decision_bytes)
        if self.is_control:
            if validated.actions or result.receipts or result.apply_cut != result.origin_cut:
                self._poisoned = True
                raise RuntimeError("explicit hold changed actual durable exchange")
            self._hold_count += 1
        return result

    def _close_window(self) -> None:
        if self._study_arm.has_physical:
            # Same actual accepted D5 physical cut, unchanged before/after
            # exchange, exact branch and conditional D6 fact as qualified helper.
            super()._close_window()
            if (self._completed_windows >= 144 and (
                    self._branch is None or self._branch.candidate_ledger_sha256
                    != self._study_arm.nominal.shocked_ledger_sha256)):
                self._poisoned = True
                raise RuntimeError("actual D5 H physical ledger differs from frozen study arm")
            return
        # H0 only: a genuine absence of physical command. Do not call a
        # physical constructor, manufacture a branch or emit a fake receipt.
        pending = self._pending
        assert pending is not None
        self._poisoned = True
        self._completed_windows = pending.market_window
        if self._branch is not None or type(self._study_stimulus) is not PublicStudyNullStimulus:
            raise RuntimeError("null control unexpectedly has physical state")
        if self._completed_windows == 144:
            if self._completed_decisions != 36 or self._null_control_boundary is not None:
                raise RuntimeError("H0 matched D5 boundary requires exactly 36 actual decisions")
            cut = self._cut()
            self._null_control_boundary = StudyNullControlBoundary(
                cut, self._completed_windows, self._completed_decisions,
                stream_state_fingerprint(self._manager.get_run(self._run_id)),
            )
            if self._cut() != cut:
                raise RuntimeError("null-control matched boundary changed actual exchange")
        self._pending = None
        self._published = False
        self._last_cut = self._cut()
        self._check_budget()
        self._poisoned = False

    def _require_control_cash_only(self) -> None:
        if not self.is_control:
            return
        account = self._manager.get_run(self._run_id).account(ENTRANT)
        if (self._hold_count != DECISIONS or self._used_orders
                or account.cash_minor != self._entrant_initial_cash or account.reserved_cash_minor
                or any(account.positions.values()) or any(account.reserved_positions.values())
                or account.fee_remainder):
            raise RuntimeError("actual explicit hold control changed entrant cash/positions/carry")

    def finalize_exchange(self) -> FormalFinal:
        """Actual terminal advance; independent sealed hold/paid proof still mandatory."""
        self._require_cut(self._last_cut)
        self._require_control_cash_only()
        if self._study_arm.has_physical:
            result = super().finalize_exchange()
            self._require_control_cash_only()
            return result
        if (self._study_arm.kind != "H0" or self._pending is not None
                or self._completed_windows != WINDOWS or self._completed_decisions != DECISIONS
                or self._branch is not None or self._null_control_boundary is None):
            raise RuntimeError("incomplete actual H0 null-control formal horizon")
        self._check_budget()
        self._poisoned = True
        self._manager.advance_run(self._run_id, OFFSET + WINDOWS + 1)
        cut = self._cut()
        run = self._manager.get_run(self._run_id)
        if cut.logical_tick != OFFSET + WINDOWS + 1 or run.status is not RunStatus.COMPLETED:
            raise RuntimeError("actual H0 terminal state differs")
        self._require_control_cash_only()
        schedule = verify_carry_actor_refresh_order(
            self._store, self._run_id, self._roster, self._context.config.seed,
            OFFSET + WINDOWS, prefix_only=False,
        )
        result = FormalFinal(
            cut, stream_state_fingerprint(run), canonical(schedule),
            canonical(self._role_sizing_audit),
        )
        if self._cut() != cut:
            raise RuntimeError("H0 terminal schedule evidence changed actual durable cut")
        self._finished = True
        self._last_cut = cut
        self._check_budget()
        self._poisoned = False
        return result
