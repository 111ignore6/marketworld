"""Actual terminal matching, exact candidate and crash/failure safety."""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from marketworld.market.models import Side
from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION as LAYOUT
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.sealed_range import SealError
from marketworld.storage.terminal_compaction import compact_completed_hybrid
from marketworld.storage.terminal_copy_seal_experiment import (
    _verify_compact_source_or_target,
    build_terminal_copy_candidate,
)
from marketworld.storage.v10_init import InitManifest, initialize_v10


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@pytest.fixture
def terminal(tmp_path: Path) -> Path:
    path = tmp_path / "source.sqlite3"
    manifest = InitManifest.model_validate({
        "run_id": "terminal", "seed": 42, "duration_ticks": 6,
        "equity_sample_interval_ticks": 1, "fee_bps": 5,
        "instruments": [{"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100}],
        "participants": [{"participant_id": "buyer", "cash_minor": 1_000_000},
                         {"participant_id": "seller", "positions": {"ACME": 10}}],
    })
    init = initialize_v10(path, manifest, engine="v14-lab", codec="zstd-9",
                          checkpoint_layout=LAYOUT)
    with open_hybrid_manager(path, checkpoint_layout=LAYOUT,
                             checkpoint_interval_events=None) as manager:
        tokens = init["participant_tokens"]
        buyer = manager.authenticate("terminal", tokens["buyer"])
        seller = manager.authenticate("terminal", tokens["seller"])
        for tick in range(1, 6):
            manager.advance_run("terminal", tick)
            manager.submit_order(seller, f"sa{tick}", f"s{tick}", "ACME", Side.SELL, 100, 1)
            manager.submit_order(buyer, f"ba{tick}", f"b{tick}", "ACME", Side.BUY, 100, 1)
            manager.checkpoint_run("terminal")
        manager.advance_run("terminal", 6)
        manager.checkpoint_run("terminal")
    return path


def _proof(path: Path) -> tuple[int, bytes, str, str, int]:
    with closing(_HybridReadStore(path)) as store:
        return _verify_compact_source_or_target(store, "terminal")


def test_exact_all_metadata_blocks_locator_receipts_and_original(
    terminal: Path, tmp_path: Path,
) -> None:
    before = _digest(terminal)
    original = _proof(terminal)
    reference = tmp_path / "reference.sqlite3"
    candidate = tmp_path / "candidate.sqlite3"
    shutil.copyfile(terminal, reference)
    assert seal_hybrid_hot(
        reference, "terminal", through_sequence=original[0], block_rows=3, codec="zstd-9",
        omit_chain_hashes=True, compact_hex_identifiers=True, reference_trade_order_ids=True,
    )["verified"]
    assert compact_completed_hybrid(
        reference, "terminal", expected_head=original[0],
    ).fully_reclaimed
    result = build_terminal_copy_candidate(terminal, candidate, "terminal", block_rows=3)
    assert result["verified"] is True
    assert result["verified_locator_identities"] == 10
    assert result["verified_sealed_fill_count"] == 5
    assert _digest(terminal) == before
    assert _proof(reference) == _proof(candidate) == original
    with closing(sqlite3.connect(reference)) as a, closing(sqlite3.connect(candidate)) as b:
        for table in ("runs", "participants", "checkpoints", "archived_runs",
                      "sealed_prefix", "sealed_blocks", "sealed_locator_kway_config",
                      "sealed_locator_kway_segments", "timeline", "action_trades"):
            assert a.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall() == (
                b.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()
            )
        assert b.execute("PRAGMA freelist_count").fetchone() == (0,)
    with closing(_HybridReadStore(candidate)) as copied, closing(_HybridReadStore(terminal)) as old:
        assert list(copied.iter_timeline("terminal", include_trades=True)) == list(
            old.iter_timeline("terminal", include_trades=True)
        )


def test_failure_during_private_build_never_publishes_and_cleans_up(
    terminal: Path, tmp_path: Path,
) -> None:
    before = _digest(terminal)
    target = tmp_path / "candidate.sqlite3"
    calls = 0

    def stop() -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected block-time abort")

    with pytest.raises(RuntimeError, match="injected block-time abort"):
        build_terminal_copy_candidate(terminal, target, "terminal", block_rows=3, check_budget=stop)
    assert _digest(terminal) == before
    assert not target.exists()
    assert not list(tmp_path.glob(".mw-terminal-copy-*"))


def test_process_death_during_new_database_transaction_retains_original(
    terminal: Path, tmp_path: Path,
) -> None:
    before = _digest(terminal)
    expected = _proof(terminal)
    target = tmp_path / "candidate.sqlite3"
    script = """
import os, sys
from pathlib import Path
from marketworld.storage.terminal_copy_seal_experiment import build_terminal_copy_candidate
calls=0
def die():
    global calls
    calls+=1
    if calls==2:
        os._exit(77)
build_terminal_copy_candidate(Path(sys.argv[1]),Path(sys.argv[2]),'terminal',
                              block_rows=3,check_budget=die)
"""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        (str(Path(__file__).resolve().parents[1] / "src"), env.get("PYTHONPATH", ""))
    )
    process = subprocess.run([sys.executable, "-c", script, str(terminal), str(target)],
                             env=env, timeout=30, check=False)
    assert process.returncode == 77
    assert _digest(terminal) == before
    assert not target.exists()
    assert _proof(terminal) == expected
    # Kernel releases operator ownership; discard unpublished private staging
    # explicitly, then run a new independent candidate build.
    for directory in tmp_path.glob(".mw-terminal-copy-*"):
        shutil.rmtree(directory)
    assert build_terminal_copy_candidate(terminal, target, "terminal")["verified"] is True


@pytest.mark.parametrize("corrupt", ["block", "missing_block", "hot", "schema", "head"])
def test_invalid_source_refused_without_output(
    terminal: Path, tmp_path: Path, corrupt: str,
) -> None:
    with sqlite3.connect(terminal) as db:
        if corrupt == "block":
            db.execute("UPDATE sealed_blocks SET digest=zeroblob(32)")
        elif corrupt == "missing_block":
            db.execute("DELETE FROM sealed_blocks")
        elif corrupt == "hot":
            db.execute(
                "UPDATE timeline SET event_hash=zeroblob(32) WHERE sequence="
                "(SELECT MAX(sequence) FROM timeline)"
            )
        elif corrupt == "schema":
            db.execute("CREATE TABLE extra_metadata (value TEXT)")
        else:
            db.execute("UPDATE runs SET head_sequence=head_sequence-1")
    before = _digest(terminal)
    target = tmp_path / "candidate.sqlite3"
    with pytest.raises((SealError, ValueError, RuntimeError)):
        build_terminal_copy_candidate(terminal, target, "terminal")
    assert not target.exists()
    assert _digest(terminal) == before


def test_no_overwrite_and_symlink_refusal(terminal: Path, tmp_path: Path) -> None:
    existing = tmp_path / "existing.sqlite3"
    existing.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        build_terminal_copy_candidate(terminal, existing, "terminal")
    assert existing.read_bytes() == b"keep"
    link = tmp_path / "link.sqlite3"
    try:
        link.symlink_to(terminal)
    except OSError:
        pytest.skip("test platform cannot create file symlink")
    with pytest.raises(SealError, match="non-symlink"):
        build_terminal_copy_candidate(link, tmp_path / "candidate.sqlite3", "terminal")


def test_refused_publication_after_final_recovery_leaves_authoritative_original(
    terminal: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage import terminal_copy_seal_experiment as experiment

    before = _digest(terminal)
    expected = _proof(terminal)
    candidate = tmp_path / "candidate.sqlite3"
    reached = False

    def reject_publish(staged: Path, destination: Path) -> None:
        nonlocal reached
        # At this point the staged database has already independently recovered.
        assert _proof(staged) == expected
        assert destination == candidate
        reached = True
        raise RuntimeError("injected publication refusal")

    monkeypatch.setattr(experiment, "_publish", reject_publish)
    with pytest.raises(RuntimeError, match="injected publication refusal"):
        build_terminal_copy_candidate(terminal, candidate, "terminal")
    assert reached
    assert _digest(terminal) == before
    assert _proof(terminal) == expected
    assert not candidate.exists()
    assert not list(tmp_path.glob(".mw-terminal-copy-*"))


def test_extra_candidate_audit_runs_on_verified_snapshot_and_refusal_prevents_publish(
    terminal: Path, tmp_path: Path,
) -> None:
    before = _digest(terminal)
    target = tmp_path / "candidate.sqlite3"
    stages: list[str] = []
    calls: list[str] = []

    def prepare(store: _HybridReadStore) -> None:
        assert store._connection.in_transaction
        store.arm_verified_action_counts("terminal", frozenset({"buyer", "seller"}), "buyer")
        calls.append("prepare")

    def audit(store: _HybridReadStore, manager) -> None:
        assert manager.get_run("terminal").status.value == "completed"
        counts = store.take_verified_action_counts("terminal")
        assert sum(count.submitted + count.cancelled for count in counts.values()) == 10
        assert sum(count.fills for count in counts.values()) == 5
        calls.append("audit")
        raise RuntimeError("injected independent economic audit refusal")

    with pytest.raises(RuntimeError, match="injected independent economic audit refusal"):
        build_terminal_copy_candidate(
            terminal, target, "terminal", prepare_candidate_recovery=prepare,
            audit_candidate_recovered=audit, phase_progress=stages.append,
        )
    assert calls == ["prepare", "audit"]
    assert stages[-1] == "copy_independent_replay_started"
    assert not target.exists()
    assert _digest(terminal) == before
    assert not list(tmp_path.glob(".mw-terminal-copy-*"))
