import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.benchmarks.checkpoints import run_checkpoint_profile


def test_checkpoint_profile_compares_identical_recovery_states(tmp_path: Path) -> None:
    report = run_checkpoint_profile(tmp_path / "checkpoint-profile", pairs=6)

    workload = report["workload"]
    checkpoint = report["checkpoint"]
    recovery = report["recovery"]
    equivalence = report["equivalence"]
    assert isinstance(workload, dict)
    assert isinstance(checkpoint, dict)
    assert isinstance(recovery, dict)
    assert isinstance(equivalence, dict)

    assert report["profile_version"] == 10
    assert workload["actions"] == 12
    assert checkpoint["prefix_actions"] == 6
    assert checkpoint["suffix_actions"] == 6
    assert checkpoint["compressed_bytes"] > 0
    assert checkpoint["uncompressed_bytes"] >= checkpoint["compressed_bytes"]
    assert checkpoint["compression"] in {"zlib-json-v1", "zstd-json-v1"}
    assert isinstance(checkpoint["database_file_bytes_added"], int)
    assert isinstance(checkpoint["allocated_page_bytes_added"], int)
    storage_object_bytes = checkpoint["storage_object_bytes"]
    assert isinstance(storage_object_bytes, dict)
    with closing(sqlite3.connect(":memory:")) as db:
        dbstat = bool(db.execute(
            "SELECT sqlite_compileoption_used('ENABLE_DBSTAT_VTAB')"
        ).fetchone()[0])
    if dbstat:
        assert "timeline" in storage_object_bytes
        assert "action_trades" in storage_object_bytes
    else:
        assert storage_object_bytes == {}
    assert "timeline_by_tick" not in storage_object_bytes
    assert "trades_by_instrument" not in storage_object_bytes
    assert equivalence["exact_exported_state_match"] is True

    checkpointed = recovery["checkpointed"]
    full_replay = recovery["full_replay"]
    assert isinstance(checkpointed, dict)
    assert isinstance(full_replay, dict)
    assert checkpointed["simulation_actions_replayed"] == 6
    assert full_replay["simulation_actions_replayed"] == 12
    assert isinstance(checkpointed["python_traced_peak_bytes"], int)
    assert isinstance(full_replay["python_traced_peak_bytes"], int)
    for result in (checkpointed, full_replay):
        assert result["sqlite_cache_size_pages"] == -32_000
        assert result["sqlite_mmap_size_bytes"] == 0
        assert result["sqlite_temp_store"] == 2
        assert result["current_rss_after_recovery_bytes"] is None or (
            isinstance(result["current_rss_after_recovery_bytes"], int)
            and result["current_rss_after_recovery_bytes"] > 0
        )
        assert result["current_rss_after_gc_bytes"] is None or (
            isinstance(result["current_rss_after_gc_bytes"], int)
            and result["current_rss_after_gc_bytes"] > 0
        )
        assert result["current_rss_after_malloc_trim_bytes"] is None or (
            isinstance(result["current_rss_after_malloc_trim_bytes"], int)
            and result["current_rss_after_malloc_trim_bytes"] > 0
        )
        assert result["malloc_trim_returned_memory"] is None or isinstance(
            result["malloc_trim_returned_memory"], bool
        )
    assert checkpointed["process_peak_rss_bytes"] is None or (
        isinstance(checkpointed["process_peak_rss_bytes"], int)
        and checkpointed["process_peak_rss_bytes"] > 0
    )
    assert full_replay["process_peak_rss_bytes"] is None or (
        isinstance(full_replay["process_peak_rss_bytes"], int)
        and full_replay["process_peak_rss_bytes"] > 0
    )
    assert recovery["simulation_replay_actions_saved"] == 6
    assert recovery["simulation_replay_action_reduction"] == 0.5


def test_checkpoint_profile_rejects_too_small_or_non_empty_workspaces(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="at least 2"):
        run_checkpoint_profile(tmp_path / "too-small", pairs=1)

    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "keep.txt").write_text("do not overwrite", encoding="utf-8")
    with pytest.raises(FileExistsError, match="non-empty"):
        run_checkpoint_profile(occupied, pairs=4)
