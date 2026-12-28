"""Pure entrypoint and record-contract checks with mocked I/O, no run/DB/market."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from unittest.mock import patch

from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, LEGACY_FEE_POLICY
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import _config_record, config_fingerprint
from marketworld.runs.experiment import (
    FeeBoundExperimentConfig, FeeExecutionBinding, bind_fee_execution_config,
)
from marketworld.storage.fee_execution_init import (
    _verify_genesis_records, initialize_fee_execution_v2, verify_fee_execution_recovery,
)
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition,
    canonical_manifest, manifest_to_config,
)
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest, _initialize_v10_from_config, initialize_v10
from legacy_reference import FIXTURE, canonical, reference, sha


class RecordingStore:
    """Synthetic records, not a database or real replay."""
    path = "not-a-real-file"

    def __init__(self, genesis, config):
        self.runs=[{"run_id": config.run_id, "config": copy.deepcopy(RunManager._config_payload(config)),"head_sequence":5}]
        self.participants=[]
        self.timeline=[]
        def event(kind,payload,response=None):
            self.timeline.append({"sequence":len(self.timeline)+1,"tick":0,"event_type":kind,"payload":copy.deepcopy(payload),"response":response})
        event("run_created",RunManager._config_payload(config))
        for item in genesis.participants:
            row={"participant_id":item.participant_id,"initial_cash_minor":item.cash_minor,"initial_positions":dict(item.positions),"scopes":list(item.scopes),"token_hash":b'\x01'*32}
            self.participants.append(row)
            event("participant_registered",{**row,"token_hash":row['token_hash'].hex()})
        for item in genesis.events:
            event("scenario_event_scheduled",item.model_dump())
        event("start",{}, {"status":"running"})
    def list_runs(self):return tuple(self.runs)
    def participants_for_run(self,_run_id):return tuple(self.participants)
    def timeline_record(self,_run_id,sequence,include_trades=True):return self.timeline[sequence-1] if 0<sequence<=len(self.timeline) else None


def main():
    old=json.loads((Path(__file__).parent/'legacy-reference.json').read_text()); assert reference()==old
    legacy=InitManifest.model_validate(FIXTURE)
    old_config=manifest_to_config(legacy)
    assert config_fingerprint(old_config)==old['config_fingerprint'] and 'fee_execution_binding' not in _config_record(old_config)
    # Opening declarations intentionally include an event and explicit initial participant assets.
    fixture=copy.deepcopy(FIXTURE)
    fixture['participants'][0]['positions']={'F01':7}
    fixture['events']=[{'event_id':'halt-fixture','event_type':'market.trading_halt','schema_version':1,'tick':10,'payload':{'instrument_id':'F01','halted':True,'reason':'fixture'}}]
    genesis=InitManifest.model_validate(fixture)
    v2=FeePolicyInitManifestV2(schema_version=2,fee_policy=ACCOUNT_CARRY_FEE_POLICY,genesis=genesis)
    manifest_bytes=canonical_manifest(v2); source=sha(b'fixture-source-not-attestation'); economic=old['known_plan_ids']['v2-scripted']
    edition=build_fee_execution_edition(v2,economic_plan_sha256=economic,actual_source_sha256=source);edition_bytes=canonical_edition(edition)
    kw=dict(manifest_bytes=manifest_bytes,edition_bytes=edition_bytes,expected_edition_sha256=sha(edition_bytes),expected_economic_plan_sha256=economic,expected_actual_source_sha256=source)
    checks=[]
    def refuses(name,fn):
        try:fn()
        except (ValueError,StorageError):checks.append(name)
        else:raise AssertionError('not refused: '+name)
    target=Path('do-not-create-fee-bound-fixture.sqlite3');assert not target.exists()
    with patch('marketworld.storage.fee_execution_init._initialize_v10_from_config',return_value={'mocked':True}) as mock:
        assert initialize_fee_execution_v2(target,**kw)=={'mocked':True}
        args,kwargs=mock.call_args
        passed_genesis=args[1];bound=kwargs['config']
        assert type(bound) is FeeBoundExperimentConfig and passed_genesis==genesis and kwargs['engine']=='v14-lab' and kwargs['codec']=='zstd-19'
        assert bound.fee_execution_binding.manifest_sha256==sha(manifest_bytes) and bound.fee_execution_binding.edition_sha256==sha(edition_bytes)
        assert bound.fee_policy==ACCOUNT_CARRY_FEE_POLICY
        assert passed_genesis is not genesis  # reparse immutable bytes, not caller object reference
        refuses('wrong_external_commitment_before_initializer',lambda:initialize_fee_execution_v2(target,**{**kw,'expected_edition_sha256':'0'*64}))
        assert mock.call_count==1
    unbound=manifest_to_config(v2)
    assert config_fingerprint(unbound)==edition.configuration_fingerprint
    assert config_fingerprint(bound)!=config_fingerprint(unbound)
    payload=RunManager._config_payload(bound)
    assert payload['fee_execution_binding']==bound.fee_execution_binding.record()
    assert _config_record(bound)['fee_execution_binding']==bound.fee_execution_binding.record()
    assert {k:v for k,v in payload.items() if k!='fee_execution_binding'}==RunManager._config_payload(unbound)
    assert bind_fee_execution_config(unbound,FeeExecutionBinding.from_record(payload['fee_execution_binding']))==bound
    assert RunManager._matches_config_payload(bound,payload)
    assert not RunManager._matches_config_payload(bound,{**payload,'fee_bps':5.0})
    with patch('marketworld.storage.v10_init._initialize_v10_from_config',return_value={'mocked-legacy':True}) as mock:
        assert initialize_v10(target,legacy)=={'mocked-legacy':True}
        assert mock.call_args.kwargs['config']==old_config
        refuses('old_initializer_v2_envelope',lambda:initialize_v10(target,v2))
        refuses('old_initializer_out_of_band_carry',lambda:initialize_v10(target,legacy,research_fee_policy=ACCOUNT_CARRY_FEE_POLICY,engine='v14-lab'))
        assert mock.call_count==1
    # Real staging preflight on mutated detached genesis, with destination mocked: must refuse before IO.
    changed=genesis.model_copy(deep=True);changed.participants[0].cash_minor+=1
    changed_event=genesis.model_copy(deep=True);changed_event.events[0].payload['reason']='mutated'
    with patch('marketworld.storage.v10_init._destination') as destination:
        refuses('detached_participant_genesis_mutation',lambda:_initialize_v10_from_config(target,changed,config=bound,codec='zstd-19',engine='v14-lab'))
        refuses('detached_event_genesis_mutation',lambda:_initialize_v10_from_config(target,changed_event,config=bound,codec='zstd-19',engine='v14-lab'))
        refuses('bound_wrong_engine',lambda:_initialize_v10_from_config(target,genesis,config=bound,codec='zstd-19',engine='v10'))
        refuses('unbound_carry_shared_staging',lambda:_initialize_v10_from_config(target,genesis,config=unbound,codec='zstd-19',engine='v14-lab'))
        assert destination.call_count==0
    with patch('marketworld.storage.fee_execution_init._verify_bound_database',return_value={'mocked-recovery':True}) as recovery:
        assert verify_fee_execution_recovery(target,**kw)=={'mocked-recovery':True}
        assert recovery.call_args.args[1:]==(genesis,bound)
        refuses('wrong_external_source_before_recovery',lambda:verify_fee_execution_recovery(target,**{**kw,'expected_actual_source_sha256':'1'*64}))
        assert recovery.call_count==1
    f=RecordingStore(genesis,bound)
    assert _verify_genesis_records(f,genesis,bound)==4
    for name,mutator in (
        ('persisted_config_missing_binding',lambda f:f.runs[0]['config'].pop('fee_execution_binding')),
        ('persisted_config_changed_edition',lambda f:f.runs[0]['config']['fee_execution_binding'].__setitem__('edition_sha256','0'*64)),
        ('first_event_changed_manifest',lambda f:f.timeline[0]['payload']['fee_execution_binding'].__setitem__('manifest_sha256','0'*64)),
        ('first_event_float_rate',lambda f:f.timeline[0]['payload'].__setitem__('fee_bps',5.0)),
        ('opening_participant_float_cash',lambda f:f.timeline[1]['payload'].__setitem__('initial_cash_minor',31567.0)),
        ('participant_cash_changed',lambda f:f.participants[0].__setitem__('initial_cash_minor',1)),
        ('participant_event_changed',lambda f:f.timeline[1]['payload'].__setitem__('initial_positions',{})),
        ('scenario_event_changed',lambda f:f.timeline[2]['payload']['payload'].__setitem__('reason','changed')),
        ('start_not_admitted',lambda f:f.timeline[3].__setitem__('response',{'status':'paused'})),
        ('extra_run',lambda f:f.runs.append(copy.deepcopy(f.runs[0]))),
    ):
        f=RecordingStore(genesis,bound);mutator(f)
        refuses(name,lambda f=f:_verify_genesis_records(f,genesis,bound))
    refuses('mixed_legacy_binding',lambda:bind_fee_execution_config(old_config,bound.fee_execution_binding))
    for name,override in [('legacy_policy_with_binding',{'fee_policy':LEGACY_FEE_POLICY}),('missing_policy_with_binding',{}),('float_bound_version',{'fee_execution_binding':{**payload['fee_execution_binding'],'schema_version':2.0}}),('null_bound_record',{'fee_execution_binding':None}),('coerced_fee_rate',{'fee_bps':'5'}),('unknown_bound_config_field',{'unrecognized':1})]:
        f=RecordingStore(genesis,bound)
        if name=='missing_policy_with_binding':f.runs[0]['config'].pop('fee_policy')
        else:f.runs[0]['config'].update(override)
        with patch.object(f,'participants_for_run',side_effect=AssertionError('mixed record reached replay')) as calls:
            refuses(name,lambda f=f:RunManager(f))
            assert not calls.called
    assert not target.exists()
    print(json.dumps({'scope':'pure/mocked source entrypoint and synthetic record validation only; NO actual persistence, database, checkpoint or market opened','legacy_exact_reference':old,'legacy_default_payload_preserved':True,'v2_entrypoint_same_verified_immutable_genesis_and_recovery_config':True,'bound_run_created_and_checkpoint_record_include_exact_commitments':True,'unbound_economic_config_fingerprint':edition.configuration_fingerprint,'bound_genesis_config_fingerprint':config_fingerprint(bound),'manifest_sha256':bound.fee_execution_binding.manifest_sha256,'edition_sha256':bound.fee_execution_binding.edition_sha256,'pre_io_mixed_or_tampered_rejections':checks,'ranking_eligible':False},sort_keys=True))

if __name__=='__main__':main()
