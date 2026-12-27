from __future__ import annotations

import copy
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import (
    EQUITY_HISTORY_CHECKPOINT_COMPRESSION as LAYOUT,
)
from marketworld.runs.checkpoint import CheckpointError, decode_checkpoint
from marketworld.runs.equity_history_lab import EquityPrefix, create_delta, decode_delta
from marketworld.runs.experiment import ExperimentConfig
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.sqlite import SQLiteStore, StorageError
from marketworld.storage.v10_init import InitManifest, initialize_v10


def _config():
    return ExperimentConfig(
        "history",
        42,
        (InstrumentSpec("ACME", "Acme", 1, 1, 10000, 100),),
        10,
        equity_sample_interval_ticks=1,
    )


def _start(store, layout=LAYOUT):
    manager = RunManager(store, checkpoint_interval_events=None, checkpoint_layout=layout)
    manager.create_run(_config())
    buyer = manager.register_participant("history", "buyer", cash_minor=10000)
    seller = manager.register_participant("history", "seller", positions={"ACME": 10})
    manager.start_run("history")
    return manager, buyer, seller


def _advance(manager, buyer, seller):
    for tick in range(1, 6):
        manager.advance_run("history", tick)
        manager.submit_order(
            manager.authenticate("history", seller),
            f"as-{tick}",
            f"ask-{tick}",
            "ACME",
            Side.SELL,
            100 + tick,
            1,
        )
        manager.submit_order(
            manager.authenticate("history", buyer),
            f"bs-{tick}",
            f"bid-{tick}",
            "ACME",
            Side.BUY,
            100 + tick,
            1,
        )
        manager.checkpoint_run("history")


def test_retention_restart_fallback_and_no_downgrade(tmp_path):
    path = tmp_path / "history.sqlite3"
    with closing(SQLiteStore(path)) as store:
        manager, buyer, seller = _start(store)
        _advance(manager, buyer, seller)
        retained = store.recent_checkpoint_sequences("history")
        assert len(retained) == 2
        assert (
            len(
                [
                    ev
                    for ev in store.iter_timeline("history")
                    if ev["event_type"] == "checkpoint_created"
                ]
            )
            == 5
        )
        record = store.latest_checkpoint("history")
        envelope = decode_checkpoint(record["state_blob"], LAYOUT)
        assert "equity_samples" not in envelope["run_state"]
        assert envelope["run_state"]["equity_history_prefix"]["ticks"] == 5
        manager.advance_run("history", 8)
        expected = stream_state_fingerprint(manager.get_run("history"), include_journal=True)
    with closing(SQLiteStore(path)) as store:
        manager = RunManager(store, checkpoint_layout=LAYOUT, checkpoint_interval_events=None)
        assert (
            stream_state_fingerprint(manager.get_run("history"), include_journal=True) == expected
        )
    # Newest retained snapshot corruption falls back to older and verifies suffix markers.
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE checkpoints SET state_blob=? WHERE sequence=?", (b"corrupt", retained[0])
        )
    with closing(SQLiteStore(path)) as store:
        manager = RunManager(store, checkpoint_layout=LAYOUT, checkpoint_interval_events=None)
        assert (
            stream_state_fingerprint(manager.get_run("history"), include_journal=True) == expected
        )
        manager.checkpoint_run("history")
        assert store.latest_checkpoint("history")["valid"] is True
    with closing(SQLiteStore(path)) as store:
        manager = RunManager(store, checkpoint_interval_events=None)
        with pytest.raises(CheckpointError, match="layout cannot change"):
            manager.checkpoint_run("history")
    # No retained snapshots at all: verify every delta against genesis replay.
    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM checkpoints")
    with closing(SQLiteStore(path)) as store:
        manager = RunManager(store, checkpoint_layout=LAYOUT, checkpoint_interval_events=None)
        assert (
            stream_state_fingerprint(manager.get_run("history"), include_journal=True) == expected
        )


