"""Private blind/control study plan and actual bound-account market preparation.

Distinct from known-engineering ExamStimulusPlan and its positive-paid gate.
No seed draw, cohort release, market launch, public admission or rank here.
External operator must obtain unexposed CSPRNG seeds/nonces and freeze all
common/pair/arm/participant commitments before any arm. Structural validation
cannot prove entropy, private custody, independent draws or OS isolation.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Final, Literal

from marketworld.evaluation.intraday_bound_quote_risk_v2 import BoundQuoteRiskPolicyV2
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.scenarios import background_market_carry_actor_research as actor
from marketworld.scenarios.bound_policy_core import (
    canonical, digest, fixed_policy_record, fixed_world_config,
)
from marketworld.scenarios.economic_trial import RUN_ID, _specs
from marketworld.scenarios.economic_world import WorldConfig, build_firms
from marketworld.scenarios.exam_stimulus import ExamPublicEvent
from marketworld.scenarios.physical_selective_fact import PhysicalFactGrant
from marketworld.scenarios.physical_shock_contract import PhysicalShock
from marketworld.scenarios.runtime_source_lock_v1 import (
    ExpectedRuntimeArtifactsV1, RuntimeArtifactsV1, RuntimeSourceAdmissionV1,
    verify_runtime_source_lock_v1,
)
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.v10_init import InitManifest


if TYPE_CHECKING:
    from marketworld.scenarios.blind_control_projection import BlindNominalArmAdapterV1, BlindStimulusProjectionV1

COMMON_VERSION: Final = "marketworld-bound-blind-study-common-v2-observed-outcome"
PAIR_VERSION: Final = "marketworld-bound-blind-paired-stimulus-v1"
ARM_VERSION: Final = "marketworld-bound-blind-arm-execution-v1"
PROFILE: Final = "nominal-physical-actor-carry-quote-risk-blind-control-research-v1"
SEED_DOMAIN: Final = "marketworld-bound-private-seed-commitment-v1"
SEED_SET_DOMAIN: Final = "marketworld-bound-private-seed-set-v1"
SEED_REUSE_DOMAIN: Final = "marketworld-bound-private-seed-reuse-fingerprint-v1"
MAX_PRIVATE_BYTES: Final = 65536
SEED_BLOCKS: Final = 8
ARMS: Final = ("A", "B", "R", "H", "H0")
ArmKind = Literal["A", "B", "R", "H", "H0"]


def _hex64(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _require(ok: object, detail: str) -> None:
    if not ok:
        raise ValueError(detail)


def _unique(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        _require(key not in result, "duplicate private blind record key")
        result[key] = value
    return result


def _nonfinite(value: str) -> Any:
    raise ValueError("nonfinite private blind record value")


def _read(raw: bytes, expected: str) -> dict[str, Any]:
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_PRIVATE_BYTES
             and _hex64(expected) and digest(raw) == expected,
             "external blind record commitment differs")
    value = json.loads(raw, object_pairs_hook=_unique, parse_constant=_nonfinite)
    _require(type(value) is dict and canonical(value) == raw, "blind record not exact canonical object")
    return value


def private_seed_commitment(seed: int, nonce_hex: str) -> str:
    """Salted commitment only; never draw or reveal seed material here.

    Reject small legacy engineering seeds and trivially empty nonce. The
    numeric range is structural and does NOT prove actual random entropy.
    Trusted external draw/custody/timestamp is still mandatory.
    """
    _require(type(seed) is int and 2**224 <= seed < 2**256
             and _hex64(nonce_hex) and nonce_hex != "0" * 64,
             "private 256-bit seed material or nonce invalid")
    return digest(canonical({"domain": SEED_DOMAIN, "seed": seed, "nonce_hex": nonce_hex}))


def seed_reuse_commitment(seed: int) -> str:
    """PRIVATE stable high-entropy seed fingerprint, independent of nonce.

    Makes reuse with a different salt detectably invalid against an externally
    retained burn registry. Never publish this private list before reveal.
    """
    _require(type(seed) is int and 2**224 <= seed < 2**256, "invalid private seed material")
    return digest(canonical({"domain": SEED_REUSE_DOMAIN, "seed": seed}))


def _fixed_entitlement() -> dict[str, Any]:
    return {
        "version": "bound-blind-equal-conditional-physical-fact-v1",
        "entrant": ENTRANT, "same_public_projection_protocol": True,
        "arm_local_http_scope": "bearer-all-state-including-contract-history-feed-depth-status-v1",
        "untrusted_process_isolation": "external-verified-no-operator-or-cross-arm-access-required",
        "shock_arms": ["A", "B", "R", "H"], "authorized_fact_origin_logical": 265,
        "conditional_entitlement": "one own fact at actual D6/r37 origin iff committed shock exists",
        "baseline_control": "H0 has no physical command, fact or announcement",
        "arbitrary_runtime_intervention": False,
    }


def _fixed_budget() -> dict[str, Any]:
    return {
        "version": "bound-blind-equal-accelerated-budget-v2-observed-outcome",
        "history_days": 120, "market_windows": 720, "decisions": 180,
        "decision_stride": 4, "decision_budget_seconds": 2, "max_actions": 16,
        "preterminal_readiness_wait_seconds": 1200, "terminal_ack_budget_seconds": 5,
        "host_wall_budget_seconds": 1200,
        "controls": "H/H0 exact 180 explicit typed empty actions, no own fills, zero paid and carry",
        "active_observed_execution": "exact settlement, no own fills or carry-only zero paid valid outcomes; no reroll",
        "R_private_policy_rng_domain": "marketworld-random-control-v1",
        "R_separate_256bit_policy_seed_per_block": True,
        "reroll_or_replace_invalid_arm": False, "formal_rank": False,
    }


def seed_set_commitment(ordered: tuple[str, ...]) -> str:
    _require(type(ordered) is tuple and len(ordered) == SEED_BLOCKS
             and all(_hex64(v) for v in ordered) and len(set(ordered)) == len(ordered),
             "exact eight ordered distinct private seed commitments required")
    return digest(canonical({"domain": SEED_SET_DOMAIN, "ordered_seed_commitments": ordered}))


def _common_record(
    source_lock_sha256: str, artifacts: ExpectedRuntimeArtifactsV1,
    ordered_seed_commitments: tuple[str, ...], ordered_seed_reuse_commitments: tuple[str, ...],
    metric_protocol_sha256: str,
) -> dict[str, Any]:
    _require(_hex64(source_lock_sha256) and _hex64(metric_protocol_sha256)
             and type(artifacts) is ExpectedRuntimeArtifactsV1,
             "common external source/metric identity invalid")
    _require(type(ordered_seed_reuse_commitments) is tuple
             and len(ordered_seed_reuse_commitments) == SEED_BLOCKS
             and all(_hex64(v) for v in ordered_seed_reuse_commitments)
             and len(set(ordered_seed_reuse_commitments)) == SEED_BLOCKS,
             "exact eight distinct private stable seed-reuse commitments required")
    entitlement = _fixed_entitlement()
    budget = _fixed_budget()
    return {
        "version": COMMON_VERSION, "profile": PROFILE,
        "source_lock_sha256": source_lock_sha256, "source_artifacts": asdict(artifacts),
        # Same exact economic/actor/fee/risk engine policy vector as qualified
        # host, now under a NEW common blind/control profile and new source lock.
        "engine_policy_sha256": digest(canonical(fixed_policy_record())),
        "ordered_seed_commitments": list(ordered_seed_commitments),
        "private_ordered_seed_reuse_commitments": list(ordered_seed_reuse_commitments),
        "seed_set_sha256": seed_set_commitment(ordered_seed_commitments),
        "entitlement": entitlement, "entitlement_sha256": digest(canonical(entitlement)),
        "budget": budget, "budget_sha256": digest(canonical(budget)),
        "metric_protocol_sha256": metric_protocol_sha256,
        "arm_kinds": list(ARMS), "ranking_eligible": False, "score_eligible": False,
    }


@dataclass(frozen=True, slots=True)
class BlindStudyCommonV1:
    """Common scientific cohort identity, never an arm's execution identity."""
    raw: bytes = field(repr=False)
    expected_sha256: str
    expected_source_lock_sha256: str
    expected_artifacts: ExpectedRuntimeArtifactsV1
    expected_metric_protocol_sha256: str

    def __post_init__(self) -> None:
        self.record()

    def record(self) -> dict[str, Any]:
        source = _read(self.raw, self.expected_sha256)
        values = source.get("ordered_seed_commitments")
        reuse = source.get("private_ordered_seed_reuse_commitments")
        _require(type(values) is list and type(reuse) is list, "common ordered seed/reuse set absent")
        expected = _common_record(
            self.expected_source_lock_sha256, self.expected_artifacts, tuple(values), tuple(reuse),
            self.expected_metric_protocol_sha256,
        )
        _require(canonical(expected) == self.raw, "unsupported common blind policy/identity")
        return expected


