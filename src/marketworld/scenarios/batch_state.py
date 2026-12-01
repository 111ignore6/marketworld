"""Small operator-owned durable batch catalog; market DBs remain authoritative."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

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
