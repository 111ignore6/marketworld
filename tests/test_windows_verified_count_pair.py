"""Harness acceptance gates; synthetic dictionaries are not performance evidence."""
from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "windows_verified_count_pair.py"
spec = importlib.util.spec_from_file_location("windows_verified_count_pair", SCRIPT)
assert spec is not None and spec.loader is not None
pair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pair)


def fixture_and_arms():
    fixture = {
        "database_sha256": "a", "live_state_fingerprint": "state", "live_sample_count": 120120,
        "head_sequence": 206000, "target_windows": 120,
        "live_counts": {"submitted": 120000, "cancelled": 80000, "accepted": 119900,
                        "cancelled_accepted": 80000, "fills_on_actions": 30000},
    }
    arms = [
        {
            "mode": mode, "status": "independent_restore_count_verified",
            "child_returncode": 0, "database_sha256": "a", "source_unchanged": True,
            "sample_count": 120120, "tick": 120, "run_status": "running",
            "state_fingerprint": "state", "participant_count": 1001, "action_count": 200000,
            "accepted_count": 199900, "fill_count": 30000, "per_participant_counts_sha256": "pids",
            "head_sequence": 206000,
            "parent_monitor": {"guard_failure": None, "samples": 1,
                               "sampled_peak_rss_bytes": 1024**3,
                               "sampled_peak_workspace_bytes": 1024**3},
        }
        for mode in pair.NATIVE_ORDER
    ]
    return fixture, arms


def test_abba_all_parity_and_fixture_equality_required() -> None:
    fixture, arms = fixture_and_arms()
    assert all(pair.compare(fixture, arms, pair.NATIVE_ORDER).values())
    assert not pair.compare(fixture, arms[:-1], pair.NATIVE_ORDER)["all_arms_verified"]
    changed = copy.deepcopy(arms)
    changed[1]["per_participant_counts_sha256"] = "different"
    assert not pair.compare(fixture, changed, pair.NATIVE_ORDER)["per_participant_counts_sha256"]
    changed = copy.deepcopy(arms)
    changed[2]["database_sha256"] = "different"
    assert not pair.compare(fixture, changed, pair.NATIVE_ORDER)[
        "same_fixture_and_source_unchanged"
    ]
    fixture["live_counts"]["fills_on_actions"] -= 1
    assert not pair.compare(fixture, arms, pair.NATIVE_ORDER)["live_action_counts"]


@pytest.mark.parametrize("change", [
    {"guard_failure": {"resource": "rss_bytes"}},
    {"sampled_peak_workspace_bytes": 1024**3 + 1},
    {"sampled_peak_rss_bytes": 1024**3 + 1},
    {"samples": 0},
])
def test_limits_and_partial_arms_never_pass(change: dict) -> None:
    fixture, arms = fixture_and_arms()
    arms[1]["parent_monitor"].update(change)
    assert not pair.compare(fixture, arms, pair.NATIVE_ORDER)["all_arms_verified"]
    fixture, arms = fixture_and_arms()
    arms[2]["status"] = "partial"
    assert not pair.compare(fixture, arms, pair.NATIVE_ORDER)["all_arms_verified"]


def test_journal_pair_requires_live_digest_full_hash_verification_and_counts() -> None:
    fixture, arms = fixture_and_arms()
    fixture["live_journal_entry_count"] = 31_001
    fixture["live_journal_digest"] = "journal"
    for arm, mode in zip(arms, pair.JOURNAL_ORDER, strict=True):
        arm.update(mode=mode, journal_entry_count=31_001, journal_digest="journal")
        arm["resource_samples"] = {
            "hash_verification": {"calls": 1},
            "journal_source_apply": {"calls": 1},
        }
    assert all(pair.compare(fixture, arms, pair.JOURNAL_ORDER).values())
    changed = copy.deepcopy(arms)
    changed[1]["journal_digest"] = "changed"
    assert not pair.compare(fixture, changed, pair.JOURNAL_ORDER)["journal_digest"]
    changed = copy.deepcopy(arms)
    changed[2]["resource_samples"]["hash_verification"]["calls"] = 0
    assert not pair.compare(fixture, changed, pair.JOURNAL_ORDER)["all_complete_hash_verification"]


def test_distinct_short60_admission_unchanged_original_and_guards() -> None:
    assert pair.fixture_windows(
        local_smoke=False, journal_proof=False, journal_short60=False,
    ) == 120
    assert pair.fixture_windows(local_smoke=False, journal_proof=True, journal_short60=False) == 120
    assert pair.fixture_windows(local_smoke=False, journal_proof=True, journal_short60=True) == 60
    assert pair.fixture_windows(local_smoke=True, journal_proof=True, journal_short60=True) == 6
    with pytest.raises(ValueError, match="requires the journal projection pair"):
        pair.fixture_windows(local_smoke=False, journal_proof=False, journal_short60=True)
    assert (pair.FIXTURE_SECONDS, pair.ARM_SECONDS, pair.BYTE_CAP) == (420, 180, 1024**3)
    assert pair.JOURNAL_ORDER == (
        "journal-reference", "journal-projection", "journal-projection", "journal-reference",
    )
