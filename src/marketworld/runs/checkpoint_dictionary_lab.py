"""Bounded, isolated Zstandard dictionary codec for adjacent checkpoints."""

from __future__ import annotations

import hashlib
import importlib
import json
import struct
from typing import Any, cast

from marketworld.runs.checkpoint import (
    MAX_CHECKPOINT_BYTES,
    CheckpointError,
    _checkpoint_json_encoder,
    _mapping,
)

_MAGIC = b"MWCDF01\x00"
_HEADER = struct.Struct(">8sQ32s32sI")
_DEFAULT_WINDOW_LOG = 26


def _json_bytes(state: dict[str, Any]) -> bytes:
    output = bytearray()
    try:
        for chunk in _checkpoint_json_encoder().iterencode(state):
            output.extend(chunk.encode("utf-8"))
            if len(output) > MAX_CHECKPOINT_BYTES:
                raise CheckpointError("checkpoint exceeds the uncompressed size budget")
    except (TypeError, ValueError) as exc:
        if isinstance(exc, CheckpointError):
            raise
        raise CheckpointError("checkpoint state is not finite JSON") from exc
    return bytes(output)


def _dictionary_bytes(dictionary_state: dict[str, Any] | bytes) -> bytes:
    if isinstance(dictionary_state, bytes):
        if not dictionary_state or len(dictionary_state) > MAX_CHECKPOINT_BYTES:
            raise CheckpointError("dictionary state exceeds the size budget")
        return dictionary_state
    return _json_bytes(dictionary_state)


def encode_dictionary_checkpoint(
    state: dict[str, Any],
    dictionary_state: dict[str, Any] | bytes,
    *,
    dictionary_sequence: int,
    dictionary_blob_hash: bytes,
    zstd_level: int = 9,
    window_log: int = _DEFAULT_WINDOW_LOG,
) -> bytes:
    """Encode a full state using an authenticated retained checkpoint as a dictionary.

    This lab codec does not participate in the normal checkpoint lifecycle. The
    caller must retain and validate the referenced full checkpoint for recovery.
    """
    if type(dictionary_sequence) is not int or dictionary_sequence < 1:
        raise CheckpointError("dictionary sequence must be positive")
    if not isinstance(dictionary_blob_hash, bytes) or len(dictionary_blob_hash) != 32:
        raise CheckpointError("dictionary checkpoint hash must be 32 bytes")
    if type(zstd_level) is not int or not 1 <= zstd_level <= 22:
        raise CheckpointError("invalid Zstandard dictionary level")
    if type(window_log) is not int or not 10 <= window_log <= 26:
        raise CheckpointError("invalid Zstandard dictionary window")
    raw = _json_bytes(state)
    dictionary_raw = _dictionary_bytes(dictionary_state)
    if not raw or not dictionary_raw:
        raise CheckpointError("dictionary checkpoints must contain JSON")
    try:
        module = importlib.import_module("zstandard")
        dictionary = module.ZstdCompressionDict(
            dictionary_raw, module.DICT_TYPE_RAWCONTENT,
        )
        parameters = module.ZstdCompressionParameters.from_level(
            zstd_level,
            window_log=window_log,
            write_checksum=1,
            write_content_size=1,
        )
        frame = module.ZstdCompressor(
            compression_params=parameters,
            dict_data=dictionary,
        ).compress(raw)
    except ImportError as exc:
        raise CheckpointError("Zstandard support is unavailable") from exc
    except Exception as exc:
        if isinstance(exc, CheckpointError):
            raise
        raise CheckpointError("Zstandard dictionary compression failed") from exc
    header = _HEADER.pack(
        _MAGIC,
        dictionary_sequence,
        dictionary_blob_hash,
        hashlib.sha256(dictionary_raw).digest(),
        len(raw),
    )
    blob = bytes(header + frame)
    if len(blob) > MAX_CHECKPOINT_BYTES:
        raise CheckpointError("compressed dictionary checkpoint exceeds the size budget")
    return blob


def dictionary_checkpoint_base(blob: bytes) -> tuple[int, bytes]:
    """Return the authenticated base reference from a bounded lab header."""
    if not isinstance(blob, bytes) or len(blob) > MAX_CHECKPOINT_BYTES:
        raise CheckpointError("dictionary checkpoint is invalid or exceeds the size budget")
    if len(blob) <= _HEADER.size:
        raise CheckpointError("dictionary checkpoint header is truncated")
    try:
        magic, sequence, blob_hash, _json_hash, expected_size = _HEADER.unpack_from(blob)
    except struct.error as exc:
        raise CheckpointError("dictionary checkpoint header is truncated") from exc
    if (
        magic != _MAGIC
        or sequence < 1
        or len(blob_hash) != 32
        or not 0 < expected_size <= MAX_CHECKPOINT_BYTES
    ):
        raise CheckpointError("invalid dictionary checkpoint base reference")
    return sequence, blob_hash


def decode_dictionary_checkpoint(
    blob: bytes,
    dictionary_state: dict[str, Any] | bytes,
    *,
    dictionary_sequence: int,
    dictionary_blob_hash: bytes,
) -> dict[str, Any]:
    """Decode only when the exact referenced base checkpoint is supplied."""
    if not isinstance(blob, bytes) or len(blob) > MAX_CHECKPOINT_BYTES:
        raise CheckpointError("dictionary checkpoint is invalid or exceeds the size budget")
    try:
        magic, sequence, blob_hash, json_hash, expected_size = _HEADER.unpack_from(blob)
    except struct.error as exc:
        raise CheckpointError("dictionary checkpoint header is truncated") from exc
    if (
        magic != _MAGIC
        or sequence < 1
        or type(dictionary_sequence) is not int
        or sequence != dictionary_sequence
        or not isinstance(dictionary_blob_hash, bytes)
        or len(dictionary_blob_hash) != 32
        or blob_hash != dictionary_blob_hash
        or not 0 < expected_size <= MAX_CHECKPOINT_BYTES
    ):
        raise CheckpointError("dictionary checkpoint base does not match")
    dictionary_raw = _dictionary_bytes(dictionary_state)
    if hashlib.sha256(dictionary_raw).digest() != json_hash:
        raise CheckpointError("dictionary checkpoint content does not match")
    try:
        module = importlib.import_module("zstandard")
        dictionary = module.ZstdCompressionDict(
            dictionary_raw, module.DICT_TYPE_RAWCONTENT,
        )
        frame = blob[_HEADER.size:]
        if module.get_frame_parameters(frame).window_size > MAX_CHECKPOINT_BYTES:
            raise CheckpointError("dictionary frame exceeds the window budget")
        raw = bytes(module.ZstdDecompressor(
            max_window_size=MAX_CHECKPOINT_BYTES // 1024,
            dict_data=dictionary,
        ).decompress(
            frame,
            max_output_size=expected_size,
            allow_extra_data=False,
        ))
    except ImportError as exc:
        raise CheckpointError("Zstandard support is unavailable") from exc
    except CheckpointError:
        raise
    except Exception as exc:
        raise CheckpointError("Zstandard dictionary checkpoint is corrupt") from exc
    if len(raw) != expected_size:
        raise CheckpointError("dictionary checkpoint size mismatch")
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckpointError("dictionary checkpoint JSON is corrupt") from exc
    return cast(dict[str, Any], _mapping(value, "checkpoint"))
