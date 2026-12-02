"""Exact key/value comparison and rollback smoke tests."""

import subprocess
import sys
from pathlib import Path

import pytest

from marketworld.benchmarks.kv_lab import HEAD, KV, run_lab


@pytest.mark.parametrize("engine", ["sqlite", "lmdb", "rocksdb"])
def test_kv_lab(tmp_path: Path, engine: str) -> None:
    if engine == "lmdb":
        pytest.importorskip("lmdb")
    if engine == "rocksdb":
        pytest.importorskip("rocksdict")
    report = run_lab(tmp_path / "lab", 16, 8, [engine])
    result = report["results"][0]
    assert result["typed_evidence_match"]
    assert result["rollback_verified"]
    assert result["keys"] > 32
    assert result["size"]["file_bytes"] > 0
    if engine == "rocksdb":
        compaction = result["manual_compaction"]
        assert compaction["before_bytes"]["sst"] > 0
        assert compaction["after_bytes"]["sst"] > 0
        assert compaction["sampled_peak_bytes"] >= sum(compaction["after_bytes"].values())

@pytest.mark.parametrize("engine", ["sqlite", "lmdb", "rocksdb"])
def test_kv_batch_process_exit(tmp_path: Path, engine: str) -> None:
    if engine != "sqlite":
        pytest.importorskip("rocksdict" if engine == "rocksdb" else engine)
    target = KV(tmp_path, engine, fresh=True)
    try:
        with target.write():
            target.put(HEAD, b"initial")
    finally:
        target.close()

    child = """
import os
import sys
from pathlib import Path
from marketworld.benchmarks.kv_lab import HEAD, KV

root, engine, phase = sys.argv[1:]
target = KV(Path(root), engine, fresh=False)
with target.write():
    assert target.get(HEAD) == b"initial"
    target.put(b"event", b"evidence")
    target.put(b"locator", b"event")
    target.put(HEAD, b"advanced", replace=True)
    if phase == "before":
        os._exit(71)
os._exit(71)
"""
    for phase in ("before", "after"):
        result = subprocess.run(
            [sys.executable, "-c", child, str(tmp_path), engine, phase],
            check=False, timeout=30,
        )
        assert result.returncode == 71
        target = KV(tmp_path, engine, fresh=False)
        try:
            if phase == "before":
                assert target.get(HEAD) == b"initial"
                assert target.get(b"event") is None
                assert target.get(b"locator") is None
                assert target.count() == 1
            else:
                assert target.get(HEAD) == b"advanced"
                assert target.get(b"event") == b"evidence"
                assert target.get(b"locator") == b"event"
                assert target.count() == 3
        finally:
            target.close()
