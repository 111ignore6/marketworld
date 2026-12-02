"""Ephemeral blocked Bloom filters over admitted immutable locator segments."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from struct import Struct

_U64 = Struct("<Q")
_MAX_ROWS = 10_000_000


def _slot(fp: bytes, blocks: int) -> tuple[int, int]:
    value = int.from_bytes(fp, "big")
    # High bits distribute blocks; low 24 bits choose four positions.
    offset = ((value * blocks) >> 64) * 8
    mask = (1 << (value & 63)) | (1 << ((value >> 6) & 63))
    mask |= (1 << ((value >> 12) & 63)) | (1 << ((value >> 18) & 63))
    return offset, mask


@dataclass(frozen=True, slots=True)
class BlockedBloom:
    """Eight bits/row (rounded to a 64-bit block), four bit probes."""

    bits: bytes

    @classmethod
    def build(cls, rows: Iterable[tuple[bytes, int]], *, count: int) -> BlockedBloom:
        if type(count) is not int or not 0 <= count <= _MAX_ROWS:
            raise ValueError("invalid filter row count")
        blocks = max(1, (count + 7) // 8)
        bits = bytearray(blocks * 8)
        seen = 0
        for fp, _ in rows:
            if type(fp) is not bytes or len(fp) != 8 or seen >= count:
                raise ValueError("invalid filter row")
            offset, mask = _slot(fp, blocks)
            _U64.pack_into(bits, offset, _U64.unpack_from(bits, offset)[0] | mask)
            seen += 1
        if seen != count:
            raise ValueError("filter row count differs")
        return cls(bytes(bits))

    def may_contain(self, fp: bytes) -> bool:
        if type(fp) is not bytes or len(fp) != 8:
            raise ValueError("invalid fingerprint query")
        offset, mask = _slot(fp, len(self.bits) // 8)
        return int(_U64.unpack_from(self.bits, offset)[0]) & mask == mask
