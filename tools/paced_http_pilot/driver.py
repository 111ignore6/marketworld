"""Actual 20/100 V1 continuous-history + 12-window/60s HTTP transport pilot."""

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

from marketworld.market.models import Side
from marketworld.participants.service import OpenOrderNotFoundError, RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market import build_roster, execute_background_window
from marketworld.scenarios.continuous_history import (
    execute_continuous_history,
    verify_continuous_history,
)
from marketworld.scenarios.economic_trial import RUN_ID, EconomicDecision, _init_manifest, _specs
from marketworld.scenarios.economic_world import PublicSentiment, WorldConfig, generate_world
from marketworld.scenarios.intraday_audit import audit_market_tape
from marketworld.scenarios.paced_http_research import (
    DECISIONS,
    OFFSET,
    VERSION,
    WINDOWS,
    PacedHTTPPilotBridge,
)
from marketworld.scenarios.pacing import WindowPacer
from marketworld.scenarios.product_research import canonical
from marketworld.scenarios.windows import ENTRANT, MAX_ACTIONS, Submit, _public_receipt
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.v10_init import InitManifest, initialize_v10

SEED = 314159265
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
    a = p.parse_args()
    root = a.output.resolve()
    root.mkdir()
    db = root / "pilot.sqlite3"
    started = time.perf_counter()
    cfg = WorldConfig(SEED, "normal", firms=20, background_traders=100, windows_per_day=24)
    world = generate_world(cfg)
    full = _init_manifest(
        world,
        liquidity_profile="notional-v1",
        history_mode=HISTORY,
        background_role_allocation_policy=ROLE,
    )
    # Explicit short pilot exchange manifest; full V1 world still generated.
    # Never pretend 12 windows are 720 or weaken WorldConfig invariants.
    manifest = InitManifest.model_validate(
        {**full.model_dump(mode="json"), "duration_ticks": OFFSET + WINDOWS + 1}
    )
    (root / "pilot-manifest.json").write_bytes(canonical(manifest.model_dump(mode="json")) + b"\n")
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
    bridge = PacedHTTPPilotBridge(root)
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
        require(time.perf_counter() - started < 240, "short pilot wall budget exceeded")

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
                    pacer = WindowPacer(
                        5, WINDOWS, clock_ns=time.perf_counter_ns, sleeper=time.sleep
                    )
                    bridge.clock_anchor_ns = pacer.anchor_ns
                    quote_digest = hashlib.sha256()
                    fill_seq = history_report["boundary_head_sequence"] + 1
                    fill_index = 0
                    with (root / "public-market-tape.jsonl").open("xb") as tape:
                        for w in range(1, WINDOWS + 1):
                            pacer.begin(w)
                            check_budget()
                            tick = OFFSET + w
                            require(
                                not manager._store._connection.in_transaction,
                                "timed work holds transaction",
                            )
                            manager.advance_run(RUN_ID, tick)
                            public = world.trading[w - 1]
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
                                        "mode": "synchronous-paced-http-pilot",
                                        "decision_budget_seconds": 2,
                                        "market_period_seconds": 5,
                                        "decision_period_seconds": 20,
                                    },
                                }
                                require(
                                    not manager._store._connection.in_transaction,
                                    "timed decision holds transaction",
                                )
                                pacer.admit_decision(w, 2.0)
                                decision = EconomicDecision.model_validate_json(
                                    bridge.decide_with_timeout(request, 2.0)
                                )
                                require(
                                    decision.round == n
                                    and decision.observed_revision == obs.market_revision,
                                    "actual stale decision",
                                )
                                pacer.check_active(w, "action_admission")
                                prior = []
                                for s, action in enumerate(decision.actions):
                                    pacer.check_active(w, "action_admission")
                                    aid = f"paced-http-pilot:{n}:{s}"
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
                            event["pacing"] = pacer.window_evidence(w)
                            pacer.complete(w)
                            traces.append(event)
                        pacer.finish()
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
                    all(r["tick"] in [121, 125, 129] for r in actor),
                    "non-decision market tick contained entrant action",
                )
                require(
                    len(bridge.market_feed) == WINDOWS
                    and len(execution) == DECISIONS
                    and len(bridge.decision_evidence) == DECISIONS,
                    "incomplete pilot",
                )
                bridge.terminal_view = {
                    "status": "short-pilot-independently-replayed",
                    "completed_rounds": DECISIONS,
                    "market_windows": WINDOWS,
                    "actual_final_tick": final_tick,
                    "actual_account": final_obs["account"],
                    "ranking_eligible": False,
                    "score_eligible": False,
                    "full_hour_completed": False,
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
            len(actor) == 2 and all(r["accepted"] for r in actor) and trades == 2,
            "expected real buy/sell fills not present",
        )
        require(execution[-1]["decision"]["actions"] == [], "explicit hold missing")
        evidence = {
            "version": VERSION,
            "research_only": True,
            "score_eligible": False,
            "ranking_eligible": False,
            "platform": platform.system(),
            "model": "economic-world-v1",
            "seed": SEED,
            "history_sessions": OFFSET,
            "market_windows": WINDOWS,
            "decision_windows": DECISIONS,
            "formal_seconds": WINDOWS * 5,
            "full_hour_completed": False,
            "actual_http_client": True,
            "schedule": pacer.snapshot(),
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
        (root / "pilot-evidence.json").write_bytes(canonical(evidence) + b"\n")
        print(
            json.dumps(
                {
                    k: evidence[k]
                    for k in (
                        "model",
                        "history_sessions",
                        "market_windows",
                        "decision_windows",
                        "formal_seconds",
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
