"""Independent exact scripted product engineering cohort reducer. No official rank.
Operator must independently retain approved launch, solver and invocation bytes,
run directory seal, and external client trace digest. No retrospective admission.
"""
from __future__ import annotations
from collections.abc import Mapping
from contextlib import closing
from dataclasses import asdict,replace
from hashlib import sha256
from pathlib import Path
from typing import Any
import math
from marketworld.scenarios.exam_launch import (BUDGET,ENDPOINT,host_source_files,validate_launch,select_solver)
from marketworld.scenarios.exam_stimulus import load_exam_plan
from marketworld.scenarios.economic_world import PublicNews,WorldConfig
from marketworld.scenarios.economic_trial import EconomicDecision,RUN_ID,_init_manifest
from marketworld.scenarios.physical_research_world import verify_physical_ledger
from marketworld.scenarios.physical_shock_contract import PHYSICAL_DIRECTOR_VERSION
from marketworld.scenarios.physical_selective_fact import verify_fact_evidence
from marketworld.scenarios.network_world import generate_network_world,verify_network_ledger
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.evaluation.unified_research_scoring import audit_market_snapshot
from marketworld.evaluation.intraday_research_scoring import _match_action
from product_receipt_research import canonical,digest,require,hex_digest,file_digest,keys,load,read_lines

SCHEMA='marketworld-scripted-exam-cohort-research-v1'
HOST_COMMIT='0f733372a13e5a8f9928a3791f6064f0738170a7'
HOST_TREE='8285309a6981fc4b5783ca02bb8ce635794aa62e'
HOST_MAP='29463df3fc0bdea4c8d3ec3b5e49a5c99cda6e0386ea26544ec1a3eb8fe86843'
LAUNCH_SHA='be13cf424efa2dda45a8e6e1404718855dd812fe2bab7791ddc6bb355f4acb9a'
MODE='scripted-exam-demo'
FILES={'market.sqlite3','world-config.json','market-manifest.json','private-network-ledger.jsonl',
'public-window-evidence.jsonl','public-traded-history.json','private-product-journal.jsonl',
'participant-result.json','product-research-report.json','private-exam-manifest.json',
'private-exam-launch-edition.json','private-exam-invocation.json','private-live-physical-ledger.jsonl',
'private-live-operator-receipt.json','private-physical-fact.json'}

def artifacts(root:Path)->dict[str,str]:
    require(root.is_dir() and not root.is_symlink(),'invalid artifact root')
    for n in ('report.json','failure.json','market.sqlite3-wal','market.sqlite3-shm','market.sqlite3-journal'):
        p=root/n;require(not p.exists() and not p.is_symlink(),'failed, official or unsealed')
    return {n:file_digest(root/n) for n in sorted(FILES)}

def preflight(contract:dict[str,Any],plan:Any,approved:str)->None:
    require(contract.get('version')==ENDPOINT and contract.get('mode')==MODE and contract.get('ranking_eligible') is False and contract.get('exam_commitment')=={**plan.public_commitment(),'launch_edition_sha256':approved} and digest(contract.get('decision_schema'))==digest(EconomicDecision.model_json_schema()),'advertised edition/schema differs before ready')
    require(contract.get('entrant')=={'ready':'POST /ready','window':'GET /window','status':'GET /status','public':'GET /public','decision':'POST /decision','terminal':'GET /terminal','ack':'POST /terminal-ack','explicit_hold':'actions: []'},'endpoint differs')

