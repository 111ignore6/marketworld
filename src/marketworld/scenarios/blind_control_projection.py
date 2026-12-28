"""Actual nominal generator and progressive public stimulus for blind/control arms.

Distinct from known-plan adapter. Shock arms use the exact qualified nominal
physical branch and accepted D5 boundary; H0 is genuinely no-shock baseline
with no grant or announcement. The outer operator still authenticates actual
durable cut and bearer principal; this is not transport/admission.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Final

from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.scenarios.blind_control_plan import BlindArmPlanV1
from marketworld.scenarios.economic_trial import EconomicDecision
from marketworld.scenarios.economic_world import PublicWindow
from marketworld.scenarios.exam_stimulus import canonical
from marketworld.scenarios.network_world import (
    NetworkWorld, generate_nominal_physical_world, verify_nominal_physical_ledger,
    write_nominal_physical_ledger,
)
from marketworld.scenarios.nominal_physical_adapter import (
    ACCEPTED_LOGICAL, ACCEPTED_MARKET, OWN_FACT_LOGICAL, PUBLIC_MARKET,
    AcceptedPhysicalBoundary, NominalPhysicalAdapterV1, NominalPhysicalBranchV1,
    physical_shock_sha256,
)
from marketworld.scenarios.stimulus_projection import (
    FACT_VERSION, OWN_FACT_MARKET, OWN_FACT_ROUND, StimulusOrigin,
)

VERSION: Final = "marketworld-bound-blind-stimulus-projection-v1"


@dataclass(frozen=True, slots=True)
class BlindNominalArmAdapterV1:
    """Actual generator adapter; no placeholder zero-impact physical command."""
    arm: BlindArmPlanV1

    def __post_init__(self) -> None:
        if type(self.arm) is not BlindArmPlanV1:
            raise ValueError("exact private blind/control arm required")

    @property
    def has_physical(self) -> bool:
        return self.arm.physical is not None

    def baseline(self) -> NetworkWorld:
        world = generate_nominal_physical_world(self.arm.pair.config)
        if world.ledger_sha256 != self.arm.pair.baseline_ledger_sha256:
            raise ValueError("actual nominal baseline differs from private paired commitment")
        return world

    def write_baseline(self, path: Path) -> str:
        actual = write_nominal_physical_ledger(self.baseline(), path)
        if actual != self.arm.pair.baseline_ledger_sha256:
            raise ValueError("actual baseline ledger write differs")
        return actual

    def verify_baseline(self, path: Path) -> NetworkWorld:
        digest, world = verify_nominal_physical_ledger(self.arm.pair.config, path, physical_shock=None)
        if digest != self.arm.pair.baseline_ledger_sha256 or digest != world.ledger_sha256:
            raise ValueError("independent nominal baseline ledger differs")
        return world

    def _physical_adapter(self) -> NominalPhysicalAdapterV1:
        command = self.arm.physical
        if command is None:
            raise ValueError("H0 has no physical branch, fact or announcement")
        # Exact existing typed branch semantics, BUT bound to the new PRIVATE
        # per-arm execution SHA; not old Plan or known engineering identity.
        return NominalPhysicalAdapterV1(
            self.arm.pair.config, command, self.arm.commitment,
            physical_shock_sha256(command), self.arm.pair.baseline_ledger_sha256,
        )

    def branch(self, boundary: AcceptedPhysicalBoundary) -> NominalPhysicalBranchV1:
        return self._physical_adapter().branch(boundary)

    def write_branch(self, branch: NominalPhysicalBranchV1, path: Path) -> str:
        return self._physical_adapter().write_branch(branch, path)

    def verify_branch(self, boundary: AcceptedPhysicalBoundary, path: Path,
                      expected_candidate_ledger_sha256: str) -> NominalPhysicalBranchV1:
        return self._physical_adapter().verify_branch(boundary, path, expected_candidate_ledger_sha256)

    @staticmethod
    def public_window(world: NetworkWorld, market_window: int) -> PublicWindow:
        if type(market_window) is not int or not 1 <= market_window <= 720:
            raise ValueError("invalid actual formal market coordinate")
        return world.trading[market_window - 1]


class BlindStimulusProjectionV1:
    """New private progressive as-of projection; never serialize this object.

    Both H/H0 consume exactly the same due authored public events and same
    seed-driven baseline actor inputs until physical effect (w193). H may
    receive the committed own D6 fact but must explicitly hold; H0 receives
    no such packet. Competitor arms receive the same entitlement conditional
    on their committed physical treatment. No future truth is published.
    """

    def __init__(self, adapter: BlindNominalArmAdapterV1, run_id: str) -> None:
        if type(adapter) is not BlindNominalArmAdapterV1 or type(run_id) is not str or not run_id:
            raise ValueError("exact private prepared arm/run required")
        self._adapter = adapter
        self._run_id = run_id
        self._world = adapter.baseline()
        self._last = 0
        self._branch: NominalPhysicalBranchV1 | None = None
        self._fact_origin: StimulusOrigin | None = None

    @property
    def execution_commitment(self) -> str:
        return self._adapter.arm.commitment

    @property
    def has_physical(self) -> bool:
        return self._adapter.has_physical

    def bind_accepted_branch(self, branch: NominalPhysicalBranchV1) -> None:
        """Caller authenticates actual exchange D5 address before branch bind."""
        if (not self.has_physical or self._last != ACCEPTED_MARKET or self._branch is not None
                or type(branch) is not NominalPhysicalBranchV1
                or branch.core_sha256 != self.execution_commitment
                or branch.boundary.logical_tick != ACCEPTED_LOGICAL
                or branch != self._adapter.branch(branch.boundary)):
            raise ValueError("expected exact committed actual shock branch; H0 never branches")
        self._branch = branch
        self._world = branch._projection

    def next_public(self, market_window: int, logical_tick: int) -> PublicWindow:
        if (type(market_window) is not int or type(logical_tick) is not int
                or not 1 <= market_window <= 720 or market_window != self._last + 1
                or logical_tick != market_window + 120
                or (self.has_physical and market_window > ACCEPTED_MARKET and self._branch is None)):
            raise ValueError("blind/control projection requires actual sequential bound window")
        row = self._adapter.public_window(self._world, market_window)
        if (row.day, row.window) != ((market_window - 1) // 24, (market_window - 1) % 24):
            raise ValueError("actual blind/control public chronology differs")
        announcement = any(n.event_id.startswith("physical-director-") for n in row.news)
        if announcement != (self.has_physical and market_window == PUBLIC_MARKET):
            raise ValueError("unexpected/missing physical public announcement")
        due = tuple(
            event.news() for event in self._adapter.arm.pair.events
            if 1 + 4 * (event.release_round - 1) == market_window
        )
        existing = {n.event_id for n in row.news}
        if any(n.event_id in existing for n in due):
            raise ValueError("private authored event collides with public economic row")
        result = replace(row, news=row.news + due)
        self._last = market_window
        return result

    def own_fact(self, principal: ParticipantPrincipal, origin: StimulusOrigin) -> bytes | None:
        """Same own scope/cut law as shocked arm; H0 never has a fact.

        A typed principal alone is NOT auth. The outer bridge must validate
        exact own bearer and use trusted actual current post-background cut.
        """
        if (type(principal) is not ParticipantPrincipal or principal.run_id != self._run_id
                or RunManager.OBSERVATION_SCOPE not in principal.scopes
                or type(origin) is not StimulusOrigin or origin.market_window != self._last):
            raise ValueError("private own fact requires authenticated same-run scoped actual origin")
        arm = self._adapter.arm
        grant, command = arm.grant, arm.physical
        if grant is None or command is None:
            return None  # true null treatment, no hidden command in payload
        if principal.participant_id != grant.recipient_id or origin.market_window != OWN_FACT_MARKET:
            return None
        if (origin.logical_tick != OWN_FACT_LOGICAL or origin.decision_round != OWN_FACT_ROUND
                or self._branch is None or origin.revision < self._branch.boundary.revision
                or (self._fact_origin is not None and self._fact_origin != origin)):
            raise ValueError("committed own physical fact requires exact accepted D6 origin")
        body = {
            "version": FACT_VERSION, "issuer": "committed-script-operator",
            "kind": "committed_future_physical_action", "recipient_id": grant.recipient_id,
            "release_day": grant.release_day, "release_window": grant.release_window,
            "origin": asdict(origin),
            "action": {
                "target_kind": command.target_kind, "target": command.target,
                "effective_day": command.effective_day, "duration_days": command.duration_days,
                "capacity_bps": command.capacity_bps, "demand_bps": command.demand_bps,
                "service_bps": command.service_bps, "public_release_day": command.release_day,
                "public_release_window": command.release_window,
            },
        }
        self._fact_origin = origin
        return canonical({**body, "content_sha256": sha256(canonical(body)).hexdigest()})


def validate_blind_arm_decision(
    arm: BlindArmPlanV1, raw: bytes, *, expected_round: int, expected_revision: int,
) -> EconomicDecision:
    """Trusted pre-application typed gate; never rewrite an invalid control action.

    Controls explicitly submit empty actions. A nonempty control decision is
    an arm failure, not an operator-generated hold or silent order suppression.
    """
    if (type(arm) is not BlindArmPlanV1 or type(raw) is not bytes
            or type(expected_round) is not int or not 1 <= expected_round <= 180
            or type(expected_revision) is not int or expected_revision < 0):
        raise ValueError("invalid exact blind decision gate input")
    decision = EconomicDecision.model_validate_json(raw)
    if decision.round != expected_round or decision.observed_revision != expected_revision:
        raise ValueError("stale blind/control decision")
    if arm.is_control and decision.actions:
        raise ValueError("control must explicitly hold; no nonempty action accepted")
    return decision
