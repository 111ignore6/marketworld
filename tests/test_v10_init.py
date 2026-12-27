"""Single-authority V10 initialization and refusal to overwrite user data."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marketworld.api.app import create_app
from marketworld.cli import main
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10


def manifest() -> dict:
    return {
        "run_id": "single",
        "seed": 42,
        "duration_ticks": 10,
        "equity_sample_interval_ticks": 2,
        "instruments": [
            {"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100},
        ],
        "participants": [
            {"participant_id": "buyer", "cash_minor": 1000},
            {"participant_id": "seller", "positions": {"ACME": 10}},
        ],
    }


def test_init_only_retains_v10_and_serves(
    tmp_path: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = tmp_path / "run.json"
    config.write_text(json.dumps(manifest()), encoding="utf-8")
    output = tmp_path / "run.db"
    main(["init", "--engine", "v10", "--manifest", str(config), "--output", str(output)])
    report = json.loads(capsys.readouterr().out)
    assert report["verified"] and report["retained_v8_source"] is False
    assert set(tmp_path.iterdir()) == {config, output}
    with closing(sqlite3.connect(output)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 10
        assert db.execute("SELECT COUNT(*) FROM timeline").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM sealed_prefix").fetchone()[0] == 1
        assert db.execute(
            "SELECT COUNT(*) FROM sqlite_schema WHERE name='sealed_actions'"
        ).fetchone()[0] == 0
    tokens = report["participant_tokens"]
    monkeypatch.setenv("MARKETWORLD_DATABASE_PATH", str(output))
    for _ in range(2):
        with TestClient(create_app()) as client:
            for participant, side in (("seller", "sell"), ("buyer", "buy")):
                response = client.post(
                    "/api/v1/runs/single/orders",
                    headers={
                        "Authorization": f"Bearer {tokens[participant]}",
                        "Idempotency-Key": participant,
                    },
                    json={
                        "order_id": participant, "instrument_id": "ACME",
                        "side": side, "price_ticks": 100, "quantity": 1,
                    },
                )
                assert response.status_code == 200 and response.json()["accepted"]
    assert recover_hybrid(output)["runs"]["single"]["head_sequence"] == (
        report["head_sequence"] + 2
    )
    assert set(tmp_path.iterdir()) == {config, output}


def test_init_refuses_existing_and_invalid(tmp_path: Path) -> None:
    output = tmp_path / "run.db"
    output.write_bytes(b"user data")
    config = InitManifest.model_validate(manifest())
    with pytest.raises(FileExistsError):
        initialize_v10(output, config)
    assert output.read_bytes() == b"user data"
    invalid = manifest()
    invalid["participants"][1]["positions"] = {"UNKNOWN": 1}
    absent = tmp_path / "invalid.db"
    with pytest.raises(ValueError):
        initialize_v10(absent, InitManifest.model_validate(invalid))
    assert not absent.exists()
    assert set(tmp_path.iterdir()) == {output}


def test_init_rejects_invalid_supplied_participant_token_before_publication(
    tmp_path: Path,
) -> None:
    output = tmp_path / "invalid-token.db"
    config = InitManifest.model_validate(manifest())
    with pytest.raises(ValueError, match="base64url"):
        initialize_v10(
            output,
            config,
            participant_tokens={"buyer": "invalid", "seller": "a" * 43},
        )
    assert not output.exists()
    assert list(tmp_path.iterdir()) == []


def test_init_failed_recovery_never_publishes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def fail(path: Path):
        raise ValueError("injected recovery failure")

    monkeypatch.setattr("marketworld.storage.v10_init.recover_hybrid", fail)
    with pytest.raises(ValueError, match="injected"):
        initialize_v10(tmp_path / "run.db", InitManifest.model_validate(manifest()))
    assert not list(tmp_path.iterdir())