def test_no_upgrade_and_corrupt_delta(tmp_path):
    with closing(SQLiteStore(tmp_path / "legacy.sqlite3")) as store:
        manager, *_ = _start(store, "default")
        manager.checkpoint_run("history")
        newer = RunManager(store, checkpoint_layout=LAYOUT, checkpoint_interval_events=None)
        with pytest.raises(CheckpointError, match="layout cannot change"):
            newer.checkpoint_run("history")
    with closing(SQLiteStore(tmp_path / "delta.sqlite3")) as store:
        manager, *_ = _start(store)
        run = manager.get_run("history")
        delta, next_prefix = create_delta(
            run._equity_samples,
            EquityPrefix(),
            ("buyer", "seller"),
            1,
            4,
            "a" * 64,
        )
        assert next_prefix.ticks == 1
        for key, value in (("previous", "b" * 64), ("zstd_base64", "invalid!"), ("raw_bytes", 999)):
            changed = copy.deepcopy(delta)
            changed[key] = value
            with pytest.raises(CheckpointError):
                decode_delta(changed, EquityPrefix(), ("buyer", "seller"), 1, 4, "a" * 64)
        with pytest.raises(CheckpointError):
            decode_delta(delta, EquityPrefix(), ("buyer", "seller"), 1, 5, "a" * 64)


