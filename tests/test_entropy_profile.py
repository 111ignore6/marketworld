"""Empirical entropy diagnostics do not modify or emit raw source evidence."""

import math
from pathlib import Path

import pytest

from marketworld.benchmarks.entropy_profile import column_profile, entropy, profile_entropy
from marketworld.benchmarks.profile import run_profile


def test_known_entropy_and_delta() -> None:
    assert entropy([4]) == 0
    assert entropy([2, 2]) == pytest.approx(1)
    assert entropy([1, 1, 1, 1]) == pytest.approx(2)
    alternating = column_profile([0, 1, 0, 1], "deflate")
    assert alternating["empirical_value_entropy_bits_per_value"] == pytest.approx(1)
    assert alternating["empirical_next_given_previous_bits_per_value"] == pytest.approx(0)
    increasing = column_profile([100, 101, 102, 103], "deflate")
    assert increasing["empirical_delta_entropy_bits_per_value"] == 0
    assert increasing["distinct_values"] == 4
    assert math.isfinite(increasing["scalar_byte_entropy_bits_per_byte"])
    assert increasing["adaptive_column_compressed_bytes"] > 0


def test_entropy_sample_is_bounded_and_read_only(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    run_profile(source, pairs=20, workload="multi")
    before = source.read_bytes()
    result = profile_entropy(source, "profile-persisted", rows=8)
    assert source.read_bytes() == before
    for table in ("timeline", "action_trades"):
        assert result["tables"][table]["sample_rows"] == 8
        for column in result["tables"][table]["columns"].values():
            assert column["sample_rows"] == 8
            assert 0 <= column["scalar_byte_entropy_bits_per_byte"] <= 8
    assert result["tables"]["timeline"]["columns"]["run_id"]["distinct_values"] == 1
    with pytest.raises(ValueError, match="settings"):
        profile_entropy(source, "profile-persisted", rows=4097)
