import asyncio,time
from pathlib import Path
from fastapi.testclient import TestClient
from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge
from marketworld.scenarios.product_research import canonical,digest
from urllib.parse import urlencode

async def direct(app,b,path,method='GET',query=None,delay=.12,fail=True):
    scope={'type':'http','asgi':{'version':'3.0','spec_version':'2.3'},'http_version':'1.1','method':method,'scheme':'http','path':path,'raw_path':path.encode(),'query_string':urlencode(query or {}).encode(),'headers':[(b'authorization',('Bearer '+b.token).encode())],'client':('127.0.0.1',9999),'server':('127.0.0.1',80),'root_path':''}
    first=True
    sent=[]
    async def receive():
        nonlocal first
        if first:
            first=False
            return {'type':'http.request','body':b'','more_body':False}
        await asyncio.sleep(10)
        return {'type':'http.disconnect'}
    async def send(msg):
        if msg['type']=='http.response.start':
            await asyncio.sleep(delay)
        elif msg['type']=='http.response.body' and fail:
            raise OSError('synthetic outer send failed before body')
        sent.append(msg)
    error=None
    try:
        await app(scope,receive,send)
    except OSError as exc:
        error=str(exc)
    return sent[0]['status'] if sent else None,error

def new(overflow=False):
    b=ProductPacedSessionBridge(Path('/tmp'), 'economic-world-v1','a'*64,private_fill_paging_v1=True,terminal_receipt_v2=True)
    pages=[{'fills':[{'trade_id':'fixture-own-fill'}],'has_more':overflow,'next_sequence':8,'next_trade_index':0}]
    if overflow: pages += [{'fills':[{'trade_id':'second-own-fill'}],'has_more':False,'next_sequence':9,'next_trade_index':0}]
    snap=b.freeze_fill_pages(1,1,8 if overflow else 7,pages)
    with b._lock:
        b._round=1;b._revision=1;b._protocol='marketworld-economic-window-v1'
        b._pending=canonical({'execution_updates':{**pages[0],'snapshot':snap}})
        b._deadline=time.monotonic()+4;b.clock_anchor_ns=time.perf_counter_ns()
    return b,snap

def decision(client,b):
    return client.post('/decision',headers={'Authorization':'Bearer '+b.token},json={'protocol':b._protocol,'round':1,'observed_revision':1,'actions':[]}).status_code

# exact original red's failed outer body versus valid retries
b,s=new();app=b._app()
print("first fail",asyncio.run(direct(app,b,'/window')), "served",b._fill_served)
with TestClient(app) as c:
    print("decision after failed body",decision(c,b))
    assert b._fill_served==0
    assert c.get('/window',headers={'Authorization':'Bearer '+b.token}).status_code==200
    assert b._fill_served==1
    print("valid retry decision",decision(c,b))
    assert b.fill_coverage_trace[0]['first_page_served'] is True
# continuity actual failed outer body after first page
b,s=new(True);app=b._app()
with TestClient(app) as c: assert c.get('/window',headers={'Authorization':'Bearer '+b.token}).status_code==200
q=dict(snapshot_id=s['snapshot_id'],round=1,observed_revision=1,sequence=8,trade_index=0)
print("continuation fail",asyncio.run(direct(app,b,'/private-fills',query=q)), "served",b._fill_served)
assert b._fill_served==1
with TestClient(app) as c:
    assert decision(c,b)==409
    assert c.get('/private-fills',headers={'Authorization':'Bearer '+b.token},params=q).status_code==200
    assert b._fill_served==2
    assert decision(c,b)==202
# delayed successful body after deadline is not marked
b,s=new();app=b._app();b._deadline=time.monotonic()+.07
print("late successful body",asyncio.run(direct(app,b,'/window',delay=.15,fail=False)), "served",b._fill_served)
assert b._fill_served==0
# terminal route and ACK dispatch failure then normal retry 
b,s=new()
with b._lock:
    b._pending=None;b._completed_rounds=180;b._terminal_ack_required=True;b._terminal_deadline=time.monotonic()+4
    b.terminal_view={'completed_rounds':180,'actual_account':{'cash_minor':123},'final_fill_cursor':[7,0]}
app=b._app()
print("terminal fail",asyncio.run(direct(app,b,'/terminal')),"digest",b.terminal_served_sha256)
assert b.terminal_served_sha256 is None
with TestClient(app) as c:
    a={'Authorization':'Bearer '+b.token}
    d=digest({'version':'terminal-receipt-v2','plan_commitment':b.plan_commitment,'terminal':b.terminal_view})
    q={'completed_rounds':180,'terminal_sha256':d}
    assert c.post('/terminal-ack',headers=a,params=q).status_code==409
    assert c.get('/terminal',headers=a).json()['terminal_receipt_sha256']==d
    assert b.terminal_served_sha256==d
print("ACK fail",asyncio.run(direct(app,b,'/terminal-ack',method='POST',query=q)),"ack",b._terminal_acknowledged)
assert not b._terminal_acknowledged
with TestClient(app) as c:
    assert c.post('/terminal-ack',headers=a,params=q).status_code==200
    assert b._terminal_acknowledged
print("ALL targeted outer transport counterexamples closed")
