"""Installed operator-owned accelerated 720/180 external HTTP research session."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import time
from collections.abc import Sequence
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal, cast

from marketworld.evaluation.intraday_research_scoring import _match_action
from marketworld.market.models import Side
from marketworld.participants.service import OpenOrderNotFoundError, RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market import (
    build_roster,
    execute_background_window,
)
from marketworld.scenarios.continuous_history import (
    execute_continuous_history,
    verify_continuous_history,
)
from marketworld.scenarios.economic_trial import (
    RUN_ID,
    EconomicDecision,
    TrialBudget,
    _check_budget,
    _check_terminal_ack_budget,
    _init_manifest,
    _specs,
)
from marketworld.scenarios.economic_world import PublicSentiment
from marketworld.scenarios.intraday_audit import audit_market_tape
from marketworld.scenarios.network_world import (
    NetworkWorld,
    verify_network_ledger,
    write_network_ledger,
)
from marketworld.scenarios.paced_http_full_plan import (
    ACTOR_REFRESH,
    LADDER_SHAPE,
    MOMENTUM_ANCHOR,
    ROLE_SIZING,
    SEED,
    Plan,
)
from marketworld.scenarios.paced_http_full_research import (
    DECISIONS,
    WINDOWS,
)
from marketworld.scenarios.paced_http_product import VERSION as PRODUCT_VERSION
from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge
from marketworld.scenarios.paced_http_research import OFFSET
from marketworld.scenarios.physical_research_world import (
    verify_physical_ledger,
    write_physical_ledger,
)
from marketworld.scenarios.product_research import canonical, digest
from marketworld.scenarios.windows import ENTRANT, MAX_ACTIONS, Submit, _public_receipt
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.terminal_compaction import compact_completed_hybrid
from marketworld.storage.v10_init import initialize_v10

HISTORY: Literal["continuous-v1"] = "continuous-v1"
ROLE: Literal["seeded-stratified-v1"] = "seeded-stratified-v1"


def require(ok: Any, message: str) -> None:
    if not ok:
        raise RuntimeError(message)


def run_session(
    output: Path,
    profile: str,
    source_plan: Path,
    expected_plan_sha: str,
    *,
    aggregate_top_depth: bool = False,
    market_shape: str | None = None,
    role_sizing: str | None = None,
    momentum_anchor: str | None = None,
    actor_refresh: str | None = None,
    terminal_receipt_v2: bool = False,
    private_fill_paging_v1: bool = False,
) -> dict[str, Any]:
    """Trusted operator engine; never executes a user-supplied entrant program."""
    if actor_refresh is not None and not (
        aggregate_top_depth is True and private_fill_paging_v1 is True and terminal_receipt_v2 is True
    ):
        raise ValueError("actor-refresh profile requires its committed depth, paging and terminal transport")
    root = output.resolve()
    root.mkdir()
    db = root / "full.sqlite3"
    started = time.perf_counter()
    plan = Plan(
        profile,
        source_plan,
        market_shape=market_shape,
        role_sizing=role_sizing,
        momentum_anchor=momentum_anchor,
        actor_refresh=actor_refresh,
    )
    require(
        plan.commitment == expected_plan_sha,
        "actual plan differs from external commitment",
    )
    cfg = plan.config
    world = plan.world()
    canonical_world = world
    (root / "private-accelerated-plan.json").write_bytes(canonical(plan.identity) + b"\n")
    if isinstance(world, NetworkWorld):
        baseline_sha = write_network_ledger(world, root / "private-network-ledger.jsonl")
    else:
        baseline_sha = None
    physical_receipt: dict[str, Any] | None = None
    physical_fact: dict[str, Any] | None = None
    candidate_sha: str | None = None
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
    ladder_roster: tuple[Any, ...] = ()
    if market_shape == LADDER_SHAPE:
        from marketworld.scenarios.background_market_ladder_research import (
            BackgroundTrader as LadderBackgroundTrader,
        )

        ladder_roster = tuple(LadderBackgroundTrader(**asdict(trader)) for trader in roster)
    sizing_roster: tuple[Any, ...] = ()
    sizing_audit: dict[str, dict[str, int]] = {}
    if role_sizing == ROLE_SIZING:
        from marketworld.scenarios.background_market_role_sizing_research import (
            BackgroundTrader as SizingBackgroundTrader,
        )

        sizing_roster = tuple(SizingBackgroundTrader(**asdict(trader)) for trader in roster)
    momentum_roster: tuple[Any, ...] = ()
    anchors: list[dict[str, Any]] = []
    momentum_anchors: dict[str, Any] = {}
    anchor_checks: list[int] = []
    refresh_roster: tuple[Any, ...] = ()
    if actor_refresh == ACTOR_REFRESH:
        from marketworld.scenarios.background_market_actor_refresh_research import (
            BackgroundTrader as RefreshBackgroundTrader,
        )
        refresh_roster = tuple(RefreshBackgroundTrader(**asdict(trader)) for trader in roster)
    elif momentum_anchor == MOMENTUM_ANCHOR:
        from marketworld.scenarios.background_market_momentum_anchor_research import (
            BackgroundTrader as MomentumBackgroundTrader,
        )

        momentum_roster = tuple(MomentumBackgroundTrader(**asdict(trader)) for trader in roster)
    sentiment = PublicSentiment(24)
    industry = {f.symbol: f.industry for f in world.firms}
    bridge = ProductPacedSessionBridge(
        root,
        plan.model,
        plan.commitment,
        aggregate_top_depth=aggregate_top_depth,
        market_shape=plan.identity.get("market_shape"),
        role_sizing=plan.identity.get("role_sizing"),
        momentum_anchor=plan.identity.get("momentum_anchor"),
        actor_refresh=plan.identity.get("actor_refresh"),
        terminal_receipt_v2=terminal_receipt_v2,
        private_fill_paging_v1=private_fill_paging_v1,
    )
    depth_capture_ns: list[int] = []
    bridge.company_profiles = [
        {"symbol": f.symbol, "industry": f.industry, "shares": f.shares} for f in world.firms
    ]
    traces: list[dict[str, Any]] = []
    execution: list[dict[str, Any]] = []
    prior: list[dict[str, Any]] = []
    used: set[str] = set()
    history_report = None

    budget = TrialBudget(wall_seconds=1200)

    def check_budget() -> None:
        _check_budget(root, started, budget)

    with bridge:
        assert bridge.url is not None
        print(
            json.dumps(
                {
                    "url": bridge.url,
                    "entrant_token": bridge.token,
                    "mode": "http-paced-accelerated-research",
                    "profile": profile,
                    **({"market_shape": plan.identity["market_shape"]} if market_shape else {}),
                    **({"role_sizing": plan.identity["role_sizing"]} if role_sizing else {}),
                    **(
                        {"momentum_anchor": plan.identity["momentum_anchor"]}
                        if momentum_anchor else {}
                    ),
                    **({"actor_refresh": plan.identity["actor_refresh"]} if actor_refresh else {}),
                    **({
                        "transport_identity": bridge.transport_identity,
                        "transport_commitment": bridge.transport_commitment,
                    } if bridge.transport_identity is not None else {}),
                    "version": PRODUCT_VERSION,
                    "plan_commitment": plan.commitment,
                    "ranking_eligible": False,
                }
            ),
            flush=True,
        )
        with open_hybrid_manager(db) as manager:
            assert manager._store is not None
            tokens = cast(dict[str, str], init["participant_tokens"])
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
                maker_policy="inventory-v1",
                maker_quote_anchor_policy="reference-on-untraded-v1",
                willingness_policy="bounded-willingness-v1",
                group_traders=16,
                sentiment=sentiment,
                industries=industry,
                enable_public_sentiment=True,
                background_role_allocation_policy=ROLE,
                check_budget=check_budget,
                actor_refresh_policy=actor_refresh,
            )
            (root / "history-bars.json").write_bytes(canonical(bars) + b"\n")
            bridge.publish_history(
                [
                    {
                        "day": v.day,
                        "reference_ticks": v.reference_ticks,
                        "index_levels": v.index_levels,
                    }
                    for v in world.history
                ],
                bars,
            )
            bridge.wait_ready(180)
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
                    if momentum_anchor == MOMENTUM_ANCHOR and (w - 1) % 24 == 0:
                        if actor_refresh == ACTOR_REFRESH:
                            from marketworld.scenarios import background_market_actor_refresh_research as refresh_market
                            momentum_anchors = refresh_market.capture_prior_traded_closes(
                                manager, RUN_ID, tick - 1
                            )
                        else:
                            from marketworld.scenarios import (
                                background_market_momentum_anchor_research as momentum_market,
                            )
                            momentum_anchors = momentum_market.capture_prior_traded_closes(
                                manager, RUN_ID, tick - 1
                            )
                        mapping = {
                            symbol: asdict(value) for symbol, value in momentum_anchors.items()
                        }
                        anchor_row = {
                            "market_window": w, "boundary": tick - 1,
                            "mapping": mapping, "sha256": digest(mapping),
                        }
                        anchors.append(anchor_row)
                        with (root / "private-momentum-anchors.jsonl").open("ab") as anchor_file:
                            anchor_file.write(canonical(anchor_row) + b"\n")
                            anchor_file.flush()
                            os.fsync(anchor_file.fileno())
                    manager.advance_run(RUN_ID, tick)
                    public = plan.public(world, w)
                    sent = dict(sentiment.update(public))
                    if market_shape == LADDER_SHAPE:
                        from marketworld.scenarios.background_market_ladder_research import (
                            execute_background_window as ladder_window,
                        )

                        bg: Any = ladder_window(
                            manager,
                            RUN_ID,
                            ladder_roster,
                            actors,
                            dict(public.reference_ticks),
                            cfg.seed,
                            tick,
                            group_traders=16,
                            sentiments={s: sent[i] for s, i in industry.items()},
                            maker_policy="inventory-ladder-research-v1",
                            maker_quote_anchor_policy="reference-on-untraded-v1",
                            willingness_policy="bounded-willingness-v1",
                        )
                    elif actor_refresh == ACTOR_REFRESH:
                        from marketworld.scenarios import background_market_actor_refresh_research as refresh_market

                        bg = refresh_market.execute_background_window(
                            manager,
                            RUN_ID,
                            refresh_roster,
                            actors,
                            dict(public.reference_ticks),
                            cfg.seed,
                            tick,
                            group_traders=16,
                            sentiments={s: sent[i] for s, i in industry.items()},
                            maker_policy="inventory-v1",
                            maker_quote_anchor_policy="reference-on-untraded-v1",
                            willingness_policy="bounded-willingness-v1",
                            role_sizing_policy=ROLE_SIZING,
                            role_sizing_audit=sizing_audit,
                            momentum_anchor_policy=MOMENTUM_ANCHOR,
                            momentum_anchors=momentum_anchors,
                            formal_tick_offset=OFFSET,
                            windows_per_day=24,
                            actor_refresh_policy=ACTOR_REFRESH,
                        )
                    elif momentum_anchor == MOMENTUM_ANCHOR:
                        from marketworld.scenarios import (
                            background_market_momentum_anchor_research as momentum_market,
                        )

                        bg = momentum_market.execute_background_window(
                            manager,
                            RUN_ID,
                            momentum_roster,
                            actors,
                            dict(public.reference_ticks),
                            cfg.seed,
                            tick,
                            group_traders=16,
                            sentiments={s: sent[i] for s, i in industry.items()},
                            maker_policy="inventory-v1",
                            maker_quote_anchor_policy="reference-on-untraded-v1",
                            willingness_policy="bounded-willingness-v1",
                            role_sizing_policy=ROLE_SIZING if role_sizing else "fixed-lots-v1",
                            role_sizing_audit=sizing_audit if role_sizing else None,
                            momentum_anchor_policy=MOMENTUM_ANCHOR,
                            momentum_anchors=momentum_anchors,
                            formal_tick_offset=OFFSET,
                            windows_per_day=24,
                        )
                    elif role_sizing == ROLE_SIZING:
                        from marketworld.scenarios.background_market_role_sizing_research import (
                            execute_background_window as sizing_window,
                        )

                        bg = sizing_window(
                            manager,
                            RUN_ID,
                            sizing_roster,
                            actors,
                            dict(public.reference_ticks),
                            cfg.seed,
                            tick,
                            group_traders=16,
                            sentiments={s: sent[i] for s, i in industry.items()},
                            maker_policy="inventory-v1",
                            maker_quote_anchor_policy="reference-on-untraded-v1",
                            willingness_policy="bounded-willingness-v1",
                            role_sizing_policy="role-notional-sizing-v1",
                            role_sizing_audit=sizing_audit,
                        )
                    else:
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
                            maker_policy="inventory-v1",
                            maker_quote_anchor_policy="reference-on-untraded-v1",
                            willingness_policy="bounded-willingness-v1",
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
                    if aggregate_top_depth:
                        depth_start = time.perf_counter_ns()
                        run = manager.get_run(RUN_ID)
                        depth = []
                        for q in quotes:
                            bid = run.top_price_depth(q["instrument_id"], Side.BUY)
                            ask = run.top_price_depth(q["instrument_id"], Side.SELL)
                            depth.append(
                                {
                                    "instrument_id": q["instrument_id"],
                                    "trading_halted": q["trading_halted"],
                                    "bid": asdict(bid) if bid is not None else None,
                                    "ask": asdict(ask) if ask is not None else None,
                                }
                            )
                        require(
                            run.market_revision == obs.market_revision,
                            "depth capture revision differs",
                        )
                        feed = bridge.publish_market_with_depth(
                            w,
                            tick,
                            obs.market_revision,
                            asdict(public),
                            quotes,
                            depth,
                            time.perf_counter_ns() - depth_start,
                        )
                        depth_capture_ns.append(time.perf_counter_ns() - depth_start)
                    else:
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
                                    s.instrument_id: s.lot_size for s in _specs(world, HISTORY)
                                },
                            },
                            "timing": {
                                "mode": "accelerated-no-real-window-wait",
                                "decision_budget_seconds": 2,
                                "nominal_market_period_seconds": 5,
                                "nominal_decision_period_seconds": 20,
                            },
                        }
                        if private_fill_paging_v1:
                            first_head = page.head_sequence
                            pages = [request["execution_updates"].copy()]
                            require(page.market_revision == obs.market_revision,
                                    "private fill snapshot revision differs")
                            while page.has_more:
                                require(len(pages) < 64, "private fill snapshot exceeds page cap")
                                page = manager.fills(entrant, fill_seq, fill_index, limit=256)
                                require(page.head_sequence == first_head
                                        and page.market_revision == obs.market_revision,
                                        "private fill snapshot head/revision changed")
                                fill_seq, fill_index = page.next_sequence, page.next_trade_index
                                extras = [asdict(f) for f in page.fills]
                                for f in extras:
                                    f["order_id"] = f["order_id"].removeprefix("entrant:")
                                pages.append({"fills": extras, "has_more": page.has_more,
                                              "next_sequence": fill_seq,
                                              "next_trade_index": fill_index})
                            request["execution_updates"]["snapshot"] = bridge.freeze_fill_pages(
                                n, obs.market_revision, first_head, pages
                            )
                        request["plan_commitment"] = plan.commitment
                        if actor_refresh:
                            request["actor_refresh"] = plan.identity["actor_refresh"]
                        if momentum_anchor:
                            request["prior_traded_closes"] = anchors[-1]
                        if n == 1:
                            assert bridge.history_view is not None
                            request["public_history"] = {
                                "route": "/history",
                                "history_sha256": bridge.history_view["history_sha256"],
                                "sessions": 120,
                            }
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
                    event["completed_elapsed_ns"] = time.perf_counter_ns() - bridge.clock_anchor_ns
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
                            and stream_state_fingerprint(manager.get_run(RUN_ID)) == current_fp,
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
            _, final_valuation = final.value_portfolio(ENTRANT)
            final_orders = []
            final_unseen = []
            for oid in sorted(used):
                try:
                    order = asdict(manager.own_order(entrant, "entrant:" + oid))
                    order["order_id"] = oid
                    final_orders.append(order)
                except OpenOrderNotFoundError:
                    pass
            for _ in range(64):
                page = manager.fills(entrant, fill_seq, fill_index, limit=256)
                for terminal_fill in page.fills:
                    item = asdict(terminal_fill)
                    item["order_id"] = item["order_id"].removeprefix("entrant:")
                    final_unseen.append(item)
                fill_seq, fill_index = page.next_sequence, page.next_trade_index
                if not page.has_more:
                    break
            else:
                raise RuntimeError("terminal fill cursor could not be caught up")
        seal_hybrid_hot(db, RUN_ID, through_sequence=head, codec="zstd-19")
        raw_db_bytes = db.stat().st_size
        compact_completed_hybrid(db, RUN_ID, expected_head=head, check_budget=check_budget)
        db_sha = hashlib.sha256(db.read_bytes()).hexdigest()
        with closing(_HybridReadStore(db)) as store:
            require(store.verify_hash_chain(RUN_ID), "durable chain invalid")
            recovered = RunManager(store).get_run(RUN_ID)
            require(
                stream_state_fingerprint(recovered) == fp and recovered.current_tick == final_tick,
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
            actor_refresh_proof: dict[str, Any] | None = None
            if actor_refresh:
                from marketworld.scenarios.paced_actor_refresh_evidence import verify_actor_refresh_order
                actor_refresh_proof = verify_actor_refresh_order(store, RUN_ID, roster, cfg.seed, OFFSET + WINDOWS)
                require(
                    actor_refresh_proof["durable_background_submissions"] == (
                        history_report["background_counts"]["submitted"]
                        + sum(row["background"]["submitted"] for row in traces)
                    ), "actor refresh durable submission count differs",
                )
            if momentum_anchor:
                from marketworld.scenarios.paced_momentum_anchor_evidence import verify_anchor_rows

                require(len(anchors) == 30, "incomplete prior-close anchor coverage")
                anchor_checks = verify_anchor_rows(store, RUN_ID, set(industry), anchors)
            actor: list[dict[str, Any]] = []
            expected_actions = {
                f"paced-http-full:{e['round']}:{i}": [
                    action,
                    {"tick": OFFSET + e["origin_market_window"]},
                ]
                for e in execution
                for i, action in enumerate(e["decision"]["actions"])
            }
            trades = participant_party_fills = background = 0
            for raw_row in store.iter_timeline(RUN_ID, include_trades=True):
                r = cast(dict[str, Any], raw_row)
                if r["event_type"] not in ("submit_order", "cancel_order"):
                    continue
                if r["tick"] > OFFSET:
                    participant_party_fills += sum(
                        1 for trade in r["trades"]
                        if trade["buyer_id"] == ENTRANT or trade["seller_id"] == ENTRANT
                    )
                if r["participant_id"] == ENTRANT:
                    _match_action(r, expected_actions.pop(r["action_id"]))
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
        require(not expected_actions, "missing actual entrant action")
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
            assert isinstance(canonical_world, NetworkWorld) and physical_receipt is not None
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
                and physical_receipt["prefix_truth_sha256"] == verify_branch.prefix_truth_sha256
                and physical_receipt["prefix_public_sha256"] == verify_branch.prefix_public_sha256,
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
                    canonical(row["world"]) == canonical(asdict(plan.public(canonical_world, w))),
                    "V1 released public projection differs",
                )
        bridge.terminal_view = {
            **bridge.terminal_transport_fields(),
            "status": "full-accelerated-independently-replayed",
            "completed_rounds": DECISIONS,
            "market_windows": WINDOWS,
            "actual_final_tick": final_tick,
            "actual_account": final_obs["account"],
            "actual_mark_valuation": asdict(final_valuation),
            "final_receipts": prior,
            "final_unseen_fills": final_unseen,
            "final_fill_cursor": [fill_seq, fill_index],
            "own_orders": final_orders,
            "ranking_eligible": False,
            "score_eligible": False,
            "full_hour_completed": False,
            "full_logical_session_completed": True,
            "actual_liquidated": False,
            **({"actor_refresh_evidence": actor_refresh_proof} if actor_refresh else {}),
        }
        ack = bridge.finish(
            DECISIONS,
            check_ack_budget=lambda required: _check_terminal_ack_budget(
                root, started, budget, required
            ),
        )
        require(ack, "missing negotiated terminal ACK")
    depth_summary: dict[str, Any] = {}
    if aggregate_top_depth:
        require(len(bridge.depth_feed) == WINDOWS, "incomplete depth evidence")
        depth_path = root / "public-market-depth.json"
        depth_path.write_bytes(
            canonical(
                {
                    "version": "aggregate-top-depth-v1",
                    "windows": bridge.depth_feed,
                    "capture_ns": depth_capture_ns,
                }
            )
            + b"\n"
        )
        depth_summary = {
            "aggregate_top_depth": {
                "version": "aggregate-top-depth-v1",
                "windows": len(bridge.depth_feed),
                "raw_sha256": hashlib.sha256(depth_path.read_bytes()).hexdigest(),
                "experiment_source_sha256": hashlib.sha256(
                    (Path(__file__).resolve().parents[1] / "runs" / "experiment.py").read_bytes()
                ).hexdigest(),
                "independent_depth_replay": False,
            }
        }
    evidence = {
        **depth_summary,
        **({"actor_refresh": plan.identity["actor_refresh"],
            "actor_refresh_evidence": actor_refresh_proof} if actor_refresh else {}),
        **({
            "momentum_anchor": plan.identity["momentum_anchor"],
            "momentum_anchor_rows": anchors,
            "momentum_anchor_verified_boundaries": anchor_checks,
        } if momentum_anchor else {}),
        **({"market_shape": plan.identity["market_shape"]} if market_shape else {}),
        **(
            {"role_sizing": plan.identity["role_sizing"], "role_sizing_audit": sizing_audit}
            if role_sizing
            else {}
        ),
        "version": PRODUCT_VERSION,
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
        # The legacy diagnostic counts only entrant-initiated trade rows.
        "durable_actor_fills": trades,
        "durable_initiated_fill_count": trades,
        "durable_participant_party_fill_count": participant_party_fills,
        "fill_count_semantics": "participant-party-per-durable-trade-v1",
        "durable_background_actions": background,
        "db_sha256": db_sha,
        "db_bytes": db.stat().st_size,
        "state_fingerprint": fp,
        "recovery_verified": True,
        "quote_tape_sha256": quote_digest.hexdigest(),
        "terminal_ack": ack,
        **({
            "transport_identity": bridge.transport_identity,
            "transport_commitment": bridge.transport_commitment,
        } if bridge.transport_identity is not None else {}),
        **({
            "terminal_receipt_protocol": "terminal-receipt-v2",
            "terminal_receipt_sha256": bridge.terminal_served_sha256,
        } if terminal_receipt_v2 else {}),
        **({
            "private_fill_paging_protocol": "same-window-private-fill-v1",
            "private_fill_coverage_trace": bridge.fill_coverage_trace,
        } if private_fill_paging_v1 else {}),
        "terminal": bridge.terminal_view,
        "client_trace_sha256": None,
        "external_trace_independently_verified": False,
        "source_attestation": source_attestation(),
        "raw_db_bytes_before_compaction": raw_db_bytes,
    }
    (root / "full-evidence.json").write_bytes(canonical(evidence) + b"\n")
    public_result = {
        **depth_summary,
        **({"actor_refresh": plan.identity["actor_refresh"],
            "actor_refresh_evidence": actor_refresh_proof} if actor_refresh else {}),
        **({
            "momentum_anchor": plan.identity["momentum_anchor"],
            "momentum_anchor_verified_boundaries": anchor_checks,
        } if momentum_anchor else {}),
        **({"market_shape": plan.identity["market_shape"]} if market_shape else {}),
        **({"role_sizing": plan.identity["role_sizing"]} if role_sizing else {}),
        "version": PRODUCT_VERSION,
        "profile": profile,
        "model": plan.model,
        "plan_commitment": plan.commitment,
        "score_eligible": False,
        "ranking_eligible": False,
        "terminal_ack": ack,
        **({
            "transport_identity": bridge.transport_identity,
            "transport_commitment": bridge.transport_commitment,
        } if bridge.transport_identity is not None else {}),
        **({
            "terminal_receipt_protocol": "terminal-receipt-v2",
            "terminal_receipt_sha256": bridge.terminal_served_sha256,
        } if terminal_receipt_v2 else {}),
        **({
            "private_fill_paging_protocol": "same-window-private-fill-v1",
        } if private_fill_paging_v1 else {}),
        "complete_logical_session": True,
        "full_actual_hour": False,
        "actual_mark_equity_minor": final_valuation.equity_minor,
        "actual_cash_minor": final_valuation.cash_minor,
        "actual_liquidated": False,
        "independent_market_replay": True,
        "external_trace_independently_verified": False,
        "final_own_order_count": len(final_orders),
        "final_unseen_fill_count": len(final_unseen),
        "actual_market_windows": 720,
        "actual_decisions": 180,
        "db_bytes": db.stat().st_size,
        "raw_db_bytes_before_compaction": raw_db_bytes,
        "actual_wall_seconds": time.perf_counter() - started,
        "source_attestation": source_attestation(),
    }
    (root / "public-result.json").write_bytes(canonical(public_result) + b"\n")
    return public_result


def source_attestation() -> dict[str, Any]:
    parent = Path(__file__).resolve().parent
    names = (
        "paced_http_full_runtime.py",
        "paced_http_full_plan.py",
        "paced_http_full_research.py",
        "paced_http_product.py",
        "paced_http_client.py",
        "paced_http_research.py",
        "fixtures/exam_stimulus_known_demo.json",
    )
    hashes = {n: hashlib.sha256((parent / n).read_bytes()).hexdigest() for n in names}
    return {"module_sha256": hashes, "commitment": digest(hashes)}


KNOWN_ACTOR_REFRESH_PLAN = "2979490302199d21d07c8797772fc9fc3254245f62227de495c0f1ed932229f9"

KNOWN_MOMENTUM_PLAN = "161cd3e7eb893aff724a6e729e566c55f011a34238831c733713c2275509d6c3"
KNOWN_SIZING_MOMENTUM_PLAN = "cd36a1d10e815a7e63af407e44734772e2b7953f23305890f9ce92f74c95d896"

KNOWN_SIZING_PLAN = "d4c2d7d6334bb723e4fa661f3356ad4cbafb23df7402ae24e19594c75b08d91f"

KNOWN_LADDER_PLAN = "5a590c1f15997706f7c3fde14a66f46dc6c782dc0723c5e0fca895bf0ba731ec"

KNOWN_PLANS = {
    "v1": "bca0315b1f11eeb2bf897ca387af997a1fa2fa0b7e7d8a88afe2762bb341d1fc",
    "v2-scripted": "827c61370b98c1362558f906163ceba639620372bcd3445f751d7b900fd22ff4",
}


def main(argv: Sequence[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--profile", choices=("v1", "v2-scripted"), required=True)
    p.add_argument(
        "--source-plan",
        type=Path,
        default=Path(__file__).resolve().parent / "fixtures/exam_stimulus_known_demo.json",
    )
    p.add_argument(
        "--expected-plan-sha",
        help="optional independent known-edition commitment; mismatch rejected",
    )
    p.add_argument(
        "--aggregate-top-depth",
        action="store_true",
        help="opt-in gross top-price depth sidecar",
    )
    p.add_argument(
        "--market-shape",
        choices=(LADDER_SHAPE,),
        help="explicit research-only ladder shape; v2-scripted only",
    )
    p.add_argument(
        "--role-sizing", choices=(ROLE_SIZING,),
        help="explicit research-only role sizing; v2-scripted without maker-ladder-v1 only",
    )
    p.add_argument(
        "--momentum-anchor", choices=(MOMENTUM_ANCHOR,),
        help="explicit prior actual completed traded close research; v2-scripted without ladder",
    )
    p.add_argument("--actor-refresh", choices=(ACTOR_REFRESH,), help="opt-in frozen actor refresh profile")
    p.add_argument("--terminal-receipt-v2", action="store_true")
    p.add_argument("--private-fill-paging-v1", action="store_true")
    a = p.parse_args(argv)
    if a.market_shape is not None and a.profile != "v2-scripted":
        p.error("maker-ladder-v1 requires v2-scripted")
    if a.role_sizing is not None and (a.profile != "v2-scripted" or a.market_shape is not None):
        p.error("role-notional-sizing-v1 requires v2-scripted without maker-ladder-v1")
    if a.momentum_anchor is not None and (a.profile != "v2-scripted" or a.market_shape is not None):
        p.error("prior-traded-close-v1 requires v2-scripted without maker-ladder-v1")
    if a.actor_refresh is not None and not (
        a.profile == "v2-scripted" and a.role_sizing == ROLE_SIZING and a.momentum_anchor == MOMENTUM_ANCHOR
        and a.market_shape is None and a.aggregate_top_depth and a.private_fill_paging_v1
        and a.terminal_receipt_v2
    ):
        p.error("actor-refresh requires v2-scripted, role sizing, prior close, depth, paging and terminal receipt without ladder")
    expected = (
        KNOWN_ACTOR_REFRESH_PLAN if a.actor_refresh else
        KNOWN_SIZING_MOMENTUM_PLAN
        if a.momentum_anchor and a.role_sizing
        else KNOWN_MOMENTUM_PLAN
        if a.momentum_anchor
        else KNOWN_SIZING_PLAN
        if a.role_sizing
        else KNOWN_LADDER_PLAN
        if a.market_shape
        else KNOWN_PLANS[a.profile]
    )
    if a.expected_plan_sha is not None and a.expected_plan_sha != expected:
        p.error("expected plan does not match installed known engineering edition")
    result = run_session(
        a.output,
        a.profile,
        a.source_plan,
        expected,
        aggregate_top_depth=a.aggregate_top_depth,
        market_shape=a.market_shape,
        role_sizing=a.role_sizing,
        momentum_anchor=a.momentum_anchor,
        actor_refresh=a.actor_refresh,
        terminal_receipt_v2=a.terminal_receipt_v2,
        private_fill_paging_v1=a.private_fill_paging_v1,
    )
    print(
        json.dumps(
            {
                "status": "research-completed",
                "ranking_eligible": False,
                "public_result": str(a.output / "public-result.json"),
                "terminal_ack": result["terminal_ack"],
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
