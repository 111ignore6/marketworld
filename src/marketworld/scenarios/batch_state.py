"""Small operator-owned durable batch catalog; market DBs remain authoritative."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from uuid import uuid4

MAX_CONTROL_BYTES = 16 * 1024 * 1024


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def read_control(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        data = stream.read(MAX_CONTROL_BYTES + 1)
    if len(data) > MAX_CONTROL_BYTES:
        raise ValueError("batch control file exceeds budget")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("invalid batch control object")
    return value


def atomic_text(path: Path, value: str) -> None:
    """Publish complete file after flushing bytes; no power-loss guarantee."""
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent,
            prefix=".batch-", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def atomic_json(path: Path, value: object) -> None:
    atomic_text(path, canonical(value) + "\n")


@contextmanager
def batch_lock(root: Path, *, resume: bool) -> Iterator[None]:
    if resume:
        if not root.is_dir():
            raise FileNotFoundError("batch workspace does not exist")
    else:
        root.mkdir(parents=True, exist_ok=False)
    lock = root / ".operator-lock"
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise RuntimeError(
            "batch is locked; verify the prior operator and agent tree have exited "
            "before manually removing .operator-lock"
        ) from exc
    try:
        yield
    finally:
        lock.rmdir()


def rebuild_journal(root: Path, trials: list[dict[str, Any]]) -> None:
    atomic_text(root / "trials.jsonl", "".join(canonical(row) + "\n" for row in trials))


def cancellation_requested(root: Path) -> bool:
    """Return whether an operator has requested a boundary-safe batch stop."""
    marker = root / ".cancel-request"
    return marker.exists() or marker.is_symlink()


def request_batch_cancel(root: Path) -> dict[str, bool]:
    """Publish a cooperative cancel signal without racing the batch lock.

    The runner checks this marker between trials. It does not interrupt or
    discard an in-flight market/entrant process. A later explicit ``--resume``
    archives and acknowledges the current marker before continuing.
    """
    root = root.expanduser().resolve(strict=True)
    if not (root / "batch-identity.json").is_file():
        raise FileNotFoundError("batch workspace has no identity catalog")
    report_path = root / "batch-report.json"
    if report_path.is_file():
        report = read_control(report_path)
        if (
            report.get("status", "completed") == "completed"
            and report.get("pending_trial_count", 0) == 0
        ):
            raise RuntimeError("batch is already completed")
    identity = read_control(root / "batch-identity.json")
    descriptors = identity.get("trials")
    if not isinstance(descriptors, list):
        raise ValueError("batch identity has no trial catalog")

    def results_are_complete() -> bool:
        return all(
            (root / f"trial-{number:04d}" / "result.json").is_file()
            for number in range(1, len(descriptors) + 1)
        )

    if results_are_complete():
        raise RuntimeError("batch is already completed")

    marker = root / ".cancel-request"
    try:
        descriptor = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return {"cancel_requested": True, "already_requested": True}
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    # Close the race with final report publication: the runner either sees the
    # marker before completing, or this caller sees the completed report here.
    if report_path.is_file():
        report = read_control(report_path)
        if (
            report.get("status", "completed") == "completed"
            and report.get("pending_trial_count", 0) == 0
        ):
            marker.unlink(missing_ok=True)
            raise RuntimeError("batch is already completed")
    if results_are_complete():
        marker.unlink(missing_ok=True)
        raise RuntimeError("batch is already completed")
    return {"cancel_requested": True, "already_requested": False}


def acknowledge_batch_cancel(root: Path) -> bool:
    """Archive the current cancellation marker before an explicit resume.

    Renaming is atomic on the workspace volume. A new cancel request racing
    after the rename creates a fresh marker and will still stop the resumed
    runner at its next trial boundary.
    """
    marker = root / ".cancel-request"
    if not cancellation_requested(root):
        return False
    history = root / ".control-history"
    history.mkdir(exist_ok=True)
    archived = history / f"cancel-request-{uuid4().hex}.signal"
    os.replace(marker, archived)
    return True
