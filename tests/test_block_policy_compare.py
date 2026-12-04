"""Exact codec selection and block policy smoke test."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.block_policy_compare import compare
from marketworld.benchmarks.hybrid_advanced import RUN_ID, _generate
from marketworld.storage.sealed_range import build_range, decode_range


def test_auto_codec_uses_smallest_payload(tmp_path: Path) -> None:
    pytest.importorskip("zstandard")
    pytest.importorskip("lz4.block")
    source = tmp_path / "source.sqlite3"
    head = _generate(source, 32, "short")
    with closing(sqlite3.connect(source)) as db:
        db.execute("BEGIN")
        candidates = [
            build_range(db, RUN_ID, 1, head, codec=codec)
            for codec in ("zstd", "deflate", "lz4")
        ]
        auto = build_range(db, RUN_ID, 1, head, codec="auto")
        assert auto == min(candidates, key=lambda b: len(b.timeline) + len(b.trades))
        assert all(decode_range(auto) == decode_range(b) for b in candidates)


def test_block_policy_compare(tmp_path: Path) -> None:
    pytest.importorskip("zstandard")
    pytest.importorskip("lz4.block")
    result = compare(tmp_path / "lab", 16, 1)
    assert result["all_exact"]
    assert len(result["policies"]) == 5
