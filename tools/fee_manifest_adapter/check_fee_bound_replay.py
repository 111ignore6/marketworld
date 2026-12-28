"""Pure/synthetic record checks; intercept actual replay constructor, no market."""
import copy,json
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, LEGACY_FEE_POLICY
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.runs.experiment import FeeBoundExperimentConfig, RunStatus
from marketworld.scenarios import continuous_history as h, intraday_audit as t
from marketworld.scenarios.fee_replay_context import replayed_fee_state_sha256
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.fee_policy_manifest import FeePolicyInitManifestV2,build_fee_execution_edition,canonical_edition,canonical_manifest,manifest_to_config
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest
from legacy_reference import FIXTURE,reference,sha
from check_bound_genesis import RecordingStore
class FakeStore(RecordingStore):
    chain_ok=True
    def run_record(self,run_id):return self.runs[0] if self.runs[0]['run_id']==run_id else None
    def verify_hash_chain(self,run_id):return self.chain_ok
class ConstructorIntercept(Exception):pass

def main():
    old=json.loads((Path(__file__).parent/'legacy-reference.json').read_text());assert reference()==old
    fixture=copy.deepcopy(FIXTURE);fixture['duration_ticks']=125
    fixture['participants']=[{'participant_id':'E','cash_minor':31567},{'participant_id':'B','cash_minor':100000,'positions':{'F01':7}}]
    manifest=InitManifest.model_validate(fixture);source=sha(b'fixture-source-not-attestation');economic=sha(b'fixture-history-bound-profile-v2')
    def ctx(m):
        v2=FeePolicyInitManifestV2(schema_version=2,fee_policy=ACCOUNT_CARRY_FEE_POLICY,genesis=m)
        raw=canonical_manifest(v2);ed=canonical_edition(build_fee_execution_edition(v2,economic_plan_sha256=economic,actual_source_sha256=source))
        return PreparedFeeExecution(raw,ed,sha(ed),economic,source)
    context=ctx(manifest);config=context.config
    assert type(config) is FeeBoundExperimentConfig and config.fee_policy==ACCOUNT_CARRY_FEE_POLICY
    try:context.manifest_bytes=b'altered'
    except FrozenInstanceError:pass
    else:raise AssertionError('mutable context')
    detached=context.genesis();detached.participants[0].cash_minor=1
    assert context.genesis()==manifest and context.genesis() is not manifest
    store=FakeStore(manifest,config);assert context.verify_store_opening(store)==4
    legacy=manifest_to_config(manifest);oldstore=FakeStore(manifest,legacy);assert legacy.fee_policy==LEGACY_FEE_POLICY
    def H(s=store,c=context,e='E'):return h.audit_fee_bound_continuous_prefix(s,c,e)
    def T(s=store,c=context,e='E',d='1'*64):return t.audit_fee_bound_market_tape(s,c,e,path=Path('do-not-open-tape'),expected_digest=d)
    def capture(cfg):
        assert cfg is config
        raise ConstructorIntercept
    for module,fn in ((h,H),(t,T)):
        with patch.object(module,'ExperimentRun',side_effect=capture) as mk:
            try:fn()
            except ConstructorIntercept:pass
            else:raise AssertionError('constructor not intercepted')
            assert mk.call_count==1
    mock_prefix=h.PrefixAudit([],{},4,'2'*64,'3'*64)
    with patch.object(h,'_audit_continuous_prefix_worker',return_value=(mock_prefix,'4'*64)) as worker:
        result=H();assert result.prefix is mock_prefix and result.fee_execution_binding==config.fee_execution_binding and result.bound_config_fingerprint==config_fingerprint(config) and result.replayed_fee_state_sha256=='4'*64
        assert worker.call_args.args[2] is config and worker.call_args.kwargs=={'replay':True}
    with patch.object(t,'_audit_market_tape_worker',return_value=('3'*64,'4'*64)) as worker:
        result=T();assert result.fee_execution_binding==config.fee_execution_binding and result.bound_config_fingerprint==config_fingerprint(config) and result.market_windows==4 and result.terminal_replayed_fee_state_sha256=='4'*64
        assert worker.call_args.args[2] is config and worker.call_args.kwargs['offset']==120 and worker.call_args.kwargs['market_windows']==4 and worker.call_args.kwargs['decision_stride']==4
    with patch.object(h,'_audit_continuous_prefix_worker',return_value=(mock_prefix,None)) as worker:
        assert h.audit_continuous_prefix(oldstore,manifest,'E',replay=False) is mock_prefix
        assert worker.call_args.args[2]==legacy and worker.call_args.kwargs=={'replay':False}
    with patch.object(t,'_audit_market_tape_worker',return_value=(None,None)) as worker:
        assert t.audit_market_tape(oldstore,manifest,'E',path=Path('do-not-open-tape'),expected_digest='1'*64,offset=120,market_windows=4) is None
        assert worker.call_args.args[2]==legacy
    denied=[]
    def refuse(name,fn):
        try:fn()
        except (ValueError,StorageError):denied.append(name)
        else:raise AssertionError('unexpected admission: '+name)
    with patch.object(h,'ExperimentRun',side_effect=AssertionError('history market reached')) as h_ctor,patch.object(t,'ExperimentRun',side_effect=AssertionError('tape market reached')) as t_ctor:
        refuse('legacy_history_bound_store',lambda:h.audit_continuous_prefix(store,manifest,'E'))
        refuse('legacy_tape_bound_store',lambda:t.audit_market_tape(store,manifest,'E',offset=120,path=Path('do-not-open-tape'),expected_digest='1'*64,market_windows=4))
        for suffix,fn in [('history',H),('tape',T)]:
            refuse(suffix+'_old_store',lambda:fn(oldstore));refuse(suffix+'_naked_manifest',lambda:fn(store,manifest))
            wrong=FakeStore(manifest,config);wrong.runs[0]['config']['fee_execution_binding']['edition_sha256']='0'*64
            refuse(suffix+'_changed_table_edition',lambda:fn(wrong))
            wrong=FakeStore(manifest,config);wrong.timeline[0]['payload']['fee_execution_binding']['manifest_sha256']='0'*64
            refuse(suffix+'_changed_first_event_manifest',lambda:fn(wrong))
            wrong=FakeStore(manifest,config);wrong.participants[0]['initial_cash_minor']=1
            refuse(suffix+'_changed_opening_assets',lambda:fn(wrong))
            wrong=FakeStore(manifest,config);wrong.chain_ok=False
            refuse(suffix+'_bad_chain',lambda:fn(wrong))
            e=copy.deepcopy(fixture);e['events']=[{'event_id':'future','event_type':'market.trading_halt','tick':124,'payload':{'instrument_id':'F01','halted':True,'reason':'invalid continuous opening'}}]
            refuse(suffix+'_opening_events_not_allowed',lambda:fn(store,ctx(InitManifest.model_validate(e))))
            stocks=manifest.model_copy(deep=True);stocks.participants[0].positions={'F01':1}
            refuse(suffix+'_entrant_not_cash_only',lambda:fn(store,ctx(stocks)))
        duration=manifest.model_copy(deep=True);duration.duration_ticks=127
        refuse('history_incomplete_stride',lambda:H(store,ctx(duration)));refuse('tape_incomplete_stride',lambda:T(store,ctx(duration)));refuse('tape_wrong_digest_format',lambda:T(d='bad'))
        assert h_ctor.call_count==t_ctor.call_count==0
    with patch.object(h,'_audit_continuous_prefix_worker',return_value=(mock_prefix,None)):refuse('history_missing_fee_state',H)
    with patch.object(t,'_audit_market_tape_worker',return_value=(None,'4'*64)):refuse('tape_missing_state',T)
    fake_manager=SimpleNamespace(get_run=lambda _:SimpleNamespace(status=RunStatus.RUNNING,current_tick=0,config=config),_store=store,advance_run=lambda *_:(_ for _ in ()).throw(AssertionError('legacy carry advanced')))
    days=[SimpleNamespace(day=d,window=0) for d in range(-120,0)]
    refuse('legacy_writer_carry_before_advance',lambda:h.execute_continuous_history(fake_manager,manifest,'E',days,[],{},maker_policy='inventory-v1',group_traders=1,sentiment=None,industries={},enable_public_sentiment=False,check_budget=lambda:None))
    fee_run=SimpleNamespace(config=config,current_tick=120,_market=SimpleNamespace(fee_revenue_minor=4),account=lambda pid:SimpleNamespace(fee_remainder={'E':0,'B':987}[pid]))
    d1=replayed_fee_state_sha256(fee_run,['E','B']);assert d1==replayed_fee_state_sha256(fee_run,['B','E']);fee_run._market.fee_revenue_minor=5;assert d1!=replayed_fee_state_sha256(fee_run,['E','B']);fee_run.config=legacy
    refuse('legacy_fee_digest',lambda:replayed_fee_state_sha256(fee_run,['E','B']))
    assert not Path('do-not-open-tape').exists()
    print(json.dumps({'scope':'pure/synthetic store and actual replay constructor intercepted; NO market, replay run, database, quote file or fee settlement','legacy_exact_reference':old,'legacy_result_types_preserved':True,'immutable_context_fresh_genesis':True,'history_and_tape_exact_bound_config_at_actual_constructor':True,'bound_config_fingerprint':config_fingerprint(config),'bound_tape_120_history_stride4_duration_derived':True,'legacy_writer_carry_rejected_before_advance':True,'negative_cases_rejected':denied,'fee_state_digest_fixture_only':True,'ranking_eligible':False},sort_keys=True))
if __name__=='__main__':main()
