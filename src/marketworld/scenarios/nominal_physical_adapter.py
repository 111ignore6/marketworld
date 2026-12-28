"""Operator-private adapter for the explicit nominal-physical economic profile.

The outer admission verifier authenticates immutable core/config/command bytes.
The operator/replay worker authenticates the actual durable exchange boundary,
including its head hash and state fingerprint. This module neither accepts an
entrant receipt nor accesses/mutates the exchange, and cannot prove that the
caller obtained a receipt from the real exchange. Never serialize its objects
to a participant. Only a current PublicWindow may cross that boundary.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Final, Iterable

from marketworld.scenarios.economic_world import PublicWindow, WorldConfig
from marketworld.scenarios.network_world import (
    NOMINAL_PHYSICAL_VERSION,
    NetworkWorld,
    generate_nominal_physical_world,
    verify_nominal_physical_ledger,
    write_nominal_physical_ledger,
)
from marketworld.scenarios.physical_shock_contract import PhysicalShock

VERSION: Final = "nominal-physical-adapter-v1"
ACCEPTED_LOGICAL: Final = 264
ACCEPTED_MARKET: Final = 144
ACCEPTED_DECISIONS: Final = 36
OWN_FACT_LOGICAL: Final = 265
EFFECTIVE_LOGICAL: Final = 313
EFFECTIVE_MARKET: Final = 193
PUBLIC_LOGICAL: Final = 361
PUBLIC_MARKET: Final = 241
ACCEPTED_TRUTH_DAYS: Final = 126
PRE_EFFECTIVE_TRUTH_DAYS: Final = 128


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _hex64(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def physical_shock_sha256(shock: PhysicalShock) -> str:
    if type(shock) is not PhysicalShock:
        raise ValueError("exact typed physical shock required")
    return sha256(_canonical(asdict(shock))).hexdigest()


def _prefix_sha256(domain: str, rows: Iterable[bytes]) -> str:
    digest = sha256()
    digest.update(_canonical({"version": VERSION, "domain": domain}) + b"\n")
    for row in rows:
        digest.update(row)
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class AcceptedPhysicalBoundary:
    logical_tick: int
    market_tick: int
    decision_round: int
    head_sequence: int
    head_sha256: str
    state_fingerprint: str
    revision: int

    def __post_init__(self) -> None:
        if (
            any(type(v) is not int for v in (
                self.logical_tick, self.market_tick, self.decision_round,
                self.head_sequence, self.revision,
            ))
            or (self.logical_tick, self.market_tick, self.decision_round) != (
                ACCEPTED_LOGICAL, ACCEPTED_MARKET, ACCEPTED_DECISIONS,
            )
            or self.head_sequence < 1 or self.revision < 0
            or not _hex64(self.head_sha256) or not _hex64(self.state_fingerprint)
        ):
            raise ValueError("invalid exact end-D5 durable boundary descriptor")


@dataclass(frozen=True, slots=True)
class NominalPhysicalBranchV1:
    """Private accepted branch and prefix evidence, not a public receipt."""
    core_sha256: str
    boundary: AcceptedPhysicalBoundary
    command_sha256: str
    baseline_ledger_sha256: str
    candidate_ledger_sha256: str
    prefix_truth_sha256: str
    prefix_public_sha256: str
    pre_effective_truth_sha256: str
    pre_effective_public_sha256: str
    _projection: NetworkWorld


def _truth_rows(world: NetworkWorld, count: int) -> tuple[bytes, ...]:
    # Exclude the header intentionally: baseline shock=null and branch shock
    # differs. The complete header is bound separately by the ledger digest.
    it = world.ledger_chunks()
    next(it)
    rows = tuple(it)
    if len(rows) != 150:
        raise ValueError("unexpected nominal ledger chronology")
    return rows[:count]


def _public_rows(world: NetworkWorld, market_count: int) -> tuple[bytes, ...]:
    if len(world.history) != 120 or len(world.trading) != 720:
        raise ValueError("unexpected nominal public horizon")
    return tuple(_canonical(asdict(w)) + b"\n" for w in (
        *world.history, *world.trading[:market_count],
    ))


def _compare_prefix(baseline: NetworkWorld, candidate: NetworkWorld,
                    count: int, market_count: int, label: str) -> tuple[str, str]:
    base_truth = _truth_rows(baseline, count)
    base_public = _public_rows(baseline, market_count)
    if base_truth != _truth_rows(candidate, count) or base_public != _public_rows(candidate, market_count):
        raise ValueError(f"nominal physical {label} prefix differs")
    return (
        _prefix_sha256(f"{label}-truth-{count}", base_truth),
        _prefix_sha256(f"{label}-public-120+{market_count}", base_public),
    )


@dataclass(frozen=True, slots=True)
class NominalPhysicalAdapterV1:
    """Private frozen core-derived config; no alternate admission identity."""
    config: WorldConfig
    physical_shock: PhysicalShock
    core_sha256: str
    expected_shock_sha256: str
    expected_baseline_ledger_sha256: str

    def __post_init__(self) -> None:
        cfg = self.config
        shock = self.physical_shock
        if (
            type(cfg) is not WorldConfig
            or (cfg.scenario, cfg.firms, cfg.background_traders, cfg.history_days,
                cfg.trading_days, cfg.windows_per_day, cfg.fee_bps,
                cfg.initial_participant_cash_minor, cfg.real_seconds, cfg.settlement)
            != ("normal", 20, 100, 120, 30, 24, 5, 100_000_000, 3600, "T+0")
            or type(shock) is not PhysicalShock
            or (shock.accepted_after_day, shock.effective_day, shock.release_day, shock.release_window)
            != (5, 8, 10, 0)
            or not _hex64(self.core_sha256)
            or not _hex64(self.expected_shock_sha256)
            or not _hex64(self.expected_baseline_ledger_sha256)
            or physical_shock_sha256(shock) != self.expected_shock_sha256
        ):
            raise ValueError("nominal physical adapter requires exact committed 24-grid profile")
        # Full target/rate validation in the existing typed shock contract.
        from marketworld.scenarios.economic_world import build_firms
        shock.validate(cfg, build_firms(cfg))

    def baseline(self) -> NetworkWorld:
        """Reconstruct private nominal baseline; no cash or exchange operation."""
        baseline = generate_nominal_physical_world(self.config)
        if baseline.ledger_sha256 != self.expected_baseline_ledger_sha256:
            raise ValueError("nominal physical baseline ledger commitment differs")
        return baseline

    def _compare(
        self, boundary: AcceptedPhysicalBoundary, candidate: NetworkWorld,
    ) -> NominalPhysicalBranchV1:
        if type(boundary) is not AcceptedPhysicalBoundary:
            raise ValueError("exact authenticated boundary descriptor required")
        baseline = self.baseline()
        if candidate.config != baseline.config or (
            candidate.firms, candidate.network_firms, candidate.opening,
            candidate.opening_external_cash_minor, candidate.schedule_version,
        ) != (
            baseline.firms, baseline.network_firms, baseline.opening,
            baseline.opening_external_cash_minor, baseline.schedule_version,
        ):
            raise ValueError("nominal physical baseline model/genesis differs")
        # Exact private header must bind the same explicit economic profile and shock.
        for world, shock in ((baseline, None), (candidate, self.physical_shock)):
            header = json.loads(next(world.ledger_chunks()))
            if header.get("version") != NOMINAL_PHYSICAL_VERSION or header.get("research", {}).get(
                "physical_shock"
            ) != (asdict(shock) if shock else None):
                raise ValueError("nominal physical ledger model/command differs")
        truth, public = _compare_prefix(
            baseline, candidate, ACCEPTED_TRUTH_DAYS, ACCEPTED_MARKET, "accepted-D5",
        )
        before_effect_truth, before_effect_public = _compare_prefix(
            baseline, candidate, PRE_EFFECTIVE_TRUTH_DAYS, EFFECTIVE_MARKET - 1, "before-effective-D8",
        )
        # Public announcement is exact D10/w241, not D8 or D6. Ordinary
        # lagged disclosure may reflect changed economics earlier; never
        # require identical public observations after the effective boundary.
        release = [
            w for w, view in enumerate(candidate.trading, 1)
            if any(n.event_id.startswith("physical-director-") for n in view.news)
        ]
        if release != [PUBLIC_MARKET]:
            raise ValueError("physical announcement differs from committed D10 release")
        return NominalPhysicalBranchV1(
            self.core_sha256, boundary, self.expected_shock_sha256,
            baseline.ledger_sha256, candidate.ledger_sha256, truth, public,
            before_effect_truth, before_effect_public, candidate,
        )

    def branch(self, boundary: AcceptedPhysicalBoundary) -> NominalPhysicalBranchV1:
        """Apply exact committed private branch after outer actual D5 authentication."""
        if type(boundary) is not AcceptedPhysicalBoundary:
            raise ValueError("exact authenticated boundary descriptor required")
        candidate = generate_nominal_physical_world(self.config, physical_shock=self.physical_shock)
        return self._compare(boundary, candidate)

    def write_branch(self, branch: NominalPhysicalBranchV1, path: Path) -> str:
        if type(branch) is not NominalPhysicalBranchV1 or branch != self.branch(branch.boundary):
            raise ValueError("unbound nominal physical branch")
        result = write_nominal_physical_ledger(branch._projection, path)
        if result != branch.candidate_ledger_sha256:
            raise ValueError("nominal physical ledger write digest differs")
        return result

    def verify_branch(self, boundary: AcceptedPhysicalBoundary, path: Path,
                      expected_candidate_ledger_sha256: str) -> NominalPhysicalBranchV1:
        """Independent ledger reconstruction, trusted expected branch digest required."""
        if not _hex64(expected_candidate_ledger_sha256):
            raise ValueError("trusted exact expected branch ledger digest required")
        digest, candidate = verify_nominal_physical_ledger(
            self.config, path, physical_shock=self.physical_shock,
        )
        result = self._compare(boundary, candidate)
        if digest != expected_candidate_ledger_sha256 or digest != result.candidate_ledger_sha256:
            raise ValueError("nominal physical branch ledger commitment differs")
        return result

    @staticmethod
    def public_window(projection: NetworkWorld, market_tick: int) -> PublicWindow:
        """One as-of row; outer runtime must enforce current actual tick and add due scripted news."""
        if type(market_tick) is not int or not 1 <= market_tick <= 720:
            raise ValueError("invalid exact formal market tick")
        return projection.trading[market_tick - 1]


def prepare_nominal_physical_adapter(
    config: WorldConfig, physical_shock: PhysicalShock, *,
    core_sha256: str, expected_shock_sha256: str, expected_baseline_ledger_sha256: str,
) -> NominalPhysicalAdapterV1:
    adapter = NominalPhysicalAdapterV1(
        config, physical_shock, core_sha256, expected_shock_sha256, expected_baseline_ledger_sha256,
    )
    adapter.baseline()  # fail closed at preparation, before exchange I/O
    return adapter
