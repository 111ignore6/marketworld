"""One fixed Windows bound carry positive-fill gate, no simulated market season."""
from __future__ import annotations
import hashlib,json,pathlib,platform,sys
from contextlib import closing
from dataclasses import asdict
from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2
from marketworld.market.models import Side
from marketworld.participants.service import RunManager, ParticipantPrincipal
from marketworld.participants.bound_fee_live_projection import BoundFeeLiveProjection
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,_config_record,config_fingerprint,decode_checkpoint
from marketworld.storage.fee_execution_init import PreparedFeeExecution,initialize_fee_execution_v2,verify_fee_execution_recovery
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager,seal_hybrid_hot
from marketworld.storage.sqlite import StorageError

def sha(raw):return hashlib.sha256(raw).hexdigest()
def read(p):return json.loads(pathlib.Path(p).read_bytes())
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def require(x,msg):
 if not x:raise AssertionError(msg)
def denied(fn):
 try:fn()
 except (PermissionError,ValueError,StorageError):return True
 return False

harness,preflight,out=map(pathlib.Path,sys.argv[1:]);plan=read(harness/'preregistered.json');proof=read(preflight)
require(platform.system()=='Windows' and sys.version_info[:3]==(3,12,10),'wrong native runtime')
require(proof['all_raw_source_wheel_installed_equal'] and proof['all_locked_versions_installed'] and proof['verified_source_sha256']==plan['source_sha256'] and proof['source_package_files_checked']==288,'native provenance not admitted')
require(sha((harness/'source-identity.json').read_bytes())==plan['source_sha256'],'source identity mismatch')
identity=read(harness/'source-identity.json');require(sha(pathlib.Path(__file__).read_bytes())==identity['driver_sha256'],'driver changed')
raw=(harness/'manifest.json').read_bytes();ed=(harness/'edition.json').read_bytes();spec=(harness/'action-plan.json').read_bytes()
require(sha(raw)==plan['manifest_sha256'] and sha(ed)==plan['edition_sha256'] and sha(spec)==plan['economic_fixture_sha256'],'frozen inputs differ')
kw=dict(manifest_bytes=raw,edition_bytes=ed,expected_edition_sha256=plan['edition_sha256'],expected_economic_plan_sha256=plan['economic_fixture_sha256'],expected_actual_source_sha256=plan['source_sha256'])
context=PreparedFeeExecution(**kw);run_id=context.config.run_id
require(context.config.fee_policy=='account-carry-fee-v1' and context.config.fee_bps==5,'wrong actual policy')
require(not out.exists(),'one-use already exists');out.mkdir();db=out/'bound-positive.db';wrong=out/'wrong.db'
require(denied(lambda:initialize_fee_execution_v2(wrong,**{**kw,'expected_edition_sha256':'0'*64})) and not wrong.exists(),'wrong external commitment accepted')
print('PHASE_PREINIT_WRONG_DIGEST_DENIED',flush=True)
print('PHASE_ACTUAL_GENESIS_START',flush=True)
initial=initialize_fee_execution_v2(db,**kw);require(initial['verified'] and initial['version']==14 and initial['head_sequence']==6,'bound genesis invalid')
require(initial['fee_execution_binding']==context.config.fee_execution_binding.record(),'bound genesis binding differs')
# Actual tokens are transient in this process only; never print/export them.
print('PHASE_ACTUAL_GENESIS_COMPLETE',flush=True)
tokens=initial['participant_tokens'];require(set(tokens)=={'A','B','C'},'opening participant set differs')
actions=[]; live_pages=[]; frozen_bytes=[]; live_denials={}
def head(m):return m._store.timeline_head_sequence(run_id)
with open_hybrid_manager(db,checkpoint_layout=RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,checkpoint_interval_events=None) as m:
 require(m.get_run(run_id).config==context.config,'opened committed config differs')
 ps={name:m.authenticate(run_id,tok) for name,tok in tokens.items()}
 projections={pid:BoundFeeLiveProjection(m,context,ps[pid]) for pid in ('A','B')}
 def cut(seq,tick,revision):
  run=m.get_run(run_id);record=m._store.timeline_record(run_id,seq,include_trades=False)
  require(head(m)==seq and run.current_tick==tick and run.market_revision==revision,'predeclared actual live durable cut differs')
  return dict(expected_tick=tick,expected_head_sequence=seq,expected_head_sha256=record['event_hash'].hex(),expected_market_revision=revision)
 def freeze(pid,coord,cursor=(1,0),limit=1):
  obj=projections[pid].freeze_own_cut(ps[pid],cursor_sequence=cursor[0],cursor_trade_index=cursor[1],limit=limit,**coord)
  require(obj.verify() and 'participant_id' not in obj.own_wire(),'own immutable cut invalid or identity leaked')
  before=canonical(obj.own_wire());live_pages.append((pid,limit,obj));frozen_bytes.append(before)
  return obj
 def unchanged():
  require(all(obj.verify() and canonical(obj.own_wire())==raw for (_,_,obj),raw in zip(live_pages,frozen_bytes,strict=True)),'a previously frozen actual fee page changed')
 c6=cut(6,0,0);z=freeze('A',c6);require(not z.receipts and z.next_cursor==(7,0),'opening cash receipt cursor differs')
 live_denials['other_principal']=denied(lambda:projections['A'].freeze_own_cut(ps['B'],cursor_sequence=1,cursor_trade_index=0,**c6))
 live_denials['forged_principal']=denied(lambda:projections['A'].freeze_own_cut(ParticipantPrincipal(ps['A'].run_id,'A',ps['A'].scopes),cursor_sequence=1,cursor_trade_index=0,**c6))
 live_denials['trading_only']=denied(lambda:BoundFeeLiveProjection(m,context,ps['C']))
 def order(pid,oid,sym,side,px,qty,expected,expected_seq,expected_trades=()):
  r=m.submit_order(ps[pid],oid,oid,sym,Side(side),px,qty)
  actual=[(t.instrument_id,t.buyer_id,t.seller_id,t.price_ticks,t.quantity,t.buy_order_id,t.sell_order_id) for t in r.trades]
  require(r.accepted is expected and tuple(actual)==tuple(expected_trades) and head(m)==expected_seq,'actual submit result or durable sequence differs')
  actions.append({'sequence':head(m),'id':oid,'accepted':r.accepted,'error_code':r.error_code,'trades':actual})
  return r
 m.advance_run(run_id,1);require(head(m)==7,'tick1 durable sequence differs')
 order('B','b1','F01','sell',1972,2,True,8)
 order('C','c1','F01','sell',1972,2,True,9)
 order('A','a1','F01','buy',1972,3,True,10,[('F01','A','B',1972,2,'a1','b1'),('F01','A','C',1972,1,'a1','c1')])
 c10=cut(10,1,3)
 a1=freeze('A',c10);a2=freeze('A',c10,a1.next_cursor);b1=freeze('B',c10)
 require(a1.next_cursor==(10,1) and a2.next_cursor==(11,0) and b1.next_cursor==(11,0) and a1.cut_identity_sha256==a2.cut_identity_sha256 and a1.cut_sha256!=a2.cut_sha256,'first actual cut cursor/page identity differs')
 require(a1.own_cumulative_paid_fee_minor==2 and a1.own_fee_remainder==9580 and a1.own_cash_minor==94082,'first actual paid cut differs')
 live_denials['wrong_revision']=denied(lambda:projections['A'].freeze_own_cut(ps['A'],cursor_sequence=1,cursor_trade_index=0,**{**c10,'expected_market_revision':2}))
 live_denials['wrong_hash']=denied(lambda:projections['A'].freeze_own_cut(ps['A'],cursor_sequence=1,cursor_trade_index=0,**{**c10,'expected_head_sha256':'0'*64}))
 live_denials['bad_trade_index']=denied(lambda:projections['A'].freeze_own_cut(ps['A'],cursor_sequence=10,cursor_trade_index=99,**c10))
 unchanged()
 r=m.cancel_order(ps['C'],'cancel-c1','c1');require(r.accepted and r.remaining_quantity==1 and r.released_cash_minor==0 and head(m)==11,'partial sell cancel differs');actions.append({'sequence':head(m),'id':'cancel-c1','accepted':True,'cancel_remaining':r.remaining_quantity,'released_cash_minor':r.released_cash_minor})
 require(m.checkpoint_run(run_id)==12,'tick1 checkpoint differs')
 c12=cut(12,1,4);freeze('A',c12,(11,0));freeze('B',c12,(11,0));unchanged()
 live_denials['stale_cut']=denied(lambda:projections['A'].freeze_own_cut(ps['A'],cursor_sequence=1,cursor_trade_index=0,**c10))
 print('PHASE_TICK1_CHECKPOINT_COMPLETE',flush=True)
 m.advance_run(run_id,2);require(head(m)==13,'tick2 durable sequence differs')
 order('A','a2','F02','sell',1000,1,True,14)
 order('B','b2','F02','buy',1000,1,True,15,[('F02','B','A',1000,1,'b2','a2')])
 c15=cut(15,2,6);a3=freeze('A',c15,(13,0));b2=freeze('B',c15,(13,0))
 require(a3.next_cursor==(16,0) and a3.own_fee_remainder==4580 and a3.own_cumulative_paid_fee_minor==3 and a3.receipts[0].passive and b2.own_cumulative_paid_fee_minor==2,'opposite passive actual paid cut differs')
 unchanged()
 order('A','a3','F01','buy',1900,2,True,16)
 order('B','reserve-b','F01','buy',1800,1,True,17)
 r=m.cancel_order(ps['B'],'cancel-b-reserve','reserve-b');require(r.accepted and r.remaining_quantity==1 and r.released_cash_minor==1801 and head(m)==18,'cash reservation cancellation differs');actions.append({'sequence':head(m),'id':'cancel-b-reserve','accepted':True,'cancel_remaining':r.remaining_quantity,'released_cash_minor':r.released_cash_minor})
 r=order('C','bad','F01','buy',1972,999,False,19);require(r.error_code=='insufficientfundserror','rejection was not insufficient funds')
 require(m.checkpoint_run(run_id)==20,'final checkpoint differs')
 c20=cut(20,2,9);a4=freeze('A',c20,(16,0));b3=freeze('B',c20,(16,0));unchanged()
 require(a4.next_cursor==(21,0) and not a4.receipts and a4.reserved_cash_minor==3802 and a4.own_cash_minor==95081 and a4.available_cash_minor==91279,'final live own reservation or cursor differs')
 require(len(live_pages)==10 and len(live_denials)==7 and all(live_denials.values()),'live scope/revision denial or page count failed')
 print('PHASE_LIVE_FEE_CUTS_FROZEN',flush=True)
 head_sequence=head(m)
 require(head_sequence==20 and m.get_run(run_id).current_tick==2,'unexpected logical ticks/head')
 print('PHASE_TICK2_CHECKPOINT_COMPLETE',flush=True)
