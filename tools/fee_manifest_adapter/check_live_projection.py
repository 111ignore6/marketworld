"""Pure fake writer/journal source checks: no live market, DB, HTTP or engine replay."""
from __future__ import annotations
import copy,hashlib,json
from contextlib import contextmanager
from dataclasses import replace
from threading import RLock
from types import SimpleNamespace
from unittest.mock import patch
from marketworld.market.accounting import AccountState,JournalEntry,JournalPosting,_CompactJournal
from marketworld.participants import bound_fee_live_projection as live
from marketworld.participants.service import ParticipantPrincipal,RunManager
from marketworld.runs.experiment import RunStatus
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.fee_policy_manifest import FeePolicyInitManifestV2,build_fee_execution_edition,canonical_manifest,canonical_edition
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest
from marketworld.storage.wire_schema import TRADES

def sha(raw):return hashlib.sha256(raw).hexdigest()
class FakeWriter:
 def __init__(self,context):
  self._connection=SimpleNamespace(in_transaction=False);self._group_active=False;self.context=context;self.rows=[];self.participants=[];self.fills={};self.scan_starts=[];self.corrupt=False
  self.append('run_created',RunManager._config_payload(context.config))
  for p in context.genesis().participants:
   rec={'participant_id':p.participant_id,'initial_cash_minor':p.cash_minor,'initial_positions':p.positions,'scopes':p.scopes,'token_hash':b'\x01'*32};self.participants.append(rec)
   self.append('participant_registered',{**rec,'token_hash':rec['token_hash'].hex()})
  self.append('start',{},response={'status':'running'});self.append('checkpoint_created',{})
 def append(self,kind,payload,tick=0,pid=None,aid=None,accepted=None,trades=(),response=None):
  seq=len(self.rows)+1;eh=hashlib.sha256(('event-'+str(seq)).encode()).digest();prev=self.rows[-1]['event_hash'] if self.rows else None
  self.rows.append(dict(sequence=seq,tick=tick,event_type=kind,participant_id=pid,action_id=aid,accepted=accepted,payload=payload,response=response,event_hash=eh,previous_hash=prev,request_hash=RunManager._request_fingerprint(payload) if aid else None,trades=list(trades)))
  self.fills[seq]=[tuple({'run_id':self.context.config.run_id,'sequence':seq,'trade_index':idx,**r}[key] for key,_ in TRADES) for idx,r in enumerate(trades)]
 def list_runs(self):return ({'run_id':self.context.config.run_id,'config':RunManager._config_payload(self.context.config)},)
 def participants_for_run(self,_):return tuple(self.participants)
 def timeline_head_sequence(self,_):return len(self.rows)
 def timeline_record(self,_,s,include_trades=True):return self.rows[s-1] if 0<s<=len(self.rows) else None
 def iter_timeline(self,_,include_trades=True,after_sequence=0):return iter(self.rows[after_sequence:])
 @contextmanager
 def snapshot(self):
  assert not self._connection.in_transaction;self._connection.in_transaction=True
  try:yield
  finally:self._connection.in_transaction=False
 def _reader(self,_):
  parent=self
  class Reader:
   head=len(parent.rows);head_hash=parent.rows[-1]['event_hash']
   def timeline_at(self,s):
    if not 0<s<=len(parent.rows):return None
    r=parent.rows[s-1];return (s,)+(None,)*10+(r['previous_hash'],r['event_hash'])
   def events(self,first,last):
    parent.scan_starts.append(first)
    for s in range(first,last+1):
     f=copy.deepcopy(parent.fills[s])
     if parent.corrupt and f:f[0]=f[0][:2]+(99,)+f[0][3:]
     yield self.timeline_at(s),tuple(f)
  return Reader()
 def _record(self,raw,_,prev,include_trades):return self.rows[raw[0]-1]