def build_common_bytes(
    *, source_lock_sha256: str, artifacts: ExpectedRuntimeArtifactsV1,
    ordered_seed_commitments: tuple[str, ...], ordered_seed_reuse_commitments: tuple[str, ...],
    metric_protocol_sha256: str,
) -> bytes:
    """External owner precommit builder; no seed creation or actual source proof."""
    return canonical(_common_record(source_lock_sha256, artifacts, ordered_seed_commitments,
                                    ordered_seed_reuse_commitments, metric_protocol_sha256))


def _validated_events(events: tuple[ExamPublicEvent, ...]) -> tuple[ExamPublicEvent, ...]:
    # Same authored news semantics, but do not construct the known-public exam
    # identity as if its literal visibility were an acceptable blind plan.
    _require(type(events) is tuple and 2 <= len(events) <= 64
             and all(type(e) is ExamPublicEvent for e in events)
             and events == tuple(sorted(events, key=lambda e: (e.release_round, e.event_id))),
             "private authored events require strict chronological canonical order")
    seen: dict[str, ExamPublicEvent] = {}
    corrected: set[str] = set()
    per_round: dict[int, int] = {}
    for event in events:
        _require(event.event_id not in seen, "duplicate authored rumor/correction")
        per_round[event.release_round] = per_round.get(event.release_round, 0) + 1
        _require(per_round[event.release_round] <= 8, "too many simultaneous authored public events")
        if event.kind == "correction":
            previous = seen.get(event.corrects_event_id or "")
            _require(previous is not None and previous.kind == "rumor"
                     and previous.event_id not in corrected
                     and previous.release_round < event.release_round
                     and previous.industry == event.industry and previous.audience == event.audience,
                     "correction must target a prior same-scope released rumor")
            assert previous is not None
            corrected.add(previous.event_id)
        seen[event.event_id] = event
    _require(bool(corrected), "paired profile requires authored rumor and correction")
    return events


