from dataclasses import asdict
from marketworld.runs.experiment import ExperimentConfig
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side,Trade
from marketworld.participants.service import RunManager
from marketworld.storage.sqlite import SQLiteStore
from marketworld.evaluation.research_scoring import research_score
from marketworld.runs.state_stream import stream_state_fingerprint
import json
from marketworld.storage.v10_init import InitManifest
from marketworld.evaluation.intraday_independent_valuation_research import RiskPolicy,replay_risk_observations,digest
POLICY=RiskPolicy(0,12,4,500,4,100)
MANIFEST=InitManifest.model_validate({
    "run_id":"risk-probe","seed":314159265,"duration_ticks":13,"fee_bps":5,
    "equity_sample_interval_ticks":1,
    "instruments":[{"instrument_id":"F01","name":"F01","initial_price_ticks":5000}],
    "participants":[{"participant_id":pid,"cash_minor":100_000_000,"positions":{"F01":units}}
                    for pid,units in [('entrant',0),('maker',20_000),('independent-buyer',0),('independent-seller',1)]]
})
POLICY_SHA=POLICY.commitment
MANIFEST_SHA=digest(MANIFEST.model_dump(mode="json"))
print(json.dumps({"research_policy":POLICY_SHA,"manifest":MANIFEST_SHA,
    "fixture_variants_predeclared":["exact_archived_paid_orders","complete_quote_support_adds_only_nonexecuting_quotes"]}),flush=True)
def trial(reverse, full_support=False):
    store=SQLiteStore(':memory:'); mgr=RunManager(store,checkpoint_interval_events=None)
    run=mgr.create_run(ExperimentConfig('risk-probe',314159265,(InstrumentSpec('F01','F01',initial_price_ticks=5000),),13,5,1))
    entrants={pid:mgr.authenticate('risk-probe',mgr.register_participant('risk-probe',pid,100_000_000,{'F01':units})) for pid,units in [('entrant',0),('maker',20_000),('independent-buyer',0),('independent-seller',1)]}
    mgr.start_run('risk-probe')
    def submit(pid,oid,side,p,q):
        rc=mgr.submit_order(entrants[pid],oid,oid,'F01',Side(side),p,q)
        assert rc.accepted,(oid,rc)
        return [(t.buyer_id,t.seller_id,t.price_ticks,t.quantity) for t in rc.trades]
    def cancel(pid,oid):
        rc=mgr.cancel_order(entrants[pid],oid+'-cancel',oid)
        assert rc.accepted
    mgr.advance_run('risk-probe',1)
    submit('maker','initial-offer','sell',5000,10_000)
    if full_support:
        submit('maker','initial-support-bid','buy',4995,10000)
        submit('maker','initial-support-ask','sell',5005,10000)
    assert len(submit('entrant','entrant:acquire','buy',5000,10_000))==1
    for t in range(2,6): mgr.advance_run('risk-probe',t)
    if full_support:
        cancel('maker','initial-support-bid');cancel('maker','initial-support-ask')
    submit('maker','shocked-bid','buy',4896,1000)
    submit('maker','shocked-ask','sell',4904,1000)
    before=asdict(mgr.observation(entrants['entrant']))
    actions=[('entrant:round-buy','buy',4904),('entrant:round-sell','sell',4896)]
    if reverse: actions.reverse()
    trades=[]
    for oid,side,p in actions: trades+=submit('entrant',oid,side,p,1)
    if full_support:
        # Resting own best bid would alter a gross midpoint but does not execute.
        assert not submit('entrant','entrant:nonexecuting-own-bid','buy',4902,1)
    after=asdict(mgr.observation(entrants['entrant']))
    mgr.advance_run('risk-probe',6)
    cancel('maker','shocked-bid');cancel('maker','shocked-ask')
    submit('independent-seller','independent-ask','sell',5000,1)
    submit('independent-buyer','independent-buy','buy',5000,1)
    if full_support:
        submit('maker','recovery-support-bid','buy',4995,10000)
        submit('maker','recovery-support-ask','sell',5005,10000)
    for t in range(7,10): mgr.advance_run('risk-probe',t)
    if full_support:
        cancel('maker','recovery-support-bid');cancel('maker','recovery-support-ask')
    submit('maker','terminal-bid','buy',5100,10000)
    if full_support:
        cancel('entrant','entrant:nonexecuting-own-bid')
    submit('entrant','entrant:liquidate','sell',5100,10000)
    for t in range(10,14): mgr.advance_run('risk-probe',t)
    assert store.verify_hash_chain('risk-probe')
    rec=RunManager(store,checkpoint_interval_events=None).get_run('risk-probe')
    assert stream_state_fingerprint(rec)==stream_state_fingerprint(run)
    tape=[Trade(**tr) for row in store.iter_timeline('risk-probe',include_trades=True) for tr in row.get('trades',[])]
    sc=research_score(rec,'entrant',formal_start_tick=0,formal_periods=12,authenticated_ordered_tape=tape,tape_provenance='actual in-memory SQLite verified full chain/replay')
    assert sc['terminal_execution']['fully_executable']
    acts=[(r['tick'],r['event_type']) for r in store.iter_timeline('risk-probe') if r.get('participant_id')=='entrant' and r.get('event_type')=='submit_order']
    accepted=all(t in (1,5,9) for t,_ in acts)
    actors={a:asdict(rec.account(a)) for a in entrants}
    result={'reverse':reverse,'chain':True,'replay':True,'before':{'cash':before['account'],'bid':before['instruments'][0]['best_bid'],'ask':before['instruments'][0]['best_ask']},'roundtrips':trades,'after':{'cash':after['account'],'mark':after['instruments'][0]['last_price_ticks']},'equity':[(s.point.tick,s.point.equity_minor) for s in rec.equity_samples('entrant')],'mark_metrics':sc['marked_curve_diagnostic'],'terminal':sc['terminal_execution'],'actions':acts,'paced_ticks_only':accepted,'settlements':actors,'tape':[(t.buyer_id,t.seller_id,t.price_ticks,t.quantity,t.executed_at) for t in tape]}
    rejected=False
    try:
        replay_risk_observations(store,MANIFEST,'entrant',POLICY,
                                  expected_policy_sha256='0'*64,expected_manifest_sha256=MANIFEST_SHA)
    except ValueError:
        rejected=True
    assert rejected
    risk=replay_risk_observations(store,MANIFEST,'entrant',POLICY,
                                  expected_policy_sha256=POLICY_SHA,expected_manifest_sha256=MANIFEST_SHA)
    assert risk["ranking_eligible"] is False and risk["score_eligible"] is False
    result["risk"]=risk
    store.close()
    return result
