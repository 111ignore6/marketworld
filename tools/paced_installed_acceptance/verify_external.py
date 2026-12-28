"""Independent actual external first-user history, private observation/fill and terminal audit."""

from __future__ import annotations

import argparse
import hashlib
import json
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from private_replay import audit_private_boundaries

from marketworld.evaluation.intraday_research_scoring import _match_action
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.continuous_history import audit_continuous_prefix
from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.scenarios.paced_http_full_plan import Plan
from marketworld.scenarios.product_research import canonical, digest
from marketworld.scenarios.windows import ENTRANT, _public_receipt
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.v10_init import InitManifest


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def same(a, b, msg):
    require(canonical(a) == canonical(b), msg)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def own_account(run):
    acct = run.account(ENTRANT)
    return {
        "cash_minor": acct.cash_minor,
        "reserved_cash_minor": acct.reserved_cash_minor,
        "available_cash_minor": acct.available_cash_minor,
        "positions": [
            {
                "instrument_id": i.instrument_id,
                "quantity": acct.positions.get(i.instrument_id, 0),
                "reserved_quantity": acct.reserved_positions.get(i.instrument_id, 0),
                "available_quantity": acct.available_position(i.instrument_id),
            }
            for i in run.config.instruments
        ],
    }


def own_orders(run, used):
    result = []
    for oid in sorted(used):
        r = run.own_order(ENTRANT, "entrant:" + oid)
        if r is not None:
            result.append(
                {
                    "order_id": oid,
                    "instrument_id": r.instrument_id,
                    "side": r.side,
                    "limit_price_ticks": r.limit_price_ticks,
                    "remaining_quantity": r.remaining_quantity,
                    "reserved_cash_minor": r.cash_reserved_minor,
                    "current_tick": run.current_tick,
                    "market_revision": run.market_revision,
                }
            )
    return result


def fill_page(durable_fills, head, sequence, index):
    # Read-only sealed store intentionally does not expose writer fill lookup;
    # replay all immutable actual timeline trade rows, then independently apply
    # the exact public cursor semantics and bounded sequence window.
    through = min(head, sequence + 2047)
    rows = [
        r
        for r in durable_fills
        if sequence <= r["sequence"] <= through
        and (r["sequence"] > sequence or r["trade_index"] >= index)
    ][:257]
    fills = []
    for r in rows[:256]:
        buy = r["buyer_id"] == ENTRANT
        fills.append(
            {
                "sequence": r["sequence"],
                "trade_index": r["trade_index"],
                "trade_id": r["trade_id"],
                "instrument_id": r["instrument_id"],
                "side": "buy" if buy else "sell",
                "order_id": r["buy_order_id" if buy else "sell_order_id"].removeprefix("entrant:"),
                "price_ticks": r["price_ticks"],
                "quantity": r["quantity"],
                "executed_at": r["executed_at"],
            }
        )
    if len(rows) > 256:
        next_seq, next_index = rows[256]["sequence"], rows[256]["trade_index"]
    else:
        next_seq, next_index = through + 1, 0
    return {
        "fills": fills,
        "has_more": next_seq <= head,
        "next_sequence": next_seq,
        "next_trade_index": next_index,
    }


