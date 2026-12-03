"""Experimental immutable fingerprint locator; original-ID checks remain mandatory."""

from __future__ import annotations

import struct
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from mmap import mmap
from typing import BinaryIO, Generic, Self, TypeVar

from marketworld.storage.locator_kernel import native_locator_kernel

_MAGIC_V1 = b"MWPLI1\x00\x00"
_MAGIC_V2 = b"MWPLI2\x00\x00"
_HEADER = struct.Struct(">8sBBIQ")
_U32 = struct.Struct(">I")
_MAX_ROWS = 10_000_000
_MAX_SEQUENCE = (1 << 63) - 1
_Buffer = TypeVar("_Buffer", bytes, mmap)


def _layout(count: int, maximum: int, fingerprint_bytes: int = 8) -> tuple[int, int]:
    if type(fingerprint_bytes) is not int or fingerprint_bytes not in (4, 8):
        raise ValueError("unsupported locator fingerprint width")
    width = max(1, (maximum.bit_length() + 7) // 8)
    prefix = min(
        range(3), key=lambda p: count * (fingerprint_bytes - p + width)
        + 4 * ((1 << (8 * p)) + 1),
    )
    return prefix, width


def write_locator(
    target: BinaryIO, rows: Iterable[tuple[bytes, int]], *, count: int, maximum: int,
    fingerprint_bytes: int = 8,
) -> int:
    """Write strictly sorted (fingerprint, sequence) rows with bounded workspace.

    Target must be a fresh seekable temporary file; publish only on success.
    A caller must separately verify the rows against authoritative evidence.
    """
    if (
        type(count) is not int or not 0 <= count <= _MAX_ROWS
        or type(maximum) is not int or not 0 <= maximum <= _MAX_SEQUENCE
        or type(fingerprint_bytes) is not int or fingerprint_bytes not in (4, 8)
    ):
        raise ValueError("invalid locator dimensions")
    if target.tell() != 0:
        raise ValueError("locator target must start at zero")
    kernel = native_locator_kernel()
    if kernel is not None:
        packed = kernel.encode_locator(rows, count, maximum, fingerprint_bytes)
        target.write(packed)
        return len(packed)
    prefix, width = _layout(count, maximum, fingerprint_bytes)
    buckets = 1 << (8 * prefix)
    offsets = bytearray(4 * (buckets + 1))
    magic = _MAGIC_V1 if fingerprint_bytes == 8 else _MAGIC_V2
    target.write(_HEADER.pack(magic, prefix, width, count, maximum))
    target.write(offsets)
    previous: tuple[bytes, int] | None = None
    seen = 0
    boundary = 0
    for fp, seq in rows:
        if (
            type(fp) is not bytes or len(fp) != fingerprint_bytes or type(seq) is not int
            or not 1 <= seq <= maximum or seen >= count
        ):
            raise ValueError("invalid locator row")
        if previous is not None and (fp, seq) <= previous:
            raise ValueError("locator rows must be strictly sorted")
        bucket = int.from_bytes(fp[:prefix], "big")
        while boundary <= bucket:
            _U32.pack_into(offsets, 4 * boundary, seen)
            boundary += 1
        target.write(fp[prefix:] + seq.to_bytes(width, "big"))
        previous = (fp, seq)
        seen += 1
    if seen != count:
        raise ValueError("locator row count mismatch")
    while boundary <= buckets:
        _U32.pack_into(offsets, 4 * boundary, seen)
        boundary += 1
    end = target.tell()
    target.seek(_HEADER.size)
    target.write(offsets)
    target.seek(end)
    target.truncate()
    return end


@dataclass(frozen=True, slots=True)
class _PackedView(Generic[_Buffer]):  # noqa: UP046
    data: _Buffer
    prefix: int
    width: int
    count: int
    maximum: int
    start: int
    fingerprint_bytes: int

    @classmethod
    def _admit(cls, data: _Buffer) -> Self:
        if len(data) < _HEADER.size:
            raise ValueError("invalid locator buffer")
        magic, prefix, width, count, maximum = _HEADER.unpack_from(data)
        fingerprint_bytes = 8 if magic == _MAGIC_V1 else 4 if magic == _MAGIC_V2 else 0
        if (
            not fingerprint_bytes or count > _MAX_ROWS or maximum > _MAX_SEQUENCE
            or (prefix, width) != _layout(count, maximum, fingerprint_bytes)
        ):
            raise ValueError("invalid locator header")
        buckets = 1 << (8 * prefix)
        start = _HEADER.size + 4 * (buckets + 1)
        if len(data) != start + count * (fingerprint_bytes - prefix + width):
            raise ValueError("invalid locator length")
        reader = cls(data, prefix, width, count, maximum, start, fingerprint_bytes)
        if reader._offset(0) != 0 or reader._offset(buckets) != count:
            raise ValueError("invalid locator directory endpoints")
        reader._validate_records(buckets)
        return reader

    def _validate_records(self, buckets: int) -> None:
        # Fixed-width unsigned big-endian sequence bytes preserve numeric order.
        # Bucket prefixes are ordered by construction; compare suffix+sequence
        # directly within each bucket, without reconstructing Python tuples.
        stride = self.fingerprint_bytes - self.prefix + self.width
        zero = bytes(self.width)
        maximum = self.maximum.to_bytes(self.width, "big")
        low = 0
        for bucket in range(buckets):
            high = self._offset(bucket + 1)
            if not low <= high <= self.count:
                raise ValueError("invalid locator bucket range")
            previous: bytes | None = None
            for position in range(self.start + low * stride, self.start + high * stride, stride):
                record = self.data[position:position + stride]
                sequence = record[-self.width:]
                if not zero < sequence <= maximum or (previous is not None and record <= previous):
                    raise ValueError("invalid locator order or sequence")
                previous = record
            low = high
        if low != self.count:
            raise ValueError("invalid locator directory coverage")

    def _offset(self, bucket: int) -> int:
        return int(_U32.unpack_from(self.data, _HEADER.size + 4 * bucket)[0])

    def _record(self, index: int) -> tuple[bytes, int]:
        suffix = self.fingerprint_bytes - self.prefix
        start = self.start + index * (suffix + self.width)
        return self.data[start:start + suffix], int.from_bytes(
            self.data[start + suffix:start + suffix + self.width], "big",
        )

    def rows(self) -> Iterator[tuple[bytes, int]]:
        for bucket in range(1 << (8 * self.prefix)):
            low, high = self._offset(bucket), self._offset(bucket + 1)
            if not 0 <= low <= high <= self.count:
                raise ValueError("invalid locator bucket range")
            head = bucket.to_bytes(self.prefix, "big")
            for i in range(low, high):
                suffix, seq = self._record(i)
                yield head + suffix, seq

    def candidates(self, fp: bytes, *, limit: int = 64) -> tuple[int, ...]:
        """Return ALL matching candidates or fail closed at the collision bound."""
        if (
            type(fp) is not bytes or len(fp) != self.fingerprint_bytes
            or type(limit) is not int or not 1 <= limit <= 4096
        ):
            raise ValueError("invalid fingerprint query")
        bucket = int.from_bytes(fp[:self.prefix], "big")
        suffix = fp[self.prefix:]
        lo, stop = self._offset(bucket), self._offset(bucket + 1)
        hi = stop
        while lo < hi:
            mid = (lo + hi) // 2
            if self._record(mid)[0] < suffix:
                lo = mid + 1
            else:
                hi = mid
        result: list[int] = []
        while lo < stop:
            value, sequence = self._record(lo)
            if value != suffix:
                break
            if len(result) == limit:
                raise ValueError("locator collision bucket exceeds query bound")
            result.append(sequence)
            lo += 1
        return tuple(result)


class PackedLocator(_PackedView[bytes]):
    """Immutable bytes view, with complete format validation at admission."""

    __slots__ = ()

    @classmethod
    def open(cls, data: bytes) -> PackedLocator:
        if type(data) is not bytes:
            raise ValueError("invalid locator buffer")
        return cls._admit(data)


    def _validate_records(self, buckets: int) -> None:
        kernel = native_locator_kernel()
        if kernel is None:
            super()._validate_records(buckets)
        else:
            kernel.validate_locator(self.data)

    def candidates_many(
        self, fingerprints: Sequence[bytes], *, limit: int = 64,
    ) -> tuple[tuple[int, ...], ...]:
        """Bounded batch of exact fingerprint candidates, preserving input order.

        Use only on an immutable buffer admitted by open(). The optional native
        path avoids thousands of Python calls; original identity checks are
        still the caller's responsibility.
        """
        if len(fingerprints) > 4096 or type(limit) is not int or not 1 <= limit <= 4096:
            raise ValueError("invalid locator batch dimensions")
        probes = tuple(fingerprints)
        if len(probes) > 4096 or any(
            type(fp) is not bytes or len(fp) != self.fingerprint_bytes for fp in probes
        ):
            raise ValueError("invalid locator batch fingerprint")
        kernel = native_locator_kernel()
        if kernel is not None:
            values: list[list[int]] = kernel.locator_candidates(self.data, probes, limit)
            return tuple(tuple(row) for row in values)
        output: list[tuple[int, ...]] = []
        total = 0
        for fp in probes:
            row = self.candidates(fp, limit=limit)
            total += len(row)
            if total > 65536:
                raise ValueError("locator batch result budget exceeded")
            output.append(row)
        return tuple(output)

    def contains_many(
        self, queries: Sequence[tuple[bytes, int]], *, limit: int = 64,
    ) -> tuple[bool, ...]:
        """Check a bounded batch of fingerprint/sequence pairs in one native call."""
        if len(queries) > 4096 or type(limit) is not int or not 1 <= limit <= 4096:
            raise ValueError("invalid locator membership batch")
        probes = tuple(queries)
        if len(probes) > 4096 or any(
            type(query) is not tuple or len(query) != 2
            or type(query[0]) is not bytes or len(query[0]) != self.fingerprint_bytes
            or type(query[1]) is not int or query[1] < 1
            for query in probes
        ):
            raise ValueError("invalid locator membership query")
        kernel = native_locator_kernel()
        if kernel is not None:
            fingerprints = [query[0] for query in probes]
            sequences = [query[1] for query in probes]
            return tuple(kernel.locator_contains_many(
                self.data, fingerprints, sequences, limit,
            ))
        return tuple(
            sequence in self.candidates(fingerprint, limit=limit)
            for fingerprint, sequence in probes
        )
