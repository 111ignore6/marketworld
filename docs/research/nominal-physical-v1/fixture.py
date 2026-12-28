from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.physical_shock_contract import PhysicalShock
from marketworld.scenarios.network_world import (
    generate_nominal_physical_world, generate_nominal_final_demand_world,
    verify_nominal_physical_ledger, write_nominal_physical_ledger,
    write_nominal_final_demand_ledger, write_network_ledger,
    _generate_network_world, _audit_nominal_physical_limits,
)
cfg=WorldConfig(seed=47183, firms=5, background_traders=0)
s=PhysicalShock(4,5,5,0,"industry","consumer",4,6000,7500,13000)
old=generate_nominal_final_demand_world(cfg)
no=generate_nominal_physical_world(cfg)
yes=generate_nominal_physical_world(cfg,physical_shock=s)
assert old.truth==no.truth and old.history==no.history and old.trading==no.trading
assert no.history==yes.history
assert no.truth[:125]==yes.truth[:125]
assert no.trading[:30]==yes.trading[:30]
assert no.truth[125]!=yes.truth[125]
assert no.trading[30]!=yes.trading[30]
print("matched old baseline; prior truth days125/public windows30 exact; event changes truth and public")
print("all monetary conservation", no.summary,yes.summary)
with TemporaryDirectory() as d:
    p=Path(d)/"ledger"
    for writer in (write_network_ledger,write_nominal_final_demand_ledger):
        try: writer(yes,p)
        except ValueError: pass
        else: raise AssertionError("legacy writer accepted")
        if p.exists():
            assert p.stat().st_size == 0
            p.unlink()
    h=write_nominal_physical_ledger(yes,p)
    assert verify_nominal_physical_ledger(cfg,p,physical_shock=s)==(h,yes)
    assert h==yes.ledger_sha256
    for bad in (None,replace(s,demand_bps=7501)):
        try: verify_nominal_physical_ledger(cfg,p,physical_shock=bad)
        except ValueError: pass
        else: raise AssertionError("wrong shock verified")
    b=p.read_bytes(); p.write_bytes(b[:-1]+b"!\n")
    try: verify_nominal_physical_ledger(cfg,p,physical_shock=s)
    except ValueError: pass
    else: raise AssertionError("tamper accepted")
try: _generate_network_world(cfg, physical_shock=s, nominal_final_demand_research=True)
except ValueError: pass
else: raise AssertionError("legacy composition enabled")
r=yes.truth[125]
symbol,amount=r.capacity_limits[0]
wrong=replace(r,capacity_limits=((symbol,amount+1),)+r.capacity_limits[1:])
try: _audit_nominal_physical_limits(cfg,yes.firms,yes.opening,yes.truth[:125]+(wrong,)+yes.truth[126:],s)
except ValueError: pass
else: raise AssertionError("tampered cap accepted")
print("legacy guard/writers fail closed; exact committed shock verification, wrong descriptor, tampered bytes/cap rejected")
