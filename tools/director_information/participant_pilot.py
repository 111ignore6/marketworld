"""Research-only actual operator + manual participant market, separate from the original pilot."""

from __future__ import annotations

import argparse
import hashlib
import json
import queue
import re
import subprocess
import time
from contextlib import closing
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from pilot import Director, N, canonical, digest, host, read_journal, require

from marketworld.market.models import Side
from marketworld.participants.service import OpenOrderNotFoundError, RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market import build_roster, execute_background_window
from marketworld.scenarios.economic_trial import (
    ENTRANT,
    RUN_ID,
    _init_manifest,
    _public_receipt,
    _specs,
)
from marketworld.scenarios.economic_world import (
    PublicNews,
    PublicSentiment,
    WorldConfig,
    generate_world,
)
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.v10_init import initialize_v10

PARENT = "2f8a261cb507e2b6414170fe8bff6b4038fbcb6d"
VERSION = "director-manual-participant-v1"
MAX_PER_TICK = 12
ID = re.compile(r"[a-zA-Z0-9_-]{1,48}")


class Participant:
    """HTTP threads only enqueue. All actual market access remains on the owner thread."""

    def __init__(self, director: Director):
        self.d = director
        self.pending: queue.Queue = queue.Queue(maxsize=32)
        self.receipts: dict[str, tuple[bytes, dict[str, Any]]] = {}
        self.order_ids: set[str] = set()
        self.obs = None
        self.public_window = None
        self.own: list[dict] = []
        self.held = False
        self.count = 0

    def state(self) -> dict:
        return {
            "accepting": self.d.boundary and not self.held and not self.d.closed,
            "tick": self.d.tick,
            "revision": self.d.revision,
            "explicit_hold": self.held,
            "observation": self.obs,
            "own_orders": self.own,
            "news": self.d.projection(private=True)["news"],
            "public_window": self.public_window,
            "recent_receipts": [r[1] for r in list(self.receipts.values())[-16:]],
            "quote_semantics": "best bid/ask = [price_ticks, first FIFO order remaining quantity]",
            "fee_bps": 5,
            "lot_size": 1,
        }

    def public_state(self) -> dict:
        return {
            **self.d.projection(),
            "public_window": self.public_window,
            "instruments": None if self.obs is None else self.obs["instruments"],
        }

    def snapshot(self, manager: RunManager, entrant: Any) -> None:
        before = manager.observation(entrant)
        self.obs = asdict(before)
        own = []
        for order_id in sorted(self.order_ids):
            try:
                order = asdict(manager.own_order(entrant, "entrant:" + order_id))
                order["order_id"] = order_id
                own.append(order)
            except OpenOrderNotFoundError:
                pass
        self.own = own
        self.d.revision = before.market_revision

    def request(self, value: Any) -> tuple[int, dict]:
        # Do not hold the director lock while waiting for the actual execution receipt.
        with self.d.lock:
            if type(value) is not dict:
                return 409, {"error": "object required"}
            action_id = value.get("action_id")
            if not isinstance(action_id, str) or ID.fullmatch(action_id) is None:
                return 409, {"error": "invalid action id"}
            if action_id in self.receipts:
                body, result = self.receipts[action_id]
                if canonical(value) == body:
                    return 200, result
                return 409, {"error": "action id already committed with different payload"}
            if not self.d.boundary or self.d.closed or self.held:
                return 409, {"error": "decision boundary closed"}
            response: queue.Queue = queue.Queue(maxsize=1)
            try:
                self.pending.put_nowait((value, response))
            except queue.Full:
                return 503, {"error": "queue full"}
        try:
            return response.get(timeout=2)
        except queue.Empty:
            # Commit may occur despite client timeout. Exact retry retrieves receipt;
            # client must never substitute a different action id after ambiguous failure.
            return 503, {"error": "receipt pending; retry exact action id and payload"}

    def execute(self, manager: RunManager, entrant: Any, body: Any) -> tuple[int, dict]:
        require(type(body) is dict, "object required")
        aid = body.get("action_id")
        require(isinstance(aid, str) and ID.fullmatch(aid) is not None, "invalid action id")
        payload = canonical(body)
        if aid in self.receipts:
            previous, result = self.receipts[aid]
            require(payload == previous, "action id already committed with different payload")
            return 200, result
        require(self.d.boundary and not self.d.closed and not self.held, "decision boundary closed")
        require(
            type(body.get("expected_tick")) is int
            and type(body.get("expected_revision")) is int
            and body["expected_tick"] == self.d.tick
            and body["expected_revision"] == self.d.revision,
            "stale tick/revision",
        )
        require(self.count < MAX_PER_TICK, "decision action cap")
        common = {"action_id", "kind", "expected_tick", "expected_revision"}
        kind = body.get("kind")
        if kind == "hold":
            require(set(body) == common, "invalid hold")
            self.held = True
            result = {
                "kind": "hold",
                "action_id": aid,
                "accepted": True,
                "tick": self.d.tick,
                "revision": self.d.revision,
            }
        elif kind == "submit":
            require(
                set(body) == common | {"order_id", "symbol", "side", "limit_ticks", "quantity"},
                "invalid submit fields",
            )
            oid = body["order_id"]
            require(
                isinstance(oid, str)
                and ID.fullmatch(oid) is not None
                and oid not in self.order_ids,
                "unknown or reused order id",
            )
            require(
                body["symbol"] in self.d.symbols
                and body["side"] in ("buy", "sell")
                and all(
                    type(body[k]) is int and 0 < body[k] <= 2**31 - 1
                    for k in ("limit_ticks", "quantity")
                ),
                "invalid limit order",
            )
            rr = manager.submit_order(
                entrant,
                aid,
                "entrant:" + oid,
                body["symbol"],
                Side(body["side"]),
                body["limit_ticks"],
                body["quantity"],
                expected_revision=self.d.revision,
            )
            if rr.accepted:
                self.order_ids.add(oid)
            result = {"kind": "submit", "action_id": aid, "receipt": _public_receipt(rr)}
        elif kind == "cancel":
            require(set(body) == common | {"order_id"}, "invalid cancel fields")
            oid = body["order_id"]
            require(
                isinstance(oid, str) and oid in {x["order_id"] for x in self.own},
                "order is not currently owned and open",
            )
            rr = manager.cancel_order(
                entrant, aid, "entrant:" + oid, expected_revision=self.d.revision
            )
            result = {"kind": "cancel", "action_id": aid, "receipt": _public_receipt(rr)}
        else:
            raise ValueError("unknown action kind")
        # Separate director evidence and actual DB: do not claim atomic crash resume.
        self.snapshot(manager, entrant)
        if kind == "submit":
            result["remaining_quantity"] = (
                next((o["remaining_quantity"] for o in self.own if o["order_id"] == oid), 0)
                if rr.accepted
                else None
            )
        self.d.append(
            "participant-action", {"body": body, "result": result, "post_revision": self.d.revision}
        )
        self.receipts[aid] = (payload, result)
        self.count += 1
        return 200, result

    def drain(self, manager: RunManager, entrant: Any) -> None:
        # Queue is bounded; exact requests accepted only while the market boundary remains open.
        with self.d.lock:
            for _ in range(32):
                try:
                    body, response = self.pending.get_nowait()
                except queue.Empty:
                    return
                try:
                    result = self.execute(manager, entrant, body)
                except (ValueError, TypeError, KeyError) as exc:
                    result = (409, {"error": str(exc)})
                response.put_nowait(result)

    def finish_boundary(self) -> None:
        with self.d.lock:
            self.d.boundary = False
            while True:
                try:
                    _, response = self.pending.get_nowait()
                except queue.Empty:
                    break
                response.put_nowait((409, {"error": "decision deadline passed"}))
            self.d.append(
                "participant-close",
                {
                    "tick": self.d.tick,
                    "revision": self.d.revision,
                    "explicit_hold": self.held,
                    "actions": self.count,
                },
            )


