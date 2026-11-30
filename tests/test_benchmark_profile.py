from pathlib import Path

import pytest

from marketworld.benchmarks.profile import (
    percentile,
    run_profile,
    sqlite_file_sizes,
)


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


@pytest.mark.parametrize(
    ("workload", "expected_actions", "expected_trades", "expected_reserved"),
    [
        ("matched", 8, 4, 0),
        ("resting", 4, 0, 4),
        ("cancel", 8, 0, 0),
        ("multi", 8, 4, 0),
    ],
)
def test_profile_certifies_representative_workload_shapes(
    tmp_path: Path,
    workload: str,
    expected_actions: int,
    expected_trades: int,
    expected_reserved: int,
) -> None:
    report = run_profile(
        tmp_path / f"{workload}.sqlite3",
        pairs=4,
        workload=workload,
    )

    assert report["workload"]["mode"] == workload
    assert report["workload"]["actions"] == expected_actions
    assert report["workload"]["expected_trades"] == expected_trades
    assert report["workload"]["instrument_count"] == (4 if workload == "multi" else 1)

    for profile_name in ("in_memory_market", "sqlite_gateway"):
        profile = report[profile_name]
        assert profile["actions"] == expected_actions
        assert profile["trades"] == expected_trades
        assert profile["account_state"]["seller_reserved_quantity"] == expected_reserved

    persistent = report["sqlite_gateway"]
    assert persistent["hash_chain_verification"]["valid"] is True
    assert persistent["recovery"]["recovered_market_revision"] == expected_actions
    assert persistent["account_state"] == report["in_memory_market"]["account_state"]
    assert persistent["storage"]["final_files"]["database_bytes"] > 0
    assert persistent["storage"]["incremental_database_bytes_per_action"] >= 0


def test_profile_rejects_unknown_workload_and_non_positive_pairs(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="workload must be one of"):
        run_profile(tmp_path / "unknown.sqlite3", pairs=2, workload="unknown")
    with pytest.raises(ValueError, match="positive integer"):
        run_profile(tmp_path / "zero.sqlite3", pairs=0)


def test_multi_profile_supports_fewer_pairs_than_instruments(tmp_path: Path) -> None:
    report = run_profile(
        tmp_path / "multi-small.sqlite3",
        pairs=1,
        workload="multi",
    )

    assert report["workload"]["instrument_count"] == 4
    assert report["sqlite_gateway"]["actions"] == 2
    assert report["sqlite_gateway"]["trades"] == 1
    assert report["sqlite_gateway"]["account_state"]["buyer_position_quantity"] == 1
