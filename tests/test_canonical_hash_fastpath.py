"""The original canonical JSON and hash bytes remain the authority."""

import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from random import Random

import pytest

from marketworld.storage.sqlite import SQLiteStore


def reference(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def test_identity_hash_matches_original_canonical_bytes() -> None:
    rng = Random(421)
    alphabet = 'a中é𐀀\u2028\u2029\x00\n\t\r\b\f"\\/'
    values = ["", "ordinary", "中文", "\ud800"] + [
        "".join(rng.choices(alphabet, k=rng.randrange(1, 50))) for _ in range(300)
    ]
    for run, pid, action in zip(values, reversed(values), values, strict=True):
        digest = b"d" * 32
        request = b"\x01" + b"r" * 32
        try:
            identity = reference([run, pid, action]).encode("utf-8")
        except UnicodeEncodeError:
            with pytest.raises(UnicodeEncodeError):
                SQLiteStore._action_hash_v4(digest, run, pid, action, request)
        else:
            expected = sha256(b"marketworld-action-v4\x00" + digest + identity
                              + b"\x00" + request).digest()
            assert SQLiteStore._action_hash_v4(digest, run, pid, action, request) == expected


def test_reusable_encoder_exact_and_concurrent() -> None:
    values = [
        {"z": ["中", "\x00", True, None, i, -i], "a": {"b": i / 7, "a": i}}
        for i in range(400)
    ]
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(SQLiteStore._canonical_json, values)) == [
            reference(value) for value in values
        ]
    with pytest.raises(ValueError):
        SQLiteStore._canonical_json({"bad": float("nan")})
