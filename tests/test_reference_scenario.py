"""Reference scenario contract, deterministic replay and halt behavior."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from marketworld.scenarios.manifest import ScenarioManifest
from marketworld.scenarios.reference import load_manifest, run_reference

PACK = Path(__file__).resolve().parents[1] / "scenarios/reference-liquidity-halt-v1.json"


def test_reference_scenario_is_deterministic_and_recovered(tmp_path: Path) -> None:
    manifest = load_manifest(PACK)
    first = run_reference(manifest, tmp_path / "first")
    second = run_reference(manifest, tmp_path / "second")
    assert first["actions"] == 4 * (2 * 29 - 5)
    assert first["fills"] == 2 * 29 - 5
    assert first["volume"] == 24 + 29 * 2
    assert first["skipped_halted_rounds"] == 5
    assert first["recovery_verified"] is True
    for key in ("state_fingerprint", "manifest_sha256", "market", "independent_metrics"):
        assert first[key] == second[key]
    for metric in first["independent_metrics"].values():
        assert metric["observation_count"] == 31
        assert metric["period_count"] == 30
    assert all(not item["trading_halted"] for item in first["market"])
    assert (tmp_path / "first" / "market.sqlite3").is_file()
    assert json.loads((tmp_path / "first" / "report.json").read_text()) == first
    with pytest.raises(FileExistsError):
        run_reference(manifest, tmp_path / "first")


@pytest.mark.parametrize("invalid", ["version", "duplicate", "halt", "budget", "extra"])
def test_manifest_rejects_invalid_contract(invalid: str) -> None:
    data = json.loads(PACK.read_text(encoding="utf-8"))
    if invalid == "version":
        data["schema_version"] = 2
    elif invalid == "duplicate":
        data["instruments"].append(data["instruments"][0])
    elif invalid == "halt":
        data["events"][0]["reason"] = ""
    elif invalid == "budget":
        data["duration_ticks"] = 1_000_000
    else:
        data["unknown"] = "not supported"
    with pytest.raises(ValidationError):
        ScenarioManifest.model_validate_json(json.dumps(data))


def test_manifest_rejects_oversize(tmp_path: Path) -> None:
    path = tmp_path / "huge.json"
    path.write_bytes(b" " * (1_048_576 + 1))
    with pytest.raises(ValueError, match="budget"):
        load_manifest(path)


def test_thirty_session_schedule_has_all_decisions_and_terminal_sample() -> None:
    manifest = load_manifest(PACK.with_name("thirty-sessions-15m-v1.json"))
    interval = manifest.reference_policy.interval_ticks
    assert interval == manifest.equity_sample_interval_ticks == 15
    assert manifest.rounds == 30 * 4 * 60 // interval
    assert manifest.duration_ticks == 30 * 240 + interval
    assert len(manifest.instruments) == 2


def test_thirty_session_profile_rejects_wrong_input_and_incomplete_output(tmp_path: Path) -> None:
    from hashlib import sha256

    from marketworld.benchmarks.thirty_sessions import SCENARIO_SHA256, check_workload, measure
    from marketworld.demo import _read_scenario

    scenario = PACK.with_name("thirty-sessions-15m-v1.json")
    assert sha256(_read_scenario(scenario)[1]).hexdigest() == SCENARIO_SHA256
    with pytest.raises(ValueError, match="unexpected thirty-session"):
        measure(PACK, tmp_path / "wrong")
    assert not (tmp_path / "wrong").exists()
    with pytest.raises(ValueError, match="reference_rounds"):
        check_workload({
            "scenario_sha256": SCENARIO_SHA256, "scenario_id": "thirty-sessions-15m-v1",
            "duration_ticks": 7215, "scenario_rounds": 480, "reference_rounds": [15, 7200],
        })
