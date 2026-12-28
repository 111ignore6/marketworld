"""Read-only independent actual economics + entrant transcript/paid fills verifier."""
import json
from pathlib import Path
from contextlib import closing
from marketworld.scenarios.blind_operator_plan import load_manifest, BlindPlan, sha
from marketworld.scenarios.blind_operator_verify import verify_completed
from marketworld.scenarios.product_research import canonical, digest
from marketworld.scenarios.windows import ENTRANT
from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.storage.hybrid_recovery import _HybridReadStore

def read(path): return json.loads(path.read_bytes())

def verify_arm(root, arm, private, expected):
    p=root/'market'
    manifest=load_manifest(private,expected,private=True)
    _, verified=verify_completed(private,expected,p)
    e=read(p/'full-evidence.json'); public=read(p/'public-result.json')
    probe=read(root/'probe.json'); assert probe['cross_arm_denials']==probe['missing_token_denials']==10 and probe['private_plan_read_denied'] and probe['own_and_sibling_private_sentinel_read_denied'] and probe['mount_pid_namespace_isolated']
    trace=[json.loads(x) for x in (root/'client.jsonl').read_text().splitlines()]
    assert sha(root/'client.jsonl')
    # Independently observed participant HTTP output, never private seed or plan.
    forbidden={'seed','seed_nonce','salt_hex','world_config','physical_command','fact_grant','provenance'}
    def walk(x):
        if isinstance(x,dict):
            assert not forbidden.intersection(x)
            for v in x.values():walk(v)
        elif isinstance(x,list):
            for v in x:walk(v)
        elif isinstance(x,(str,int)):
            assert str(manifest['world_config']['seed']) not in str(x) and manifest['salt_hex'] not in str(x)
    walk(trace);walk(probe);walk(public)
    def singleton(kind):
        rows=[x for x in trace if x['kind']==kind];assert len(rows)==1
        return rows[0]
    payload='data' if arm=='a' else 'value'
    contract=singleton('contract')[payload];assert contract['plan_commitment']==expected and contract['ranking_eligible'] is False
    history=singleton('history')[payload];history_file=read(p/'history-bars.json');assert canonical(history['traded_history'])==canonical(history_file)
    plan=BlindPlan('v2-scripted',private,expected);world=plan.world()
    assert canonical(history['reference_history'])==canonical([{'day':v.day,'reference_ticks':v.reference_ticks,'index_levels':v.index_levels} for v in world.history])
    fact=plan.fact(e['physical_receipt'])
    assert singleton('terminal_ack')['http' if arm=='a' else 'status']==200
    terminal=singleton('terminal')[payload];assert canonical(terminal)==canonical(e['terminal'])
    decisions=[d for d in trace if d['kind']=='decision'];assert len(decisions)==len(e['decision_ingress'])==len(e['execution_receipts'])==180
    wire={}; trade_notional=0; snapshots=[]
    initial=decisions[0]['window']['observation']['account']; qty={q['instrument_id']:q['quantity'] for q in initial['positions']};cash=initial['cash_minor']; start_cash=cash; assert all(v==0 for v in qty.values())
    fee=decisions[0]['window']['trading_rules']['fee_bps']; fees=0
    def capture(f):
        nonlocal cash,fees,trade_notional
        key=(f['sequence'],f['trade_index']);assert key not in wire
        wire[key]=f
        side=1 if f['side']=='buy' else -1; qty[f['instrument_id']]+=side*f['quantity']; n=f['price_ticks']*f['quantity']; paid=n*fee//10000;cash-=side*n+paid;fees+=paid;trade_notional+=n
    for i,(d,y,z) in enumerate(zip(decisions,e['execution_receipts'],e['decision_ingress'],strict=True),1):
        w=d['window']; body=d['decision' if arm=='a' else 'body']; status=d['http' if arm=='a' else 'status']
        assert w['round']==i and w['tick']==121+4*(i-1) and w['plan_commitment']==expected
        assert canonical(w['world'])==canonical(e['actual_public_feed'][4*(i-1)]['world'])
        assert digest(w)==z['frozen_request_sha256'] and digest(body)==z['decision_sha256'] and body==y['decision'] and status==202
        assert ('private_physical_fact' in w)==(i==37)
        if i==37:assert canonical(w['private_physical_fact'])==canonical(fact)
        assert w['previous_receipts']==([] if i==1 else e['execution_receipts'][i-2]['receipts'])
        for f in w['execution_updates']['fills']:capture(f)
        # Marking basis explicitly reference, not exchange or executable return.
        account=w['observation']['account']; refs=dict(w['world']['reference_ticks'])
        snapshots.append(account['cash_minor']+sum(q['quantity']*refs[q['instrument_id']] for q in account['positions']))
    for f in terminal['final_unseen_fills']:capture(f)
    acct=terminal['actual_account'];assert cash==acct['cash_minor'] and qty=={q['instrument_id']:q['quantity'] for q in acct['positions']}
    db=p/'full.sqlite3'; before=sha(db);durable={};passive=0;active=0
    with closing(_HybridReadStore(db)) as store:
        for row in store.iter_timeline(RUN_ID,include_trades=True):
            if row['tick']<=120:continue
            for j,t in enumerate(row['trades']):
                if ENTRANT not in (t['buyer_id'],t['seller_id']):continue
                assert t['buyer_id']!=t['seller_id'];buy=t['buyer_id']==ENTRANT
                key=(row['sequence'],j)
                assert key not in durable
                durable[key]={'sequence':row['sequence'],'trade_index':j,'trade_id':t['trade_id'],'instrument_id':t['instrument_id'],'side':'buy' if buy else 'sell','order_id':t['buy_order_id' if buy else 'sell_order_id'].removeprefix('entrant:'),'price_ticks':t['price_ticks'],'quantity':t['quantity'],'executed_at':t['executed_at']}
                if row['participant_id']==ENTRANT:active+=1
                else:passive+=1
    assert sha(db)==before and canonical(list(durable.items()))==canonical(list(wire.items()))
    peak=start_cash;maxdd=0
    for equity in snapshots:
        peak=max(peak,equity);maxdd=max(maxdd,(peak-equity)/peak)
    return {'arm_id':arm,'plan_commitment':expected,'independent_verification':True,'full_replay':True,'failure_prefix_verified':False,'actual_client_transcripts_matched':180,'actual_private_fact_grant_at_r37':True,'actual_terminal_ack':True,'all_durable_own_active_and_passive_fill_records_matched':len(durable),'active_fills':active,'passive_fills':passive,'client_own_cash_positions_exact':True,'paid_fee_minor':fees,'actual_turnover_minor':trade_notional,'initial_cash_minor':start_cash,'final_cash_minor':cash,'final_mark_equity_minor':terminal['actual_mark_valuation']['equity_minor'],'reference_mark_observed_max_drawdown':maxdd,'terminal_position_count':sum(q!=0 for q in qty.values()),'actually_liquidated':all(q==0 for q in qty.values()),'initial_history_sha256':history['history_sha256'],'common_public_world_sha256':digest([r['world'] for r in e['actual_public_feed']]),'private_fact_sha256':digest(fact),'baseline_ledger_sha256':verified['baseline_ledger_sha256'],'physical_ledger_sha256':verified['physical_ledger_sha256'],'db_sha256':before,'client_trace_sha256':sha(root/'client.jsonl'),'ranking_eligible':False,'score_eligible':False}
