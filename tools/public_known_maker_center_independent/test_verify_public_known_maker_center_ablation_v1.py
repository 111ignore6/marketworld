"""Source-only independent maker formula/trace/plan boundary tests (no DB)."""
from dataclasses import dataclass,asdict,field
from pathlib import Path
from types import SimpleNamespace as NS
import importlib.util,sys,unittest
from unittest.mock import patch
import public_known_maker_center_metrics_v1 as m
if "public_known_hold_pair_verifier_v1" not in sys.modules:
    spec=importlib.util.spec_from_file_location("public_known_hold_pair_verifier_v1",Path(__file__).with_name("verify_public_known_hold_pair_v1.py"))
    mod=importlib.util.module_from_spec(spec);sys.modules[spec.name]=mod;spec.loader.exec_module(mod)
import verify_public_known_maker_center_ablation_v1 as v

@dataclass
class Trader:
    participant_id:str="maker";symbol:str="F01";role:str="maker";lots:int=10;initial_quantity:int=100
@dataclass
class Spec:
    instrument_id:str="F01";min_price_ticks:int=1;max_price_ticks:int=10000;lot_size:int=1
@dataclass
class Snap:
    instrument_id:str="F01";last_price_ticks:int=1050;last_trade_tick:int|None=312
    best_bid:tuple=(940,10);best_ask:tuple=(960,10);trading_halted:bool=False
@dataclass
class Account:
    account_id:str="maker";cash_minor:int=100000;reserved_cash_minor:int=0
    positions:dict=field(default_factory=lambda:{"F01":100});reserved_positions:dict=field(default_factory=dict)
    @property
    def available_cash_minor(self):return self.cash_minor-self.reserved_cash_minor
    def available_position(self,s):return self.positions.get(s,0)-self.reserved_positions.get(s,0)