def replay(root:Path,world:Any,plan:Any,launch_sha:str,source_sha:str,fact:dict[str,Any])->tuple[Any,dict[str,Any],dict[str,Any],list[dict[str,Any]]]:
    events=list(plan.compiled_events());rows=read_lines(root/'private-product-journal.jsonl',361+len(events))
    require(len(rows)==361+len(events),'incomplete scripted journal')
    head='0'*64
    for i,row in enumerate(rows,1):
        keys(row,{'seq','prev','kind','data','sha256'});require(type(row['seq'])is int and row['seq']==i and row['prev']==head and row['sha256']==digest({k:v for k,v in row.items() if k!='sha256'}),'journal commitment differs');head=row['sha256']
    require(rows[0]['kind']=='scripted-plan' and rows[0]['data']=={'plan_sha256':plan.commitment,'launch_edition_sha256':launch_sha,'host_source_sha256':source_sha},'frozen plan journal differs')
    index=1;windows=[];actions={};decisions=[];revision=-1
    fact_r=fact['release_day']*6+fact['release_window']+1
    for r in range(1,181):
        due=[e for e in events if e['release_round']==r]
        for e in due:
            row=rows[index];index+=1;require(row['kind']=='release' and row['data']=={'event_id':e['event_id'],'round':r},'unplanned, repeated or late release')
        pub=replace(world.trading[r-1],news=world.trading[r-1].news+tuple(PublicNews(**e['news']) for e in due));windows.append(pub)
        row=rows[index];index+=1;d=row['data'];expected={'round':r,'tick':120+r,'revision':d.get('revision'),'public_sha256':digest(asdict(pub)),'private_news_sha256':digest([])}
        if r==fact_r:expected['private_fact_sha256']=digest(fact)
        require(row['kind']=='boundary' and d==expected and type(d['revision'])is int and d['revision']>=revision,'scope, release or revision mismatch');revision=d['revision']
        row=rows[index];index+=1;keys(row['data'],{'round','decision'});d=row['data']['decision'];decoded=EconomicDecision.model_validate_json(canonical(d))
        require(row['kind']=='decision' and row['data']['round']==decoded.round==r and decoded.observed_revision==revision and canonical(decoded.model_dump(mode='json'))==canonical(d),'decision boundary differs')
        decisions.append(d)
        for slot,a in enumerate(decoded.actions):actions[f'world-decision:{r}:{slot}']=[a.model_dump(mode='json'),{'tick':120+r}]
    require(index==len(rows),'extra rows')
    return replace(world,trading=tuple(windows)),{'journal_sha256':head,'rows':len(rows),'events':len(events),'public_events':len(events),'private_events':0,'verified_physical_fact_round':fact_r,'exam_plan_sha256':plan.commitment,'scripted_events':len(events),'host_source_sha256':source_sha,'launch_edition_sha256':launch_sha},actions,decisions

