from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_world import generate_nominal_physical_world
from marketworld.scenarios.physical_shock_contract import PhysicalShock
from marketworld.scenarios.nominal_physical_adapter import (
    AcceptedPhysicalBoundary, prepare_nominal_physical_adapter, physical_shock_sha256,
)
cfg=WorldConfig(314159265,windows_per_day=24)
shock=PhysicalShock(5,8,10,0,"industry","materials",10,6000,8000,15000)
base=generate_nominal_physical_world(cfg)
adapter=prepare_nominal_physical_adapter(cfg,shock,core_sha256="a"*64,
    expected_shock_sha256=physical_shock_sha256(shock),expected_baseline_ledger_sha256=base.ledger_sha256)
# Synthetic descriptor only; no actual exchange receipt/authentication.
boundary=AcceptedPhysicalBoundary(264,144,36,1,"b"*64,"c"*64,1)
branch=adapter.branch(boundary)
assert branch._projection.truth[:128]==base.truth[:128]
assert branch._projection.truth[128]!=base.truth[128]
assert branch._projection.trading[:192]==base.trading[:192]
assert any(n.event_id.startswith("physical-director-") for n in branch._projection.trading[240].news)
assert branch._projection.summary["initial_money_minor"]==branch._projection.summary["final_money_minor"]
with TemporaryDirectory() as d:
    p=Path(d)/"ledger"
    assert adapter.write_branch(branch,p)==branch.candidate_ledger_sha256
    assert adapter.verify_branch(boundary,p,branch.candidate_ledger_sha256)==branch
    try: adapter.verify_branch(boundary,p,"0"*64)
    except ValueError: pass
    else: raise AssertionError("wrong branch digest")
for cls,kw in ((boundary,{"market_tick":145}),(adapter,{"expected_shock_sha256":"0"*64})):
    try: replace(cls,**kw)
    except ValueError: pass
    else: raise AssertionError("wrong boundary/command")
try: replace(adapter,expected_baseline_ledger_sha256="0"*64).baseline()
except ValueError: pass
else: raise AssertionError("wrong baseline digest")
print("GENERATOR ONLY: baseline",base.ledger_sha256,"candidate",branch.candidate_ledger_sha256)
print("accepted D5 truth",branch.prefix_truth_sha256,"public",branch.prefix_public_sha256)
print("through D7 truth",branch.pre_effective_truth_sha256,"public",branch.pre_effective_public_sha256)
print("actual ledger replay, known effective D8 and announcement D10, money conservation, wrong boundary/shock/baseline/candidate digest rejection")
