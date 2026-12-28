"""Pure source regression: no nominal generation, actual run, DB or seed draw."""
import argparse
import importlib.util
import json
import sys
from dataclasses import asdict, replace
from pathlib import Path
from marketworld.market.accounting import AccountState
from marketworld.market.market import MarketSnapshot
from marketworld.market.instruments import InstrumentSpec
from marketworld.scenarios import background_market_carry_actor_research as a
from marketworld.scenarios import public_known_maker_center_ablation as m
from marketworld.scenarios.bound_policy_core import canonical, digest

def rejected(fn):
    try:fn()
    except ValueError:return True
    raise AssertionError("invalid input accepted")

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--original-actor",type=Path,required=True)
    ap.add_argument("--original-pair",type=Path,required=True)
    args=ap.parse_args();f=args.original_actor
    assert digest(f.read_bytes())=="0162a1913e72a7107bac953c08e3197a65b473d9814ce7caa48c874d5f8276dd"
    spec=importlib.util.spec_from_file_location("original_actor",f)
    old=importlib.util.module_from_spec(spec);sys.modules["original_actor"]=old;spec.loader.exec_module(old)
    instrument=InstrumentSpec("F01","Synthetic",initial_price_ticks=1000)
    base=MarketSnapshot("F01","Synthetic",1,(800,100),(1200,100),1000,1000,1000,1000,0,0,310)
    count=0
    for role in a.ROLES:
        for tick in (121,312,313,840):
            for mark in (900,1000,1100):
                for last in (None,900,1000):
                    for signal in (-200,0,200):
                        tr=a.BackgroundTrader("bg-0001","F01",role,20,1000000,100)
                        old_tr=old.BackgroundTrader(**asdict(tr))
                        acct=AccountState(tr.participant_id,1000000,{"F01":100})
                        snap=replace(base,last_price_ticks=last,last_trade_tick=310 if last is not None and tick>=313 else None)
                        new_kw={"maker_policy":"inventory-v1","account":acct,"fee_bps":5,
                            "maker_quote_anchor_policy":"reference-on-untraded-v1","willingness_policy":"bounded-willingness-v1",
                            "sentiment_bps":signal,"momentum_anchor_policy":"genesis-open-v1"}
                        aa=a.background_intents(tr,instrument,snap,mark,314159265,tick,**new_kw)
                        bb=old.background_intents(old_tr,instrument,snap,mark,314159265,tick,**new_kw)
                        assert canonical([asdict(x) for x in aa])==canonical([asdict(x) for x in bb]);count+=1
    tr=a.BackgroundTrader("bg-0001","F01","maker",20,1000000,100)
    acc=AccountState(tr.participant_id,1000000,{"F01":100})
    kw={"maker_policy":"inventory-v1","account":acc,"fee_bps":5,
        "maker_quote_anchor_policy":"reference-on-untraded-v1","willingness_policy":"bounded-willingness-v1","sentiment_bps":80}
    checks=0
    for last in (None,1000):
        snap=replace(base,last_price_ticks=last,last_trade_tick=310 if last is not None else None)
        audit={}
        true=900;shadow=1100
        aa=a.background_intents(tr,instrument,snap,true,314159265,313,**kw,maker_center_reference=shadow,maker_center_audit=audit)
        terms=audit["terms"];last_expected=last if last is not None else true
        assert terms=={"reference":true,"center_reference":shadow,"maker_last":last_expected,
            "spread":max(1,true//1000),"shading":true*80//80000,
            "midpoint":(3*shadow+last_expected)//4+true*80//80000}
        assert [(x.price_ticks,x.quantity) for x in aa]==[(terms["midpoint"]-terms["spread"],30),(terms["midpoint"]+terms["spread"],30)]
        checks+=1
    for role in a.ROLES[1:]:
        rejected(lambda:a.background_intents(replace(tr,role=role),instrument,base,1000,314159265,313,
            **kw,maker_center_reference=1100,maker_center_audit={}))
    for tick in (1,120,121,312,841):
        rejected(lambda:a.background_intents(tr,instrument,base,1000,314159265,tick,**kw,
            maker_center_reference=1100,maker_center_audit={}))
        rejected(lambda:a.validate_maker_center_scope(tick,{"F01":1100},{"F01"},[]))
    rejected(lambda:a.validate_maker_center_scope(313,{"F01":1100},{"F01","F02"},[]))
    rejected(lambda:a.validate_maker_center_scope(313,{"F01":True},{"F01"},[]))
    rejected(lambda:a.validate_maker_center_scope(313,{"F01":1100},{"F01"},None))
    a.validate_maker_center_scope(313,{"F01":1100},{"F01"},[])
    # Synthetic vector validation only, explicitly NOT regenerating actual nominal plan.
    h0=[{"market_window":w,"logical_tick":120+w,"reference_ticks":[[s,1000] for s in m.SYMBOLS]} for w in range(1,721)]
    h=[{"market_window":w,"logical_tick":120+w,"reference_ticks":[[s,1000 if w<=192 else 900] for s in m.SYMBOLS]} for w in range(1,721)]
    d={"version":m.VERSION,"prereg_commit":m.PREREG_COMMIT,"original_safe_sha256":m.BASE_SAFE_SHA256,
        "original_pair_sha256":m.BASE_PAIR_SHA256,"known_seed":m.KNOWN_SEED,"stimulus_sha256":m.KNOWN_STIMULUS_SHA256,
        "H0_nominal_ledger_sha256":m.KNOWN_BASELINE_LEDGER_SHA256,"H_nominal_ledger_sha256":m.BASE_H_LEDGER_SHA256,
        "H0_reference_sha256":digest(canonical(h0)),"H_reference_sha256":digest(canonical(h)),
        "H0_rows":h0,"H_rows":h,"active_market_windows":[193,720],"scope":"maker-midpoint-reference-coefficient-only",
        "no_H0_actual_rerun":True,"ranking_eligible":False}
    raw=canonical(d);p=m.VerifiedMakerCenterPlan(raw,digest(raw))
    assert p.references(192,312,dict(h[191]["reference_ticks"])) is None
    assert p.references(193,313,dict(h[192]["reference_ticks"]))==dict(h0[192]["reference_ticks"])
    rejected(lambda:p.references(193,314,dict(h[192]["reference_ticks"])))
    rejected(lambda:p.references(193,313,dict(h0[192]["reference_ticks"])))
    rejected(lambda:m.VerifiedMakerCenterPlan(raw,"0"*64))
    from marketworld.scenarios.public_known_hold_pair import PublicKnownHoldPairV1, build_public_known_hold_pair_bytes
    from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1
    op=args.original_pair
    assert digest(op.read_bytes())=="fc68a4470c74ff236d53116314eb7edc6365fc40ca5475e0d355f78527049606"
    old_spec=importlib.util.spec_from_file_location("old_pair",op)
    old_pair=importlib.util.module_from_spec(old_spec);sys.modules["old_pair"]=old_pair;old_spec.loader.exec_module(old_pair)
    stimulus=(Path(__file__).resolve().parents[1]/"exam_stimulus_known_demo.json").read_bytes()
    artifact=ExpectedRuntimeArtifactsV1("1"*40,"2"*40,"3"*64,"4"*64,"5"*64)
    args_pair=dict(expected_source_lock_sha256="6"*64,expected_artifacts=artifact)
    legacy=build_public_known_hold_pair_bytes(stimulus,**args_pair)
    assert legacy==old_pair.build_public_known_hold_pair_bytes(stimulus,**args_pair)
    pair=PublicKnownHoldPairV1(legacy,digest(legacy),stimulus,"6"*64,artifact)
    old_p=old_pair.PublicKnownHoldPairV1(legacy,digest(legacy),stimulus,"6"*64,artifact)
    assert pair.arm("H").commitment==old_p.arm("H").commitment
    assert pair.arm("H0").commitment==old_p.arm("H0").commitment
    diagnostic=build_public_known_hold_pair_bytes(stimulus,**args_pair,maker_center_plan_sha256=p.expected_sha256)
    research_pair=PublicKnownHoldPairV1(diagnostic,digest(diagnostic),stimulus,"6"*64,artifact,p.expected_sha256)
    assert research_pair.arm("H").commitment!=pair.arm("H").commitment
    rejected(lambda:PublicKnownHoldPairV1(diagnostic,digest(diagnostic),stimulus,"6"*64,artifact))
    print(json.dumps({"old_pair_bytes_and_H_H0_identity_exact":True,"new_research_pair_distinct":True,
        "exact_old_actor_intent_parity":count,"maker_formula_no_print_and_last":checks,
        "illegal_scope_and_vector_inputs_rejected":True,"scope":"pure synthetic; no actual nominal generation, market, DB, ranking"}))
if __name__=="__main__":main()