def verify_arm(root:Path,plan_path:Path,plan_sha:str,launch_path:Path,launch_sha:str,solver_id:str,solver:Path,invocation:Path,trace:Path,trace_sha:str,seal:Mapping[str,str],read_trace:Any)->dict[str,Any]:
    plan=load_exam_plan(plan_path,plan_sha);launch=validate_launch(launch_path.read_bytes(),launch_sha,plan);identity=select_solver(launch,solver_id)
    require(launch['host_source_commit']==HOST_COMMIT and launch['host_source_tree']==HOST_TREE and launch['host_source_sha256']==HOST_MAP,'unsupported exact host source')
    require(plan.physical_command is not None and plan.fact_grant is not None,'unsupported no-physical scripted edition')
    require(file_digest(solver)==identity['artifact_sha256'] and file_digest(invocation)==identity['invocation_sha256'],'solver or invocation bytes differ')
    require(artifacts(root)==dict(seal) and file_digest(trace)==trace_sha,'artifact or client commitment differs')
    require(file_digest(root/'private-exam-manifest.json')==plan_sha and file_digest(root/'private-exam-launch-edition.json')==launch_sha,'retained plan/launch differs')
    invocation_expected={'plan_sha256':plan_sha,'launch_edition_sha256':launch_sha,'solver':identity,'source_file_sha256':host_source_files(),'host_source_sha256':launch['host_source_sha256'],'operator_attested_identity_only':True,'formal_admission':'blocked'}
    require(load(root/'private-exam-invocation.json')==invocation_expected,'operator invocation differs')
    report=load(root/'product-research-report.json');terminal=load(root/'participant-result.json')
    expected={'status':'research-completed','research_only':True,'score_eligible':False,'ranking_eligible':False,'product_mode':MODE,'product_version':ENDPOINT,'world_model':PHYSICAL_DIRECTOR_VERSION,'scenario':'normal','companies':20,'background_traders':100,'trade_days':30,'decision_windows':180,'formal_tick_offset':120,'history_mode':'continuous-v1','paced':False,'recovery_verified':True,'http_terminal_acknowledged':True,'participant_terminal_delivery_confirmed':True,'observed_resource_budget':{k:BUDGET[k] for k in ('wall_seconds','rss_bytes','workspace_bytes')},'exam_commitment':{**plan.public_commitment(),'launch_edition_sha256':launch_sha},'exam_invocation':invocation_expected}
    require(all(type(report.get(k))is type(v) and report[k]==v for k,v in expected.items()),'wrong mode, budget, source or incomplete terminal')
    require(not {'official_score','independent_metrics','terminal_liquidation'} & report.keys(),'official artifact')
    t=report['timing'];require(t['transport']=='http' and t['mode']=='fast-forward' and t['external_decision_enforced'] is True and t['decision_budget_seconds']==30,'unequal decision time')
    require(terminal['mode']==MODE and terminal['completed_rounds']==180 and terminal['liquidated'] is False and terminal['ranking_eligible'] is False and terminal['status']=='independent-market-replay-verified','terminal incompatible')
    config=WorldConfig(**load(root/'world-config.json'));require(config==plan.world_config(),'world config differs')
    baseline_sha,baseline=verify_network_ledger(generate_network_world(config),root/'private-network-ledger.jsonl')
    candidate_sha,physical=verify_physical_ledger(config,plan.physical_command,root/'private-live-physical-ledger.jsonl');world=physical._projection
    manifest=_init_manifest(baseline,1,'notional-v1','continuous-v1',background_role_allocation_policy='seeded-stratified-v1');require(_init_manifest(world,1,'notional-v1','continuous-v1',background_role_allocation_policy='seeded-stratified-v1')==manifest and world.history==baseline.history and world.trading[:36]==baseline.trading[:36],'economic prefix changed')
    receipt=load(root/'private-live-operator-receipt.json');boundary=receipt['before'];require(receipt==report['live_operator_receipt'] and receipt['command']==asdict(plan.physical_command)==report['physical_command'] and receipt['before']==receipt['after'] and boundary['tick']==156 and boundary['completed_decisions']==36 and receipt['baseline_ledger_sha256']==baseline_sha and receipt['candidate_ledger_sha256']==candidate_sha==report['network_accounting']['ledger_sha256'] and receipt['prefix_truth_sha256']==physical.prefix_truth_sha256 and receipt['prefix_public_sha256']==physical.prefix_public_sha256 and boundary['manifest_sha256']==digest(manifest.model_dump(mode='json')) and boundary['consumed_public_log_sha256']==sha256(b''.join((root/'public-window-evidence.jsonl').read_bytes().splitlines(keepends=True)[:36])).hexdigest(),'regenerated physical acceptance prefix differs')
    fact_evidence=load(root/'private-physical-fact.json');require(fact_evidence==report['private_physical_fact_evidence'],'fact evidence differs');fact=verify_fact_evidence(plan.fact_grant,plan.physical_command,receipt,fact_evidence)
    projected,journal,actions,decisions=replay(root,world,plan,launch_sha,launch['host_source_sha256'],fact);require(journal==report['product_proof']['journal'],'reported journal differs')
    require(report['public_projection_sha256']==digest({'history':[asdict(v) for v in projected.history],'trading':[asdict(v) for v in projected.trading]}),'public projection differs')
    # External trace parser must be exact-source review, never a participant assertion.
    trace_rows=read_trace(trace);verify_trace(trace_rows,plan,launch_sha,projected,fact,decisions,terminal)
    proof=audit_market_snapshot(root,projected,manifest,report);research=proof['research_report'];mark=research['marked_curve_diagnostic'];liq=research['terminal_execution']
    require(proof['provenance']==report['product_proof']['market'] and mark==report['research_metrics'] and liq==report['research_terminal_liquidation'] and research['marked_curve_error']==report.get('research_evaluation_error'),'market proof mismatch')
    fills=accepted=0
    with closing(_HybridReadStore(root/'market.sqlite3')) as store:
        for row in store.iter_timeline(RUN_ID,include_trades=True):
            if row['participant_id']==ENTRANT and row['event_type'] in ('submit_order','cancel_order'):
                a=actions.pop(row['action_id'],None);require(a is not None,'unexpected actual entrant action');_match_action(row,a);accepted+=int(row['accepted'] is True)
            if row['tick']>120:fills+=sum(t['buyer_id']==ENTRANT or t['seller_id']==ENTRANT for t in row['trades'])
    require(not actions and accepted==report['entrant_accepted'],'missing action or count')
    actual_inventory=[{'instrument_id':p['instrument_id'],'quantity':p['held_quantity'],'mark_source':p['mark_source'],'mark_tick':p['mark_tick'],'price_ticks':p['mark_price_ticks'],'value_minor':p['marked_value_minor']} for p in liq['positions']]
    require(terminal['valuation']['cash_minor']==liq['settled_cash_minor_actual'] and (mark is None or terminal['valuation']['equity_minor']==mark['final_equity_minor']) and canonical(actual_inventory)==canonical(terminal['valuation']['positions']),'terminal inventory/settlement mismatch')
    resources={'database_bytes':report['database_bytes'],'wall_seconds':report['wall_seconds'],'window_p95_ms':report['window_p95_ms'],'window_p99_ms':report['window_p99_ms'],'sampled_peak_rss_bytes':max(v.get('sampled_peak_rss_bytes',0) or 0 for v in report['resource_samples'].values()),'sampled_peak_workspace_bytes':max(v.get('sampled_peak_workspace_bytes',0) or 0 for v in report['resource_samples'].values()),'resource_sample_count':sum(v.get('resource_samples',0) for v in report['resource_samples'].values())}
    require(all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in resources.values()) and resources['wall_seconds']<=BUDGET['wall_seconds'] and resources['sampled_peak_rss_bytes']<=BUDGET['rss_bytes'] and resources['sampled_peak_workspace_bytes']<=BUDGET['workspace_bytes'],'resource evidence invalid')
    require(artifacts(root)==dict(seal) and file_digest(trace)==trace_sha,'evidence changed during audit')
    return {'solver_id':solver_id,'solver_identity':identity,'receipt_sha256':digest({'launch':launch_sha,'solver':identity,'seal':dict(seal),'trace':trace_sha}),'artifact_commitment_sha256':digest(dict(seal)),'client_trace_sha256':trace_sha,'launch_edition_sha256':launch_sha,'plan_sha256':plan_sha,'exogenous_sha256':digest({'baseline':baseline_sha,'candidate':candidate_sha,'public_projection':report['public_projection_sha256'],'fact':fact}),'market_proof':proof['provenance'],'actual_actions':report['entrant_actions'],'accepted_actions':accepted,'actual_entrant_fills':fills,'explicit_holds':sum(not d['actions'] for d in decisions),'terminal_ack_verified':True,'marked_curve':mark,'terminal_execution':{k:v for k,v in liq.items() if k!='positions'},'actual_residual_inventory':actual_inventory,'actual_liquidated':False,'resource_diagnostics':resources}

