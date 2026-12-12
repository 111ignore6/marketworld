"""Explicit V10 CLI lifecycle and no implicit V8 mutation."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from test_group_commit import RUN, candidate

from marketworld.cli import main
from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import SQLiteStore


def test_v10_operator_lifecycle(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path, buyer, seller = candidate(tmp_path)
    source = tmp_path / "initial.sqlite3"
    initial = recover_hybrid(path)
    head = str(initial["runs"][RUN]["head_sequence"])
    rebuilt = tmp_path / "rebuilt.db"
    main(["build", "--source", str(source), "--output", str(rebuilt),
          "--run-id", RUN, "--through-sequence", head])
    assert json.loads(capsys.readouterr().out)["recovery"] == initial
    with pytest.raises(SystemExit):
        main(["build", "--source", str(source), "--output", str(rebuilt),
              "--run-id", RUN, "--through-sequence", head])
    capsys.readouterr()
    with open_group_writer(path, RUN) as writer:
        writer.commit((
            Submit(seller, "ask", "ask", "ACME", Side.SELL, 100, 1),
            Submit(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1),
        ))
    main(["inspect", "--database", str(path)])
    info = json.loads(capsys.readouterr().out)
    assert info["hot_events"] >= 2 and info["evidence_verified"] is False
    main(["checkpoint", "--database", str(path)])
    checkpoint = json.loads(capsys.readouterr().out)["checkpoint_sequence"]
    main(["seal", "--database", str(path), "--through-sequence", str(checkpoint)])
    assert json.loads(capsys.readouterr().out)["verified"]
    main(["verify", "--database", str(path)])
    assert json.loads(capsys.readouterr().out)["recovery"] == recover_hybrid(path)
    restored = tmp_path / "restored.db"
    main(["export-v8", "--database", str(path), "--output", str(restored)])
    assert json.loads(capsys.readouterr().out)["verified"]
    store = SQLiteStore(restored)
    try:
        assert store.verify_hash_chain(RUN)
        assert store.timeline_head_sequence(RUN) == checkpoint
    finally:
        store.close()
    assert source.exists() and path.exists()


@pytest.mark.parametrize("compact", [False, True])
def test_v10_refuses_other_formats(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], compact: bool,
) -> None:
    path, _, _ = candidate(tmp_path, compact=compact)
    target = tmp_path / "initial.sqlite3" if compact else path
    with closing(sqlite3.connect(target)) as db:
        before = db.execute("PRAGMA user_version").fetchone()[0]
    for command in ("inspect", "verify", "checkpoint"):
        with pytest.raises(SystemExit) as failure:
            main([command, "--database", str(target)])
        assert failure.value.code == 2
        assert "requires V10" in capsys.readouterr().err
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == before


def test_v10_schema_fence(tmp_path: Path) -> None:
    path, _, _ = candidate(tmp_path, compact=False)
    before = recover_hybrid(path)
    from marketworld.storage.sqlite import StorageError

    with pytest.raises(StorageError, match="schema version"):
        with open_group_writer(path, RUN, required_version=10):
            pytest.fail("V9 must not enter V10 writer")
    assert recover_hybrid(path) == before


def test_offline_workspace_roundtrip_and_corruption(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    from shutil import copyfile

    path, _, _ = candidate(tmp_path)
    source = tmp_path / "source"
    source.mkdir()
    copyfile(path, source / "market.sqlite3")
    (source / "agents").mkdir()
    (source / "agents/a.jsonl").write_bytes(b"test")
    (source / "empty").mkdir()
    archive, restored = tmp_path / "backup", tmp_path / "restored"
    main(["backup", "--source", str(source), "--output", str(archive)])
    backup = json.loads(capsys.readouterr().out)
    args = ["restore", "--source", str(archive), "--output", str(restored)]
    with pytest.raises(SystemExit):
        main([*args, "--index-sha256", "wrong"])
    assert not restored.exists()
    capsys.readouterr()
    main([*args, "--index-sha256", backup["index_sha256"]])
    assert json.loads(capsys.readouterr().out)["recovery"] == recover_hybrid(path)
    assert (restored / "agents/a.jsonl").read_bytes() == b"test"
    assert (restored / "empty").is_dir()
    with pytest.raises(SystemExit):
        main(args)
    assert (restored / "market.sqlite3").read_bytes() == path.read_bytes()
    (archive / "world/agents/a.jsonl").write_bytes(b"changed")
    with pytest.raises(SystemExit):
        main(["restore", "--source", str(archive), "--output", str(tmp_path / "bad")])
    assert not (tmp_path / "bad").exists()


def test_backup_rejects_unsafe_or_inconsistent_input(tmp_path: Path) -> None:
    from marketworld.storage.workspace_copy import copy_workspace

    source, output = tmp_path / "source", tmp_path / "archive"
    source.mkdir()
    (source / "market.sqlite3").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="outside"):
        copy_workspace(source, source / "copy", restore=False)
    (source / "market.sqlite3-wal").write_bytes(b"pending")
    with pytest.raises(ValueError, match="writers"):
        copy_workspace(source, output, restore=False)
    assert not output.exists()
    (source / "market.sqlite3-wal").unlink()
    with pytest.raises(SystemExit):
        main(["backup", "--source", str(source), "--output", str(output)])
    assert not output.exists()
    assert not list(tmp_path.glob(".mw-copy-*"))
