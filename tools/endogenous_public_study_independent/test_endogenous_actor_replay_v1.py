"""Pure source-only fixtures; no world, market, DB, or research seed."""
from collections import Counter
from dataclasses import asdict, replace
from types import SimpleNamespace
import unittest
from marketworld.market.accounting import AccountState
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.market import MarketSnapshot
from marketworld.scenarios import background_market_carry_actor_research as host
from marketworld.scenarios.endogenous_policy import EndogenousPolicy,actor_preference
from marketworld.scenarios.economic_world import PublicWindow,Disclosure,PublicNews,PublicSentiment
from endogenous_actor_replay_v1 import *

SEED=0
spec=InstrumentSpec("F01","fixture",initial_price_ticks=3500)
def q(last=3500,t=None,b=None,a=None,halt=False):
    return MarketSnapshot("F01","fixture",0,(b,10) if b else None,(a,10) if a else None,last,3500,last,last,0,0,t,halt)
def public(day,win=0,report=None,news=(),mark=100):
    return PublicWindow(day,win,10000,(report,) if report else (),tuple(news),(("F01",mark),),(("composite",mark),))
def d(day,eq,inc,ref=100):
    return Disclosure("F01",day-2,day,eq,inc,10000,ref)
def actor(role):
    return host.BackgroundTrader("fixture-"+role,"F01",role,4,100000,10)
def raw(rows):
    return [asdict(i) for i in rows]