@dataclass(frozen=True, slots=True)
class BlindPairedPlanV1:
    """One seed block's PRIVATE coupled stimulus; H0 derives a true null shock."""
    common: BlindStudyCommonV1
    seed_slot: int
    seed: int = field(repr=False)
    nonce_hex: str = field(repr=False)
    baseline_ledger_sha256: str
    events: tuple[ExamPublicEvent, ...] = field(repr=False)
    physical: PhysicalShock = field(repr=False)
    grant: PhysicalFactGrant = field(repr=False)

    def __post_init__(self) -> None:
        _require(type(self.common) is BlindStudyCommonV1
                 and type(self.seed_slot) is int and 0 <= self.seed_slot < SEED_BLOCKS
                 and _hex64(self.baseline_ledger_sha256),
                 "invalid exact paired blind identity")
        c = self.common.record()
        _require(c["ordered_seed_commitments"][self.seed_slot] == self.seed_commitment
                 and c["private_ordered_seed_reuse_commitments"][self.seed_slot]
                 == seed_reuse_commitment(self.seed),
                 "private seed does not match externally frozen salted and stable reuse slot")
        _validated_events(self.events)
        _require(type(self.physical) is PhysicalShock and type(self.grant) is PhysicalFactGrant
                 and (self.physical.accepted_after_day, self.physical.effective_day,
                      self.physical.release_day, self.physical.release_window) == (5, 8, 10, 0),
                 "paired treatment requires exact D5/D8/D10 physical command")
        self.physical.validate(self.config, build_firms(self.config))
        self.grant.validate()

    @property
    def config(self) -> WorldConfig:
        return fixed_world_config(self.seed)

    @property
    def seed_commitment(self) -> str:
        return private_seed_commitment(self.seed, self.nonce_hex)

    def record(self) -> dict[str, Any]:
        return {
            "version": PAIR_VERSION, "common_sha256": self.common.expected_sha256,
            "seed_slot": self.seed_slot, "seed_commitment": self.seed_commitment,
            "private_seed_reuse_commitment": seed_reuse_commitment(self.seed),
            "seed": self.seed, "seed_nonce_hex": self.nonce_hex,
            "world_config": asdict(self.config),
            "baseline_ledger_sha256": self.baseline_ledger_sha256,
            "events": [e.record() for e in self.events],
            "physical_command": asdict(self.physical), "fact_grant": asdict(self.grant),
            "ranking_eligible": False, "score_eligible": False,
        }

    @property
    def canonical_bytes(self) -> bytes:
        return canonical(self.record())

    @property
    def commitment(self) -> str:
        return digest(self.canonical_bytes)

    @classmethod
    def from_bytes(cls, raw: bytes, expected: str, common: BlindStudyCommonV1) -> BlindPairedPlanV1:
        _require(cls is BlindPairedPlanV1 and type(common) is BlindStudyCommonV1,
                 "exact common blind plan required")
        v = _read(raw, expected)
        try:
            _require(type(v["events"]) is list, "private authored event list required")
            plan = cls(
                common, v["seed_slot"], v["seed"], v["seed_nonce_hex"], v["baseline_ledger_sha256"],
                tuple(ExamPublicEvent(**e) for e in v["events"]),
                PhysicalShock(**v["physical_command"]), PhysicalFactGrant(**v["fact_grant"]),
            )
        except (KeyError, TypeError) as exc:
            raise ValueError("invalid private paired stimulus schema") from exc
        _require(plan.canonical_bytes == raw, "private paired stimulus noncanonical or differing identity")
        return plan


