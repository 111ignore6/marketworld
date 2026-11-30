import json

from marketworld.cli import main


def test_cli_creates_run_registers_participant_and_verifies(tmp_path, monkeypatch, capsys) -> None:
    database = tmp_path / "cli.sqlite3"
    monkeypatch.setenv("MARKETWORLD_DATABASE_PATH", str(database))

    main(
        [
            "create-run",
            "--run-id",
            "cli-run",
            "--seed",
            "7",
            "--duration-ticks",
            "100",
            "--instrument",
            "ACME|Acme Corp|100",
        ]
    )
    created = json.loads(capsys.readouterr().out)
    assert created["status"] == "created"

    main(
        [
            "register-participant",
            "--run-id",
            "cli-run",
            "--participant-id",
            "buyer",
            "--cash-minor",
            "10000",
        ]
    )
    participant = json.loads(capsys.readouterr().out)
    assert participant["participant_id"] == "buyer"
    assert len(participant["token"]) >= 40

    main(["start-run", "--run-id", "cli-run"])
    assert json.loads(capsys.readouterr().out)["status"] == "running"

    main(["verify-run", "--run-id", "cli-run"])
    verified = json.loads(capsys.readouterr().out)
    assert verified["timeline_hash_chain_valid"] is True
