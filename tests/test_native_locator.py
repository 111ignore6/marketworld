"""Differential native locator tests; native CI must install the extension."""

import io
import random
import struct
from hashlib import blake2b

import pytest

from marketworld.storage.locator_kernel import native_locator_kernel, use_locator_kernel
from marketworld.storage.packed_locator import PackedLocator, write_locator
from marketworld.storage.segmented_locator import KWaySegmentedLocator


def _fixture(n: int, maximum: int, fingerprint_bytes: int = 8) -> bytes:
    rng = random.Random(24)
    rows = sorted(
        (b"x" * fingerprint_bytes
         if i % 17 == 0
         else rng.getrandbits(fingerprint_bytes * 8).to_bytes(fingerprint_bytes, "big"),
         maximum - n + i + 1)
        for i in range(n)
    )
    buf = io.BytesIO()
    write_locator(buf, rows, count=n, maximum=maximum,
                  fingerprint_bytes=fingerprint_bytes)
    return buf.getvalue()


@pytest.mark.parametrize("n,maximum,fingerprint_bytes", [
    (0, 0, 4), (1, 255, 8), (512, 65536, 4),
    (3000, 2**63 - 1, 8), (1024, 100_000, 4),
])
def test_native_locator_equivalence(n: int, maximum: int, fingerprint_bytes: int) -> None:
    with use_locator_kernel("python"):
        data = _fixture(n, maximum, fingerprint_bytes)
        plain = PackedLocator.open(data)
        rows = list(plain.rows())
        keys = [fp for fp, _ in rows][::3] + [
            b"x" * fingerprint_bytes, b"\xff" * fingerprint_bytes,
            b"x" * fingerprint_bytes,
        ]
        expected = plain.candidates_many(keys, limit=4096)
        assert expected == tuple(plain.candidates(fp, limit=4096) for fp in keys)
        membership = [*rows[:64], (b"x" * fingerprint_bytes, maximum + 1)]
        expected_membership = tuple(
            sequence in plain.candidates(fp, limit=4096)
            for fp, sequence in membership
        )
    pytest.importorskip("marketworld_block_kernel")
    with use_locator_kernel("rust"):
        kernel = native_locator_kernel()
        assert kernel is not None
        packed = PackedLocator.open(data)
        assert packed == plain
        encoded = io.BytesIO()
        write_locator(encoded, rows, count=n, maximum=maximum,
                      fingerprint_bytes=fingerprint_bytes)
        assert encoded.getvalue() == data
        assert packed.candidates_many(keys, limit=4096) == expected
        assert packed.contains_many(membership, limit=4096) == expected_membership
        assert packed.candidates_many([]) == ()
        # Check the native validator directly, independently of Python header checks.
        for bad in (data[:-1], data + b"x", b"bad" + data[3:]):
            with pytest.raises(ValueError):
                kernel.validate_locator(bad)


@pytest.mark.parametrize("backend", ["python", "rust"])
@pytest.mark.parametrize("fingerprint_bytes", [4, 8])
def test_locator_malformed_and_batch_limits(backend: str, fingerprint_bytes: int) -> None:
    if backend == "rust":
        pytest.importorskip("marketworld_block_kernel")
    buf = io.BytesIO()
    rows = [(b"x" * fingerprint_bytes, i) for i in range(1, 66)]
    with use_locator_kernel("python"):
        write_locator(buf, rows, count=len(rows), maximum=65,
                      fingerprint_bytes=fingerprint_bytes)
    data = buf.getvalue()
    with use_locator_kernel(backend):
        packed = PackedLocator.open(data)
        fingerprint = b"x" * fingerprint_bytes
        assert packed.candidates_many([fingerprint], limit=65) == (tuple(range(1, 66)),)
        assert packed.contains_many(
            [(fingerprint, 1), (fingerprint, 65), (fingerprint, 66)], limit=65,
        ) == (True, True, False)
        for probes, limit in (
            ([fingerprint], 64), ([fingerprint] * 4097, 65),
            ([b"x"], 65), ([fingerprint] * 1009, 65),
        ):
            with pytest.raises(ValueError):
                packed.candidates_many(probes, limit=limit)
        start = packed.start
        width = packed.width
        stride = fingerprint_bytes - packed.prefix + width
        malformed = (
            data[:22] + struct.pack(">I", 1) + data[26:],
            data[:start + stride - width] + bytes(width) + data[start + stride:],
            data[:start + stride - width] + (66).to_bytes(width, "big") + data[start + stride:],
            data[:start + stride] + data[start:start + stride] + data[start + 2 * stride:],
        )
        for bad in malformed:
            with pytest.raises(ValueError):
                PackedLocator.open(bad)
            if backend == "rust":
                kernel = native_locator_kernel()
                assert kernel is not None
                with pytest.raises(ValueError):
                    kernel.validate_locator(bad)


