"""Actual evidence extraction for blind scientific block metrics (no market).

Provenance wrapper only: pure arithmetic lives in scientific_metrics_v1.
No hidden seed creation, no exchange startup, no caller-derived metric flag.
This module must be composed with the exact corrected roster/arm receipts
and metric reducer before actual barrier adjudication.
"""
from __future__ import annotations

from contextlib import closing
from pathlib import Path

from marketworld.evaluation.blind_cohort_independent_verify_v1 import (
    check, canonical, digest, equal, exact_raw_json, file_sha, hexhash, inventory, parse, record,
    roster_scope, rows, sha, subset, terminal_digest, unwrap, prepare_context,
)
from marketworld.scenarios import scientific_metrics_v1 as metrics

ROLES=("H","H0","A","B","R")
DAYS=(3,4,5,8,9,10,11,12)
METRIC_PLAN_FILE="private-metric-plan.json"
METRIC_PROTOCOL_FILE="private-metric-protocol.json"

def typed_target_weights(pair,world):
    target=pair.physical
    check(target.target_kind in ("firm","industry"),"metric-typed-target-kind")
    symbols=sorted(f.symbol for f in world.firms if target.targets(f))
    check(bool(symbols) and len(symbols)==len(set(symbols)),"metric-typed-target-universe")
    # Fixed equal weights by exact typed command, never select by market.
    return [{"symbol":s,"numerator":1,"denominator":len(symbols)} for s in symbols]

def source_day_reference(world,day,symbol):
    """Exogenous marks at first public window; verify full-day invariance."""
    windows=[w for w in world.trading if w.day==day]
    check([w.window for w in windows]==list(range(world.config.windows_per_day)),
          "metric-source-daily-public-reference-window")
    values=[dict(w.reference_ticks)[symbol] for w in windows]
    check(bool(values) and all(type(x) is int and x>0 for x in values)
          and len(set(values))==1,"metric-source-reference-not-constant-per-day")
    return values[0]

def nominal_rows_world(role,world,weights):
    """Exact seller paid settlement flows, not demands or recorded mark changes."""
    from marketworld.scenarios.network_accounting import EXTERNAL
    absolute={d.day:d for d in world.truth}
    check(len(absolute)==len(world.truth)==world.config.history_days+world.config.trading_days
          and set(absolute)==set(range(len(absolute))),"metric-source-nominal-absolute-days")
    out=[]
    for weight in weights:
        symbol=weight["symbol"]
        for day in DAYS:
            r=absolute[world.config.history_days+day]
            flows={f.symbol:f for f in r.flows}
            check(len(flows)==len(r.flows) and symbol in flows,"metric-nominal-seller-flow-roster")
            f=flows[symbol]
            final=[x for x in r.settlements if x.supplier==symbol and x.buyer==EXTERNAL]
            intermediate=[x for x in r.settlements if x.supplier==symbol and x.buyer!=EXTERNAL]
            # Independently aggregate actual retained/generated sale settlement
            # rows ONCE by supplier; buyer transfers are not additional sales.
            fq=sum(x.units for x in final);fp=sum(x.payment_minor for x in final)
            iq=sum(x.units for x in intermediate);ip=sum(x.payment_minor for x in intermediate)
            check((fq,fp,iq,ip)==(f.final_sold_units,f.final_receipts_minor,
                                  f.internal_sold_units,f.internal_receipts_minor),
                  "metric-nominal-actual-seller-payment-reconciliation")
            row={"role":role,"symbol":symbol,"day":day,"produced_units":f.output_produced_units,
                 "paid_final_units":fq,"paid_intercompany_units":iq,"paid_final_minor":fp,
                 "paid_intercompany_minor":ip,"reference_ticks":source_day_reference(world,day,symbol)}
            check(all(type(row[k]) is int and row[k]>=0 for k in ("produced_units","paid_final_units",
                "paid_intercompany_units","paid_final_minor","paid_intercompany_minor")),
                "metric-nominal-paid-flow-domain")
            out.append(row)
    return out

