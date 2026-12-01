"""Direct construction retains all raw evidence and metadata, without cloning."""

from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.hybrid_candidate import build_hybrid, rehydrate_hybrid
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sealed_range import SealError
from marketworld.storage.sqlite import SQLiteStore

RUN_ID = "profile-persisted"


@pytest.mark.parametrize("workload", ["matched", "resting", "cancel", "multi"])
@pytest.mark.parametrize("full", [False, True])
def test_direct_build_exact_roundtrip(tmp_path: Path, workload: str, full: bool) -> None:
    source = tmp_path / "source.sqlite3"
    old = tmp_path / "old.sqlite3"
    direct = tmp_path / "direct.sqlite3"
    run_profile(source, pairs=16, workload=workload)
    store = SQLiteStore(source)
    try:
        head = store.timeline_head_sequence(RUN_ID)
    finally:
        store.close()
    before = source.read_bytes()
    through = head if full else head // 2
    build_hybrid(source, old, RUN_ID, through_sequence=through, block_rows=4)
    result = build_hybrid_direct(source, direct, RUN_ID, through_sequence=through, block_rows=4)
    assert result["exact_raw_evidence_match"] is True
    assert result["exact_metadata_match"] is True
    assert recover_hybrid(direct) == recover_hybrid(old)
    first = rehydrate_hybrid(old, tmp_path / "old-restored.sqlite3")
    second = rehydrate_hybrid(direct, tmp_path / "direct-restored.sqlite3")
    assert first["tables"] == second["tables"]
    assert source.read_bytes() == before
    with pytest.raises(FileExistsError):
        build_hybrid_direct(source, direct, RUN_ID, through_sequence=through)


def test_direct_invalid_boundary_has_no_output(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    direct = tmp_path / "direct.sqlite3"
    run_profile(source, pairs=4)
    with pytest.raises(SealError, match="committed source head"):
        build_hybrid_direct(source, direct, RUN_ID, through_sequence=1000)
    assert not direct.exists()