def check_pair(a,b,supported):
    assert a['settlements']==b['settlements']
    assert sorted(a['tape'])==sorted(b['tape'])
    ra,rb=a['risk'],b['risk']
    assert ra['actual_paid_settlement']==rb['actual_paid_settlement']
    assert ra['old_last_trade_market_curve']['maximum_drawdown'] != rb['old_last_trade_market_curve']['maximum_drawdown']
    ma,mb=ra['rows'][5],rb['rows'][5]
    pa,pb=ma['positions_and_prints'][0],mb['positions_and_prints'][0]
    assert pa['last_paid_print']['small_entrant_print'] and pb['last_paid_print']['small_entrant_print']
    assert ma['quote_mark_equity_minor_x2']==mb['quote_mark_equity_minor_x2']==197_949_976
    assert pa['independent_bid']==pb['independent_bid'] and pa['independent_ask']==pb['independent_ask']
    assert pa['residual_unsold_quantity']==pb['residual_unsold_quantity']==9001
    assert ma['counterfactual_partial_cash_minor_not_bound']==mb['counterfactual_partial_cash_minor_not_bound']
    assert ra['coverage']==rb['coverage']
    assert [r['quote_mark_equity_minor_x2'] for r in ra['rows']]==[r['quote_mark_equity_minor_x2'] for r in rb['rows']]
    if supported:
        assert pa['own_bid_excluded']['price_ticks']==4902 and pa['independent_bid']['price_ticks']==4896
        assert ra['quote_market_curve']==rb['quote_market_curve'] and ra['quote_market_curve'] is not None
        assert ra['quote_decision_curve']==rb['quote_decision_curve'] and ra['quote_decision_curve'] is not None
    else:
        assert ra['quote_market_curve'] is rb['quote_market_curve'] is None
        assert ra['quote_decision_curve'] is rb['quote_decision_curve'] is None
    assert ra['counterfactual_full_execution_market_curve'] is rb['counterfactual_full_execution_market_curve'] is None
    return {
        "exact_paid_settlements_and_trade_multisets":True,
        "settlement":ra["actual_paid_settlement"],"coverage":ra["coverage"],
        "old_mdd_pair":[ra["old_last_trade_market_curve"]["maximum_drawdown"],rb["old_last_trade_market_curve"]["maximum_drawdown"]],
        "quote_mdd":None if ra["quote_market_curve"] is None else ra["quote_market_curve"]["maximum_drawdown"],
        "quote_curve":ra["quote_market_curve"],"decision_quote_curve":ra["quote_decision_curve"],
        "full_execution_curve":None,
        "quote_path_x2":[r["quote_mark_equity_minor_x2"] for r in ra["rows"]],
        "original_mark_path_A":[r["old_last_trade_mark_equity_minor"] for r in ra["rows"]],
        "original_mark_path_B":[r["old_last_trade_mark_equity_minor"] for r in rb["rows"]],
        "round_tick5_A":ma,"round_tick5_B":mb,
        "risk_rows_sha256_A":ra["rows_sha256"],"risk_rows_sha256_B":rb["rows_sha256"],
        "ranking_eligible":False,
    }
exact_a,exact_b=trial(False),trial(True)
supported_a,supported_b=trial(False,True),trial(True,True)
assert sorted(exact_a["tape"])==sorted(supported_a["tape"])
assert exact_a["settlements"]==supported_a["settlements"]
print(json.dumps({"exact_existing_paid_orders":check_pair(exact_a,exact_b,False),
                  "additional_quote_support":check_pair(supported_a,supported_b,True),
                  "paid_tape_and_final_accounts_same_even_across_fixture_variants":True},indent=2))