def nominal_precommit_from_worlds(pair,shocked,baseline):
    check(shocked.config==baseline.config==pair.config
          and baseline.ledger_sha256==pair.baseline_ledger_sha256,"metric-same-private-pair-nominal-baseline")
    weights=typed_target_weights(pair,baseline)
    equal(typed_target_weights(pair,shocked),weights,"metric-same-typed-target-basket")
    nominal=nominal_rows_world("H",shocked,weights)+nominal_rows_world("H0",baseline,weights)
    pre=parse(metrics.derive_prelaunch_nominal(weights,nominal))
    check(pre["expected_prelaunch_nominal_sha256"]==digest(nominal)
          and pre["metric_protocol_sha256"]==metrics.METRIC_PROTOCOL_SHA256,"metric-independent-nominal-commitment")
    common=pair.common
    check(common.expected_metric_protocol_sha256==metrics.METRIC_PROTOCOL_SHA256,
          "metric-exact-source-protocol-common")
    plan={"version":"bound-scientific-metric-plan-v1","metric_protocol_sha256":metrics.METRIC_PROTOCOL_SHA256,
          "block_plan_sha256":pair.commitment,"block_commitment":pair.seed_commitment,
          "source_lock_sha256":common.expected_source_lock_sha256,
          "weights":weights,"intended_direction":pre["intended_direction"],
          "expected_prelaunch_nominal_sha256":pre["expected_prelaunch_nominal_sha256"]}
    raw=canonical(plan)
    metrics.validate_metric_plan(raw,sha(raw),common.expected_source_lock_sha256)
    return raw,nominal

# The authoritative prelaunch builder is blind_metric_prelaunch's exact
# source (separate actor artifact). This verifier independently rederives the
# plan from verified retained exogenous nominal worlds at metric extraction;
# it does not create another owner-facing seed/plan entry point.

def actual_public_reference_check(root,world,weights):
    """Actual independently verified public payload, not last-traded-close anchor."""
    frames=rows(root/"private-frozen-public-frames.jsonl",720)
    check(len(frames)==720,"metric-actual-public-frame-count")
    for day in DAYS:
        group=frames[24*day:24*(day+1)]
        check(len(group)==24,"metric-actual-public-day-coverage")
        expected={weight["symbol"]:source_day_reference(world,day,weight["symbol"]) for weight in weights}
        for w,frame in enumerate(group):
            public=frame["payload"]
            check(public["world"]["day"]==day and public["world"]["window"]==w
                  and public["market_window"]==24*day+w+1
                  and public["logical_tick"]==120+24*day+w+1
                  and frame["public_sha256"]==digest(public),"metric-actual-public-day-coordinate")
            marks=public["world"]["reference_ticks"]
            ref=dict(marks)
            check(len(ref)==len(marks)==len(world.firms),"metric-actual-public-reference-symbol-roster")
            for weight in weights:
                sym=weight["symbol"]
                check(ref[sym]==expected[sym],
                      "metric-actual-public-reference-vs-prelaunch-source")
    # First-public-window/day reference in exact protocol is equal to last
    # window only under observed all-24 invariance, not assumed generally.
    return frames[-1]["payload"]["quotes"]

