"""Real evidence import and exact mixed storage-class preservation."""

from pathlib import Path

import pytest

from marketworld.benchmarks.storage_lab import Backend, decode_row, encode_row, run_lab
from marketworld.storage.wire_schema import TABLES


@pytest.mark.parametrize("response", ["{\"ok\":true}", b"\x00\xff", None])
def test_wire_preserves_mixed_storage_classes(response):
    spec = TABLES[0]
    row = (
        "run", 1, 0, "submit_order", "人", "a", b"hash", "{}", None,
        1, response, None, b"event", 4, "time",
    )
    decoded = decode_row(spec, encode_row(spec, row))
    assert decoded == row
    assert tuple(map(type, decoded)) == tuple(map(type, row))


def test_sqlite_lab_same_source(tmp_path: Path) -> None:
    result = run_lab(tmp_path / "lab", 16, 8, ["sqlite"])
    row = result["results"][0]
    assert row["typed_evidence_match"]
    assert row["counts"]["action_trades"] == 16
    assert row["counts"]["timeline"] == result["timeline_events"]
    assert row["settings"]["synchronous"] == "FULL"
    assert row["retained_bytes"] > 0


def test_duckdb_lab_same_source(tmp_path: Path) -> None:
    pytest.importorskip("duckdb")
    result = run_lab(tmp_path / "lab", 16, 8, ["duckdb"])
    assert result["results"][0]["typed_evidence_match"]


def test_refuses_existing_file(tmp_path: Path) -> None:
    target = Backend("sqlite", tmp_path)
    target.path.touch()
    with pytest.raises(ValueError, match="existence"):
        target.connect(fresh=True)

def test_duckdb_ingest_methods(tmp_path: Path) -> None:
    pytest.importorskip("duckdb")
    from marketworld.benchmarks.duckdb_ingest_compare import compare

    result = compare(tmp_path / "duck", 12, 1)
    assert result["all_typed_evidence_match"]
    assert set(result["median_import_seconds"]) == {
        "executemany", "multi_values", "column_vectors",
    }
