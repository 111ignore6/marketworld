"""The end-to-end smoke command must pass on a good install and fail on a bad one."""

from __future__ import annotations

import pytest

from marketworld import smoke


def test_the_smoke_cycle_passes_and_agrees_with_itself() -> None:
    report = smoke.run_smoke(20)

    assert report["ok"] is True
    assert report["write"]["trades"] > 0
    assert report["recovery"]["verified"] is True
    assert report["recovery"]["state_fingerprint"] == report["write"]["state_fingerprint"]
    assert report["reopen"]["state_fingerprint"] == report["write"]["state_fingerprint"]


def test_the_smoke_reports_a_mismatch_when_recovery_disagrees(monkeypatch) -> None:
    """Without this the pass above could be a comparison that never fails."""

    def wrong_recovery(path):
        return {
            "verified": True,
            "direct_recovery": True,
            "runs": {"smoke": {"state_fingerprint": "0" * 64}},
        }

    monkeypatch.setattr(smoke, "recover_hybrid", wrong_recovery)
    report = smoke.run_smoke(20)

    assert report["ok"] is False
    assert report["recovery"]["matches_written_state"] is False


def test_zero_pairs_is_rejected() -> None:
    with pytest.raises(ValueError):
        smoke.run_smoke(0)
