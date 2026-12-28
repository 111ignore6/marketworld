"""Operator-only frozen known-seed external HTTP arm (does not import contestant)."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import platform
import queue
import re
import shutil
import struct
import subprocess
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from marketworld.scenarios.exam_launch import canonical, digest, host_source_files, load_launch, select_solver
from marketworld.scenarios.exam_stimulus import load_exam_plan
from marketworld.scenarios.economic_trial import EconomicDecision

SOURCE='0f733372a13e5a8f9928a3791f6064f0738170a7'
TREE='8285309a6981fc4b5783ca02bb8ce635794aa62e'
SOURCE_SHA='29463df3fc0bdea4c8d3ec3b5e49a5c99cda6e0386ea26544ec1a3eb8fe86843'
PLAN_SHA='2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5'
FILES={'market.sqlite3','world-config.json','market-manifest.json','private-network-ledger.jsonl',
'public-window-evidence.jsonl','public-traded-history.json','private-product-journal.jsonl',
'participant-result.json','product-research-report.json','private-exam-manifest.json',
'private-exam-launch-edition.json','private-exam-invocation.json','private-live-physical-ledger.jsonl',
'private-live-operator-receipt.json','private-physical-fact.json'}

def require(ok, why):
    if not ok: raise RuntimeError(why)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def exact_git(repo):
    def git(*args): return subprocess.check_output(['git','-C',str(repo),*args],text=True).strip()
    require(git('rev-parse',SOURCE+'^{tree}')==TREE,'wrong approved source tree')
    require(not git('diff','--name-only',SOURCE,'HEAD','--','src','pyproject.toml'), 'host source changed')
    package=repo/'src/marketworld'
    actual=host_source_files()
    require(digest(actual)==SOURCE_SHA,'wrong installed source map')
    require(all(sha(package/f)==v for f,v in actual.items()),'checkout and installed bytes differ')

def call(url, path, token='', body=None):
    req=Request(url+path,data=body,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=8) as r: return r.status,json.load(r)
    except HTTPError as r: return r.code,None

def drain(proc, dest):
    first=True
    assert proc.stdout is not None
    for line in proc.stdout:
        if first:
            dest.put(line);first=False
    if first: dest.put('')

def stop(proc):
    if proc is not None and proc.poll() is None:
        proc.kill();proc.wait(15)

def run(a):
    require(platform.system()=='Windows' and struct.calcsize('P')==8 or a.source_only, 'native Windows x64 required')
    exact_git(a.repo)
    plan=load_exam_plan(a.repo/'tools/exam_stimulus_known_demo.json',PLAN_SHA)
    launch=load_launch(a.edition,a.edition_sha,plan)
    require(launch['host_source_commit']==SOURCE and launch['host_source_tree']==TREE,'launch wrong source')
    who=select_solver(launch,a.solver_id)
    require(sha(a.solver)==who['artifact_sha256'] and sha(a.invocation)==who['invocation_sha256'],'frozen solver bytes differ')
    inv=json.loads(a.invocation.read_bytes())
    require(inv.get('solver_id')==a.solver_id and inv.get('artifact_sha256')==who['artifact_sha256'],'invocation identity different')
    require(re.fullmatch('[0-9a-f]{64}',a.run_id) is not None,'invalid operator run ID')
    require(not a.output.exists(),'output already exists')
    a.output.mkdir(parents=True)
    market=a.output/'market'
    host=subprocess.Popen([sys.executable,'-I','-B','-m','marketworld.scenarios.run_product_research',str(market),
      '--mode','scripted-exam-demo','--exam-manifest',str(a.repo/'tools/exam_stimulus_known_demo.json'),'--exam-sha',PLAN_SHA,
      '--exam-launch-edition',str(a.edition),'--exam-edition-sha',a.edition_sha,'--solver-id',a.solver_id,
      '--solver-artifact-sha',who['artifact_sha256'],'--solver-invocation-sha',who['invocation_sha256']],stdout=subprocess.PIPE,
      stderr=subprocess.DEVNULL,text=True,encoding='utf-8')
    client=None
    try:
        first=queue.Queue();threading.Thread(target=drain,args=(host,first),daemon=True).start()
        line=first.get(timeout=30); info=json.loads(line)
        require(set(info)=={'url','entrant_token','operator_token','mode','research_only'} and info['mode']=='scripted-exam-demo','host startup did not match')
        url,token,operator=info['url'],info['entrant_token'],info['operator_token']
        require(token!=operator and re.fullmatch(r'http://127\.0\.0\.1:\d+',url) is not None,'role or endpoint wrong')
        status,contract=call(url,'/contract')
        require(status==200 and contract['version']==launch['endpoint'] and contract['exam_commitment']=={**plan.public_commitment(),'launch_edition_sha256':a.edition_sha} and contract['mode']=='scripted-exam-demo' and contract['ranking_eligible'] is False and digest(contract['decision_schema'])==digest(EconomicDecision.model_json_schema()) and contract['entrant']=={'ready':'POST /ready','window':'GET /window','status':'GET /status','public':'GET /public','decision':'POST /decision','terminal':'GET /terminal','ack':'POST /terminal-ack','explicit_hold':'actions: []'}, 'advertised launch preflight failed')
        require(call(url,'/window')[0]==401 and call(url,'/window',operator)[0]==401 and call(url,'/operator/state',token)[0]==401,'role cross exposure')
        require(call(url,'/operator/events',operator,b'{}')[0]==403 and call(url,'/operator/physical',operator,b'{}')[0]==403,'scripted runtime edits allowed')
        # Separate client process with only OS necessities + scoped entrant credentials;
        # this deterministic trusted fixture is NOT an OS security sandbox.
        with TemporaryDirectory(prefix='mw-exam-entrant-') as t:
            separate=Path(t); local=separate/a.solver.name; shutil.copyfile(a.solver,local)
            env={k:v for k,v in os.environ.items() if k.lower() in {'path','systemroot','windir','temp','tmp','comspec','pathext','lang','lc_all'}}
            env['MW_PRODUCT_ENTRANT_TOKEN']=token
            argv=inv['argv']; require(type(argv)is list and argv and argv[0] in ('python','{PYTHON_EXECUTABLE}'),'invalid frozen interpreter')
            if argv==['python','-I','-B',local.name]:
                env.update(MW_PRODUCT_URL=url,MW_EXAM_EDITION_SHA256=a.edition_sha)
                cmd=[sys.executable,'-I','-B',local.name]
            elif argv==['{PYTHON_EXECUTABLE}','-I','-S','-B','{SOLVER_ARTIFACT_PATH}','--url','{LOOPBACK_URL}','--edition-sha','{APPROVED_EDITION_SHA256}','--protocol-version',launch['endpoint']]:
                cmd=[sys.executable,'-I','-S','-B',str(local),'--url',url,'--edition-sha',a.edition_sha,'--protocol-version',launch['endpoint']]
            else:
                raise RuntimeError('unsupported approved invocation template')
            trace=a.output/'client-trace.jsonl'
            with trace.open('xb') as out:
                client=subprocess.Popen(cmd,cwd=separate,env=env,stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.DEVNULL)
                require(client.wait(620)==0,'independent entrant failed')
            require(host.wait(60)==0,'actual host failed')
        require(set(p.name for p in market.iterdir())==FILES,'unknown/incomplete market output')
        report=json.loads((market/'product-research-report.json').read_bytes())
        result=json.loads((market/'participant-result.json').read_bytes())
        require(report['status']=='research-completed' and report['http_terminal_acknowledged'] is True and report['ranking_eligible'] is False and result['completed_rounds']==180,'full terminal receipt absent')
        require(report['exam_commitment']=={**plan.public_commitment(),'launch_edition_sha256':a.edition_sha},'report wrong launch edition')
        for p in [trace,*market.iterdir()]:
            raw=p.read_bytes(); require(token.encode() not in raw and operator.encode() not in raw,'credential found in evidence; do not publish')
        shutil.copyfile(a.solver,a.output/a.solver.name);shutil.copyfile(a.invocation,a.output/'invocation.json')
        seal={n:sha(market/n) for n in sorted(FILES)}
        receipt={'run_id':a.run_id,'solver_id':a.solver_id,'launch_edition_sha256':a.edition_sha,'plan_sha256':PLAN_SHA,'source_commit':SOURCE,'source_tree':TREE,'host_source_sha256':SOURCE_SHA,'platform':platform.system(),'machine':platform.machine(),'pointer_bits':struct.calcsize('P')*8,'artifact_sha256':who['artifact_sha256'],'invocation_sha256':who['invocation_sha256'],'client_trace_sha256':sha(trace),'market_file_sha256':seal,'market_seal_sha256':digest(seal),'terminal_ack':True,'ranking_eligible':False,'source_only':a.source_only,'operator_negatives':{'unauth_window':401,'operator_window':401,'entrant_operator':401,'unplanned_event':403,'unplanned_physical':403}}
        (a.output/'operator-receipt.json').write_bytes(canonical(receipt)+b'\n')
        print(json.dumps({'run_id':a.run_id,'solver_id':a.solver_id,'operator_receipt_sha256':sha(a.output/'operator-receipt.json'),'terminal_ack':True,'ranking_eligible':False}))
    finally:
        stop(client);stop(host)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('repo','edition','solver','invocation','output'): p.add_argument('--'+k,type=Path,required=True)
    for k in ('edition-sha','solver-id','run-id'): p.add_argument('--'+k,required=True)
    p.add_argument('--source-only',action='store_true',help='explicit Linux diagnostic, not native proof')
    a=p.parse_args()
    for k in ('repo','edition','solver','invocation','output'): setattr(a,k,getattr(a,k).resolve())
    run(a)
if __name__=='__main__': main()
