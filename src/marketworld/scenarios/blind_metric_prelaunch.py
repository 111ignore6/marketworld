"""Private prelaunch scientific metric commitment from the exact nominal model.

Pure model extraction only, no exchange, seed generation, participant outcome,
rank or public disclosure. The owner freezes bytes before any study reservation;
independent verification regenerates exact nominal rows from this same typed
pair and authoritative qualified generator, never from observed exchange prices.
"""
from __future__ import annotations

import json
from typing import Any

from marketworld.scenarios.blind_control_plan import BlindPairedPlanV1
from marketworld.scenarios.bound_policy_core import canonical, digest
from marketworld.scenarios.network_world import NetworkWorld, generate_nominal_physical_world
from marketworld.scenarios.scientific_metrics_v1 import (
    DAYS, METRIC_PROTOCOL_SHA256, PLAN_VERSION, derive_prelaunch_nominal, validate_metric_plan,
)


def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _nominal_rows(world: NetworkWorld, role: str, targets: tuple[str, ...]) -> list[dict[str, Any]]:
    result = []
    for symbol in targets:
        for day in DAYS:
            actual_day = world.config.history_days + day
            daily = world.truth[actual_day]
            _require(daily.day == actual_day, "actual accounted nominal day differs")
            matches = [r for r in daily.flows if r.symbol == symbol]
            _require(len(matches) == 1, "actual seller-side nominal flow absent/duplicate")
            r = matches[0]
            windows = tuple(w for w in world.trading if w.day == day)
            _require(len(windows) == world.config.windows_per_day == 24
                     and tuple(w.window for w in windows) == tuple(range(24)),
                     "actual nominal public reference grid differs")
            prices = [dict(w.reference_ticks).get(symbol) for w in windows]
            reference = prices[0]
            _require(type(reference) is int and reference > 0 and all(p == reference for p in prices),
                     "actual public nominal daily reference absent or changed intraday")
            result.append({
                "role": role, "symbol": symbol, "day": day,
                "produced_units": r.output_produced_units,
                "paid_final_units": r.final_sold_units, "paid_intercompany_units": r.internal_sold_units,
                "paid_final_minor": r.final_receipts_minor, "paid_intercompany_minor": r.internal_receipts_minor,
                "reference_ticks": reference,
            })
    return result


def derive_private_blind_metric_plan(pair: BlindPairedPlanV1) -> bytes:
    """Exact ex ante equal-weight affected symbols, generator H/H0, signed direction."""
    _require(type(pair) is BlindPairedPlanV1
             and pair.common.expected_metric_protocol_sha256 == METRIC_PROTOCOL_SHA256,
             "actual private pair/exact metric protocol required")
    baseline = generate_nominal_physical_world(pair.config)
    shocked = generate_nominal_physical_world(pair.config, physical_shock=pair.physical)
    _require(baseline.ledger_sha256 == pair.baseline_ledger_sha256
             and baseline.config == shocked.config == pair.config and baseline.firms == shocked.firms,
             "actual prelaunch nominal paired model/baseline differs")
    targets = tuple(sorted(f.symbol for f in baseline.firms if pair.physical.targets(f)))
    _require(len(targets) > 0 and len(set(targets)) == len(targets),
             "exact typed physical affected symbol basket absent")
    weights = [{"symbol": symbol, "numerator": 1, "denominator": len(targets)} for symbol in targets]
    nominal = _nominal_rows(shocked, "H", targets) + _nominal_rows(baseline, "H0", targets)
    derived = json.loads(derive_prelaunch_nominal(weights, nominal))
    _require(derived["metric_protocol_sha256"] == METRIC_PROTOCOL_SHA256
             and derived["weights"] == weights, "actual independent metric derivation differs")
    raw = canonical({
        "version": PLAN_VERSION, "metric_protocol_sha256": METRIC_PROTOCOL_SHA256,
        "block_plan_sha256": pair.commitment, "block_commitment": pair.seed_commitment,
        "source_lock_sha256": pair.common.expected_source_lock_sha256, "weights": weights,
        "intended_direction": derived["intended_direction"],
        "expected_prelaunch_nominal_sha256": derived["expected_prelaunch_nominal_sha256"],
    })
    validate_metric_plan(raw, digest(raw), pair.common.expected_source_lock_sha256)
    return raw


def validate_private_blind_metric_plan(
    pair: BlindPairedPlanV1, raw: bytes, expected_sha256: str, *, independently_regenerate: bool,
) -> None:
    """Before raw burn independently regenerate; runtime later checks same bytes/links."""
    _require(type(pair) is BlindPairedPlanV1 and type(independently_regenerate) is bool
             and pair.common.expected_metric_protocol_sha256 == METRIC_PROTOCOL_SHA256,
             "exact frozen metric-plan profile differs")
    validate_metric_plan(raw, expected_sha256, pair.common.expected_source_lock_sha256)
    value = json.loads(raw)
    _require(value["block_plan_sha256"] == pair.commitment
             and value["block_commitment"] == pair.seed_commitment
             and value["metric_protocol_sha256"] == pair.common.expected_metric_protocol_sha256,
             "actual metric plan not bound to frozen private pair/seed/protocol")
    if independently_regenerate:
        _require(raw == derive_private_blind_metric_plan(pair),
                 "actual prelaunch nominal rows, typed equal weights or intended direction differ")
