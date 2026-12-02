"""Compact timeline timestamps retain the previous UTC representation."""

from datetime import UTC, datetime

import pytest

import marketworld.storage.sqlite as sqlite_module
from marketworld.storage.sqlite import SQLiteStore


@pytest.mark.parametrize(
    "timestamp",
    [
        datetime(2000, 1, 2, 3, 4, 5, tzinfo=UTC),
        datetime(2024, 2, 29, 23, 59, 59, tzinfo=UTC),
        datetime(9999, 12, 31, 0, 0, 0, tzinfo=UTC),
    ],
)
def test_compact_timeline_time_matches_strftime(
    monkeypatch: pytest.MonkeyPatch, timestamp: datetime,
) -> None:
    class FrozenDateTime:
        @staticmethod
        def now(tz: object) -> datetime:
            assert tz is UTC
            return timestamp

    monkeypatch.setattr(sqlite_module, "datetime", FrozenDateTime)
    assert SQLiteStore._timeline_now() == timestamp.strftime("%Y%m%dT%H%M%SZ")
