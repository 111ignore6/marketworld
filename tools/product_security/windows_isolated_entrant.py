"""Disposable hosted CI standard-user participant using only documented loopback HTTP."""
from __future__ import annotations
import csv,json,subprocess,sys,time
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError

def call(url,token,path,body=None,*,post=False,ready=False):
    data=json.dumps(body).encode() if body is not None else b"" if (post or ready) else None
    headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"}
    if ready:headers["X-MarketWorld-Terminal-Ack"]="v1"
    request=Request(url+path,data=data,headers=headers)
    try:response=urlopen(request,timeout=5)
    except HTTPError as e:response=e
    with response:
        raw=response.read()
        return response.status,json.loads(raw) if raw else None

def denied(path,write):
    try:
        with path.open("r+b" if write else "rb") as f:
            if not write:f.read(1)
        return False
    except PermissionError:return True

def main():
    own,protected=map(Path,sys.argv[1:])
    row=next(csv.reader(subprocess.check_output(["whoami","/user","/fo","csv","/nh"],text=True).strip().splitlines()))
    result={"child_sid":row[1]}
    for name,path in (
        ("synthetic-operator.txt",protected/"synthetic-operator.txt"),
        ("run_product_research.py",protected/"src/marketworld/scenarios/run_product_research.py"),
    ):
        result[name]={"read_denied":denied(path,False),"write_denied":denied(path,True)}
        assert all(result[name].values())
    login=json.loads((own/"entrant.json").read_bytes())
    assert set(login)=={"url","entrant_token"}
    url,token=login["url"],login["entrant_token"]
    assert call(url,token,"/contract")[0]==200
    assert call(url,token,"/operator/state")[0]==401
    assert call(url,token,"/operator/events",body={})[0]==401
    assert call(url,token,"/private-product-journal.jsonl")[0]==404
    assert call(url,token,"/participant/%2e%2e%2fprivate-product-journal.jsonl")[0]==404
    assert call(url,"","/window")[0]==401
    assert call(url,token,"/ready",post=True)[0]==400
    assert call(url,token,"/ready",ready=True)[0]==200
    result["scope_checks"]=True
    seen=set(); quantity=0; round_=0
    deadline=time.monotonic()+600
    while time.monotonic()<deadline:
        code,w=call(url,token,"/window")
        if code==204:time.sleep(.02);continue
        assert code==200
        if w.get("terminal")=="completed":
            assert round_==180 and w["completed_rounds"]==180
            c,terminal=call(url,token,"/terminal")
            assert c==200 and terminal["ranking_eligible"] is False
            assert call(url,token,"/terminal-ack?completed_rounds=180",post=True)[0]==200
            result["terminal_ack"]=True
            break
        round_+=1;assert w["round"]==round_
        assert "private_physical_fact" not in w and not w["private_news"] and "operator_token" not in w
        if round_==2:
            for fill in w["execution_updates"]["fills"]:
                if fill.get("order_id")=="isolated-q-buy":
                    quantity+=fill["quantity"];seen.add(fill.get("trade_id"))
        d={"protocol":w["protocol"],"round":round_,"observed_revision":w["observation"]["market_revision"],"actions":[]}
        if round_==1:
            q=next(q for q in w["observation"]["instruments"] if q["best_ask"])
            d["actions"]=[{"kind":"submit","order_id":"isolated-q-buy","instrument_id":q["instrument_id"],"side":"buy","price_ticks":q["best_ask"][0],"quantity":1}]
            assert call(url,token,"/decision",body={**d,"observed_revision":d["observed_revision"]+1})[0]==409
        assert call(url,token,"/decision",body=d)==(202,{"status":"received"})
        if round_==1:
            assert call(url,token,"/decision",body=d)==(202,{"status":"already_received"})
            assert call(url,token,"/decision",body={**d,"actions":[]})[0]==409
            result["exact_retry"]=True
    assert result.get("terminal_ack") and round_==180 and quantity==1
    result.update(rounds=round_,authorized_http_trade=True,actual_filled_quantity=quantity)
    (own/"child-result.json").write_text(json.dumps(result),encoding="utf-8")
if __name__=="__main__":main()