def fixture():
 genesis=InitManifest.model_validate({'run_id':'live-fixture','seed':1,'duration_ticks':3,'fee_bps':5,'equity_sample_interval_ticks':1,'instruments':[{'instrument_id':'F01','name':'one','initial_price_ticks':1972},{'instrument_id':'F02','name':'two','initial_price_ticks':1000}],'participants':[{'participant_id':'A','cash_minor':100000,'positions':{'F02':10}},{'participant_id':'B','cash_minor':100000,'positions':{'F01':10}},{'participant_id':'C','cash_minor':100000,'positions':{'F01':6},'scopes':['market:trade']}]})
 v2=FeePolicyInitManifestV2(schema_version=2,fee_policy='account-carry-fee-v1',genesis=genesis);raw=canonical_manifest(v2);source=sha(b'fixture-source');plan=sha(b'fixture-plan');ed=canonical_edition(build_fee_execution_edition(v2,economic_plan_sha256=plan,actual_source_sha256=source));c=PreparedFeeExecution(raw,ed,sha(ed),plan,source)
 store=FakeWriter(c);journal=_CompactJournal()
 def posting(reason,ref,ls):journal.append(JournalEntry(f'J{len(journal)+1:012d}',reason,ref,tuple(JournalPosting(*p) for p in ls)))
 for p in genesis.participants:posting('account_opening',p.participant_id,[(p.participant_id,'CASH',p.cash_minor),('SYSTEM:ISSUANCE','CASH',-p.cash_minor)]+[(account,'POSITION:'+sym,sign*q) for sym,q in p.positions.items() for account,sign in [(p.participant_id,1),('SYSTEM:ISSUANCE',-1)]])
 accounts={p.participant_id:AccountState(p.participant_id,p.cash_minor,dict(p.positions)) for p in genesis.participants}
 # Declared inventory supports the later F02 passive sale. Pure fixture:
 # this test validates paid projection, not cash/asset replay.
 run=SimpleNamespace(config=c.config,current_tick=0,market_revision=0,status=RunStatus.RUNNING,_market=SimpleNamespace(fee_revenue_minor=0,_exchange=SimpleNamespace(_ledger=SimpleNamespace(_journal=journal))),account=lambda pid:accounts[pid])
 ps={p.participant_id:ParticipantPrincipal(c.config.run_id,p.participant_id,frozenset(p.scopes)) for p in genesis.participants}
 m=SimpleNamespace(_lock=RLock(),_store=store,_run_for=lambda _:run,_check_fresh=lambda _:None,_principals_by_digest={p:p1 for p,p1 in ps.items()})
 def submit(pid,oid,symbol,side,fills,tick):
  store.append('submit_order',{'action_type':'submit_order','order_id':oid,'instrument_id':symbol,'side':side,'price_ticks':1972 if symbol=='F01' else 1000,'quantity':3,'expected_revision':None},tick=tick,pid=pid,aid=oid,accepted=True,trades=fills)
 def fill(tid,sym,buyer,seller,price,q,bid,ask,tick):return dict(trade_id=tid,instrument_id=sym,buyer_id=buyer,seller_id=seller,price_ticks=price,quantity=q,buy_order_id=bid,sell_order_id=ask,executed_at=tick)
 def settle(tid,sym,buyer,seller,n,q,bfee,sfee):
  posting('trade_settlement',tid,[(buyer,'CASH',-(n+bfee)),(seller,'CASH',n-sfee),('SYSTEM:FEES','CASH',bfee+sfee),(buyer,'POSITION:'+sym,q),(seller,'POSITION:'+sym,-q)])
 def tick1():
  store.append('advance',{},tick=1);submit('B','b1','F01','sell',[],1);submit('C','c1','F01','sell',[],1)
  submit('A','a1','F01','buy',[fill('F01-1','F01','A','B',1972,2,'a1','b1',1),fill('F01-2','F01','A','C',1972,1,'a1','c1',1)],1)
  settle('F01-1','F01','A','B',3944,2,1,1);settle('F01-2','F01','A','C',1972,1,1,0)
  store.append('cancel_order',{},tick=1,pid='C',aid='c',accepted=True);store.append('checkpoint_created',{},tick=1)
  accounts['A'].fee_remainder=9580;accounts['B'].fee_remainder=9720;accounts['C'].fee_remainder=9860;accounts['A'].cash_minor=94082;run._market.fee_revenue_minor=3;run.current_tick=1;run.market_revision=5
 def tick2():
  store.append('advance',{},tick=2);submit('A','a2','F02','sell',[],2);submit('B','b2','F02','buy',[fill('F02-1','F02','B','A',1000,1,'b2','a2',2)],2);settle('F02-1','F02','B','A',1000,1,1,1)
  store.append('checkpoint_created',{},tick=2);accounts['A'].fee_remainder=4580;accounts['B'].fee_remainder=4720;accounts['A'].cash_minor=95081;accounts['A'].reserved_cash_minor=3802;run._market.fee_revenue_minor=5;run.current_tick=2;run.market_revision=9
 def cut():return dict(expected_tick=run.current_tick,expected_head_sequence=len(store.rows),expected_head_sha256=store.rows[-1]['event_hash'].hex(),expected_market_revision=run.market_revision)
 return c,store,run,m,ps,tick1,tick2,cut

