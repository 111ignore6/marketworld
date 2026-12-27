"""Versioned role allocation removes alias without changing accepted cyclic default."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from typing import cast

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.scenarios.background_market import (
    DEFAULT_BACKGROUND_ROLE_ALLOCATION,
    ROLES,
    BackgroundRoleAllocationPolicy,
    build_roster,
)
from marketworld.scenarios.economic_trial import _replay, cash_baseline, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig, generate_world

CANDIDATE: BackgroundRoleAllocationPolicy = "seeded-stratified-v1"


@pytest.mark.parametrize(("firms", "count"), [(12, 50), (20, 100), (50, 500), (100, 1000)])
def test_stratified_finite_deterministic_population(firms, count):
    specs = tuple(
        InstrumentSpec(f"F{i:03}", f"F{i:03}", initial_price_ticks=2000) for i in range(firms)
    )
    shares = {s.instrument_id: 100_000 for s in specs}
    options = {"listed_shares": shares, "liquidity_profile": "notional-v1"}
    default = build_roster(specs, count, 42, **options)
    assert default == build_roster(
        specs,
        count,
        42,
        background_role_allocation_policy=DEFAULT_BACKGROUND_ROLE_ALLOCATION,
        **options,
    )
    new = build_roster(specs, count, 42, background_role_allocation_policy=CANDIDATE, **options)
    assert new == build_roster(
        tuple(reversed(specs)),
        count,
        42,
        background_role_allocation_policy=CANDIDATE,
        **options,
    )
    alternate = build_roster(
        specs,
        count,
        43,
        background_role_allocation_policy=CANDIDATE,
        **options,
    )
    assert [(t.participant_id, t.symbol) for t in new] == [
        (t.participant_id, t.symbol) for t in default
    ]
    assert [t.role for t in new] != [t.role for t in alternate]
    assert len({t.participant_id for t in new}) == count
    assert all(t.role == "maker" for t in new[:firms])
    assert all(
        t.initial_cash_minor == 100_000_000 and t.initial_quantity > 0 and t.lots > 0 for t in new
    )
    positions = Counter()
    for t in new:
        positions[t.symbol] += t.initial_quantity
    assert all(0 < q <= 80_000 for q in positions.values())
    by_symbol = defaultdict(list)
    for t in new[firms:]:
        by_symbol[t.symbol].append(t.role)
    for roles in by_symbol.values():
        for start in range(0, len(roles), len(ROLES)):
            block = roles[start : start + len(ROLES)]
            assert len(set(block)) == len(block)
    # All full extra rounds are balanced across roles, exact if firms divisible by 5.
    for start in range(firms, count, firms):
        block = new[start : start + firms]
        if len(block) == firms:
            counts = Counter(t.role for t in block)
            assert max(counts.values()) - min(counts.values()) <= 1
    if firms == 20:
        # Four roles among the four extras of every symbol; hence no industry
        # can contain only one strategy, nor only makers, as in cyclic alias.
        assert all(len(set(roles)) == 4 for roles in by_symbol.values())
        assert Counter(t.role for t in new) == {
            "maker": 36,
            "value": 16,
            "momentum": 16,
            "noise": 16,
            "liquidity": 16,
        }
        sectors = defaultdict(set)
        for i, spec in enumerate(specs):
            sectors[i % 5].update(by_symbol[spec.instrument_id])
        assert all(len(roles) >= 4 for roles in sectors.values())


def test_invalid_allocation_fails_before_trial(tmp_path: Path):
    with pytest.raises(ValueError, match="invalid background role allocation"):
        run_economic_trial(
            WorldConfig(1, firms=5, background_traders=5),
            tmp_path / "bad",
            cash_baseline,
            background_role_allocation_policy=cast(BackgroundRoleAllocationPolicy, "bad"),
        )
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize("history", ["reference", "traded-v1", "continuous-v1"])
def test_stratified_trial_replay_with_exact_version(tmp_path: Path, history):
    config = WorldConfig(42, firms=5, background_traders=10)
    options = dict(
        history_mode=history,
        maker_policy="inventory-v1",
        liquidity_profile="notional-v1",
        range_codec="zstd-9",
    )
    reports = {}
    for policy in (DEFAULT_BACKGROUND_ROLE_ALLOCATION, CANDIDATE):
        root = tmp_path / policy
        r = run_economic_trial(
            config, root, cash_baseline, background_role_allocation_policy=policy, **options
        )
        assert r["recovery_verified"]
        assert r["background_role_allocation_policy"] == policy
        if history != "reference":
            assert r["traded_prehistory"]["background_role_allocation_policy"] == policy
            assert r["traded_prehistory"]["recovery_verified"]
        reports[policy] = r
    baseline, candidate = reports[DEFAULT_BACKGROUND_ROLE_ALLOCATION], reports[CANDIDATE]
    assert baseline["public_projection_sha256"] == candidate["public_projection_sha256"]
    assert baseline["state_fingerprint"] != candidate["state_fingerprint"]
    # Replaying the experimental DB against the historical genesis is invalid,
    # even if the policy-specific report is stripped of its policy key.
    with pytest.raises(ValueError, match="opening assets differ"):
        _replay(
            tmp_path / CANDIDATE / "market.sqlite3",
            generate_world(config),
            liquidity_profile="notional-v1",
            history_mode=history,
            expected_history=candidate.get("traded_prehistory"),
        )
    actual = _replay(
        tmp_path / CANDIDATE / "market.sqlite3",
        generate_world(config),
        liquidity_profile="notional-v1",
        history_mode=history,
        expected_actions=candidate,
        expected_history=candidate.get("traded_prehistory"),
        background_role_allocation_policy=CANDIDATE,
    )
    assert actual[0] == candidate["state_fingerprint"]
    assert actual[1] == candidate["independent_metrics"]
    assert actual[3] == candidate["terminal_liquidation"]
