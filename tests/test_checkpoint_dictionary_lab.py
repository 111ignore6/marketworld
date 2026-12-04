import hashlib
import json

import pytest

from marketworld.runs.checkpoint import CheckpointError
from marketworld.runs.checkpoint_dictionary_lab import (
    decode_dictionary_checkpoint,
    encode_dictionary_checkpoint,
)


def test_dictionary_checkpoint_roundtrip_and_base_binding() -> None:
    pytest.importorskip("zstandard")
    base = {"format": "checkpoint-v1", "run_state": {"tick": 7}}
    target = {"format": "checkpoint-v1", "run_state": {"tick": 8}}
    base_blob_hash = hashlib.sha256(b"retained full checkpoint").digest()
    blob = encode_dictionary_checkpoint(
        target,
        base,
        dictionary_sequence=42,
        dictionary_blob_hash=base_blob_hash,
        zstd_level=9,
        window_log=20,
    )
    assert decode_dictionary_checkpoint(
        blob,
        base,
        dictionary_sequence=42,
        dictionary_blob_hash=base_blob_hash,
    ) == target
    base_json = json.dumps(base, sort_keys=True, separators=(",", ":")).encode()
    blob_from_json_dictionary = encode_dictionary_checkpoint(
        target,
        base_json,
        dictionary_sequence=42,
        dictionary_blob_hash=base_blob_hash,
        zstd_level=9,
        window_log=20,
    )
    assert decode_dictionary_checkpoint(
        blob_from_json_dictionary,
        base_json,
        dictionary_sequence=42,
        dictionary_blob_hash=base_blob_hash,
    ) == target
    with pytest.raises(CheckpointError, match="base"):
        decode_dictionary_checkpoint(
            blob,
            base,
            dictionary_sequence=41,
            dictionary_blob_hash=base_blob_hash,
        )
    with pytest.raises(CheckpointError, match="base"):
        decode_dictionary_checkpoint(
            blob,
            base,
            dictionary_sequence=42,
            dictionary_blob_hash=bytes(32),
        )
    with pytest.raises(CheckpointError, match="content"):
        decode_dictionary_checkpoint(
            blob,
            {"format": "checkpoint-v1", "run_state": {"tick": 6}},
            dictionary_sequence=42,
            dictionary_blob_hash=base_blob_hash,
        )


def test_dictionary_checkpoint_rejects_bad_frames_and_arguments() -> None:
    pytest.importorskip("zstandard")
    base = {"base": "constant" * 20}
    target = {"target": "constant" * 20}
    base_hash = hashlib.sha256(b"base-blob").digest()
    blob = encode_dictionary_checkpoint(
        target, base, dictionary_sequence=1, dictionary_blob_hash=base_hash,
    )
    for broken in (blob[:-1], blob + b"extra", b"bad-header" + blob):
        with pytest.raises(CheckpointError):
            decode_dictionary_checkpoint(
                broken, base, dictionary_sequence=1, dictionary_blob_hash=base_hash,
            )
    zero_sequence = bytearray(blob)
    zero_sequence[8:16] = bytes(8)
    with pytest.raises(CheckpointError, match="base"):
        decode_dictionary_checkpoint(
            bytes(zero_sequence),
            base,
            dictionary_sequence=0,
            dictionary_blob_hash=base_hash,
        )
    with pytest.raises(CheckpointError, match="sequence"):
        encode_dictionary_checkpoint(
            target, base, dictionary_sequence=True, dictionary_blob_hash=base_hash,
        )
    with pytest.raises(CheckpointError, match="hash"):
        encode_dictionary_checkpoint(
            target, base, dictionary_sequence=1, dictionary_blob_hash=b"short",
        )
