"""Operator-private versioned schedule commitment and scientific diagnostics.

Research never enters official control, matrix or CLI scoring.
"""

import json
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.scenarios.economic_world import (
    BPS,
    EconomicWorld,
    TruthDay,
    WorldConfig,
    generate_world,
)
from marketworld.scenarios.network_accounting import AccountedDay
from marketworld.scenarios.network_world import NetworkWorld, generate_network_world
from marketworld.scenarios.stochastic_schedule import RANGES, SCHEDULE_VERSION

ResearchWorld = EconomicWorld | NetworkWorld


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def hash_bytes(value: Any) -> str:
    return sha256(canonical(value)).hexdigest()


def schedule_commitment(world: ResearchWorld) -> dict[str, Any]:
    if world.schedule_version != SCHEDULE_VERSION:
        raise ValueError("not a stochastic research world")
    return {
        "schedule_version": world.schedule_version,
        "world_model": "economic-network-accounting-v2"
        if isinstance(world, NetworkWorld)
        else "economic-world-v1",
        "schedule_parameters_sha256": hash_bytes(RANGES),
        "world_config_sha256": hash_bytes(asdict(world.config)),
        "private_events_sha256": hash_bytes([asdict(e) for e in world.private_events]),
        "public_projection_sha256": hash_bytes(
            {
                "history": [asdict(v) for v in world.history],
                "trading": [asdict(v) for v in world.trading],
            }
        ),
        "private_truth_sha256": hash_bytes([asdict(d) for d in world.truth]),
        "eligibility_diagnostic": "counterfactual-cap-binding-paid-flow-v1-research",
    }


def independently_regenerate(
    world: ResearchWorld, config_path: Path, commitment_path: Path
) -> ResearchWorld:
    config_raw = config_path.read_bytes()
    commitment_raw = commitment_path.read_bytes()
    config = WorldConfig(**json.loads(config_raw))
    commitment = json.loads(commitment_raw)
    if config != world.config or commitment != schedule_commitment(world):
        raise ValueError("private schedule commitment differs")
    gen = generate_network_world if isinstance(world, NetworkWorld) else generate_world
    replay = gen(config, schedule_version=commitment["schedule_version"])
    if schedule_commitment(replay) != commitment or replay != world:
        raise ValueError("independently regenerated schedule differs")
    if config_path.read_bytes() != config_raw or commitment_path.read_bytes() != commitment_raw:
        raise ValueError("research commitment modified")
    return replay


def _firm_metrics(day: TruthDay | AccountedDay) -> dict[str, tuple[int, int, int]]:
    if isinstance(day, AccountedDay):
        return {
            r.symbol: (
                r.output_produced_units,
                r.internal_sold_units + r.final_sold_units,
                r.revenue_minor,
            )
            for r in day.flows
        }
    return {r.symbol: (r.production, r.sold, r.revenue_minor) for r in day.firms}


def eligibility_diagnostic(world: ResearchWorld) -> dict[str, Any]:
    """Precommitted diagnostic, never an event filter or resampling rule.

    Counterfactual normal's same-seed actual output is compared against raw
    shock-imposed production cap within the event. This eligibility is measured
    independently of candidate market prices and entrant performance. Paid flows
    are measured on actual target firms throughout shock plus two-day lag.
    V1 modeled revenues are explicitly not verified payment settlements.
    """
    events = tuple(e for e in world.private_events if e.capacity_bps < BPS)
    if not events:
        return {
            "status": "not-applicable",
            "rule": "counterfactual-cap-binding-paid-flow-v1-research",
        }
    if len(events) != 1:
        raise ValueError("diagnostic defined for single supply constraint")
    event = events[0]
    network = isinstance(world, NetworkWorld)
    gen = generate_network_world if network else generate_world
    base = gen(replace(world.config, scenario="normal"), schedule_version=world.schedule_version)
    firms = {f.symbol: f for f in world.firms if f.industry == event.industry}
    exposed = 0
    baseline_over_cap = 0
    production_delta = 0
    receipts_delta = 0
    absolute_receipt_delta = 0
    sold_delta = 0
    affected_count = 0
    start = world.config.history_days + event.effective_day
    end = start + event.duration_days
    follow = min(len(world.truth), end + 2)
    for day in range(start, follow):
        old_day, new_day = base.truth[day], world.truth[day]
        # Model-specific rows have identical symbol membership.
        old, new = _firm_metrics(old_day), _firm_metrics(new_day)
        for symbol, firm in firms.items():
            a_prod, a_sold, a_revenue = old[symbol]
            b_prod, b_sold, b_revenue = new[symbol]
            if day < end:
                exposed += 1
                cap = firm.capacity * event.capacity_bps // BPS
                if a_prod > cap:
                    affected_count += 1
                    baseline_over_cap += a_prod - cap
                production_delta += b_prod - a_prod
            receipt_change = b_revenue - a_revenue
            receipts_delta += receipt_change
            absolute_receipt_delta += abs(receipt_change)
            sold_delta += b_sold - a_sold
    status = (
        "nonbinding"
        if not affected_count
        else "binding-observed-receipt-change"
        if absolute_receipt_delta
        else "binding-no-observed-receipt-change"
    )
    return {
        "status": status,
        "rule": "counterfactual-cap-binding-paid-flow-v1-research",
        "receipt_basis": "actual paid settlements"
        if network
        else "modeled revenue, not paid settlements",
        "exposed_firm_days": exposed,
        "baseline_above_raw_cap_firm_days": affected_count,
        "baseline_excess_units": baseline_over_cap,
        "shock_period_production_delta_units": production_delta,
        "shock_plus_two_day_sold_delta_units": sold_delta,
        "shock_plus_two_day_receipts_delta_minor": receipts_delta,
        "shock_plus_two_day_absolute_receipts_delta_minor": absolute_receipt_delta,
    }
