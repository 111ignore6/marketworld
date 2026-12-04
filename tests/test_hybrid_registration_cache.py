"""Recovery reuses only bounded registration evidence from a verified snapshot."""

from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage import hybrid_recovery
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.hybrid_candidate import build_hybrid
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.sqlite import SQLiteStore

RUN_ID = "profile-persisted"


@pytest.mark.parametrize("overflow", [False, True])
def test_registration_cache_is_exact_and_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, overflow: bool,
) -> None:
    source = tmp_path / "source.sqlite3"
    hybrid = tmp_path / "hybrid.sqlite3"
    run_profile(source, pairs=24)
    build_hybrid(source, hybrid, RUN_ID, through_sequence=40, block_rows=4)
    if overflow:
        monkeypatch.setattr(hybrid_recovery, "MAX_CACHED_REGISTRATIONS", 1)
    baseline = SQLiteStore(source)
    adapter = _HybridReadStore(hybrid)
    try:
        head = baseline.timeline_head_sequence(RUN_ID)
        assert adapter.verify_hash_chain(RUN_ID)
        original = EvidenceReader.registration_ids
        calls = 0

        def counted(reader, bound):
            nonlocal calls
            calls += 1
            yield from original(reader, bound)

        monkeypatch.setattr(EvidenceReader, "registration_ids", counted)
        for bound in (0, 1, 2, 3, head):
            assert list(adapter.iter_participant_registration_ids(RUN_ID, bound)) == list(
                baseline.iter_participant_registration_ids(RUN_ID, bound)
            )
        assert calls == (5 if overflow else 0)
    finally:
        adapter.close()
        baseline.close()