def verify_trace(rows:list[dict[str,Any]],plan:Any,launch_sha:str,world:Any,fact:dict[str,Any],decisions:list[dict[str,Any]],terminal:dict[str,Any])->None:
    """Normalized external transcript rows, parser must be pinned actual solver format."""
    require(len(rows)==182 and rows[0]['contract_status']==200 and rows[0]['ready_status']==200,'no exact contract or ready')
    preflight(rows[0]['contract'],plan,launch_sha)
    for r,(x,d) in enumerate(zip(rows[1:-1],decisions,strict=True),1):
        w=x['window'];require(x['round']==r and w['round']==r and w['tick']==120+r and w['observation']['market_revision']==d['observed_revision'] and x['decision_status']==202 and canonical(x['decision'])==canonical(d),'actual scoped decision/HTTP receipt differs')
        require(canonical(w['world'])==canonical(asdict(world.trading[r-1])) and w['private_news']==[] and w['exam_commitment']=={**plan.public_commitment(),'launch_edition_sha256':launch_sha},'observed scripted stimulus differs')
        if r==fact['release_day']*6+fact['release_window']+1:require(w.get('private_physical_fact')==fact,'authorized private fact not actually received')
        else:require('private_physical_fact' not in w,'fact outside authorized release')
    end=rows[-1];require(end['terminal_status']==end['ack_status']==200 and end['completed_rounds']==180 and canonical(end['terminal'])==canonical(terminal),'missing or mismatched terminal ACK')