class IndependentFixture(unittest.TestCase):
    def test_all_five_role_formulas_on_fixed_adversarial_cuts(self):
        hp=EndogenousPolicy({"F01":1000});vp=PublicInputs({"F01":1000},{"F01":"energy"})
        spread=None
        # Multiple stale/no-print/one-sided/active/halted cuts; cross report boundary;
        # mutate completely unused nominal marks on independent side.
        snapshots=(q(last=999999),q(last=3500,t=1,b=3490,a=3510),q(last=3550,t=2,b=3490),q(last=3500,t=3,a=3600),q(last=999999,b=3400,a=3550),q(halt=True))
        count=0;seed=SEED
        for tick in range(1,123):
            day,sub=(tick-121,0) if tick<=120 else divmod(tick-121,24)
            report=d(day,1800000 if tick%3==0 else 6600000,(-25 if tick%2 else 35)*tick) if sub==0 and tick>2 else None
            snap=snapshots[(tick-1)%len(snapshots)]
            window=public(day,sub,report)
            hp.advance_public(window);hp.start_market_window({"F01":spec},{"F01":snap},tick)
            vp.update(replace(window,reference_ticks=(("F01",987654),)))
            self.assertEqual(vp.report_digest,hp.report_digest)
            m,spread=observation(spec,snap,tick,spread)
            self.assertEqual(m,asdict(hp._market["F01"]))
            for role in host.ROLES:
                a=actor(role);pref=preference(seed,a.participant_id)
                self.assertEqual(pref,asdict(actor_preference(seed,a.participant_id)))
                for cash,pos,res in ((100000,10,1),(1,0,0),(30000,20,100),(100000,0,0)):
                    ac=AccountState(a.participant_id,cash,{"F01":pos},res)
                    scale=valuation(spec,vp.reports["F01"],1000,pref) if role=="value" else anchor(spec,snap,tick)[0]
                    self.assertEqual(scale,hp.reserve_scale(a,spec,snap,seed,tick))
                    prior=host.PriorTradedClose(3500,1,120) if tick>120 else None
                    old=intents(a,spec,snap,ac,tick,seed,5,123,m,scale,pref,(3500,1,120) if tick>120 else None)
                    new=hp.intentions(a,spec,snap,seed,tick,ac,5,123,prior)
                    self.assertEqual(old,raw(new));count+=1
                    if role!="maker" and tick>120:
                        cap=passive_cap(a,snap,ac,old[0],pref) if old else None
                        cap2=hp.passive_quantity_cap(a,snap,ac,new[0],seed) if new else None
                        self.assertEqual(cap,cap2)
                        co=Counter();actual={}
                        sized=size_nonmaker(a,ac,old,scale,seed,5,cap,co)
                        hs=host._size_nonmaker_intents(new,a,spec,scale,seed,ac,5,actual,quantity_cap=cap2)
                        self.assertEqual(sized,raw(hs));self.assertEqual(dict(co),actual[a.role])
                        for i,hi in zip(sized,hs,strict=True):
                            for ac2 in (ac,replace(ac,cash_minor=ac.reserved_cash_minor)):
                                f=fresh(i,ac2,a,5);hf=host._fresh_cash_submission(hi,a,spec,5,lambda _:ac2)
                                self.assertEqual(f,asdict(hf) if hf else None)
                                record_final(co,old[0]["quantity"],i,f)
                                host._record_final_role_intent(a.role,new[0].quantity,hi,hf,actual)
                                self.assertEqual(dict(co),actual[a.role])
        self.assertEqual(count,2440)
    def test_released_signal_decay_and_correction(self):
        host_sent=PublicSentiment(24);our=PublicInputs({"F01":1000},{"F01":"energy"})
        n=PublicNews("r","rumor",True,"energy",1000)
        c=PublicNews("c","correction",False,"energy",0,"r")
        for tick in range(1,124):
            day,sub=(tick-121,0) if tick<=120 else divmod(tick-121,24)
            ws=public(day,sub,news=(n,) if tick==119 else ((c,) if tick==123 else ()))
            self.assertEqual(our.update(ws)["F01"],dict(host_sent.update(ws))["energy"])
    def test_zero_paid_day_null_and_day_coordinate(self):
        # Fictional receipt only; never used to represent actual new market.
        roster=(SimpleNamespace(participant_id="b",role="value",initial_cash_minor=100,initial_quantity=3),
                SimpleNamespace(participant_id="s",role="maker",initial_cash_minor=100,initial_quantity=3))
        symbols=tuple(f"F{i:02d}" for i in range(1,21));p=PaidCoverage(symbols,roster)
        t=SimpleNamespace(trade_id="fiction",instrument_id="F01",buyer_id="b",seller_id="s",buy_order_id="bo",
                          sell_order_id="so",executed_at=361,quantity=2,price_ticks=10)
        p.trade(t,"b","bo",361,"buy")
        with self.assertRaises(ValueError):p.trade(t,"b","bo",361,"buy")
        p.quotes={(s,w):(True,Fraction(10),100,200) for s in symbols for w in range(1,721)}
        r=p.result(require_quotes=True);rows=r["periods"]["after_public"]["symbols"]["F01"]
        self.assertEqual(rows["two_sided_unhalted_windows"],72)
        self.assertEqual(rows["paid_and_two_sided_windows"],1)
        self.assertEqual(rows["median_gross_bid_depth_shares"],{"numerator":100,"denominator":1})
        self.assertEqual(rows["day_rows"][0]["paid_vwap"],{"numerator":10,"denominator":1})
        self.assertIsNone(rows["day_rows"][1]["paid_vwap"]);self.assertFalse(rows["all_days_paid"])
        self.assertEqual(rows["paid_opportunity_blocks"],1);self.assertFalse(rows["meets_75_percent_blocks"])
        self.assertEqual(r["formal_role_paid_flow"]["value"]["taker_paid_shares"],2)
        self.assertEqual(r["formal_role_paid_flow"]["maker"]["resting_paid_shares"],2)
    def test_unreleased_and_duplicate_public_observations_rejected(self):
        p=PublicInputs({"F01":1000},{"F01":"energy"})
        with self.assertRaises(ValueError):p.update(public(-120,report=d(-119,10,0)))
        p=PublicInputs({"F01":1000},{"F01":"energy"});r=d(-120,10,0)
        with self.assertRaises(ValueError):p.update(replace(public(-120,report=r),disclosures=(r,r)))
        with self.assertRaises(ValueError):anchor(spec,q(t=2),1)
    def test_all_roster_one_window_order_and_digests_fictional(self):
        from marketworld.participants.service import ActionReceipt
        from marketworld.scenarios.economic_world import INDUSTRIES
        ss=tuple(InstrumentSpec(f"F{i:02d}",f"F{i:02d}",initial_price_ticks=3500) for i in range(1,21))
        shares={s.instrument_id:10000000 for s in ss};industry={s:INDUSTRIES[j%len(INDUSTRIES)] for j,s in enumerate(shares)}
        roster=host.build_roster(ss,100,SEED,liquidity_profile="notional-v1",listed_shares=shares,
                background_role_allocation_policy="seeded-value-coverage-v1")
        hp=EndogenousPolicy(shares);ar=ActorReplay(roster,shares,industry,SEED,5)
        book={s:replace(q(last=3500,t=None,b=3490,a=3510),instrument_id=s,name=s) for s in shares}
        accounts={a.participant_id:AccountState(a.participant_id,a.initial_cash_minor,{a.symbol:a.initial_quantity}) for a in roster}
        fixture=SimpleNamespace(current_tick=1,config=SimpleNamespace(instruments=ss),
                                snapshot=lambda s:book[s],account=lambda pid:accounts[pid])
        row=PublicWindow(-120,0,10000,(),(),tuple((s,999999) for s in shares),(("composite",999999),))
        hp.advance_public(row);hp.start_market_window({s.instrument_id:s for s in ss},book,1)
        expected=[]
        for maker in (True,False):
            group=sorted((a for a in roster if (a.role=="maker")==maker),key=lambda a:a.participant_id)
            host.SeededRandomStreams(SEED).stream(f"background-refresh:seeded-phase-permutation-v1:{'maker' if maker else 'taker'}:1").shuffle(group)
            for a in group:
                spec2=next(s for s in ss if s.instrument_id==a.symbol)
                for i in hp.intentions(a,spec2,book[a.symbol],SEED,1,accounts[a.participant_id],5,0,None):
                    f=host._fresh_cash_submission(i,a,spec2,5,lambda _:accounts[a.participant_id])
                    if f is not None:
                        expected.append((a.participant_id,host._order_id(a,1,f.slot),asdict(f)))
                        hp.record_submission(a,1,f,True,0)
        actual=[]
        for a,oid,payload,final in ar.actions(fixture,row):
            actual.append((a.participant_id,oid,final))
            receipt=ActionReceipt(oid,"fictional",a.participant_id,"submit_order",True,1,0,())
            ar.observe(1,a,payload,final,receipt)
        self.assertGreater(len(actual),0);self.assertEqual(actual,expected)
        self.assertEqual(ar.audit_record(),hp.audit_record())
    def test_digests_bound_to_every_candidate_and_final(self):
        # Simple fictional pure transcript; no real exchange execution.
        h=EndogenousPolicy({"F01":1000});inp=PublicInputs({"F01":1000},{"F01":"energy"})
        snap=q(last=3500,t=1,b=3490,a=3510);ws=public(-120,report=d(-120,3500000,0))
        h.advance_public(ws);h.start_market_window({"F01":spec},{"F01":snap},1)
        inp.update(ws);market,_=observation(spec,snap,1,None)
        market_hash=extend("0"*64,dict(tick=1,observations={"F01":market},pre_cancel_snapshots={"F01":asdict(snap)}))
        self.assertEqual(h.audit_record()["market_digest"],market_hash)
        a=actor("value");ac=AccountState(a.participant_id,100000,{"F01":20})
        p=preference(SEED,a.participant_id);scale=valuation(spec,inp.reports["F01"],1000,p)
        ours=intents(a,spec,snap,ac,1,SEED,5,0,market,scale,p,None)
        hi=h.intentions(a,spec,snap,SEED,1,ac,5,0,None)
        self.assertEqual(ours,raw(hi))
        cash,pos,avail=balance(ac,"F01")
        payload=dict(tick=1,actor=a.participant_id,symbol=a.symbol,role=a.role,prefs=p,report_digest=inp.report_digest,
                     valuation=scale,scale=scale,market=market,snapshot=asdict(snap),cash=cash,position=pos,available=avail,
                     fee_bps=5,sentiment_bps=0,intents=ours)
        self.assertEqual(h.audit_record()["intent_digest"],extend("0"*64,payload))
        if hi:
            h.record_submission(a,1,hi[0],True,0)
            self.assertEqual(h.audit_record()["submission_digest"],extend("0"*64,dict(tick=1,actor=a.participant_id,intent=ours[0],accepted=True,fills=0)))
if __name__=="__main__":
    unittest.main()
