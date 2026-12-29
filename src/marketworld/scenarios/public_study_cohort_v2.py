"""Opt-in public causal four-pair preparation, never a market or scoring admission.

Acyclic identity: pre-seed design -> fixed seed roster slots and nominal plans ->
arm commitments -> common per-slot genesis and distinct fee editions ->
externally frozen complete cohort. No seeds are selected or generated on import.
The qualified B0, maker ablation, blind and default paths remain separate.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from fractions import Fraction
from hashlib import sha256
from math import gcd
from pathlib import Path
from typing import Any, Final, Literal, cast

from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.scenarios import background_market_carry_actor_research as actor
from marketworld.scenarios.bound_policy_core import (
    canonical,
    digest,
    fixed_policy_record,
    fixed_world_config,
)
from marketworld.scenarios.economic_trial import RUN_ID, _specs
from marketworld.scenarios.economic_world import PublicWindow, WorldConfig
from marketworld.scenarios.exam_stimulus import ExamStimulusPlan
from marketworld.scenarios.network_world import (
    NOMINAL_PHYSICAL_VERSION,
    NetworkWorld,
    generate_nominal_physical_world,
    write_nominal_physical_ledger,
)
from marketworld.scenarios.nominal_physical_adapter import (
    NominalPhysicalAdapterV1,
    physical_shock_sha256,
)
from marketworld.scenarios.runtime_source_lock_v1 import (
    ExpectedRuntimeArtifactsV1,
    RuntimeArtifactsV1,
    RuntimeSourceAdmissionV1,
    verify_runtime_source_lock_v1,
)
from marketworld.scenarios.stimulus_projection import StimulusOrigin, StimulusProjectionV1
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2,
    build_fee_execution_edition,
    canonical_edition,
    canonical_manifest,
)
from marketworld.storage.v10_init import InitManifest

DESIGN_VERSION: Final = "marketworld-public-hold-causal-preseed-v2"
COHORT_VERSION: Final = "marketworld-public-hold-causal-cohort-v2"
ARM_VERSION: Final = "marketworld-public-hold-causal-arm-v2"
PROFILE: Final = "endogenous-public-value-v1"
ALLOCATION: Final = "seeded-value-coverage-v1"
TEMPLATE_SHA256: Final = "2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
SCRIPT_SHA256: Final = "db615a56669c5370773badfba930055e0ebf0731caca7ccbfd1956c13ea27eb0"
B0_SEED: Final = 314159265
TARGETS: Final = ("F01", "F06", "F11", "F16")
SLOTS: Final = (1, 2, 3, 4)
SEED_DOMAIN: Final = b"marketworld-public-hold-causal-v2\0seed\0"
NONCE_DOMAIN: Final = b"marketworld-public-hold-causal-v2\0nonce\0"
MAX_BYTES: Final = 65536
ArmKind = Literal["H0", "H"]


def _require(ok: object, detail: str) -> None:
    if not ok:
        raise ValueError(detail)


def _hex(value: object, length: int = 64) -> bool:
    return (type(value) is str and len(value) == length
            and all(c in "0123456789abcdef" for c in value))


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for name, item in pairs:
        _require(name not in value, "duplicate public study key")
        value[name] = item
    return value


def _nonfinite(value: str) -> Any:
    raise ValueError("nonfinite public study field")


def _exact(raw: bytes, expected: str, fields: set[str]) -> dict[str, Any]:
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES and _hex(expected)
             and digest(raw) == expected, "external public study byte commitment differs")
    try:
        item = json.loads(raw, object_pairs_hook=_unique, parse_constant=_nonfinite)
    except (RecursionError, UnicodeError, TypeError) as exc:
        raise ValueError("invalid public study bytes") from exc
    _require(type(item) is dict and set(item) == fields and canonical(item) == raw,
             "public study schema/canonical bytes differ")
    return cast(dict[str, Any], item)


def _rules() -> dict[str, Any]:
    return {
        "profile": PROFILE, "allocation": ALLOCATION, "slots": list(SLOTS),
        "arm_order": ["H0", "H"], "independent_pair_screen_only": True,
        "template_sha256": TEMPLATE_SHA256, "script_sha256": SCRIPT_SHA256,
        "seed_rule": {
            "seed_domain_hex": SEED_DOMAIN.hex(), "nonce_domain_hex": NONCE_DOMAIN.hex(),
            "input": "raw-design-sha256 || uint32be-slot || uint32be-counter",
            "seed": "first-uint32be-masked-to-31-bits",
            "counter_start": 0, "reject_values": [0, B0_SEED],
            "reject_prior_slot_duplicates": True, "no_outcome_entropy": True,
        },
        "world_config_without_seed": {
            k: v for k, v in asdict(fixed_world_config(B0_SEED)).items() if k != "seed"
        },
        "grid": {"history_sessions": 120, "market_windows": 720, "decisions": 180,
                 "terminal_logical_tick": 841, "hold_cuts": 181, "pre_effect_windows": 192,
                 "calendar": "zero-based-public-day-D0=w1-D8=w193-D10=w241",
                 "nominal_truth_absolute_day": "120+public.day",
                 "physical_acceptance": [144, 264, 36], "own_fact": [145, 265, 37],
                 "physical_effect": [193, 313], "physical_public_release": [241, 361]},
        "H0": {"physical_command": None, "fact_grant": None, "physical_announcement": False},
        "target_symbols": list(TARGETS), "target_weights": "equal-ex-ante",
        "primary": {"pre_days": [3, 4, 5], "post_days": [10, 11, 12],
                    "paired_daily_paid_vwap": "equal-day-equal-symbol-exact-rational",
                    "binding_reference_magnitude_bps": 10,
                    "binding_any_supplier_day_quantity_and_any_payment_component_divergence": True,
                    "direction": "sign-of-independently-frozen-prelaunch-nominal-reference-did",
                    "primary_success": ("technical-valid-and-binding-and-complete-paired-"
                                        "target-day-paid-support-and-sign-times-paid-did>=10bp"),
                    "signed_materiality_bps": 10, "all_four_valid": True, "minimum_successes": 3,
                    "missing_paid_price": "null-not-reference-imputed"},
        "nominal_contrast": {
            "reference": "all-24-public-windows-equal-day-equal-symbol-rational-did",
                             "seller_rows": "H0-then-H-symbol-then-day-8-to-17-exact-order",
                             "seller_flow":
                                 "internal-and-final-paid-quantity-and-receipt-components-once",
                             "report_net_deltas_and_component_divergences": True},
        "liquidity": {"post_days": [10, 11, 12], "monitor_days": [18, 19, 20],
                      "decision_stride": 4, "per_target_symbol_minimum_paid_day_count": 3,
                      "minimum_paid_blocks_per_symbol_phase_arm": 14,
                      "blocks_per_symbol_phase": 18,
                      "report_paid_quote_and_depth_support_separately": True,
                      "no_forced_trade": True, "missing_support_is_scientific_not_technical": True,
                      "separate_from_primary_paid_vwap_screen": True},
        "descriptive": {"pre_public_days": [8, 9], "shock_days": list(range(8, 18)),
                        "monitor_days": [18, 19, 20],
                        "non_targets": "network-spillover-not-control"},
        "preserve_all_outcomes": True, "no_replacement_or_reroll": True,
        "abort_remaining_only_shared_technical_integrity_failure": True,
        "ranking_eligible": False, "score_eligible": False, "no_HTTP": True, "no_LLM": True,
        "public_seed": True, "real_hour": False,
    }


@dataclass(frozen=True, slots=True)
class PublicStudyDesignV2:
    """Exact bytes pinned by an external reviewer before any slot derivation."""
    raw: bytes
    expected_sha256: str

    def __post_init__(self) -> None:
        self.record()

    def record(self) -> dict[str, Any]:
        value = _exact(self.raw, self.expected_sha256, {"version", "source_commit", "source_tree",
            "profile_policy_sha256", "independent_verifier_sha256", "metric_sha256",
            "driver_sha256", "workflow_sha256", "rules"})
        _require(value["version"] == DESIGN_VERSION and _hex(value["source_commit"], 40)
                 and _hex(value["source_tree"], 40)
                 and all(_hex(value[k]) for k in (
                     "profile_policy_sha256", "independent_verifier_sha256", "metric_sha256",
                     "driver_sha256", "workflow_sha256"))
                 and canonical(value["rules"]) == canonical(_rules()),
                 "unsupported exact fixed public causal study design")
        return value


def build_design_bytes(*, source_commit: str, source_tree: str, profile_policy_sha256: str,
                       independent_verifier_sha256: str, metric_sha256: str,
                       driver_sha256: str, workflow_sha256: str) -> bytes:
    """Preparation helper; does not derive or select seeds or admit execution."""
    raw = canonical({"version": DESIGN_VERSION, "source_commit": source_commit,
         "source_tree": source_tree, "profile_policy_sha256": profile_policy_sha256,
         "independent_verifier_sha256": independent_verifier_sha256,
         "metric_sha256": metric_sha256, "driver_sha256": driver_sha256,
         "workflow_sha256": workflow_sha256, "rules": _rules()})
    PublicStudyDesignV2(raw, digest(raw))
    return raw


@dataclass(frozen=True, slots=True)
class SeedSlotV2:
    slot: int
    seed: int
    nonce: str
    counter: int

    def __post_init__(self) -> None:
        _require(type(self.slot) is int and self.slot in SLOTS and type(self.seed) is int
                 and 0 < self.seed < 2**31 and self.seed != B0_SEED and _hex(self.nonce)
                 and type(self.counter) is int and 0 <= self.counter < 2**32,
                 "invalid public seed slot")


def derive_seed_slots(*, design: PublicStudyDesignV2) -> tuple[SeedSlotV2, ...]:
    """ONLY call after external publication of exact pre-seed design; never on import.

    Public deterministic values are not hidden seed custody or independent random trials.
    """
    _require(type(design) is PublicStudyDesignV2,
             "exact externally pinned pre-seed design required")
    design.record()
    material = bytes.fromhex(design.expected_sha256)
    slots: list[SeedSlotV2] = []
    used = {0, B0_SEED}
    for index in SLOTS:
        for counter in range(2**32):
            suffix = material + index.to_bytes(4, "big") + counter.to_bytes(4, "big")
            value = int.from_bytes(sha256(SEED_DOMAIN + suffix).digest()[:4], "big") & 0x7fffffff
            if value not in used:
                nonce = sha256(NONCE_DOMAIN + suffix).hexdigest()
                slots.append(SeedSlotV2(index, value, nonce, counter))
                used.add(value)
                break
        else:
            raise ValueError("public seed slot counter exhausted")
    return tuple(slots)


def exact_stimulus(template: bytes, material: SeedSlotV2) -> ExamStimulusPlan:
    """Only seed and nonce may change from the exact prior public typed script."""
    _require(type(material) is SeedSlotV2, "exact public seed slot required")
    prior = ExamStimulusPlan.from_bytes(template, TEMPLATE_SHA256)
    _require(prior.seed == B0_SEED and prior.script_sha256 == SCRIPT_SHA256
             and prior.physical_command is not None and prior.fact_grant is not None,
             "wrong exact prior script")
    candidate = replace(prior, seed=material.seed, seed_nonce=material.nonce)
    _require(candidate.script_sha256 == SCRIPT_SHA256, "public slot typed script differs")
    return candidate


@dataclass(frozen=True, slots=True)
class NominalContrastV2:
    """Exact frozen prelaunch materiality; zero or nonbinding is retained."""
    reference_numerator: int
    reference_denominator: int
    paid_quantity_delta: int
    paid_payment_minor_delta: int
    quantity_diverged: bool
    payment_diverged: bool
    seller_rows_sha256: str

    def __post_init__(self) -> None:
        _require(all(type(x) is int for x in (
                     self.reference_numerator, self.reference_denominator,
                     self.paid_quantity_delta, self.paid_payment_minor_delta))
                 and self.reference_denominator > 0
                 and gcd(self.reference_numerator, self.reference_denominator) == 1
                 and type(self.quantity_diverged) is bool and type(self.payment_diverged) is bool
                 and (self.paid_quantity_delta == 0 or self.quantity_diverged)
                 and (self.paid_payment_minor_delta == 0 or self.payment_diverged)
                 and _hex(self.seller_rows_sha256),
                 "invalid exact frozen prelaunch nominal contrast")

    @property
    def binding(self) -> bool:
        return (abs(self.reference_numerator) >= 10*self.reference_denominator
                and self.quantity_diverged and self.payment_diverged)

    @property
    def direction(self) -> int:
        return (self.reference_numerator > 0) - (self.reference_numerator < 0)


@dataclass(frozen=True, slots=True)
class NominalSlotV2:
    material: SeedSlotV2
    stimulus_sha256: str
    baseline_ledger_sha256: str
    shocked_ledger_sha256: str
    contrast: NominalContrastV2

    def __post_init__(self) -> None:
        _require(type(self.material) is SeedSlotV2 and type(self.contrast) is NominalContrastV2
            and all(_hex(v) for v in (
            self.stimulus_sha256, self.baseline_ledger_sha256, self.shocked_ledger_sha256))
            and self.baseline_ledger_sha256 != self.shocked_ledger_sha256,
            "invalid public slot true-null/shocked ledger commitments")


@dataclass(frozen=True, slots=True)
class FrozenSlotV2:
    nominal: NominalSlotV2
    common_manifest_sha256: str
    h0_edition_sha256: str
    h_edition_sha256: str

    def __post_init__(self) -> None:
        _require(type(self.nominal) is NominalSlotV2 and all(_hex(v) for v in (
            self.common_manifest_sha256, self.h0_edition_sha256, self.h_edition_sha256))
            and self.h0_edition_sha256 != self.h_edition_sha256,
            "invalid public slot shared manifest/distinct fee edition commitments")

    def edition_sha256(self, kind: ArmKind) -> str:
        _require(type(kind) is str and kind in ("H0", "H"), "invalid public causal arm")
        return self.h_edition_sha256 if kind == "H" else self.h0_edition_sha256


def _slots(template: bytes, design: PublicStudyDesignV2, values: tuple[FrozenSlotV2, ...]) -> None:
    _require(type(values) is tuple and len(values) == 4
             and all(type(v) is FrozenSlotV2 for v in values)
             and tuple(v.nominal.material for v in values) == derive_seed_slots(design=design),
             "public cohort is not all four exact ordered slots")
    _require(len({v.nominal.stimulus_sha256 for v in values}) == 4
             and len({v.common_manifest_sha256 for v in values}) == 4
             and len({h for v in values for h in (v.nominal.baseline_ledger_sha256,
                                                   v.nominal.shocked_ledger_sha256)}) == 8
             and len({h for v in values for h in (v.h0_edition_sha256, v.h_edition_sha256)}) == 8,
             "cross-slot reused stimulus/ledger/manifest/edition commitment")
    for value in values:
        _require(exact_stimulus(template, value.nominal.material).commitment
                 == value.nominal.stimulus_sha256,
                 "public slot commitment does not bind exact typed stimulus")


def _source(design: PublicStudyDesignV2, source_lock_sha256: str,
            artifacts: ExpectedRuntimeArtifactsV1) -> None:
    record = design.record()
    _require(_hex(source_lock_sha256) and type(artifacts) is ExpectedRuntimeArtifactsV1
             and (artifacts.source_commit, artifacts.source_tree) ==
                 (record["source_commit"], record["source_tree"]),
             "public study source artifact identity differs from pre-seed design")


@dataclass(frozen=True, slots=True)
class PublicStudyCohortV2:
    """Exact externally frozen four-slot roster; not a runtime activation."""
    raw: bytes
    expected_sha256: str
    design: PublicStudyDesignV2
    template: bytes
    source_lock_sha256: str
    artifacts: ExpectedRuntimeArtifactsV1
    slots: tuple[FrozenSlotV2, ...]

    def __post_init__(self) -> None:
        _require(type(self.design) is PublicStudyDesignV2, "exact design required")
        _source(self.design, self.source_lock_sha256, self.artifacts)
        _slots(self.template, self.design, self.slots)
        _require(type(self.raw) is bytes and _hex(self.expected_sha256)
                 and digest(self.raw) == self.expected_sha256
                 and self.raw == _cohort_bytes(self.design, self.source_lock_sha256,
                                               self.artifacts, self.slots),
                 "public cohort external exact bytes differ")

    @classmethod
    def from_bytes(cls, raw: bytes, expected_sha256: str, *, design: PublicStudyDesignV2,
                   template: bytes) -> PublicStudyCohortV2:
        """Decode external exact cohort, then verify all canonical typed bindings."""
        _require(cls is PublicStudyCohortV2 and type(design) is PublicStudyDesignV2,
                 "exact external pre-seed design required")
        value = _exact(raw, expected_sha256, {"version", "design_sha256", "source_lock_sha256",
            "source_artifacts", "slots", "ranking_eligible", "score_eligible"})
        try:
            _require(type(value["slots"]) is list and len(value["slots"]) == 4,
                     "four exact slots required")
            slots = []
            for slot in value["slots"]:
                nominal = slot["nominal"]
                material = SeedSlotV2(**nominal["material"])
                slots.append(FrozenSlotV2(NominalSlotV2(material, nominal["stimulus_sha256"],
                    nominal["baseline_ledger_sha256"], nominal["shocked_ledger_sha256"],
                    NominalContrastV2(**nominal["contrast"])),
                    slot["common_manifest_sha256"], slot["h0_edition_sha256"],
                    slot["h_edition_sha256"]))
            artifacts = ExpectedRuntimeArtifactsV1(**value["source_artifacts"])
        except (KeyError, TypeError, RecursionError) as exc:
            raise ValueError("invalid exact public cohort schema") from exc
        # Constructor exact canonical regeneration rejects any unknown fields
        # hidden in nested material, nominal, slot or lineage objects.
        return cls(raw, expected_sha256, design, template, value["source_lock_sha256"],
                   artifacts, tuple(slots))

    def arm(self, slot: int, kind: ArmKind) -> StudyArmV2:
        _require(type(slot) is int and slot in SLOTS, "invalid public cohort slot")
        return StudyArmV2(self.design, self.template, self.source_lock_sha256, self.artifacts,
                          self.slots[slot-1].nominal, kind)


def _cohort_bytes(design: PublicStudyDesignV2, source_lock_sha256: str,
                  artifacts: ExpectedRuntimeArtifactsV1, slots: tuple[FrozenSlotV2, ...]) -> bytes:
    return canonical({"version": COHORT_VERSION, "design_sha256": design.expected_sha256,
        "source_lock_sha256": source_lock_sha256, "source_artifacts": asdict(artifacts),
        "slots": [asdict(slot) for slot in slots], "ranking_eligible": False,
        "score_eligible": False})


def build_cohort_bytes(*, design: PublicStudyDesignV2, template: bytes, source_lock_sha256: str,
                       artifacts: ExpectedRuntimeArtifactsV1,
                       slots: tuple[FrozenSlotV2, ...]) -> bytes:
    """All four exact nominal and fee bindings required; no run authorization."""
    _require(type(design) is PublicStudyDesignV2, "exact design required")
    _source(design, source_lock_sha256, artifacts)
    _slots(template, design, slots)
    return _cohort_bytes(design, source_lock_sha256, artifacts, slots)


@dataclass(frozen=True, slots=True)
class StudyArmV2:
    design: PublicStudyDesignV2
    template: bytes
    source_lock_sha256: str
    artifacts: ExpectedRuntimeArtifactsV1
    nominal: NominalSlotV2
    kind: ArmKind

    def __post_init__(self) -> None:
        _require(type(self.design) is PublicStudyDesignV2 and type(self.nominal) is NominalSlotV2
                 and type(self.kind) is str and self.kind in ("H0", "H"),
                 "invalid exact public causal arm")
        _source(self.design, self.source_lock_sha256, self.artifacts)
        _require(self.nominal.material
                 == derive_seed_slots(design=self.design)[self.nominal.material.slot-1]
                 and self.stimulus_plan().commitment == self.nominal.stimulus_sha256,
                 "public arm exact slot/stimulus differs")

    @property
    def config(self) -> WorldConfig:
        return fixed_world_config(self.nominal.material.seed)

    @property
    def has_physical(self) -> bool:
        return self.kind == "H"

    def stimulus_plan(self) -> ExamStimulusPlan:
        return exact_stimulus(self.template, self.nominal.material)

    def record(self) -> dict[str, Any]:
        plan = self.stimulus_plan()
        # Do not include fee or final cohort bytes here: edition binds this
        # arm digest; final cohort subsequently binds both exact editions.
        return {"version": ARM_VERSION, "design_sha256": self.design.expected_sha256,
            "profile": PROFILE, "source_lock_sha256": self.source_lock_sha256,
            "source_artifacts": asdict(self.artifacts), "nominal": asdict(self.nominal),
            "arm": self.kind, "world_config": asdict(self.config),
            "common_authored_events": [e.record() for e in plan.events],
            "physical_command": (asdict(plan.physical_command)
                                 if self.has_physical and plan.physical_command else None),
            "fact_grant": (asdict(plan.fact_grant)
                           if self.has_physical and plan.fact_grant else None),
            "physical_public_announcement": self.has_physical,
            "expected_arm_ledger_sha256": self.nominal.shocked_ledger_sha256 if self.has_physical
                                           else self.nominal.baseline_ledger_sha256,
            "explicit_hold_only": True, "no_HTTP": True, "ranking_eligible": False,
            "score_eligible": False}

    @property
    def commitment(self) -> str:
        return digest(canonical(self.record()))


def compute_nominal_contrast(baseline: NetworkWorld, shocked: NetworkWorld) -> NominalContrastV2:
    """Pure exact prelaunch reducer from actual frozen worlds, never exchange prices.

    This may be used during authorized Stage A; no seed selection or world
    generation occurs in the reducer itself. External verifier must also
    independently derive these values rather than trust this host function.
    """
    _require(isinstance(baseline, NetworkWorld) and isinstance(shocked, NetworkWorld)
             and baseline.config == shocked.config
             and baseline.config == fixed_world_config(baseline.config.seed)
             and len(baseline.truth) == len(shocked.truth) == 150
             and len(baseline.trading) == len(shocked.trading) == 720,
             "nominal contrast exact pair/horizon required")
    # PublicWindow.day is zero-based on the formal horizon: D8 starts w193,
    # D10 starts w241. Nominal AccountedDay.day is absolute, with 120 history
    # sessions before D0. Do not subtract one from either coordinate.
    reference: dict[tuple[str, str, int], Fraction] = {}
    seller: dict[tuple[str, str, int], dict[str, Any]] = {}
    seller_rows: list[dict[str, Any]] = []
    all_symbols = {f.symbol for f in baseline.firms}
    _require(len(baseline.firms) == len(shocked.firms) == len(all_symbols) == 20
             and set(TARGETS) <= all_symbols
             and all_symbols == {f.symbol for f in shocked.firms},
             "nominal issuer universe differs")
    for role, world in (("H0", baseline), ("H", shocked)):
        for day in (3, 4, 5, 10, 11, 12):
            prices: dict[str, list[int]] = {sym: [] for sym in TARGETS}
            for offset, window in enumerate(world.trading[day*24:(day+1)*24]):
                marks = dict(window.reference_ticks)
                _require((window.day, window.window) == (day, offset)
                         and len(window.reference_ticks) == 20 and set(marks) == all_symbols
                         and all(type(v) is int and v > 0 for v in marks.values()),
                         "nominal public reference window support differs")
                for sym in TARGETS:
                    prices[sym].append(marks[sym])
            for sym in TARGETS:
                _require(len(prices[sym]) == 24, "nominal full-day reference missing")
                reference[role, sym, day] = Fraction(sum(prices[sym]), 24)
        for sym in TARGETS:
            for day in range(8, 18):
                ledger = world.truth[120+day]
                flows = {r.symbol: r for r in ledger.flows}
                _require(ledger.day == 120+day and len(ledger.flows) == 20
                         and set(flows) == all_symbols,
                         "nominal seller flow chronology/roster differs")
                f = flows[sym]
                row: dict[str, Any] = {"role": role, "symbol": sym, "day": day,
                       "produced_units": f.output_produced_units,
                       "paid_final_units": f.final_sold_units,
                       "paid_intercompany_units": f.internal_sold_units,
                       "paid_final_minor": f.final_receipts_minor,
                       "paid_intercompany_minor": f.internal_receipts_minor}
                _require(all(type(v) is int and v >= 0 for k, v in row.items()
                             if k not in ("role", "symbol", "day"))
                         and all((row[q] == 0) == (row[n] == 0) and row[n] >= row[q] for q, n in (
                             ("paid_final_units", "paid_final_minor"),
                             ("paid_intercompany_units", "paid_intercompany_minor"))),
                         "nominal paid supplier quantity/payment contradiction")
                seller[role, sym, day] = row
                seller_rows.append(row)
    effect = Fraction()
    quantity_delta, payment_delta = 0, 0
    quantity_diverged, payment_diverged = False, False
    q_keys = ("paid_final_units", "paid_intercompany_units")
    p_keys = ("paid_final_minor", "paid_intercompany_minor")
    for sym in TARGETS:
        _require(all(reference["H",sym,d] == reference["H0",sym,d] for d in (3,4,5)),
                 "nominal pre-period paired reference differs")
        pre = sum((reference["H0",sym,d] for d in (3,4,5)), Fraction()) / 3
        post_delta = sum((reference["H",sym,d]-reference["H0",sym,d] for d in (10,11,12)),
                         Fraction()) / 3
        effect += 10000*post_delta/pre/len(TARGETS)
        for day in range(8,18):
            h, h0 = seller["H",sym,day], seller["H0",sym,day]
            quantity_delta += sum(h[k]-h0[k] for k in q_keys)
            payment_delta += sum(h[k]-h0[k] for k in p_keys)
            quantity_diverged |= any(h[k] != h0[k] for k in q_keys)
            payment_diverged |= any(h[k] != h0[k] for k in p_keys)
    return NominalContrastV2(effect.numerator, effect.denominator, quantity_delta, payment_delta,
                             quantity_diverged, payment_diverged, digest(canonical(seller_rows)))


def _verify_nominal(arm: StudyArmV2) -> NetworkWorld:
    """No exchange I/O. Independently check actual both precommitted economy digests.

    Must be run only during explicitly authorized Stage A or later preparation.
    The future live engine must ALSO compare the actual D5 branch digest to
    the frozen shocked digest, not substitute this prelaunch reconstruction.
    """
    plan = arm.stimulus_plan()
    assert plan.physical_command is not None
    baseline = generate_nominal_physical_world(arm.config)
    shocked = generate_nominal_physical_world(arm.config, physical_shock=plan.physical_command)
    _require(baseline.ledger_sha256 == arm.nominal.baseline_ledger_sha256
             and shocked.ledger_sha256 == arm.nominal.shocked_ledger_sha256
             and baseline.config == shocked.config == arm.config
             and (baseline.firms, baseline.network_firms, baseline.opening,
                  baseline.opening_external_cash_minor, baseline.schedule_version) ==
                 (shocked.firms, shocked.network_firms, shocked.opening,
                  shocked.opening_external_cash_minor, shocked.schedule_version)
             and tuple(f.symbol for f in baseline.firms if f.industry == "materials") == TARGETS,
             "actual nominal ledger/typed target/genesis commitments differ")
    b_rows, h_rows = tuple(baseline.ledger_chunks()), tuple(shocked.ledger_chunks())
    _require(len(b_rows) == len(h_rows) == 151
             and json.loads(b_rows[0])["version"] == json.loads(h_rows[0])["version"]
                 == NOMINAL_PHYSICAL_VERSION
             and json.loads(b_rows[0])["research"]["physical_shock"] is None
             and json.loads(h_rows[0])["research"]["physical_shock"]
                 == asdict(plan.physical_command)
             and b_rows[1:129] == h_rows[1:129]
             and len(baseline.history) == len(shocked.history) == 120
             and len(baseline.trading) == len(shocked.trading) == 720
             and baseline.history == shocked.history
             and baseline.trading[:192] == shocked.trading[:192]
             and not any(n.event_id.startswith("physical-director-")
                         for w in baseline.trading for n in w.news)
             and [i for i, w in enumerate(shocked.trading, 1)
                  if any(n.event_id.startswith("physical-director-") for n in w.news)] == [241],
             "actual nominal pre-effect/null/typed public release differs")
    _require(compute_nominal_contrast(baseline, shocked) == arm.nominal.contrast,
             "actual nominal reference and seller paid-flow prelaunch contrast differs")
    return baseline


@dataclass(frozen=True, slots=True)
class PublicStudyNullEconomy:
    arm: StudyArmV2

    def __post_init__(self) -> None:
        _require(type(self.arm) is StudyArmV2 and not self.arm.has_physical,
                 "actual H0 true-null arm required")

    def baseline(self) -> NetworkWorld:
        world = generate_nominal_physical_world(self.arm.config)
        _require(world.ledger_sha256 == self.arm.nominal.baseline_ledger_sha256,
                 "H0 nominal baseline differs")
        return world


class PublicStudyNullStimulus:
    """True no command/fact/announcement in H0; common authored news only."""
    def __init__(self, adapter: PublicStudyNullEconomy, run_id: str) -> None:
        _require(type(adapter) is PublicStudyNullEconomy and type(run_id) is str and bool(run_id),
                 "exact fresh H0 arm/run required")
        self._adapter, self._run_id = adapter, run_id
        self._world = adapter.baseline()
        self._authored = adapter.arm.stimulus_plan().events
        self._last = 0
        self._branch = None
        self._fact_origin = None

    def next_public(self, market_window: int, logical_tick: int) -> PublicWindow:
        _require(type(market_window) is int and type(logical_tick) is int
                 and 1 <= market_window <= 720 and market_window == self._last + 1
                 and logical_tick == market_window + 120,
                 "H0 exact sequential public window required")
        row = self._world.trading[market_window-1]
        _require((row.day, row.window) == ((market_window-1)//24, (market_window-1)%24)
                 and not any(n.event_id.startswith("physical-director-") for n in row.news),
                 "H0 unexpected physical announcement/chronology")
        due = tuple(e.news() for e in self._authored if 1 + 4*(e.release_round-1) == market_window)
        _require(not {n.event_id for n in due}.intersection(n.event_id for n in row.news),
                 "H0 authored public event collision")
        self._last = market_window
        return replace(row, news=row.news + due)

    def own_fact(self, principal: ParticipantPrincipal, origin: StimulusOrigin) -> None:
        _require(type(principal) is ParticipantPrincipal and principal.run_id == self._run_id
                 and RunManager.OBSERVATION_SCOPE in principal.scopes
                 and type(origin) is StimulusOrigin and origin.market_window == self._last,
                 "H0 exact actual own-fact cut required")
        return None


StudyEconomy = NominalPhysicalAdapterV1 | PublicStudyNullEconomy


def _genesis(arm: StudyArmV2) -> tuple[StudyEconomy, tuple[actor.BackgroundTrader, ...],
                                        FeePolicyInitManifestV2]:
    _require(type(arm) is StudyArmV2 and
             digest(canonical(fixed_policy_record(profile=PROFILE)))
                 == arm.design.record()["profile_policy_sha256"],
             "installed endogenous profile differs from frozen pre-seed identity")
    world = _verify_nominal(arm)
    if arm.has_physical:
        command = arm.stimulus_plan().physical_command
        assert command is not None
        adapter: StudyEconomy = NominalPhysicalAdapterV1(arm.config, command, arm.commitment,
                             physical_shock_sha256(command), arm.nominal.baseline_ledger_sha256)
    else:
        adapter = PublicStudyNullEconomy(arm)
    specs = _specs(world, "continuous-v1")
    roster = actor.build_roster(specs, arm.config.background_traders, arm.config.seed,
        liquidity_profile="notional-v1", listed_shares={f.symbol: f.shares for f in world.firms},
        background_role_allocation_policy=ALLOCATION)
    manifest = InitManifest.model_validate({
        "run_id": RUN_ID, "seed": arm.config.seed, "duration_ticks": 841,
        "fee_bps": arm.config.fee_bps,
        "equity_sample_interval_ticks": 1, "instruments": [asdict(spec) for spec in specs],
        "participants": [*(item.participant().model_dump(mode="json") for item in roster),
                         {"participant_id": ENTRANT,
                          "cash_minor": arm.config.initial_participant_cash_minor}],
        "events": [],
    })
    return adapter, roster, FeePolicyInitManifestV2(
        schema_version=2, fee_policy=ACCOUNT_CARRY_FEE_POLICY, genesis=manifest)


def regenerate_study_fee_bytes(arm: StudyArmV2) -> tuple[bytes, bytes]:
    """Stage A operator preparation, no exchange or authority to launch."""
    _, _, manifest = _genesis(arm)
    edition = build_fee_execution_edition(manifest, economic_plan_sha256=arm.commitment,
                                          actual_source_sha256=arm.source_lock_sha256)
    return canonical_manifest(manifest), canonical_edition(edition)


@dataclass(frozen=True, slots=True)
class PreparedPublicStudyGenesisV2:
    cohort: PublicStudyCohortV2
    arm: StudyArmV2
    source_lock_bytes: bytes
    fee: PreparedFeeExecution
    economy: StudyEconomy
    roster: tuple[actor.BackgroundTrader, ...]
    verified_runtime: RuntimeSourceAdmissionV1

    def stimulus(self) -> StimulusProjectionV1 | PublicStudyNullStimulus:
        if type(self.economy) is PublicStudyNullEconomy:
            return PublicStudyNullStimulus(self.economy, self.fee.config.run_id)
        assert type(self.economy) is NominalPhysicalAdapterV1
        return StimulusProjectionV1(self.economy,
            private_stimulus_bytes=self.arm.stimulus_plan().canonical_bytes(),
            expected_stimulus_sha256=self.arm.nominal.stimulus_sha256,
            expected_core_sha256=self.arm.commitment, run_id=self.fee.config.run_id)

    def write_baseline(self, path: Path) -> str:
        result = write_nominal_physical_ledger(self.economy.baseline(), path)
        _require(result == self.arm.nominal.baseline_ledger_sha256,
                 "actual public slot baseline differs")
        return result


def prepare_study_genesis(cohort: PublicStudyCohortV2, slot: int, kind: ArmKind, *,
                          source_lock_bytes: bytes, source_artifacts: RuntimeArtifactsV1,
                          manifest_bytes: bytes,
                          edition_bytes: bytes) -> PreparedPublicStudyGenesisV2:
    """Exact source and public cohort preparation. No DB, no scoring/launch grant."""
    _require(type(cohort) is PublicStudyCohortV2, "exact external public cohort required")
    arm = cohort.arm(slot, kind)
    frozen = cohort.slots[slot-1]
    edition_sha = frozen.edition_sha256(kind)
    _require(type(manifest_bytes) is bytes and type(edition_bytes) is bytes
             and digest(manifest_bytes) == frozen.common_manifest_sha256
             and digest(edition_bytes) == edition_sha,
             "public slot/arm exact fee manifest or edition commitment differs")
    verified = verify_runtime_source_lock_v1(source_lock_bytes, cohort.source_lock_sha256,
        artifacts=source_artifacts, expected_artifacts=cohort.artifacts)
    _require(type(verified) is RuntimeSourceAdmissionV1
             and verified.lock_sha256 == cohort.source_lock_sha256
             and all(getattr(verified, k) == v for k, v in asdict(cohort.artifacts).items()),
             "actual installed public study source differs")
    adapter, roster, manifest = _genesis(arm)
    edition = build_fee_execution_edition(manifest, economic_plan_sha256=arm.commitment,
                                          actual_source_sha256=cohort.source_lock_sha256)
    _require(canonical_manifest(manifest) == manifest_bytes
             and canonical_edition(edition) == edition_bytes,
             "actual regenerated public slot/arm economics and fee binding differs")
    fee = PreparedFeeExecution(manifest_bytes, edition_bytes, edition_sha,
                               arm.commitment, cohort.source_lock_sha256)
    return PreparedPublicStudyGenesisV2(cohort, arm, source_lock_bytes,
                                        fee, adapter, roster, verified)
