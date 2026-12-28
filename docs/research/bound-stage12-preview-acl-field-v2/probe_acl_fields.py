"""Field-level no-market Windows ACL diagnosis with prefix evidence, no credentials."""
from __future__ import annotations
import argparse,csv,json,os,platform,subprocess,sys
from pathlib import Path
OLD="$a=Get-Acl -LiteralPath $env:MW_ACL_CHECK_PATH; $r=@($a.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])|ForEach-Object{ @{sid=$_.IdentityReference.Value;allow=($_.AccessControlType -eq 'Allow');inherited=$_.IsInherited} }); @{protected=$a.AreAccessRulesProtected;owner=$a.GetOwner([System.Security.Principal.SecurityIdentifier]).Value;rules=$r}|ConvertTo-Json -Compress -Depth 4"
DIRECT="$ErrorActionPreference='Stop'; $a=[System.IO.Directory]::GetAccessControl($env:MW_ACL_CHECK_PATH); [Console]::WriteLine(('OWNER|{0}' -f $a.GetOwner([System.Security.Principal.SecurityIdentifier]).Value)); [Console]::WriteLine(('PROTECTED|{0}' -f $a.AreAccessRulesProtected)); foreach($r in $a.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])){[Console]::WriteLine(('RULE|{0}|{1}|{2}|{3}|{4}|{5}' -f $r.IdentityReference.Value,$r.AccessControlType,$r.IsInherited,([int]$r.FileSystemRights),([int]$r.InheritanceFlags),([int]$r.PropagationFlags)))}"
def need(ok:object,label:str)->None:
    if not ok:raise ValueError(label)
SET_DIRECT="$ErrorActionPreference='Stop'; $d=[System.Security.AccessControl.DirectorySecurity]::new(); $d.SetAccessRuleProtection($true,$false); $o=[System.Security.Principal.SecurityIdentifier]::new($env:MW_ACL_OWNER_SID); $d.SetOwner($o); foreach($id in @($o,[System.Security.Principal.SecurityIdentifier]::new('S-1-5-18'))){$r=[System.Security.AccessControl.FileSystemAccessRule]::new($id,[System.Security.AccessControl.FileSystemRights]::FullControl,([System.Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [System.Security.AccessControl.InheritanceFlags]::ObjectInherit),[System.Security.AccessControl.PropagationFlags]::None,[System.Security.AccessControl.AccessControlType]::Allow); $d.AddAccessRule($r)}; [System.IO.Directory]::SetAccessControl($env:MW_ACL_CHECK_PATH,$d)"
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
    def command(path:Path,script:str):
        env={k:v for k,v in os.environ.items() if k.upper()!="PSMODULEPATH"}
        env.update(PSModulePath=str(modules),MW_ACL_CHECK_PATH=str(path),MW_ACL_OWNER_SID=sid)
        return subprocess.run([str(powershell),"-NoProfile","-NonInteractive","-Command",script],env=env,capture_output=True,text=True,errors="replace",timeout=15)
    def get(path:Path,file:bool=False)->dict:
        rc=command(path,DIRECT.replace("System.IO.Directory","System.IO.File") if file else DIRECT)
        need(rc.returncode==0,"direct native .NET ACL query failed")
        return direct_parse(rc.stdout)
    def sanitized(a:dict)->dict:
        classify=lambda s:"current" if s==sid else ("SYSTEM" if s=="S-1-5-18" else "other")
        return {"owner_current":a["owner"]==sid,"protected":a["protected"],
            "sid_classes":sorted({classify(r["sid"]) for r in a["rules"]}),
            "exact_principal_set":{r["sid"] for r in a["rules"]}=={sid,"S-1-5-18"},
            "rules":[{**{k:r[k] for k in ("access","inherited","rights","inheritance","propagation")},"sid_class":classify(r["sid"])} for r in a["rules"]],
            "strict_pass":protected(a,sid)}
    def save(v:dict)->None:
        x.output.write_bytes(json.dumps(v,sort_keys=True,separators=(",",":")).encode())
        print(json.dumps(v,sort_keys=True),flush=True)
    actual=get(good);invalid=get(broad)
    oldpath=os.environ.get("PSModulePath","")
    progress={"version":"marketworld-bound-preview-native-acl-field-diagnostic-v2","market_started":False,"database_created":False,"credential_created":False,
         "platform":platform.platform(),"stage":"actual-old-acl-fields",
         "old_inherited_getacl_exit_code":oo.returncode,"old_getacl_command_not_found":"Get-Acl" in oo.stderr and "CommandNotFoundException" in oo.stderr,
         "inherited_psmodulepath_entries":len(oldpath.split(os.pathsep)),"inherited_ps7_path_present":"powershell\\7" in oldpath.lower(),
         "explicit_system_modulepath_getacl_exit_code":clean.returncode,"icacls_commands_exit_zero":True,
         "direct_dotnet_query_succeeded":True,"old_icacls_acl":sanitized(actual),"old_broad_acl":sanitized(invalid),
         "old_actual_broad_everyone_rejected":not protected(invalid,sid) and "S-1-1-0" in {r["sid"] for r in invalid["rules"]}}
    if clean.returncode==0:
        clean_acl=json.loads(clean.stdout)
        progress["clean_getacl_matches_dotnet_owner_protection_principal_set"]=(clean_acl["owner"]==actual["owner"] and clean_acl["protected"]==actual["protected"] and {r["sid"] for r in clean_acl["rules"]}=={r["sid"] for r in actual["rules"]})
    save(progress)
    # Actual candidate: existing icacls owner establishment then replace ENTIRE
    # DACL with exactly two explicit protected full-control inheritable rules.
    # No credential or package touched; all paths are disposable.
    candidate=x.root/"candidate exact";protect(candidate)
    rc=command(candidate,SET_DIRECT);progress["candidate_direct_set_exit_code"]=rc.returncode;save(progress)
    need(rc.returncode==0,"direct protected DACL set failed")
    c=get(candidate);progress["candidate_acl"]=sanitized(c);save(progress)
    need(protected(c,sid),"candidate exact owner ACL denied")
    child=candidate/"synthetic-not-a-credential.txt";child.write_bytes(b"ACL fixture only")
    f=get(child,True)
    progress["candidate_child_acl"]=sanitized(f)
    progress["candidate_child_inherited_private_only"]=({r["sid"] for r in f["rules"]}=={sid,"S-1-5-18"} and all(r["access"]=="Allow" and r["inherited"] and r["rights"]&2032127==2032127 for r in f["rules"]))
    save(progress)
    need(progress["candidate_child_inherited_private_only"],"candidate child inheritance differs")
    candidate_bad=x.root/"candidate broad";protect(candidate_bad)
    need(command(candidate_bad,SET_DIRECT).returncode==0,"direct negative fixture set failed")
    subprocess.run([str(system/"icacls.exe"),str(candidate_bad),"/grant:r","*S-1-1-0:(OI)(CI)R"],check=True,capture_output=True)
    cb=get(candidate_bad)
    progress["candidate_actual_broad_everyone_rejected"]=not protected(cb,sid) and "S-1-1-0" in {r["sid"] for r in cb["rules"]}
    progress["candidate_broad_acl"]=sanitized(cb);progress["stage"]="complete"
    save(progress)
    need(progress["candidate_actual_broad_everyone_rejected"] and progress["old_actual_broad_everyone_rejected"],"broad ACL negative not rejected")
if __name__=="__main__":main()
