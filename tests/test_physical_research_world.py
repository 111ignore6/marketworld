"""Forward physical director tests, separate from live markets and official admission."""
from dataclasses import replace

import pytest

from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_accounting import audit_accounted_days
from marketworld.scenarios.network_world import generate_network_world, write_network_ledger
from marketworld.scenarios.physical_research_world import (
    branch_physical_world,
    verify_physical_ledger,
    write_physical_ledger,
)
from marketworld.scenarios.physical_shock_contract import PhysicalShock

BASE = WorldConfig(seed=42)
CMD = PhysicalShock(5, 8, 10, 0, "industry", "materials", 10, 6000, 8000, 15000)


def test_canonical_legacy_ledger_bytes_unchanged():
    expected = {
        42: "8890e8d7a8d45249ac5eca4c1cd6980ea7a4ab6d0a6e51a937f6b094f18e3b87",
        43: "8b5584be8adcfef7c19368089c46f4ce6715be3e7ae9b1fda88cca003d61e59a",
    }
    for seed, digest in expected.items():
        assert generate_network_world(WorldConfig(seed=seed)).ledger_sha256 == digest


@pytest.mark.parametrize("bad", [
    replace(CMD, effective_day=5), replace(CMD, release_day=7),
    replace(CMD, duration_days=21), replace(CMD, release_window=6),
    replace(CMD, target="unknown"), replace(CMD, service_bps=True),
    replace(CMD, capacity_bps=10001),
])
def test_invalid_commands_fail_closed(bad):
    with pytest.raises(ValueError):
        branch_physical_world(BASE, bad)


def test_actual_target_payment_prefix_disclosure_and_independent_audit(tmp_path):
    base = generate_network_world(BASE)
    world = branch_physical_world(BASE, CMD)
    candidate = world._projection
    assert candidate.truth[:128] == base.truth[:128]
    assert candidate.history == base.history
    assert [v for v in candidate.trading if v.day < 10] == [
        v for v in base.trading if v.day < 10
    ]
    assert candidate.truth[128] != base.truth[128]
    assert next(v for v in candidate.trading if v.day == 10).news
    assert candidate.summary["initial_money_minor"] == candidate.summary["final_money_minor"]
    with pytest.raises(ValueError, match="service payment"):
        audit_accounted_days(
            candidate.network_firms, candidate.opening,
            candidate.opening_external_cash_minor, candidate.truth,
        )
    with pytest.raises(ValueError, match="canonical NetworkWorld"):
        write_network_ledger(candidate, tmp_path / "official.jsonl")
    path = tmp_path / "physical.jsonl"
    digest = write_physical_ledger(world, path)
    obtained, regenerated = verify_physical_ledger(BASE, CMD, path)
    assert digest == obtained
    assert regenerated == world
    with pytest.raises(ValueError, match="retained physical ledger differs"):
        verify_physical_ledger(BASE, replace(CMD, demand_bps=7900), path)


def test_firm_scope_uses_actual_service_cost_only_for_target():
    base = generate_network_world(BASE)
    target = base.firms[0].symbol
    cmd = replace(CMD, target_kind="firm", target=target, capacity_bps=10000,
                  demand_bps=10000)
    world = branch_physical_world(BASE, cmd)._projection
    target_base = next(r for r in base.truth[128].flows if r.symbol == target)
    target_after = next(r for r in world.truth[128].flows if r.symbol == target)
    assert target_after.conversion_payments_minor > target_base.conversion_payments_minor
    for old, new in zip(base.truth[128].flows, world.truth[128].flows, strict=True):
        if old.symbol != target:
            assert new == old
