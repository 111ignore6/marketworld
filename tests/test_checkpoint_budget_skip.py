"""The V8 reference records an oversized checkpoint instead of aborting."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from marketworld.benchmarks import online_storage_certification as online
from marketworld.participants.service import RunManager
from marketworld.runs import checkpoint as checkpoint_module
from marketworld.runs.checkpoint import CheckpointError, CheckpointSizeBudgetError


def test_size_guard_raises_the_dedicated_budget_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(checkpoint_module, "MAX_CHECKPOINT_BYTES", 1024)

    with pytest.raises(CheckpointSizeBudgetError):
        checkpoint_module._checkpoint_json_size({"blob": "a" * 4096})


def test_budget_error_is_a_checkpoint_error() -> None:
    assert issubclass(CheckpointSizeBudgetError, CheckpointError)


def test_reference_records_a_skipped_checkpoint(tmp_path: Path) -> None:
    def oversized(self: RunManager, run_id: str) -> None:
        raise CheckpointSizeBudgetError("checkpoint exceeds the uncompressed size budget")

    with patch.object(RunManager, "checkpoint_run", oversized):
        result = online._generate_reference(
            tmp_path / "v8.sqlite3", 1, "long", "resting",
        )

    assert result["checkpoint_skipped"] == "state_exceeds_budget"
    assert result["checkpoint_seconds"] is None
    assert result["durable_actions"] == 1
    assert result["file_family_bytes"] > 0


def test_reference_keeps_measuring_a_checkpoint_that_fits(tmp_path: Path) -> None:
    result = online._generate_reference(tmp_path / "v8.sqlite3", 1, "long", "resting")

    assert result["checkpoint_skipped"] is None
    assert isinstance(result["checkpoint_seconds"], float)
    assert result["checkpoint_seconds"] > 0


def test_other_checkpoint_errors_still_abort_the_reference(tmp_path: Path) -> None:
    def broken(self: RunManager, run_id: str) -> None:
        raise CheckpointError("ledger is missing required system accounts")

    with patch.object(RunManager, "checkpoint_run", broken):
        with pytest.raises(CheckpointError):
            online._generate_reference(tmp_path / "v8.sqlite3", 1, "long", "resting")


def test_take_checkpoint_records_the_budget_limit() -> None:
    class Oversized:
        def checkpoint_run(self, run_id: str) -> object:
            raise CheckpointSizeBudgetError("checkpoint exceeds the uncompressed size budget")

    seconds, skipped = online._take_checkpoint(Oversized(), "run-1")

    assert seconds is None
    assert skipped == "state_exceeds_budget"


def test_take_checkpoint_measures_a_normal_checkpoint() -> None:
    class Healthy:
        def checkpoint_run(self, run_id: str) -> object:
            return 1

    seconds, skipped = online._take_checkpoint(Healthy(), "run-1")

    assert skipped is None
    assert isinstance(seconds, float)
    assert seconds >= 0.0


def test_take_checkpoint_still_raises_other_errors() -> None:
    class Broken:
        def checkpoint_run(self, run_id: str) -> object:
            raise CheckpointError("ledger is missing required system accounts")

    with pytest.raises(CheckpointError):
        online._take_checkpoint(Broken(), "run-1")


def test_impossible_checkpoint_rejected_before_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, manager, buyer, seller, _ = online._create_market(tmp_path / "capacity.db", 2)
    try:
        online._submit_pair(manager, buyer, seller, 0, "long", "resting")
        run = manager.get_run(online.RUN_ID)
        head = store.timeline_head_sequence(online.RUN_ID)
        limit = checkpoint_module._MIN_RESTING_ROW_BYTES
        monkeypatch.setattr(checkpoint_module, "MAX_CHECKPOINT_BYTES", limit)
        checkpoint_module.check_checkpoint_capacity(run)
        # The ordinary encoder remains the authority for borderline inputs.
        with pytest.raises(CheckpointSizeBudgetError):
            manager.checkpoint_run(online.RUN_ID)
        monkeypatch.setattr(checkpoint_module, "MAX_CHECKPOINT_BYTES", limit - 1)
        with patch.object(type(run), "export_state", side_effect=AssertionError):
            assert online._take_checkpoint(manager, online.RUN_ID) == (
                None, "state_exceeds_budget",
            )
        assert store.timeline_head_sequence(online.RUN_ID) == head
        online._submit_pair(manager, buyer, seller, 1, "long", "resting")
    finally:
        store.close()
