"""The doctor: does this installation actually work?"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

from marketworld.control.registry import RunRegistry
from marketworld.doctor import (
    CheckResult,
    check_control_root,
    check_worker_interpreter,
    check_writable_directory,
    main,
    run_checks,
    summarise,
)


def test_every_required_check_passes(tmp_path: Path) -> None:
    results = run_checks(data_root=tmp_path / "data", min_free_bytes=1024 * 1024)

    failures = [result for result in results if result.status == "fail"]
    assert failures == []
    assert summarise(results)["ok"] is True
    assert {result.name for result in results} == {
        "python", "packages", "codecs", "worker", "sqlite", "data", "space",
    }


def test_a_file_where_the_data_directory_should_be_fails(tmp_path: Path) -> None:
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("occupied", encoding="utf-8")

    results = run_checks(data_root=blocked, min_free_bytes=1024)
    statuses = {result.name: result.status for result in results}

    assert statuses["data"] == "fail"
    assert statuses["space"] == "fail"
    assert summarise(results)["ok"] is False


def test_insufficient_space_fails(tmp_path: Path) -> None:
    results = run_checks(data_root=tmp_path / "data", min_free_bytes=1 << 60)

    space = [result for result in results if result.name == "space"]
    assert space and space[0].status == "fail"
    assert "required" in space[0].detail


def test_a_writable_directory_is_created(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "data"

    result = check_writable_directory(target)

    assert result.status == "ok"
    assert target.is_dir()


def test_control_root_reports_a_healthy_registry(tmp_path: Path) -> None:
    root = tmp_path / "control"
    RunRegistry(root).close()

    result = check_control_root(root)

    assert result.status == "ok"
    assert str(root) in result.detail


def test_control_root_reports_a_broken_chain(tmp_path: Path) -> None:
    root = tmp_path / "control"
    registry = RunRegistry(root)
    registry.create(request_id="req-1", config={})
    registry.close()
    connection = sqlite3.connect(root / "control.sqlite3")
    try:
        connection.execute("UPDATE run_events SET kind = 'forged' WHERE sequence = 1")
        connection.commit()
    finally:
        connection.close()

    result = check_control_root(root)

    assert result.status == "fail"
    assert "audit" in result.detail


def test_json_output_is_complete(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--json", "--data-root", str(tmp_path / "data"), "--min-free-mib", "1"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["ok"] is True
    assert payload["failures"] == 0
    assert isinstance(payload["checks"], list)
    assert {item["status"] for item in payload["checks"]} <= {"ok", "warn"}


def test_human_output_names_the_verdict(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--data-root", str(tmp_path / "data")]) == 0

    output = capsys.readouterr().out
    assert "usable" in output
    assert "[ok  ] python" in output


def test_a_negative_budget_is_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--min-free-mib", "0"]) == 2
    assert "must be positive" in capsys.readouterr().err


def test_summary_counts_warnings(tmp_path: Path) -> None:
    results = [
        CheckResult("a", "ok", "fine"),
        CheckResult("b", "warn", "optional"),
        CheckResult("c", "fail", "broken"),
    ]

    summary = summarise(results)

    assert summary["ok"] is False
    assert summary["failures"] == 1
    assert summary["warnings"] == 1


def test_the_worker_interpreter_must_import_marketworld() -> None:
    import sys

    assert check_worker_interpreter(sys.executable).status == "ok"


def test_a_missing_worker_interpreter_fails_clearly() -> None:
    result = check_worker_interpreter("python-that-does-not-exist-xyz")

    assert result.status == "fail"
    assert "cannot run" in result.detail


@pytest.mark.skipif(sys.platform != "win32", reason="a .bat shim only runs on Windows")
def test_an_interpreter_that_cannot_import_marketworld_fails(tmp_path: Path) -> None:
    fake = tmp_path / "python.bat"
    newline = chr(13) + chr(10)
    body = newline.join([
        "@echo ModuleNotFoundError: No module named 'marketworld' 1>&2",
        "@exit /b 1",
    ]) + newline
    fake.write_text(body, encoding="utf-8")

    result = check_worker_interpreter(str(fake))

    assert result.status == "fail"
    assert "cannot import marketworld" in result.detail
    assert "No module named" in result.detail


def test_the_cli_can_point_at_another_interpreter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([
        "--json", "--data-root", str(tmp_path / "data"),
        "--min-free-mib", "1", "--worker-python", "python-that-does-not-exist-xyz",
    ]) == 1

    payload = json.loads(capsys.readouterr().out)
    worker = next(item for item in payload["checks"] if item["name"] == "worker")
    assert worker["status"] == "fail"


def test_worker_unicode_import_path_is_not_a_stdout_requirement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Force the same narrow stdout encoding observed in Windows portable
    # evidence. The child must execute a real import from the Unicode path.
    root = tmp_path / "产品"
    package = root / "marketworld"
    package.mkdir(parents=True)
    marker = package / "imported.txt"
    (package / "__init__.py").write_text(
        "from pathlib import Path\n"
        "Path(__file__).with_name('imported.txt').write_text('imported',encoding='ascii')\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTHONPATH", str(root))
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    monkeypatch.setenv("PYTHONUTF8", "0")
    result = check_worker_interpreter(sys.executable)
    assert marker.read_text(encoding="ascii") == "imported"
    assert result.status == "ok"


def test_worker_unicode_path_still_rejects_real_import_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "产品"
    package = root / "marketworld"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        "raise ImportError('deterministic import fixture failure')\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTHONPATH", str(root))
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    monkeypatch.setenv("PYTHONUTF8", "0")
    result = check_worker_interpreter(sys.executable)
    assert result.status == "fail"
    assert "deterministic import fixture failure" in result.detail