class Tests(unittest.TestCase):
    def test_independent_formula_and_fresh_cap(self):
        a=Account()
        terms,orders=v._independent_maker_candidate(Trader(),Spec(),Snap(),a,1000,900,1000,5)
        self.assertEqual(terms,{"reference":1000,"center_reference":900,"maker_last":1050,"spread":1,"shading":12,"midpoint":949})
        self.assertEqual(orders,[{"slot":"bid","side":"buy","price_ticks":948,"quantity":15},{"slot":"ask","side":"sell","price_ticks":950,"quantity":15}])
        a.reserved_cash_minor=99051
        self.assertEqual(v._fresh_independent(orders[0],a,5)["quantity"],1)
        a.reserved_cash_minor=100000
        self.assertIsNone(v._fresh_independent(orders[0],a,5))
        q=Snap(last_trade_tick=None);terms,_=v._independent_maker_candidate(Trader(),Spec(),q,Account(),1000,900,1000,5)
        self.assertEqual(terms["maker_last"],1000)
        self.assertEqual(v._independent_maker_candidate(Trader(),Spec(),Snap(trading_halted=True),Account(),1000,900,1000,5),(None,[]))
    def test_fictional_plan_shape_rejects_wrong_tick_missing_future_or_preeffect_shift(self):
        # Fictional references, no nominal-world generation or attestation.
        rows=[{"market_window":w,"logical_tick":120+w,"reference_ticks":[[s,1000] for s in m.SYMBOLS]} for w in range(1,721)]
        import copy
        p={"version":"marketworld-public-known-maker-center-plan-v1","prereg_commit":v.PREREG,
           "original_safe_sha256":m.ANCHOR_SHA,"original_pair_sha256":m.ANCHOR_PAIR,"known_seed":314159265,"stimulus_sha256":v.STIMULUS,
           "H0_nominal_ledger_sha256":"724450b8fdd4e2a32dea1196a6a2f71ffa2055a28e536a4cd5c55605028fd5f8",
           "H_nominal_ledger_sha256":"674a5e8d4adc20c12149cb1bceafcbea08504f33cb140b72dd210e53a5fc67bb",
           "H0_rows":rows,"H_rows":copy.deepcopy(rows),"active_market_windows":[193,720],
           "scope":"maker-midpoint-reference-coefficient-only","no_H0_actual_rerun":True,"ranking_eligible":False}
        def load(o):
            for k in ("H0","H"):o[k+"_reference_sha256"]=v.sha(v.canonical(o[k+"_rows"]))
            raw=v.canonical(o);return v._plan(raw,{"maker_center_plan_sha256":v.sha(raw)})
        self.assertEqual(load(copy.deepcopy(p))["H0_rows"],rows)
        for mode in ("future","wrong_tick","wrong_scope","early"):
            q=copy.deepcopy(p)
            if mode=="future":q["H_rows"].pop()
            if mode=="wrong_tick":q["H_rows"][192]["logical_tick"]+=1
            if mode=="wrong_scope":q["active_market_windows"]=[192,720]
            if mode=="early":
                for r in q["H_rows"][:24]:r["reference_ticks"][0][1]+=1
            with self.subTest(mode=mode),self.assertRaises(ValueError):load(q)
    def test_exact_single_arm_manifest_and_fee_edition_link(self):
        p={"arm":{"arm_commitment":"a"*64,"manifest_sha256":"b"*64,"fee_edition_sha256":"c"*64}}
        rec={"arm_kind":"H","arm_commitment":"a"*64,"manifest_sha256":"b"*64,"fee_edition_sha256":"c"*64}
        # Single-arm precommit has no arms key. The earlier copied function
        # raised KeyError at exactly this point on actual well-formed input.
        self.assertNotIn("arms",p)
        v._single_arm_linkage(rec,p,"a"*64)
        for k,x in (("arm_kind","H0"),("arm_commitment","0"*64),("manifest_sha256","1"*64),("fee_edition_sha256","2"*64)):
            with self.subTest(field=k),self.assertRaises(ValueError):
                v._single_arm_linkage({**rec,k:x},p,"a"*64)
        with self.assertRaises(ValueError):v._single_arm_linkage(rec,p,"3"*64)
    def fixture(self,mutate=None):
        actor=Trader();zero=Trader(participant_id="zero")
        q=Snap();halt=Snap(trading_halted=True);account=Account();zero_ac=Account(account_id="zero")
        spec=Spec();terms,candidates=v._independent_maker_candidate(actor,spec,q,account,1000,900,1000,5)
        def row(t,q,a,terms,candidates):
            return {"participant_id":t.participant_id,"symbol":"F01","logical_tick":313,
              "true_reference_input":1000,"shadow_reference_input":900,"sentiment_bps":1000,"fee_bps":5,
              "snapshot":asdict(q),"account":asdict(a),"trader":asdict(t),"terms":terms,"intents":candidates,"submissions":[]}
        rz=row(zero,halt,zero_ac,None,[]);ra=row(actor,q,account,terms,candidates)
        ra["submissions"]=[{"order_id":f"world:maker:313:{x['slot']}","intent":x,"accepted":True} for x in candidates]
        # Simulate a halted no-op maker on a separate symbol/spec to allow
        # independently replayed snapshots for both actors rather than claim
        # two inconsistent quotes for the same instrument.
        zero.symbol="F06";halt.instrument_id="F06";zero_ac.positions={"F06":100}
        rz.update(symbol="F06",trader=asdict(zero),snapshot=asdict(halt),account=asdict(zero_ac))
        o=object.__new__(v.MakerReplayAudit)
        o.roster=(zero,actor);o.ids={"zero":zero,"maker":actor};o.actors=[zero,actor]
        o.row={"makers":[rz,ra]};o.actor_idx=0;o.current=None;o.candidates=[];o.submissions=[];o.candidate_idx=0;o.submit_idx=0;o.makers_closed=False;o.tick=313
        o.industries={"F01":"materials","F06":"materials"};o.signals={"materials":1000};o.true={"F01":1000,"F06":1000};o.shadow={"F01":900,"F06":900}
        o.counts=dict.fromkeys(("actual_maker_generations_verified","actual_maker_candidates_verified","actual_maker_no_candidate",
            "maker_center_reference_diff_generations","maker_midpoint_diff_generations","actual_maker_fresh_skip","actual_maker_submissions_verified","actual_maker_accepted_submissions","actual_maker_rejected_submissions"),0)
        run=NS(current_tick=313,config=NS(instruments=[spec,Spec(instrument_id="F06")],fee_bps=5),
               snapshot=lambda s:q if s=="F01" else halt,account=lambda s:account if s=="maker" else zero_ac)
        def event(x):
            oid=f"world:maker:313:{x['slot']}";return {"event_type":"submit_order","participant_id":"maker","action_id":oid,"accepted":True,
              "payload":{"action_type":"submit_order","order_id":oid,"instrument_id":"F01","side":x["side"],
                         "price_ticks":x["price_ticks"],"quantity":x["quantity"],"expected_revision":None}}
        return o,run,ra,event(candidates[0]),event(candidates[1])
    def test_trace_zero_actor_and_two_real_shaped_submits(self):
        o,r,row,e1,e2=self.fixture();o.before_action(r,e1);o.before_action(r,e2);o._end_makers(r)
        self.assertEqual(o.counts["actual_maker_generations_verified"],2)
        self.assertEqual(o.counts["actual_maker_no_candidate"],1)
        self.assertEqual(o.counts["actual_maker_submissions_verified"],2)
    def test_reject_false_snapshot_arithmetic_durable_order_or_missing(self):
        for mode in ("snapshot","terms","durable","missing","late"):
            o,r,row,e1,e2=self.fixture()
            if mode=="snapshot":row["account"]["cash_minor"]-=1
            if mode=="terms":row["terms"]["midpoint"]+=1
            if mode=="durable":e1["payload"]["price_ticks"]+=1
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                o.before_action(r,e1)
                if mode=="missing":o._end_makers(r)
                elif mode=="late":o.before_action(r,{"event_type":"cancel_order","participant_id":"maker"})
                else:o.before_action(r,e2)
if __name__=="__main__":unittest.main(verbosity=2)
