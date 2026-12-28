import json,os,subprocess,sys,time,sqlite3,hashlib
from pathlib import Path
from marketworld.scenarios.product_client import call
from marketworld.scenarios import paced_http_product
root=Path(sys.argv[1]).resolve();root.mkdir(parents=True,exist_ok=False);world=root/'world'
source=Path(paced_http_product.__file__).resolve().parent
# Caller uses extracted embedded runtime with isolated Python; pass no entrant/operator token.
env={k:v for k,v in os.environ.items() if not k.startswith('MW_PRODUCT_')}
checks={}
for n,expected in [('paced_http_research.py','1a899265c056e7a570ffd70f9cc089ca821f91c1b24dd6c60dc0f5b95ba871d2'),('paced_http_product.py','eb5532c1c227a6be8240024d96e4d59b1b3115bcfef0fc1d7b3c3b0fc93826f9')]:
 actual=hashlib.sha256((source/n).read_bytes()).hexdigest();assert actual==expected;checks[n]=actual
p=subprocess.Popen([sys.executable,'-IB','-X','utf8','-m','marketworld.scenarios.paced_http_full_runtime',str(world),'--profile','v1'],env=env,cwd=root,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8')
log={'modified_source_sha256':checks,'verified':False};begin=time.monotonic()
def durable():
 with sqlite3.connect((world/'full.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=.25) as conn:
  conn.execute('PRAGMA query_only=ON')
  return conn.execute("SELECT action_id, accepted, tick FROM timeline WHERE participant_id='entrant' AND action_id LIKE 'paced-http-full:%' ORDER BY sequence").fetchall()
try:
 login=json.loads(p.stdout.readline());u=login['url'];token=login['entrant_token']
 while time.monotonic()-begin<180:
  c,_=call(u,'/history')
  if c==200:break
  assert c==409;time.sleep(.1)
 else:raise RuntimeError('history timeout')
 assert call(u,'/ready',token,ready=True)[0]==200
 def window(n):
  for _ in range(400):
   c,w=call(u,'/window',token)
   if c==200:assert w['round']==n;return w
   assert c==204;time.sleep(.01)
  raise RuntimeError('decision not reached')
 def mk(w,oid):
  q=next(q for q in w['observation']['instruments'] if q['best_ask'])
  return {'kind':'submit','order_id':oid,'instrument_id':q['instrument_id'],'side':'buy','price_ticks':q['best_ask'][0],'quantity':1}
 def body(w,actions):
  return {'protocol':w['protocol'],'round':w['round'],'observed_revision':w['observation']['market_revision'],'actions':actions}
 w=window(1);one=mk(w,'synthetic-fixed-id-one')
 c,r=call(u,'/decision',token,body(w,[one,dict(one)]));log['same_batch_duplicate']=c;assert c==409
 log['durable_before_corrected_round1']=len(durable());assert log['durable_before_corrected_round1']==0
 d=body(w,[one]);c,r=call(u,'/decision',token,d);log['corrected_round1']=[c,r['status']];assert (c,r)==(202,{'status':'received'})
 c,r=call(u,'/decision',token,d);log['exact_whole_batch_retry']=[c,r['status']];assert (c,r)==(202,{'status':'already_received'})
 w2=window(2);prior=w2['previous_receipts'];assert len(prior)==1 and prior[0]['accepted']
 assert sum(t['quantity'] for t in prior[0]['trades'])==1
 log['round1_actual_fill']=1
 c,r=call(u,'/decision',token,body(w2,[mk(w2,'synthetic-fixed-id-one')]));log['prior_id_reuse']=c;assert c==409
 log['durable_before_corrected_round2']=len(durable());assert log['durable_before_corrected_round2']==1
 d2=body(w2,[mk(w2,'synthetic-fixed-id-two')]);c,r=call(u,'/decision',token,d2);log['corrected_round2']=[c,r['status']];assert (c,r)==(202,{'status':'received'})
 w3=window(3);prior2=w3['previous_receipts'];assert len(prior2)==1 and prior2[0]['accepted']
 assert sum(t['quantity'] for t in prior2[0]['trades'])==1
 log['round2_actual_fill']=1
 rows=durable();log['durable_entrant_actions']=[{'action_id':r[0],'accepted':bool(r[1]),'tick':r[2]} for r in rows]
 assert rows==[('paced-http-full:1:0',1,121),('paced-http-full:2:0',1,125)]
 log['two_decisions_completed_and_third_pending']=True
 log['host_alive_before_intentional_stop']=p.poll() is None
 log['contract_alive']=call(u,'/contract')[0]
 assert log['host_alive_before_intentional_stop'] and log['contract_alive']==200
 log['verified']=True
finally:
 log['intentional_partial_stop']=p.poll() is None
 if log['intentional_partial_stop']:p.terminate()
 p.communicate(timeout=20)
 log['no_completed_result'] = not (world/'public-result.json').exists() and not (world/'full-evidence.json').exists()
 log['elapsed_seconds']=round(time.monotonic()-begin,3)
 (root/'result.json').write_text(json.dumps(log,indent=2),encoding='utf-8');print(json.dumps(log))
assert log['verified'] and log['intentional_partial_stop'] and log['no_completed_result']
