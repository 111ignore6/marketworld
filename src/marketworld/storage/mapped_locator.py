"""Read-only file-backed packed locator, limited to operator-owned immutable files."""

from __future__ import annotations

import hmac
import mmap
import os
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from marketworld.storage.packed_locator import _PackedView

_MAX_BYTES = 170_000_000


class MappedLocator(_PackedView[mmap.mmap]):
    """Borrowed mapping; use only inside open_mapped_locator's context."""

    __slots__ = ()


@contextmanager
def open_mapped_locator(path: Path, *, expected_digest: bytes) -> Iterator[MappedLocator]:
    """Verify a trusted SHA-256 digest and format without a full Python bytes copy.

    Caller MUST prevent other processes from changing or truncating the file
    throughout the context. A read-only mapping is not an immutable snapshot
    against external writes. Never map untrusted concurrently mutable files.
    """
    if type(expected_digest) is not bytes or len(expected_digest) != 32:
        raise ValueError("invalid expected locator digest")
    with path.open("rb") as source:
        size = os.fstat(source.fileno()).st_size
        if not 0 < size <= _MAX_BYTES:
            raise ValueError("mapped locator exceeds size budget")
        with mmap.mmap(source.fileno(), length=0, access=mmap.ACCESS_READ) as mapping:
            if len(mapping) != size or not hmac.compare_digest(
                sha256(mapping).digest(), expected_digest,
            ):
                raise ValueError("mapped locator digest differs")
            yield MappedLocator._admit(mapping)
