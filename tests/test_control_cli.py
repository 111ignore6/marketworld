"""Command-line surface of the control plane."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from marketworld.control.cli import main


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, Any]:
    code = main(list(argv))
    captured = capsys.readouterr()
    payload = json.loads(captured.out) if captured.out.strip() else None
    return code, payload


def _root_argument(tmp_path: Path) -> list[str]:
    return ["--root", str(tmp_path / "control")]


def test_create_show_and_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    code, created = _run(
        capsys, *_root_argument(tmp_path),
        "create", "--request-id", "req-1", "--config", '{"seed": 4}', "--label", "demo",
    )
    assert code == 0
    assert created["state"] == "queued"
    assert created["config"] == {"seed": 4}

    code, shown = _run(capsys, *_root_argument(tmp_path), "show", created["run_id"])
    assert code == 0
    assert shown["run_id"] == created["run_id"]

    code, listed = _run(capsys, *_root_argument(tmp_path), "list")
    assert code == 0
    assert [item["run_id"] for item in listed] == [created["run_id"]]


def test_create_is_idempotent_over_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    first = _run(capsys, *_root_argument(tmp_path), "create", "--request-id", "req-1")[1]
    second = _run(capsys, *_root_argument(tmp_path), "create", "--request-id", "req-1")[1]

    assert first["run_id"] == second["run_id"]


def test_act_and_events(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    created = _run(capsys, *_root_argument(tmp_path), "create", "--request-id", "req-1")[1]

    code, started = _run(capsys, *_root_argument(tmp_path), "act", created["run_id"], "start")
    assert code == 0
    assert started["state"] == "running"

    code, events = _run(capsys, *_root_argument(tmp_path), "events", created["run_id"])
    assert code == 0
    assert [event["kind"] for event in events] == ["created", "transition:start"]


def test_illegal_action_exits_with_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    created = _run(capsys, *_root_argument(tmp_path), "create", "--request-id", "req-1")[1]
    _run(capsys, *_root_argument(tmp_path), "act", created["run_id"], "complete")

    code = main(
        [*_root_argument(tmp_path), "act", created["run_id"], "resume"],
    )
    assert code == 2


def test_config_file_and_conflict(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text('{"scenario": "default"}', encoding="utf-8")
    code, created = _run(
        capsys, *_root_argument(tmp_path),
        "create", "--request-id", "req-1", "--config-file", str(config_path),
    )
    assert code == 0

    conflicting = main([
        *_root_argument(tmp_path),
        "create", "--request-id", "req-1", "--config", '{"scenario": "x"}',
    ])
    assert conflicting == 2


def test_artifacts_command_collects_and_verifies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    created = _run(capsys, *_root_argument(tmp_path), "create", "--request-id", "req-1")[1]
    workspace = Path(created["workspace"])
    (workspace / "report.json").write_text('{"fills": 2}', encoding="utf-8")

    code, manifest = _run(
        capsys, *_root_argument(tmp_path), "artifacts", created["run_id"], "--collect", "--verify",
    )
    assert code == 0
    assert manifest["artifact_count"] == 1
    assert manifest["problems"] == []


def test_supervise_runs_the_queue_to_completion(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    command = [sys.executable, "-c", "print('cli-worker')"]
    created = _run(
        capsys, *_root_argument(tmp_path),
        "create", "--request-id", "req-1", "--config", json.dumps({"command": command}),
    )[1]

    code, summary = _run(
        capsys, *_root_argument(tmp_path),
        "supervise", "--until-idle", "--worker-command", sys.executable, "--timeout", "60",
    )

    assert code == 0
    assert summary["drained"] is True
    assert summary["counts"] == {"completed": 1}
    stored = _run(capsys, *_root_argument(tmp_path), "show", created["run_id"])[1]
    assert stored["state"] == "completed"


def test_supervise_without_a_command_fails_the_run_not_the_loop(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    root = _root_argument(tmp_path)
    created = _run(capsys, *root, "create", "--request-id", "req-1")[1]

    code = main([*root, "supervise", "--until-idle", "--timeout", "60"])
    capsys.readouterr()

    assert code == 0
    failed = _run(capsys, *root, "show", created["run_id"])[1]
    assert failed["state"] == "failed"
    assert failed["failure_code"] == "worker_spec_invalid"


def test_status_summarises_the_control_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    created = _run(capsys, *_root_argument(tmp_path), "create", "--request-id", "req-1")[1]
    _run(capsys, *_root_argument(tmp_path), "act", created["run_id"], "start")

    code, status = _run(
        capsys, *_root_argument(tmp_path), "status", "--stale-seconds", "3600",
    )

    assert code == 0
    assert status["counts"] == {"running": 1}
    assert [record["run_id"] for record in status["active"]] == [created["run_id"]]
    assert status["audit"]["intact"] is True
    assert status["audit"]["events"] == 2
    assert status["free_bytes"] > 0
    assert status["stale_candidates"] == []
    assert status["cleanup_candidates"] == []


def test_status_reports_a_tampered_chain(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    import sqlite3

    created = _run(capsys, *_root_argument(tmp_path), "create", "--request-id", "req-1")[1]
    connection = sqlite3.connect(tmp_path / "control" / "control.sqlite3")
    try:
        connection.execute("UPDATE run_events SET kind = 'forged' WHERE sequence = 1")
        connection.commit()
    finally:
        connection.close()

    code, status = _run(capsys, *_root_argument(tmp_path), "status")

    assert code == 0
    assert status["audit"]["intact"] is False
    assert "sequence" in status["audit"]["error"]
    assert created["run_id"]


def test_supervise_runs_the_per_run_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    root = _root_argument(tmp_path)
    command = [sys.executable, "-c", "print('worker ran')"]
    created = _run(
        capsys, *root, "create", "--request-id", "req-1",
        "--config", json.dumps({"command": command}),
    )[1]

    code = main([
        *root, "supervise", "--max-parallel", "1", "--until-idle", "--timeout", "60",
    ])

    assert code == 0
    assert json.loads(capsys.readouterr().out)["drained"] is True
    listing = _run(capsys, *root, "show", created["run_id"])[1]
    assert listing["state"] == "completed"


def test_a_run_without_any_command_fails_alone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    root = _root_argument(tmp_path)
    good = [sys.executable, "-c", "print('ok')"]
    first = _run(
        capsys, *root, "create", "--request-id", "good",
        "--config", json.dumps({"command": good}),
    )[1]
    second = _run(capsys, *root, "create", "--request-id", "no-command")[1]

    assert main([*root, "supervise", "--until-idle", "--timeout", "60"]) == 0
    capsys.readouterr()

    assert _run(capsys, *root, "show", first["run_id"])[1]["state"] == "completed"
    failed = _run(capsys, *root, "show", second["run_id"])[1]
    assert failed["state"] == "failed"
    assert failed["failure_code"] == "worker_spec_invalid"


def test_recover_and_idempotent_resume(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from marketworld.control.registry import RunRegistry

    args = _root_argument(tmp_path)
    with RunRegistry(args[1], clock=lambda: 10.0) as registry:
        record = registry.create(request_id="stale", config={})
        registry.transition(record.run_id, "start")
    assert _run(capsys, *args, "recover") == (0, {"interrupted": [record.run_id]})
    action = [*args, "act", record.run_id, "resume", "--request-id", "retry"]
    code, receipt = _run(capsys, *action)
    assert code == 0 and receipt["state"] == "queued"
    assert receipt["failure_code"] is None
    assert _run(capsys, *action) == (0, receipt)


def test_runtime_contract_and_missing_server_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    args = _root_argument(tmp_path)
    monkeypatch.delenv("MARKETWORLD_CONTROL_TOKEN", raising=False)
    code, _ = _run(capsys, *args, "serve")
    assert code == 2
    code, schema = _run(capsys, *args, "openapi")
    assert code == 0
    route = schema["paths"]["/control/runs/{run_id}/evaluation"]["get"]
    assert route["security"] == [{"ControlOperator": []}]
    liquidation = schema["paths"]["/control/runs/{run_id}/terminal-liquidation"]["get"]
    assert liquidation["security"] == [{"ControlOperator": []}]
    assert "full_liquidation_equity_minor" in schema["components"]["schemas"][
        "TerminalLiquidation"
    ]["properties"]
    assert "request_id" in schema["components"]["schemas"]["TransitionRequest"]["properties"]