def parse_a(path:Path)->list[dict[str,Any]]:
    rows=read_lines(path,363);require(len(rows)==363 and rows[0]['kind']=='contract' and rows[1]['kind']=='ready' and rows[-1]['kind']=='terminal','A trace lifecycle incomplete')
    result=[{'contract_status':rows[0]['status'],'contract':rows[0]['body'],'ready_status':rows[1]['status']}]
    prior=0
    for r in range(1,181):
        a,b=rows[2*r:2*r+2]
        require(a['kind']=='decision' and b['kind']=='receipt' and a['round']==b['round']==r and a['request_sha256']==digest(a['request']) and a['decision_sha256']==digest(a['decision']) and type(a['client_admitted_ns'])is int and type(b['client_response_ns'])is int and prior<=a['client_admitted_ns']<=b['client_response_ns'] and b['client_response_ns']-a['client_admitted_ns']<=30_000_000_000,'A transcript inconsistent')
        prior=b['client_response_ns'];result.append({'round':r,'window':a['request'],'decision':a['decision'],'decision_status':b['status']})
    e=rows[-1];require(e['window']['completed_rounds']==180 and e['window']['terminal']=='completed','A terminal incomplete');result.append(e);return result

def envelope(launch:dict[str,Any],launch_sha:str,receipts:list[dict[str,Any]])->dict[str,Any]:
    """Internal projection only; publish through seal_cohort, not an arbitrary result API."""
    ids=[e['solver_id'] for e in launch['entrants']];require(len(receipts)==len(ids) and {r['solver_id'] for r in receipts}==set(ids) and len({r['receipt_sha256'] for r in receipts})==len(ids) and len({r['artifact_commitment_sha256'] for r in receipts})==len(ids),'partial, duplicate or unexpected cohort')
    require(all(r['launch_edition_sha256']==launch_sha and r['plan_sha256']==launch['plan_sha256'] and r['solver_identity']==select_solver(launch,r['solver_id']) and r['terminal_ack_verified'] is True for r in receipts) and len({r['exogenous_sha256'] for r in receipts})==1,'unmatched edition/seed/stimulus/solver or ACK')
    rows=sorted(receipts,key=lambda r:r['solver_id']);dimensions={}
    fields={'marked_return':('higher',lambda r:(r['marked_curve'] or {}).get('total_return')),'maximum_drawdown':('lower',lambda r:(r['marked_curve'] or {}).get('maximum_drawdown')),'period_volatility':('lower',lambda r:(r['marked_curve'] or {}).get('period_volatility')),'counterfactual_full_executable_return':('higher',lambda r:r['terminal_execution']['full_liquidation_return']),'actual_settled_cash_minor':('higher',lambda r:r['terminal_execution']['settled_cash_minor_actual'])}
    for name,(direction,fn) in fields.items():
        values={r['solver_id']:fn(r) for r in rows};require(all(v is None or (type(v) in (int,float) and math.isfinite(v)) for v in values.values()),'invalid metric')
        coverage=sum(v is not None for v in values.values());groups=None
        if coverage==len(rows) and name!='actual_settled_cash_minor':
            distinct=sorted(set(values.values()),reverse=direction=='higher');groups=[[k for k,v in values.items() if v==x] for x in distinct]
        dimensions[name]={'direction':direction,'values':values,'coverage':coverage,'expected':len(rows),'ordered_tie_groups':groups}
    public_rows=[]
    for row in rows:
        inv=row['actual_residual_inventory']
        public_rows.append({**{k:v for k,v in row.items() if k!='actual_residual_inventory'},'actual_residual_inventory_summary':{'instrument_count':len(inv),'shares':sum(p['quantity'] for p in inv),'marked_value_minor':sum(p['value_minor'] for p in inv)}})
    return {'schema':'marketworld-exam-registry-research-v1','edition_sha256':launch_sha,'receipt_root_sha256':digest([r['receipt_sha256'] for r in rows]),'public_board':{'schema':SCHEMA,'label':'ACTUAL MATCHED SCRIPTED EXAM — KNOWN ENGINEERING SEED; NO OFFICIAL RANK','manifest_sha256':launch_sha,'host_source_commit':launch['host_source_commit'],'host_source_tree':launch['host_source_tree'],'plan_sha256':launch['plan_sha256'],'script_sha256':launch['script_sha256'],'seed_commitment':launch['seed_commitment'],'endpoint':launch['endpoint'],'budget':launch['budget'],'expected_arms':len(ids),'verified_arms':len(rows),'independent_seed_clusters':1,'formal_admission':'blocked','ranking_eligible':False,'score_eligible':False,'dimensions':dimensions,'composite':None,'arms':public_rows,'reason':'known seed engineering, operator-attested solver identity, no adversarial isolation or real-model cohort; no inference or formal ranking; marked inventory not executable cash; hypothetical liquidation not actual sale'}}