def main():
 denied=[]
 def refuses(name,fn):
  try:fn()
  except (ValueError,StorageError,PermissionError):denied.append(name)
  else:raise AssertionError('unexpected admission '+name)
 with patch.object(live,'_HybridWriteStore',FakeWriter):
  c,s,r,m,ps,t1,t2,cut=fixture();proj=live.BoundFeeLiveProjection(m,c,ps['A'])
  refuses('forged_equal_principal',lambda:proj.freeze_own_cut(ParticipantPrincipal(ps['A'].run_id,'A',ps['A'].scopes),cursor_sequence=1,cursor_trade_index=0,**cut()))
  refuses('other_account',lambda:proj.freeze_own_cut(ps['B'],cursor_sequence=1,cursor_trade_index=0,**cut()))
  refuses('trading_only_constructor',lambda:live.BoundFeeLiveProjection(m,c,ps['C']))
  t1();proj.sync_committed(**cut());p1=proj.freeze_own_cut(ps['A'],cursor_sequence=1,cursor_trade_index=0,limit=1,**cut());p2=proj.freeze_own_cut(ps['A'],cursor_sequence=p1.next_cursor[0],cursor_trade_index=p1.next_cursor[1],limit=1,**cut())
  assert p1.verify() and p2.verify() and p1.cut_identity_sha256==p2.cut_identity_sha256 and p1.cut_sha256!=p2.cut_sha256 and p1.has_more and not p2.has_more
  assert p1.next_cursor==(10,1) and p2.next_cursor==(13,0) and p1.own_cash_minor==94082 and p1.own_fee_remainder==9580 and p1.own_cumulative_paid_fee_minor==2
  assert not replace(p1,own_fee_remainder=0).verify() and 'participant_id' not in p1.own_wire()
  assert [(x.paid_fee_minor,x.remainder_before,x.remainder_after) for x in (*p1.receipts,*p2.receipts)]==[(1,0,9720),(1,9720,9580)]
  refuses('midrun_attach',lambda:live.BoundFeeLiveProjection(m,c,ps['A']))
  refuses('wrong_hash',lambda:proj.freeze_own_cut(ps['A'],cursor_sequence=1,cursor_trade_index=0,**{**cut(),'expected_head_sha256':'0'*64}))
  refuses('wrong_revision',lambda:proj.freeze_own_cut(ps['A'],cursor_sequence=1,cursor_trade_index=0,**{**cut(),'expected_market_revision':2}))
  refuses('bad_trade_index',lambda:proj.freeze_own_cut(ps['A'],cursor_sequence=10,cursor_trade_index=4,**cut()))
  s._group_active=True;refuses('group_active',lambda:proj.sync_committed(**cut()));s._group_active=False
  s._connection.in_transaction=True;refuses('open_tx',lambda:proj.sync_committed(**cut()));s._connection.in_transaction=False
  t2();p3=proj.freeze_own_cut(ps['A'],cursor_sequence=p2.next_cursor[0],cursor_trade_index=p2.next_cursor[1],**cut());assert p3.verify() and len(p3.receipts)==1 and p3.receipts[0].side=='sell' and p3.receipts[0].passive and p3.receipts[0].paid_fee_minor==1 and p3.receipts[0].remainder_before==9580 and p3.receipts[0].remainder_after==4580
  assert p3.own_cumulative_paid_fee_minor==3 and p3.own_fee_remainder==4580 and p3.reserved_cash_minor==3802 and p3.available_cash_minor==91279 and s.scan_starts==[7,13]
  r.account('A').cash_minor+=1;refuses('same_cut_own_cash_mutation',lambda:proj.freeze_own_cut(ps['A'],cursor_sequence=1,cursor_trade_index=0,**cut()));refuses('poisoned_projector',lambda:proj.sync_committed(**cut()))
  # Corrupt normalized cursor and authoritative fee posting in separate pure mock fixtures.
  for what in ('normalized_index','journal_posting','extra_journal'):
   c2,s2,r2,m2,ps2,a,b,cut2=fixture();q=live.BoundFeeLiveProjection(m2,c2,ps2['A']);a()
   if what=='normalized_index':s2.corrupt=True
   else:
    journal=r2._market._exchange._ledger._journal;entries=list(journal)
    if what=='journal_posting':entries[3]=replace(entries[3],postings=(replace(entries[3].postings[0],delta=-3944),*entries[3].postings[1:]))
    else:entries.append(replace(entries[-1],entry_id='J000000000006',reference_id='extra'))
    new=_CompactJournal()
    for e in entries:new.append(e)
    r2._market._exchange._ledger._journal=new
   refuses(what,lambda:q.sync_committed(**cut2()));refuses(what+'_poisoned',lambda:q.sync_committed(**cut2()))
 print(json.dumps({'scope':'pure fake writer, synthetic durable rows and authority journal postings derived from predetermined positive-case values; NO actual live writer, market, DB, HTTP or engine replay','incremental_suffix_starts':s.scan_starts,'own_cut_pages_same_identity_distinct_digest':True,'own_A_paid_fee_legs':[(x.paid_fee_minor,x.remainder_before,x.remainder_after,x.passive) for x in (*p1.receipts,*p2.receipts,*p3.receipts)],'no_participant_id_in_own_wire':True,'negative_cases_rejected':denied,'ranking_eligible':False},sort_keys=True))

if __name__=='__main__':main()
