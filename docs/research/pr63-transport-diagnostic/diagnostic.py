"""No-market Windows transport diagnostic; no original solver/policy calls."""
import argparse, ast, collections, hashlib, http.client, http.server, json, os, pathlib, platform, subprocess, threading, time, urllib.request, urllib.error

p=argparse.ArgumentParser();p.add_argument("--mode",choices=("fresh","persistent"),required=True);p.add_argument("--solver",type=pathlib.Path,required=True);p.add_argument("--output",type=pathlib.Path,required=True);a=p.parse_args()
assert platform.system()=="Windows"
raw=a.solver.read_bytes();assert hashlib.sha256(raw).hexdigest()=="c9ae46eca95683ea97f18a7b7fde6e871eca7f5dbb501879cb537aba588e8ea2"
parsed=ast.parse(raw); funcs=[node for node in parsed.body if isinstance(node,ast.FunctionDef) and node.name in ("call","wait")]
assert len(funcs)==2
class Server(http.server.ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,*args): super().__init__(*args);self.lock=threading.Lock();self.connections=0;self.requests=0;self.started=time.monotonic()
    def get_request(self):
        sock,addr=super().get_request()
        with self.lock:self.connections+=1
        return sock,addr
class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def setup(self): super().setup();self.born=time.monotonic()
    def log_message(self,*args):pass
    def do_GET(self):
        with self.server.lock:self.server.requests+=1
        elapsed=time.monotonic()-self.server.started
        data=b'{"ready":true}' if elapsed>=170 else b""
        self.send_response(200 if data else 204)
        self.send_header("Content-Length",str(len(data)))
        if time.monotonic()-self.born>=6: self.send_header("Connection","close");self.close_connection=True
        self.end_headers()
        if data:self.wfile.write(data)
srv=Server(("127.0.0.1",0),Handler);threading.Thread(target=srv.serve_forever,daemon=True).start()
port=srv.server_port
ps=r"""$a=@(Get-NetTCPConnection -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -eq PORT -or $_.RemotePort -eq PORT }); $g=@($a | Group-Object State | ForEach-Object { @{state=$_.Name;count=$_.Count} }); ConvertTo-Json -Compress -InputObject @{states=$g;client_unique_ports=@($a|Where-Object RemotePort -eq PORT|Select-Object -ExpandProperty LocalPort -Unique).Count;server_rows=@($a|Where-Object LocalPort -eq PORT).Count}""".replace("PORT",str(port))
samples=[];stop=threading.Event()
def sample():
    try:
        r=subprocess.run(["powershell","-NoProfile","-Command",ps],capture_output=True,text=True,timeout=15,check=True)
        v=json.loads(r.stdout)
    except Exception as e:v={"sample_error":type(e).__name__}
    with srv.lock:v.update(elapsed=round(time.monotonic()-srv.started,3),requests=srv.requests,connections=srv.connections)
    samples.append(v)
def sampler():
    while not stop.is_set():
        sample(); stop.wait(15)
netsh=subprocess.run(["netsh","int","ipv4","show","dynamicport","tcp"],capture_output=True,text=True).stdout
threading.Thread(target=sampler,daemon=True).start()
ns={"BASE":f"http://127.0.0.1:{port}","TOKEN":"diagnostic","urllib":urllib,"json":json,"time":time}
exec(compile(ast.Module(body=funcs,type_ignores=[]),"<frozen exact call+wait>","exec"),ns)
conn=None; reconnects=0;status=None;err=None
try:
    if a.mode=="fresh":
        status=ns["wait"]("/terminal",{200},timeout=180)
    else:
        # Same polling cadence; isolate connection reuse independently of backoff.
        deadline=time.monotonic()+180
        while time.monotonic()<deadline:
            if conn is None:conn=http.client.HTTPConnection("127.0.0.1",port,timeout=5);reconnects+=1
            try:
                conn.request("GET","/terminal",headers={"Accept":"application/json","Authorization":"Bearer diagnostic"})
                r=conn.getresponse();data=r.read()
                if r.will_close:conn.close();conn=None
            except (OSError,http.client.HTTPException):
                conn.close();conn=None;raise
            if r.status==200:status=json.loads(data);break
            assert r.status==204;time.sleep(.025)
except Exception as e:
    reason=getattr(e,"reason",e);err={"type":type(e).__name__,"reason":str(reason),"winerror":getattr(reason,"winerror",None),"errno":getattr(reason,"errno",None)}
finally:
    if conn:conn.close()
    stop.set();sample();srv.shutdown();srv.server_close()
    result={"mode":a.mode,"duration":round(time.monotonic()-srv.started,3),"requests":srv.requests,"connections":srv.connections,"reconnects":reconnects,"status":status,"error":err,"dynamic_port_range":netsh.strip(),"samples":samples,"scope":"synthetic same frozen call/wait, 170s unavailable, 25ms polls, 6s connection rotation; no market, no production server equivalence"}
    a.output.write_text(json.dumps(result,indent=2),encoding="utf-8");print(json.dumps(result))
