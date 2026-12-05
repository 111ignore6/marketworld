"""Cross-process crash-release behavior for the operator lock."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from marketworld.storage.operator_lock import (
    OperatorLockError,
    _lock_path,
    local_preview_lock,
    operator_lock,
)


def test_operator_lock_blocks_a_second_process_and_releases_after_exit(
    tmp_path: Path,
) -> None:
    database = tmp_path / "run.sqlite3"
    database.touch()
    child = """
import sys
import time
from pathlib import Path
from marketworld.storage.operator_lock import operator_lock

with operator_lock(Path(sys.argv[1])):
    print("locked", flush=True)
    time.sleep(30)
"""
    process = subprocess.Popen(
        [sys.executable, "-c", child, str(database)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "locked"
        with pytest.raises(OperatorLockError, match="writer lock"):
            with operator_lock(database):
                raise AssertionError("lock was not exclusive")
    finally:
        process.kill()
        process.communicate(timeout=10)

    with operator_lock(database):
        pass


def test_operator_lock_is_released_after_abrupt_child_exit(tmp_path: Path) -> None:
    database = tmp_path / "run.sqlite3"
    database.touch()
    child = """
import os
import sys
from pathlib import Path
from marketworld.storage.operator_lock import operator_lock

with operator_lock(Path(sys.argv[1])):
    os._exit(73)
"""
    result = subprocess.run(
        [sys.executable, "-c", child, str(database)], check=False, timeout=20,
    )
    assert result.returncode == 73

    with operator_lock(database):
        pass


def test_operator_lock_keeps_database_file_family_clean_and_refuses_legacy_marker(
    tmp_path: Path,
) -> None:
    database = tmp_path / "run.sqlite3"
    database.touch()
    legacy_marker = database.with_name(database.name + ".writer-lock")

    with operator_lock(database):
        assert not legacy_marker.exists()
        assert _lock_path(database).stat().st_size == 0

    legacy_marker.mkdir()
    try:
        with pytest.raises(OperatorLockError, match="writer lock"):
            with operator_lock(database):
                raise AssertionError("legacy marker should block opening")
        assert legacy_marker.is_dir()
    finally:
        legacy_marker.rmdir()


def test_operator_lock_identity_normalizes_path_and_windows_case(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = tmp_path / "run.sqlite3"
    database.touch()
    monkeypatch.chdir(tmp_path)
    relative = Path("./run.sqlite3")
    assert _lock_path(database) == _lock_path(relative)
    if os.name == "nt":
        case_variant = Path(str(database).swapcase())
        assert _lock_path(database) == _lock_path(case_variant)


def test_local_preview_lock_excludes_competing_process_for_missing_target(
    tmp_path: Path,
) -> None:
    target = tmp_path / "not-created-yet" / "run.sqlite3"
    child = """
import os
import sys
from pathlib import Path
from marketworld.storage.operator_lock import local_preview_lock

with local_preview_lock(Path(sys.argv[1])):
    print("locked", flush=True)
    sys.stdin.readline()
    os._exit(73)
"""
    process = subprocess.Popen(
        [sys.executable, "-c", child, str(target)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        assert process.stdout.readline().strip() == "locked"
        assert not target.exists()
        assert not target.parent.exists()
        with pytest.raises(OperatorLockError, match="local preview service lock"):
            with local_preview_lock(target):
                raise AssertionError("second preview process acquired the lock")
        assert not target.exists()
        assert not target.parent.exists()

        assert process.stdin is not None
        process.stdin.write("exit\n")
        process.stdin.flush()
        _, stderr = process.communicate(timeout=20)
        assert process.returncode == 73, stderr

        with local_preview_lock(target):
            assert not target.exists()
            assert not target.parent.exists()
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=10)


def test_local_preview_and_database_writer_locks_use_separate_domains(
    tmp_path: Path,
) -> None:
    database = tmp_path / "run.sqlite3"
    database.touch()

    with operator_lock(database):
        with local_preview_lock(database):
            assert database.is_file()
