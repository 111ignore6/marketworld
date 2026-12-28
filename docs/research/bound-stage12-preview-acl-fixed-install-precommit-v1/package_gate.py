"""Native install-only preview artifact builder/verifier (no market)."""
from __future__ import annotations
import argparse,hashlib,json,stat,zipfile
from pathlib import Path

def need(ok:object,label:str)->None:
    if not ok:raise ValueError(label)
def sha(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()
def canonical(obj:object)->bytes:return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode()
def expected(path:Path,hash_:str)->tuple[bytes,dict]:
    raw=path.read_bytes();need(sha(raw)==hash_,"external expected manifest differs")
    obj=json.loads(raw);need(canonical(obj)==raw and set(obj)=={"schema","files"}
        and obj["schema"]=="marketworld-bound-preview-package-v1" and len(obj["files"])==1049,"manifest identity")
    return raw,obj["files"]
def tree(root:Path)->dict:
    records={}
    for p in root.rglob("*"):
        st=p.lstat()
        need(not stat.S_ISLNK(st.st_mode) and not (getattr(st,"st_file_attributes",0)&0x400),"reparse path")
        if p.is_dir():continue
        n=p.relative_to(root).as_posix()
        if n=="package-manifest.json":continue
        need(p.is_file(),"nonregular package path")
        raw=p.read_bytes();records[n]={"bytes":len(raw),"sha256":sha(raw)}
    return records
def build(root:Path,manifest:Path,hash_:str,dest:Path)->dict:
    raw,records=expected(manifest,hash_)
    need(tree(root)==records,"assembled package byte/path map differs")
    with (root/"package-manifest.json").open("xb") as f:f.write(raw)
    need(not dest.exists(),"new package ZIP required")
    with zipfile.ZipFile(dest,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for n in sorted([*records,"package-manifest.json"]):
            info=zipfile.ZipInfo(n,date_time=(2026,12,28,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16
            z.writestr(info,(root/n).read_bytes(),compress_type=zipfile.ZIP_DEFLATED,compresslevel=6)
    return {"package_zip_sha256":sha(dest.read_bytes()),"package_zip_bytes":dest.stat().st_size,
            "package_manifest_sha256":hash_,"package_member_files":len(records)+1,"package_uncompressed_bytes":sum(x["bytes"] for x in records.values())+len(raw)}
def extract(archive:Path,manifest:Path,hash_:str,dest:Path)->dict:
    raw,records=expected(manifest,hash_);need(not dest.exists(),"fresh extraction required")
    with zipfile.ZipFile(archive) as z:
        names=z.namelist();need(len(names)==len(set(names)) and set(names)==set(records)|{"package-manifest.json"},"ZIP member set differs")
        need(z.testzip() is None and z.read("package-manifest.json")==raw,"ZIP CRC/manifest differs")
        for n,r in records.items():
            b=z.read(n);need(len(b)==r["bytes"] and sha(b)==r["sha256"],"ZIP byte mismatch")
        dest.mkdir()
        for n in names:
            p=dest/n;p.parent.mkdir(parents=True,exist_ok=True)
            with p.open("xb") as f:f.write(z.read(n))
    need(tree(dest)==records,"fresh extraction map differs")
    return {"fresh_extraction_exact":True,"verified_members":len(names),"package_manifest_sha256":hash_}
def main()->None:
    p=argparse.ArgumentParser();p.add_argument("action",choices=["build","extract"])
    p.add_argument("--root",type=Path,required=True);p.add_argument("--manifest",type=Path,required=True)
    p.add_argument("--expected-sha256",required=True);p.add_argument("--zip",type=Path,required=True)
    p.add_argument("--safe-output",type=Path,required=True);x=p.parse_args()
    v=build(x.root,x.manifest,x.expected_sha256,x.zip) if x.action=="build" else extract(x.zip,x.manifest,x.expected_sha256,x.root)
    with x.safe_output.open("xb") as f:f.write(canonical(v))
if __name__=="__main__":main()
