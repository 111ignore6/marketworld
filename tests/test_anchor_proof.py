"""Index and local authentication regressions for Storage Next."""

import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from marketworld.benchmarks.profile import run_profile
from marketworld.storage.anchor_proof import build_block_inclusion, verify_block_inclusion
from marketworld.storage.compact_locator import RANGE_LOCATOR_SQL, prepare_locator_range_index
from marketworld.storage.hybrid_anchored import (
    _verify_new_locators,
    extend_sealed_prefix_anchored,
)
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.incremental_anchor import create_incremental_anchor
from marketworld.storage.sealed_catalog import FIELDS
from marketworld.storage.sealed_range import RangeBlock, SealError

RUN = "profile-persisted"
KEY = b"x" * 32


def test_indexed_range_checks_exact_locator_set(tmp_path: Path) -> None:
    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN, through_sequence=28, compact=True, block_rows=4)
    prepare_locator_range_index(candidate)
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(candidate)) as dst:
        params = (RUN, 13, 24)
        plan = dst.execute("EXPLAIN QUERY PLAN " + RANGE_LOCATOR_SQL, params).fetchall()
        assert any("sealed_fingerprints_by_sequence" in row[3] and "sequence>?" in row[3]
                   for row in plan)
        assert _verify_new_locators(src, dst, *params, 10) > 0
        dst.execute("INSERT INTO sealed_action_fingerprints VALUES (?,?,?)", (RUN, b"z"*8, 16))
        with pytest.raises(SealError):
            _verify_new_locators(src, dst, *params, 10)
        dst.rollback()
        dst.execute("DELETE FROM sealed_action_fingerprints WHERE run_id=? AND sequence=16", (RUN,))
        with pytest.raises(SealError):
            _verify_new_locators(src, dst, *params, 10)


def test_block_proofs_cover_all_peaks_and_authenticate_payload(tmp_path: Path) -> None:
    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN, through_sequence=28, compact=True, block_rows=4)
    token = create_incremental_anchor(source, candidate, RUN, key=KEY)
    with closing(sqlite3.connect(candidate)) as db:
        blocks = [RangeBlock(*row) for row in db.execute(
            f"SELECT {FIELDS} FROM sealed_blocks ORDER BY first_sequence",
        )]
    assert len(blocks) == 7
    for start, stop in ((0, 4), (4, 6), (6, 7)):
        for ordinal in range(start, stop):
            block = blocks[ordinal]
            proof = build_block_inclusion(blocks[start:stop], ordinal, token, key=KEY)
            verify_block_inclusion(block, proof, token, key=KEY)
            with pytest.raises(ValueError):
                verify_block_inclusion(replace(block, timeline=b"damage"), proof, token, key=KEY)
            with pytest.raises(SealError):
                verify_block_inclusion(replace(block, run_id="other"), proof, token, key=KEY)
    with pytest.raises(SealError):
        build_block_inclusion(reversed(blocks[:4]), 2, token, key=KEY)


def test_anchored_v13_extension_verifies_32_bit_locators(tmp_path: Path) -> None:
    from marketworld.storage.hybrid_recovery import recover_hybrid
    from marketworld.storage.incremental_anchor import decode_anchor

    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(
        source, candidate, RUN, through_sequence=8, compact=True,
        segmented_locator=True, block_rows=4,
    )
    token = create_incremental_anchor(source, candidate, RUN, key=KEY)
    anchor = decode_anchor(token, KEY)
    assert anchor.version == 13

    extended = extend_sealed_prefix_anchored(
        source, candidate, RUN, through_sequence=20,
        anchor_token=token, key=KEY, block_rows=4,
    )

    next_token = extended["anchor_token"]
    assert isinstance(next_token, bytes)
    assert extended["version"] == 13
    assert extended["verified_suffix_rows"] == 12
    assert decode_anchor(next_token, KEY).through_sequence == 20
    assert recover_hybrid(candidate)["verified"] is True

