"""Incremental checkpoint hash and sparse ledger reconciliation regressions."""

import json
from copy import deepcopy
from hashlib import sha256

import pytest

from marketworld.market.accounting import (
    JournalEntry,
    JournalPosting,
    LedgerInvariantError,
    PortfolioLedger,
    _CompactJournal,
)
from marketworld.market.journal_digest import JournalDigest, journal_entry_record
from marketworld.market.models import Order, Side
from marketworld.runs.checkpoint import CheckpointError, _ledger_record, _restore_ledger


def _legacy(journal: _CompactJournal) -> str:
    body = json.dumps(
        [journal_entry_record(entry) for entry in journal],
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    return sha256(b"marketworld-ledger-journal-v1\x00" + body).hexdigest()


def _entry(index: int) -> JournalEntry:
    delta = (1 << 80) + index
    return JournalEntry(
        f"J{index:012d}", "account_opening", f'交易"{index}\\\n\x00',
        (JournalPosting("买家", "CASH", delta), JournalPosting("发行", "CASH", -delta)),
    )


def test_incremental_journal_matches_canonical_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    journal = _CompactJournal()
    assert journal.fingerprint() == _legacy(journal)
    seen: list[str] = []
    original = JournalDigest.append

    def counted(self: JournalDigest, entry: JournalEntry) -> None:
        seen.append(entry.entry_id)
        original(self, entry)

    monkeypatch.setattr(JournalDigest, "append", counted)
    for i in range(1, 5):
        journal.append(_entry(i))
    assert journal.fingerprint() == _legacy(journal)
    assert len(seen) == 4
    assert journal.fingerprint() == _legacy(journal)
    assert len(seen) == 4
    journal.append(_entry(5))
    assert journal.fingerprint() == _legacy(journal)
    assert seen == [f"J{i:012d}" for i in range(1, 6)]


def test_adopt_digest_is_independent_and_checks_count() -> None:
    journal = _CompactJournal()
    digest = JournalDigest()
    for i in range(1, 5):
        entry = _entry(i)
        journal.append(entry)
        digest.append(entry)
    journal._adopt_verified_digest(digest)
    digest.append(_entry(5))
    assert journal.fingerprint() == _legacy(journal)
    with pytest.raises(LedgerInvariantError, match="count"):
        journal._adopt_verified_digest(digest)
    journal.append(_entry(5))
    assert journal.fingerprint() == digest.hexdigest() == _legacy(journal)


def test_externalized_restore_reuses_verified_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = PortfolioLedger()
    ledger.register_account("买家", cash_minor=1 << 80)
    ledger.register_account("seller", positions={"ACME": 10})
    state = _ledger_record(ledger, include_journal=False)
    restored = _restore_ledger(
        deepcopy(state), {"ACME"}, journal_source=iter(ledger.journal),
    )

    original = JournalDigest.append
    seen: list[str] = []

    def counted(self: JournalDigest, entry: JournalEntry) -> None:
        seen.append(entry.entry_id)
        original(self, entry)

    monkeypatch.setattr(JournalDigest, "append", counted)
    assert _ledger_record(restored, include_journal=False) == state
    assert not seen
    restored.register_account("new", cash_minor=100)
    ledger.register_account("new", cash_minor=100)
    assert _ledger_record(restored, include_journal=False) == _ledger_record(
        ledger, include_journal=False,
    )
    assert seen == ["J000000000003", "J000000000003"]
    assert restored.journal == ledger.journal


@pytest.mark.parametrize("externalized", [False, True])
def test_sparse_reconciliation_accepts_valid_and_rejects_missing_relations(
    externalized: bool,
) -> None:
    ledger = PortfolioLedger()
    ledger.register_account("a", cash_minor=100, positions={"ACME": 5})
    ledger.register_account("b", positions={"BETA": 3})
    ledger.register_account("empty")
    ledger.reserve_order(Order("s1", "a", "ACME", Side.SELL, 1, 2, 0))
    instruments = {"ACME", "BETA", *(f"S{i}" for i in range(512))}
    state = _ledger_record(ledger, include_journal=not externalized)

    def restore(data: dict[str, object]) -> PortfolioLedger:
        return _restore_ledger(
            deepcopy(data), instruments,
            journal_source=iter(ledger.journal) if externalized else None,
        )

    assert _ledger_record(restore(state), include_journal=not externalized) == state
    for field, match in (
        ("positions", "position balance"),
        ("reserved_positions", "position reservations"),
    ):
        bad = deepcopy(state)
        accounts = bad["accounts"]
        assert isinstance(accounts, list)
        account = next(item for item in accounts if item["account_id"] == "a")
        account[field] = {"ACME": 4} if field == "positions" else {}
        with pytest.raises(CheckpointError, match=match):
            restore(bad)
