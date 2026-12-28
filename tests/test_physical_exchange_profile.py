"""Physical exchange research profile fail-closed before world creation."""
from pathlib import Path

import pytest

from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.physical_shock_contract import PhysicalShock
from marketworld.scenarios.research_edition_contract import resolve_profile

CMD = PhysicalShock(5,8,10,0,"industry","materials",10,6000,8000,15000)


def test_command_without_explicit_research_optin(tmp_path: Path):
    with pytest.raises(ValueError,match="explicit research trial"):
        run_economic_trial(WorldConfig(42),tmp_path/"world",cash_baseline,physical_shock=CMD)
    assert not (tmp_path/"world").exists()


def test_no_cash_fake_or_mixed_official_profile(tmp_path: Path):
    with pytest.raises(ValueError,match="isolated standard research market"):
        run_economic_trial(WorldConfig(42),tmp_path/"world",cash_baseline,
                           physical_director_trial=True,physical_shock=CMD)
    with pytest.raises(ValueError,match="isolated standard research market"):
        run_economic_trial(WorldConfig(42),tmp_path/"mixed",cash_baseline,
                           physical_director_trial=True,
                           research_edition_plan=resolve_profile("canonical-normal-v2",seed=42))
    assert not list(tmp_path.iterdir())
