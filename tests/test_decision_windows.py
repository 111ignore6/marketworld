"""Decision-window protocol and durable isolated participant execution."""

import json
from io import StringIO
from pathlib import Path

import pytest
from pydantic import ValidationError

from marketworld.scenarios.manifest import ScenarioManifest
from marketworld.scenarios.reference import load_manifest
from marketworld.scenarios.windows import MAX_REPLY_CHARS, PROTOCOL, run_windows, stdio_decider
from marketworld.storage.sqlite import SQLiteStore

PACK = Path(__file__).resolve().parents[1] / "scenarios/reference-liquidity-halt-v1.json"


def _small() -> ScenarioManifest:
    data = load_manifest(PACK).model_dump(mode="json")
    data["duration_ticks"] = 4
    data["events"] = []
    return ScenarioManifest.model_validate_json(json.dumps(data))


def test_entrant_sees_only_own_observation_and_durable_receipts(tmp_path: Path) -> None:
    requests = []

    def decide(request):
        requests.append(request)
        observation = request["observation"]
        assert set(request) == {
            "protocol", "round", "tick", "max_actions", "observation", "previous_receipts",
        }
        assert observation["current_tick"] == request["tick"]
        assert "seed" not in observation
        assert "participants" not in observation
        assert "token" not in observation
        actions = []
        if request["round"] == 1:
            ask = observation["instruments"][0]["best_ask"]
            assert ask is not None
            actions = [
                {"kind": "submit", "order_id": "buy-one", "instrument_id": "ACME",
                 "side": "buy", "price_ticks": ask[0], "quantity": 1},
                {"kind": "cancel", "order_id": "unknown"},
            ]
        return json.dumps({
            "protocol": PROTOCOL, "round": request["round"],
            "observed_revision": observation["market_revision"], "actions": actions,
        })

    result = run_windows(_small(), tmp_path / "run", decide)
    assert result["rounds"] == 3
    assert result["entrant_actions"] == 2
    assert result["entrant_accepted"] == 1
    assert result["entrant_action_fills"] == 1
    assert result["recovery_verified"] is True
    assert result["independent_metrics"]["observation_count"] == 5
    assert requests[0]["previous_receipts"] == []
    receipts = requests[1]["previous_receipts"]
    assert len(receipts) == 2
    assert receipts[0]["accepted"] is True
    assert receipts[1]["accepted"] is False
    assert receipts[1]["error_message"] == "Action was rejected"
    trade = receipts[0]["trades"][0]
    assert set(trade) == {
        "order_id", "side", "trade_id", "instrument_id", "price_ticks", "quantity", "executed_at",
    }
    assert trade["order_id"] == "buy-one"
    assert trade["side"] == "buy"
    assert "window-provider" not in json.dumps(requests)
    assert "entrant:" not in json.dumps(requests)
    assert all(receipt["participant_id"] == "entrant" for receipt in receipts)
    assert requests[2]["previous_receipts"] == []
    store = SQLiteStore(tmp_path / "run" / "market.sqlite3")
    try:
        assert store.verify_hash_chain("interactive")
        assert store.action_record("interactive", "entrant", "decision-1-0") is not None
        assert store.action_record("interactive", "entrant", "decision-1-1") is not None
    finally:
        store.close()


@pytest.mark.parametrize("kind", ["wrong_round", "wrong_revision", "invalid_action", "too_many"])
def test_invalid_decision_aborts_without_entrant_mutation(tmp_path: Path, kind: str) -> None:
    def decide(request):
        result = {
            "protocol": PROTOCOL, "round": request["round"],
            "observed_revision": request["observation"]["market_revision"], "actions": [],
        }
        if kind == "wrong_round":
            result["round"] = 2
        elif kind == "wrong_revision":
            result["observed_revision"] += 1
        elif kind == "invalid_action":
            result["actions"] = [{"kind": "submit", "quantity": -1}]
        else:
            result["actions"] = [{"kind": "cancel", "order_id": "x"}] * 17
        return json.dumps(result)

    root = tmp_path / "run"
    with pytest.raises((ValueError, ValidationError)):
        run_windows(_small(), root, decide)
    assert not (root / "report.json").exists()
    store = SQLiteStore(root / "market.sqlite3")
    try:
        assert store.verify_hash_chain("interactive")
        assert store.action_record("interactive", "entrant", "decision-1-0") is None
    finally:
        store.close()


def test_stdio_transport_bounds_and_flush() -> None:
    writer = StringIO()
    decide = stdio_decider(StringIO('{"actions":[]}\n'), writer)
    assert decide({"round": 1}) == '{"actions":[]}'
    assert json.loads(writer.getvalue()) == {"round": 1}
    for invalid in ("", "{}", "x" * (MAX_REPLY_CHARS + 1) + "\n"):
        with pytest.raises(ValueError, match="decision line"):
            stdio_decider(StringIO(invalid), StringIO())({"round": 1})


def test_completion_projects_own_outcome_only(tmp_path: Path) -> None:
    from marketworld.scenarios.windows import participant_summary

    def hold(request):
        return json.dumps({
            "protocol": request["protocol"], "round": request["round"],
            "observed_revision": request["observation"]["market_revision"], "actions": [],
        })

    report = run_windows(_small(), tmp_path / "private", hold)
    assert "manifest_sha256" in report and "state_fingerprint" in report
    report["future_private_field"] = "sentinel"
    outcome = participant_summary(report)
    assert set(outcome) == {
        "protocol", "rounds", "entrant_actions", "entrant_accepted", "entrant_action_fills",
        "independent_metrics", "final_receipts",
    }
    assert outcome["independent_metrics"] == report["independent_metrics"]
