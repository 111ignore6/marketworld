"""Canonical v1 journal digest shared by checkpoint export and restoration."""

from __future__ import annotations

import json
from hashlib import sha256
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from marketworld.market.accounting import JournalEntry


def journal_entry_record(entry: JournalEntry) -> dict[str, object]:
    return {
        "entry_id": entry.entry_id,
        "reason": entry.reason,
        "reference_id": entry.reference_id,
        "postings": [
            {"account_id": posting.account_id, "asset": posting.asset, "delta": posting.delta}
            for posting in entry.postings
        ],
    }


class JournalDigest:
    """Open canonical JSON array digest; finalization never mutates the prefix."""

    def __init__(self) -> None:
        self._encoder = json.JSONEncoder(
            sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        )
        self._digest = sha256(b"marketworld-ledger-journal-v1\x00[")
        self.count = 0

    def append(self, entry: JournalEntry) -> None:
        # Encode before mutating digest so an invalid entry cannot poison the prefix.
        encoded = self._encoder.encode(journal_entry_record(entry)).encode("utf-8")
        if self.count:
            self._digest.update(b",")
        self._digest.update(encoded)
        self.count += 1

    def copy(self) -> JournalDigest:
        other = JournalDigest()
        other._digest = self._digest.copy()
        other.count = self.count
        return other

    def hexdigest(self) -> str:
        digest = self._digest.copy()
        digest.update(b"]")
        return digest.hexdigest()
