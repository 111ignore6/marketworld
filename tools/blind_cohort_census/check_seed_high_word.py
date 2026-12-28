import json,sys,pathlib,hashlib,types
sys.path.insert(0,str(pathlib.Path("src").resolve()))
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.scenarios.bound_policy_core import canonical, fixed_world_config
from marketworld.storage.v10_init import InitManifest
from marketworld.storage.fee_policy_manifest import FeePolicyInitManifestV2, canonical_manifest, build_fee_execution_edition, canonical_edition
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.runs.checkpoint import config_fingerprint,_config_record
# Fixed synthetic values differing only in a high bit (no actual seed draw).
a=(1<<255)+123456789; b=a^(1<<200)
assert a%(1<<128)==b%(1<<128)
names=("economic-v1-firm-spec-01","network-v2-macro","background-role-allocation:seeded-stratified-v1","background-roster:0","background-intent:bg-0001:1","role-notional-sizing-v1:bg-0001","background-refresh:seeded-phase-permutation-v1:maker:1")
for namespace in names:
    x=SeededRandomStreams(a); y=SeededRandomStreams(b)
    xa=tuple(x.stream(namespace).getrandbits(32) for _ in range(4)); ya=tuple(y.stream(namespace).getrandbits(32) for _ in range(4))
    assert xa!=ya
    print("high-word distinction at namespace",namespace)
def prep(seed):
    genesis=InitManifest.model_validate(dict(run_id="seed-fixture",seed=seed,duration_ticks=841,fee_bps=5,equity_sample_interval_ticks=1,instruments=[dict(instrument_id="TEST",name="Fixture",initial_price_ticks=1000)],participants=[dict(participant_id="entrant",cash_minor=100000000)],events=[]))
    envelope=FeePolicyInitManifestV2(schema_version=2,fee_policy="account-carry-fee-v1",genesis=genesis)
    raw=canonical_manifest(envelope);edition=canonical_edition(build_fee_execution_edition(envelope,economic_plan_sha256="a"*64,actual_source_sha256="b"*64))
    p=PreparedFeeExecution(raw,edition,hashlib.sha256(edition).hexdigest(),"a"*64,"b"*64)
    assert json.loads(raw)["genesis"]["seed"]==p.genesis().seed==p.config.seed==fixed_world_config(seed).seed==seed
    assert json.loads(canonical(_config_record(p.config)))["seed"]==seed
    return config_fingerprint(p.config)
assert prep(a)!=prep(b)
print("actual Python JSON, Pydantic canonical manifest, bound fee edition/config checkpoint record preserve full high word")
m=types.ModuleType("reference_ar_fixture");m.__file__="reference_ar_fixture.py";sys.modules[m.__name__]=m
source_path=pathlib.Path(sys.argv[1])
source=source_path.read_bytes()
assert hashlib.sha256(source).hexdigest()=="b497c04a626b3991e47a8756cb6789c249842d38f9f60f2739e8577182b371ed"
exec(compile(source,m.__file__,"exec"),m.__dict__)
ra=a.to_bytes(32,"big");rb=b.to_bytes(32,"big")
assert m.RandomControl(ra,m.seed_commitment(ra))._draw(b"fixture",1,"TEST") != m.RandomControl(rb,m.seed_commitment(rb))._draw(b"fixture",1,"TEST")
print("actual R HMAC high-word distinction, full synthetic 32-byte key; no market, generator, DB or seed draw")