def actual_normalized_trade_rows(root,prepared,receipt,weights,last_public_quotes):
    """Read exact already-qualified durable normalized trades, not new replay."""
    from marketworld.storage.hybrid_recovery import _HybridReadStore
    from marketworld.evaluation.fee_settlement_trace_v2 import _TRADE_KEYS
    db=root/"full.sqlite3";f=prepared.fee;run_id=f.config.run_id;role=prepared.arm.kind
    check(role in ("H","H0") and file_sha(db)==receipt["actual_db_sha256"],
          "metric-normalized-trade-sealed-control")
    evidence=record(root/"private-blind-arm-sealed-evidence.json")
    target=evidence["actual_final_head"]
    expected={(w["symbol"],d):[0,0] for w in weights for d in DAYS}
    prev=(0,0);total=0
    cumulative={x.instrument_id:[0,0] for x in f.config.instruments}
    with closing(_HybridReadStore(db)) as store:
        check(store._connection.in_transaction and store._connection.execute("PRAGMA query_only").fetchone()[0]==1
              and store.verify_hash_chain(run_id),"metric-actual-sealed-read-only-chain")
        check(store.timeline_head_sequence(run_id)==target["head_sequence"],"metric-actual-sealed-final-head")
        final=store.timeline_record(run_id,target["head_sequence"],include_trades=False)
        check(final["event_hash"].hex()==target["head_sha256"],"metric-actual-final-head-hash")
        for raw in store.iter_checkpoint_journal_trade_rows(run_id,target["head_sequence"]):
            check(len(raw)==len(_TRADE_KEYS),"metric-normalized-row-shape")
            t=dict(zip(_TRADE_KEYS,raw,strict=True))
            co=(t["sequence"],t["trade_index"])
            check(t["run_id"]==run_id and all(type(x) is int for x in co) and prev<co
                  and "entrant" not in (t["buyer_id"],t["seller_id"]),"metric-normalized-control-trade-coordinate")
            prev=co;total+=1
            tick,sym,qty,price=t["executed_at"],t["instrument_id"],t["quantity"],t["price_ticks"]
            check(type(tick) is int and 0<=tick<=840 and type(qty) is int and qty>0 and type(price) is int and price>0,
                  "metric-normalized-paid-trade-domain")
            check(sym in cumulative,"metric-normalized-actual-symbol")
            cumulative[sym][0]+=qty;cumulative[sym][1]+=qty*price
            if tick<=120:
                continue
            day=(tick-121)//24;key=(sym,day)
            if key in expected:
                expected[key][0]+=qty;expected[key][1]+=qty*price
    # Exact same sealed DB was independently normalized-row verified by the
    # original arm evidence. Cross-check all normalized paid volumes and
    # turnover (history + formal) against final actual public frame. Controls
    # have no own fills after it and terminal cannot trade; no extra replay.
    actual_public={q["instrument_id"]:(q["cumulative_volume"],q["cumulative_turnover_minor"])
                   for q in last_public_quotes}
    check(len(actual_public)==len(last_public_quotes)==len(cumulative)
          and actual_public=={s:tuple(v) for s,v in cumulative.items()}
          and total==receipt["actual_normalized_trade_count"]
          and file_sha(db)==receipt["actual_db_sha256"],"metric-actual-normalized-cumulative-or-DB-digest")
    return [{"role":role,"symbol":s,"day":d,"quantity":q,"notional_minor":n}
            for (s,d),(q,n) in expected.items()]

def _actual_terminal_observation(root,p,receipt):
    t=record(root/"private-actual-wrapped-terminal.json")
    check(terminal_digest(t,p)==receipt["actual_terminal_receipt_sha256"],
          "metric-original-verified-terminal-digest")
    inner=unwrap(t,p);account=inner["actual_account"];settlement=inner["actual_terminal_settlement"]
    positions=sorted(({"symbol":x["instrument_id"],"quantity":x["quantity"],"reserved_quantity":x["reserved_quantity"]}
        for x in account["positions"] if x["quantity"] or x["reserved_quantity"]),key=lambda x:x["symbol"])
    flat=not positions and not inner["own_orders"] and account["reserved_cash_minor"]==0
    check(flat is receipt["actual_fully_flat"] and account["cash_minor"]==receipt["actual_settled_cash_minor"]
          and settlement["initial_cash_minor"]==receipt["actual_initial_cash_minor"]
          and settlement["paid_fee_minor"]==receipt["actual_entrant_paid_fee_minor"]
          and settlement["fee_remainder"]==receipt["actual_own_fee_remainder"]
          and settlement["forced_liquidation_performed"] is False
          and settlement["actual_cash_only_pnl_minor"]==receipt["actual_cash_only_pnl_minor"],
          "metric-anchored-independent-terminal-account")
    # The following gross actual turnover value comes DIRECTLY from the
    # independent fee-provider cut in the arm receipt; never infer from fee.
    turnover=receipt["actual_own_turnover_minor"]
    fee=receipt["actual_entrant_paid_fee_minor"];rem=receipt["actual_own_fee_remainder"]
    activity=("control-explicit-hold" if p["arm_kind"] in ("H","H0") else
              "active-no-own-fills" if receipt["actual_entrant_party_fills"]==0 else
              "active-own-fills-zero-paid-fee" if fee==0 else "active-positive-paid-fee")
    check(receipt["actual_execution_outcome"]==activity,"metric-actual-execution-class")
    check(type(turnover) is int and turnover>=0 and fee*10000+rem==5*turnover
          and abs(account["cash_minor"]-receipt["actual_initial_cash_minor"]+fee)<=turnover,
          "metric-actual-independent-own-turnover-carry")
    return {"initial_cash_minor":receipt["actual_initial_cash_minor"],"settled_cash_minor":account["cash_minor"],
            "positions":positions,"open_order_count":len(inner["own_orders"]),
            "reserved_cash_minor":account["reserved_cash_minor"],"forced_liquidation_performed":False,
            "own_action_count":receipt["actual_entrant_actions"],"own_fill_count":receipt["actual_entrant_party_fills"],
            "paid_fee_minor":fee,"fee_remainder":rem,"own_turnover_minor":turnover}