@pytest.mark.parametrize("fanout", [4, 8, 16])
@pytest.mark.parametrize("fingerprint_bytes", [4, 8])
def test_native_kway_merge_and_build_are_byte_identical(
    fanout: int, fingerprint_bytes: int,
) -> None:
    pytest.importorskip("marketworld_block_kernel")
    python_locator = KWaySegmentedLocator(fingerprint_bytes=fingerprint_bytes, fanout=fanout)
    native_locator = KWaySegmentedLocator(fingerprint_bytes=fingerprint_bytes, fanout=fanout)
    through = 0
    for batch in range(fanout * 2):
        rows = sorted(
            (
                blake2b((batch * 37 + offset).to_bytes(8, "big"),
                        digest_size=fingerprint_bytes).digest(),
                through + offset + 1,
            )
            for offset in range(31)
        )
        through += len(rows)
        with use_locator_kernel("python"):
            python_locator, _ = python_locator.append(through, rows, count=len(rows))
        with use_locator_kernel("rust"):
            native_locator, _ = native_locator.append(through, rows, count=len(rows))
        assert len(native_locator.segments) == len(python_locator.segments)
        assert [segment.packed.data for segment in native_locator.segments] == [
            segment.packed.data for segment in python_locator.segments
        ]
    probes = [(fingerprint, sequence) for fingerprint, sequence in list(native_locator.rows())[::7]]
    with use_locator_kernel("python"):
        expected = python_locator.contains_many(probes)
    with use_locator_kernel("rust"):
        assert native_locator.contains_many(probes) == expected


@pytest.mark.parametrize(("rows", "count", "message"), [
    ([(bytearray(b"abcd"), 1)], 1, "invalid locator row"),
    ([(b"abcd", True)], 1, "invalid locator row"),
    ([(b"abcd", 1), (b"abcd", 1)], 2, "locator rows must be strictly sorted"),
    ([(b"abcd", 1)], 2, "locator row count mismatch"),
])
def test_native_encoder_preserves_reference_validation_errors(
    rows: list[tuple[object, object]], count: int, message: str,
) -> None:
    pytest.importorskip("marketworld_block_kernel")
    failures: list[tuple[type[Exception], str]] = []
    for backend in ("python", "rust"):
        with use_locator_kernel(backend), pytest.raises(ValueError, match=message) as error:
            write_locator(
                io.BytesIO(), rows, count=count, maximum=max(1, count),
                fingerprint_bytes=4,
            )
        failures.append((type(error.value), str(error.value)))
    assert failures[0] == failures[1]


def test_native_encoder_accepts_generic_two_value_rows() -> None:
    pytest.importorskip("marketworld_block_kernel")
    outputs = []
    for backend in ("python", "rust"):
        target = io.BytesIO()
        with use_locator_kernel(backend):
            write_locator(
                target, [[b"abcd", 1], [b"wxyz", 2]], count=2,
                maximum=2, fingerprint_bytes=4,
            )
        outputs.append(target.getvalue())
    assert outputs[0] == outputs[1]


def test_default_and_unknown_locator_kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MARKETWORLD_LOCATOR_KERNEL", raising=False)
    assert native_locator_kernel() is None
    with pytest.raises(ValueError):
        with use_locator_kernel("unknown"):
            pass
