"""Optional exact reference policy B on an owner-local preview; not required for other agents."""
from __future__ import annotations
import argparse,hashlib,importlib.util,json,os,platform,stat,subprocess,sys
from pathlib import Path
from urllib.parse import urlsplit
SDK_SHA="58bf7c2510bd2fe0c70a782708ffa66b29a59e11f288916830b261e2737a73b5"
KEYS={"MW_PRODUCT_URL","MW_PRODUCT_ENTRANT_TOKEN","MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT",
      "MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT","MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256"}
def need(ok:object,label:str)->None:
    if not ok:raise RuntimeError(label)
def main()->int:
    p=argparse.ArgumentParser();p.add_argument("session",type=Path);p.add_argument("--sdk",type=Path,required=True);x=p.parse_args()
    need(sys.platform=="win32" and platform.machine().lower() in ("amd64","x86_64") and sys.version_info[:3]==(3,12,10)
         and sys.flags.isolated and sys.dont_write_bytecode and importlib.util.find_spec("marketworld") is None,
         "exact isolated stdlib-only participant Python required")
    session=x.session.absolute();root=session.parent
    need(session.name=="session.json" and root.name.startswith("MarketWorld-bound-preview-")
         and root.parent==Path(os.environ["LOCALAPPDATA"]).absolute(),"owner-local preview session path required")
    for item in [session,*session.parents]:
        st=item.lstat();need(not stat.S_ISLNK(st.st_mode) and not (getattr(st,"st_file_attributes",0)&0x400),"reparse path refused")
    doc=json.loads(session.read_bytes());need(doc["schema"]=="marketworld-bound-preview-local-session-v1"
         and doc["mode"]=="trusted-local-unranked-preview" and doc["ranking_eligible"] is False,"wrong session")
    values=doc["environment"];need(set(values)==KEYS and all(isinstance(v,str) and bool(v) for v in values.values()),"wrong session environment")
    u=urlsplit(values["MW_PRODUCT_URL"]);need(u.scheme=="http" and u.hostname=="127.0.0.1" and u.port and not u.path and not u.query and not u.fragment and not u.username and not u.password,"wrong loopback URL")
    sdk=x.sdk.absolute();need(hashlib.sha256(sdk.read_bytes()).hexdigest()==SDK_SHA,"reference SDK differs")
    env={k:os.environ[k] for k in ("SystemRoot","WINDIR","TEMP","TMP") if k in os.environ};env.update(values)
    # No bearer argument/log. Exact source happens to implement deterministic
    # reference B; user is free to run a different protocol client instead.
    with (root/"reference-sdk-trace.jsonl").open("xb") as stdout,(root/"reference-sdk-stderr.txt").open("xb") as stderr:
        r=subprocess.run([sys.executable,"-I","-B",str(sdk)],cwd=root,env=env,stdout=stdout,stderr=stderr)
    (root/"reference-sdk-exit.json").write_text(json.dumps({"actual_exit_code":r.returncode,"ranking_eligible":False}),encoding="utf-8")
    print("Reference client exit:",r.returncode,"(protected local output only)")
    return r.returncode
if __name__=="__main__":raise SystemExit(main())
