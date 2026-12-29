"""Hash the separately distributed offline evaluator source, not the host wheel."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

TOOL_FILES = (
    "tools/endogenous_product/owner_liquidity_identity.py",
    "tools/endogenous_product/owner_liquidity_bridge.py",
    "tools/endogenous_product/evaluate_owner_liquidity.py",
)


def canonical(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def file_sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def regular(path: Path):
    for p in (path, *path.parents):
        if p.is_symlink() or p.is_junction():
            raise ValueError("unexpected reparse point")
    if not path.is_file():
        raise ValueError("regular file required")


def evaluator_sha(root: Path):
    # All Python implementation source; no mutable .pyc, no host source replacement.
    root = root.absolute()
    source = root / "src" / "marketworld"
    paths = sorted(source.rglob("*.py"))
    if not paths or not (source / "evaluation" / "owner_liquidity_offline.py").is_file():
        raise ValueError("complete evaluator checkout required")
    paths.extend(root / n for n in TOOL_FILES)
    mapping = {}
    for path in paths:
        regular(path)
        mapping[path.relative_to(root).as_posix()] = file_sha(path)
    return sha(canonical(mapping))


def read(path: Path, expected: str):
    regular(path)
    raw = path.read_bytes()
    record = json.loads(raw)
    if type(record) is not dict or raw != canonical(record) or sha(raw) != expected:
        raise ValueError("exact canonical evaluator input differs")
    return record


def write(path: Path, record):
    with path.open("xb") as stream:
        stream.write(canonical(record))
        stream.flush()
        import os
        os.fsync(stream.fileno())
