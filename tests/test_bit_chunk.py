"""All supported widths, partial chunks and corrupted padding, byte-for-byte."""

from random import Random

import pytest

from marketworld.benchmarks.bit_chunk_compare import scalar_pack, scalar_unpack
from marketworld.storage import event_blocks
from marketworld.storage.event_blocks import BlockError, Reader, _pack, _unpack


def test_chunk_kernel_exact_all_widths(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(event_blocks, "native_kernel", lambda: None)
    rng = Random(19)
    for width in range(66):
        for count in (0, 1, 7, 8, 31, 32, 33, 63, 64, 65, 129):
            values = [rng.getrandbits(width) for _ in range(count)]
            raw = scalar_pack(values, width)
            assert _pack(values, width) == raw
            reader = Reader(raw)
            assert _unpack(reader, count, width) == scalar_unpack(raw, count, width) == values
            reader.finish()
            if width and count * width % 8:
                corrupt = raw[:-1] + bytes([raw[-1] | 128])
                with pytest.raises(BlockError, match="padding"):
                    _unpack(Reader(corrupt), count, width)
            if raw:
                with pytest.raises(BlockError, match="truncated"):
                    _unpack(Reader(raw[:-1]), count, width)
