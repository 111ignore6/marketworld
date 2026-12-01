"""Canonical v1 journal bytes remain identical to the original streaming encoder."""

import json
from hashlib import sha256

import pytest

from marketworld.market.accounting import JournalEntry, JournalPosting
from marketworld.runs.checkpoint import (
    _journal_entry_record,
    _journal_fingerprint,
    _JournalDigest,
)


def _entry(index: int) -> JournalEntry:
    return JournalEntry(
        f"J{index:012d}", "trade_settlement", '成交"\\\n' + str(index),
        (
            JournalPosting("参与者☃", "CASH", -100 * index),
            JournalPosting("SYSTEM:FEES", "CASH", 100 * index),
            JournalPosting("参与者☃", "POSITION:股票", 1),
            JournalPosting("另一个", "POSITION:股票", -1),
        ),
    )


@pytest.mark.parametrize("count", [0, 1, 3, 129])
def test_journal_digest_matches_previous_contract(count: int) -> None:
    entries = [_entry(i + 1) for i in range(count)]
    expected = sha256(b"marketworld-ledger-journal-v1\x00")
    encoder = json.JSONEncoder(
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    )
    expected.update(b"[")
    for index, entry in enumerate(entries):
        if index:
            expected.update(b",")
        for chunk in encoder.iterencode(_journal_entry_record(entry)):
            expected.update(chunk.encode("utf-8"))
    expected.update(b"]")
    assert _journal_fingerprint(iter(entries)) == expected.hexdigest()
    incremental = _JournalDigest()
    for entry in entries:
        incremental.append(entry)
        incremental.hexdigest()  # reading does not finalize the mutable state
    assert incremental.hexdigest() == expected.hexdigest()