def test_external_anchor_compare_and_replace(tmp_path: Path) -> None:
    from marketworld.storage.anchor_state import load_anchor, publish_anchor
    from marketworld.storage.hybrid_anchored import extend_sealed_prefix_anchored

    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    state = tmp_path / "state.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN, through_sequence=8, compact=True, block_rows=4)
    original = create_incremental_anchor(source, candidate, RUN, key=KEY)
    publish_anchor(state, original, expected=None, key=KEY)
    child = """
import os
import sys
from pathlib import Path
from marketworld.storage.anchor_state import load_anchor
from marketworld.storage.hybrid_anchored import extend_sealed_prefix_anchored
source, candidate, state = map(Path, sys.argv[1:])
key = b"x" * 32
extend_sealed_prefix_anchored(
    source, candidate, "profile-persisted", through_sequence=20,
    anchor_token=load_anchor(state, key=key), key=key, block_rows=4,
)
os._exit(17)
"""
    interrupted = subprocess.run(
        [sys.executable, "-c", child, str(source), str(candidate), str(state)],
        check=False, timeout=30,
    )
    assert interrupted.returncode == 17
    result = extend_sealed_prefix_anchored(
        source, candidate, RUN, through_sequence=20, anchor_token=original, key=KEY, block_rows=4,
    )
    replacement = result["anchor_token"]
    assert isinstance(replacement, bytes)
    assert load_anchor(state, key=KEY) == original
    with pytest.raises(SealError, match="stale expectation"):
        publish_anchor(state, replacement, expected=None, key=KEY)
    assert load_anchor(state, key=KEY) == original
    with closing(sqlite3.connect(f"file:{state.as_posix()}?mode=ro", uri=True)) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT token FROM anchor_state").fetchone()
        # A rollback-journal reader pins the old token and blocks publication at commit.
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            publish_anchor(state, replacement, expected=original, key=KEY)
        assert reader.execute("SELECT token FROM anchor_state").fetchone() == (original,)
    assert load_anchor(state, key=KEY) == original
    publish_anchor(state, replacement, expected=original, key=KEY)
    publish_anchor(state, replacement, expected=original, key=KEY)
    with pytest.raises(SealError, match="roll back"):
        publish_anchor(state, original, expected=replacement, key=KEY)
    with pytest.raises(SealError):
        load_anchor(state, key=b"y" * 32)
    assert load_anchor(state, key=KEY) == replacement

    with closing(sqlite3.connect(state)) as db, db:
        db.execute("UPDATE anchor_state SET token=?", (replacement[:-1],))
    with pytest.raises(SealError):
        load_anchor(state, key=KEY)

def test_read_authenticated_sequence_from_candidate(tmp_path: Path) -> None:
    from marketworld.storage.anchor_proof import build_proof_nodes, read_authenticated_block

    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN, through_sequence=28, compact=True, block_rows=4)
    token = create_incremental_anchor(source, candidate, RUN, key=KEY)
    nodes = build_proof_nodes(candidate, token, key=KEY)
    for sequence in (1, 4, 5, 17, 24, 25, 28):
        block, proof = read_authenticated_block(candidate, sequence, token, key=KEY)
        assert block.first_sequence <= sequence <= block.last_sequence
        assert proof.ordinal == (sequence - 1) // 4
        assert read_authenticated_block(candidate, sequence, token, key=KEY, nodes=nodes) == (
            block, proof,
        )
    corrupt_nodes = replace(nodes, levels=(bytes(len(nodes.levels[0])), *nodes.levels[1:]))
    with pytest.raises(SealError, match="does not match"):
        read_authenticated_block(candidate, 1, token, key=KEY, nodes=corrupt_nodes)
    wrong_anchor = replace(nodes.anchor, source_head_hash=bytes(32))
    with pytest.raises(SealError, match="different anchor"):
        read_authenticated_block(candidate, 1, token, key=KEY,
                                 nodes=replace(nodes, anchor=wrong_anchor))
    for sequence in (0, 29):
        with pytest.raises(SealError):
            read_authenticated_block(candidate, sequence, token, key=KEY)
    with closing(sqlite3.connect(candidate)) as db, db:
        db.execute("UPDATE sealed_blocks SET timeline=x'00' WHERE first_sequence=5")
    # Unrelated payloads are neither decoded nor certified by a point read.
    read_authenticated_block(candidate, 1, token, key=KEY)
    with pytest.raises(ValueError):
        read_authenticated_block(candidate, 5, token, key=KEY, nodes=nodes)
    with closing(sqlite3.connect(candidate)) as db, db:
        db.execute("UPDATE sealed_blocks SET digest=zeroblob(32) WHERE first_sequence=5")
    with pytest.raises(SealError):
        read_authenticated_block(candidate, 1, token, key=KEY)
    with pytest.raises(SealError):
        build_proof_nodes(candidate, token, key=KEY)

