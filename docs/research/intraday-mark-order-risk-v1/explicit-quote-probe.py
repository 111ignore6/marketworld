from dataclasses import asdict
from marketworld.runs.experiment import ExperimentConfig
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side,Trade
from marketworld.participants.service import RunManager
from marketworld.storage.sqlite import SQLiteStore
from marketworld.evaluation.research_scoring import research_score
from marketworld.runs.state_stream import stream_state_fingerprint
import json
def trial(reverse):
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
    assert len(submit('entrant','entrant:acquire','buy',5000,10_000))==1
    for t in range(2,6): mgr.advance_run('risk-probe',t)
    submit('maker','shocked-bid','buy',4896,1000)
    submit('maker','shocked-ask','sell',4904,1000)
    before=asdict(mgr.observation(entrants['entrant']))
    actions=[('entrant:round-buy','buy',4904),('entrant:round-sell','sell',4896)]
    if reverse: actions.reverse()
    trades=[]
    for oid,side,p in actions: trades+=submit('entrant',oid,side,p,1)
    after=asdict(mgr.observation(entrants['entrant']))
    mgr.advance_run('risk-probe',6)
    cancel('maker','shocked-bid');cancel('maker','shocked-ask')
    submit('independent-seller','independent-ask','sell',5000,1)
    submit('independent-buyer','independent-buy','buy',5000,1)
    for t in range(7,10): mgr.advance_run('risk-probe',t)
    submit('maker','terminal-bid','buy',5100,10000)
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
    store.close()
    return result
a,b=trial(False),trial(True)
assert a['settlements']==b['settlements']
assert sorted(a['tape'])==sorted(b['tape'])
assert a['after']['cash']==b['after']['cash']
print(json.dumps({'armA':a,'armB':b,'exact_settlements_and_trade_multisets':True},indent=2))
