"""Local control backend recovery and idempotency contracts."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from pathlib import Path

import pytest

from marketworld.api.local_run_backend import LocalRunBackend, LocalRunConflict
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest


def _manifest(run_id: str = "local-preview") -> InitManifest:
    return InitManifest.model_validate({
        "run_id": run_id,
        "seed": 17,
        "duration_ticks": 4,
        "equity_sample_interval_ticks": 1,
        "instruments": [
            {"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100},
        ],
        "participants": [
            {"participant_id": "agent-a", "cash_minor": 10_000},
            {"participant_id": "agent-b", "cash_minor": 10_000},
        ],
    })


def _tokens() -> dict[str, str]:
    return {"agent-a": secrets.token_urlsafe(32), "agent-b": secrets.token_urlsafe(32)}


def test_empty_backend_reports_not_created(tmp_path: Path) -> None:
    backend = LocalRunBackend(tmp_path / "run.db")
    backend.start()
    try:
        assert backend.gateway is None
        assert backend.status() == {
            "run_id": None,
            "status": "not_created",
            "current_tick": None,
            "duration_ticks": None,
            "market_revision": None,
        }
        assert backend.results() == {
            "run_id": None,
            "status": "not_created",
            "participants": [],
        }
    finally:
        backend.close()


@pytest.mark.parametrize("engine", ["v10", "v14-lab"])
def test_create_and_same_request_retry_survive_backend_restart(tmp_path: Path, engine) -> None:
    output = tmp_path / "run.db"
    manifest = _manifest()
    tokens = _tokens()
    backend = LocalRunBackend(output, engine=engine)
    backend.start()
    first = backend.create_run(manifest, tokens, manifest.run_id)
    assert first == {
        "run_id": manifest.run_id,
        "status": "running",
        "participant_tokens": tokens,
    }
    assert backend.gateway is not None
    assert backend.status()["current_tick"] == 0
    backend.close()

    restarted = LocalRunBackend(output)
    restarted.start()
    try:
        retried = restarted.create_run(manifest, tokens, manifest.run_id)
        assert retried == first
        assert restarted.status()["status"] == "running"
    finally:
        restarted.close()


def test_plaintext_participant_tokens_are_not_persisted(tmp_path: Path) -> None:
    output = tmp_path / "run.db"
    tokens = _tokens()
    backend = LocalRunBackend(output)
    backend.start()
    try:
        backend.create_run(_manifest(), tokens, "local-preview")
    finally:
        backend.close()

    database = output.read_bytes()
    for token in tokens.values():
        assert token.encode("ascii") not in database
    with sqlite3.connect(output) as db:
        stored = dict(db.execute(
            "SELECT participant_id, token_hash FROM participants ORDER BY participant_id"
        ))
        assert stored == {
            participant_id: hashlib.sha256(token.encode("ascii")).digest()
            for participant_id, token in tokens.items()
        }
        key_digest, request_digest = db.execute(
            "SELECT idempotency_key_digest, request_digest "
            "FROM marketworld_local_control_request WHERE schema_version = 1"
        ).fetchone()
        assert len(key_digest) == len(request_digest) == 32
        assert all(token.encode("ascii") not in key_digest + request_digest
                   for token in tokens.values())


def test_different_request_cannot_reuse_existing_run(tmp_path: Path) -> None:
    output = tmp_path / "run.db"
    manifest = _manifest()
    tokens = _tokens()
    backend = LocalRunBackend(output)
    backend.start()
    backend.create_run(manifest, tokens, manifest.run_id)
    try:
        changed_tokens = dict(tokens)
        changed_tokens["agent-a"] = secrets.token_urlsafe(32)
        with pytest.raises(LocalRunConflict):
            backend.create_run(manifest, changed_tokens, manifest.run_id)

        changed_manifest = _manifest(run_id="different-run")
        with pytest.raises(LocalRunConflict):
            backend.create_run(changed_manifest, _tokens(), changed_manifest.run_id)
    finally:
        backend.close()


def test_second_creator_revalidates_matching_published_request(tmp_path: Path) -> None:
    output = tmp_path / "run.db"
    manifest = _manifest()
    tokens = _tokens()
    first = LocalRunBackend(output)
    second = LocalRunBackend(output)
    first.start()
    second.start()
    try:
        first_response = first.create_run(manifest, tokens, manifest.run_id)
        second_response = second.create_run(manifest, tokens, manifest.run_id)
        assert second_response == first_response
        # The second creator verifies the database read-only while the first
        # process owns its single-writer gateway; it must not acquire another.
        assert second.gateway is None
        assert second.status()["run_id"] == manifest.run_id
        changed_tokens = dict(tokens)
        changed_tokens["agent-a"] = secrets.token_urlsafe(32)
        with pytest.raises(LocalRunConflict):
            second.create_run(manifest, changed_tokens, manifest.run_id)
    finally:
        second.close()
        first.close()


def test_existing_non_control_v10_is_not_adopted(tmp_path: Path) -> None:
    from marketworld.storage.v10_init import initialize_v10

    output = tmp_path / "ordinary.db"
    initialize_v10(output, _manifest())
    backend = LocalRunBackend(output)
    with pytest.raises(StorageError, match="lacks local control request metadata"):
        backend.start()
    assert backend.gateway is None
    backend.close()


def test_failed_independent_recovery_does_not_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_recovery(path: Path) -> dict[str, object]:
        raise ValueError("injected recovery failure")

    monkeypatch.setattr("marketworld.storage.v10_init.recover_hybrid", fail_recovery)
    output = tmp_path / "unpublished.db"
    backend = LocalRunBackend(output)
    backend.start()
    try:
        with pytest.raises(ValueError, match="injected recovery failure"):
            backend.create_run(_manifest(), _tokens(), "local-preview")
    finally:
        backend.close()
    assert not output.exists()
    assert not [path for path in tmp_path.iterdir() if path.name.startswith(".mw-init-")]


def test_advance_completes_run_and_results_are_whitelisted(tmp_path: Path) -> None:
    backend = LocalRunBackend(tmp_path / "run.db")
    backend.start()
    try:
        manifest = _manifest()
        backend.create_run(manifest, _tokens(), manifest.run_id)
        advanced = backend.advance(until_tick=manifest.duration_ticks, max_events=32)
        assert advanced["status"] == "completed"
        assert set(advanced) == {
            "run_id", "status", "current_tick", "duration_ticks", "market_revision",
        }
        results = backend.results()
        assert results["status"] == "completed"
        participants = results["participants"]
        assert isinstance(participants, list) and len(participants) == 2
        assert all(set(participant) == {"participant_id", "metrics"}
                   for participant in participants)
        assert all("token" not in key.lower() for participant in participants
                   for key in participant)
    finally:
        backend.close()
