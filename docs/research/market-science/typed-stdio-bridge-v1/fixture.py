"""Dummy local HTTP and inherited pipe semantics only; no MarketWorld or real credential."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import io,json,os,struct,threading,socket
from pathlib import Path
import typed_stdio_v1 as m
CHANNEL="a"*64;TRANS="b"*64;ADM="c"*64;CORE="d"*64
DUMMY="DUMMY-SYNTHETIC-ONLY"
hits=[];effects={};raw_hashes=[]
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def run_req(self):
        n=int(self.headers.get("Content-Length","0"));body=self.rfile.read(n);value=json.loads(body) if body else None
        assert self.headers["Authorization"]=="Bearer "+DUMMY
        if self.path=="/ready":assert all(self.headers[k]==v for k,v in m._ready_headers(TRANS,ADM,CORE).items())
        hits.append((self.command,self.path,value))
        status=200;result={"ok":True}
        if self.path=="/decision":
            round=value["round"]
            count=sum(path=="/decision" and b["round"]==round for _,path,b in hits)
            if round==1 and count==1:status=409;result={"detail":"pending"}
            else:
                effects[round]=effects.get(round,0)+1
                if round==2:
                    # Actual HTTP connection closes AFTER dummy mutation;
                    # broker must poison instead of retrying blindly.
                    self.connection.shutdown(socket.SHUT_RDWR);self.connection.close();return
                status=202;result={"status":"received"}
        if self.path=="/market-feed?after=99":result={"bad":DUMMY}
        if self.path=="/market-depth?after=99":status=302;result={"bad":"redirect"}
        if self.path=="/terminal":result={"terminal_receipt_sha256":"f"*64}
        if self.path.startswith("/terminal-ack?"):result={"status":"acknowledged","terminal_receipt_sha256":"f"*64}
        raw=json.dumps(result,separators=(",",":")).encode()+b"\n"
        raw_hashes.append(m.hash_bytes(raw))
        self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
    do_GET=run_req;do_POST=run_req
server=ThreadingHTTPServer(("127.0.0.1",0),Handler);st=threading.Thread(target=server.serve_forever,daemon=True);st.start()
def broker(channel=CHANNEL):
    return m.Broker(channel,m.TrustedHTTPUpstream(f"http://127.0.0.1:{server.server_port}",DUMMY,TRANS,ADM,CORE))
def req(seq,method,path,body=None,channel=CHANNEL):
    return m.request_body(channel,seq,method,path,body,5000)
def decision(r,actions=[]):return {"protocol":m.PROTOCOL,"round":r,"observed_revision":1,"actions":actions}
def status(raw):return json.loads(raw)["status"]
bad=[]
def rejection(label,func):
    try:func()
    except (m.IPCRejected,ValueError):bad.append(label)
    else:raise AssertionError(label)
def forged(raw,**changes):
    v=json.loads(raw);v.update(changes);v["request_sha256"]=m.digest({k:x for k,x in v.items() if k!="request_sha256"})
    return m.canonical(v)
try:
    b=broker()
    r=req(1,"GET","/contract")
    assert status(b.dispatch(r))==200
    assert b.events[-1]["upstream_response_body_sha256"]==raw_hashes[-1]
    assert b.events[-1]["semantic_value_sha256"]==m.digest({"ok":True})
    assert status(b.dispatch(req(2,"POST","/ready")))==200
    d=req(3,"POST","/decision",decision(1));assert status(b.dispatch(d))==409
    d=req(4,"POST","/decision",decision(1));reply=b.dispatch(d);assert status(reply)==202
    # Simulate discarded pipe response after broker knows actual HTTP success.
    # Exact same-sequence retransmission returns exact prepared reply, no HTTP.
    count=len(hits);assert b.dispatch(d)==reply and len(hits)==count
    assert status(b.dispatch(req(5,"POST","/decision",decision(1))))==202 and len(hits)==count
    assert effects[1]==1
    # Query reconstruction exact actual host cursor grammar.
    assert status(b.dispatch(req(6,"GET","/private-fills?snapshot_id="+("X"*32)+"&round=1&observed_revision=1&sequence=1&trade_index=0")))==200
    assert status(b.dispatch(req(7,"GET","/market-feed?after=0")))==200
    assert status(b.dispatch(req(8,"GET","/terminal")))==200
    ack=req(9,"POST","/terminal-ack?completed_rounds=180&terminal_sha256="+("f"*64))
    assert status(b.dispatch(ack))==200 and b.terminal_acknowledged
    prev=m.ZERO
    for i,e in enumerate(b.events,1):
        assert e["event"]==i and e["prior_head"]==prev
        prev=m.digest({k:x for k,x in e.items() if k!="event_sha256"});assert prev==e["event_sha256"]
    assert prev==b.head and DUMMY not in json.dumps(b.events)
    # Actual lost upstream response after dummy mutation => poison and no retry.
    uncertain=broker("e"*64)
    before=len(hits)
    bad_req=req(1,"POST","/decision",decision(2),channel="e"*64)
    rejection("uncertain POST after actual dummy mutate",lambda:uncertain.dispatch(bad_req))
    assert uncertain.poisoned and effects[2]==1 and len(hits)==before+1
    rejection("no retry uncertain mutation",lambda:uncertain.dispatch(bad_req))
    assert effects[2]==1 and len(hits)==before+1
    # All malformed input fresh broker (poison is terminal per arm).
    base=req(1,"GET","/contract")
    for label,mut in [
      ("wrong channel",forged(base,channel_commitment="f"*64)),
      ("path traversal",forged(base,route="/../contract")),
      ("escaped path",forged(base,route="/%63ontract")),
      ("arbitrary url",forged(base,route="http://example.invalid")),
      ("CONNECT",forged(base,method="CONNECT")),
      ("header injection",forged(base,headers={"Authorization":"forbidden"})),
      ("query injection",forged(base,query={"after":"0&token=x"})),
      ("unknown query",forged(base,route="/market-feed",query={"after":0,"extra":1})),
      ("negative after",forged(base,route="/market-feed",query={"after":-1})),
      ("boolean query",forged(base,route="/market-feed",query={"after":True})),
      ("GET body",forged(base,body={"command":"x"})),
      ("sequence gap",forged(base,sequence=2)),
      ("timeout over bound",forged(base,timeout_ms=5001)),
      ("noncanonical",base+b"\n"),
      ("duplicate",base.replace(b'"sequence":1',b'"sequence":1,"sequence":1')),
      ("oversized",b"x"*(m.MAX_REQUEST+1)),
      ("negative qty",forged(base,method="POST",route="/decision",body=decision(1,[{"kind":"submit","order_id":"a-1","instrument_id":"S1","side":"buy","price_ticks":1,"quantity":-1}]))),
      ("invalid terminal ACK count",forged(base,method="POST",route="/terminal-ack",query={"completed_rounds":179,"terminal_sha256":"f"*64})),
    ]:
        before=len(hits);x=broker()
        rejection(label,lambda x=x,mut=mut:x.dispatch(mut))
        assert x.poisoned and len(hits)==before
    x=broker();x.dispatch(base)
    count=len(hits);rejection("altered same sequence",lambda:x.dispatch(forged(base,route="/history")))
    assert len(hits)==count
    x=broker();first=req(1,"POST","/decision",decision(3));x.dispatch(first)
    count=len(hits);changed=req(2,"POST","/decision",decision(3,[{"kind":"cancel","order_id":"x"}]))
    rejection("altered same mutation",lambda:x.dispatch(changed));assert len(hits)==count and effects[3]==1
    # Frame read/write, oversized/truncated and synthetic SDK pipe transport.
    stream=io.BytesIO();m.write_frame(stream,base,m.MAX_REQUEST);stream.seek(0);assert m.read_frame(stream,m.MAX_REQUEST)==base
    rejection("oversized frame header",lambda:m.read_frame(io.BytesIO(struct.pack(">I",m.MAX_REQUEST+1)),m.MAX_REQUEST))
    rejection("truncated frame",lambda:m.read_frame(io.BytesIO(b"\x00\x00\x00\x04x"),m.MAX_REQUEST))
    sdkmod=m.load_exact_sdk(Path(__file__).with_name("blind_admission_sdk.py"))
    a_r,a_w=os.pipe();b_r,b_w=os.pipe()
    rr,ww=os.fdopen(a_r,"rb"),os.fdopen(b_w,"wb")
    cr,cw=os.fdopen(b_r,"rb"),os.fdopen(a_w,"wb")
    real=broker("1"*64);errors=[]
    def serving():
        try:real.serve(rr,ww)
        except Exception:errors.append(True)
        finally:rr.close();ww.close()
    th=threading.Thread(target=serving,daemon=True);th.start()
    sdk=m.make_ipc_sdk(sdkmod,channel_commitment="1"*64,transport=TRANS,admission=ADM,core=CORE,reader=cr,writer=cw,logger=lambda *a,**k:None)
    assert sdk.http.call("/contract")== (200,{"ok":True})
    assert sdk.http.call("/ready","POST",extra=m._ready_headers(TRANS,ADM,CORE))[0]==200
    assert sdk.http.call("/terminal")[0]==200
    assert sdk.http.call("/terminal-ack?completed_rounds=180&terminal_sha256="+("f"*64),"POST")[0]==200
    sdk.close();cw.close();cr.close();th.join(3)
    assert not th.is_alive() and not errors and real.terminal_acknowledged
    assert sum(e["outcome"]=="pipe_write_flush_completed_not_consumer_ack" for e in real.events)==4
    assert json.loads(real.transcript_binding())["head"]==real.head
    x=broker();rejection("ACK before actual terminal offer",lambda:x.dispatch(req(1,"POST","/terminal-ack?completed_rounds=180&terminal_sha256="+("f"*64))))
    x=broker();x.dispatch(req(1,"GET","/terminal"));rejection("ACK wrong terminal offered digest",lambda:x.dispatch(req(2,"POST","/terminal-ack?completed_rounds=180&terminal_sha256="+("e"*64))))
    x=broker();rejection("actual dummy bearer echo denied",lambda:x.dispatch(req(1,"GET","/market-feed?after=99")))
    assert x.events[-1]["http_status"]==200 and x.events[-1]["upstream_response_body_sha256"]==raw_hashes[-1] and DUMMY not in json.dumps(x.events)
    x=broker();rejection("actual dummy redirect denied",lambda:x.dispatch(req(1,"GET","/market-depth?after=99")))
    assert x.events[-1]["http_status"]==302 and x.events[-1]["upstream_response_body_sha256"]==raw_hashes[-1]
    log=m.BoundedPrivateLog(io.StringIO(),limit=4);log.write("abcd");rejection("private log limit",lambda:log.write("x"))
    print("SYNTHETIC ONLY: actual dummy HTTP status/body hashes, actual pipe framing and frozen SDK seam, one effect after 409/success/cache/replay, lost upstream mutation poisons no retry, exact terminal ACK and EOF")
    print("adversarial rejections",len(bad),bad)
finally:
    server.shutdown();server.server_close();st.join(3)