def test_v14_seal_and_restore(tmp_path: Path):
    path = tmp_path / "v14.sqlite3"
    manifest = InitManifest.model_validate(
        {
            "run_id": "history",
            "seed": 42,
            "duration_ticks": 10,
            "equity_sample_interval_ticks": 1,
            "instruments": [{"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100}],
            "participants": [
                {"participant_id": "buyer", "cash_minor": 10000},
                {"participant_id": "seller", "positions": {"ACME": 10}},
            ],
        }
    )
    init = initialize_v10(
        path, manifest, engine="v14-lab", codec="zstd-9", checkpoint_layout=LAYOUT
    )
    tokens = init["participant_tokens"]
    with open_hybrid_manager(
        path, checkpoint_layout=LAYOUT, checkpoint_interval_events=None
    ) as manager:
        _advance(manager, tokens["buyer"], tokens["seller"])
        manager.advance_run("history", 10)
        manager.checkpoint_run("history")
        expected = stream_state_fingerprint(manager.get_run("history"))
        head = manager.checkpoint_status("history")["timeline_head_sequence"]
    seal_hybrid_hot(path, "history", through_sequence=head, codec="zstd-9")
    result = recover_hybrid(path)
    assert result["verified"] and result["runs"]["history"]["state_fingerprint"] == expected
    # Mutating a sealed evidence block fails rather than reconstructing silently.
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM timeline").fetchone()[0] == 0


def test_automatic_external_failure_not_silently_deferred(tmp_path, monkeypatch):
    with closing(SQLiteStore(tmp_path / "bound.sqlite3")) as store:
        manager, *_ = _start(store)
        manager._checkpoint_interval_events = 1
        monkeypatch.setattr("marketworld.runs.equity_history_lab.MAX_MARKER_TEXT", 1)
        with pytest.raises(StorageError, match="committed advance retained"):
            manager.advance_run("history", 1)
        assert manager.get_run("history").current_tick == 1
        assert store.latest_checkpoint("history") is None
        assert manager.checkpoint_status("history")["due"] is True


def test_atomic_marker_insert_failure_and_tail_recovery(tmp_path):
    path = tmp_path / "atomic.sqlite3"
    with closing(SQLiteStore(path)) as store:
        manager, *_ = _start(store)
        manager.checkpoint_run("history")
        manager.advance_run("history", 3)
        head = store.timeline_head_sequence("history")
        expected = stream_state_fingerprint(manager.get_run("history"))
        # Interrupt exactly between timeline marker and snapshot insertion. Both
        # are in the same transaction and must roll back, including head update.
        with store.transaction() as conn:
            conn.execute("""
                CREATE TRIGGER stop_checkpoint BEFORE INSERT ON checkpoints
                BEGIN SELECT RAISE(ABORT, 'fixture interruption'); END
            """)
        with pytest.raises(StorageError, match="failed to persist run checkpoint"):
            manager.checkpoint_run("history")
        assert store.timeline_head_sequence("history") == head
        with store.transaction() as conn:
            conn.execute("DROP TRIGGER stop_checkpoint")
    with closing(SQLiteStore(path)) as store:
        manager = RunManager(store, checkpoint_layout=LAYOUT, checkpoint_interval_events=None)
        assert stream_state_fingerprint(manager.get_run("history")) == expected
        manager.checkpoint_run("history")
        latest = store.latest_checkpoint("history")
        marker = store.timeline_record("history", latest["sequence"])
        assert marker["payload"]["equity_history"]["first_tick_index"] == 1
        assert marker["payload"]["equity_history"]["end_tick_index"] == 3
    # A corrupt immutable delta is not merely a corrupt disposable snapshot:
    # hash-chain admission must reject the database; no fallback to a score.
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE timeline SET payload_json='{}' WHERE sequence=?",
            (latest["sequence"],),
        )
    with closing(SQLiteStore(path)) as store:
        with pytest.raises(StorageError):
            RunManager(store, checkpoint_layout=LAYOUT)


def test_equity_codec_has_distinct_magic_and_envelope(tmp_path):
    with closing(SQLiteStore(tmp_path / "codec.sqlite3")) as store:
        manager, *_ = _start(store)
        manager.checkpoint_run("history")
        blob = store.latest_checkpoint("history")["state_blob"]
        from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_MAGIC

        assert blob.startswith(EQUITY_HISTORY_CHECKPOINT_MAGIC)
        assert decode_checkpoint(blob)["format"] == "marketworld-run-checkpoint-equity-v1"
        for wrong in ("zstd-json-v1", "zlib-json-v1", "lab-reservation-history-v1"):
            with pytest.raises(CheckpointError):
                decode_checkpoint(blob, wrong)
        with pytest.raises(CheckpointError):
            decode_checkpoint(blob[len(EQUITY_HISTORY_CHECKPOINT_MAGIC) :], LAYOUT)


def test_selective_checkpoint_markers_match_exact_mixed_prefix_and_keep_chain_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    from marketworld.storage.hybrid_recovery import _HybridReadStore

    path = tmp_path / "mixed-markers.sqlite3"
    manifest = InitManifest.model_validate({
        "run_id": "history", "seed": 42, "duration_ticks": 10,
        "equity_sample_interval_ticks": 1,
        "instruments": [{"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100}],
        "participants": [
            {"participant_id": "buyer", "cash_minor": 10000},
            {"participant_id": "seller", "positions": {"ACME": 10}},
        ],
    })
    init = initialize_v10(
        path, manifest, engine="v14-lab", codec="zstd-9", checkpoint_layout=LAYOUT,
    )
    tokens = init["participant_tokens"]
    with open_hybrid_manager(
        path, checkpoint_layout=LAYOUT, checkpoint_interval_events=None,
    ) as manager:
        _advance(manager, tokens["buyer"], tokens["seller"])
        store = manager._store
        markers = [r for r in store.iter_timeline("history")
                   if r["event_type"] == "checkpoint_created"]
        assert len(markers) >= 5
        middle, last = markers[2]["sequence"], markers[-1]["sequence"]
        assert list(store.iter_checkpoint_history_markers("history", last)) == markers
        state = stream_state_fingerprint(manager.get_run("history"), include_journal=True)
    seal_hybrid_hot(path, "history", through_sequence=middle, codec="zstd-9")
    with closing(_HybridReadStore(path)) as store:
        assert store.verify_hash_chain("history")
        for boundary in (1, middle - 1, middle, last):
            projected = list(store.iter_checkpoint_history_markers("history", boundary))
            expected = [r for r in markers if r["sequence"] <= boundary]
            assert projected == expected
        with pytest.raises(StorageError, match="exceeds"):
            list(store.iter_checkpoint_history_markers("history", last + 1))
        with monkeypatch.context() as old:
            old.setattr(store, "iter_checkpoint_history_markers", None)
            recovered = RunManager(store).get_run("history")
            assert stream_state_fingerprint(recovered, include_journal=True) == state
    with closing(_HybridReadStore(path)) as store:
        recovered = RunManager(store).get_run("history")
        assert stream_state_fingerprint(recovered, include_journal=True) == state
    # A corrupted non-marker action must still fail the independent full
    # chain scan, not be overlooked because the marker pass skips projection.
    with sqlite3.connect(path) as db:
        cursor = db.execute(
            "UPDATE timeline SET payload_blob=x'00' WHERE sequence=("
            "SELECT MIN(sequence) FROM timeline WHERE event_type='submit_order')",
        )
        assert cursor.rowcount == 1
    with closing(_HybridReadStore(path)) as store:
        with pytest.raises(StorageError):
            RunManager(store)
