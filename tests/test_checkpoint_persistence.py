import hashlib
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import decode_checkpoint
from marketworld.runs.experiment import ExperimentConfig, RunStatus
from marketworld.scenarios.events import ScenarioEvent
from marketworld.storage.sqlite import SQLiteStore, StorageError


def make_config() -> ExperimentConfig:
    return ExperimentConfig(
        run_id="checkpoint-durable",
        seed=712,
        instruments=(
            InstrumentSpec(
                instrument_id="ACME",
                name="Acme",
                lot_size=1,
                min_price_ticks=1,
                max_price_ticks=10_000,
                initial_price_ticks=100,
            ),
        ),
        duration_ticks=20,
        fee_bps=100,
        equity_sample_interval_ticks=2,
    )


def prepare_checkpointed_run(path: Path) -> tuple[dict[str, str], dict[str, object]]:
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    tokens = {
        "buyer": manager.register_participant("checkpoint-durable", "buyer", cash_minor=10_000),
        "seller": manager.register_participant(
            "checkpoint-durable", "seller", positions={"ACME": 3}
        ),
    }
    manager.schedule_scenario_event(
        "checkpoint-durable",
        ScenarioEvent(
            event_id="halt-at-six",
            event_type="market.trading_halt",
            schema_version=1,
            tick=6,
            payload={
                "instrument_id": "ACME",
                "halted": True,
                "reason": "durable checkpoint test",
            },
        ),
    )
    manager.start_run("checkpoint-durable")
    buyer = manager.authenticate("checkpoint-durable", tokens["buyer"])
    seller = manager.authenticate("checkpoint-durable", tokens["seller"])
    manager.submit_order(
        seller, "ask-before-checkpoint", "ask-1", "ACME", Side.SELL, 100, 2
    )
    manager.submit_order(
        buyer, "bid-before-checkpoint", "bid-1", "ACME", Side.BUY, 100, 1
    )
    manager.advance_run("checkpoint-durable", until_tick=4)
    checkpoint_sequence = manager.checkpoint_run("checkpoint-durable")
    assert checkpoint_sequence == store.timeline_head_sequence("checkpoint-durable")
    checkpoint = store.latest_checkpoint("checkpoint-durable")
    assert checkpoint is not None and checkpoint["valid"] is True
    envelope = decode_checkpoint(checkpoint["state_blob"])
    run_state = envelope["run_state"]
    assert isinstance(run_state, dict)
    market = run_state["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    ledger = exchange["ledger"]
    assert isinstance(ledger, dict)
    assert ledger["journal_externalized"] is True
    assert "journal" not in ledger
    streamed = next(store.iter_recent_checkpoints("checkpoint-durable"), None)
    assert streamed == checkpoint
    assert store.recent_checkpoints("checkpoint-durable") == (checkpoint,)
    seller = manager.authenticate("checkpoint-durable", tokens["seller"])
    manager.cancel_order(seller, "cancel-after-checkpoint", "ask-1")
    manager.advance_run("checkpoint-durable", until_tick=10)
    run = manager.get_run("checkpoint-durable")
    expected: dict[str, object] = {
        "snapshot": run.snapshot("ACME"),
        "buyer": run.account("buyer"),
        "seller": run.account("seller"),
        "journal": run._market.journal,
        "buyer_curve": run.equity_samples("buyer"),
        "seller_curve": run.equity_samples("seller"),
        "tick": run.current_tick,
        "status": run.status,
        "revision": run.market_revision,
    }
    store.close()
    return tokens, expected


def test_restart_uses_checkpoint_and_replays_only_the_suffix(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "checkpoint.sqlite3"
    tokens, expected = prepare_checkpointed_run(path)
    replayed_actions: list[str] = []
    original = RunManager._execute_action

    def track(self, run, principal, action_id, payload):
        replayed_actions.append(action_id)
        return original(self, run, principal, action_id, payload)

    monkeypatch.setattr(RunManager, "_execute_action", track)
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        run = manager.get_run("checkpoint-durable")
        assert replayed_actions == ["cancel-after-checkpoint"]
        assert run.snapshot("ACME") == expected["snapshot"]
        assert run.account("buyer") == expected["buyer"]
        assert run.account("seller") == expected["seller"]
        assert run._market.journal == expected["journal"]
        assert run.equity_samples("buyer") == expected["buyer_curve"]
        assert run.equity_samples("seller") == expected["seller_curve"]
        assert run.current_tick == expected["tick"]
        assert run.status is expected["status"] is RunStatus.RUNNING
        assert run.market_revision == expected["revision"]
        buyer = manager.authenticate("checkpoint-durable", tokens["buyer"])
        assert manager.receipt(buyer, "bid-before-checkpoint").accepted is True
        assert store.verify_hash_chain("checkpoint-durable")
    finally:
        store.close()


@pytest.mark.parametrize(
    "codec_mode",
    ["live-index", "reservation", "reservation-history", "dictionary"],
)
def test_lab_codec_checkpoint_marker_restart_and_corrupt_fallback(
    tmp_path: Path,
    monkeypatch,
    codec_mode: Literal[
        "live-index", "reservation", "reservation-history", "dictionary"
    ],
) -> None:
    pytest.importorskip("zstandard")
    import marketworld.participants.service as service
    from marketworld.runs.checkpoint_index_lab import (
        decode_compact_checkpoint,
        encode_compact_checkpoint,
    )
    from marketworld.runs.checkpoint_reservation_lab import (
        decode_compact_reservation_checkpoint,
        encode_compact_reservation_checkpoint,
    )
    path = tmp_path / "lab.sqlite3"
    base_state: dict[str, object] | bytes | None = None
    base_blob: bytes | None = None
    base_marker_sequence: int | None = None

    if codec_mode == "dictionary":
        from marketworld.runs.checkpoint_dictionary_lab import (
            decode_dictionary_checkpoint,
            dictionary_checkpoint_base,
            encode_dictionary_checkpoint,
        )
        from marketworld.runs.checkpoint_reservation_lab import (
            compact_reservation_checkpoint_json,
            compact_reservation_envelope,
            expand_compact_reservation_envelope,
        )

        base_codec = "lab-reservation-v1"
        lab_codec = "lab-dictionary-v1"
        compression_calls = 0

        def selected_codec() -> str:
            nonlocal compression_calls
            compression_calls += 1
            return base_codec if compression_calls == 1 else lab_codec

        def encode_lab(state: dict[str, object], compression: str) -> bytes:
            nonlocal base_blob, base_state, base_marker_sequence
            compact = compact_reservation_envelope(state)
            if compression == base_codec:
                base_blob = encode_compact_reservation_checkpoint(state)
                base_state = compact_reservation_checkpoint_json(base_blob)
                base_marker_sequence = int(state["base_sequence"]) + 1
                return base_blob
            if (compression != lab_codec or base_blob is None or base_state is None
                    or base_marker_sequence is None):
                raise ValueError("dictionary lab checkpoint base is unavailable")
            return encode_dictionary_checkpoint(
                compact,
                base_state,
                dictionary_sequence=base_marker_sequence,
                dictionary_blob_hash=hashlib.sha256(base_blob).digest(),
                zstd_level=9,
                window_log=20,
            )

        def decode_lab(blob: bytes, compression: str | None = None):
            if compression == base_codec:
                return decode_compact_reservation_checkpoint(blob)
            if compression != lab_codec:
                return original_decode(blob, compression)
            base_sequence, base_blob_hash = dictionary_checkpoint_base(blob)
            with sqlite3.connect(path) as connection:
                row = connection.execute(
                    "SELECT compression,state_blob,state_hash FROM checkpoints "
                    "WHERE run_id=? AND sequence=?",
                    ("checkpoint-durable", base_sequence),
                ).fetchone()
            if row is None or row[0] != base_codec:
                raise ValueError("dictionary checkpoint base row is unavailable")
            retained_blob = bytes(row[1])
            retained_hash = bytes(row[2])
            if (hashlib.sha256(retained_blob).digest() != retained_hash
                    or retained_hash != base_blob_hash):
                raise ValueError("dictionary checkpoint base hash differs")
            compact_base = compact_reservation_checkpoint_json(retained_blob)
            compact_target = decode_dictionary_checkpoint(
                blob,
                compact_base,
                dictionary_sequence=base_sequence,
                dictionary_blob_hash=retained_hash,
            )
            return expand_compact_reservation_envelope(compact_target)

        lab_encode = encode_lab
        lab_decode = decode_lab
        monkeypatch.setattr(service, "checkpoint_compression", selected_codec)
    else:
        if codec_mode in ("reservation", "reservation-history"):
            lab_codec = (
                "lab-reservation-history-v1"
                if codec_mode == "reservation-history"
                else "lab-reservation-v1"
            )
            if codec_mode == "reservation-history":
                def lab_encode(state: dict[str, Any]) -> bytes:
                    return encode_compact_reservation_checkpoint(
                        state, externalize_seen_order_ids=True,
                    )
            else:
                lab_encode = encode_compact_reservation_checkpoint
            lab_decode = decode_compact_reservation_checkpoint
        else:
            lab_codec = "lab-live-index-v1"
            lab_encode = encode_compact_checkpoint
            lab_decode = decode_compact_checkpoint
    original_decode = service.decode_checkpoint
    if codec_mode != "dictionary":
        monkeypatch.setattr(service, "checkpoint_compression", lambda: lab_codec)
        monkeypatch.setattr(
            service, "encode_checkpoint", lambda state, _: lab_encode(state)
        )
    if codec_mode == "dictionary":
        monkeypatch.setattr(service, "encode_checkpoint", lab_encode)
    monkeypatch.setattr(
        service,
        "SUPPORTED_CHECKPOINT_COMPRESSIONS",
        service.SUPPORTED_CHECKPOINT_COMPRESSIONS
        | (
            {"lab-reservation-v1", lab_codec}
            if codec_mode == "dictionary" else {lab_codec}
        ),
    )
    if codec_mode != "dictionary":
        monkeypatch.setattr(service, "decode_checkpoint", lambda blob, codec=None: (
            lab_decode(blob) if codec == lab_codec else original_decode(blob, codec)
        ))
    else:
        monkeypatch.setattr(service, "decode_checkpoint", lab_decode)
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    token = manager.register_participant("checkpoint-durable", "seller", positions={"ACME": 3})
    manager.start_run("checkpoint-durable")
    principal = manager.authenticate("checkpoint-durable", token)
    manager.submit_order(principal, "action", "order", "ACME", Side.SELL, 100, 2)
    first = manager.checkpoint_run("checkpoint-durable")
    manager.cancel_order(principal, "cancel", "order")
    expected = manager.get_run("checkpoint-durable").export_state()
    if codec_mode == "dictionary":
        store.close()
        child = r"""
import hashlib
import os
import sqlite3
import sys
from pathlib import Path
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint_dictionary_lab import encode_dictionary_checkpoint
from marketworld.runs.checkpoint_reservation_lab import (
    compact_reservation_checkpoint_json,
    compact_reservation_envelope,
    decode_compact_reservation_checkpoint,
)
from marketworld.storage.sqlite import SQLiteStore
import marketworld.participants.service as service

path = Path(sys.argv[1])
run_id = "checkpoint-durable"
base_sequence = int(sys.argv[2])
with sqlite3.connect(path) as db:
    base_row = db.execute(
        "SELECT compression,state_blob,state_hash FROM checkpoints "
        "WHERE run_id=? AND sequence=?", (run_id, base_sequence),
    ).fetchone()
if base_row is None or base_row[0] != "lab-reservation-v1":
    raise RuntimeError("missing retained full checkpoint")
base_blob, base_hash = bytes(base_row[1]), bytes(base_row[2])
if hashlib.sha256(base_blob).digest() != base_hash:
    raise RuntimeError("retained full checkpoint hash mismatch")
base_json = compact_reservation_checkpoint_json(base_blob)
service.SUPPORTED_CHECKPOINT_COMPRESSIONS |= {
    "lab-reservation-v1", "lab-dictionary-v1",
}
original_decode = service.decode_checkpoint
service.decode_checkpoint = lambda blob, codec=None: (
    decode_compact_reservation_checkpoint(blob)
    if codec == "lab-reservation-v1" else original_decode(blob, codec)
)
service.checkpoint_compression = lambda: "lab-dictionary-v1"
service.encode_checkpoint = lambda state, _codec: encode_dictionary_checkpoint(
    compact_reservation_envelope(state), base_json,
    dictionary_sequence=base_sequence,
    dictionary_blob_hash=base_hash,
    zstd_level=9,
    window_log=20,
)
store = SQLiteStore(path)
RunManager(store).checkpoint_run(run_id)
os._exit(91)
"""
        crashed = subprocess.run(
            [sys.executable, "-c", child, str(path), str(first)],
            capture_output=True,
            check=False,
        )
        assert crashed.returncode == 91, crashed.stderr.decode(errors="replace")
        store = SQLiteStore(path)
        checkpoint = store.latest_checkpoint("checkpoint-durable")
        assert checkpoint is not None
        latest = int(checkpoint["sequence"])
    else:
        latest = manager.checkpoint_run("checkpoint-durable")
    checkpoint = store.latest_checkpoint("checkpoint-durable")
    assert checkpoint is not None and checkpoint["valid"] is True
    marker = store.timeline_record("checkpoint-durable", checkpoint["sequence"])
    assert marker is not None and marker["payload"]["compression"] == lab_codec
    store.close()
    store = SQLiteStore(path)
    assert RunManager(store).get_run("checkpoint-durable").export_state() == expected
    store.close()
    with sqlite3.connect(path) as db:
        db.execute("UPDATE checkpoints SET state_blob = ? WHERE sequence = ?", (b"corrupt", latest))
    replayed: list[str] = []
    original_action = RunManager._execute_action

    def track(self, run, principal, action_id, payload):
        replayed.append(action_id)
        return original_action(self, run, principal, action_id, payload)

    monkeypatch.setattr(RunManager, "_execute_action", track)
    store = SQLiteStore(path)
    recovered_manager = RunManager(store)
    assert recovered_manager.get_run("checkpoint-durable").export_state() == expected
    assert store.checkpoint_record("checkpoint-durable", first)["valid"] is True
    assert replayed == ["cancel"]
    if codec_mode == "reservation-history":
        seller = recovered_manager.authenticate("checkpoint-durable", token)
        rejected_duplicate = recovered_manager.submit_order(
            seller, "duplicate-order-action", "order", "ACME",
            Side.SELL, 100, 1,
        )
        assert rejected_duplicate.accepted is False
        assert recovered_manager.submit_order(
            seller, "duplicate-order-action", "order", "ACME",
            Side.SELL, 100, 1,
        ) == rejected_duplicate
        expected = recovered_manager.get_run("checkpoint-durable").export_state()

        third = recovered_manager.checkpoint_run("checkpoint-durable")
        third_marker = store.timeline_record("checkpoint-durable", third)
        assert third_marker is not None
        assert third_marker["payload"]["compression"] == lab_codec
        assert store.checkpoint_record("checkpoint-durable", first) is None

        action_after_third = recovered_manager.submit_order(
            seller, "action-after-third", "order-after-third", "ACME",
            Side.SELL, 110, 1,
        )
        assert action_after_third.accepted is True
        fourth = recovered_manager.checkpoint_run("checkpoint-durable")
        fourth_marker = store.timeline_record("checkpoint-durable", fourth)
        assert fourth_marker is not None
        assert fourth_marker["payload"]["compression"] == lab_codec
        expected = recovered_manager.get_run("checkpoint-durable").export_state()
        assert store.checkpoint_record("checkpoint-durable", latest) is None
        assert store.recent_checkpoint_sequences("checkpoint-durable") == (
            fourth, third,
        )
        third_checkpoint = store.checkpoint_record("checkpoint-durable", third)
        fourth_checkpoint = store.checkpoint_record("checkpoint-durable", fourth)
        assert third_checkpoint is not None and third_checkpoint["valid"] is True
        assert fourth_checkpoint is not None and fourth_checkpoint["valid"] is True
        fourth_blob = bytes(fourth_checkpoint["state_blob"])

        # A corrupt newest blob must fall back to the middle checkpoint and
        # replay only the accepted action committed after that snapshot.
        with sqlite3.connect(path) as connection:
            connection.execute(
                "UPDATE checkpoints SET state_blob = ? WHERE run_id = ? AND sequence = ?",
                (b"corrupt-latest", "checkpoint-durable", fourth),
            )
        store.close()
        replayed.clear()
        store = SQLiteStore(path)
        middle_manager = RunManager(store)
        assert middle_manager.get_run("checkpoint-durable").export_state() == expected
        assert replayed == ["action-after-third"]

        # A damaged middle blob is ignored when the latest remains valid.
        with sqlite3.connect(path) as connection:
            connection.execute(
                "UPDATE checkpoints SET state_blob = ? WHERE run_id = ? AND sequence = ?",
                (b"corrupt-middle", "checkpoint-durable", third),
            )
            connection.execute(
                "UPDATE checkpoints SET state_blob = ? WHERE run_id = ? AND sequence = ?",
                (fourth_blob, "checkpoint-durable", fourth),
            )
        store.close()
        replayed.clear()
        store = SQLiteStore(path)
        latest_manager = RunManager(store)
        assert latest_manager.get_run("checkpoint-durable").export_state() == expected
        assert replayed == []

        # If both retained blobs are corrupt, recover from the complete timeline.
        with sqlite3.connect(path) as connection:
            connection.execute(
                "UPDATE checkpoints SET state_blob = ? WHERE run_id = ? AND sequence = ?",
                (b"corrupt-latest", "checkpoint-durable", fourth),
            )
        store.close()
        replayed.clear()
        store = SQLiteStore(path)
        fallback_manager = RunManager(store)
        assert fallback_manager.get_run("checkpoint-durable").export_state() == expected
        assert replayed == [
            "action", "cancel", "duplicate-order-action", "action-after-third",
        ]

        store.close()
        child = r"""
import os
import sys

import marketworld.participants.service as service
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint_reservation_lab import (
    decode_compact_reservation_checkpoint,
    encode_compact_reservation_checkpoint,
)
from marketworld.storage.sqlite import SQLiteStore

codec = "lab-reservation-history-v1"
service.SUPPORTED_CHECKPOINT_COMPRESSIONS |= {codec}
service.checkpoint_compression = lambda: codec
service.encode_checkpoint = lambda state, _codec: encode_compact_reservation_checkpoint(
    state, externalize_seen_order_ids=True,
)
original_decode = service.decode_checkpoint
service.decode_checkpoint = lambda blob, compression=None: (
    decode_compact_reservation_checkpoint(blob)
    if compression == codec else original_decode(blob, compression)
)
store = SQLiteStore(sys.argv[1])
RunManager(store).checkpoint_run("checkpoint-durable")
os._exit(93)
"""
        crashed = subprocess.run(
            [sys.executable, "-c", child, str(path)],
            capture_output=True,
            check=False,
        )
        assert crashed.returncode == 93, crashed.stderr.decode(errors="replace")
        store = SQLiteStore(path)
        crashed_checkpoint = store.latest_checkpoint("checkpoint-durable")
        assert crashed_checkpoint is not None and crashed_checkpoint["valid"] is True
        assert crashed_checkpoint["compression"] == lab_codec
        store.close()
        replayed.clear()
        store = SQLiteStore(path)
        crash_recovery_manager = RunManager(store)
        assert (
            crash_recovery_manager.get_run("checkpoint-durable").export_state()
            == expected
        )
        assert replayed == []
    if codec_mode == "dictionary":
        # The normal policy retains two blobs. A third dictionary checkpoint
        # prunes its full base, so restart must fall back to the full timeline.
        service.checkpoint_compression = lambda: lab_codec
        replayed.clear()
        third = recovered_manager.checkpoint_run("checkpoint-durable")
        third_marker = store.timeline_record("checkpoint-durable", third)
        assert third_marker is not None
        assert third_marker["payload"]["compression"] == lab_codec
        assert store.checkpoint_record("checkpoint-durable", first) is None
        store.close()
        store = SQLiteStore(path)
        replayed.clear()
        assert RunManager(store).get_run("checkpoint-durable").export_state() == expected
        assert replayed == ["action", "cancel"]

        # Rebuild a full checkpoint after the dictionary base was rotated out.
        # A new dictionary checkpoint can then use this retained base safely.
        service.checkpoint_compression = lambda: base_codec
        store.close()
        store = SQLiteStore(path)
        replayed.clear()
        rebuilt_manager = RunManager(store)
        rebuilt_base = rebuilt_manager.checkpoint_run("checkpoint-durable")
        rebuilt_marker = store.timeline_record("checkpoint-durable", rebuilt_base)
        assert rebuilt_marker is not None
        assert rebuilt_marker["payload"]["compression"] == base_codec
        store.close()

        store = SQLiteStore(path)
        replayed.clear()
        rebuilt_manager = RunManager(store)
        assert rebuilt_manager.get_run("checkpoint-durable").export_state() == expected
        assert replayed == []

        service.checkpoint_compression = lambda: lab_codec
        dictionary_after_rebuild = rebuilt_manager.checkpoint_run("checkpoint-durable")
        dictionary_marker = store.timeline_record(
            "checkpoint-durable", dictionary_after_rebuild
        )
        assert dictionary_marker is not None
        assert dictionary_marker["payload"]["compression"] == lab_codec
        assert store.checkpoint_record("checkpoint-durable", rebuilt_base) is not None
        store.close()

        # A retained, re-created base permits dictionary restore without replay.
        store = SQLiteStore(path)
        replayed.clear()
        assert RunManager(store).get_run("checkpoint-durable").export_state() == expected
        assert replayed == []
        store.close()

        # Damage the newest dictionary blob; the valid rebuilt base remains a
        # safe fallback and reconstructs exactly the same state.
        with sqlite3.connect(path) as db:
            db.execute(
                "UPDATE checkpoints SET state_blob = ? WHERE run_id = ? AND sequence = ?",
                (b"corrupt-newest-dictionary", "checkpoint-durable", dictionary_after_rebuild),
            )
        store = SQLiteStore(path)
        replayed.clear()
        assert RunManager(store).get_run("checkpoint-durable").export_state() == expected
        assert replayed == []
    store.close()


@pytest.mark.parametrize("lab_codec", [False, True])
def test_checkpoint_insert_failure_rolls_back_marker(
    tmp_path: Path, monkeypatch, lab_codec: bool
) -> None:
    if lab_codec:
        pytest.importorskip("zstandard")
        import marketworld.participants.service as service
        from marketworld.runs.checkpoint_index_lab import encode_compact_checkpoint

        monkeypatch.setattr(service, "checkpoint_compression", lambda: "lab-live-index-v1")
        monkeypatch.setattr(
            service, "encode_checkpoint", lambda state, _: encode_compact_checkpoint(state)
        )
    path = tmp_path / "checkpoint-rollback.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    head = store.timeline_head_sequence("checkpoint-durable")
    with store.transaction() as db:
        db.execute(
            "CREATE TRIGGER reject_checkpoint BEFORE INSERT ON checkpoints "
            "BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
        )
    with pytest.raises(StorageError):
        manager.checkpoint_run("checkpoint-durable")
    assert store.timeline_head_sequence("checkpoint-durable") == head
    assert store.recent_checkpoint_sequences("checkpoint-durable") == ()
    assert store.verify_hash_chain("checkpoint-durable")
    store.close()


def test_checkpoint_process_exit_before_insert_rolls_back(tmp_path: Path) -> None:
    pytest.importorskip("zstandard")
    path = tmp_path / "checkpoint-exit.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    head = store.timeline_head_sequence("checkpoint-durable")
    store.close()
    script = """
import os, sys
import marketworld.participants.service as service
from marketworld.runs.checkpoint_index_lab import encode_compact_checkpoint
from marketworld.storage.sqlite import SQLiteStore
service.checkpoint_compression = lambda: 'lab-live-index-v1'
service.encode_checkpoint = lambda state, codec: encode_compact_checkpoint(state)
store = SQLiteStore(sys.argv[1])
manager = service.RunManager(store)
store._connection.create_function('terminate_checkpoint', 0, lambda: os._exit(73))
store._connection.execute('CREATE TEMP TRIGGER terminate_checkpoint_insert BEFORE INSERT ON '
                          'checkpoints BEGIN SELECT terminate_checkpoint(); END')
manager.checkpoint_run('checkpoint-durable')
"""
    child = subprocess.run([sys.executable, "-c", script, str(path)], check=False, timeout=30)
    assert child.returncode == 73
    store = SQLiteStore(path)
    try:
        assert store.timeline_head_sequence("checkpoint-durable") == head
        assert store.recent_checkpoint_sequences("checkpoint-durable") == ()
        assert store.verify_hash_chain("checkpoint-durable")
        assert RunManager(store).get_run("checkpoint-durable").config.run_id == "checkpoint-durable"
    finally:
        store.close()


def test_compact_checkpoint_process_exit_after_commit(tmp_path: Path, monkeypatch) -> None:
    pytest.importorskip("zstandard")
    import marketworld.participants.service as service
    from marketworld.runs.checkpoint_index_lab import decode_compact_checkpoint

    path = tmp_path / "checkpoint-committed-exit.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    before = store.timeline_head_sequence("checkpoint-durable")
    store.close()
    script = """
import os, sys
import marketworld.participants.service as service
from marketworld.runs.checkpoint_index_lab import encode_compact_checkpoint
from marketworld.storage.sqlite import SQLiteStore
service.checkpoint_compression = lambda: 'lab-live-index-v1'
service.encode_checkpoint = lambda state, codec: encode_compact_checkpoint(state)
store = SQLiteStore(sys.argv[1])
manager = service.RunManager(store)
manager.checkpoint_run('checkpoint-durable')
os._exit(74)
"""
    child = subprocess.run([sys.executable, "-c", script, str(path)], check=False, timeout=30)
    assert child.returncode == 74
    original_decode = service.decode_checkpoint
    monkeypatch.setattr(service, "SUPPORTED_CHECKPOINT_COMPRESSIONS",
                        service.SUPPORTED_CHECKPOINT_COMPRESSIONS | {"lab-live-index-v1"})
    monkeypatch.setattr(service, "decode_checkpoint", lambda blob, codec=None: (
        decode_compact_checkpoint(blob) if codec == "lab-live-index-v1"
        else original_decode(blob, codec)
    ))
    store = SQLiteStore(path)
    try:
        assert store.timeline_head_sequence("checkpoint-durable") == before + 1
        assert store.latest_checkpoint("checkpoint-durable")["valid"] is True
        assert store.verify_hash_chain("checkpoint-durable")
        assert RunManager(store).get_run("checkpoint-durable").config.run_id == "checkpoint-durable"
    finally:
        store.close()


def test_corrupt_checkpoint_falls_back_to_verified_full_replay(tmp_path: Path) -> None:
    path = tmp_path / "checkpoint-corrupt.sqlite3"
    _, expected = prepare_checkpointed_run(path)
    connection = sqlite3.connect(path)
    connection.execute(
        "UPDATE checkpoints SET state_blob = ? WHERE run_id = ?",
        (b"corrupt-checkpoint", "checkpoint-durable"),
    )
    connection.commit()
    connection.close()

    store = SQLiteStore(path)
    try:
        checkpoint = store.latest_checkpoint("checkpoint-durable")
        assert checkpoint is not None and checkpoint["valid"] is False
        manager = RunManager(store)
        run = manager.get_run("checkpoint-durable")
        assert run.snapshot("ACME") == expected["snapshot"]
        assert run.account("buyer") == expected["buyer"]
        assert run.account("seller") == expected["seller"]
        assert run.current_tick == expected["tick"]
        assert run.status is RunStatus.RUNNING
        assert store.verify_hash_chain("checkpoint-durable")
    finally:
        store.close()


def test_checkpoint_before_registration_can_replay_later_participants(tmp_path: Path) -> None:
    path = tmp_path / "checkpoint-before-registration.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    checkpoint_sequence = manager.checkpoint_run("checkpoint-durable")
    token = manager.register_participant(
        "checkpoint-durable", "late-buyer", cash_minor=5_000
    )
    manager.start_run("checkpoint-durable")
    store.close()

    reopened = SQLiteStore(path)
    try:
        recovered = RunManager(reopened)
        run = recovered.get_run("checkpoint-durable")
        assert checkpoint_sequence == 2
        assert run.status is RunStatus.RUNNING
        assert run.account("late-buyer").cash_minor == 5_000
        principal = recovered.authenticate("checkpoint-durable", token)
        assert recovered.observation(principal).current_tick == 0
    finally:
        reopened.close()

def test_checkpoint_retention_prunes_old_blobs_and_recovers_from_previous_valid_snapshot(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "checkpoint-retention.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(make_config())
    buyer_token = manager.register_participant(
        "checkpoint-durable", "buyer", cash_minor=10_000
    )
    seller_token = manager.register_participant(
        "checkpoint-durable", "seller", positions={"ACME": 10}
    )
    buyer = manager.authenticate("checkpoint-durable", buyer_token)
    seller = manager.authenticate("checkpoint-durable", seller_token)
    manager.start_run("checkpoint-durable")

    checkpoint_sequences: list[int] = []
    for index in range(4):
        manager.submit_order(
            seller, f"ask-action-{index}", f"ask-{index}",
            "ACME", Side.SELL, 100, 1,
        )
        manager.submit_order(
            buyer, f"bid-action-{index}", f"bid-{index}",
            "ACME", Side.BUY, 100, 1,
        )
        if index < 3:
            checkpoint_sequences.append(manager.checkpoint_run("checkpoint-durable"))

    expected_state = manager.get_run("checkpoint-durable").export_state()
    retained = store.recent_checkpoints("checkpoint-durable")
    assert [item["sequence"] for item in retained] == checkpoint_sequences[1:][::-1]
    assert sum(
        event["event_type"] == "checkpoint_created"
        for event in store.timeline("checkpoint-durable")
    ) == 3
    assert store.verify_hash_chain("checkpoint-durable")
    store.close()

    # Corrupt the newest retained blob. Its timeline marker remains intact,
    # allowing recovery to select the previous valid snapshot and replay the
    # intervening actions plus the later checkpoint marker.
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE checkpoints SET state_blob = ? WHERE run_id = ? AND sequence = ?",
            (b"corrupt-newest-checkpoint", "checkpoint-durable", checkpoint_sequences[2]),
        )

    replayed_actions: list[str] = []
    original = RunManager._execute_action

    def track(self, run, principal, action_id, payload):
        replayed_actions.append(action_id)
        return original(self, run, principal, action_id, payload)

    monkeypatch.setattr(RunManager, "_execute_action", track)
    reopened = SQLiteStore(path)
    try:
        retained_after_corruption = reopened.recent_checkpoints("checkpoint-durable")
        assert retained_after_corruption[0]["valid"] is False
        assert retained_after_corruption[1]["valid"] is True
        recovered = RunManager(reopened).get_run("checkpoint-durable")
        assert replayed_actions == [
            "ask-action-2", "bid-action-2", "ask-action-3", "bid-action-3"
        ]
        assert recovered.export_state() == expected_state
        assert reopened.verify_hash_chain("checkpoint-durable")
    finally:
        reopened.close()


def test_externalized_journal_recovery_reconstructs_multinstrument_fee_settlements(
    tmp_path: Path,
) -> None:
    path = tmp_path / "checkpoint-multi-instrument.sqlite3"
    config = ExperimentConfig(
        run_id="checkpoint-multi",
        seed=713,
        instruments=(
            InstrumentSpec(
                instrument_id="ACME",
                name="Acme",
                lot_size=1,
                min_price_ticks=1,
                max_price_ticks=10_000,
                initial_price_ticks=100,
            ),
            InstrumentSpec(
                instrument_id="BETA",
                name="Beta",
                lot_size=1,
                min_price_ticks=1,
                max_price_ticks=10_000,
                initial_price_ticks=50,
            ),
        ),
        duration_ticks=20,
        fee_bps=137,
    )
    store = SQLiteStore(path)
    manager = RunManager(store)
    manager.create_run(config)
    buyer_token = manager.register_participant(
        config.run_id, "buyer", cash_minor=100_000
    )
    seller_a_token = manager.register_participant(
        config.run_id, "seller-a", positions={"ACME": 3}
    )
    seller_b_token = manager.register_participant(
        config.run_id, "seller-b", positions={"BETA": 3}
    )
    manager.start_run(config.run_id)
    buyer = manager.authenticate(config.run_id, buyer_token)
    seller_a = manager.authenticate(config.run_id, seller_a_token)
    seller_b = manager.authenticate(config.run_id, seller_b_token)

    manager.submit_order(
        seller_a, "ask-acme-1", "ask-acme-1", "ACME", Side.SELL, 100, 2
    )
    manager.submit_order(
        buyer, "bid-acme-1", "bid-acme-1", "ACME", Side.BUY, 100, 2
    )
    manager.submit_order(
        seller_b, "ask-beta-1", "ask-beta-1", "BETA", Side.SELL, 50, 1
    )
    manager.submit_order(
        buyer, "bid-beta-1", "bid-beta-1", "BETA", Side.BUY, 50, 1
    )
    manager.submit_order(
        seller_a, "ask-acme-resting", "ask-acme-resting",
        "ACME", Side.SELL, 110, 1,
    )
    manager.checkpoint_run(config.run_id)
    manager.cancel_order(seller_a, "cancel-after-multi-checkpoint", "ask-acme-resting")
    expected_run = manager.get_run(config.run_id)
    expected = expected_run.export_state()
    expected_journal = expected_run._market.journal
    store.close()

    reopened = SQLiteStore(path)
    try:
        recovered = RunManager(reopened).get_run(config.run_id)
        assert recovered.export_state() == expected
        assert recovered._market.journal == expected_journal
        assert recovered._market._exchange._ledger.fee_revenue_minor > 0
    finally:
        reopened.close()


def test_tampered_normalized_trade_invalidates_externalized_checkpoint_evidence(
    tmp_path: Path,
) -> None:
    path = tmp_path / "checkpoint-tampered-trade.sqlite3"
    prepare_checkpointed_run(path)
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            UPDATE action_trades
            SET price_ticks = price_ticks + 1
            WHERE run_id = ? AND sequence = (
                SELECT MIN(sequence) FROM action_trades WHERE run_id = ?
            )
            """,
            ("checkpoint-durable", "checkpoint-durable"),
        )

    reopened = SQLiteStore(path)
    try:
        with pytest.raises(StorageError, match="timeline hash chain is invalid"):
            RunManager(reopened)
    finally:
        reopened.close()


@pytest.mark.parametrize("compact", [False, True])
def test_native_reservation_history_checkpoint_layout_survives_restart_and_keeps_idempotency(
    tmp_path: Path, compact: bool,
) -> None:
    pytest.importorskip("zstandard")
    from marketworld.runs.checkpoint import (
        RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    )

    path = tmp_path / "native-reservation-history.sqlite3"
    store = SQLiteStore(path)
    manager = RunManager(
        store,
        checkpoint_layout=RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    )
    manager.create_run(make_config())
    token = manager.register_participant(
        "checkpoint-durable", "seller", positions={"ACME": 3},
    )
    manager.start_run("checkpoint-durable")
    seller = manager.authenticate("checkpoint-durable", token)
    submitted = manager.submit_order(
        seller, "native-submit", "historical-order", "ACME", Side.SELL, 100, 1,
    )
    assert submitted.accepted is True
    cancelled = manager.cancel_order(
        seller, "native-cancel", "historical-order",
    )
    assert cancelled.accepted is True

    assert manager.submit_order(
        seller, "live-submit", "live-order", "ACME", Side.SELL, 101, 1,
    ).accepted
    expected = manager.get_run("checkpoint-durable").export_state()
    checkpoint_sequence = manager.checkpoint_run("checkpoint-durable")
    checkpoint = store.checkpoint_record("checkpoint-durable", checkpoint_sequence)
    assert checkpoint is not None and checkpoint["valid"] is True
    assert checkpoint["compression"] == RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
    envelope = decode_checkpoint(checkpoint["state_blob"])
    run_state = envelope["run_state"]
    assert isinstance(run_state, dict)
    market = run_state["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    assert exchange["seen_order_ids_externalized"] is True
    store.close()

    # The reader is format-driven: a default-configured manager can recover a
    # lab checkpoint. Its next checkpoint deliberately returns to the default
    # writer layout, without rewriting or migrating the historical blob.
    reopened = SQLiteStore(path)
    try:
        from marketworld.market.exchange import use_compact_backends

        use_compact_backends(compact)
        try:
            recovered = RunManager(reopened)
        finally:
            use_compact_backends(False)
        run = recovered.get_run("checkpoint-durable")
        assert run.export_state() == expected
        assert run._market._exchange._sorted_seen_ids() == ["historical-order", "live-order"]
        seller = recovered.authenticate("checkpoint-durable", token)
        assert "historical-order" in (
            recovered.get_run("checkpoint-durable")._market._exchange._seen_order_ids
        )
        duplicate = recovered.submit_order(
            seller, "native-duplicate", "historical-order", "ACME",
            Side.SELL, 100, 1,
        )
        assert duplicate.accepted is False
        assert recovered.submit_order(
            seller, "native-duplicate", "historical-order", "ACME",
            Side.SELL, 100, 1,
        ) == duplicate

        default_sequence = recovered.checkpoint_run("checkpoint-durable")
        default_checkpoint = reopened.checkpoint_record(
            "checkpoint-durable", default_sequence,
        )
        assert default_checkpoint is not None and default_checkpoint["valid"] is True
        assert default_checkpoint["compression"] != RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
    finally:
        reopened.close()