def verify(root, expected_receipt_sha, source_plan):
    receipt_path = root / "operator-external-receipt.json"
    receipt = read(receipt_path)
    require(sha(receipt_path) == expected_receipt_sha, "independent operator receipt differs")
    m = root / "market"
    e = read(m / "full-evidence.json")
    pub = read(m / "public-result.json")
    plan = Plan("v2-scripted", source_plan)
    require(
        receipt["external_trace_sha256"] == sha(root / "external-client.jsonl")
        and receipt["host_public_result_sha256"] == sha(m / "public-result.json")
        and receipt["host_private_evidence_sha256"] == sha(m / "full-evidence.json")
        and receipt["plan_commitment"] == plan.commitment == e["plan_commitment"]
        and pub["terminal_ack"] is True
        and e["ranking_eligible"] is False
        and e["actual_http_client"] is True,
        "actual exact installed receipt scope",
    )
    rows = [json.loads(s) for s in (root / "external-client.jsonl").read_bytes().splitlines()]
    history = [r for r in rows if r["type"] == "history"]
    require(len(history) == 1, "actual history response absent")
    h = history[0]["body"]
    require(
        h["history_sha256"] == digest({k: v for k, v in h.items() if k != "history_sha256"})
        and h["history_sessions"] == 120,
        "actual history digest",
    )
    same(h["traded_history"], read(m / "history-bars.json"), "actual traded history differs")
    world = plan.world()
    same(
        h["reference_history"],
        [
            {"day": v.day, "reference_ticks": v.reference_ticks, "index_levels": v.index_levels}
            for v in world.history
        ],
        "actual historical reference differs",
    )
    require(
        len(h["traded_history"]) == 2400
        and all(
            r["trade_count"] > 0
            or (
                r["volume"] == 0
                and all(
                    r[k] is None for k in ("open_ticks", "high_ticks", "low_ticks", "close_ticks")
                )
            )
            for r in h["traded_history"]
        ),
        "history null trades",
    )
    ds = [r for r in rows if r["type"] == "decision"]
    rs = [r for r in rows if r["type"] == "receipt"]
    feeds = [r["row"] for r in rows if r["type"] == "feed"]
    require(
        len(ds) == len(rs) == 180 and len(feeds) == 720 and all(r["status"] == 202 for r in rs),
        "external complete coverage",
    )
    same(feeds, e["actual_public_feed"], "actual public HTTP feed differs")
    terminal = next(r for r in rows if r["type"] == "terminal")
    t = terminal.get("body", terminal.get("terminal"))
    same(t, e["terminal"], "actual terminal response differs")
    require(e["terminal_ack"] is True, "negotiated host ACK absent")
    expected_actions = {}
    prior = []
    facts = []
    for r, d, x in zip(ds, e["decision_ingress"], e["execution_receipts"], strict=True):
        n = r["round"]
        w = r["window"]
        decision = r["decision"]
        require(
            n == d["round"] == x["round"]
            and digest(w) == r["window_sha256"] == d["frozen_request_sha256"]
            and digest(decision) == r["decision_sha256"] == d["decision_sha256"],
            "exact full external observation/decision admission",
        )
        same(decision, x["decision"], "actual decision differs")
        same(w["previous_receipts"], prior, "previous receipt delivery differs")
        prior = x["receipts"]
        if n == 1:
            require(
                w["public_history"]["history_sha256"] == h["history_sha256"],
                "first decision history reference",
            )
        if "private_physical_fact" in w:
            facts.append((n, digest(w["private_physical_fact"])))
        for i, a in enumerate(decision["actions"]):
            expected_actions[f"paced-http-full:{n}:{i}"] = [a, {"tick": w["tick"]}]
    require(facts == [(37, e["private_fact_sha256"])], "actual private fact cutoff")
    same(t["final_receipts"], prior, "last order receipt visibility")
    manifest = InitManifest.model_validate(read(m / "market-manifest.json"))
    db = m / "full.sqlite3"
    db_sha = sha(db)
    require(db_sha == e["db_sha256"], "sealed actual product DB")
    used = set()
    cursor = None
    accounts = orders = pages = 0
    with closing(_HybridReadStore(db)) as store:
        require(store.verify_hash_chain(RUN_ID), "independent DB chain")
        durable_fills = []
        submit_ticks = {}
        for event in store.iter_timeline(RUN_ID, include_trades=True):
            if event["participant_id"] == ENTRANT and event["event_type"] == "submit_order":
                submit_ticks[event["payload"]["order_id"]] = event["tick"]
            for trade_index, trade in enumerate(event["trades"]):
                if ENTRANT in (trade["buyer_id"], trade["seller_id"]):
                    durable_fills.append(
                        {**trade, "sequence": event["sequence"], "trade_index": trade_index}
                    )
        passive_fills = sum(
            t["executed_at"]
            > submit_ticks[t["buy_order_id"] if t["buyer_id"] == ENTRANT else t["sell_order_id"]]
            for t in durable_fills
        )
        prefix = audit_continuous_prefix(store, manifest, ENTRANT, replay=True)
        same(prefix.bars, h["traded_history"], "independently replayed history")
        cursor = [prefix.head_sequence + 1, 0]

        def capture(run, head):
            nonlocal cursor, accounts, orders, pages
            if (run.current_tick - 121) % 4 != 0:
                return
            n = (run.current_tick - 121) // 4 + 1
            row = ds[n - 1]
            w = row["window"]
            obs = {
                "run_id": RUN_ID,
                "run_status": run.status,
                "current_tick": run.current_tick,
                "market_revision": run.market_revision,
                "instruments": [
                    asdict(run.snapshot(i.instrument_id)) for i in run.config.instruments
                ],
                "account": own_account(run),
            }
            same(
                w["observation"],
                obs,
                "private account or observation differs from independent boundary",
            )
            accounts += 1
            same(w["own_orders"], own_orders(run, used), "private order list differs")
            orders += 1
            f = fill_page(durable_fills, head, *cursor)
            actual = w["execution_updates"]
            require(
                canonical(actual) == canonical(f),
                f"private fill page/cursor mismatch round={n} head={head}",
            )
            cursor = [f["next_sequence"], f["next_trade_index"]]
            pages += 1
            for a in row["decision"]["actions"]:
                if a["kind"] == "submit":
                    used.add(a["order_id"])

        audit_private_boundaries(
            store,
            manifest,
            ENTRANT,
            offset=120,
            path=m / "public-market-tape.jsonl",
            expected_digest=e["quote_tape_sha256"],
            market_windows=720,
            on_capture=capture,
        )
        require(
            accounts == orders == pages == 180, "missing independent private observation boundaries"
        )
        run = RunManager(store).get_run(RUN_ID)
        require(
            stream_state_fingerprint(run) == e["state_fingerprint"] and run.current_tick == 841,
            "terminal durable replay",
        )
        same(t["actual_account"], own_account(run), "actual terminal account differs")
        _, valuation = run.value_portfolio(ENTRANT)
        same(t["actual_mark_valuation"], asdict(valuation), "actual terminal valuation differs")
        same(t["own_orders"], own_orders(run, used), "actual final open orders differ")
        head = store.timeline_head_sequence(RUN_ID)
        unseen = []
        for _ in range(64):
            f = fill_page(durable_fills, head, *cursor)
            unseen.extend(f["fills"])
            cursor = [f["next_sequence"], f["next_trade_index"]]
            if not f["has_more"]:
                break
        else:
            raise ValueError("terminal cursor did not catch up")
        same(t["final_unseen_fills"], unseen, "final unseen actual fills differ")
        same(t["final_fill_cursor"], cursor, "final cursor differs")
        final_actor = []
        total = 0
        actual_by_round = {}
        for r in store.iter_timeline(RUN_ID, include_trades=True):
            if r["participant_id"] != ENTRANT or r["event_type"] not in (
                "submit_order",
                "cancel_order",
            ):
                continue
            _match_action(r, expected_actions.pop(r["action_id"]))
            n = (r["tick"] - 121) // 4 + 1
            actual_by_round.setdefault(n, []).append(
                _public_receipt(RunManager._receipt_from_record({**r, "run_id": RUN_ID}))
            )
            total += len(r["trades"])
            if n == 180:
                final_actor.append(r)
        require(
            not expected_actions and total == e["durable_actor_fills"],
            "actual durable entrant actions/fills differ",
        )
        for n, r in enumerate(e["execution_receipts"], 1):
            same(r["receipts"], actual_by_round.get(n, []), "actual durable action receipt differs")
        require(
            len(final_actor) >= 2
            and any(r["accepted"] and len(r["trades"]) > 0 for r in final_actor),
            "last actual marketable order fill absent",
        )
    require(
        sha(db) == db_sha and len(t["final_unseen_fills"]) >= 1,
        "final actual unseen fill or immutable DB absent",
    )
    return {
        "source_attestation": e["source_attestation"],
        "plan_sha256": plan.commitment,
        "operator_receipt_sha256": expected_receipt_sha,
        "external_trace_sha256": receipt["external_trace_sha256"],
        "actual_history_sessions": 120,
        "actual_traded_bars": 2400,
        "actual_market_windows": 720,
        "actual_decisions": 180,
        "private_observation_replayed": accounts,
        "private_order_list_replayed": orders,
        "private_fill_page_replayed": pages,
        "last_round_actual_actions": len(final_actor),
        "final_unseen_fill_count": len(t["final_unseen_fills"]),
        "actual_passive_fills_after_submit_tick": passive_fills,
        "actual_entrant_total_unique_fills": len(durable_fills),
        "actual_immediate_action_fills": total,
        "final_later_tick_fill_count": sum(f["executed_at"] > 837 for f in t["final_unseen_fills"]),
        "final_open_order_count": len(t["own_orders"]),
        "terminal_ack": True,
        "independent_market_replay": True,
        "external_trace_independently_verified": True,
        "actual_terminal_cash_minor": valuation.cash_minor,
        "actual_terminal_equity_minor": valuation.equity_minor,
        "actual_liquidated": False,
        "actual_wall_seconds": pub["actual_wall_seconds"],
        "db_bytes": pub["db_bytes"],
        "raw_db_bytes_before_compaction": pub["raw_db_bytes_before_compaction"],
        "full_actual_hour": False,
        "ranking_eligible": False,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--operator-receipt-sha", required=True)
    p.add_argument("--source-plan", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    result = verify(a.root, a.operator_receipt_sha, a.source_plan)
    a.out.write_bytes(canonical(result) + b"\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
