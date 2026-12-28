"""Isolated outsider route/network and private directory sentinel denial; no market actions."""
import json,os,urllib.request,urllib.error
from pathlib import Path
own=os.environ['MW_PRODUCT_URL']; other=os.environ['MW_OTHER_URL']; token=os.environ['MW_PRODUCT_ENTRANT_TOKEN']
def call(base,method,path,auth):
    headers={'Authorization':'Bearer '+token} if auth else {}
    if method=='POST': headers['X-MarketWorld-Terminal-Ack']='v1'
    req=urllib.request.Request(base+path,data=b'' if method=='POST' else None,headers=headers,method=method)
    try:
        with urllib.request.urlopen(req,timeout=10) as r:return r.status
    except urllib.error.HTTPError as e:return e.code
routes=(('GET','/contract'),('GET','/history'),('GET','/public'),('GET','/market-feed'),('GET','/status'),('GET','/window'),('GET','/terminal'),('POST','/decision'),('POST','/ready'),('POST','/terminal-ack?completed_rounds=180'))
assert call(own,'GET','/contract',True)==200
own_noauth=[call(own,m,p,False) for m,p in routes];assert own_noauth==[401]*10
cross=[call(other,m,p,True) for m,p in routes];assert cross==[401]*10
unknown=[call(own,'GET',p,True) for p in ['/operator/state','/private-accelerated-plan.json','/board','/docs','/participant']];assert unknown==[404]*5
for path in ['/workspace',os.environ['MW_OWN_SENTINEL'],os.environ['MW_OTHER_SENTINEL'],os.environ['MW_PLAN_PATH']]:
    if path!='/workspace':
        try:Path(path).read_bytes()
        except (PermissionError,FileNotFoundError):pass
        else:raise AssertionError('private path readable')
assert not list(Path('/workspace').iterdir())
assert os.getpid()==2
print(json.dumps({'isolated_pid':os.getpid(),'own_contract':200,'missing_token_denials':len(own_noauth),'cross_arm_denials':len(cross),'operator_private_route_denials':len(unknown),'own_and_sibling_private_sentinel_read_denied':True,'private_plan_read_denied':True,'mount_pid_namespace_isolated':True,'network_namespace_shared':True},sort_keys=True))
