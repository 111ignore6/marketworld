"""Information timing and private passive execution in opt-in JSONL v2."""

import json
from pathlib import Path

import pytest

from marketworld.scenarios.information import InformationPlan, InformationSchedule
from marketworld.scenarios.manifest import ScenarioManifest
from marketworld.scenarios.reference import load_manifest
from marketworld.scenarios.windows import PROTOCOL, PROTOCOL_V2, run_windows

PACK = Path(__file__).resolve().parents[1] / "scenarios/reference-liquidity-halt-v1.json"


def manifest() -> ScenarioManifest:
    data = load_manifest(PACK).model_dump(mode="json")
    data["duration_ticks"] = 4
    data["events"] = []
    return ScenarioManifest.model_validate_json(json.dumps(data))


def plan() -> InformationPlan:
    return InformationPlan.model_validate_json(json.dumps({
        "schema_version": 1,
        "events": [
            {
                "event_id": "private-signal", "instrument_id": "ACME",
                "release_tick": 1, "effect_tick": 2, "midpoint_shift_ticks": -100,
                "audience": "entrant", "headline": "Synthetic risk",
                "text": "A delayed cost shock is expected.",
            },
            {
                "event_id": "public-later", "instrument_id": "BETA",
                "release_tick": 3, "effect_tick": 2, "midpoint_shift_ticks": 25,
                "audience": "public", "headline": "Synthetic recovery",
                "text": "An update has been released.",
            },
        ],
    }))


def test_schedule_separates_effect_and_release() -> None:
    info = plan()
    info.validate_for(manifest())
    schedule = InformationSchedule(info)
    news, shifts = schedule.advance(1)
    assert [n["event_id"] for n in news] == ["private-signal"]
    assert shifts == {}
    assert "effect_tick" not in news[0] and "midpoint_shift_ticks" not in news[0]
    assert schedule.advance(2) == ([], {"ACME": -100, "BETA": 25})
    news, shifts = schedule.advance(3)
    assert [n["event_id"] for n in news] == ["public-later"]
    assert shifts == {}
    with pytest.raises(ValueError, match="strictly"):
        schedule.advance(3)


def test_v2_receives_passive_fills_and_due_news_only(tmp_path: Path) -> None:
    requests = []

    def decide(request):
        requests.append(request)
        actions = []
        if request["round"] == 1:
            bid = request["observation"]["instruments"][0]["best_bid"][0]
            actions.append({
                "kind": "submit", "order_id": "resting", "instrument_id": "ACME",
                "side": "buy", "price_ticks": bid, "quantity": 1,
            })
        return json.dumps({
            "protocol": request["protocol"], "round": request["round"],
            "observed_revision": request["observation"]["market_revision"],
            "actions": actions,
        })

    info = plan()
    report = run_windows(manifest(), tmp_path / "run", decide, information=info)
    assert report["protocol"] == PROTOCOL_V2
    assert report["recovery_verified"] is True
    assert report["news_delivered"] == 2
    assert report["execution_updates_delivered"] == 1
    assert report["entrant_action_fills"] == 0
    assert requests[0]["execution_updates"]["fills"] == []
    assert requests[0]["news"][0]["event_id"] == "private-signal"
    assert requests[1]["news"] == []
    assert requests[2]["news"][0]["event_id"] == "public-later"
    assert "midpoint_shift_ticks" not in json.dumps(requests)
    assert "effect_tick" not in json.dumps(requests)
    fills = requests[1]["execution_updates"]["fills"]
    assert len(fills) == 1 and fills[0]["order_id"] == "resting"
    assert fills[0]["side"] == "buy"
    assert "buyer_id" not in fills[0] and "seller_id" not in fills[0]
    assert requests[1]["previous_receipts"][0]["fill_count"] == 0
    assert "trades" not in requests[1]["previous_receipts"][0]
    assert requests[2]["execution_updates"]["fills"] == []
    assert (tmp_path / "run" / "information.json").is_file()


def test_wrong_version_rejected(tmp_path: Path) -> None:
    def decide(request):
        return json.dumps({
            "protocol": PROTOCOL, "round": request["round"],
            "observed_revision": request["observation"]["market_revision"],
            "actions": [],
        })

    with pytest.raises(ValueError, match="current observation"):
        run_windows(manifest(), tmp_path / "run", decide, information=plan())


def test_invalid_horizon_rejected_before_creation(tmp_path: Path) -> None:
    data = plan().model_dump(mode="json")
    data["events"][0]["effect_tick"] = 4
    info = InformationPlan.model_validate_json(json.dumps(data))
    root = tmp_path / "run"
    with pytest.raises(ValueError, match="decision horizon"):
        run_windows(manifest(), root, lambda _: "", information=info)
    assert not root.exists()
