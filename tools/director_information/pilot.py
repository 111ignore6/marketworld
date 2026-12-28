"""Research-only live information director. Partial actual V14 market, never scored."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from contextlib import closing
from dataclasses import asdict, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market import build_roster, execute_background_window
from marketworld.scenarios.economic_trial import ENTRANT, RUN_ID, _init_manifest, _specs
from marketworld.scenarios.economic_world import (
    INDUSTRIES,
    PublicNews,
    PublicSentiment,
    WorldConfig,
    generate_world,
)
from marketworld.scenarios.public_catalog import PublicCompany, PublicInformationCatalog
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.v10_init import initialize_v10

VERSION = "director-information-pilot-v1"
N = 8
MAX_BODY = 4096
MAX_CONNECTIONS = 8
SOCKET_TIMEOUT_SECONDS = 2.0
CONNECTION_DEADLINE_SECONDS = 6.0
PREFIX = "director-"
AUDIENCES = ("public", "entrant:" + ENTRANT)
BASE = "f516b1805401a6e2ae4f43676f887b4afdbdd415"
MODES = ("baseline", "private-hold", "private-trade", "public", "interactive")


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


class Director:
    """A single synchronized market owner; operator edits only its future information queue."""

    def __init__(self, path: Path, symbols: dict[str, str]) -> None:
        self.lock = threading.RLock()
        self.path = path
        self.symbols = symbols
        self.tick = 0
        self.revision = 0
        self.references: dict[str, int] = {}
        self.events: dict[str, dict[str, Any]] = {}
        self.delivered: list[dict[str, Any]] = []
        self.corrected: set[str] = set()
        self.boundary = False
        self.head = "0" * 64
        self.steps = 0
        self.closed = False
        self.operator = secrets.token_urlsafe(32)
        self.entrant = secrets.token_urlsafe(32)

    def append(self, kind: str, data: dict[str, Any]) -> None:
        envelope = {"seq": self.steps + 1, "prev": self.head, "kind": kind, "data": data}
        head = digest(envelope)
        with self.path.open("ab") as f:
            f.write(canonical({**envelope, "sha256": head}) + b"\n")
            f.flush()
            os.fsync(f.fileno())
        self.steps += 1
        self.head = head

    def state(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "revision": self.revision,
            "accepting": self.boundary and not self.closed,
        }

    def schedule(self, body: Any) -> dict[str, Any]:
        require(type(body) is dict, "object required")
        keys = {
            "event_id",
            "kind",
            "audience",
            "industry",
            "release_tick",
            "expected_tick",
            "expected_revision",
        }
        bid = body.get("event_id")
        require(
            isinstance(bid, str) and re.fullmatch(r"director-[a-z0-9-]{1,40}", bid) is not None,
            "invalid event id",
        )
        require(bid not in self.events, "immutable event id already exists")
        require(self.boundary and not self.closed and self.tick > 0, "not an open boundary")
        require(
            type(body.get("expected_tick")) is int
            and type(body.get("expected_revision")) is int
            and body["expected_tick"] == self.tick
            and body["expected_revision"] == self.revision,
            "stale market boundary",
        )
        release = body.get("release_tick")
        require(type(release) is int and self.tick < release <= N, "not a future release")
        require(
            sum(e["release_tick"] == release for e in self.events.values()) < 8,
            "release capacity exceeded",
        )
        require(
            body.get("audience") in AUDIENCES and body.get("industry") in INDUSTRIES,
            "unknown recipient or industry",
        )
        kind = body.get("kind")
        if kind == "truth":
            require(set(body) == keys | {"symbol"}, "wrong truth fields")
            symbol = body["symbol"]
            require(
                isinstance(symbol, str)
                and self.symbols.get(symbol) == body["industry"]
                and symbol in self.references,
                "not a released reference",
            )
            news = PublicNews(
                bid,
                f"Observed reference {symbol}: {self.references[symbol]} ticks "
                f"at market tick {self.tick} (not a traded price).",
                False,
                body["industry"],
                0,
            )
        elif kind == "rumor":
            require(set(body) == keys | {"headline", "signal_bps"}, "wrong rumor fields")
            require(
                isinstance(body["headline"], str)
                and 0 < len(body["headline"]) <= 256
                and type(body["signal_bps"]) is int
                and 0 < abs(body["signal_bps"]) <= 10000,
                "invalid rumor",
            )
            news = PublicNews(bid, body["headline"], True, body["industry"], body["signal_bps"])
        elif kind == "correction":
            require(
                set(body) == keys | {"corrects_event_id"},
                "correction accepts corrects_event_id only; headline generated automatically",
            )
            key = body["corrects_event_id"]
            require(isinstance(key, str), "wrong correction id")
            target = self.events.get(key)
            require(
                target is not None
                and target["kind"] == "rumor"
                and key in {e["event_id"] for e in self.delivered}
                and key not in self.corrected
                and target["audience"] == body["audience"]
                and target["industry"] == body["industry"],
                "invalid correction target",
            )
            news = PublicNews(
                bid, f"Retract unverified claim {key}.", False, body["industry"], 0, key
            )
        else:
            raise ValueError("unknown event kind")
        event = {**body, "news": asdict(news)}
        self.append("accepted", event)
        self.events[bid] = event
        if kind == "correction":
            self.corrected.add(body["corrects_event_id"])
        return {"event_id": bid, "status": "scheduled", "release_tick": release}

    def release(self, tick: int) -> list[dict[str, Any]]:
        self.boundary = False
        require(tick == self.tick + 1, "nonsequential tick")
        released = [e for e in self.events.values() if e["release_tick"] == tick]
        for event in released:
            self.append("released", {"event_id": event["event_id"], "tick": tick})
            # Recipient view never includes operator origin, queue or other recipients.
            self.delivered.append(event)
        return released

    def projection(self, *, private: bool = False) -> dict[str, Any]:
        allowed = AUDIENCES if private else ("public",)
        return {
            "tick": self.tick,
            "revision": self.revision,
            "news": [
                {"release_tick": e["release_tick"], **e["news"]}
                for e in self.delivered
                if e["audience"] in allowed
            ],
        }

    def complete(self, tick: int, revision: int, references: dict[str, int]) -> None:
        self.append(
            "boundary",
            {"tick": tick, "revision": revision, "references_sha256": digest(references)},
        )
        self.references = references
        self.tick, self.revision = tick, revision
        self.boundary = True


class BoundedDirectorServer(ThreadingHTTPServer):
    """Research-only loopback transport with a hard cap before header parsing."""

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler]):
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self._active_lock = threading.Lock()
        self._active: dict[socket.socket, float] = {}
        super().__init__(address, handler)

    def get_request(self) -> tuple[socket.socket, Any]:
        request, address = super().get_request()
        request.settimeout(SOCKET_TIMEOUT_SECONDS)
        return request, address

    def process_request(self, request: socket.socket, client_address: Any) -> None:
        # No thread creation and no attempt to parse a potentially incomplete
        # request when the global cap is already reached.
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        with self._active_lock:
            self._active[request] = time.monotonic() + CONNECTION_DEADLINE_SECONDS
        try:
            super().process_request(request, client_address)
        except BaseException:
            with self._active_lock:
                self._active.pop(request, None)
            self._slots.release()
            raise

    def process_request_thread(self, request: socket.socket, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._active_lock:
                self._active.pop(request, None)
            self._slots.release()

    def handle_error(self, request: socket.socket, client_address: Any) -> None:
        # Closing a peer at the deadline may race its response write.
        # Suppress only expected transport disconnects, not application bugs.
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, TimeoutError)):
            return
        super().handle_error(request, client_address)

    def service_actions(self) -> None:
        # BaseServer runs this at every accept/poll cycle. Inactivity timeout
        # alone does not limit a peer sending a partial header a byte at a time.
        now = time.monotonic()
        with self._active_lock:
            for request, deadline in self._active.items():
                if now >= deadline:
                    try:
                        request.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass


def host(d: Director, participant: Any = None) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            pass

        def response(self, status: int, result: Any) -> None:
            b = canonical(result)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def auth(self, token: str) -> bool:
            values = self.headers.get_all("Authorization", [])
            return (
                len(values) == 1
                and values[0].isascii()
                and hmac.compare_digest(values[0], "Bearer " + token)
            )

        def do_GET(self) -> None:
            with d.lock:
                if self.path == "/participant/state" and participant is not None:
                    if not self.auth(d.entrant):
                        self.response(403, {"error": "forbidden"})
                        return
                    self.response(200, participant.state())
                elif self.path == "/public":
                    self.response(
                        200,
                        participant.public_state() if participant is not None else d.projection(),
                    )
                elif self.path == "/entrant":
                    if not self.auth(d.entrant):
                        self.response(403, {"error": "forbidden"})
                        return
                    self.response(200, d.projection(private=True))
                elif self.path == "/operator/state":
                    if not self.auth(d.operator):
                        self.response(403, {"error": "forbidden"})
                        return
                    state = d.state()
                    if participant is not None:
                        state.update(participant.timing())
                        state["accepting"] = participant.boundary_open()
                    self.response(200, state)
                else:
                    self.response(404, {"error": "not found"})

        def do_POST(self) -> None:
            participant_action = self.path == "/participant/actions" and participant is not None
            if self.path != "/operator/events" and not participant_action:
                self.response(404, {"error": "not found"})
                return
            if not self.auth(d.entrant if participant_action else d.operator):
                self.response(403, {"error": "forbidden"})
                return
            try:
                lengths = self.headers.get_all("Content-Length", [])
                require(
                    len(lengths) == 1 and not self.headers.get("Transfer-Encoding"),
                    "ambiguous body framing",
                )
                n = int(lengths[0])
                require(0 < n <= MAX_BODY, "body size")
                self.connection.settimeout(SOCKET_TIMEOUT_SECONDS)
                raw = self.rfile.read(n)

                def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
                    out = {}
                    for key, value in items:
                        require(key not in out, "duplicate JSON key")
                        out[key] = value
                    return out

                body = json.loads(raw, object_pairs_hook=pairs)
                if participant_action:
                    status, result = participant.request(body)
                    self.response(status, result)
                else:
                    with d.lock:
                        if participant is not None:
                            require(
                                participant.boundary_open(), "operator decision deadline passed"
                            )
                        result = d.schedule(body)
                    self.response(201, result)
            except ValueError as exc:
                reason = "malformed JSON" if isinstance(exc, json.JSONDecodeError) else str(exc)
                self.response(
                    409,
                    {"error": reason if participant is not None else "invalid event or boundary"},
                )
            except (TypeError, KeyError, TimeoutError, UnicodeError):
                self.response(
                    409,
                    {
                        "error": "malformed event"
                        if participant is not None
                        else "invalid event or boundary"
                    },
                )

    server = BoundedDirectorServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def request(url: str, path: str, *, token: str = "", body: Any = None) -> tuple[int, Any]:
    req = Request(
        url + path,
        data=None if body is None else canonical(body),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    try:
        with urlopen(req, timeout=3) as resp:
            return resp.status, json.load(resp)
    except HTTPError as resp:
        return resp.code, json.load(resp)


def event(d: Director, name: str, kind: str, tick: int, audience: str, **extras: Any) -> dict:
    return {
        "event_id": PREFIX + name,
        "kind": kind,
        "audience": audience,
        "industry": "materials",
        "release_tick": tick,
        "expected_tick": d.tick,
        "expected_revision": d.revision,
        **extras,
    }


def operator_test(d: Director, url: str, mode: str, tick: int, truth_symbol: str) -> list:
    assert request(url, "/operator/state", token=d.operator) == (200, d.state())
    results = []
    audience = "public" if mode == "public" else AUDIENCES[1]

    def post(body: dict, code: int, label: str, token: str | None = None) -> None:
        actual, response = request(
            url, "/operator/events", token=d.operator if token is None else token, body=body
        )
        require(actual == code, f"{label}: {actual} != {code}")
        results.append({"label": label, "status": actual, "response": response})

    if tick == 1 and mode != "baseline":
        rumor = event(
            d,
            "rumor",
            "rumor",
            3,
            audience,
            headline=(
                "Unconfirmed distributor report: materials inventories tightening; "
                "supply interruption possible."
            ),
            signal_bps=5000,
        )
        post(rumor, 403, "entrant cannot direct", d.entrant)
        post({**rumor, "expected_revision": d.revision - 1}, 409, "stale revision")
        post({**rumor, "expected_tick": 0}, 409, "stale tick")
        post({**rumor, "release_tick": tick}, 409, "late release")
        post({**rumor, "audience": "background:all"}, 409, "unsupported recipient")
        post({**rumor, "price_ticks": 1}, 409, "direct price field")
        post(rumor, 201, "rumor")
        post(rumor, 409, "duplicate")
        post(event(d, "truth", "truth", 2, audience, symbol=truth_symbol), 201, "truth")
        post(
            event(d, "early", "correction", 4, audience, corrects_event_id=PREFIX + "rumor"),
            409,
            "premature correction",
        )
    if tick == 4 and mode != "baseline":
        correction = event(
            d, "correction", "correction", 5, audience, corrects_event_id=PREFIX + "rumor"
        )
        post(
            {**correction, "audience": AUDIENCES[1] if audience == "public" else "public"},
            409,
            "different recipient correction",
        )
        post(correction, 201, "correction")
        post({**correction, "event_id": PREFIX + "duplicate-correction"}, 409, "second correction")
    return results


def read_journal(path: Path) -> tuple[list[dict], str]:
    head = "0" * 64
    rows = []
    for n, line in enumerate(path.read_bytes().splitlines(), 1):
        row = json.loads(line)
        check = row.pop("sha256")
        require(row["seq"] == n and row["prev"] == head and digest(row) == check, "journal broken")
        rows.append(row)
        head = check
    return rows, head


def run(root: Path, mode: str, *, replay: Path | None = None, seconds: float = 0) -> dict:
    root.mkdir()
    cfg = WorldConfig(42, "normal", firms=20, background_traders=100, windows_per_day=24)
    world = generate_world(cfg)
    manifest = _init_manifest(world, liquidity_profile="notional-v1")
    db = root / "partial.sqlite3"
    init = initialize_v10(db, manifest, engine="v14-lab", codec="zstd-19")
    symbols = {f.symbol: f.industry for f in world.firms}
    roster = build_roster(
        _specs(world),
        cfg.background_traders,
        cfg.seed,
        liquidity_profile="notional-v1",
        listed_shares={f.symbol: f.shares for f in world.firms},
    )
    cat = PublicInformationCatalog(
        [PublicCompany(f.symbol, f.industry, f.shares) for f in world.firms], windows_per_day=24
    )
    for view in world.history:
        cat.release(view)
    sentiment = PublicSentiment(24)
    d = Director(root / "private-director.jsonl", symbols)
    server = host(d)
    url = f"http://127.0.0.1:{server.server_port}"
    trace, tests = [], []
    bought = None
    truth_symbol = next(s for s, i in symbols.items() if i == "materials")
    accepted = (
        []
        if replay is None
        else [row["data"] for row in read_journal(replay)[0] if row["kind"] == "accepted"]
    )
    if mode == "interactive":
        print(
            json.dumps({"url": url, "operator_token": d.operator, "entrant_token": d.entrant}),
            flush=True,
        )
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
                    before_release = manager.observation(entrant)
                    released = d.release(tick)
                    original = world.trading[tick - 1]
                    public = replace(
                        original,
                        news=original.news
                        + tuple(
                            PublicNews(**e["news"]) for e in released if e["audience"] == "public"
                        ),
                    )
                    after_release = manager.observation(entrant)
                    require(
                        digest(asdict(before_release)) == digest(asdict(after_release)),
                        "information release directly changed actual exchange",
                    )
                    s = dict(sentiment.update(public))
                    b = execute_background_window(
                        manager,
                        RUN_ID,
                        roster,
                        actors,
                        dict(public.reference_ticks),
                        cfg.seed,
                        tick,
                        group_traders=16,
                        sentiments={sym: s[ind] for sym, ind in symbols.items()},
                        maker_policy="inventory-v1",
                    )
                    after_background = manager.observation(entrant)
                    catalog_head = cat.release(
                        public, market_quotes=after_background.instruments, market_tick=tick
                    )
                    trade = None
                    visible = [
                        n for n in d.projection(private=True)["news"] if n["release_tick"] == tick
                    ]
                    # Fixed transparent research policy sees only recipient projection,
                    # actual current book and own shares; no hidden event or truth object.
                    for news in visible if mode == "private-trade" else []:
                        if news["unverified"] and news["signal_bps"] > 0:
                            quote = next(
                                q
                                for q in after_background.instruments
                                if symbols[q.instrument_id] == news["industry"]
                                and q.best_ask is not None
                            )
                            side, price = Side.BUY, quote.best_ask[0]
                            bought = quote.instrument_id
                        elif news["corrects_event_id"] is not None and bought is not None:
                            quote = next(
                                q
                                for q in after_background.instruments
                                if q.instrument_id == bought and q.best_bid is not None
                            )
                            side, price = Side.SELL, quote.best_bid[0]
                        else:
                            continue
                        rr = manager.submit_order(
                            entrant,
                            f"director-fixture-{tick}",
                            f"entrant:fixture-{tick}",
                            quote.instrument_id,
                            side,
                            price,
                            10,
                            expected_revision=after_background.market_revision,
                        )
                        trade = {
                            "accepted": rr.accepted,
                            "side": str(side),
                            "symbol": quote.instrument_id,
                            "limit_ticks": price,
                            "trades": [asdict(t) for t in rr.trades],
                        }
                        require(
                            rr.accepted and sum(t.quantity for t in rr.trades) == 10,
                            "fixture trade did not fill",
                        )
                    obs = manager.observation(entrant)
                    d.complete(tick, obs.market_revision, dict(original.reference_ticks))
                    trace.append(
                        {
                            "tick": tick,
                            "before_release": digest(asdict(before_release)),
                            "after_release": digest(asdict(after_release)),
                            "after_background": digest(asdict(after_background)),
                            "after_actions": digest(asdict(obs)),
                            "revision": obs.market_revision,
                            "market": digest([asdict(q) for q in obs.instruments]),
                            "public_original": digest(asdict(original)),
                            "public_actual": digest(asdict(public)),
                            "catalog_news": cat.query(kind="news", through=catalog_head)["records"],
                            "sentiment": s,
                            "background": asdict(b),
                            "trade": trade,
                            "cash_minor": obs.account.cash_minor,
                            "positions": [asdict(x) for x in obs.account.positions],
                        }
                    )
                # Actual HTTP client requests after completed tick: no concurrent manager reads.
                require(
                    request(url, "/entrant", token=d.operator)[0] == 403,
                    "operator credential accessed private view",
                )
                pub = request(url, "/public")[1]
                own = request(url, "/entrant", token=d.entrant)[1]
                trace[-1].update(public_http=pub, entrant_http=own)
                if replay is not None:
                    for e in accepted:
                        if e["expected_tick"] == tick:
                            body = {k: v for k, v in e.items() if k != "news"}
                            status, _ = request(
                                url, "/operator/events", token=d.operator, body=body
                            )
                            require(
                                status == 201 and d.events[e["event_id"]] == e,
                                "replayed acceptance differs",
                            )
                elif mode != "interactive":
                    tests.extend(operator_test(d, url, mode, tick, truth_symbol))
                if seconds:
                    time.sleep(seconds)
            with d.lock:
                d.closed = True
                d.boundary = False
                d.append("closed", {"tick": d.tick, "revision": d.revision})
            head = manager._store.timeline_head_sequence(RUN_ID)
            fingerprint = stream_state_fingerprint(manager.get_run(RUN_ID))
        seal_hybrid_hot(db, RUN_ID, through_sequence=head, codec="zstd-19")
        db_sha = hashlib.sha256(db.read_bytes()).hexdigest()
        with closing(_HybridReadStore(db)) as store:
            recovered = RunManager(store).get_run(RUN_ID)
            require(stream_state_fingerprint(recovered) == fingerprint, "replay mismatch")
            rows = list(store.iter_timeline(RUN_ID, include_trades=True))
            entrant_actions = [
                r["tick"]
                for r in rows
                if r["participant_id"] == ENTRANT
                and r["event_type"] in ("submit_order", "cancel_order")
            ]
            require(
                recovered.current_tick == N and recovered.market_revision == d.revision,
                "recovered market boundary mismatch",
            )
        require(
            hashlib.sha256(db.read_bytes()).hexdigest() == db_sha, "read-only recovery mutated DB"
        )
        rows, journal_head = read_journal(d.path)
        require(journal_head == d.head, "final journal head mismatch")
        proof = {
            "version": VERSION,
            "base": BASE,
            "mode": mode,
            "partial": True,
            "research_only": True,
            "official_report": False,
            "trace": trace,
            "tests": tests,
            "journal_head": journal_head,
            "journal_rows": len(rows),
            "db_sha256": db_sha,
            "db_bytes": db.stat().st_size,
            "fingerprint": fingerprint,
            "timeline_rows": head,
            "entrant_actions": entrant_actions,
            "recovered_read_only": True,
            "seed": 42,
            "firms": 20,
            "backgrounds": 100,
            "platform": __import__("platform").system(),
            "source": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        }
        (root / "evidence.json").write_bytes(canonical(proof))
        return proof
    finally:
        server.shutdown()
        server.server_close()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    p.add_argument("--mode", choices=MODES, default="interactive")
    p.add_argument("--seconds", type=float, default=5)
    p.add_argument("--replay", type=Path)
    args = p.parse_args()
    result = run(args.output, args.mode, replay=args.replay, seconds=args.seconds)
    print(json.dumps({k: v for k, v in result.items() if k not in ("trace", "tests")}, indent=2))


if __name__ == "__main__":
    main()