def test_append_consistency_across_mmr_peaks(tmp_path: Path) -> None:
    from marketworld.storage.anchor_proof import (
        build_append_consistency,
        build_proof_nodes,
        verify_append_consistency,
    )
    from marketworld.storage.hybrid_anchored import extend_sealed_prefix_anchored
    from marketworld.storage.incremental_anchor import (
        _frontier_root,
        decode_anchor,
        encode_anchor,
    )

    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=24)
    build_hybrid_direct(source, candidate, RUN, through_sequence=4, compact=True, block_rows=4)
    token = create_incremental_anchor(source, candidate, RUN, key=KEY)
    tokens = [token]
    for end in range(8, 41, 4):
        report = extend_sealed_prefix_anchored(
            source, candidate, RUN, through_sequence=end, anchor_token=token,
            key=KEY, block_rows=4,
        )
        token = report["anchor_token"]
        assert isinstance(token, bytes)
        nodes = build_proof_nodes(candidate, token, key=KEY)
        for old in [*tokens, token]:
            proof = build_append_consistency(nodes, old, token, key=KEY)
            verify_append_consistency(old, token, proof, key=KEY)
            if proof:
                with pytest.raises(SealError):
                    verify_append_consistency(old, token, (bytes(32), *proof[1:]), key=KEY)
                with pytest.raises(SealError):
                    verify_append_consistency(old, token, proof[:-1], key=KEY)
                with pytest.raises(SealError):
                    verify_append_consistency(token, old, proof, key=KEY)
        tokens.append(token)

    from marketworld.storage.anchor_state import load_anchor, publish_anchor

    path = tmp_path / "state.db"
    publish_anchor(path, tokens[0], expected=None, key=KEY)
    proof = build_append_consistency(nodes, tokens[0], token, key=KEY)
    with pytest.raises(SealError):
        publish_anchor(path, token, expected=tokens[0], key=KEY, append_proof=proof[:-1])
    assert load_anchor(path, key=KEY) == tokens[0]
    publish_anchor(path, token, expected=tokens[0], key=KEY, append_proof=proof)
    publish_anchor(path, token, expected=tokens[0], key=KEY, append_proof=proof)
    assert load_anchor(path, key=KEY) == token

    old = decode_anchor(tokens[0], KEY)
    frontier = (bytes(32),)
    rewritten = encode_anchor(
        replace(old, frontier=frontier, root=_frontier_root(frontier, old.block_count)), KEY,
    )
    proof = build_append_consistency(nodes, tokens[0], token, key=KEY)
    with pytest.raises(SealError, match="does not match"):
        verify_append_consistency(rewritten, token, proof, key=KEY)

