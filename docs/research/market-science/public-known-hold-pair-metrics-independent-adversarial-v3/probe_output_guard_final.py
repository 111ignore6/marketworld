"""Extract exact main() AST; use harmless verifier stub, no actual runtime."""
import argparse, ast, json, tempfile, sys, stat
from pathlib import Path
from public_known_hold_pair_metrics_v1 import canonical, require
src=Path(__file__).with_name('verify_public_known_hold_pair_v1.py')
main_ast=[n for n in ast.parse(src.read_text()).body if isinstance(n,ast.FunctionDef) and n.name in ("_safe","_external_paths","main")]
calls=[]
def harmless(a):
    calls.append(str(a.output));return {'synthetic_only':True}
ns=dict(argparse=argparse,Path=Path,actual_verify=harmless,canonical=canonical,require=require,stat=stat)
exec(compile(ast.Module(body=main_ast,type_ignores=[]),str(src),'exec'),ns)
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)/'pair';root.mkdir();dest=root/'H';dest.mkdir();outside=Path(tmp)/'outside.json';inside=dest/'unexpected.json';inside_existing=dest/'existing.json';inside_existing.write_text('sentinel')
    alias=Path(tmp)/'alias';alias.symlink_to(dest,target_is_directory=True)
    observations=[]
    for label,out in [('outside',outside),('inside_new',inside),('inside_existing',inside_existing),('inside_symlink_parent',alias/'other.json')]:
        for name in ("precommit","inventory","source-zip","host-wheel","runtime-hash-lock"):(Path(tmp)/name).touch()
        (Path(tmp)/"wheelhouse").mkdir(exist_ok=True)
        before=len(calls);args=['probe','--pair-root',str(root)]
        for name in ('precommit','inventory','source-zip','host-wheel','wheelhouse','runtime-hash-lock'):args.extend(['--'+name,str(Path(tmp)/name)])
        args.extend(['--expected-precommit-sha256','a'*64,'--expected-inventory-sha256','b'*64,'--output',str(out)])
        sys.argv=args
        try:ns['main']();status='accepted'
        except ValueError as e:status=str(e)
        observations.append({'case':label,'status':status,'stub_called':len(calls)!=before,'destination_exists':out.exists(),'inside_pair':out.resolve().is_relative_to(root.resolve())})
    print(json.dumps({'scope':'only exact main AST with harmless stub; synthetic temporary files; no real verifier, no actual evidence root or market','cases':observations},sort_keys=True,indent=2))