def extract_actual_block_observations(*,roster_bytes,roster_sha256,seed_slot,artifact_roots,
                                      verified_arms,verified_pair,independent_verifier):
    """Private raw metric observations + exact metric plan; caller cannot supply rows.

    Does not adjudicate status or claim causal validity on incomplete evidence.
    Future wrapper must require exact v2 roster/arm/pair schema adopted before
    hidden launch. Read-only actual captured artifacts, no exchange rerun.
    """
    from marketworld.scenarios.network_world import verify_nominal_physical_ledger
    roster=parse(roster_bytes)
    check(canonical(roster)==roster_bytes and sha(roster_bytes)==roster_sha256
          and roster["metric_protocol_sha256"]==metrics.METRIC_PROTOCOL_SHA256
          and type(seed_slot) is int and 0<=seed_slot<8,"metric-exact-external-roster-protocol")
    # Exact new roster list binds prelaunch per-block plans AFTER pair identity
    # but BEFORE attempt; pair contains no cyclic plan reference.
    plan_hashes=roster["metric_plan_sha256_by_seed"]
    check(type(plan_hashes) is list and len(plan_hashes)==8 and all(hexhash(x) for x in plan_hashes)
          and len(set(plan_hashes))==8,"metric-exact-external-all-block-plan-commitments")
    expected_plan=plan_hashes[seed_slot]
    ids={role:f"seed-{seed_slot+1:02d}:{role}" for role in ROLES}
    check(set(artifact_roots)==set(verified_arms)==set(ids.values()),"metric-exact-complete-five-verified-arms")
    entries={x["arm_id"]:x for x in roster["expected_arms"]}
    p_by_role={};root_by_role={};arm_rows=[];plan_raw=None
    for role,arm_id in ids.items():
        entry=entries[arm_id];scope,p=roster_scope(roster_bytes,roster_sha256,entry,independent_verifier)
        receipt=verified_arms[arm_id];root=Path(artifact_roots[arm_id])
        subset(receipt,{"version":"marketworld-bound-blind-independent-arm-evidence-v2",
            "roster_sha256":roster_sha256,"verifier_identity":independent_verifier,
            "arm_id":arm_id,"execution_sha256":entry["execution_sha256"],"verdict":"valid-terminal",
            "actual_process_terminated":True,"actual_decisions":180,"actual_market_windows":720,
            "failure_evidence_sha256":None},"metric-anchored-actual-arm")
        check(inventory(root)==receipt["artifact_inventory_sha256"]
              and file_sha(root/"full.sqlite3")==receipt["actual_db_sha256"]
              and file_sha(root/"private-blind-arm-sealed-evidence.json")==receipt["outcome_evidence_sha256"],
              "metric-original-independently-verified-root")
        _,raw=exact_raw_json(root/METRIC_PLAN_FILE,expected_plan)
        check(file_sha(root/METRIC_PROTOCOL_FILE)==metrics.METRIC_PROTOCOL_SHA256
              and (root/METRIC_PROTOCOL_FILE).read_bytes()==metrics.protocol_bytes(),"metric-exact-retained-protocol")
        if plan_raw is None:
            plan_raw=raw
        else:
            check(raw==plan_raw,"metric-same-block-prelaunch-plan-all-five-arms")
        p_by_role[role]=p;root_by_role[role]=root
        arm_rows.append({"role":role,"arm_entry_sha256":digest(entry),
            "verified_arm_receipt_sha256":digest(receipt),"sealed_db_sha256":receipt["actual_db_sha256"],
            "inventory_sha256":receipt["artifact_inventory_sha256"],
            "terminal":_actual_terminal_observation(root,p,receipt)})
    subset(verified_pair,{"version":"marketworld-bound-blind-independent-pair-evidence-v1","roster_sha256":roster_sha256,"verifier_identity":independent_verifier,
        "seed_slot":seed_slot,"pair_commitment":entries[ids["H"]]["pair_commitment"],
        "H_verifier_evidence_sha256":digest(verified_arms[ids["H"]]),
        "H0_verifier_evidence_sha256":digest(verified_arms[ids["H0"]]),
        "semantic_pre_effect_equal":True,"actual_pre_effect_market_windows":192,
        "actual_pre_effect_logical_tick":312,"raw_per_arm_chain_identity_equivalence_claimed":False,
        "private_fact_receipt_equality_claimed":False},"metric-actual-anchored-matched-control-prefix")
    check(hexhash(verified_pair["actual_semantic_prefix_sha256"]),"metric-actual-prefix-digest")
    h,_,_=prepare_context(root_by_role["H"],p_by_role["H"])
    n,_,_=prepare_context(root_by_role["H0"],p_by_role["H0"])
    check(h.arm.kind=="H" and n.arm.kind=="H0" and h.arm.pair.commitment==n.arm.pair.commitment
          and all(p["pair_commitment"]==h.arm.pair.commitment for p in p_by_role.values()),
          "metric-exact-all-five-same-private-pair")
    pair=h.arm.pair
    # Regenerate source nominal worlds and verify retained physical ledger
    # line-by-line, NO exchange simulation or use of actual market prices.
    hsha,world_h=verify_nominal_physical_ledger(pair.config,root_by_role["H"]/"private-nominal-physical-ledger.jsonl",
                                               physical_shock=pair.physical)
    nsha,world_n=verify_nominal_physical_ledger(pair.config,root_by_role["H0"]/"private-nominal-baseline-ledger.jsonl")
    check(nsha==pair.baseline_ledger_sha256 and hsha!=nsha,"metric-exact-actual-retained-shock-and-null-ledgers")
    expected_raw,nominal=nominal_precommit_from_worlds(pair,world_h,world_n)
    check(expected_raw==plan_raw and sha(expected_raw)==expected_plan,"metric-prelaunch-exogenous-plan-rederivation")
    plan=parse(expected_raw);weights=plan["weights"]
    hlast=actual_public_reference_check(root_by_role["H"],world_h,weights)
    nlast=actual_public_reference_check(root_by_role["H0"],world_n,weights)
    trades=actual_normalized_trade_rows(root_by_role["H"],h,verified_arms[ids["H"]],weights,hlast)
    trades+=actual_normalized_trade_rows(root_by_role["H0"],n,verified_arms[ids["H0"]],weights,nlast)
    observations={"version":"bound-scientific-metric-observations-v1",
        "metric_protocol_sha256":metrics.METRIC_PROTOCOL_SHA256,"metric_plan_sha256":expected_plan,
        "block_plan_sha256":pair.commitment,"block_commitment":pair.seed_commitment,
        "source_lock_sha256":p_by_role["H"]["source_lock_sha256"],
        "prefix_receipt_sha256":digest(verified_pair),"arms":arm_rows,"trade_rows":trades,"nominal_rows":nominal}
    return canonical(observations),expected_raw

