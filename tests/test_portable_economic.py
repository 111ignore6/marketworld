"""Portable quickstart must construct exact trusted argv without command-shell JSON."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "portable_economic.py"
SPEC = importlib.util.spec_from_file_location("portable_economic", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
trial_args = MODULE.trial_args


@pytest.mark.parametrize("network,real_hour", [(False, False), (False, True),
                                               (True, False), (True, True)])
def test_portable_modes_exact_argv(tmp_path: Path, network: bool, real_hour: bool):
    app = tmp_path / "应用 Space"
    entrants = app / "entrants"
    entrants.mkdir(parents=True)
    script = entrants / (
        "economic_intraday_probe.py" if real_hour else "economic_information_probe.py"
    )
    script.touch()
    (entrants / "economic_execution_probe.py").touch()
    (entrants / "economic_information_probe.py").touch()
    output = tmp_path / "实验 空间"
    interpreter = Path(sys.executable)
    args = trial_args(
        app, output, interpreter=interpreter, profile="standard", scenario="supply_crisis",
        seed=42, network=network, real_hour=real_hour,
    )
    assert json.loads(args[args.index("--entrant-command") + 1]) == [
        str(interpreter), "-I", "-S", str(script),
    ]
    assert args[args.index("--output") + 1] == str(output.resolve())
    assert args[args.index("--max-wall-seconds") + 1] == ("4500" if real_hour else "600")
    assert args[args.index("--timing-mode") + 1] == (
        "paced-intraday" if real_hour else "fast-forward"
    )
    assert ("--world-model" in args) == network
    assert ("--decision-timeout" in args) == real_hour
    assert "--public-info-http" in args and "--public-statements-http" in args
    assert not output.exists()
    output.mkdir()
    with pytest.raises(ValueError, match="fresh"):
        trial_args(app, output, interpreter=interpreter, profile="standard", scenario="normal",
                   seed=42, network=network, real_hour=real_hour)


def test_portable_missing_bundled_entrant_rejected(tmp_path: Path):
    with pytest.raises(ValueError, match="missing"):
        trial_args(tmp_path, tmp_path / "output", interpreter=Path(sys.executable),
                   profile="standard", scenario="normal", seed=42, network=False, real_hour=False)
