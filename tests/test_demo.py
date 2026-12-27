"""End-to-end Backend Preview demo over a real loopback HTTP service."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.demo import run_demo
from marketworld.storage.hybrid_recovery import recover_hybrid


def _read_json(path: Path) -> dict[str, object]:
    value = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(value, dict)
    return value


def _short_scenario(path: Path) -> Path:
    scenario = json.loads(
        Path("scenarios/reference-liquidity-halt-v1.json").read_text(encoding="utf-8")
    )
    scenario["scenario_id"] = "demo-repeatability-v1"
    scenario["duration_ticks"] = 4
    scenario["events"] = []
    path.write_text(json.dumps(scenario), encoding="utf-8")
    return path


@pytest.mark.parametrize(("engine", "version"), [("v10", 10), ("v14-lab", 14)])
def test_demo_trades_over_http_and_verifies_restart(
    tmp_path: Path, engine: str, version: int,
) -> None:
    output = tmp_path / "runs" / "demo"
    report = run_demo(output, engine=engine)
    with closing(sqlite3.connect(output / "market.sqlite3")) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == version

    assert report["agent_count"] == 2
    assert report["actions"] > 0
    assert report["fills"] > 0
    assert report["scenario_rounds"] == 29
    assert report["reference_rounds"] == list(range(1, 30))
    assert report["actions"] == 212
    assert report["fills"] == 53
    assert report["private_fill_records"] == 106
    assert report["volume"] == 82
    assert report["recovery_verified"] is True
    assert report["receipt_count_verified"] == report["actions"]
    assert report["state_fingerprint"]
    assert report["deterministic_result_sha256"]

    assert (output / "manifest.json").is_file()
    assert (output / "scenario.json").is_file()
    assert (output / "market.sqlite3").is_file()
    assert (output / "agents" / "reference-provider.jsonl").is_file()
    assert (output / "agents" / "reference-taker.jsonl").is_file()
    assert (output / "evidence-summary.json").is_file()
    assert (output / "metrics.json").is_file()

    provider_lines = [
        json.loads(line)
        for line in (output / "agents" / "reference-provider.jsonl")
        .read_text(encoding="utf-8").splitlines()
    ]
    taker_lines = [
        json.loads(line)
        for line in (output / "agents" / "reference-taker.jsonl")
        .read_text(encoding="utf-8").splitlines()
    ]
    assert any(item["kind"] == "observation" for item in provider_lines)
    assert any(item["kind"] == "submit_order" for item in provider_lines)
    assert any(item["kind"] == "submit_order" for item in taker_lines)
    assert any(
        item.get("receipt") and item["receipt"]["trades"]
        for item in taker_lines
    )

    evidence = _read_json(output / "evidence-summary.json")
    assert evidence["hash_chain_verified"] is True
    assert evidence["recovered_state_fingerprint"] == report["state_fingerprint"]
    recovered = recover_hybrid(output / "market.sqlite3")
    assert recovered["verified"] is True
    assert recovered["runs"]["demo"]["state_fingerprint"] == report["state_fingerprint"]

    # The output is safe to share as a result bundle: bearer credentials are transient.
    for path in output.rglob("*.json"):
        assert "participant_tokens" not in path.read_text(encoding="utf-8")
    for path in output.rglob("*.jsonl"):
        assert "Authorization" not in path.read_text(encoding="utf-8")


def test_demo_core_result_is_reproducible_and_does_not_overwrite(tmp_path: Path) -> None:
    scenario_path = _short_scenario(tmp_path / "repeatable-scenario.json")
    first = run_demo(tmp_path / "first", scenario_path=scenario_path)
    second = run_demo(tmp_path / "second", scenario_path=scenario_path)
    assert first["deterministic_result_sha256"] == second["deterministic_result_sha256"]
    assert first["reference_rounds"] == [1, 2, 3]

    existing = tmp_path / "existing"
    existing.mkdir()
    marker = existing / "keep.txt"
    marker.write_text("preserve", encoding="utf-8")
    with pytest.raises(FileExistsError):
        run_demo(existing, scenario_path=scenario_path)
    assert marker.read_text(encoding="utf-8") == "preserve"