def test_block_range_proofs_cover_boundaries_and_reject_tampering(tmp_path: Path) -> None:
    from marketworld.storage.anchor_proof import (
        build_block_range_proof,
        build_proof_nodes,
        read_authenticated_range,
        verify_block_range,
    )

    source, candidate = tmp_path / "source.db", tmp_path / "candidate.db"
    run_profile(source, pairs=20)
    build_hybrid_direct(source, candidate, RUN, through_sequence=28, compact=True, block_rows=4)
    token = create_incremental_anchor(source, candidate, RUN, key=KEY)
    nodes = build_proof_nodes(candidate, token, key=KEY)
    with closing(sqlite3.connect(candidate)) as db:
        blocks = [RangeBlock(*row) for row in db.execute(
            f"SELECT {FIELDS} FROM sealed_blocks ORDER BY first_sequence",
        )]
    for first in range(1, 29):
        for last in range(first, 29):
            proof = build_block_range_proof(nodes, first, last)
            chosen = blocks[(first - 1) // 4:(last - 1) // 4 + 1]
            verify_block_range(iter(chosen), proof, token, first_sequence=first,
                               last_sequence=last, key=KEY)

    proof = build_block_range_proof(nodes, 7, 22)
    chosen = blocks[1:6]
    assert read_authenticated_range(candidate, 7, 22, token, key=KEY, nodes=nodes) == (
        tuple(chosen), proof,
    )

    for bad in (chosen[:-1], [*chosen, chosen[-1]], list(reversed(chosen)),
                [replace(chosen[0], timeline=b"bad"), *chosen[1:]]):
        with pytest.raises(ValueError):
            verify_block_range(bad, proof, token, first_sequence=7, last_sequence=22, key=KEY)
    for bad_proof in (
        replace(proof, siblings=()),
        replace(proof, siblings=(*proof.siblings, bytes(32))),
        replace(proof, siblings=(bytes(32), *proof.siblings[1:])),
        replace(proof, first_ordinal=0),
    ):
        with pytest.raises(SealError):
            verify_block_range(chosen, bad_proof, token, first_sequence=7,
                               last_sequence=22, key=KEY)
    with closing(sqlite3.connect(candidate)) as db, db:
        db.execute("UPDATE sealed_blocks SET timeline=zeroblob(16777217) WHERE first_sequence=5")
    with pytest.raises(SealError, match="payload budget"):
        read_authenticated_range(candidate, 7, 22, token, key=KEY, nodes=nodes)


def test_anchor_publication_recovers_from_sqlite_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from marketworld.storage.anchor_state import load_anchor, publish_anchor
    from marketworld.storage.incremental_anchor import PrefixAnchor, _frontier_root, encode_anchor

    state = tmp_path / "anchor.db"
    with closing(sqlite3.connect(state)) as db:
        db.execute("PRAGMA page_size=512")
        db.execute("VACUUM")

    def token_for(count: int) -> bytes:
        frontier = tuple(bytes([level]) * 32 for level in range(count.bit_length()))
        return encode_anchor(PrefixAnchor(
            RUN, 10, count, bytes(32), count, frontier, _frontier_root(frontier, count),
            count, bytes(32),
        ), KEY)

    old = token_for(1)
    replacement = token_for((1 << 20) - 1)
    publish_anchor(state, old, expected=None, key=KEY)
    from marketworld.storage.incremental_anchor import decode_anchor

    inconsistent = encode_anchor(
        replace(decode_anchor(old, KEY), through_sequence=2, source_head_sequence=2), KEY,
    )
    with pytest.raises(SealError):
        publish_anchor(state, inconsistent, expected=old, key=KEY)
    assert load_anchor(state, key=KEY) == old
    connect = sqlite3.connect

    def bounded_connect(path: Path) -> sqlite3.Connection:
        db = connect(path)
        pages = db.execute("PRAGMA page_count").fetchone()[0]
        assert db.execute(f"PRAGMA max_page_count={pages}").fetchone() == (pages,)
        return db

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", bounded_connect)
        with pytest.raises(sqlite3.OperationalError) as failure:
            publish_anchor(state, replacement, expected=old, key=KEY)
        assert failure.value.sqlite_errorcode == sqlite3.SQLITE_FULL
    assert load_anchor(state, key=KEY) == old
    publish_anchor(state, replacement, expected=old, key=KEY)
    assert load_anchor(state, key=KEY) == replacement
    with closing(connect(state)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
