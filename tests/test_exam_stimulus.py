from __future__ import annotations

import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from marketworld.scenarios.exam_stimulus import (
    ExamPublicEvent,
    ExamStimulusPlan,
    canonical,
    load_exam_plan,
    require_same_plan,
)
from marketworld.scenarios.physical_selective_fact import PhysicalFactGrant
from marketworld.scenarios.physical_shock_contract import PhysicalShock

FIXTURE = Path(__file__).resolve().parents[1] / "tools/exam_stimulus_known_demo.json"
PLAN_SHA = "2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
SCRIPT_SHA = "db615a56669c5370773badfba930055e0ebf0731caca7ccbfd1956c13ea27eb0"
EDITION_SHA = "5968a1992ea1fad6c5e7d0b32d1a058c685a37e45713dc437cafbd1fdc0eac70"
RUMOR = ExamPublicEvent(
    "director-rumor", "rumor", "public", "materials", 3, "Unconfirmed shortage.", 5000,
)
CORRECTION = ExamPublicEvent(
    "director-correction", "correction", "public", "materials", 5,
    corrects_event_id="director-rumor",
)
COMMAND = PhysicalShock(5, 8, 10, 0, "industry", "materials", 10, 6000, 8000, 15000)
NONCE = "a" * 64


def test_exact_known_fixture():
    plan = load_exam_plan(FIXTURE, PLAN_SHA)
    assert plan.seed == 314159265
    assert plan.commitment == PLAN_SHA
    assert plan.script_sha256 == SCRIPT_SHA
    assert plan.edition_sha256 == EDITION_SHA
    assert plan.canonical_bytes() == FIXTURE.read_bytes()
    assert plan.world_config().scenario == "normal"
    assert plan.world_config().firms == 20 and plan.world_config().background_traders == 100
    assert plan.edition_identity()["decision_timeout_seconds"] == 30
    assert plan.edition_identity()["transport"] == "authenticated-external-http"
    assert plan.physical_command == COMMAND and plan.fact_grant == PhysicalFactGrant()
    assert plan.identity()["ranking_eligible"] is False
    assert set(plan.public_commitment()) == {
        "version", "mode", "profile", "plan_sha256", "seed_commitment", "ranking_eligible",
    }
    records = plan.compiled_events()
    assert records[0]["news"]["unverified"] is True
    assert records[0]["news"]["signal_bps"] == 5000
    assert records[1]["news"]["corrects_event_id"] == "director-rumor"
    assert records[1]["news"]["unverified"] is False
    records[0]["news"]["headline"] = "edited detached copy"
    assert plan.compiled_events()[0]["news"]["headline"] != "edited detached copy"
    require_same_plan(PLAN_SHA, plan, ExamStimulusPlan.from_bytes(FIXTURE.read_bytes(), PLAN_SHA))


def test_manifest_tamper_or_noncanonical_rejected():
    raw = FIXTURE.read_bytes()
    with pytest.raises(ValueError, match="bytes differ"):
        ExamStimulusPlan.from_bytes(raw+b" ", PLAN_SHA)
    changed = json.loads(raw)
    changed["script_sha256"] = "0" * 64
    bad = canonical(changed)+b"\n"
    with pytest.raises(ValueError, match="noncanonical"):
        ExamStimulusPlan.from_bytes(bad, sha256(bad).hexdigest())
    duplicate = raw.replace(b'"scenario":"normal"', b'"scenario":"normal","scenario":"normal"')
    with pytest.raises(ValueError, match="noncanonical"):
        ExamStimulusPlan.from_bytes(duplicate, sha256(duplicate).hexdigest())
    extra = canonical({**json.loads(raw), "future_realized_income": 1234})+b"\n"
    with pytest.raises(ValueError, match="noncanonical"):
        ExamStimulusPlan.from_bytes(extra, sha256(extra).hexdigest())
    pretty = json.dumps(json.loads(raw), indent=2).encode()+b"\n"
    with pytest.raises(ValueError, match="noncanonical"):
        ExamStimulusPlan.from_bytes(pretty, sha256(pretty).hexdigest())


@pytest.mark.parametrize("bad", (
    {"kind":"truth"}, {"audience":"entrant:entrant"}, {"signal_bps":True},
    {"release_round":181}, {"event_id":"physical-director-materials"},
    {"headline":"bad\ncontrol"}, {"signal_bps":10001}, {"industry":"nonsense"},
))
def test_wrong_event_fields(bad):
    with pytest.raises(ValueError):
        replace(RUMOR, **bad)


@pytest.mark.parametrize("events", (
    (CORRECTION,),
    (CORRECTION, RUMOR),
    (RUMOR, RUMOR),
    (RUMOR, replace(CORRECTION, industry="energy")),
    (replace(CORRECTION, release_round=3), RUMOR),
    (RUMOR, CORRECTION, replace(CORRECTION, release_round=6, event_id="director-second")),
))
def test_event_order_and_correction_scope(events):
    with pytest.raises(ValueError):
        ExamStimulusPlan(314159265, NONCE, events)


def test_physical_and_fact_exact_future_scope():
    with pytest.raises(ValueError, match="requires"):
        ExamStimulusPlan(314159265, NONCE, fact_grant=PhysicalFactGrant())
    with pytest.raises(ValueError, match="D5"):
        ExamStimulusPlan(314159265, NONCE, physical_command=replace(COMMAND, accepted_after_day=4))
    with pytest.raises(ValueError, match="precede"):
        ExamStimulusPlan(
            314159265, NONCE,
            physical_command=replace(COMMAND, effective_day=6), fact_grant=PhysicalFactGrant(),
        )
    with pytest.raises(ValueError, match="grant"):
        ExamStimulusPlan(
            314159265, NONCE,
            physical_command=COMMAND, fact_grant=PhysicalFactGrant("bg-0001"),
        )


def test_same_exact_plan_required():
    plan=ExamStimulusPlan(314159265, NONCE, (RUMOR, CORRECTION))
    same=ExamStimulusPlan.from_bytes(plan.canonical_bytes(), plan.commitment)
    require_same_plan(plan.commitment, plan, same)
    changed=replace(plan, events=(replace(RUMOR, signal_bps=10), CORRECTION))
    assert changed.script_sha256 != plan.script_sha256
    with pytest.raises(ValueError, match="share exact"):
        require_same_plan(plan.commitment, plan, changed)
    changed_seed=replace(plan, seed_nonce="b"*64)
    assert changed_seed.seed_commitment != plan.seed_commitment
    with pytest.raises(ValueError, match="share exact"):
        require_same_plan(plan.commitment, plan, changed_seed)


def test_capacity_and_edition_guards():
    nine = tuple(ExamPublicEvent(f"director-r{i}", "rumor", "public", "materials", 1, "x", 1)
                 for i in range(9))
    with pytest.raises(ValueError, match="simultaneous"):
        ExamStimulusPlan(314159265, NONCE, nine)
    with pytest.raises(ValueError, match="edition"):
        ExamStimulusPlan(314159265, NONCE, scenario="speculation")
    with pytest.raises(ValueError, match="edition"):
        ExamStimulusPlan(314159265, NONCE, engine_base_commit="0"*40)
    with pytest.raises(ValueError, match="seed"):
        ExamStimulusPlan(True, NONCE)
