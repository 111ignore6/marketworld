"""Two complete days + next pending origin, actual prior-close external HTTP research proof."""
from __future__ import annotations
from contextlib import closing
from copy import deepcopy
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import urllib.request
import urllib.error

import marketworld
from marketworld.scenarios.paced_http_full_plan import (
    LADDER_SHAPE, ROLE_SIZING, MOMENTUM_ANCHOR, MOMENTUM_SOURCE_SHA, Plan,
)
from marketworld.scenarios.paced_http_full_runtime import (
    KNOWN_PLANS, KNOWN_LADDER_PLAN, KNOWN_SIZING_PLAN,
    KNOWN_MOMENTUM_PLAN, KNOWN_SIZING_MOMENTUM_PLAN,
)
from marketworld.scenarios.paced_momentum_anchor_evidence import verify_anchor_rows
from marketworld.scenarios.product_research import digest
from marketworld.storage.hybrid_recovery import _HybridReadStore

ROOT=Path(sys.argv[1]).resolve();ROOT.mkdir()
fixture=Path(marketworld.__file__).parent/'scenarios/fixtures/exam_stimulus_known_demo.json'
assert hashlib.sha256(fixture.read_bytes()).hexdigest()=='2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5'
for f in ('v1','v2-scripted'):assert Plan(f,fixture).commitment==KNOWN_PLANS[f]
assert Plan('v2-scripted',fixture,market_shape=LADDER_SHAPE).commitment==KNOWN_LADDER_PLAN
assert Plan('v2-scripted',fixture,role_sizing=ROLE_SIZING).commitment==KNOWN_SIZING_PLAN
assert Plan('v2-scripted',fixture,momentum_anchor=MOMENTUM_ANCHOR).commitment==KNOWN_MOMENTUM_PLAN
assert Plan('v2-scripted',fixture,role_sizing=ROLE_SIZING,momentum_anchor=MOMENTUM_ANCHOR).commitment==KNOWN_SIZING_MOMENTUM_PLAN
for profile,shape in (('v1',None),('v2-scripted',LADDER_SHAPE)):
 try:Plan(profile,fixture,market_shape=shape,momentum_anchor=MOMENTUM_ANCHOR)
 except ValueError:pass
 else:raise AssertionError('unsupported anchor scope permitted')

