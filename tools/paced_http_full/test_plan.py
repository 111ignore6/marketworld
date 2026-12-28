from dataclasses import replace
from pathlib import Path

import pytest
from plan import Plan

from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import generate_network_world
from marketworld.scenarios.physical_research_world import branch_physical_world

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("seed", [42, 314159265])
@pytest.mark.parametrize(
    "scenario", ["normal", "speculation", "supply_crisis", "information_noise", "transition"]
)
def test_v2_exact_day_truth_and_mapped_origins(seed, scenario):
    a = generate_network_world(WorldConfig(seed, scenario))
    b = generate_network_world(WorldConfig(seed, scenario, windows_per_day=24))
    assert (
        a.truth == b.truth
        and a.history == b.history
        and a.firms == b.firms
        and a.private_events == b.private_events
    )
    assert all(x == replace(b.trading[4 * i], window=x.window) for i, x in enumerate(a.trading))
    assert all(not b.trading[i].news and not b.trading[i].disclosures for i in range(720) if i % 4)


def test_explicit_physical_zero_window_and_boundary():
    p = Plan("v2-scripted", ROOT / "tools/exam_stimulus_known_demo.json")
    assert p.commitment == "827c61370b98c1362558f906163ceba639620372bcd3445f751d7b900fd22ff4"
    assert [e["market_window"] for e in p.events] == [9, 17]
    with pytest.raises(ValueError):
        p.branch({"tick": 156, "completed_decisions": 36, "market_window": 36})
    a = branch_physical_world(WorldConfig(p.config.seed), p.command)._projection
    b = p.branch({"tick": 264, "completed_decisions": 36, "market_window": 144})._projection
    assert a.truth == b.truth and a.history == b.history
    assert all(x == replace(b.trading[4 * i], window=x.window) for i, x in enumerate(a.trading))
    with pytest.raises(ValueError):
        p.fact({"boundary": {"tick": 156}, "plan_sha256": p.commitment})