def parse_b(path:Path)->list[dict[str,Any]]:
    rows=read_lines(path,183);require(len(rows)==183 and rows[0]['type']=='contract' and rows[1]['type']=='ready' and rows[-1]['type']=='terminal','B trace lifecycle incomplete')
    result=[{'contract_status':rows[0]['status'],'contract':rows[0]['contract'],'ready_status':rows[1]['status']}]
    for r,a in enumerate(rows[2:-1],1):
        require(a['type']=='decision' and a['round']==r and a['tick']==120+r and a['observation_sha256']==digest(a['window']) and a['private_grant_seen']==('private_physical_fact' in a['window']) and a['receipt']['status'] in ('received','already_received'),'B transcript inconsistent')
        result.append({'round':r,'window':a['window'],'decision':a['decision'],'decision_status':a['http_status']})
    e=rows[-1];require(e['terminal_message']['completed_rounds']==180 and e['terminal_message']['terminal']=='completed' and e['terminal_sha256']==digest(e['terminal']) and e['acknowledged'] is True,'B terminal incomplete');result.append(e);return result

PARSERS={'be0baa55e8d5a18dc4f5a04016208a82bc10b800de08b6e057e57acd19730031':parse_a,'22e3c601965861b52657749c8108652e78a2608db265e0ce59a04ce4bda176fd':parse_b}

def seal_cohort(plan_path:Path,plan_sha:str,launch_path:Path,launch_sha:str,arms:list[dict[str,Any]],operator_seal_sha:str)->dict[str,Any]:
    """No caller-provided verification callbacks or arbitrary score dictionaries.
    Operator seal binds receipts and distinct run IDs in separately held authority.
    Paths themselves are not published. A trusted operator is the boundary.
    """
    plan=load_exam_plan(plan_path,plan_sha);launch=validate_launch(launch_path.read_bytes(),launch_sha,plan)
    require(len(arms)==len(launch['entrants']),'incomplete cohort')
    frozen=[];roots=set();ids=set()
    for a in arms:
        keys(a,{'solver_id','run_id','root','solver','invocation','trace','trace_sha','seal'})
        require(hex_digest(a['run_id']) and a['run_id'] not in ids and a['root'].resolve() not in roots,'repeated run/root')
        ids.add(a['run_id']);roots.add(a['root'].resolve())
        frozen.append({'solver_id':a['solver_id'],'run_id':a['run_id'],'trace_sha':a['trace_sha'],'seal':a['seal']})
    require(digest({'launch_sha256':launch_sha,'arms':frozen})==operator_seal_sha,'operator-held receipt authority differs')
    receipts=[]
    for a in arms:
        identity=select_solver(launch,a['solver_id']);parser=PARSERS.get(identity['artifact_sha256']);require(parser is not None,'no exact independently reviewed trace parser for solver')
        receipt=verify_arm(a['root'],plan_path,plan_sha,launch_path,launch_sha,a['solver_id'],a['solver'],a['invocation'],a['trace'],a['trace_sha'],a['seal'],parser)
        receipt['operator_run_id']=a['run_id'];receipt['receipt_sha256']=digest({'individual_receipt_sha256':receipt['receipt_sha256'],'operator_run_id':a['run_id']});receipts.append(receipt)
    board=envelope(launch,launch_sha,receipts);board['public_board']['operator_seal_sha256']=operator_seal_sha;return board

OPERATOR_NEGATIVES={'unauth_window':401,'operator_window':401,'entrant_operator':401,'unplanned_event':403,'unplanned_physical':403}

