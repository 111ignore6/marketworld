"""Public sentiment cannot depend on unreleased scenario truth."""
from dataclasses import asdict, replace

import pytest

from marketworld.scenarios.economic_world import (
    BPS,
    INDUSTRIES,
    PublicNews,
    PublicSentiment,
    WorldConfig,
    generate_world,
)


@pytest.mark.parametrize("scenario", [
    "normal", "speculation", "supply_crisis", "information_noise", "transition",
])
def test_five_scenarios_same_seed_public_only(scenario) -> None:
    world = generate_world(WorldConfig(42, scenario))
    normal = generate_world(WorldConfig(42, "normal"))
    model = PublicSentiment()
    repeated = PublicSentiment()
    snapshots = []
    for w in world.trading:
        actual = model.update(w)
        snapshots.append(dict(actual))
        assert actual == repeated.update(replace(w, reference_ticks=(), disclosures=(),
                                                 index_levels=(), macro_demand_bps=0))
        assert {industry for industry, _ in actual} == set(INDUSTRIES)
        for n in w.news:
            assert set(asdict(n)) == {"event_id", "headline", "unverified", "industry",
                                      "signal_bps", "corrects_event_id"}
    first = next((i for i, w in enumerate(world.trading) if w.news), len(world.trading))
    assert all(not any(s.values()) for s in snapshots[:first])
    if scenario in ("speculation", "information_noise"):
        assert world.truth == normal.truth
        assert [w.reference_ticks for w in world.trading] == [
            w.reference_ticks for w in normal.trading
        ]
    if scenario == "normal":
        assert first == len(world.trading)
    elif scenario == "speculation":
        assert first == 26 and snapshots[26]["technology"] == 2200
        assert 0 < snapshots[27]["technology"] < 2200
    elif scenario == "supply_crisis":
        assert first == 43 and snapshots[43]["materials"] == -1800
        assert -1800 < snapshots[44]["materials"] < 0
    elif scenario == "information_noise":
        assert first == 16 and snapshots[16]["energy"] == -1600
        assert snapshots[31]["energy"] < 0
        assert snapshots[32]["energy"] == 0
        assert all(s["energy"] == 0 for s in snapshots[32:])
    else:
        assert first == 36 and snapshots[36]["consumer"] == -1200
        assert snapshots[36]["technology"] == 1500


def test_correction_only_removes_target_and_decay_is_symmetric() -> None:
    w = generate_world(WorldConfig(1)).trading
    source = (
        PublicNews("one", "rumor", True, "energy", 1024),
        PublicNews("two", "other report", False, "energy", 2048),
        PublicNews("three", "outage", False, "materials", -1024),
    )
    model = PublicSentiment()
    model.update(replace(w[0], news=source))
    sentiments = dict(model.update(w[1]))
    assert sentiments["energy"] == 2976
    assert sentiments["materials"] == -992
    correction = PublicNews("clarification", "withdraw rumor", False, "energy", 0, "one")
    sentiments = dict(model.update(replace(w[2], news=(correction,))))
    assert sentiments["energy"] == (2048 * 31 // 32) * 31 // 32
    assert sentiments["materials"] == -((1024 * 31 // 32) * 31 // 32)


def test_invalid_or_future_correction_is_atomic() -> None:
    w = generate_world(WorldConfig(1)).trading
    model = PublicSentiment()
    positive = PublicNews("a", "positive", True, "energy", 500)
    future = PublicNews("correction", "claim", False, "energy", 0, "b")
    with pytest.raises(ValueError, match="earlier signal"):
        model.update(replace(w[0], news=(positive, future)))
    assert dict(model.update(replace(w[0], news=(positive,))))["energy"] == 500
    with pytest.raises(ValueError, match="increase"):
        model.update(w[0])
    with pytest.raises(ValueError, match="duplicate"):
        model.update(replace(w[1], news=(positive,)))
    wrong_industry = PublicNews("correction", "claim", False, "consumer", 0, "a")
    with pytest.raises(ValueError, match="industry"):
        model.update(replace(w[1], news=(wrong_industry,)))
    valid = replace(future, corrects_event_id="a")
    assert dict(model.update(replace(w[1], news=(valid,))))["energy"] == 0
    with pytest.raises(ValueError, match="earlier"):
        model.update(replace(w[2], news=(replace(valid, event_id="duplicate"),)))


def test_saturation_and_gap_decay() -> None:
    w = generate_world(WorldConfig(1)).trading
    model = PublicSentiment()
    news = tuple(PublicNews(str(i), "news", False, "energy", BPS) for i in range(2))
    assert dict(model.update(replace(w[0], news=news)))["energy"] == BPS
    assert dict(model.update(replace(w[1], day=1000)))["energy"] == 0
