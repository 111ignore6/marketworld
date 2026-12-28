"""One physical V14 Lab committed fee genesis + actual checkpoint/recovery.
No market window, no trades. Wrong external commitment must fail before publish.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import sys
from contextlib import closing
from pathlib import Path

import marketworld
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import _config_record, config_fingerprint, decode_checkpoint
from marketworld.runs.experiment import FeeBoundExperimentConfig
from marketworld.storage.fee_execution_init import (
    _verified_genesis, initialize_fee_execution_v2, verify_fee_execution_recovery,
)
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.v10_init import InitManifest

SOURCE_COMMIT='9d8dfe8b59aada3531999f6f1b80e66eb8bfaf11'
ECONOMIC_FIXTURE_SHA=hashlib.sha256(b'fee-opening-synthetic-fixture-v1: two participants, one F01, one future halt, zero market windows and trades').hexdigest()
SOURCE_PATHS=('runs/experiment.py','runs/checkpoint.py','participants/service.py','storage/v10_init.py','storage/fee_execution_init.py','storage/fee_policy_manifest.py')


def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(raw):return hashlib.sha256(raw).hexdigest()
def sha(path):return digest(Path(path).read_bytes())
def write_exclusive(path,raw):
    with Path(path).open('xb') as f:
        f.write(raw);f.flush();os.fsync(f.fileno())


def source_identity():
    package=Path(marketworld.__file__).resolve().parent
    files=[[str(p.relative_to(package)).replace('\\','/'),sha(p)] for p in sorted(package.rglob('*')) if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc']
    return {'source_commit':SOURCE_COMMIT,'actual_package_file_count':len(files),'actual_package_tree_sha256':digest(canonical(files)),'changed_and_adapter_file_sha256':{name:sha(package/name) for name in SOURCE_PATHS},'driver_sha256':sha(Path(__file__)),'python_executable_sha256':sha(Path(sys.executable)),'python_version':sys.version,'platform':platform.platform(),'dependencies':{name:importlib.metadata.version(name) for name in ('pydantic','pydantic-core','zstandard')},'codec':'zstd-19','scope':'exact package files + actual interpreter and selected dependency versions; not full OS or build dependency file attestation'}


def prepare(root):
    root.mkdir(mode=0o700)
    source=source_identity();source_hash=digest(canonical(source))
    genesis=InitManifest.model_validate({'run_id':'fee-bound-opening-v2-once','seed':20261229,'duration_ticks':12,'equity_sample_interval_ticks':1,'fee_bps':5,'instruments':[{'instrument_id':'F01','name':'pure synthetic opening fixture','lot_size':1,'initial_price_ticks':1972}],'participants':[{'participant_id':'A','cash_minor':31567,'positions':{'F01':0}},{'participant_id':'B','cash_minor':100000,'positions':{'F01':7}}],'events':[{'event_id':'future-halt','event_type':'market.trading_halt','schema_version':1,'tick':10,'payload':{'instrument_id':'F01','halted':True,'reason':'synthetic opening fixture; never triggered'}}]})
    manifest=FeePolicyInitManifestV2(schema_version=2,fee_policy=ACCOUNT_CARRY_FEE_POLICY,genesis=genesis)
    edition=build_fee_execution_edition(manifest,economic_plan_sha256=ECONOMIC_FIXTURE_SHA,actual_source_sha256=source_hash)
    raw=canonical_manifest(manifest);ed=canonical_edition(edition)
    plan={'source_sha256':source_hash,'economic_fixture_sha256':ECONOMIC_FIXTURE_SHA,'manifest_sha256':digest(raw),'edition_sha256':digest(ed),'max_actual_geneses':1,'actual_market_windows':0,'actual_trades':0,'actual_wrong_digest_preflight_fail_before_destination':True,'legacy_actual_control':False,'ranking_eligible':False}
    write_exclusive(root/'source-identity.json',canonical(source));write_exclusive(root/'manifest.json',raw);write_exclusive(root/'edition.json',ed);write_exclusive(root/'preregistered.json',canonical(plan));print(json.dumps(plan,sort_keys=True))


def run(root,expected):
    plan=json.loads((root/'preregistered.json').read_bytes()); source=source_identity()
    assert expected==plan['edition_sha256'] and canonical(source)==(root/'source-identity.json').read_bytes() and digest(canonical(source))==plan['source_sha256']
    raw=(root/'manifest.json').read_bytes();ed=(root/'edition.json').read_bytes()
    assert digest(raw)==plan['manifest_sha256'] and digest(ed)==expected
    kw=dict(manifest_bytes=raw,edition_bytes=ed,expected_edition_sha256=expected,expected_economic_plan_sha256=ECONOMIC_FIXTURE_SHA,expected_actual_source_sha256=plan['source_sha256'])
    target=root/'opening.db'; wrong=root/'wrong-commitment.db'
    assert not target.exists() and not wrong.exists()
    try:initialize_fee_execution_v2(wrong,**{**kw,'expected_edition_sha256':'0'*64})
    except ValueError:pass
    else:raise AssertionError('wrong external commitment accepted')
    assert not wrong.exists() and not list(root.glob('wrong-commitment.db*'))
    genesis, bound=_verified_genesis(**kw)
    print('Wrong digest refused without destination; launching one approved physical opening.',flush=True)
    initial=initialize_fee_execution_v2(target,**kw)
    assert initial['verified'] and initial['version']==14 and initial['fee_execution_binding']==bound.fee_execution_binding.record()
    # Participant tokens are transient private values only: do not print or publish.
    assert set(initial['participant_tokens'])=={'A','B'}
    before=sha(target)
    with closing(_HybridReadStore(target)) as store:
        run=store.run_record(genesis.run_id);assert run['config']==RunManager._config_payload(bound)
        first=store.timeline_record(genesis.run_id,1);assert first['event_type']=='run_created' and first['payload']==RunManager._config_payload(bound)
        cp=store.latest_checkpoint(genesis.run_id);assert cp['valid'] and cp['tick']==0
        checkpoint=decode_checkpoint(cp['state_blob'],cp['compression'])['run_state']
        assert checkpoint['config']==_config_record(bound) and checkpoint['config_fingerprint']==config_fingerprint(bound)
        manager=RunManager(store);rec=manager.get_run(genesis.run_id);assert type(rec.config) is FeeBoundExperimentConfig and rec.config==bound and rec.current_tick==0
        rows=list(store.iter_timeline(genesis.run_id,include_trades=True)); types=[r['event_type'] for r in rows]
        assert types==['run_created','participant_registered','participant_registered','scenario_event_scheduled','start','checkpoint_created'] and all(r['tick']==0 and not r['trades'] for r in rows)
        assert store.verify_hash_chain(genesis.run_id)
        checkpoint_hash=cp['state_hash'].hex(); first_hash=first['event_hash'].hex(); checkpoint_compression=cp['compression']; checkpoint_schema=checkpoint['schema_version']
    after=verify_fee_execution_recovery(target,**kw);assert after['verified'] and after['current_tick']==0 and after['head_sequence']==initial['head_sequence']==6
    assert after['fee_execution_binding']==bound.fee_execution_binding.record() and sha(target)==before
    result={'scope':'one physical V14 Lab genesis, 2 participants, 1 scheduled but not triggered event, actual checkpoint and independent read-only recovery; no market windows, no trades','actual_genesis_count':1,'actual_market_windows':0,'actual_trades':0,'wrong_commitment_refused_before_destination':True,'source_sha256':plan['source_sha256'],'manifest_sha256':plan['manifest_sha256'],'edition_sha256':expected,'actual_run_created_event_hash':first_hash,'actual_checkpoint_hash':checkpoint_hash,'actual_checkpoint_configuration_fingerprint':checkpoint['config_fingerprint'],'actual_checkpoint_schema_version':checkpoint_schema,'actual_checkpoint_compression':checkpoint_compression,'actual_bound_config_recovered':True,'actual_durable_events':types,'actual_database_bytes':target.stat().st_size,'actual_database_sha256':before,'read_only_recovery_exact_unchanged_db':True,'recovery':after,'ranking_eligible':False}
    write_exclusive(root/'safe-result.json',canonical(result)+b'\n');print(json.dumps(result,sort_keys=True),flush=True)

if __name__=='__main__':
    os.umask(0o077);p=argparse.ArgumentParser();p.add_argument('mode',choices=('prepare','run'));p.add_argument('root',type=Path);p.add_argument('--expected');a=p.parse_args()
    if a.mode=='prepare':prepare(a.root.resolve())
    else:run(a.root.resolve(),a.expected)
