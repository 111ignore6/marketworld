"""Offline V10 workspace backup and restore with verified, bounded-memory copies."""

import hashlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from marketworld.storage.hybrid_recovery import recover_hybrid

DATABASE = "market.sqlite3"
INDEX = "backup-index.json"


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _inventory(root: Path) -> dict[str, str]:
    """Walk actual directory entries only. Never interpret paths from a manifest."""
    if root.is_symlink() or root.is_junction() or not root.is_dir():
        raise ValueError("expected a regular workspace directory")
    result: dict[str, str] = {}

    def visit(directory: Path) -> None:
        for path in directory.iterdir():
            key = path.relative_to(root).as_posix()
            if path.is_symlink() or path.is_junction():
                raise ValueError("linked workspace entries are unsupported")
            if path.is_dir():
                result[key + "/"] = ""
                visit(path)
            elif not path.is_file():
                raise ValueError("special files are unsupported")
            elif key in {DATABASE + suffix for suffix in ("-wal", "-shm", "-journal")}:
                raise ValueError("close database writers and checkpoint SQLite before backup")
            else:
                result[key] = _digest(path)

    visit(root)
    if DATABASE not in result:
        raise ValueError("workspace has no market.sqlite3")
    return result


def _index(files: dict[str, str]) -> bytes:
    return json.dumps(
        {"schema": "marketworld-offline-backup-v1", "files": files},
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")


def copy_workspace(
    source: Path, output: Path, *, restore: bool, expected_sha256: str | None = None,
) -> dict[str, object]:
    """Copy a trusted, quiescent workspace. Publish only after independent replay."""
    if source.is_symlink() or source.is_junction():
        raise ValueError("linked sources are unsupported")
    source = source.resolve(strict=True)
    if output.is_symlink() or output.is_junction() or output.exists():
        raise FileExistsError(output)
    output = output.resolve()
    if output.is_relative_to(source):
        raise ValueError("destination must be outside the source")
    payload = source / "world" if restore else source
    files = _inventory(payload)
    encoded = _index(files)
    digest = hashlib.sha256(encoded).hexdigest()
    if restore:
        index = source / INDEX
        if (
            index.is_symlink() or not index.is_file()
            or set(source.iterdir()) != {payload, index}
            or _digest(index) != digest
        ):
            raise ValueError("backup manifest or file contents differ")
        if expected_sha256 is not None and expected_sha256 != digest:
            raise ValueError("backup differs from the recorded digest")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".mw-copy-") as temp:
        staging = Path(temp) / "stage"
        target = staging if restore else staging / "world"
        target.mkdir(parents=True)
        for name in sorted(files):
            src, dst = payload / name, target / name
            if name.endswith("/"):
                dst.mkdir()
            else:
                shutil.copyfile(src, dst)
        if _inventory(target) != files:
            raise ValueError("copied workspace differs")
        recovery = recover_hybrid(target / DATABASE)
        if recovery.get("verified") is not True or len(recovery["runs"]) != 1:
            raise ValueError("expected one independently verified market")
        if _inventory(target) != files or _inventory(payload) != files:
            raise ValueError("workspace changed during verification")
        if not restore:
            (staging / INDEX).write_bytes(encoded)
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        staging.rename(output)
    return {
        "operation": "restore" if restore else "backup", "index_sha256": digest,
        "files": sum(bool(value) for value in files.values()), "recovery": recovery,
    }