# Offline same one database: seal actual durable action suffix, then read-only trace.
seal_hybrid_hot(db,run_id,through_sequence=head_sequence,codec='zstd-19')
print('PHASE_SEALED_SUFFIX',flush=True)
before=sha(db.read_bytes())
recovery=verify_fee_execution_recovery(db,**kw)
require(recovery['verified'] and recovery['current_tick']==2 and recovery['head_sequence']==20,'bound actual read-only recovery differs')
with FeeSettlementTraceV2(db,context) as trace:
 require(trace.head_sequence==20 and trace.identity.fee_execution_binding==context.config.fee_execution_binding,'fixed trace identity differs')
 cuts={cut.sequence:cut for cut in trace.iter_cuts((6,9,10,11,12,15,16,17,18,19,20))}
 live_results=[]
 for (pid,limit,obj),raw_page in zip(live_pages,frozen_bytes,strict=True):
  require(obj.verify() and canonical(obj.own_wire())==raw_page,'frozen page mutated after writer closure')
  offline_cut=cuts[obj.head_sequence];acc=next(a for a in offline_cut.accounts if a.account_id==pid)
  require(obj.head_sha256==offline_cut.event_hash_sha256 and obj.current_tick==offline_cut.tick and obj.fee_execution_binding==offline_cut.fee_execution_binding and obj.fee_policy==offline_cut.fee_policy and obj.fee_bps==offline_cut.fee_bps and obj.fee_denominator==offline_cut.fee_denominator,'live versus independent cut identity differs')
  require((obj.own_cash_minor,obj.reserved_cash_minor,obj.available_cash_minor,obj.own_fee_remainder,obj.own_cumulative_paid_fee_minor)==(acc.cash_minor,acc.reserved_cash_minor,acc.cash_minor-acc.reserved_cash_minor,acc.fee_remainder,acc.cumulative_paid_fee_minor),'live versus sealed independent own account differs')
  offline_page=trace.private_fee_receipts(tokens[pid],sequence=obj.request_cursor[0],trade_index=obj.request_cursor[1],limit=limit,through_sequence=obj.head_sequence,expected_snapshot_head_sha256=trace.head_sha256)
  require(obj.receipts==offline_page.receipts and obj.has_more==offline_page.has_more and obj.next_cursor==(offline_page.next_sequence,offline_page.next_trade_index),'live versus sealed independent exact own cursor or receipts differ')
  live_results.append({'principal':pid,'page':obj.own_wire(),'frozen_page_sha256':sha(raw_page),'exact_sealed_independent_match':True})
 print('PHASE_LIVE_SEALED_EXACT_PARITY',flush=True)
 final=cuts[20];actual_accounts={a.account_id:[a.cash_minor,list(a.positions),a.fee_remainder,a.cumulative_paid_fee_minor,a.cumulative_turnover_minor,a.reserved_cash_minor,list(a.reserved_positions)] for a in final.accounts}
 # JSON normalization compares nonzero inventory and exact reserves.
 expected_accounts={'A':[95081,[['F01',3],['F02',9]],4580,3,6916,3802,[]],'B':[102942,[['F01',8],['F02',1]],4720,2,4944,0,[]],'C':[101972,[['F01',5],['F02',5]],9860,0,1972,0,[]]}
 require(canonical(actual_accounts)==canonical(expected_accounts),'fee/cash/holdings/remaining reservations differ')
 require(final.system_fee_revenue_minor==5 and final.trade_count==3 and final.journal_entries==6 and final.last_settlement_cursor==(15,0),'actual paid fees/trades/journal differ')
 def account(cut,pid):return next(x for x in cut.accounts if x.account_id==pid)
 require(cuts[6].trade_count==0 and cuts[9].trade_count==0 and cuts[10].trade_count==2 and cuts[10].system_fee_revenue_minor==3 and account(cuts[10],'C').reserved_positions==(('F01',1),) and account(cuts[11],'C').reserved_positions==() and account(cuts[17],'B').reserved_cash_minor==1801 and account(cuts[18],'B').reserved_cash_minor==0 and cuts[18].accounts==cuts[19].accounts and cuts[18].system_fee_revenue_minor==cuts[19].system_fee_revenue_minor==5 and cuts[19].accounts==cuts[20].accounts,'cut-level passive/cancel/reject settlement differs')
 p1=trace.private_fee_receipts(tokens['A'],limit=1);require(p1.has_more and (p1.next_sequence,p1.next_trade_index)==(10,1),'first actual private fee cursor differs')
 args=dict(through_sequence=p1.through_sequence,expected_snapshot_head_sha256=p1.snapshot_head_sha256)
 p2=trace.private_fee_receipts(tokens['A'],sequence=p1.next_sequence,trade_index=p1.next_trade_index,limit=1,**args);require(p2.has_more and (p2.next_sequence,p2.next_trade_index)==(15,0),'second actual fee cursor differs')
 p3=trace.private_fee_receipts(tokens['A'],sequence=p2.next_sequence,trade_index=p2.next_trade_index,limit=1,**args);require(not p3.has_more and (p3.next_sequence,p3.next_trade_index)==(21,0),'terminal actual fee cursor differs')
 A=[p1.receipts[0],p2.receipts[0],p3.receipts[0]];B=trace.private_fee_receipts(tokens['B']).receipts
 def own(v):return [(x.sequence,x.trade_index,x.side,x.instrument_id,x.quantity,x.price_ticks,x.paid_fee_minor,x.remainder_before,x.remainder_after,x.passive) for x in v]
 require(own(A)==[(10,0,'buy','F01',2,1972,1,0,9720,False),(10,1,'buy','F01',1,1972,1,9720,9580,False),(15,0,'sell','F02',1,1000,1,9580,4580,True)],'A exact actual ordered receipts differ')
 require(own(B)==[(10,0,'sell','F01',2,1972,1,0,9720,True),(15,0,'buy','F02',1,1000,1,9720,4720,False)],'B exact actual own fee receipts differ')
 scopes={'wrong_token':denied(lambda:trace.private_fee_receipts('invalid-token')),'C_trading_only':denied(lambda:trace.private_fee_receipts(tokens['C'])),'continuation_no_head':denied(lambda:trace.private_fee_receipts(tokens['A'],sequence=10,trade_index=1,limit=1)),'wrong_head':denied(lambda:trace.private_fee_receipts(tokens['A'],sequence=10,trade_index=1,limit=1,through_sequence=20,expected_snapshot_head_sha256='0'*64)),'future_cursor':denied(lambda:trace.private_fee_receipts(tokens['A'],sequence=22,**args)),'bad_trade_index':denied(lambda:trace.private_fee_receipts(tokens['A'],sequence=10,trade_index=99,**args))}
 require(all(scopes.values()),'private fee scope or cursor gate failed')
 trace_identity=asdict(trace.identity);cut_results=[asdict(cuts[s]) for s in sorted(cuts)]
