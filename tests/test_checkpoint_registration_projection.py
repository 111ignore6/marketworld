"""Exact packing, bounded projection and independent fail-closed recovery."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from hashlib import file_digest
from pathlib import Path

import pytest

from marketworld.market.models import Side
from marketworld.participants.service import (
    RunManager,
    experimental_checkpoint_registration_projection,
)
from marketworld.runs.checkpoint import (
    EQUITY_HISTORY_CHECKPOINT_COMPRESSION as LAYOUT,
)
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest, initialize_v10


@pytest.fixture
def actual_history(tmp_path: Path) -> tuple[Path, str]:
    path = tmp_path / "history.sqlite3"
    manifest = InitManifest.model_validate({
        "run_id": "history", "seed": 42, "duration_ticks": 10,
        "equity_sample_interval_ticks": 1,
        "instruments": [{"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100}],
        "participants": [{"participant_id": "buyer", "cash_minor": 10000},
                         {"participant_id": "seller", "positions": {"ACME": 10}}],
    })
    init = initialize_v10(path, manifest, engine="v14-lab", codec="zstd-9",
                          checkpoint_layout=LAYOUT)
    with open_hybrid_manager(path, checkpoint_layout=LAYOUT,
                             checkpoint_interval_events=None) as manager:
        tokens = init["participant_tokens"]
        buyer = manager.authenticate("history", tokens["buyer"])
        seller = manager.authenticate("history", tokens["seller"])
        for tick in range(1, 6):
            manager.advance_run("history", tick)
            manager.submit_order(seller, f"sa{tick}", f"s{tick}", "ACME", Side.SELL, 100, 1)
            manager.submit_order(buyer, f"ba{tick}", f"b{tick}", "ACME", Side.BUY, 100, 1)
            manager.checkpoint_run("history")
        head = manager.checkpoint_status("history")["timeline_head_sequence"]
        expected = stream_state_fingerprint(manager.get_run("history"), include_journal=True)
    assert seal_hybrid_hot(path, "history", through_sequence=head, codec="zstd-9")["verified"]
    return path, expected


def test_actual_sealed_recovery_fallback_and_immutable_source(
    actual_history: tuple[Path, str],
) -> None:
    path, expected = actual_history
    for fallback in ("newest", "older", "genesis"):
        with sqlite3.connect(path) as connection:
            if fallback == "older":
                connection.execute(
                    "UPDATE checkpoints SET state_blob=x'00' WHERE sequence="
                    "(SELECT MAX(sequence) FROM checkpoints)"
                )
            elif fallback == "genesis":
                connection.execute("DELETE FROM checkpoints")
        with path.open("rb") as stream:
            before = file_digest(stream, "sha256").hexdigest()
        with experimental_checkpoint_registration_projection(), closing(
            _HybridReadStore(path),
        ) as store:
            restored = RunManager(store).get_run("history")
            assert stream_state_fingerprint(restored, include_journal=True) == expected
        with path.open("rb") as stream:
            assert file_digest(stream, "sha256").hexdigest() == before


@pytest.mark.parametrize("table", ["sealed_blocks", "sealed_locator_kway_segments"])
def test_corrupt_actual_source_never_admitted(
    actual_history: tuple[Path, str], table: str,
) -> None:
    path, _ = actual_history
    with sqlite3.connect(path) as connection:
        if table == "sealed_blocks":
            connection.execute("UPDATE sealed_blocks SET digest=zeroblob(32)")
        else:
            connection.execute("UPDATE sealed_locator_kway_segments SET digest=zeroblob(32)")
    with experimental_checkpoint_registration_projection(), closing(
        _HybridReadStore(path),
    ) as store:
        with pytest.raises(StorageError):
            RunManager(store)


def test_actual_projection_stops_only_after_full_roster_and_verifier_still_runs(
    actual_history: tuple[Path, str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage.evidence_reader import EvidenceReader

    path, expected = actual_history
    projected: list[int] = []
    complete: list[bool] = []
    original_registration = EvidenceReader.registration_ids
    original_verify = _HybridReadStore.verify_hash_chain_with_events

    def instrumented_registration(self, through_sequence):
        # Count actual rows decoded for registration projection, not the later
        # full authenticated chain/semantic visitor.
        for row in self.timeline(1, through_sequence):
            projected.append(row[1])
            if row[3] == "participant_registered":
                yield row[4]

    def instrumented_verify(self, *args, **kwargs):
        valid = original_verify(self, *args, **kwargs)
        complete.append(valid)
        return valid

    monkeypatch.setattr(EvidenceReader, "registration_ids", instrumented_registration)
    monkeypatch.setattr(_HybridReadStore, "verify_hash_chain_with_events", instrumented_verify)
    with closing(_HybridReadStore(path)) as store:
        assert stream_state_fingerprint(
            RunManager(store).get_run("history"), include_journal=True,
        ) == expected
    reference_rows = len(projected)
    projected.clear()
    with experimental_checkpoint_registration_projection(), closing(
        _HybridReadStore(path),
    ) as store:
        assert stream_state_fingerprint(
            RunManager(store).get_run("history"), include_journal=True,
        ) == expected
    assert len(projected) == 3 < reference_rows  # created, buyer, seller
    assert complete == [True, True]
    monkeypatch.setattr(EvidenceReader, "registration_ids", original_registration)


def test_hash_valid_late_registration_is_rejected_despite_projection_stop(tmp_path: Path) -> None:
    from marketworld.market.instruments import InstrumentSpec
    from marketworld.runs.experiment import ExperimentConfig
    from marketworld.storage.sqlite import SQLiteStore

    path = tmp_path / "late-registration.sqlite3"
    with closing(SQLiteStore(path)) as store:
        manager = RunManager(store, checkpoint_layout=LAYOUT, checkpoint_interval_events=None)
        manager.create_run(ExperimentConfig(
            "late", 42, (InstrumentSpec("ACME", "Acme", 1, 1, 1000, 100),), 10,
            equity_sample_interval_ticks=1,
        ))
        manager.register_participant("late", "buyer", cash_minor=1000)
        manager.register_participant("late", "seller", positions={"ACME": 10})
        manager.start_run("late")
        manager.advance_run("late", 1)
        # Adversarial test-only injection using the durable writer, not arbitrary
        # hash corruption: hash chain and subsequent checkpoint marker are valid,
        # but the registration is forbidden by the independently checked lifecycle.
        late_head = store.record_event(
            "late", 1, "participant_registered", {"participant_id": "buyer"}, {},
            expected_head=manager._heads["late"],
        )
        manager._heads["late"] = late_head
        manager.checkpoint_run("late")
        assert store.verify_hash_chain("late")
    with experimental_checkpoint_registration_projection(), closing(
        SQLiteStore(path),
    ) as store:
        with pytest.raises((StorageError, ValueError)):
            RunManager(store)