def load_operator_arm(path:Path,expected_receipt_sha:str,launch:dict[str,Any],launch_sha:str,source_only:bool)->dict[str,Any]:
    receipt_path=path/'operator-receipt.json';require(file_digest(receipt_path)==expected_receipt_sha,'operator receipt hash differs')
    r=load(receipt_path);keys(r,{'run_id','solver_id','launch_edition_sha256','plan_sha256','source_commit','source_tree','host_source_sha256','platform','machine','pointer_bits','artifact_sha256','invocation_sha256','client_trace_sha256','market_file_sha256','market_seal_sha256','terminal_ack','ranking_eligible','source_only','operator_negatives'})
    identity=select_solver(launch,r['solver_id']);require(r['launch_edition_sha256']==launch_sha and r['plan_sha256']==launch['plan_sha256'] and r['source_commit']==HOST_COMMIT and r['source_tree']==HOST_TREE and r['host_source_sha256']==HOST_MAP and r['artifact_sha256']==identity['artifact_sha256'] and r['invocation_sha256']==identity['invocation_sha256'] and r['terminal_ack'] is True and r['ranking_eligible'] is False and r['operator_negatives']==OPERATOR_NEGATIVES and r['source_only'] is source_only,'operator receipt mismatches edition or admission')
    require(r['pointer_bits']==64 and (source_only or (r['platform']=='Windows' and r['machine'].lower() in ('amd64','x86_64'))),'native Windows x64 receipt required')
    require(r['run_id']==sha256((launch_sha+':'+r['solver_id']).encode()).hexdigest() and hex_digest(r['client_trace_sha256']) and set(r['market_file_sha256'])==FILES and digest(r['market_file_sha256'])==r['market_seal_sha256'],'operator seal invalid')
    candidates=sorted(p for p in path.glob('solver_*.py') if p.is_file() and not p.is_symlink());require(len(candidates)==1,'ambiguous solver artifact path')
    return {'solver_id':r['solver_id'],'run_id':r['run_id'],'root':path/'market','solver':candidates[0],'invocation':path/'invocation.json','trace':path/'client-trace.jsonl','trace_sha':r['client_trace_sha256'],'seal':r['market_file_sha256']}

def main()->None:
    import argparse,json,sys
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('plan','edition','out'):p.add_argument('--'+k,type=Path,required=True)
    for k in ('plan-sha','edition-sha'):p.add_argument('--'+k,required=True)
    p.add_argument('--arm-root',type=Path,action='append',required=True);p.add_argument('--operator-receipt-sha',action='append',required=True);p.add_argument('--source-only',action='store_true')
    a=p.parse_args()
    stage='manifest'
    try:
        require(a.edition_sha==LAUNCH_SHA,'wrong preregistered cohort')
        plan=load_exam_plan(a.plan,a.plan_sha);launch=validate_launch(a.edition.read_bytes(),a.edition_sha,plan)
        require(len(a.arm_root)==len(a.operator_receipt_sha)==len(launch['entrants']),'incomplete cohort')
        stage='operator-receipt';arms=[load_operator_arm(root,h,launch,a.edition_sha,a.source_only) for root,h in zip(a.arm_root,a.operator_receipt_sha,strict=True)]
        frozen=[{'solver_id':v['solver_id'],'run_id':v['run_id'],'trace_sha':v['trace_sha'],'seal':v['seal']} for v in arms]
        seal=digest({'launch_sha256':a.edition_sha,'arms':frozen})
        stage='independent-ledger-journal-tape-trace';board=seal_cohort(a.plan,a.plan_sha,a.edition,a.edition_sha,arms,seal)
        board['public_board']['native_windows_x64']=not a.source_only
        board['public_board']['operator_receipt_sha256s']=a.operator_receipt_sha
        stage='publish';a.out.parent.mkdir(parents=True,exist_ok=True)
        with a.out.open('xb') as out:out.write(canonical(board)+b'\n')
        print(json.dumps({'board_sha256':digest(board),'receipt_root_sha256':board['receipt_root_sha256'],'verified_arms':board['public_board']['verified_arms'],'ranking_eligible':False,'native_windows_x64':not a.source_only},sort_keys=True))
    except Exception as e:
        # Error classifications only; never print private exception repr or packets.
        print(json.dumps({'status':'rejected','stage':stage,'error_type':type(e).__name__,'ranking_eligible':False}),file=sys.stderr)
        raise SystemExit(1) from None

if __name__=='__main__':main()
