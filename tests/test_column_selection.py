"""Differential v1 column selection, including tie and i64 boundary cases."""

import struct
from random import Random

import pytest

from marketworld.benchmarks.column_selection_compare import compare, legacy_integer_column
from marketworld.storage import event_blocks


def test_integer_column_exact_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(event_blocks, "native_kernel", lambda: None)
    rng = Random(41)
    tags: set[int] = set()
    for count in (1, 2, 3, 7, 31, 32, 33, 128, 1024, 4096):
        cases = [
            [rng.randrange(k) - (2**63 if k == 2**64 else 0) for _ in range(count)]
            for k in (1, 2, 8, 64, 10000, 2**64)
        ]
        cases += [
            list(range(count)),
            [(-(2**63), 2**63 - 1)[i % 2] for i in range(count)],
        ]
        for values in cases:
            expected = legacy_integer_column(values)
            actual = event_blocks._column(values)
            assert actual == expected
            assert event_blocks._decode_column(actual, count) == values
            tags.add(actual[0])
    assert tags == {0, 1, 2, 3}


@pytest.mark.parametrize("value", [-(2**63) - 1, 2**63])
def test_integer_column_rejects_overflow(value: int) -> None:
    with pytest.raises(struct.error):
        event_blocks._column([0, value])


def test_column_comparison_reports_separate_peak_allocations() -> None:
    report = compare(count=256, repeats=1, loops=1)

    assert report["exact_bytes"] is True
    assert "not process RSS" in report["memory_note"]
    for result in report["cases"].values():
        traced = result["traced_peak_python_bytes"]
        assert traced["legacy"] > 0
        assert traced["candidate"] > 0
        assert traced["legacy_over_candidate"] > 0