def run(root: Path, seconds: float, replay: Path | None = None) -> dict:
    root.mkdir()
    cfg = WorldConfig(42, "normal", firms=20, background_traders=100, windows_per_day=24)
    world = generate_world(cfg)
    symbols = {f.symbol: f.industry for f in world.firms}
    db = root / "partial.sqlite3"
    init = initialize_v10(
        db,
        _init_manifest(world, liquidity_profile="notional-v1"),
        engine="v14-lab",
        codec="zstd-19",
    )
    roster = build_roster(
        _specs(world),
        cfg.background_traders,
        cfg.seed,
        liquidity_profile="notional-v1",
        listed_shares={f.symbol: f.shares for f in world.firms},
    )
    d = Director(root / "private-director.jsonl", symbols)
    p = Participant(d)
    server = host(d, p)
    url = f"http://127.0.0.1:{server.server_port}"
    if replay is None:
        print(
            json.dumps({"url": url, "operator_token": d.operator, "entrant_token": d.entrant}),
            flush=True,
        )
    events = [] if replay is None else read_journal(replay)[0]
    sentiment = PublicSentiment(24)
    trace = []
    try:
        with open_hybrid_manager(db) as manager:
            tokens = init["participant_tokens"]
            actors = {
                t.participant_id: manager.authenticate(RUN_ID, tokens[t.participant_id])
                for t in roster
            }
            entrant = manager.authenticate(RUN_ID, tokens[ENTRANT])
            for tick in range(1, N + 1):
                with d.lock:
                    manager.advance_run(RUN_ID, tick)
                    before = manager.observation(entrant)
                    released = d.release(tick)
                    v = world.trading[tick - 1]
                    public = replace(
                        v,
                        news=v.news
                        + tuple(
                            PublicNews(**e["news"]) for e in released if e["audience"] == "public"
                        ),
                    )
                    require(
                        digest(asdict(before)) == digest(asdict(manager.observation(entrant))),
                        "director directly changed actual exchange",
                    )
                    s = dict(sentiment.update(public))
                    b = execute_background_window(
                        manager,
                        RUN_ID,
                        roster,
                        actors,
                        dict(v.reference_ticks),
                        cfg.seed,
                        tick,
                        group_traders=16,
                        sentiments={sym: s[ind] for sym, ind in symbols.items()},
                        maker_policy="inventory-v1",
                    )
                    p.public_window = asdict(public)
                    p.held = False
                    p.count = 0
                    p.snapshot(manager, entrant)
                    d.complete(tick, d.revision, dict(v.reference_ticks))
                    initial = digest(p.state())
                if replay is None:
                    end = time.monotonic() + seconds
                    while time.monotonic() < end:
                        p.drain(manager, entrant)
                        time.sleep(0.01)
                else:
                    # Reconstruct ordered commands from the independently retained journal.
                    for row in events:
                        data = row["data"]
                        if row["kind"] == "accepted" and data["expected_tick"] == tick:
                            result = d.schedule({k: v for k, v in data.items() if k != "news"})
                            require(
                                result["event_id"] == data["event_id"]
                                and d.events[data["event_id"]] == data,
                                "replayed director event differs",
                            )
                        elif (
                            row["kind"] == "participant-action"
                            and data["body"]["expected_tick"] == tick
                        ):
                            _, result = p.execute(manager, entrant, data["body"])
                            require(
                                result == data["result"] and d.revision == data["post_revision"],
                                "replayed participant receipt differs",
                            )
                p.finish_boundary()
                trace.append(
                    {
                        "tick": tick,
                        "origin_state_sha256": initial,
                        "closed_state_sha256": digest(p.state()),
                        "background": asdict(b),
                        "held": p.held,
                        "actions": p.count,
                    }
                )
            with d.lock:
                d.closed = True
                d.append("closed", {"tick": d.tick, "revision": d.revision})
            head = manager._store.timeline_head_sequence(RUN_ID)
            fp = stream_state_fingerprint(manager.get_run(RUN_ID))
        seal_hybrid_hot(db, RUN_ID, through_sequence=head, codec="zstd-19")
        db_sha = hashlib.sha256(db.read_bytes()).hexdigest()
        with closing(_HybridReadStore(db)) as store:
            recovered = RunManager(store).get_run(RUN_ID)
            require(
                stream_state_fingerprint(recovered) == fp
                and recovered.current_tick == N
                and recovered.market_revision == d.revision,
                "read-only recovery differs",
            )
            actor = [
                {"tick": r["tick"], "event_type": r["event_type"], "payload": r["payload"]}
                for r in store.iter_timeline(RUN_ID, include_trades=True)
                if r["participant_id"] == ENTRANT
                and r["event_type"] in ("submit_order", "cancel_order")
            ]
        require(
            hashlib.sha256(db.read_bytes()).hexdigest() == db_sha, "read-only recovery mutated DB"
        )
        rows, chain = read_journal(d.path)
        require(chain == d.head, "journal head differs")
        if replay is not None:
            require(d.path.read_bytes() == replay.read_bytes(), "exact regenerated journal differs")
        proof = {
            "version": VERSION,
            "parent": PARENT,
            "source": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "research_only": True,
            "partial": True,
            "official_report": False,
            "platform": __import__("platform").system(),
            "tick": N,
            "seed": 42,
            "firms": 20,
            "backgrounds": 100,
            "fingerprint": fp,
            "journal_head": chain,
            "journal_rows": len(rows),
            "recovered_read_only": True,
            "database_bytes": db.stat().st_size,
            "database_sha256": db_sha,
            "trace": trace,
            "actor_actions": actor,
            "cash_minor": p.obs["account"]["cash_minor"],
            "final_positions": p.obs["account"]["positions"],
        }
        (root / "evidence.json").write_bytes(canonical(proof))
        return proof
    finally:
        server.shutdown()
        server.server_close()


def main():
    a = argparse.ArgumentParser()
    a.add_argument("output", type=Path)
    a.add_argument("--seconds", type=float, default=15)
    a.add_argument("--replay", type=Path)
    p = a.parse_args()
    if not 0 < p.seconds <= 120:
        a.error("seconds must be in (0,120]")
    result = run(p.output, p.seconds, p.replay)
    print(
        json.dumps(
            {
                k: v
                for k, v in result.items()
                if k not in ("trace", "actor_actions", "final_positions")
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
