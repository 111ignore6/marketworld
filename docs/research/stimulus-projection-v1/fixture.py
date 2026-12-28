from pathlib import Path
import json
from hashlib import sha256
from dataclasses import asdict, replace
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.nominal_physical_adapter import (
    AcceptedPhysicalBoundary, prepare_nominal_physical_adapter, physical_shock_sha256,
)
from marketworld.scenarios.exam_stimulus import ExamStimulusPlan, canonical
from marketworld.scenarios.stimulus_projection import StimulusProjectionV1, StimulusOrigin
from marketworld.participants.service import ParticipantPrincipal
path=Path("mw-actor-composed-identity-v1/source/src/marketworld/scenarios/fixtures/exam_stimulus_known_demo.json")
raw=path.read_bytes()
expected="2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
plan=ExamStimulusPlan.from_bytes(raw,expected)
adapter=prepare_nominal_physical_adapter(WorldConfig(plan.seed,windows_per_day=24),plan.physical_command,
    core_sha256="a"*64,expected_shock_sha256=physical_shock_sha256(plan.physical_command),
    expected_baseline_ledger_sha256="724450b8fdd4e2a32dea1196a6a2f71ffa2055a28e536a4cd5c55605028fd5f8")
p=StimulusProjectionV1(adapter,private_stimulus_bytes=raw,expected_stimulus_sha256=expected,
    expected_core_sha256="a"*64,run_id="fixture")
owner=ParticipantPrincipal("fixture","entrant",frozenset({"observation:read"}))
other=ParticipantPrincipal("fixture","other",frozenset({"observation:read"}))
wrong=ParticipantPrincipal("wrong","entrant",frozenset({"observation:read"}))
def reject(fn):
    try: fn()
    except ValueError: return
    raise AssertionError("unexpected acceptance")
reject(lambda:p.next_public(2,122))
events=[]
for w in range(1,242):
    if w==145:
        reject(lambda:p.next_public(145,265))
        # Synthetic boundary; no actual authenticated exchange or transport.
        branch=adapter.branch(AcceptedPhysicalBoundary(264,144,36,1,"b"*64,"c"*64,1))
        p.bind_accepted_branch(branch)
        reject(lambda:p.bind_accepted_branch(branch))
    row=p.next_public(w,w+120)
    events += [(w,n.event_id) for n in row.news]
    if w in (1,145,149):
        origin=StimulusOrigin(w,w+120,1+(w-1)//4,2)
        assert p.own_fact(other,origin) is None
        reject(lambda:p.own_fact(wrong,origin))
        if w==145:
            fact=p.own_fact(owner,origin)
            assert fact and fact==p.own_fact(owner,origin)
            payload=json.loads(fact)
            expected_hash=payload.pop("content_sha256")
            assert sha256(canonical(payload)).hexdigest()==expected_hash
            assert payload["origin"]["logical_tick"]==265
            assert payload["action"]["effective_day"]==8
            assert payload["action"]["public_release_day"]==10
            assert "candidate_ledger_sha256" not in payload and "seed" not in payload
            reject(lambda:p.own_fact(owner,replace(origin,revision=3)))
        else:
            assert p.own_fact(owner,origin) is None
    reject(lambda:p.next_public(w,w+120))
assert events==[(9,"director-rumor"),(17,"director-correction"),(241,"physical-director-materials")]
print("GENERATOR/PROJECTION ONLY: verified authored SHA",p.authored_stimulus_sha256)
print("exact public event windows",events)
print("owner D6 fact only, same-origin retry exact, wrong run and changed revision rejected; before/after own fact null; sequential/branch guard passed")
