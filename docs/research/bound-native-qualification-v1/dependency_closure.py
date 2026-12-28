"""Independent active dependency closure over exact Windows binary wheel METADATA."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
import zipfile
from email.parser import BytesParser
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

PRIOR_SHA="54889ddff7bdfe8f2d4801b83bae2ecbf668ce87c690d45116bdc3577533783c"
NEW_SHA="e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
CLICK_SHA="8bb5376d2006950386f8c6427613334a2acadc5f559cb80e638d00b4df957e37"
LINE=re.compile(r"([a-z0-9]+(?:-[a-z0-9]+)*)==([A-Za-z0-9.!+_-]{1,128}) --hash=sha256:([0-9a-f]{64})\Z")

def require(ok, msg):
    if not ok:raise ValueError(msg)

def sha(b):return hashlib.sha256(b).hexdigest()

def lock(raw):
    require(raw.endswith(b"\n") and b"\r" not in raw,"non-LF runtime lock")
    result={}
    for line in raw.decode("ascii").splitlines():
        m=LINE.fullmatch(line);require(m is not None,"invalid exact requirement line")
        n,v,h=m.groups();require(n not in result,"duplicate lock name");result[n]=(v,h)
    require(list(result)==sorted(result),"lock names not sorted")
    return result

def wheel(path):
    raw=path.read_bytes()
    with zipfile.ZipFile(path) as z:
        require(z.testzip() is None,"wheel CRC failure")
        entries=[n for n in z.namelist() if len(n.split("/"))==2 and n.endswith(".dist-info/METADATA")]
        require(len(entries)==1,"ambiguous wheel metadata")
        meta_raw=z.read(entries[0]);m=BytesParser().parsebytes(meta_raw)
    name=canonicalize_name(m["Name"]);version=m["Version"]
    require(name and version,"missing metadata identity")
    requires_python=m.get("Requires-Python")
    if requires_python:require(SpecifierSet(requires_python).contains("3.12.10",prereleases=True),"wheel Python requirement mismatch")
    return name,{"file":path.name,"version":version,"sha256":sha(raw),"metadata_sha256":sha(meta_raw),
                 "requires_dist":m.get_all("Requires-Dist",[]),"provides_extra":[canonicalize_name(e) for e in m.get_all("Provides-Extra",[])],
                 "requires_python":requires_python}

def main():
    p=argparse.ArgumentParser();p.add_argument("host",type=Path);p.add_argument("wheelhouse",type=Path);p.add_argument("prior_lock",type=Path);p.add_argument("new_lock",type=Path);p.add_argument("output",type=Path);a=p.parse_args()
    require(platform.system()=="Windows" and platform.machine().lower() in ("amd64","x86_64") and sys.version_info[:3]==(3,12,10),"not exact native target")
    old_raw=a.prior_lock.read_bytes();new_raw=a.new_lock.read_bytes()
    require(sha(old_raw)==PRIOR_SHA and sha(new_raw)==NEW_SHA,"externally frozen binary lock differs")
    old,new=lock(old_raw),lock(new_raw)
    require(len(old)==19 and len(new)==20 and set(new)-set(old)=={"click"} and all(new[n]==v for n,v in old.items()) and new["click"]==("8.5.1",CLICK_SHA),"candidate lock is not exact prior graph plus click")
    host_name,host=wheel(a.host);require(host_name=="marketworld","unexpected host wheel")
    pool={}
    for path in sorted(a.wheelhouse.iterdir()):
        require(path.suffix==".whl","non-wheel runtime artifact")
        n,m=wheel(path);require(n not in pool,"duplicate runtime distribution");pool[n]=m
    require(set(pool)==set(new) and all((pool[n]["version"],pool[n]["sha256"])==v for n,v in new.items()),"runtime wheel byte identity differs")
    pool[host_name]=host
    env=default_environment()
    require(env["sys_platform"]=="win32" and env["platform_system"]=="Windows" and env["python_full_version"]=="3.12.10" and env["implementation_name"]=="cpython","marker environment mismatch")
    reached={host_name:set()};edges=set()
    changed=True
    while changed:
        changed=False
        for name,extras in list(reached.items()):
            current=pool[name]
            require(extras<=set(current["provides_extra"]),"requested undeclared wheel extra")
            for line in current["requires_dist"]:
                req=Requirement(line)
                active_contexts=sorted(extra for extra in {"",*extras} if req.marker is None or req.marker.evaluate({**env,"extra":extra}))
                if not active_contexts:continue
                target=canonicalize_name(req.name)
                require(target in pool,"missing active runtime requirement: "+name+" -> "+target)
                version=pool[target]["version"]
                require(req.specifier.contains(version,prereleases=True),"locked version does not satisfy active requirement: "+name+" -> "+target)
                edges.add((name,line,target,version,tuple(active_contexts)))
                requested={canonicalize_name(e) for e in req.extras}
                if target not in reached or not requested<=reached[target]:
                    reached[target]=reached.get(target,set())|requested;changed=True
    require(set(reached)-{host_name}==set(new),"locked runtime contains unreachable/ambient package or missing active edge")
    require(reached["uvicorn"]=={"standard"},"host standard extra not traversed")
    require("colorama" not in reached,"unexpected required colorama; new preregistration required")
    require(any(e[0]=="uvicorn" and e[2]=="click" for e in edges),"missing direct uvicorn click edge")
    report={"scope":"actual native exact binary wheel metadata dependency closure; no market",
            "target_marker_environment":env,"prior_runtime_lock_sha256":PRIOR_SHA,"runtime_hash_lock_sha256":NEW_SHA,
            "old_graph_missing_active_packages":sorted(set(reached)-{host_name}-set(old)),
            "runtime_dependency_count":len(new),"active_edge_count":len(edges),
            "active_edges":[list(e[:4])+[list(e[4])] for e in sorted(edges)],
            "requested_extras":{n:sorted(ex) for n,ex in sorted(reached.items())},
            "host_wheel":host,"runtime_wheels":{n:pool[n] for n in sorted(new)},
            "all_active_requirements_satisfied":True,"all_runtime_wheels_reachable":True,"colorama_required":False}
    a.output.write_text(json.dumps(report,sort_keys=True,indent=2)+"\n",encoding="utf8")
    print(json.dumps({k:report[k] for k in ("scope","runtime_dependency_count","active_edge_count","old_graph_missing_active_packages","all_active_requirements_satisfied","all_runtime_wheels_reachable","colorama_required")},sort_keys=True))

if __name__=="__main__":main()