with closing(_HybridReadStore(db)) as store:
 require(store.verify_hash_chain(run_id),'actual durable chain fails after seal')
 cp=store.latest_checkpoint(run_id);require(cp['valid'] and cp['sequence']==20 and cp['tick']==2,'actual checkpoint differs')
 checkpoint=decode_checkpoint(cp['state_blob'],cp['compression'])['run_state'];require(checkpoint['config']==_config_record(context.config) and checkpoint['config_fingerprint']==config_fingerprint(context.config),'actual checkpoint bound configuration differs')
 normalized=[]
 for row in store.iter_checkpoint_journal_trade_rows(run_id,20):normalized.append(list(row))
 require(len(normalized)==3 and [(x[1],x[2]) for x in normalized]==[(10,0),(10,1),(15,0)],'actual normalized indices differ')
 checkpoint_info={'sequence':cp['sequence'],'tick':cp['tick'],'hash':cp['state_hash'].hex(),'schema_version':checkpoint['schema_version'],'compression':cp['compression'],'bound_config_fingerprint':checkpoint['config_fingerprint']}
require(sha(db.read_bytes())==before,'read-only audit changed actual DB')
result={'scope':'one actual native Windows bound V14 Lab point-in-time live projection manual ledger; 2 logical advances, 2 instruments, 3 principals, 3 real trades/6 legs; no economic season or HTTP market','actual_genesis_count':1,'actual_trade_count':3,'actual_logical_advances':2,'actual_full_market':False,'wrong_external_digest_no_destination':True,'data_sha256':before,'database_bytes':db.stat().st_size,'source_sha256':plan['source_sha256'],'manifest_sha256':plan['manifest_sha256'],'edition_sha256':plan['edition_sha256'],'fixed_trace_identity':trace_identity,'actual_durable_normalized_rows':normalized,'actual_actions':actions,'actual_checkpoints':checkpoint_info,'actual_independent_cuts':cut_results,'actual_own_fee_receipts_A':[asdict(x) for x in A],'actual_own_fee_receipts_B':[asdict(x) for x in B],'actual_fee_pool_minor':5,'actual_scoped_cursor_denials':scopes,'actual_read_only_recovery':recovery,'actual_cash_holdings_reserve_reconciled':True,'actual_db_unchanged_after_audit':True,'ranking_eligible':False,'score_eligible':False,'participant_http_exercised':False,'live_own_pages':live_results,'live_denials':live_denials,'live_frozen_pages_unchanged':True,'live_vs_sealed_exact_match':True}
with (out/'safe-summary.json').open('xb') as f:f.write(canonical(result)+b'\n')
print('Bound native positive actual settlement and read-only fee/cursor checks verified; no full season.')
