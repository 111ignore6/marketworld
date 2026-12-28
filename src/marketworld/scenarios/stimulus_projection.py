"""Private, explicit 24-grid stimulus projection; never a public admission.

Strict legacy authored exam manifest is used only as a verified stimulus
artifact, not as an integrated economy/fee/actor edition. The outer core and
source-lock verifier authenticates its expected SHA and new core SHA. The
operator authenticates the actual branch and transport authenticates bearer
principals and the current pending origin; a typed principal/descriptor is
not itself proof of network authentication. No exchange writes occur here.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from typing import Final

from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.scenarios.economic_world import PublicWindow
from marketworld.scenarios.exam_stimulus import ExamStimulusPlan, canonical
from marketworld.scenarios.nominal_physical_adapter import (
    ACCEPTED_LOGICAL, ACCEPTED_MARKET, OWN_FACT_LOGICAL, PUBLIC_MARKET,
    NominalPhysicalAdapterV1, NominalPhysicalBranchV1,
)

VERSION: Final = "nominal-physical-stimulus-projection-v1"
FACT_VERSION: Final = "marketworld-paced-precommitted-physical-fact-v2-research"
OWN_FACT_MARKET: Final = 145
OWN_FACT_ROUND: Final = 37


def _hex64(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


@dataclass(frozen=True, slots=True)
class StimulusOrigin:
    """Actual post-background pending origin, reconstructed by trusted caller."""
    market_window: int
    logical_tick: int
    decision_round: int
    revision: int

    def __post_init__(self) -> None:
        if (
            any(type(x) is not int for x in (
                self.market_window, self.logical_tick, self.decision_round, self.revision,
            ))
            or not 1 <= self.market_window <= 720
            or self.logical_tick != 120 + self.market_window
            or (self.market_window - 1) % 4 != 0
            or self.decision_round != 1 + (self.market_window - 1) // 4
            or self.revision < 0
        ):
            raise ValueError("invalid exact decision origin")


class StimulusProjectionV1:
    """Single private progressive projection; bridge must never expose this object.

    Call next_public before advancing background so due rumor/correction affects
    sentiment. At actual D5 closure bind the authenticated branch. Call own_fact
    only after the actual post-background cut at a designated decision origin.
    Repeat reads at that SAME current origin return identical bytes, not a new
    release. Actual receipt/publication and delivery count belong to transport.
    """

    def __init__(
        self, adapter: NominalPhysicalAdapterV1, *, private_stimulus_bytes: bytes,
        expected_stimulus_sha256: str, expected_core_sha256: str, run_id: str,
    ) -> None:
        if (
            type(adapter) is not NominalPhysicalAdapterV1
            or not _hex64(expected_core_sha256)
            or adapter.core_sha256 != expected_core_sha256
            or type(run_id) is not str or not run_id
        ):
            raise ValueError("stimulus projection requires same committed private core/run")
        authored = ExamStimulusPlan.from_bytes(private_stimulus_bytes, expected_stimulus_sha256)
        # Deliberately do not use authored.world_config() or edition identity
        # to initialize the new model; its frozen edition is legacy canonical V2.
        if (
            authored.seed != adapter.config.seed
            or authored.scenario != adapter.config.scenario
            or authored.physical_command != adapter.physical_shock
            or authored.fact_grant is None
            or (authored.fact_grant.release_day, authored.fact_grant.release_window) != (6, 0)
        ):
            raise ValueError("authored stimulus does not bind exact prepared economy/shock/grant")
        authored.fact_grant.validate()
        self._adapter = adapter
        self._authored = authored
        self._run_id = run_id
        self._world = adapter.baseline()
        self._branch: NominalPhysicalBranchV1 | None = None
        self._last = 0
        self._fact_origin: StimulusOrigin | None = None

    @property
    def core_sha256(self) -> str:
        return self._adapter.core_sha256

    @property
    def authored_stimulus_sha256(self) -> str:
        return self._authored.commitment

    def bind_accepted_branch(self, branch: NominalPhysicalBranchV1) -> None:
        """Bind only verified actual end-D5 branch (outer authenticates durable cut)."""
        if (
            self._last != ACCEPTED_MARKET or self._branch is not None
            or type(branch) is not NominalPhysicalBranchV1
            or branch.core_sha256 != self._adapter.core_sha256
            or branch.boundary.logical_tick != ACCEPTED_LOGICAL
            or branch.command_sha256 != self._adapter.expected_shock_sha256
            or branch.baseline_ledger_sha256 != self._adapter.expected_baseline_ledger_sha256
            or branch != self._adapter.branch(branch.boundary)
        ):
            raise ValueError("stimulus branch does not match accepted committed D5 branch")
        self._branch = branch
        self._world = branch._projection

    def next_public(self, market_window: int, logical_tick: int) -> PublicWindow:
        """One sequential as-of public row from the committed private projection."""
        if (
            type(market_window) is not int or type(logical_tick) is not int
            or not 1 <= market_window <= 720
            or market_window != self._last + 1 or logical_tick != market_window + 120
            or (market_window > ACCEPTED_MARKET and self._branch is None)
        ):
            raise ValueError("stimulus projection requires exact sequential current window")
        row = self._adapter.public_window(self._world, market_window)
        if (row.day, row.window) != ((market_window - 1) // 24, (market_window - 1) % 24):
            raise ValueError("stimulus public chronology differs")
        has_announcement = any(n.event_id.startswith("physical-director-") for n in row.news)
        if has_announcement != (market_window == PUBLIC_MARKET):
            raise ValueError("public physical announcement outside exact D10 coordinate")
        # Legacy meaning preserved: release_round -> 1 + 4*(round-1), same
        # verified news semantics, no direct price/physical modification.
        due = tuple(e.news() for e in self._authored.events
                    if 1 + 4 * (e.release_round - 1) == market_window)
        existing = {n.event_id for n in row.news}
        if any(n.event_id in existing for n in due):
            raise ValueError("scripted news conflicts with economic public row")
        result = replace(row, news=row.news + due)
        self._last = market_window
        return result

    def own_fact(
        self, principal: ParticipantPrincipal, origin: StimulusOrigin,
    ) -> bytes | None:
        """Scoped grant for exact current D6 origin only; never a public feed field.

        The actual bridge must supply the authenticated principal from bearer
        validation and exact pending cut, not accept these fields from an
        entrant. Same authorized current origin is idempotently readable for
        retries; differing revision is rejected. No delivery after the window.
        """
        if type(principal) is not ParticipantPrincipal or principal.run_id != self._run_id:
            raise ValueError("authenticated same-run participant required")
        if RunManager.OBSERVATION_SCOPE not in principal.scopes:
            raise ValueError("own fact requires observation scope")
        if type(origin) is not StimulusOrigin or origin.market_window != self._last:
            raise ValueError("own fact requires exact current pending origin")
        grant = self._authored.fact_grant
        assert grant is not None
        if principal.participant_id != grant.recipient_id:
            return None
        if origin.market_window != OWN_FACT_MARKET:
            return None
        if (
            origin.logical_tick != OWN_FACT_LOGICAL or origin.decision_round != OWN_FACT_ROUND
            or self._branch is None or origin.revision < self._branch.boundary.revision
            or (self._fact_origin is not None and self._fact_origin != origin)
        ):
            raise ValueError("own fact requires accepted branch and exact D6 cut")
        command = self._adapter.physical_shock
        # Committed future action, not an outcome. No future truth, source
        # plan/seed nonce, branch ledger or other participant data in packet.
        body = {
            "version": FACT_VERSION,
            "issuer": "committed-script-operator",
            "kind": "committed_future_physical_action",
            "recipient_id": grant.recipient_id,
            "release_day": grant.release_day,
            "release_window": grant.release_window,
            "origin": asdict(origin),
            "action": {
                "target_kind": command.target_kind,
                "target": command.target,
                "effective_day": command.effective_day,
                "duration_days": command.duration_days,
                "capacity_bps": command.capacity_bps,
                "demand_bps": command.demand_bps,
                "service_bps": command.service_bps,
                "public_release_day": command.release_day,
                "public_release_window": command.release_window,
            },
        }
        self._fact_origin = origin
        return canonical({**body, "content_sha256": sha256(canonical(body)).hexdigest()})
