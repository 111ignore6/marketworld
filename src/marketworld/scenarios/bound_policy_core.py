"""Private policy core and exact bound genesis preparation, not admission.

This module establishes one acyclic core -> fee manifest -> fee edition
identity. It performs no market or database I/O and creates no public runner.
Installed source verification and transport/admission gates remain distinct.
Never return private core/stimulus bytes in a participant-facing contract.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from hashlib import sha256
from typing import Any, Final

from marketworld.evaluation.intraday_bound_quote_risk_v2 import BoundQuoteRiskPolicyV2
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.participants.bound_fee_live_projection import SOURCE as LIVE_FEE_SOURCE
from marketworld.scenarios import background_market_carry_actor_research as actor
from marketworld.scenarios.economic_trial import RUN_ID, _specs
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.exam_stimulus import ExamStimulusPlan
from marketworld.scenarios.nominal_physical_adapter import (
    NominalPhysicalAdapterV1, physical_shock_sha256, prepare_nominal_physical_adapter,
)
from marketworld.scenarios.windows import ENTRANT, MAX_ACTIONS
from marketworld.scenarios.runtime_source_lock_v1 import (
    ExpectedRuntimeArtifactsV1, RuntimeArtifactsV1, RuntimeSourceAdmissionV1,
    verify_runtime_source_lock_v1,
)
from marketworld.scenarios.stimulus_projection import StimulusProjectionV1
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.v10_init import InitManifest


VERSION: Final = "marketworld-integrated-admission-v1"
PROFILE: Final = "nominal-physical-actor-carry-quote-risk-research-v1"
ENDOGENOUS_PROFILE: Final = "endogenous-public-value-v1"
ENDOGENOUS_ROLE_ALLOCATION: Final = "seeded-value-coverage-v1"
MAX_CORE_BYTES: Final = 65536
PRETERMINAL_READINESS_WAIT_SECONDS: Final = 1200
TERMINAL_ACK_BUDGET_SECONDS: Final = 5
HOST_WALL_BUDGET_SECONDS: Final = 1200


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def _hex64(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(ch in "0123456789abcdef" for ch in value)


def _json_unique(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate private policy core field")
        result[key] = value
    return result


def _nonfinite(value: str) -> Any:
    raise ValueError("nonfinite private policy core value")


def _risk() -> BoundQuoteRiskPolicyV2:
    return BoundQuoteRiskPolicyV2(120, 720, 4, 500, 4, 100)


def fixed_policy_record(profile: str = PROFILE) -> dict[str, Any]:
    """Select one frozen target row; the legacy default is byte-identical."""
    if type(profile) is not str or profile not in (PROFILE, ENDOGENOUS_PROFILE):
        raise ValueError("unsupported private policy profile")
    record: dict[str, Any] = {
        "clock": {
            "history_days": 120, "history_sessions_per_day": 1, "market_windows": 720,
            "decision_stride": 4, "decisions": 180, "decision_budget_seconds": 2,
            "preterminal_readiness_wait_seconds": PRETERMINAL_READINESS_WAIT_SECONDS,
            "terminal_ack_budget_seconds": TERMINAL_ACK_BUDGET_SECONDS,
            "host_wall_budget_seconds": HOST_WALL_BUDGET_SECONDS, "max_actions": MAX_ACTIONS,
            "nominal_market_period_seconds": 5, "nominal_decision_period_seconds": 20,
            "timing": "accelerated-no-real-window-wait", "terminal_logical_tick": 841,
        },
        "economy": {
            "version": "economic-network-accounting-v2-nominal-physical-v1-research",
            "adapter": "nominal-physical-adapter-v1", "physical_accept_logical_tick": 264,
            "own_fact_logical_tick": 265, "physical_effective_logical_tick": 313,
            "public_release_logical_tick": 361,
        },
        "actors": {
            "liquidity_profile": "notional-v1",
            "background_role_allocation_policy": "seeded-stratified-v1",
            "maker_policy": "inventory-v1",
            "maker_quote_anchor_policy": "reference-on-untraded-v1",
            "willingness_policy": "bounded-willingness-v1", "group_traders": 16,
            "actor_refresh_policy": "seeded-phase-permutation-v1", "refresh_activation_tick": 1,
            "history_role_sizing_policy": "fixed-lots-v1",
            "history_momentum_anchor_policy": "genesis-open-v1",
            "formal_role_sizing_policy": "role-notional-sizing-v1",
            "formal_momentum_anchor_policy": "prior-traded-close-v1",
            "formal_activation_tick": 121,
        },
        "fee": {
            "policy": ACCOUNT_CARRY_FEE_POLICY, "rate_bps": 5, "denominator": 10000,
            "reserve_rule": "unit-share-ceil-v1", "unit_lot": 1,
            "carry_scope": "account-all-sides-instruments-from-genesis-v1",
            "settlement_order": "durable-sequence-trade-index-v1",
            "manifest_schema_version": 2, "engine": "v14-lab",
        },
        "transport": {
            "aggregate_top_depth": True, "same_window_private_fill_pages": True,
            "own_paid_fee_remainder": True, "live_settlement_provenance": LIVE_FEE_SOURCE,
            "terminal_receipt": "terminal-receipt-v2",
            "terminal_failure_retention": "terminal-failure-private-v1",
        },
        "risk": asdict(_risk()),
        "ranking_eligible": False, "score_eligible": False,
    }
    if profile == ENDOGENOUS_PROFILE:
        record["actors"].update({
            "behavior_profile": ENDOGENOUS_PROFILE,
            "background_role_allocation_policy": ENDOGENOUS_ROLE_ALLOCATION,
            "maker_quote_anchor_policy": "observed-market-v1",
            "willingness_policy": "personal-reservation-or-observed-market-v1",
            "public_information": "strict-as-of-disclosure-cache-no-reference-or-private-ledger-v1",
            "report_cache_max_per_symbol": 20,
            "value_earnings_multipliers": [60, 90, 120],
            "value_trailing_income_horizons": [5, 10, 20],
            "value_margin_bps": [10, 30],
            "inventory_target_bps": [7500, 12500],
            "source_identity": "committed-installed-source-lock",
            "market_observation": "actual-book-and-trades-no-counterfactual-mark",
            "maker_half_spread_bps": [10, 100],
            "maker_print_recency_ticks": [4, 24],
            "maker_half_spread_ewma_numerator_weights": [3, 1],
            "maker_stale_widening_ratios": [[3, 2], [2, 1]],
            "sizing_scale": "personal-valuation-or-observed-market-v1",
            "passive_value_size_cap": "individual-inventory-target-gap-v1",
            "allocation_assets": "preserve-exact-seeded-notional-account-assets-v1",
            "converted_value_historical_lots": "original-seeded-lots-v1",
            "research_only": True,
        })
    return record


def fixed_world_config(seed: int) -> WorldConfig:
    return WorldConfig(seed=seed, scenario="normal", firms=20, background_traders=100,
                       history_days=120, trading_days=30, windows_per_day=24,
                       initial_participant_cash_minor=100_000_000, fee_bps=5,
                       real_seconds=3600, settlement="T+0")


@dataclass(frozen=True, slots=True)
class PolicyPlanCore:
    """Externally committed private bytes, no side effects or runner access."""
    core_bytes: bytes
    expected_core_sha256: str
    expected_source_lock_sha256: str
    expected_source_artifacts: ExpectedRuntimeArtifactsV1

    def __post_init__(self) -> None:
        self.record()

    def record(self) -> dict[str, Any]:
        if (type(self.core_bytes) is not bytes or not 0 < len(self.core_bytes) <= MAX_CORE_BYTES
                or not _hex64(self.expected_core_sha256)
                or not _hex64(self.expected_source_lock_sha256)
                or type(self.expected_source_artifacts) is not ExpectedRuntimeArtifactsV1
                or digest(self.core_bytes) != self.expected_core_sha256):
            raise ValueError("external private policy core commitment differs")
        raw = json.loads(self.core_bytes, object_pairs_hook=_json_unique, parse_constant=_nonfinite)
        if type(raw) is not dict or set(raw) != {
            "version", "profile", "world_config", "stimulus_manifest_sha256",
            "seed_commitment", "physical_shock_sha256", "nominal_baseline_ledger_sha256",
            "actual_source_lock_sha256", "source_artifacts", "policies",
        }:
            raise ValueError("private policy core schema differs")
        config = raw["world_config"]
        if type(config) is not dict or type(config.get("seed")) is not int:
            raise ValueError("private core world config invalid")
        profile = raw["profile"]
        target = {
            "version": VERSION, "profile": profile,
            "world_config": asdict(fixed_world_config(config["seed"])),
            "stimulus_manifest_sha256": raw["stimulus_manifest_sha256"],
            "seed_commitment": raw["seed_commitment"],
            "physical_shock_sha256": raw["physical_shock_sha256"],
            "nominal_baseline_ledger_sha256": raw["nominal_baseline_ledger_sha256"],
            "actual_source_lock_sha256": self.expected_source_lock_sha256,
            "source_artifacts": asdict(self.expected_source_artifacts),
            "policies": fixed_policy_record(profile),
        }
        if (any(not _hex64(target[key]) for key in (
            "stimulus_manifest_sha256", "seed_commitment", "physical_shock_sha256",
            "nominal_baseline_ledger_sha256",
        )) or canonical(target) != self.core_bytes):
            # Exact canonical bytes also distinguish numeric bool/float from int
            # and require all fixed fields, not equality across Python numerics.
            raise ValueError("private policy core unsupported profile or noncanonical bytes")
        return target

    @property
    def world_config(self) -> WorldConfig:
        return fixed_world_config(self.record()["world_config"]["seed"])

    def public_commitment(self) -> dict[str, Any]:
        """No raw seed, nonce, event schedule, command, grants or future truth."""
        return {
            "version": VERSION, "profile": self.record()["profile"],
            "core_sha256": self.expected_core_sha256,
            "seed_commitment": self.record()["seed_commitment"],
            "ranking_eligible": False, "score_eligible": False,
        }


def build_private_core_bytes(
    config: WorldConfig, stimulus: ExamStimulusPlan, *,
    nominal_baseline_ledger_sha256: str, source_lock_sha256: str,
    source_artifacts: ExpectedRuntimeArtifactsV1, profile: str = PROFILE,
) -> bytes:
    """Owner preparation helper. No source attestation or execution permission."""
    if (type(config) is not WorldConfig
            or canonical(asdict(config)) != canonical(asdict(fixed_world_config(config.seed)))
            or type(stimulus) is not ExamStimulusPlan or stimulus.seed != config.seed
            or stimulus.physical_command is None or stimulus.fact_grant is None
            or not any(event.kind == "correction" for event in stimulus.events)
            or not _hex64(nominal_baseline_ledger_sha256)
            or not _hex64(source_lock_sha256) or type(source_artifacts) is not ExpectedRuntimeArtifactsV1):
        raise ValueError("cannot construct unsupported private core")
    raw = canonical({
        "version": VERSION, "profile": profile, "world_config": asdict(config),
        "stimulus_manifest_sha256": stimulus.commitment, "seed_commitment": stimulus.seed_commitment,
        "physical_shock_sha256": physical_shock_sha256(stimulus.physical_command),
        "nominal_baseline_ledger_sha256": nominal_baseline_ledger_sha256,
        "actual_source_lock_sha256": source_lock_sha256, "source_artifacts": asdict(source_artifacts),
        "policies": fixed_policy_record(profile),
    })
    PolicyPlanCore(raw, digest(raw), source_lock_sha256, source_artifacts).record()
    return raw


def _regenerate(
    core: PolicyPlanCore, stimulus_bytes: bytes,
) -> tuple[NominalPhysicalAdapterV1, tuple[actor.BackgroundTrader, ...], FeePolicyInitManifestV2]:
    c = core.record()
    stimulus = ExamStimulusPlan.from_bytes(stimulus_bytes, c["stimulus_manifest_sha256"])
    config = core.world_config
    if (stimulus.seed != config.seed or stimulus.seed_commitment != c["seed_commitment"]
            or stimulus.physical_command is None or stimulus.fact_grant is None
            or not any(event.kind == "correction" for event in stimulus.events)
            or physical_shock_sha256(stimulus.physical_command) != c["physical_shock_sha256"]):
        raise ValueError("exact stimulus manifest differs from private core")
    adapter = prepare_nominal_physical_adapter(
        config, stimulus.physical_command, core_sha256=core.expected_core_sha256,
        expected_shock_sha256=c["physical_shock_sha256"],
        expected_baseline_ledger_sha256=c["nominal_baseline_ledger_sha256"],
    )
    world = adapter.baseline()
    specs = _specs(world, "continuous-v1")
    roster = actor.build_roster(
        specs, config.background_traders, config.seed, liquidity_profile="notional-v1",
        listed_shares={firm.symbol: firm.shares for firm in world.firms},
        background_role_allocation_policy=(
            ENDOGENOUS_ROLE_ALLOCATION if c["profile"] == ENDOGENOUS_PROFILE
            else "seeded-stratified-v1"
        ),
    )
    genesis = InitManifest.model_validate({
        "run_id": RUN_ID, "seed": config.seed, "duration_ticks": 841,
        "fee_bps": config.fee_bps, "equity_sample_interval_ticks": 1,
        "instruments": [asdict(i) for i in specs],
        "participants": [
            *(item.participant().model_dump(mode="json") for item in roster),
            {"participant_id": ENTRANT, "cash_minor": config.initial_participant_cash_minor},
        ],
        "events": [],
    })
    envelope = FeePolicyInitManifestV2(
        schema_version=2, fee_policy=ACCOUNT_CARRY_FEE_POLICY, genesis=genesis,
    )
    return adapter, roster, envelope


def regenerate_precommit_fee_bytes(
    core: PolicyPlanCore, stimulus_bytes: bytes,
) -> tuple[bytes, bytes]:
    """Operator precommit construction only, never a market initializer."""
    if type(core) is not PolicyPlanCore:
        raise ValueError("exact private policy core required")
    _, _, manifest = _regenerate(core, stimulus_bytes)
    edition = build_fee_execution_edition(
        manifest, economic_plan_sha256=core.expected_core_sha256,
        actual_source_sha256=core.expected_source_lock_sha256,
    )
    return canonical_manifest(manifest), canonical_edition(edition)


@dataclass(frozen=True, slots=True)
class PreparedPolicyGenesis:
    """Unadmitted exact private genesis inputs for future operator wiring."""
    core: PolicyPlanCore
    source_lock_bytes: bytes
    stimulus_bytes: bytes
    fee: PreparedFeeExecution
    economy: NominalPhysicalAdapterV1
    roster: tuple[actor.BackgroundTrader, ...]
    risk: BoundQuoteRiskPolicyV2
    verified_runtime: RuntimeSourceAdmissionV1

    def stimulus(self) -> StimulusProjectionV1:
        """One fresh operator-private progressive projection per actual launch."""
        return StimulusProjectionV1(
            self.economy, private_stimulus_bytes=self.stimulus_bytes,
            expected_stimulus_sha256=self.core.record()["stimulus_manifest_sha256"],
            expected_core_sha256=self.core.expected_core_sha256, run_id=self.fee.config.run_id,
        )


def prepare_policy_genesis(
    *, core_bytes: bytes, expected_core_sha256: str, expected_source_lock_sha256: str,
    source_lock_bytes: bytes, source_artifacts: RuntimeArtifactsV1,
    expected_source_artifacts: ExpectedRuntimeArtifactsV1,
    stimulus_bytes: bytes, manifest_bytes: bytes, expected_manifest_sha256: str,
    edition_bytes: bytes, expected_edition_sha256: str,
) -> PreparedPolicyGenesis:
    """Reconstruct exact frozen private genesis, not a live admission grant.

    Verifies actual installed source before generation or any exchange I/O.
    This is NOT a transport/score/product grant.
    """
    core = PolicyPlanCore(core_bytes, expected_core_sha256, expected_source_lock_sha256,
                          expected_source_artifacts)
    if (type(manifest_bytes) is not bytes or type(edition_bytes) is not bytes
            or not _hex64(expected_manifest_sha256) or not _hex64(expected_edition_sha256)
            or digest(manifest_bytes) != expected_manifest_sha256
            or digest(edition_bytes) != expected_edition_sha256):
        raise ValueError("externally frozen fee manifest/edition bytes differ")
    verified_runtime = verify_runtime_source_lock_v1(
        source_lock_bytes, expected_source_lock_sha256,
        artifacts=source_artifacts, expected_artifacts=expected_source_artifacts,
    )
    if (type(verified_runtime) is not RuntimeSourceAdmissionV1
            or verified_runtime.lock_sha256 != expected_source_lock_sha256
            or any(getattr(verified_runtime, field) != value
                   for field, value in asdict(expected_source_artifacts).items())):
        raise ValueError("actual installed-source verifier returned different identity")
    economy, roster, manifest = _regenerate(core, stimulus_bytes)
    edition = build_fee_execution_edition(
        manifest, economic_plan_sha256=core.expected_core_sha256,
        actual_source_sha256=core.expected_source_lock_sha256,
    )
    if canonical_manifest(manifest) != manifest_bytes or canonical_edition(edition) != edition_bytes:
        raise ValueError("regenerated bound manifest or fee edition differs")
    context = PreparedFeeExecution(
        manifest_bytes=manifest_bytes, edition_bytes=edition_bytes,
        expected_edition_sha256=expected_edition_sha256,
        expected_economic_plan_sha256=expected_core_sha256,
        expected_actual_source_sha256=expected_source_lock_sha256,
    )
    return PreparedPolicyGenesis(
        core, source_lock_bytes, stimulus_bytes, context, economy, roster, _risk(), verified_runtime,
    )
