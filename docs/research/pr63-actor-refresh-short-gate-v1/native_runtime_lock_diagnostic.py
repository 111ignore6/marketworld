"""Exact Windows runtime lock provenance; no market execution."""
import hashlib,importlib.metadata,json,pathlib,platform,re,sys,zipfile
from email.parser import BytesParser
p=pathlib.Path(sys.argv[1]);wheelhouse=pathlib.Path(sys.argv[2]);host=pathlib.Path(sys.argv[3]);out=pathlib.Path(sys.argv[4])
canon=lambda n:re.sub(r"[-_.]+","-",n).lower()
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
assert platform.system()=="Windows" and platform.machine().lower() in ("amd64","x86_64")
assert sys.version_info[:3]==(3,12,10)
assert sha(p)=="0530d4e8283c33626e7c1a5daadb93afe4d1da07b0d129dccae54775f69ab626"
lock={canon(n):v for n,v in (line.split("==") for line in p.read_text().splitlines() if line)}
actual={};wheels={}
for w in sorted(wheelhouse.glob("*.whl")):
    with zipfile.ZipFile(w) as z:
        assert z.testzip() is None
        m=[n for n in z.namelist() if n.endswith(".dist-info/METADATA")]
        assert len(m)==1
        meta=BytesParser().parsebytes(z.read(m[0]))
    name=canon(meta["Name"]);version=meta["Version"]
    assert name not in actual
    actual[name]=version
    wheels[name]={"file":w.name,"version":version,"sha256":sha(w)}
assert actual==lock,(actual,lock)
for n,v in lock.items():assert importlib.metadata.version(n)==v,n
assert sha(host)=="619bc4030818753a915b3264a60a03471044eabe47b0290682e751eda731971d"
inventory={canon(d.metadata["Name"]):d.version for d in importlib.metadata.distributions()}
assert all(inventory[n]==v for n,v in lock.items())
result={"scope":"no market exact runtime lock and binary wheel provenance","native_platform":platform.platform(),"python":sys.version,"lock_sha256":sha(p),"runtime_wheels":wheels,"host_wheel":{"file":host.name,"sha256":sha(host)},"installed_distribution_inventory":dict(sorted(inventory.items())),"all_locked_versions_installed":True}
out.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf8");print(json.dumps(result,sort_keys=True))
