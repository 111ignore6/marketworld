"""Dedicated trusted host process; no raw product HTTP service."""
import json, os, sys
from pathlib import Path
from blind_cohort import ScopedBlindArmBridge, digest
from marketworld.scenarios import paced_http_full_runtime as runtime
from marketworld.scenarios.blind_operator_plan import BlindPlan, load_manifest
os.umask(0o077)
private,expected,output,credential,expected_capability=sys.argv[1:]
path=Path(private)
m=load_manifest(path,expected,private=True)
token=Path(credential).read_text().strip()
assert digest(token.encode())==expected_capability
class BoundArmBridge(ScopedBlindArmBridge):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        # Existing server instance is constructed but has not bound/listened.
        self.token=token
runtime.Plan=lambda profile,_path:BlindPlan(profile,path,expected)
runtime.SEED=m['world_config']['seed']
runtime.ProductPacedSessionBridge=BoundArmBridge
runtime.run_session(Path(output),'v2-scripted',path,expected)