@dataclass(frozen=True, slots=True)
class BlindArmPlanV1:
    """Per-arm private execution commitment, separate from shared study identity."""
    pair: BlindPairedPlanV1 = field(repr=False)
    kind: ArmKind = field(repr=False)

    def __post_init__(self) -> None:
        _require(type(self.pair) is BlindPairedPlanV1 and type(self.kind) is str and self.kind in ARMS,
                 "unsupported exact blind/control arm")

    @property
    def arm_id(self) -> str:
        return f"seed-{self.pair.seed_slot + 1:02d}:{self.kind}"

    @property
    def is_control(self) -> bool:
        return self.kind in ("H", "H0")

    @property
    def physical(self) -> PhysicalShock | None:
        return None if self.kind == "H0" else self.pair.physical

    @property
    def grant(self) -> PhysicalFactGrant | None:
        return None if self.kind == "H0" else self.pair.grant

    def record(self) -> dict[str, Any]:
        return {
            "version": ARM_VERSION, "profile": PROFILE,
            "common_sha256": self.pair.common.expected_sha256,
            "private_pair_commitment": self.pair.commitment, "seed_commitment": self.pair.seed_commitment,
            "arm_id": self.arm_id, "arm_kind": self.kind,
            "control_only": self.is_control, "explicit_hold_only": self.is_control,
            "baseline_ledger_sha256": self.pair.baseline_ledger_sha256,
            "physical_command": asdict(self.physical) if self.physical is not None else None,
            "fact_grant": asdict(self.grant) if self.grant is not None else None,
            "ranking_eligible": False, "score_eligible": False,
        }

    @property
    def canonical_bytes(self) -> bytes:
        return canonical(self.record())

    @property
    def commitment(self) -> str:
        return digest(self.canonical_bytes)

    def public_commitment(self) -> dict[str, Any]:
        """Do NOT publish arm class, pair/command, raw seed/nonce or future grants."""
        c = self.pair.common.record()
        return {
            "version": ARM_VERSION, "profile": PROFILE,
            "execution_commitment": self.commitment,
            "common_commitment": self.pair.common.expected_sha256,
            "seed_commitment": self.pair.seed_commitment,
            "seed_set_commitment": c["seed_set_sha256"],
            "entitlement_commitment": c["entitlement_sha256"],
            "ranking_eligible": False, "score_eligible": False,
        }

    @classmethod
    def from_bytes(cls, raw: bytes, expected: str, pair: BlindPairedPlanV1) -> BlindArmPlanV1:
        _require(cls is BlindArmPlanV1 and type(pair) is BlindPairedPlanV1,
                 "exact paired plan required")
        r = _read(raw, expected)
        plan = cls(pair, r.get("arm_kind"))
        _require(plan.canonical_bytes == raw,
                 "per-arm identity differs; H0 must be genuinely null shock and fact")
        return plan


def _build_bound_manifest(arm: BlindArmPlanV1) -> tuple[BlindNominalArmAdapterV1, tuple[actor.BackgroundTrader, ...], FeePolicyInitManifestV2]:
    from marketworld.scenarios.blind_control_projection import BlindNominalArmAdapterV1

    adapter = BlindNominalArmAdapterV1(arm)
    world = adapter.baseline()
    config = arm.pair.config
    specs = _specs(world, "continuous-v1")
    roster = actor.build_roster(
        specs, config.background_traders, config.seed,
        liquidity_profile="notional-v1", listed_shares={f.symbol: f.shares for f in world.firms},
        background_role_allocation_policy="seeded-stratified-v1",
    )
    manifest = InitManifest.model_validate({
        "run_id": RUN_ID, "seed": config.seed, "duration_ticks": 841,
        "fee_bps": config.fee_bps, "equity_sample_interval_ticks": 1,
        "instruments": [asdict(spec) for spec in specs],
        "participants": [
            *(item.participant().model_dump(mode="json") for item in roster),
            {"participant_id": ENTRANT, "cash_minor": config.initial_participant_cash_minor},
        ],
        "events": [],
    })
    envelope = FeePolicyInitManifestV2(
        schema_version=2, fee_policy=ACCOUNT_CARRY_FEE_POLICY, genesis=manifest,
    )
    return adapter, roster, envelope


