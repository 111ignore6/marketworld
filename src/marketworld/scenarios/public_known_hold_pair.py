"""Explicit public-known H/H0 causal engineering pair, NOT a blind study.

One fixed public seed/stimulus from the already qualified B0 fixture. New
pair and arm identities, separately source-attested fee editions and true
absence of physical command/fact/release in H0. No market I/O in preparation.
This is not an exam/HTTP/LLM qualification, ranking or default product mode.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Final, Literal

from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.scenarios import background_market_carry_actor_research as actor
from marketworld.scenarios.bound_policy_core import canonical, digest, fixed_policy_record, fixed_world_config
from marketworld.scenarios.economic_trial import RUN_ID, _specs
from marketworld.scenarios.economic_world import PublicWindow, WorldConfig
from marketworld.scenarios.exam_stimulus import ExamStimulusPlan
from marketworld.scenarios.network_world import NetworkWorld, generate_nominal_physical_world, write_nominal_physical_ledger
from marketworld.scenarios.nominal_physical_adapter import NominalPhysicalAdapterV1, physical_shock_sha256
from marketworld.scenarios.runtime_source_lock_v1 import (
    ExpectedRuntimeArtifactsV1, RuntimeArtifactsV1, RuntimeSourceAdmissionV1,
    verify_runtime_source_lock_v1,
)
from marketworld.scenarios.stimulus_projection import StimulusOrigin, StimulusProjectionV1
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.v10_init import InitManifest

PAIR_VERSION: Final = "marketworld-public-known-hold-pair-v1"
ARM_VERSION: Final = "marketworld-public-known-hold-pair-arm-v1"
KNOWN_SEED: Final = 314159265
KNOWN_STIMULUS_SHA256: Final = "2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
KNOWN_BASELINE_LEDGER_SHA256: Final = "724450b8fdd4e2a32dea1196a6a2f71ffa2055a28e536a4cd5c55605028fd5f8"
KNOWN_B0_SOURCE_COMMIT: Final = "f6158007caf538964c08d5460d023205e730ce3a"
ArmKind = Literal["H", "H0"]


def _require(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def _hash(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _authored(raw: bytes) -> ExamStimulusPlan:
    plan = ExamStimulusPlan.from_bytes(raw, KNOWN_STIMULUS_SHA256)
    _require(plan.seed == KNOWN_SEED and plan.seed_visibility == "public-known-engineering"
             and plan.physical_command is not None and plan.fact_grant is not None
             and (plan.physical_command.accepted_after_day, plan.physical_command.effective_day,
                  plan.physical_command.release_day, plan.physical_command.release_window) == (5, 8, 10, 0)
             and (plan.fact_grant.release_day, plan.fact_grant.release_window) == (6, 0),
             "exact public-known B0 fixture differs")
    return plan


def build_public_known_hold_pair_bytes(stimulus_bytes: bytes, *, expected_source_lock_sha256: str,
                                       expected_artifacts: ExpectedRuntimeArtifactsV1,
                                       maker_center_plan_sha256: str | None = None) -> bytes:
    """Ex ante one fixed known seed; no seed generation or selecting outcomes."""
    plan = _authored(stimulus_bytes)
    _require(_hash(expected_source_lock_sha256) and type(expected_artifacts) is ExpectedRuntimeArtifactsV1
             and (maker_center_plan_sha256 is None or _hash(maker_center_plan_sha256)),
             "externally frozen actual pair runtime artifact identity required")
    command = plan.physical_command
    assert command is not None
    return canonical({
        "version": PAIR_VERSION, "public_known_seed": KNOWN_SEED,
        "source_lock_sha256": expected_source_lock_sha256, "source_artifacts": asdict(expected_artifacts),
        "prior_qualified_known_B0_source_commit": KNOWN_B0_SOURCE_COMMIT,
        "world_config": asdict(fixed_world_config(KNOWN_SEED)),
        "known_stimulus_sha256": KNOWN_STIMULUS_SHA256,
        "known_baseline_ledger_sha256": KNOWN_BASELINE_LEDGER_SHA256,
        "qualified_engine_policy_sha256": digest(canonical(fixed_policy_record())),
        "declarations": {
            **({"maker_center_plan_sha256": maker_center_plan_sha256,
                "actual_execution_scope": "H-maker-center-only-no-H0-rerun"}
                if maker_center_plan_sha256 is not None else {}),
            "paired_arms": ["H", "H0"], "explicit_empty_decisions_each": 180,
            "H_physical_command_sha256": physical_shock_sha256(command),
            "H0_physical_command": None, "H0_fact_grant": None, "H0_physical_public_announcement": False,
            "common_authored_public_events": [e.record() for e in plan.events],
            "H_D5": {"market_window": 144, "logical_tick": 264, "completed_decisions": 36},
            "H0_D5": "matched-null-cut-not-physical-acceptance",
            "H_fact_origin": {"market_window": 145, "logical_tick": 265, "decision_round": 37},
            "H_physical_effect": {"market_window": 193, "logical_tick": 313},
            "H_public_release": {"market_window": 241, "logical_tick": 361},
            "semantic_pre_effect_prefix_through_market_window": 192,
            "target_basket": {"typed_physical_target_kind": command.target_kind,
                              "typed_physical_target": command.target, "weights": "equal-ex-ante"},
            "primary_paid_vwap_days_pre": [3, 4, 5], "primary_paid_vwap_days_post": [10, 11, 12],
            "descriptive_effect_before_public_days": [8, 9],
            "descriptive_physical_effective_days": list(range(8, 18)),
            "descriptive_recovery_days": [18, 19, 20],
            "non_target_symbols": "all-other-issuers-equal-symbol-descriptive",
            "paid_vwap_aggregation": "actual-daily-notional-divided-by-paid-quantity-equal-day-equal-symbol-rational",
            "no_sign_forced_no_inference": True,
            "nominal_prelaunch_reference_materiality": "separate-record-no-selection",
            "no_common_paid_support": "unresolved-not-reference-imputed",
            "no_reroll": True, "no_HTTP": True, "no_LLM": True, "no_terminal_HTTP_ACK": True,
            "scope": "public-known-engineering-causal-pair-only",
            "ranking_eligible": False, "score_eligible": False, "full_hour": False,
        },
    })


@dataclass(frozen=True, slots=True)
class PublicKnownHoldPairV1:
    raw: bytes
    expected_sha256: str
    stimulus_bytes: bytes
    expected_source_lock_sha256: str
    expected_artifacts: ExpectedRuntimeArtifactsV1
    maker_center_plan_sha256: str | None = None

    def __post_init__(self) -> None:
        _require(digest(self.raw) == self.expected_sha256 and self.raw == build_public_known_hold_pair_bytes(
            self.stimulus_bytes, expected_source_lock_sha256=self.expected_source_lock_sha256,
            expected_artifacts=self.expected_artifacts,
            maker_center_plan_sha256=self.maker_center_plan_sha256,
        ), "actual externally frozen public-known pair differs")

    @property
    def config(self) -> WorldConfig:
        return fixed_world_config(KNOWN_SEED)

    def stimulus_plan(self) -> ExamStimulusPlan:
        return _authored(self.stimulus_bytes)

    def arm(self, kind: ArmKind) -> PublicKnownHoldArmV1:
        return PublicKnownHoldArmV1(self, kind)


@dataclass(frozen=True, slots=True)
class PublicKnownHoldArmV1:
    pair: PublicKnownHoldPairV1
    kind: ArmKind

    def __post_init__(self) -> None:
        _require(type(self.pair) is PublicKnownHoldPairV1 and type(self.kind) is str
                 and self.kind in ("H", "H0"), "exact public-known matched hold arm required")

    @property
    def has_physical(self) -> bool:
        return self.kind == "H"

    def record(self) -> dict[str, Any]:
        plan = self.pair.stimulus_plan()
        return {
            "version": ARM_VERSION, "pair_sha256": self.pair.expected_sha256,
            "arm_kind": self.kind, "public_known_seed": KNOWN_SEED,
            "physical_command": asdict(plan.physical_command) if self.has_physical and plan.physical_command else None,
            "fact_grant": asdict(plan.fact_grant) if self.has_physical and plan.fact_grant else None,
            "same_public_authored_events_sha256": digest(canonical([e.record() for e in plan.events])),
            "explicit_hold_only": True, "no_HTTP": True, "ranking_eligible": False, "score_eligible": False,
        }

    @property
    def commitment(self) -> str:
        return digest(canonical(self.record()))


@dataclass(frozen=True, slots=True)
class PublicKnownNullEconomy:
    arm: PublicKnownHoldArmV1

    def __post_init__(self) -> None:
        _require(type(self.arm) is PublicKnownHoldArmV1 and not self.arm.has_physical,
                 "H0 actual null adapter requires no physical command")

    def baseline(self) -> NetworkWorld:
        world = generate_nominal_physical_world(self.arm.pair.config)
        _require(world.ledger_sha256 == KNOWN_BASELINE_LEDGER_SHA256, "exact known nominal baseline differs")
        return world


class PublicKnownNullStimulus:
    """H0 genuine no physical action/fact/announcement; same authored due news."""
    def __init__(self, adapter: PublicKnownNullEconomy, run_id: str) -> None:
        _require(type(adapter) is PublicKnownNullEconomy and type(run_id) is str and bool(run_id),
                 "exact known null prepared arm/run required")
        self._adapter = adapter
        self._run_id = run_id
        self._world = adapter.baseline()
        self._authored = adapter.arm.pair.stimulus_plan().events
        self._last = 0
        self._branch = None
        self._fact_origin = None

    def next_public(self, market_window: int, logical_tick: int) -> PublicWindow:
        _require(type(market_window) is int and type(logical_tick) is int
                 and 1 <= market_window <= 720 and market_window == self._last + 1
                 and logical_tick == market_window + 120, "actual known H0 sequential bound window required")
        row = self._world.trading[market_window - 1]
        _require((row.day, row.window) == ((market_window - 1) // 24, (market_window - 1) % 24)
                 and not any(n.event_id.startswith("physical-director-") for n in row.news),
                 "known H0 unexpected physical announcement or chronology")
        due = tuple(e.news() for e in self._authored if 1 + 4 * (e.release_round - 1) == market_window)
        _require(not {n.event_id for n in due}.intersection(n.event_id for n in row.news),
                 "known H0 authored public event collision")
        self._last = market_window
        return replace(row, news=row.news + due)

    def own_fact(self, principal: ParticipantPrincipal, origin: StimulusOrigin) -> None:
        _require(type(principal) is ParticipantPrincipal and principal.run_id == self._run_id
                 and RunManager.OBSERVATION_SCOPE in principal.scopes
                 and type(origin) is StimulusOrigin and origin.market_window == self._last,
                 "H0 no-fact query must be exact actual own cut")
        return None


EconomyAdapter = NominalPhysicalAdapterV1 | PublicKnownNullEconomy


def _economy(arm: PublicKnownHoldArmV1) -> EconomyAdapter:
    if not arm.has_physical:
        return PublicKnownNullEconomy(arm)
    command = arm.pair.stimulus_plan().physical_command
    assert command is not None
    return NominalPhysicalAdapterV1(arm.pair.config, command, arm.commitment,
                                    physical_shock_sha256(command), KNOWN_BASELINE_LEDGER_SHA256)


def _genesis(arm: PublicKnownHoldArmV1) -> tuple[EconomyAdapter, tuple[actor.BackgroundTrader, ...],
                                               FeePolicyInitManifestV2]:
    adapter = _economy(arm)
    world = adapter.baseline()
    cfg = arm.pair.config
    specs = _specs(world, "continuous-v1")
    roster = actor.build_roster(specs, cfg.background_traders, cfg.seed,
        liquidity_profile="notional-v1", listed_shares={f.symbol: f.shares for f in world.firms},
        background_role_allocation_policy="seeded-stratified-v1")
    manifest = InitManifest.model_validate({
        "run_id": RUN_ID, "seed": cfg.seed, "duration_ticks": 841,
        "fee_bps": cfg.fee_bps, "equity_sample_interval_ticks": 1,
        "instruments": [asdict(spec) for spec in specs],
        "participants": [*(item.participant().model_dump(mode="json") for item in roster),
                         {"participant_id": ENTRANT, "cash_minor": cfg.initial_participant_cash_minor}],
        "events": [],
    })
    return adapter, roster, FeePolicyInitManifestV2(schema_version=2, fee_policy=ACCOUNT_CARRY_FEE_POLICY,
                                                    genesis=manifest)


def regenerate_known_hold_pair_fee_bytes(arm: PublicKnownHoldArmV1) -> tuple[bytes, bytes]:
    _require(type(arm) is PublicKnownHoldArmV1, "exact known hold arm required")
    _, _, manifest = _genesis(arm)
    edition = build_fee_execution_edition(manifest, economic_plan_sha256=arm.commitment,
                                          actual_source_sha256=arm.pair.expected_source_lock_sha256)
    return canonical_manifest(manifest), canonical_edition(edition)


@dataclass(frozen=True, slots=True)
class PreparedPublicKnownHoldGenesisV1:
    arm: PublicKnownHoldArmV1
    source_lock_bytes: bytes
    fee: PreparedFeeExecution
    economy: EconomyAdapter
    roster: tuple[actor.BackgroundTrader, ...]
    verified_runtime: RuntimeSourceAdmissionV1

    def stimulus(self) -> StimulusProjectionV1 | PublicKnownNullStimulus:
        if type(self.economy) is PublicKnownNullEconomy:
            return PublicKnownNullStimulus(self.economy, self.fee.config.run_id)
        assert type(self.economy) is NominalPhysicalAdapterV1
        return StimulusProjectionV1(self.economy, private_stimulus_bytes=self.arm.pair.stimulus_bytes,
            expected_stimulus_sha256=KNOWN_STIMULUS_SHA256, expected_core_sha256=self.arm.commitment,
            run_id=self.fee.config.run_id)

    def write_baseline(self, path: Path) -> str:
        result = write_nominal_physical_ledger(self.economy.baseline(), path)
        _require(result == KNOWN_BASELINE_LEDGER_SHA256, "actual known baseline write differs")
        return result


def prepare_known_hold_pair_genesis(
    pair: PublicKnownHoldPairV1, kind: ArmKind, *, source_lock_bytes: bytes,
    source_artifacts: RuntimeArtifactsV1, manifest_bytes: bytes, manifest_sha256: str,
    edition_bytes: bytes, edition_sha256: str,
) -> PreparedPublicKnownHoldGenesisV1:
    """Externally frozen source and arm-specific committed actual genesis, no DB."""
    _require(type(pair) is PublicKnownHoldPairV1 and (pair.maker_center_plan_sha256 is None or kind == "H")
             and _hash(manifest_sha256) and _hash(edition_sha256)
             and digest(manifest_bytes) == manifest_sha256 and digest(edition_bytes) == edition_sha256,
             "external exact known hold arm fee manifest/edition differs")
    verified = verify_runtime_source_lock_v1(source_lock_bytes, pair.expected_source_lock_sha256,
        artifacts=source_artifacts, expected_artifacts=pair.expected_artifacts)
    _require(type(verified) is RuntimeSourceAdmissionV1 and verified.lock_sha256 == pair.expected_source_lock_sha256
             and all(getattr(verified, k) == v for k, v in asdict(pair.expected_artifacts).items()),
             "actual installed known hold pair runtime identity differs")
    arm = pair.arm(kind)
    adapter, roster, manifest = _genesis(arm)
    edition = build_fee_execution_edition(manifest, economic_plan_sha256=arm.commitment,
                                          actual_source_sha256=pair.expected_source_lock_sha256)
    _require(canonical_manifest(manifest) == manifest_bytes and canonical_edition(edition) == edition_bytes,
             "actual regenerated known hold arm genesis differs")
    fee = PreparedFeeExecution(manifest_bytes, edition_bytes, edition_sha256, arm.commitment,
                               pair.expected_source_lock_sha256)
    return PreparedPublicKnownHoldGenesisV1(arm, source_lock_bytes, fee, adapter, roster, verified)
