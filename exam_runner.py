"""One sealed actual engineering trial; exact committed source, no formal eligibility."""
import json,sys,hashlib
from pathlib import Path
from marketworld.scenarios.run_unified_research import run_unified_research
from marketworld.scenarios.research_edition_contract import resolve_profile
from marketworld.scenarios.unified_research_profiles import profile_version_proof
from marketworld.evaluation.unified_research_scoring import unified_artifact_commitment,verify_unified_edition
ROOT=Path(__file__).resolve().parent
seed,scene,arm,out=sys.argv[1:];seed=int(seed);out=Path(out).resolve()
assert seed in (314159265,271828182) and scene in ('information_noise','supply_crisis') and arm in ('full-react','graded-risk','hold')
assert not out.exists()
plan=resolve_profile('stochastic-v2',seed=seed,scenario=scene)
r=run_unified_research(plan,out,[sys.executable,'-I','-S','-B',str(ROOT/'exam_policy.py'),arm,str(out.parent/(out.name+'-trace.jsonl'))])
frozen=unified_artifact_commitment(out,plan.profile)
proof=verify_unified_edition(out,plan,frozen,version_proof=profile_version_proof(plan))
assert frozen==unified_artifact_commitment(out,plan.profile)
assert proof['provenance']['ledger_and_tape_replayed'] and proof['provenance']['all_artifact_hashes_unchanged'] and not proof['ranking_eligible']
(out.parent/(out.name+'-proof.json')).write_text(json.dumps({'seed':seed,'scene':scene,'arm':arm,'artifact_commitment':frozen,'proof':proof,'report':r},allow_nan=False))
