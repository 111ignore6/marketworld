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


def test_supervise_without_a_command_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    _run(capsys, *_root_argument(tmp_path), "create", "--request-id", "req-1")

    code = main([*_root_argument(tmp_path), "supervise", "--until-idle"])

    assert code == 2
