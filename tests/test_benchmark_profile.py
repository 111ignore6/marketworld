from pathlib import Path

import pytest

from marketworld.benchmarks.profile import percentile, sqlite_file_sizes


def test_percentile_uses_nearest_rank_for_latency_samples() -> None:
    samples = [10, 20, 30, 40, 50]

    assert percentile(samples, 0) == 10
    assert percentile(samples, 50) == 30
    assert percentile(samples, 95) == 50
    assert percentile(samples, 100) == 50


def test_percentile_rejects_empty_samples_and_invalid_percentile() -> None:
    with pytest.raises(ValueError, match="at least one sample"):
        percentile([], 50)
    with pytest.raises(ValueError, match="between 0 and 100"):
        percentile([1, 2], 101)


def test_sqlite_file_sizes_include_database_wal_and_shm(tmp_path: Path) -> None:
    database = tmp_path / "profile.sqlite3"
    database.write_bytes(b"database")
    Path(f"{database}-wal").write_bytes(b"wal-data")
    Path(f"{database}-shm").write_bytes(b"shm")

    sizes = sqlite_file_sizes(database)

    assert sizes == {
        "database_bytes": 8,
        "wal_bytes": 8,
        "shm_bytes": 3,
    }
