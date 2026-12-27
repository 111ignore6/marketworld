"""Keep large-group diagnostic explicit; forbidden checkpoint deferral fails closed."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import (
    EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
    CheckpointSizeBudgetError,
)
from marketworld.scenarios.economic_trial import cash_baseline, main, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig


@pytest.mark.parametrize("args", [
    ["--background-group-traders", "256"],
    ["--background-group-traders", "64", "--experimental-background-group-traders", "256"],
])
def test_ordinary_cli_group_range_unchanged(tmp_path: Path, args: list[str]) -> None:
    output = tmp_path / "forbidden"
    with pytest.raises(SystemExit) as exc:
        main(["--output", str(output), *args])
    assert exc.value.code == 2
    assert not output.exists()


def test_large_group_diagnostic_does_not_change_history_admission(tmp_path: Path) -> None:
    config = WorldConfig(42, firms=12, background_traders=50)
    with pytest.raises(ValueError, match="transaction group size"):
        run_economic_trial(config, tmp_path / "no-flag", cash_baseline,
                           background_group_traders=256)
    with pytest.raises(ValueError, match="reference history"):
        run_economic_trial(config, tmp_path / "history", cash_baseline,
                           background_group_traders=256, experimental_large_background_groups=True,
                           history_mode="continuous-v1")
    assert list(tmp_path.iterdir()) == []


def test_experimental_automatic_checkpoint_omission_fails_trial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(RunManager, "_maybe_checkpoint_after_advance", lambda *_: None)
    output = tmp_path / "omitted"
    with pytest.raises(CheckpointSizeBudgetError, match="cadence differed"):
        run_economic_trial(
            WorldConfig(42, firms=12, background_traders=50), output, cash_baseline,
            background_group_traders=256, experimental_large_background_groups=True,
            checkpoint_layout=EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
            maker_policy="inventory-v1", maker_depth_multiplier=4,
        )
    assert not (output / "report.json").exists()
    failure = json.loads((output / "failure.json").read_text(encoding="utf-8"))
    assert 0 < failure["completed_windows"] < 180
    assert failure["experimental_checkpoint_cadence"] == {
        "scope": "formal_advances_and_terminal", "due_automatic": 1,
        "committed_automatic": 0, "terminal_written": False,
    }
