"""Scientific research gates: no fixed schedule promotion or official scoring."""

import json
from dataclasses import asdict, replace
from hashlib import sha256

import pytest

from marketworld.scenarios.economic_matrix_dispatch import _validate_report
from marketworld.scenarios.economic_world import PublicSentiment, WorldConfig, generate_world
from marketworld.scenarios.network_world import (
    generate_network_world,
    verify_network_ledger,
    write_network_ledger,
)
from marketworld.scenarios.research_schedule import independently_regenerate, schedule_commitment
from marketworld.scenarios.stochastic_schedule import SCHEDULE_VERSION

SCENARIOS = ("normal", "speculation", "information_noise", "supply_crisis", "transition")


@pytest.mark.parametrize("gen", [generate_world, generate_network_world])
@pytest.mark.parametrize(
    "seed", [int.from_bytes(sha256(f"schedule-ci/{i}".encode()).digest(), "big") for i in range(4)]
)
def test_stochastic_causality_and_replay(gen, seed):
    config = WorldConfig(seed, firms=5)
    normal = gen(config, schedule_version=SCHEDULE_VERSION)
    for scene in SCENARIOS:
        cfg = replace(config, scenario=scene)
        world = gen(cfg, schedule_version=SCHEDULE_VERSION)
        assert world == gen(cfg, schedule_version=SCHEDULE_VERSION)
        assert world.history == normal.history
        events = world.private_events
        earliest = min(
            [e.release_day * 6 + e.release_window for e in events]
            + [
                (e.effective_day + 2) * 6
                for e in events
                if e.capacity_bps < 10000 or e.demand_bps != 10000
            ]
            + [180]
        )
        assert world.trading[:earliest] == normal.trading[:earliest]
        assert all(e.effective_day + e.duration_days <= 30 and e.release_day < 30 for e in events)
        published = {n.event_id: (v.day, v.window, n) for v in world.trading for n in v.news}
        assert len(published) == len(events)
        for e in events:
            assert published[e.event_id][:2] == (e.release_day, e.release_window)
            if e.corrects_event_id:
                assert published[e.corrects_event_id][:2] < published[e.event_id][:2]
        if scene in ("normal", "speculation", "information_noise"):
            assert world.truth == normal.truth
        if scene == "information_noise":
            correction = events[1]
            sentiment = PublicSentiment()
            for v in world.trading:
                result = dict(sentiment.update(v))
                if (v.day, v.window) == (correction.release_day, correction.release_window):
                    assert result[correction.industry] == 0
        assert all(
            d.published_day == v.day and d.effective_day == v.day - 2
            for v in world.trading
            for d in v.disclosures
        )


@pytest.mark.parametrize("gen", [generate_world, generate_network_world])
def test_research_commitment_tamper_and_admission(gen, tmp_path):
    config = WorldConfig(42, "information_noise", firms=5)
    world = gen(config, schedule_version=SCHEDULE_VERSION)
    cc = tmp_path / "config.json"
    cp = tmp_path / "private.json"
    cc.write_text(json.dumps(asdict(config)))
    commitment = schedule_commitment(world)
    cp.write_text(json.dumps(commitment))
    assert independently_regenerate(world, cc, cp) == world
    if gen is generate_network_world:
        ledger = tmp_path / "ledger.jsonl"
        digest = write_network_ledger(world, ledger)
        assert verify_network_ledger(world, ledger)[0] == digest
        ledger.write_bytes(
            ledger.read_bytes().replace(SCHEDULE_VERSION.encode(), b"fixed-engineering-v1")
        )
        with pytest.raises(ValueError, match="ledger differs"):
            verify_network_ledger(world, ledger)
    commitment["private_events_sha256"] = "0" * 64
    cp.write_text(json.dumps(commitment))
    with pytest.raises(ValueError, match="commitment differs"):
        independently_regenerate(world, cc, cp)
    with pytest.raises(ValueError, match="standalone research evidence"):
        _validate_report(
            {"status": "completed", "research_schedule_version": SCHEDULE_VERSION}, {}, {}
        )


def test_fixed_world_default_ledger_unchanged():
    world = generate_network_world(WorldConfig(42, "normal", firms=5))
    assert world == generate_network_world(world.config, schedule_version="fixed-engineering-v1")
    assert "schedule_version" not in json.loads(next(world.ledger_chunks()))
    assert world.ledger_sha256 == "eebe640300485b464de2b23b7cba3b17b5f5a8bc103568ba56fe7a35e1356ade"
