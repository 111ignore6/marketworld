"""Offline forward-branch generator; never a live exchange mutation or official model."""
from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path

from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import (
    MAX_LEDGER_LINE,
    NetworkWorld,
    _canonical,
    _generate_network_world,
    generate_network_world,
)
from marketworld.scenarios.physical_shock_contract import (
    PHYSICAL_DIRECTOR_VERSION,
    PhysicalShock,
)


@dataclass(frozen=True, slots=True)
class PhysicalResearchWorld:
    command: PhysicalShock
    prefix_truth_sha256: str
    prefix_public_sha256: str
    _projection: NetworkWorld

    def ledger_chunks(self) -> Iterator[bytes]:
        chunks = self._projection.ledger_chunks()
        header = json.loads(next(chunks))
        header["version"] = PHYSICAL_DIRECTOR_VERSION
        header["operator_research_only"] = True
        header["command"] = asdict(self.command)
        header["prefix_truth_sha256"] = self.prefix_truth_sha256
        header["prefix_public_sha256"] = self.prefix_public_sha256
        yield _canonical(header) + b"\n"
        yield from chunks

    @property
    def ledger_sha256(self) -> str:
        h = sha256()
        for chunk in self.ledger_chunks():
            h.update(chunk)
        return h.hexdigest()


def branch_physical_world(config: WorldConfig, command: PhysicalShock) -> PhysicalResearchWorld:
    """Regenerate causally from genesis and prove the completed prefix has not changed.

    No exchange state is mutated or resumed; this is an offline counterfactual.
    Caller-supplied historical state is not trusted; exact prior truth and public
    projection are compared against fresh canonical regeneration.
    """
    if type(command) is not PhysicalShock:
        raise ValueError("exact typed physical shock required")
    canonical = generate_network_world(config)
    command.validate(config, canonical.firms)
    branch = _generate_network_world(config, physical_shock=command)
    n = config.history_days + command.accepted_after_day + 1
    prior_public = tuple(v for v in canonical.trading if v.day <= command.accepted_after_day)
    branched_public = tuple(v for v in branch.trading if v.day <= command.accepted_after_day)
    if (
        canonical.truth[:n] != branch.truth[:n]
        or canonical.history != branch.history
        or prior_public != branched_public
    ):
        raise ValueError("physical branch changed completed prefix")
    first_change = min((command.effective_day + 2, 0),
                       (command.release_day, command.release_window))
    if tuple(v for v in canonical.trading if (v.day, v.window) < first_change) != tuple(
        v for v in branch.trading if (v.day, v.window) < first_change
    ):
        raise ValueError("physical branch leaked future information")
    prior_truth = sha256(_canonical([asdict(v) for v in canonical.truth[:n]])).hexdigest()
    public = sha256(
        _canonical([asdict(v) for v in (*canonical.history, *prior_public)])
    ).hexdigest()
    return PhysicalResearchWorld(command, prior_truth, public, branch)


def write_physical_ledger(world: PhysicalResearchWorld, path: Path) -> str:
    if type(world) is not PhysicalResearchWorld:
        raise ValueError("physical research ledger requires dedicated wrapper")
    h = sha256()
    with path.open("xb") as f:
        for chunk in world.ledger_chunks():
            f.write(chunk)
            h.update(chunk)
    return h.hexdigest()


def verify_physical_ledger(
    config: WorldConfig, command: PhysicalShock, path: Path,
) -> tuple[str, PhysicalResearchWorld]:
    """Trusted command and config regenerate the independently audited full ledger."""
    world = branch_physical_world(config, command)
    h = sha256()
    with path.open("rb") as f:
        for chunk in world.ledger_chunks():
            if f.readline(MAX_LEDGER_LINE + 1) != chunk:
                raise ValueError("retained physical ledger differs")
            h.update(chunk)
        if f.read(1):
            raise ValueError("unexpected physical ledger trailing evidence")
    return h.hexdigest(), world
