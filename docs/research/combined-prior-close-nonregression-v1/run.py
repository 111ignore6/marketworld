"""Research-only exact V2 six-window paired sizing run; no production patch."""
import hashlib,json,pathlib,sys,time,os,importlib.util,dataclasses
import marketworld.scenarios.economic_trial as trial
import marketworld.scenarios.background_market as base
from marketworld.scenarios.economic_world import WorldConfig,build_firms
ROOT=pathlib.Path('/tmp/mw-anchor-nonregression')
variant,seed_text,scenario=sys.argv[1:4]
seed=int(seed_text)
assert variant in ('original','candidate')
p=ROOT/variant;p.mkdir(exist_ok=True)
out=p/f'{seed}-{scenario}'
trace=p/f'{seed}-{scenario}.trace.jsonl'
background_trace=p/f'{seed}-{scenario}.background.jsonl'
settings=dict(background_group_traders=16,maker_depth_multiplier=1,maker_policy="inventory-v1",liquidity_profile="notional-v1",maker_quote_anchor_policy="reference-on-untraded-v1",background_role_allocation_policy="seeded-stratified-v1",willingness_policy="bounded-willingness-v1",history_mode="continuous-v1",world_model="economic-network-accounting-v2")
config=WorldConfig(seed,scenario,firms=20,background_traders=100)
assert trial.execute_background_window is base.execute_background_window
candidate=None;candidate_sha=None
if variant=='candidate':
    candidate_file=pathlib.Path(sys.argv[4]);candidate_sha=hashlib.sha256(candidate_file.read_bytes()).hexdigest()
    assert candidate_sha==sys.argv[5]
    spec=importlib.util.spec_from_file_location("marketworld.scenarios.candidate_background_market",candidate_file)
    candidate=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=candidate
    spec.loader.exec_module(candidate)
sourcefiles=['economic_trial.py','economic_world.py','network_world.py','network_accounting.py','background_market.py']
source_sha256={s:hashlib.sha256((pathlib.Path(base.__file__).parent/s).read_bytes()).hexdigest() for s in sourcefiles}
expected=json.loads((pathlib.Path('/tmp/mw-sizing-nonregression-a/oldproof/precommit.json')).read_text())['source_sha256']
assert source_sha256==expected,(source_sha256,expected)
assert variant=='candidate'
anchors={};records=[]
orig_advance=trial.RunManager.advance_run
orig_intents=candidate.background_intents
def advance(self,run_id,tick,*a,**kw):
    if run_id=='economic-trial' and 121<=tick<=300 and (tick-121)%6==0 and self.get_run(run_id).current_tick==tick-1:
        assert tick not in anchors
        anchors[tick]=candidate.capture_prior_traded_closes(self,run_id,tick-1)
    return orig_advance(self,run_id,tick,*a,**kw)
def observed(trader,spec,snapshot,mark,seed,window,**opts):
    intents=orig_intents(trader,spec,snapshot,mark,seed,window,**opts)
    if trader.role=='momentum':
        prior=anchors[121+((window-121)//6)*6][trader.symbol]
        shading=mark*opts.get('sentiment_bps',0)//80000
        signal=snapshot.last_price_ticks-prior.price_ticks+shading if snapshot.last_trade_tick is not None and prior.price_ticks is not None else None
        side=intents[0].side.value if intents else None
        if side:assert signal and (side=='buy')==(signal>0)
        records.append(dict(actor=hashlib.sha256(trader.participant_id.encode()).hexdigest()[:12],symbol=trader.symbol,tick=window,last=snapshot.last_price_ticks,last_tick=snapshot.last_trade_tick,prior=dataclasses.asdict(prior),shading=shading,signal=signal,side=side,old_signal=(snapshot.last_price_ticks or mark)-(snapshot.open_price_ticks or mark)+shading))
    return intents
trial.RunManager.advance_run=advance
candidate.background_intents=observed
with trace.open('x') as f,background_trace.open('x') as bf:
    f.write(json.dumps({"type":"manifest","seed":seed,"scenario":scenario,"variant":variant,"candidate_sha256":candidate_sha,"industry":{z.symbol:z.industry for z in build_firms(config)},"settings":settings,"source_sha256":source_sha256})+'\n')
    def wrap(manager,run_id,roster,principals,references,seed_value,window,**kwargs):
        assert window>=121 and seed_value==seed
        if window==121:
            bf.write(json.dumps({"type":"formal_roster","roster":[dataclasses.asdict(t) for t in roster]})+'\n')
        audit={}
        if variant=='candidate':
            result=candidate.execute_background_window(manager,run_id,roster,principals,references,seed_value,window,role_sizing_policy='role-notional-sizing-v1',role_sizing_audit=audit,momentum_anchor_policy='prior-traded-close-v1',momentum_anchors=anchors[121+((window-121)//6)*6],formal_tick_offset=120,windows_per_day=6,**kwargs)
        else:
            result=base.execute_background_window(manager,run_id,roster,principals,references,seed_value,window,**kwargs)
        bf.write(json.dumps({"tick":window,"result":dataclasses.asdict(result),"role_sizing_audit":audit},separators=(',',':'))+'\n')
        return result
    trial.execute_background_window=wrap
    def decide(request):
        w=request["world"]; obs=request["observation"]
        d={k:request[k] for k in ["round","tick","public_sentiment_bps"]}
        d.update(world=w,quotes=obs["instruments"],account=obs["account"],market_revision=obs["market_revision"])
        f.write(json.dumps(d,separators=(',',':'))+'\n')
        return trial.cash_baseline(request)
    report=trial.run_economic_trial(config,out,decide,**settings)
assert len(anchors)==30 and len(records)==2880
(p/f'{seed}-{scenario}.anchors.json').write_text(json.dumps(dict(anchors={t:{k:dataclasses.asdict(v) for k,v in a.items()} for t,a in anchors.items()},records=records)))
print(json.dumps(dict(seed=seed,scenario=scenario,variant=variant,wall=report['wall_seconds'],verified=report['recovery_verified'],network_verified=report['network_accounting']['independent_recovery_verified'])))
