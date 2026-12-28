"""Observe the actual installed read-only board service, including tamper refusal."""
import argparse,hashlib,json,queue,shutil,subprocess,sys,threading,time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import urlopen,Request

def canon(x): return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def require(ok,msg):
    if not ok: raise RuntimeError(msg)
def call(url,path,post=False):
    for attempt in range(100):
        try:
            with urlopen(Request(url+path,data=b'' if post else None),timeout=3) as r: return r.status,json.load(r)
        except HTTPError as r: return r.code,None
        except (URLError,ConnectionError):
            if attempt==99: raise
            time.sleep(.05)
def main():
    p=argparse.ArgumentParser();p.add_argument('board',type=Path);p.add_argument('out',type=Path);a=p.parse_args()
    data=json.loads(a.board.read_bytes());sha=hashlib.sha256(canon(data)).hexdigest()
    require(data['public_board']['ranking_eligible'] is False and data['public_board']['score_eligible'] is False,'not quarantined')
    with TemporaryDirectory() as temp:
        copy=Path(temp)/'board.json';shutil.copyfile(a.board,copy)
        child=subprocess.Popen([sys.executable,'-I','-B','-m','marketworld.scenarios.run_product_board','scripted-known-demo',str(copy),'--sha256',sha],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        try:
            lines=queue.Queue();threading.Thread(target=lambda:lines.put(child.stdout.readline()),daemon=True).start()
            startup=json.loads(lines.get(timeout=15));url=startup['url'];require(startup['official_ranking'] is False,'rank flag')
            p='/v1/research/leaderboards';expected=p+'/scripted-known-demo'
            code,index=call(url,p);require(code==200 and index['boards']==['scripted-known-demo'] and index['official_ranking'] is False,'board index')
            code,got=call(url,expected);require(code==200 and got==data,'actual board differs')
            require(call(url,p+'/not-configured')[0]==404 and call(url,expected,True)[0]==405,'board mutability/ID')
            copy.write_bytes(copy.read_bytes()+b'\n');require(call(url,expected)[0]==409,'tampered board accepted')
            shutil.copyfile(a.board,copy);require(call(url,expected)==(200,data),'restored committed board differs')
            a.out.write_bytes(canon({'publication_sha256':sha,'index_status':200,'detail_status':200,'unknown_status':404,'write_status':405,'tamper_status':409,'restored_status':200,'ranking_eligible':False})+b'\n')
        finally:
            child.terminate();child.wait(timeout=15)
if __name__=='__main__':main()
