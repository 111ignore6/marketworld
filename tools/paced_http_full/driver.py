"""Actual 20/100 full accelerated 720/180 V1/V2 HTTP research, no real-hour claim."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from plan import SEED, Plan

from marketworld.market.models import Side
from marketworld.participants.service import OpenOrderNotFoundError, RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market import build_roster, execute_background_window
from marketworld.scenarios.continuous_history import (
    execute_continuous_history,
    verify_continuous_history,
)
from marketworld.scenarios.economic_trial import RUN_ID, EconomicDecision, _init_manifest, _specs
from marketworld.scenarios.economic_world import PublicSentiment
from marketworld.scenarios.intraday_audit import audit_market_tape
from marketworld.scenarios.network_world import verify_network_ledger, write_network_ledger
from marketworld.scenarios.paced_http_full_research import (
    DECISIONS,
    VERSION,
    WINDOWS,
    AcceleratedHTTPBridge,
)
from marketworld.scenarios.paced_http_research import OFFSET
from marketworld.scenarios.physical_research_world import (
    verify_physical_ledger,
    write_physical_ledger,
)
from marketworld.scenarios.product_research import canonical, digest
from marketworld.scenarios.windows import ENTRANT, MAX_ACTIONS, Submit, _public_receipt
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.v10_init import initialize_v10

HISTORY = "continuous-v1"
POLICIES = {
    "maker_policy": "inventory-v1",
    "maker_quote_anchor_policy": "reference-on-untraded-v1",
    "willingness_policy": "bounded-willingness-v1",
}
ROLE = "seeded-stratified-v1"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--client", type=Path, required=True)
    p.add_argument("--profile", choices=("v1", "v2-scripted"), required=True)
    p.add_argument("--source-plan", type=Path, required=True)
    p.add_argument("--expected-plan-sha", required=True)
    a = p.parse_args()
    root = a.output.resolve()
    root.mkdir()
    db = root / "full.sqlite3"
    started = time.perf_counter()
    plan = Plan(a.profile, a.source_plan)
    require(plan.commitment == a.expected_plan_sha, "actual plan differs from external commitment")
    cfg = plan.config
    world = plan.world()
    canonical_world = world
    (root / "private-accelerated-plan.json").write_bytes(canonical(plan.identity) + b"\n")
    if a.profile == "v2-scripted":
        baseline_sha = write_network_ledger(world, root / "private-network-ledger.jsonl")
    else:
        baseline_sha = None
    physical_receipt = None
    physical_fact = None
    candidate_sha = None
    manifest = _init_manifest(
        world,
        liquidity_profile="notional-v1",
        history_mode=HISTORY,
        background_role_allocation_policy=ROLE,
    )
    (root / "market-manifest.json").write_bytes(canonical(manifest.model_dump(mode="json")) + b"\n")
    init = initialize_v10(db, manifest, engine="v14-lab", codec="zstd-19")
    roster = build_roster(
        _specs(world, HISTORY),
        cfg.background_traders,
        cfg.seed,
        liquidity_profile="notional-v1",
        listed_shares={f.symbol: f.shares for f in world.firms},
        background_role_allocation_policy=ROLE,
    )
    sentiment = PublicSentiment(24)
    industry = {f.symbol: f.industry for f in world.firms}
    bridge = AcceleratedHTTPBridge(root, plan.model, plan.commitment)
    bridge.company_profiles = [
        {"symbol": f.symbol, "industry": f.industry, "shares": f.shares} for f in world.firms
    ]
    traces = []
    execution = []
    prior = []
    used = set()
    client = None
    history_report = None

    def check_budget():
        require(time.perf_counter() - started < 1200, "full accelerated wall budget exceeded")

    try:
        with bridge:
            assert bridge.url is not None
            env = {
                k: v
                for k, v in os.environ.items()
                if k.lower()
                in {
                    "path",
                    "systemroot",
                    "windir",
                    "temp",
                    "tmp",
                    "comspec",
                    "pathext",
                    "lang",
                    "lc_all",
                }
            }
            env.update(MW_PRODUCT_URL=bridge.url, MW_PRODUCT_ENTRANT_TOKEN=bridge.token)
            with (root / "client.jsonl").open("xb") as tracefile:
                client = subprocess.Popen(
                    [sys.executable, "-I", "-B", str(a.client.resolve())],
                    env=env,
                    stdout=tracefile,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                )
                with open_hybrid_manager(db) as manager:
                    tokens = init["participant_tokens"]
                    actors = {
                        r.participant_id: manager.authenticate(RUN_ID, tokens[r.participant_id])
                        for r in roster
                    }
                    entrant = manager.authenticate(RUN_ID, tokens[ENTRANT])
                    bars, history_report = execute_continuous_history(
                        manager,
                        manifest,
                        ENTRANT,
                        world.history,
                        roster,
                        actors,
                        **POLICIES,
                        group_traders=16,
                        sentiment=sentiment,
                        industries=industry,
                        enable_public_sentiment=True,
                        background_role_allocation_policy=ROLE,
                        check_budget=check_budget,
                    )
                    (root / "history-bars.json").write_bytes(canonical(bars) + b"\n")
                    bridge.wait_ready(20)
                    bridge.clock_anchor_ns = time.perf_counter_ns()
                    quote_digest = hashlib.sha256()
                    fill_seq = history_report["boundary_head_sequence"] + 1
                    fill_index = 0
                    with (root / "public-market-tape.jsonl").open("xb") as tape:
                        for w in range(1, WINDOWS + 1):
                            check_budget()
                            tick = OFFSET + w
                            require(
                                not manager._store._connection.in_transaction,
                                "timed work holds transaction",
                            )
                            manager.advance_run(RUN_ID, tick)
                            public = plan.public(world, w)
                            sent = dict(sentiment.update(public))
                            bg = execute_background_window(
                                manager,
                                RUN_ID,
                                roster,
                                actors,
                                dict(public.reference_ticks),
                                cfg.seed,
                                tick,
                                group_traders=16,
                                sentiments={s: sent[i] for s, i in industry.items()},
                                **POLICIES,
                            )
                            obs = manager.observation(entrant)
                            quotes = [asdict(q) for q in obs.instruments]
                            row = {
                                "market_window": w,
                                "logical_tick": tick,
                                "market_revision": obs.market_revision,
                                "quotes": quotes,
                            }
                            payload = canonical(row) + b"\n"
                            tape.write(payload)
                            tape.flush()
                            quote_digest.update(payload)
                            feed = bridge.publish_market(
                                w, tick, obs.market_revision, asdict(public), quotes
                            )
                            event = {
                                "market_window": w,
                                "tick": tick,
                                "background": asdict(bg),
                                "public_projection_sha256": feed["projection_sha256"],
                            }
                            if (w - 1) % 4 == 0:
                                n = (w - 1) // 4 + 1
                                page = manager.fills(entrant, fill_seq, fill_index, limit=256)
                                fill_seq, fill_index = page.next_sequence, page.next_trade_index
                                own_fills = [asdict(f) for f in page.fills]
                                for f in own_fills:
                                    f["order_id"] = f["order_id"].removeprefix("entrant:")
                                own = []
                                for oid in sorted(used):
                                    try:
                                        found = asdict(manager.own_order(entrant, "entrant:" + oid))
                                        found["order_id"] = oid
                                        own.append(found)
                                    except OpenOrderNotFoundError:
                                        pass
                                request = {
                                    "protocol": "marketworld-economic-window-v1",
                                    "round": n,
                                    "tick": tick,
                                    "market_window": w,
                                    "observation": asdict(obs),
                                    "world": asdict(public),
                                    "previous_receipts": prior,
                                    "own_orders": own,
                                    "execution_updates": {
                                        "fills": own_fills,
                                        "has_more": page.has_more,
                                        "next_sequence": fill_seq,
                                        "next_trade_index": fill_index,
                                    },
                                    "public_company_profiles": bridge.company_profiles,
                                    "max_actions": MAX_ACTIONS,
                                    "trading_rules": {
                                        "fee_bps": cfg.fee_bps,
                                        "lot_sizes": {
                                            s.instrument_id: s.lot_size
                                            for s in _specs(world, HISTORY)
                                        },
                                    },
                                    "timing": {
                                        "mode": "accelerated-no-real-window-wait",
                                        "decision_budget_seconds": 2,
                                        "nominal_market_period_seconds": 5,
                                        "nominal_decision_period_seconds": 20,
                                    },
                                }
                                request["plan_commitment"] = plan.commitment
                                if n == 37 and plan.grant is not None:
                                    require(
                                        physical_fact is not None and tick == 265,
                                        "actual private fact cutoff",
                                    )
                                    request["private_physical_fact"] = physical_fact
                                require(
                                    not manager._store._connection.in_transaction,
                                    "decision holds transaction",
                                )
                                decision = EconomicDecision.model_validate_json(
                                    bridge.decide_with_timeout(request, 2.0)
                                )
                                require(
                                    decision.round == n
                                    and decision.observed_revision == obs.market_revision,
                                    "actual stale decision",
                                )
                                prior = []
                                for s, action in enumerate(decision.actions):
                                    aid = f"paced-http-full:{n}:{s}"
                                    oid = "entrant:" + action.order_id
                                    if isinstance(action, Submit):
                                        require(action.order_id not in used, "order ID reused")
                                        used.add(action.order_id)
                                        rr = manager.submit_order(
                                            entrant,
                                            aid,
                                            oid,
                                            action.instrument_id,
                                            Side(action.side),
                                            action.price_ticks,
                                            action.quantity,
                                        )
                                    else:
                                        rr = manager.cancel_order(entrant, aid, oid)
                                    prior.append(_public_receipt(rr))
                                execution.append(
                                    {
                                        "round": n,
                                        "origin_market_window": w,
                                        "origin_revision": obs.market_revision,
                                        "apply_market_window": w,
                                        "apply_revision_before": obs.market_revision,
                                        "apply_revision_after": manager.observation(
                                            entrant
                                        ).market_revision,
                                        "decision": decision.model_dump(mode="json"),
                                        "receipts": prior,
                                    }
                                )
                            event["completed_elapsed_ns"] = (
                                time.perf_counter_ns() - bridge.clock_anchor_ns
                            )
                            traces.append(event)
                            if w == 144 and plan.command is not None:
                                before = manager.observation(entrant)
                                current_fp = stream_state_fingerprint(manager.get_run(RUN_ID))
                                boundary = {
                                    "tick": tick,
                                    "market_window": w,
                                    "completed_decisions": len(execution),
                                    "revision": before.market_revision,
                                    "state_fingerprint": current_fp,
                                    "head_sequence": manager._store.timeline_head_sequence(RUN_ID),
                                }
                                require(
                                    len(execution) == 36 and tick == 264,
                                    "24-grid actual physical cutoff differs",
                                )
                                candidate = plan.branch(boundary)
                                candidate_sha = write_physical_ledger(
                                    candidate, root / "private-physical-ledger.jsonl"
                                )
                                after = manager.observation(entrant)
                                require(
                                    after == before
                                    and stream_state_fingerprint(manager.get_run(RUN_ID))
                                    == current_fp,
                                    "physical branch improperly mutated exchange",
                                )
                                physical_receipt = {
                                    "version": "marketworld-paced-frozen-physical-acceptance-v1",
                                    "plan_sha256": plan.commitment,
                                    "boundary": boundary,
                                    "command": asdict(plan.command),
                                    "candidate_ledger_sha256": candidate_sha,
                                    "prefix_truth_sha256": candidate.prefix_truth_sha256,
                                    "prefix_public_sha256": candidate.prefix_public_sha256,
                                    "after_revision": after.market_revision,
                                }
                                physical_fact = plan.fact(physical_receipt)
                                (root / "private-physical-receipt.json").write_bytes(
                                    canonical(physical_receipt) + b"\n"
                                )
                                world = candidate._projection
                    final_tick = OFFSET + WINDOWS + 1
                    manager.advance_run(RUN_ID, final_tick)
                    final = manager.get_run(RUN_ID)
                    fp = stream_state_fingerprint(final)
                    head = manager._store.timeline_head_sequence(RUN_ID)
                    final_obs = asdict(manager.observation(entrant))
                seal_hybrid_hot(db, RUN_ID, through_sequence=head, codec="zstd-19")
                db_sha = hashlib.sha256(db.read_bytes()).hexdigest()
                with closing(_HybridReadStore(db)) as store:
                    require(store.verify_hash_chain(RUN_ID), "durable chain invalid")
                    recovered = RunManager(store).get_run(RUN_ID)
                    require(
                        stream_state_fingerprint(recovered) == fp
                        and recovered.current_tick == final_tick,
                        "read-only replay differs",
                    )
                    verify_continuous_history(store, manifest, ENTRANT, history_report)
                    audit_market_tape(
                        store,
                        manifest,
                        ENTRANT,
                        offset=OFFSET,
                        path=root / "public-market-tape.jsonl",
                        expected_digest=quote_digest.hexdigest(),
                        market_windows=WINDOWS,
                    )
                    actor = []
                    trades = background = 0
                    for r in store.iter_timeline(RUN_ID, include_trades=True):
                        if r["event_type"] not in ("submit_order", "cancel_order"):
                            continue
                        if r["participant_id"] == ENTRANT:
                            actor.append(
                                {
                                    "tick": r["tick"],
                                    "kind": r["event_type"],
                                    "payload": r["payload"],
                                    "accepted": r["accepted"],
                                }
                            )
                            trades += len(r["trades"])
                        elif r["tick"] > OFFSET:
                            background += 1
                require(hashlib.sha256(db.read_bytes()).hexdigest() == db_sha, "replay modified DB")
                require(
                    all(120 < r["tick"] <= 840 and (r["tick"] - 121) % 4 == 0 for r in actor),
                    "non-decision market tick contained entrant action",
                )
                require(
                    len(bridge.market_feed) == WINDOWS
                    and len(execution) == DECISIONS
                    and len(bridge.decision_evidence) == DECISIONS,
                    "incomplete full accelerated session",
                )
                if plan.command is not None:
                    require(
                        physical_receipt is not None
                        and physical_fact is not None
                        and candidate_sha is not None,
                        "missing actual physical acceptance",
                    )
                    recovered_sha, regenerated = verify_network_ledger(
                        canonical_world, root / "private-network-ledger.jsonl"
                    )
                    verify_sha, verify_branch = verify_physical_ledger(
                        cfg, plan.command, root / "private-physical-ledger.jsonl"
                    )
                    require(
                        recovered_sha == baseline_sha
                        and verify_sha == candidate_sha
                        and regenerated == canonical_world
                        and verify_branch._projection == world,
                        "independent V2 ledgers differ",
                    )
                    require(
                        plan.fact(physical_receipt) == physical_fact
                        and physical_receipt["prefix_truth_sha256"]
                        == verify_branch.prefix_truth_sha256
                        and physical_receipt["prefix_public_sha256"]
                        == verify_branch.prefix_public_sha256,
                        "causal physical receipt differs",
                    )
                    for w, row in enumerate(bridge.market_feed, 1):
                        expected = plan.public(verify_branch._projection, w)
                        require(
                            canonical(row["world"]) == canonical(asdict(expected)),
                            "V2 released public projection differs",
                        )
                else:
                    for w, row in enumerate(bridge.market_feed, 1):
                        require(
                            canonical(row["world"])
                            == canonical(asdict(plan.public(canonical_world, w))),
                            "V1 released public projection differs",
                        )
                bridge.terminal_view = {
                    "status": "full-accelerated-independently-replayed",
                    "completed_rounds": DECISIONS,
                    "market_windows": WINDOWS,
                    "actual_final_tick": final_tick,
                    "actual_account": final_obs["account"],
                    "ranking_eligible": False,
                    "score_eligible": False,
                    "full_hour_completed": False,
                    "full_logical_session_completed": True,
                    "actual_liquidated": False,
                }
                ack = bridge.finish(DECISIONS)
                require(ack, "missing negotiated terminal ACK")
                require(client.wait(15) == 0, "actual external client failed")
        # Client transcript independent HTTP delivery, no account data in public feed.
        client_rows = [
            json.loads(line) for line in (root / "client.jsonl").read_bytes().splitlines()
        ]
        delivered = [r["row"] for r in client_rows if r["type"] == "feed"]
        require(
            canonical(delivered) == canonical(bridge.market_feed),
            "HTTP delivered immutable canonical feed differs from actual independent market tape",
        )
        decisions = [r for r in client_rows if r["type"] == "decision"]
        require(len(decisions) == DECISIONS, "client decisions missing")
        require(
            all(
                d["decision_sha256"] == e["decision_sha256"]
                and d["window_sha256"] == e["frozen_request_sha256"]
                for d, e in zip(decisions, bridge.decision_evidence, strict=True)
            ),
            "actual external transcript differs from admitted decisions",
        )
        require(
            len(actor) >= 2 and all(r["accepted"] for r in actor) and trades >= 2,
            "expected real buy/sell fills not present",
        )
        require(execution[-1]["decision"]["actions"] == [], "explicit hold missing")
        disclosed = [r for r in decisions if r.get("private_fact_sha256") is not None]
        require(
            (
                not disclosed
                if plan.grant is None
                else len(disclosed) == 1
                and disclosed[0]["round"] == 37
                and disclosed[0]["private_fact_sha256"] == digest(physical_fact)
            ),
            "actual private fact disclosure mismatch",
        )
        evidence = {
            "version": VERSION,
            "research_only": True,
            "score_eligible": False,
            "ranking_eligible": False,
            "platform": platform.system(),
            "model": plan.model,
            "profile": plan.profile,
            "plan_commitment": plan.commitment,
            "physical_receipt": physical_receipt,
            "private_fact_sha256": digest(physical_fact) if physical_fact else None,
            "baseline_ledger_sha256": baseline_sha,
            "candidate_ledger_sha256": candidate_sha,
            "seed": SEED,
            "history_sessions": OFFSET,
            "market_windows": WINDOWS,
            "decision_windows": DECISIONS,
            "nominal_formal_seconds": WINDOWS * 5,
            "actual_wall_seconds": time.perf_counter() - started,
            "full_logical_session_completed": True,
            "full_hour_completed": False,
            "actual_http_client": True,
            "clock_mode": "accelerated-no-real-window-wait",
            "actual_public_feed": bridge.market_feed,
            "window_trace": traces,
            "decision_ingress": bridge.decision_evidence,
            "execution_receipts": execution,
            "durable_actor_actions": actor,
            "durable_actor_fills": trades,
            "durable_background_actions": background,
            "db_sha256": db_sha,
            "db_bytes": db.stat().st_size,
            "state_fingerprint": fp,
            "recovery_verified": True,
            "quote_tape_sha256": quote_digest.hexdigest(),
            "terminal_ack": ack,
            "terminal": bridge.terminal_view,
            "client_trace_sha256": hashlib.sha256((root / "client.jsonl").read_bytes()).hexdigest(),
        }
        (root / "full-evidence.json").write_bytes(canonical(evidence) + b"\n")
        print(
            json.dumps(
                {
                    k: evidence[k]
                    for k in (
                        "model",
                        "history_sessions",
                        "market_windows",
                        "decision_windows",
                        "nominal_formal_seconds",
                        "db_bytes",
                        "durable_background_actions",
                        "durable_actor_fills",
                        "terminal_ack",
                        "recovery_verified",
                        "full_hour_completed",
                    )
                },
                sort_keys=True,
            )
        )
    finally:
        if client is not None and client.poll() is None:
            client.kill()
            client.wait()


if __name__ == "__main__":
    main()