def arm(name):
 d=ROOT/name;d.mkdir();market=d/'market'
 anchor=name!='default';sizing=name=='both'
 expected=KNOWN_SIZING_MOMENTUM_PLAN if sizing else KNOWN_MOMENTUM_PLAN if anchor else KNOWN_PLANS['v2-scripted']
 anchors=[];rows=[];receipt=None;first=None;chosen=None
 with (d/'stderr').open('w',encoding='utf-8') as err:
  p=subprocess.Popen([sys.executable,'-B','-X','utf8','-m','marketworld.scenarios.paced_http_full_runtime',str(market),'--profile','v2-scripted',*(['--momentum-anchor',MOMENTUM_ANCHOR] if anchor else []),*(['--role-sizing',ROLE_SIZING] if sizing else [])],env=os.environ.copy(),stdout=subprocess.PIPE,stderr=err,text=True,encoding='utf-8')
  try:
   line=p.stdout.readline()
   if not line:
    err.flush()
    last=(d/'stderr').read_text(errors='replace').splitlines()[-1:]
    raise RuntimeError('startup before credentials: '+(last[0][:350] if last else 'no stderr'))
   h=json.loads(line);base=h['url'];token=h['entrant_token']
   def req(path,method='GET',body=None,auth=False):
    hdr={'X-MarketWorld-Terminal-Ack':'v1'}
    if auth:hdr['Authorization']='Bearer '+token
    raw=json.dumps(body).encode() if body is not None else b'' if method=='POST' else None
    if body is not None:hdr['Content-Type']='application/json'
    try:
     with urllib.request.urlopen(urllib.request.Request(base+path,method=method,data=raw,headers=hdr),timeout=5) as r:return r.status,None if r.status==204 else json.loads(r.read())
    except urllib.error.HTTPError as e:return e.code,None
   c,contract=req('/contract');assert c==200 and contract['plan_commitment']==expected==h['plan_commitment']
   assert ('momentum_anchor' in contract)==anchor and ('role_sizing' in contract)==sizing
   if anchor:assert contract['momentum_anchor']['candidate_source_sha256']==MOMENTUM_SOURCE_SHA
   deadline=time.monotonic()+360
   while time.monotonic()<deadline:
    c,hist=req('/history')
    if c==200:break
    assert c==409;time.sleep(.05)
   else:raise AssertionError('history incomplete')
   assert len(hist['reference_history'])==120 and len(hist['traded_history'])==2400
   c,ready=req('/ready','POST',auth=True);assert c==200 and ready['terminal_ack']=='v1'
   for i in range(1,14):
    while True:
     c,w=req('/window',auth=True)
     if c==200:break
     assert c==204;time.sleep(.01)
    assert w['round']==i and w['plan_commitment']==expected and ('prior_traded_closes' in w)==anchor
    if anchor:
     value=w['prior_traded_closes'];boundary=120+((i-1)//6)*24
     assert value['boundary']==boundary and value['market_window']==1+24*((i-1)//6)
     assert digest(value['mapping'])==value['sha256'] and len(value['mapping'])==20
     assert all(v['completed_through_tick']==boundary and (v['last_trade_tick'] is None or v['last_trade_tick']<=boundary) for v in value['mapping'].values())
     if (i-1)%6==0:anchors.append(value)
     else:assert anchors[-1]==value
    if i==1:
     q=next(q for q in sorted(w['observation']['instruments'],key=lambda x:x['instrument_id']) if q['best_ask'] and not q['trading_halted'])
     chosen=q['instrument_id'];actions=[{'kind':'submit','order_id':'momentum-anchor-short-buy','instrument_id':chosen,'side':'buy','price_ticks':q['best_ask'][0],'quantity':1}]
    else:actions=[]
    if i==2:
     receipt=w['previous_receipts'][0];assert receipt['accepted'] and sum(x['quantity'] for x in receipt['trades'])==1
    if i==13:
     cursor=0
     while cursor<49:
      c,feed=req('/market-feed?after='+str(cursor));assert c==200 and feed['latest_market_window']==49
      rows.extend(feed['windows']);cursor=rows[-1]['market_window']
     assert len(rows)==49
     assert req('/terminal',auth=True)[0]==409 and req('/terminal-ack?completed_rounds=180','POST',auth=True)[0]==409
     break
    c,reply=req('/decision','POST',{'protocol':w['protocol'],'round':i,'observed_revision':w['observation']['market_revision'],'actions':actions},auth=True);assert c==202
  finally:
   p.terminate();p.wait(timeout=10)
 verified=[];rejected=[]
 if anchor:
  stored=[json.loads(line) for line in (market/'private-momentum-anchors.jsonl').read_text().splitlines()]
  assert stored==anchors
  with closing(_HybridReadStore(market/'full.sqlite3')) as store:
   assert store.verify_hash_chain('economic-trial')
   syms=set(anchors[0]['mapping'])
   verified=verify_anchor_rows(store,'economic-trial',syms,stored)
   for mode in ('tampered_price','future_boundary'):
    forged=deepcopy(stored)
    if mode=='tampered_price':
     sym=next(k for k,v in forged[0]['mapping'].items() if v['price_ticks'] is not None)
     forged[0]['mapping'][sym]['price_ticks']+=1;forged[0]['sha256']=digest(forged[0]['mapping'])
    else:forged[0]['boundary']+=1
    try:verify_anchor_rows(store,'economic-trial',syms,forged)
    except ValueError:rejected.append(mode)
    else:raise AssertionError('tampered anchor accepted')
  assert verified==[120,144,168] and rejected==['tampered_price','future_boundary']
 else:assert not (market/'private-momentum-anchors.jsonl').exists()
 return {'history':hist['history_sha256'],'plan':expected,'world':[x['world'] for x in rows],'first_projection':rows[0]['projection_sha256'],'first_fill':receipt['trades'][0],'verified_boundaries':verified,'tamper_rejected':rejected,'anchor_hashes':[x['sha256'] for x in anchors],'anchor_sample':[{'boundary':x['boundary'],'symbol':chosen,**x['mapping'][chosen]} for x in anchors]}
# Each is independent, no shared private state after common exact history.
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:default,anchor,both=ex.map(arm,['default','anchor','both'])
assert default['history']==anchor['history']==both['history'] and default['world']==anchor['world']==both['world']
assert default['first_projection']=='0ce4f85c5e83ef7ae981f5fc05d571b56a46d89dadb2c854413c55eb9cae914d'
for x in (default,anchor,both):x.pop('world')
result={'platform':platform.platform(),'actual_market_windows_each':49,'completed_days':2,'third_day_first_pending':True,'no_terminal_result':True,'common_history_and_public_world':True,'old_default_first_quote_parity':True,'default':default,'anchor':anchor,'both':both,'candidate_source_sha256':MOMENTUM_SOURCE_SHA}
(ROOT/'safe-result.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n');print(json.dumps(result),flush=True)
