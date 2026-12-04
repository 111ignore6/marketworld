import json

from marketworld.legacy_cli import main


def test_cli_creates_run_registers_participant_and_verifies(tmp_path, monkeypatch, capsys) -> None:
    database = tmp_path / "cli.sqlite3"
    monkeypatch.setenv("MARKETWORLD_DATABASE_PATH", str(database))
    monkeypatch.setenv("MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS", "3")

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

    main(["advance-run", "--run-id", "cli-run", "--until-tick", "1"])
    advanced = json.loads(capsys.readouterr().out)
    assert advanced["checkpoint"]["last_checkpoint_sequence"] == 5
    assert advanced["checkpoint"]["due"] is False

    main(["status", "--run-id", "cli-run"])
    status = json.loads(capsys.readouterr().out)
    assert status["checkpoint"]["interval_events"] == 3
    assert status["checkpoint"]["events_since_checkpoint"] == 0

    main(["verify-run", "--run-id", "cli-run"])
    verified = json.loads(capsys.readouterr().out)
    assert verified["timeline_hash_chain_valid"] is True


def test_cli_creates_a_durable_checkpoint_and_recovers_from_it(
    tmp_path, monkeypatch, capsys
) -> None:
    database = tmp_path / "checkpoint-cli.sqlite3"
    monkeypatch.setenv("MARKETWORLD_DATABASE_PATH", str(database))
    main(
        [
            "create-run",
            "--run-id",
            "checkpoint-cli",
            "--seed",
            "9",
            "--duration-ticks",
            "50",
            "--instrument",
            "ACME|Acme Corp|100",
        ]
    )
    capsys.readouterr()
    main(["register-participant", "--run-id", "checkpoint-cli", "--participant-id", "buyer"])
    capsys.readouterr()
    main(["start-run", "--run-id", "checkpoint-cli"])
    capsys.readouterr()

    main(["checkpoint-run", "--run-id", "checkpoint-cli"])
    checkpoint = json.loads(capsys.readouterr().out)
    assert checkpoint["checkpoint_sequence"] >= 4
    assert checkpoint["status"] == "running"

    # A fresh CLI invocation reconstructs the manager from the checkpoint.
    main(["verify-run", "--run-id", "checkpoint-cli"])
    verified = json.loads(capsys.readouterr().out)
    assert verified["timeline_hash_chain_valid"] is True

def test_cli_database_maintenance_does_not_recover_experiment_runs(
    tmp_path, monkeypatch, capsys
) -> None:
    database = tmp_path / "maintenance.sqlite3"
    monkeypatch.setenv("MARKETWORLD_DATABASE_PATH", str(database))

    def unexpected_recovery(*args, **kwargs):
        raise AssertionError("database maintenance must not reconstruct experiment runs")

    monkeypatch.setattr("marketworld.legacy_cli.RunManager.__init__", unexpected_recovery)
    main(["optimize-db"])
    result = json.loads(capsys.readouterr().out)
    assert result["database_maintenance"] == "completed"
    assert result["database_stats"]["journal_mode"] == "wal"
