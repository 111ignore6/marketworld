"""Narrow no-market Windows ACL diagnostic after actual Doctor Get-Acl failure."""
from __future__ import annotations
import argparse,csv,json,os,platform,subprocess,sys
from pathlib import Path
OLD="$a=Get-Acl -LiteralPath $env:MW_ACL_CHECK_PATH; $r=@($a.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])|ForEach-Object{ @{sid=$_.IdentityReference.Value;allow=($_.AccessControlType -eq 'Allow');inherited=$_.IsInherited} }); @{protected=$a.AreAccessRulesProtected;owner=$a.GetOwner([System.Security.Principal.SecurityIdentifier]).Value;rules=$r}|ConvertTo-Json -Compress -Depth 4"
DIRECT="$ErrorActionPreference='Stop'; $a=[System.IO.Directory]::GetAccessControl($env:MW_ACL_CHECK_PATH); [Console]::WriteLine(('OWNER|{0}' -f $a.GetOwner([System.Security.Principal.SecurityIdentifier]).Value)); [Console]::WriteLine(('PROTECTED|{0}' -f $a.AreAccessRulesProtected)); foreach($r in $a.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])){[Console]::WriteLine(('RULE|{0}|{1}|{2}|{3}|{4}|{5}' -f $r.IdentityReference.Value,$r.AccessControlType,$r.IsInherited,([int]$r.FileSystemRights),([int]$r.InheritanceFlags),([int]$r.PropagationFlags)))}"
def need(ok:object,label:str)->None:
    if not ok:raise ValueError(label)
def direct_parse(text:str)->dict:
    out={"rules":[]}
    for line in text.splitlines():
        x=line.strip().split("|")
        if x[0]=="OWNER" and len(x)==2 and "owner" not in out:out["owner"]=x[1]
        elif x[0]=="PROTECTED" and len(x)==2 and "protected" not in out and x[1] in ("True","False"):out["protected"]=x[1]=="True"
        elif x[0]=="RULE" and len(x)==7 and x[3] in ("True","False"):
            out["rules"].append({"sid":x[1],"access":x[2],"inherited":x[3]=="True","rights":int(x[4]),"inheritance":int(x[5]),"propagation":int(x[6])})
        else:raise ValueError("unexpected native ACL output")
    need(set(out)=={"owner","protected","rules"} and bool(out["rules"]),"incomplete ACL output")
    return out
def protected(a:dict,sid:str)->bool:
    return a["protected"] and a["owner"]==sid and {r["sid"] for r in a["rules"]}=={sid,"S-1-5-18"} and all(
        r["access"]=="Allow" and not r["inherited"] and r["rights"]&2032127==2032127 and r["inheritance"]==3 and r["propagation"]==0
        for r in a["rules"])
def main()->None:
    p=argparse.ArgumentParser();p.add_argument("root",type=Path);p.add_argument("output",type=Path);x=p.parse_args()
    need(sys.platform=="win32" and sys.version_info[:3]==(3,12,10) and sys.flags.isolated and sys.dont_write_bytecode,"native target differs")
    sysroot=Path(os.environ["SystemRoot"]);system=sysroot/"System32"
    powershell=system/"WindowsPowerShell"/"v1.0"/"powershell.exe"
    modules=powershell.parent/"Modules";need(powershell.is_file() and modules.is_dir(),"native PS path missing")
    sidrow=next(csv.reader([subprocess.check_output([str(system/"whoami.exe"),"/user","/fo","csv","/nh"],text=True,errors="replace").strip()]))
    sid=sidrow[1];need(sid.startswith("S-1-"),"unexpected SID")
    x.root.mkdir()
    def protect(path:Path)->None:
        path.mkdir()
        subprocess.run([str(system/"icacls.exe"),str(path),"/inheritance:r","/grant:r",f"*{sid}:(OI)(CI)F","*S-1-5-18:(OI)(CI)F"],check=True,capture_output=True)
        subprocess.run([str(system/"icacls.exe"),str(path),"/setowner",f"*{sid}"],check=True,capture_output=True)
    good=x.root/"owner safe";protect(good)
    broad=x.root/"owner invalid";protect(broad)
    subprocess.run([str(system/"icacls.exe"),str(broad),"/grant:r","*S-1-1-0:(OI)(CI)R"],check=True,capture_output=True)
    def old(path:Path,clean:bool=False):
        env=dict(os.environ,MW_ACL_CHECK_PATH=str(path))
        if clean:
            env={k:v for k,v in env.items() if k.upper()!="PSMODULEPATH"}
            env["PSModulePath"]=str(modules)
        return subprocess.run([str(powershell),"-NoProfile","-NonInteractive","-Command",OLD],env=env,capture_output=True,text=True,errors="replace",timeout=15)
    oo=old(good);clean=old(good,True)
    def get(path:Path)->dict:
        env={k:v for k,v in os.environ.items() if k.upper()!="PSMODULEPATH"}
        env.update(PSModulePath=str(modules),MW_ACL_CHECK_PATH=str(path))
        rc=subprocess.run([str(powershell),"-NoProfile","-NonInteractive","-Command",DIRECT],env=env,capture_output=True,text=True,errors="replace",timeout=15)
        need(rc.returncode==0,"direct native .NET ACL query failed")
        return direct_parse(rc.stdout)
    actual=get(good);invalid=get(broad)
    need(protected(actual,sid),"owner ACL denied by direct verification")
    need(not protected(invalid,sid) and "S-1-1-0" in {r["sid"] for r in invalid["rules"]},"unexpected broad ACL accepted")
    need(clean.returncode==0,"native system module-path Get-Acl cleanup still failed")
    clean_acl=json.loads(clean.stdout)
    need(clean_acl["protected"] and clean_acl["owner"]==sid
         and {r["sid"] for r in clean_acl["rules"]}=={sid,"S-1-5-18"}
         and all(r["allow"] and not r["inherited"] for r in clean_acl["rules"]),"direct/native module ACL disagreement")
    # Do not require old failure on every host: preserve observed fields.
    # Current runner did fail; this isolated reproduction records result.
    oldpath=os.environ.get("PSModulePath","")
    out={"version":"marketworld-bound-preview-native-acl-diagnostic-v1","market_started":False,"database_created":False,"credential_created":False,
         "platform":platform.platform(),"old_inherited_getacl_exit_code":oo.returncode,"old_getacl_command_not_found":"Get-Acl" in oo.stderr and "CommandNotFoundException" in oo.stderr,
         "inherited_psmodulepath_entries":len(oldpath.split(os.pathsep)),"inherited_ps7_path_present":"powershell\\7" in oldpath.lower(),
         "explicit_system_modulepath_getacl_exit_code":clean.returncode,"direct_dotnet_query_verified":True,
         "owner_current_verified":True,"protected_dacl":actual["protected"],"authorized_principal_count":len({r["sid"] for r in actual["rules"]}),
         "full_control_inheritable_no_inherited_aces":True,"actual_broad_everyone_acl_rejected":True}
    with x.output.open("xb") as f:f.write(json.dumps(out,sort_keys=True,separators=(",",":")).encode())
    print(json.dumps(out,sort_keys=True))
if __name__=="__main__":main()