def actual_metric_evidence_and_receipt(*,roster_bytes,roster_sha256,seed_slot,artifact_roots,
                                       verified_arms,verified_pair,independent_verifier):
    """Canonical barrier v2 receipt + private deterministic raw metric output.

    Must be called only through trusted census after all five actual arms and
    matched control prefix independently verified; returned raw private metric
    evidence is retained OUTSIDE immutable arm inventories. Any actual
    extraction/provenance discrepancy rejects, not fabricated support miss.
    """
    obs,plan=extract_actual_block_observations(roster_bytes=roster_bytes,roster_sha256=roster_sha256,
        seed_slot=seed_slot,artifact_roots=artifact_roots,verified_arms=verified_arms,
        verified_pair=verified_pair,independent_verifier=independent_verifier)
    roster=parse(roster_bytes);expected_plan=roster["metric_plan_sha256_by_seed"][seed_slot]
    result_raw=metrics.reduce_block_metrics(obs,expected_observations_sha256=sha(obs),metric_plan_bytes=plan,
        expected_metric_plan_sha256=expected_plan,expected_source_lock_sha256=roster["source_lock_sha256"])
    result=parse(result_raw)
    check(canonical(result)==result_raw and result["metric_evidence_sha256"]==
          digest({k:v for k,v in result.items() if k!="metric_evidence_sha256"})
          and result["observations_sha256"]==sha(obs) and result["metric_plan_sha256"]==expected_plan,
          "metric-independent-exact-reducer-evidence")
    market_map={
        ("success","signed_paid_vwap_did_at_least_10bp"):("success","paid-vwap-material-concordance"),
        ("valid_non_success","signed_paid_vwap_did_below_10bp"):("non-success","paid-vwap-below-or-opposite-materiality"),
        ("valid_non_success","nonbinding_stimulus_not_market_defect"):("non-success","nonbinding-reference-stimulus"),
        ("unresolved","missing_common_paid_trade_day_support"):("observed-support-unresolved","missing-common-paid-target-day-support"),
    }
    decision_map={
        ("success","actual_cash_net_A_minus_R_at_least_10bp"):("success","cash-return-gap-at-least-10bp"),
        ("valid_non_success","actual_cash_net_A_minus_R_below_10bp"):("non-success","cash-return-gap-below-10bp"),
        ("valid_non_success","actual_terminal_not_fully_flat"):("non-success","nonflat-or-unsupported-cash-endpoint"),
    }
    m=result["market_gate"];d=result["decision_gate"]
    mk=(m["status"],m["reason"]);dk=(d["status"],d["reason"])
    check(mk in market_map and dk in decision_map,"metric-unrecognized-exact-reducer-status")
    # An actual observed missing traded target-day is not infrastructure
    # failure; its preregistered gate counts zero success. Actual corrupt or
    # missing verified artifact above throws instead of manufacturing a miss.
    mv,mr=market_map[mk];dv,dr=decision_map[dk]
    entries={x["arm_id"]:x for x in roster["expected_arms"]}
    h=f"seed-{seed_slot+1:02d}:H"
    receipt={"version":"marketworld-bound-blind-independent-block-metrics-v2",
        "roster_sha256":roster_sha256,"verifier_identity":independent_verifier,
        "seed_slot":seed_slot,"seed_commitment":entries[h]["seed_commitment"],
        "metric_protocol_sha256":roster["metric_protocol_sha256"],"metric_plan_sha256":expected_plan,
        "pair_verifier_evidence_sha256":digest(verified_pair),
        "arm_verifier_evidence_sha256":{role:digest(verified_arms[f"seed-{seed_slot+1:02d}:{role}"]) for role in ROLES},
        "market_response_verdict":mv,"market_response_reason":mr,
        "decision_value_verdict":dv,"decision_value_reason":dr,
        "actual_metric_evidence_sha256":sha(result_raw)}
    return canonical(receipt),result_raw
