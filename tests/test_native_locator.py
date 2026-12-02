"""Differential native locator tests; native CI must install the extension."""

import io
import random
import struct

import pytest

from marketworld.storage.locator_kernel import native_locator_kernel, use_locator_kernel
from marketworld.storage.packed_locator import PackedLocator, write_locator


def _fixture(n: int, maximum: int) -> bytes:
    rng = random.Random(24)
    rows = sorted(
        (b"x" * 8 if i % 17 == 0 else rng.getrandbits(64).to_bytes(8, "big"),
         maximum - n + i + 1)
        for i in range(n)
    )
    buf = io.BytesIO()
    write_locator(buf, rows, count=n, maximum=maximum)
    return buf.getvalue()


@pytest.mark.parametrize("n,maximum", [(0, 0), (1, 255), (512, 65536), (3000, 2**63 - 1)])
def test_native_locator_equivalence(n: int, maximum: int) -> None:
    with use_locator_kernel("python"):
        data = _fixture(n, maximum)
        plain = PackedLocator.open(data)
        keys = [fp for fp, _ in plain.rows()][::3] + [b"x" * 8, b"\xff" * 8, b"x" * 8]
        expected = plain.candidates_many(keys, limit=4096)
        assert expected == tuple(plain.candidates(fp, limit=4096) for fp in keys)
    pytest.importorskip("marketworld_block_kernel")
    with use_locator_kernel("rust"):
        kernel = native_locator_kernel()
        assert kernel is not None
        packed = PackedLocator.open(data)
        assert packed == plain
        assert packed.candidates_many(keys, limit=4096) == expected
        assert packed.candidates_many([]) == ()
        # Check the native validator directly, independently of Python header checks.
        for bad in (data[:-1], data + b"x", b"bad" + data[3:]):
            with pytest.raises(ValueError):
                kernel.validate_locator(bad)


@pytest.mark.parametrize("backend", ["python", "rust"])
def test_locator_malformed_and_batch_limits(backend: str) -> None:
    if backend == "rust":
        pytest.importorskip("marketworld_block_kernel")
    buf = io.BytesIO()
    rows = [(b"x" * 8, i) for i in range(1, 66)]
    write_locator(buf, rows, count=len(rows), maximum=65)
    data = buf.getvalue()
    with use_locator_kernel(backend):
        packed = PackedLocator.open(data)
        assert packed.candidates_many([b"x" * 8], limit=65) == (tuple(range(1, 66)),)
        for probes, limit in (
            ([b"x" * 8], 64), ([b"x" * 8] * 4097, 65), ([b"x"], 65), ([b"x" * 8] * 1009, 65),
        ):
            with pytest.raises(ValueError):
                packed.candidates_many(probes, limit=limit)
        start = packed.start
        width = packed.width
        stride = 8 - packed.prefix + width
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


def test_default_and_unknown_locator_kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MARKETWORLD_LOCATOR_KERNEL", raising=False)
    assert native_locator_kernel() is None
    with pytest.raises(ValueError):
        with use_locator_kernel("unknown"):
            pass