def regenerate_private_arm_fee_bytes(arm: BlindArmPlanV1) -> tuple[bytes, bytes]:
    """Trusted external precommit generation; no exchange or DB creation."""
    _require(type(arm) is BlindArmPlanV1, "exact private arm required")
    _, _, manifest = _build_bound_manifest(arm)
    edition = build_fee_execution_edition(
        manifest, economic_plan_sha256=arm.commitment,
        actual_source_sha256=arm.pair.common.expected_source_lock_sha256,
    )
    return canonical_manifest(manifest), canonical_edition(edition)


@dataclass(frozen=True, slots=True)
class PreparedBlindArmGenesisV1:
    """Actual source-attested private arm inputs; not admitted to known host."""
    arm: BlindArmPlanV1 = field(repr=False)
    source_lock_bytes: bytes = field(repr=False)
    fee: PreparedFeeExecution = field(repr=False)
    economy: BlindNominalArmAdapterV1 = field(repr=False)
    roster: tuple[actor.BackgroundTrader, ...]
    risk: BoundQuoteRiskPolicyV2
    verified_runtime: RuntimeSourceAdmissionV1

    def stimulus(self) -> BlindStimulusProjectionV1:
        from marketworld.scenarios.blind_control_projection import BlindStimulusProjectionV1
        return BlindStimulusProjectionV1(self.economy, self.fee.config.run_id)


def prepare_blind_arm_genesis(
    *, common_bytes: bytes, common_sha256: str,
    source_lock_bytes: bytes, source_lock_sha256: str,
    source_artifacts: RuntimeArtifactsV1, expected_artifacts: ExpectedRuntimeArtifactsV1,
    metric_protocol_sha256: str, paired_bytes: bytes, paired_sha256: str,
    arm_bytes: bytes, arm_sha256: str,
    manifest_bytes: bytes, manifest_sha256: str, edition_bytes: bytes, edition_sha256: str,
) -> PreparedBlindArmGenesisV1:
    """Actual source lock + exact regenerated bound genesis, no launch.

    Fee edition binds the PRIVATE per-arm commitment, not common cohort digest.
    A future outer cohort roster seals all per-arm executions before reveal;
    neither this object nor a common hash grants rank/admission.
    """
    common = BlindStudyCommonV1(
        common_bytes, common_sha256, source_lock_sha256, expected_artifacts,
        metric_protocol_sha256,
    )
    pair = BlindPairedPlanV1.from_bytes(paired_bytes, paired_sha256, common)
    arm = BlindArmPlanV1.from_bytes(arm_bytes, arm_sha256, pair)
    _require(type(manifest_bytes) is bytes and type(edition_bytes) is bytes
             and _hex64(manifest_sha256) and _hex64(edition_sha256)
             and digest(manifest_bytes) == manifest_sha256 and digest(edition_bytes) == edition_sha256,
             "externally fixed per-arm fee manifest/edition differs")
    verified = verify_runtime_source_lock_v1(
        source_lock_bytes, source_lock_sha256, artifacts=source_artifacts, expected_artifacts=expected_artifacts,
    )
    _require(type(verified) is RuntimeSourceAdmissionV1 and verified.lock_sha256 == source_lock_sha256
             and all(getattr(verified, k) == v for k, v in asdict(expected_artifacts).items()),
             "actual installed source identity differs")
    economy, roster, manifest = _build_bound_manifest(arm)
    edition = build_fee_execution_edition(
        manifest, economic_plan_sha256=arm.commitment, actual_source_sha256=source_lock_sha256,
    )
    _require(canonical_manifest(manifest) == manifest_bytes and canonical_edition(edition) == edition_bytes,
             "actual regenerated blind arm genesis/fee edition differs")
    fee = PreparedFeeExecution(
        manifest_bytes=manifest_bytes, edition_bytes=edition_bytes,
        expected_edition_sha256=edition_sha256, expected_economic_plan_sha256=arm.commitment,
        expected_actual_source_sha256=source_lock_sha256,
    )
    return PreparedBlindArmGenesisV1(
        arm, source_lock_bytes, fee, economy, roster, BoundQuoteRiskPolicyV2(120, 720, 4, 500, 4, 100),
        verified,
    )
