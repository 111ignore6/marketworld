"""Bounded, verifiable artifact collection for one run workspace.

Every run owns a workspace. This module turns that directory into an explicit
artifact record: a manifest of regular files with sizes and SHA-256 digests,
written atomically, plus the read paths the operator and the HTTP layer need.

Two rules matter more than convenience. Collection never follows a symlink out of
the workspace, and reads reject any name that resolves outside it. A missing or
modified artifact is reported as a mismatch instead of being silently accepted.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from marketworld.control.registry import (
    InvalidRequest,
    RunNotFound,
    RunRecord,
    RunRegistry,
    RunState,
)

MANIFEST_SCHEMA: Final = "marketworld-run-artifacts-v1"
MANIFEST_NAME: Final = "artifact-manifest.json"
CHUNK_BYTES: Final = 1024 * 1024
MAX_ARTIFACT_BYTES: Final = 4 * 1024 * 1024 * 1024


class ArtifactError(RuntimeError):
    """An artifact cannot be collected, verified or opened."""


class ArtifactMismatch(ArtifactError):
    """A collected artifact no longer matches its manifest record."""


class ArtifactNotFound(ArtifactError):
    """The requested artifact or manifest does not exist."""


@dataclass(frozen=True, slots=True)
class ArtifactEntry:
    path: str
    size: int
    sha256: str

    def as_dict(self) -> dict[str, Any]:
        return {"path": self.path, "size": self.size, "sha256": self.sha256}


def _sha256_of(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_BYTES):
            size += len(chunk)
            if size > MAX_ARTIFACT_BYTES:
                raise ArtifactError(f"artifact exceeds the {MAX_ARTIFACT_BYTES}-byte limit")
            digest.update(chunk)
    return size, digest.hexdigest()


def _economic_private(root: Path, path: Path) -> bool:
    """Credentials, raw economic truth and private experiment diagnostics stay private."""
    return path in {
        root / "operator-session.private.json",
        root / "world" / "private-network-ledger.jsonl",
        root / "world" / "phase-progress.json",
        root / "world" / "phase-progress.tmp",
        root / "world" / "economic-progress.json",
        root / "world" / "economic-progress.tmp",
    }


def _economic_live_mutable(root: Path, path: Path) -> bool:
    """An active exchange is not a frozen export or a score artifact."""
    relative = path.relative_to(root).as_posix()
    return (
        path.suffix in {".tmp", ".log"}
        or (relative.startswith("world/") and (
            path.name.startswith("market.sqlite3") or path.name == "public-market-tape.jsonl"
        ))
    )


def _is_transient_live_file_error(exc: OSError) -> bool:
    # Windows sharing/lock violations are distinct from access denied.
    return isinstance(exc, FileNotFoundError) or getattr(exc, "winerror", None) in (32, 33)


def _iter_regular_files(root: Path, *, economic: bool = False) -> Iterator[Path]:
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        if path.name in {MANIFEST_NAME, Path(MANIFEST_NAME).with_suffix(".tmp").name}:
            continue
        if economic and _economic_private(root, path):
            # Operator-local credential and private network truth are never artifacts.
            continue
        yield path


def _ensure_within(root: Path, candidate: Path) -> Path:
    resolved_root = root.resolve()
    resolved = candidate.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise ArtifactMismatch(f"artifact path escapes the run workspace: {candidate.name}")
    return resolved


class ArtifactManager:
    """Collect and verify artifacts inside one run workspace."""

    def __init__(self, registry: RunRegistry, *, clock: Callable[[], float] = time.time) -> None:
        self._registry = registry
        self._clock = clock

    # -- collection --------------------------------------------------------

    def collect(self, run_id: str) -> dict[str, Any]:
        """Write the manifest for a run workspace and return it."""
        record = ensure_run(self._registry, run_id)
        workspace = self._workspace(record)
        economic = record.config.get("kind") == "economic-v1"
        live = economic and not record.terminal
        entries: list[ArtifactEntry] = []
        deferred = 0
        for path in _iter_regular_files(workspace, economic=economic):
            if live and _economic_live_mutable(workspace, path):
                deferred += 1
                continue
            try:
                resolved = _ensure_within(workspace, path)
                before = resolved.stat()
                size, digest = _sha256_of(resolved)
                after = resolved.stat()
            except OSError as exc:
                if live and _is_transient_live_file_error(exc):
                    deferred += 1
                    continue
                raise ArtifactMismatch("artifact disappeared or could not be read") from exc
            if (before.st_size != size or after.st_size != size
                    or before.st_mtime_ns != after.st_mtime_ns
                    or before.st_ino != after.st_ino):
                if live:
                    deferred += 1
                    continue
                raise ArtifactMismatch("artifact changed during collection")
            entries.append(ArtifactEntry(
                path=path.relative_to(workspace).as_posix(), size=size, sha256=digest,
            ))
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "run_id": record.run_id,
            "state": record.state.value,
            "generated_at": self._clock(),
            "workspace": str(workspace),
            "artifact_count": len(entries),
            "total_bytes": sum(entry.size for entry in entries),
            "artifacts": [entry.as_dict() for entry in entries],
        }
        if live:
            manifest["snapshot_scope"] = "active-stable-files-only"
            manifest["deferred_artifact_count"] = deferred
        target = workspace / MANIFEST_NAME
        temporary = target.with_suffix(".tmp")
        payload = json.dumps(manifest, sort_keys=True, indent=2, allow_nan=False)
        temporary.write_text(payload + "\n", encoding="utf-8")
        temporary.replace(target)
        return manifest

    def read_manifest(self, run_id: str) -> dict[str, Any]:
        """Return the stored manifest, raising when it is absent or invalid."""
        record = ensure_run(self._registry, run_id)
        workspace = self._workspace(record)
        target = workspace / MANIFEST_NAME
        if not target.is_file():
            raise ArtifactNotFound(f"run {run_id} has no artifact manifest")
        try:
            manifest: dict[str, Any] = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ArtifactError(f"artifact manifest for {run_id} is unreadable") from exc
        if manifest.get("schema") != MANIFEST_SCHEMA or manifest.get("run_id") != run_id:
            raise ArtifactError(f"artifact manifest for {run_id} is inconsistent")
        if record.config.get("kind") == "economic-v1" and any(
            _economic_private(workspace, workspace / str(entry["path"]))
            for entry in manifest.get("artifacts", [])
        ):
            raise ArtifactError("economic manifest includes operator-private evidence")
        return manifest

    def verify(self, run_id: str) -> list[str]:
        """Return a list of human-readable mismatches; an empty list means intact."""
        manifest = self.read_manifest(run_id)
        record = ensure_run(self._registry, run_id)
        workspace = self._workspace(record)
        if manifest.get("snapshot_scope") == "active-stable-files-only":
            return ["active diagnostic manifest requires terminal recollection"]
        problems: list[str] = []
        seen: set[str] = set()
        for entry in manifest.get("artifacts", []):
            name = str(entry["path"])
            seen.add(name)
            candidate = workspace / name
            try:
                resolved = _ensure_within(workspace, candidate)
            except ArtifactMismatch:
                problems.append(f"{name}: escapes the workspace")
                continue
            if not resolved.is_file():
                problems.append(f"{name}: missing")
                continue
            size, digest = _sha256_of(resolved)
            if size != entry["size"] or digest != entry["sha256"]:
                problems.append(f"{name}: digest or size changed")
        for path in _iter_regular_files(
            workspace, economic=record.config.get("kind") == "economic-v1",
        ):
            name = str(path.relative_to(workspace)).replace(os.sep, "/")
            if name not in seen:
                problems.append(f"{name}: not recorded in the manifest")
        return problems

    def open_artifact(self, run_id: str, name: str) -> Path:
        """Resolve one artifact name for reading, rejecting traversal."""
        if not name or name.startswith("/") or "\\" in name or ".." in name.split("/"):
            raise ArtifactError("artifact name must be a relative path inside the run workspace")
        record = ensure_run(self._registry, run_id)
        workspace = self._workspace(record)
        candidate = _ensure_within(workspace, workspace / name)
        if record.config.get("kind") == "economic-v1" and (
            _economic_private(workspace, workspace / name)
            or candidate in {
                (workspace / "operator-session.private.json").resolve(),
                (workspace / "world" / "private-network-ledger.jsonl").resolve(),
                (workspace / "world" / "phase-progress.json").resolve(),
                (workspace / "world" / "phase-progress.tmp").resolve(),
                (workspace / "world" / "economic-progress.json").resolve(),
                (workspace / "world" / "economic-progress.tmp").resolve(),
            }
        ):
            raise ArtifactNotFound("operator-private evidence is not an artifact")
        if (record.config.get("kind") == "economic-v1" and not record.terminal
                and _economic_live_mutable(workspace, candidate)):
            raise ArtifactNotFound("live mutable evidence requires terminal recollection")
        if not candidate.is_file():
            raise ArtifactNotFound(f"run {run_id} has no artifact named {name!r}")
        return candidate

    def cleanup_candidates(
        self, *, older_than_seconds: float, now: float | None = None,
    ) -> list[str]:
        """List terminal runs whose workspace is older than the retention window."""
        if older_than_seconds <= 0:
            raise InvalidRequest("older_than_seconds must be positive")
        reference = self._clock() if now is None else now
        cutoff = reference - older_than_seconds
        candidates: list[str] = []
        for record in self._registry.list_runs(states=None, limit=1000):
            if record.state not in {RunState.COMPLETED, RunState.FAILED, RunState.CANCELLED}:
                continue
            if record.updated_at < cutoff:
                candidates.append(record.run_id)
        return candidates

    def workspace_bytes(self, run_id: str) -> int:
        """Total size of a run workspace, used to report what a prune frees."""
        workspace = self._workspace(ensure_run(self._registry, run_id))
        total = 0
        for path in workspace.rglob("*"):
            if path.is_file() and not path.is_symlink():
                total += path.stat().st_size
        return total

    def prune(self, run_id: str) -> dict[str, Any]:
        """Delete one terminal run's workspace and manifest, keeping its row.

        Refuses anything that is still running, and refuses a workspace that does
        not live under the registry's runs directory, so a corrupted row cannot
        turn this into a delete anywhere.
        """
        record = ensure_run(self._registry, run_id)
        if record.state not in {RunState.COMPLETED, RunState.FAILED, RunState.CANCELLED}:
            raise InvalidRequest(f"run {run_id} is not finished")
        workspace = Path(record.workspace).expanduser().resolve()
        runs_dir = self._registry.runs_dir.resolve()
        if not workspace.is_relative_to(runs_dir) or workspace == runs_dir:
            raise InvalidRequest(f"run {run_id} workspace is outside the runs directory")
        freed = 0
        if workspace.is_dir():
            freed = self.workspace_bytes(run_id)
            shutil.rmtree(workspace)
        self._registry.record_prune(run_id, freed_bytes=freed)
        return {"run_id": run_id, "freed_bytes": freed, "removed": True}

    # -- internals ---------------------------------------------------------

    @staticmethod
    def _workspace(record: RunRecord) -> Path:
        workspace = Path(record.workspace).expanduser().resolve()
        if not workspace.is_dir():
            raise ArtifactNotFound(f"run {record.run_id} workspace is missing")
        return workspace


def ensure_run(registry: RunRegistry, run_id: str) -> RunRecord:
    """Return one run or raise a control-plane not-found error."""
    try:
        return registry.get(run_id)
    except RunNotFound as exc:
        raise ArtifactNotFound(f"unknown run: {run_id}") from exc
