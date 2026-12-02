"""Exact key/value comparison and rollback smoke tests."""

from pathlib import Path

import pytest

from marketworld.benchmarks.kv_lab import run_lab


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
