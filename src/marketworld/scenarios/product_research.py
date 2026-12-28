"""Versioned research-only standard market agent/operator HTTP integration.

No entrant process launched by this service. Local trusted simulator and
unranked benchmark rehearsal are distinct; never an official competition.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from secrets import compare_digest, token_urlsafe
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from uvicorn.protocols.http.h11_impl import H11Protocol

from marketworld.scenarios.economic_world import INDUSTRIES, EconomicWorld, PublicNews, PublicWindow
from marketworld.scenarios.exam_launch import host_source_files, select_solver, validate_launch
from marketworld.scenarios.exam_stimulus import ExamStimulusPlan, load_exam_plan
from marketworld.scenarios.http_decider import HTTPDecisionBridge, _unique_object
from marketworld.scenarios.live_physical_operator import (
    LiveOperatorChannel,
    publish,
    signed_response,
)
from marketworld.scenarios.network_world import NetworkWorld
from marketworld.scenarios.physical_shock_contract import PhysicalShock
from marketworld.scenarios.process_decider import MAX_REPLY_BYTES

VERSION = "marketworld-product-http-scripted-exam-research-v3"
Mode = Literal["simulator", "benchmark-rehearsal", "scripted-exam-demo"]
PREFIX = "director-"
AUDIENCES = ("public", "entrant:entrant")


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value: Any) -> str:
    return sha256(canonical(value)).hexdigest()


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def compile_event(
    body: dict[str, Any],
    *,
    round_number: int,
    tick: int,
    revision: int,
    public: PublicWindow,
    companies: dict[str, str],
    accepted: dict[str, dict[str, Any]],
    released: set[str],
    corrected: set[str],
) -> dict[str, Any]:
    common = {
        "event_id",
        "kind",
        "audience",
        "industry",
        "release_round",
        "expected_round",
        "expected_tick",
        "expected_revision",
    }
    id_ = body.get("event_id")
    require(
        isinstance(id_, str)
        and re.fullmatch(r"director-[a-z0-9-]{1,40}", id_) is not None
        and id_ not in accepted,
        "invalid or reused event id",
    )
    assert isinstance(id_, str)
    require(len(accepted) < 64, "event capacity")
    for key, value in (
        ("expected_round", round_number),
        ("expected_tick", tick),
        ("expected_revision", revision),
    ):
        require(type(body.get(key)) is int and body[key] == value, "stale boundary")
    release = body.get("release_round")
    require(
        type(release) is int and round_number < release <= 180, "release must be a future round"
    )
    require(sum(e["release_round"] == release for e in accepted.values()) < 8, "release capacity")
    require(
        body.get("audience") in AUDIENCES and body.get("industry") in INDUSTRIES,
        "invalid recipient or industry",
    )
    kind = body.get("kind")
    industry = body["industry"]
    if kind == "truth":
        require(set(body) == common | {"symbol"}, "truth requires one released reference symbol")
        symbol = body["symbol"]
        refs = dict(public.reference_ticks)
        require(
            isinstance(symbol, str) and companies.get(symbol) == industry and symbol in refs,
            "unknown released reference",
        )
        news = PublicNews(
            id_,
            f"Observed reference {symbol}: {refs[symbol]} ticks at round "
            f"{round_number} (not a traded price).",
            False,
            industry,
            0,
        )
    elif kind == "rumor":
        require(set(body) == common | {"headline", "signal_bps"}, "wrong rumor fields")
        require(
            isinstance(body["headline"], str)
            and 0 < len(body["headline"]) <= 256
            and type(body["signal_bps"]) is int
            and 0 < abs(body["signal_bps"]) <= 10000,
            "invalid unverified rumor",
        )
        news = PublicNews(id_, body["headline"], True, industry, body["signal_bps"])
    elif kind == "correction":
        require(
            set(body) == common | {"corrects_event_id"},
            "correction requires corrects_event_id, headline generated automatically",
        )
        target = body["corrects_event_id"]
        require(
            isinstance(target, str)
            and target in released
            and target not in corrected
            and accepted[target]["kind"] == "rumor"
            and accepted[target]["industry"] == industry
            and accepted[target]["audience"] == body["audience"],
            "invalid correction target",
        )
        news = PublicNews(id_, f"Retract unverified claim {target}.", False, industry, 0, target)
    else:
        raise ValueError("unknown event kind")
    return {**body, "news": asdict(news)}


async def bounded_object(request: Request, cap: int) -> dict[str, Any]:
    buf = bytearray()
    try:
        async with asyncio.timeout(2):
            async for chunk in request.stream():
                if len(buf) + len(chunk) > cap:
                    raise HTTPException(413, "body byte budget")
                buf.extend(chunk)
        result = json.loads(buf.decode("utf-8"), object_pairs_hook=_unique_object)
        if type(result) is not dict:
            raise ValueError
        canonical(result)
        return result
    except (ValueError, UnicodeError, TypeError, RecursionError):
        raise HTTPException(400, "invalid JSON object") from None
    except TimeoutError:
        raise HTTPException(408, "request body deadline") from None


class BoundedH11(H11Protocol):
    """Bound accepted local sockets even before ASGI header parsing completes.

    Deliberately scoped to the opt-in loopback research host.
    """

    MAX_CONNECTIONS = 24
    IDLE_HEADER_SECONDS = 2.0
    TOTAL_HEADER_SECONDS = 6.0

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        if not isinstance(transport, asyncio.Transport):
            raise TypeError("HTTP transport required")
        self._header_total: asyncio.TimerHandle | None = None
        self._header_idle: asyncio.TimerHandle | None = None
        super().connection_made(transport)
        if len(self.connections) > self.MAX_CONNECTIONS:
            transport.close()
            return
        self._arm_headers()

    def _cancel_headers(self) -> None:
        for timer in (self._header_total, self._header_idle):
            if timer is not None:
                timer.cancel()
        self._header_total = self._header_idle = None

    def _arm_headers(self) -> None:
        self._cancel_headers()
        self._header_total = self.loop.call_later(
            self.TOTAL_HEADER_SECONDS,
            self.transport.close,
        )
        self._header_idle = self.loop.call_later(
            self.IDLE_HEADER_SECONDS,
            self.transport.close,
        )

    def data_received(self, data: bytes) -> None:
        if self._header_total is not None:
            if self._header_idle is not None:
                self._header_idle.cancel()
            self._header_idle = self.loop.call_later(
                self.IDLE_HEADER_SECONDS,
                self.transport.close,
            )
        super().data_received(data)

    def handle_events(self) -> None:
        before = self.cycle
        super().handle_events()
        if self.cycle is not before:
            self._cancel_headers()

    def on_response_complete(self) -> None:
        before = self.cycle
        super().on_response_complete()
        if not self.transport.is_closing() and self.cycle is before:
            self._arm_headers()

    def connection_lost(self, exc: Exception | None) -> None:
        self._cancel_headers()
        super().connection_lost(exc)


class ProductBridge(HTTPDecisionBridge):
    """Research adapter: authenticated scopes; standard engine retains market authority."""

    def __init__(
        self,
        root: Path,
        mode: Mode,
        timeout_seconds: float = 30,
        channel: LiveOperatorChannel | None = None,
        exam_plan: ExamStimulusPlan | None = None,
        solver_identity: dict[str, str] | None = None,
        launch_edition: dict[str, Any] | None = None,
        publications: Mapping[str, tuple[Path, str]] | None = None,
    ):
        require(
            mode in ("simulator", "benchmark-rehearsal", "scripted-exam-demo"),
            "invalid session mode",
        )
        require(
            (mode == "scripted-exam-demo") == (exam_plan is not None),
            "scripted exam requires exact approved plan",
        )
        require(
            (exam_plan is None) == (solver_identity is None),
            "scripted exam requires operator-supplied solver identity",
        )
        require(
            (exam_plan is None) == (launch_edition is None),
            "scripted exam requires separately approved exact host launch edition",
        )
        self.exam_plan = exam_plan
        self.launch_edition = launch_edition
        self.launch_edition_sha256 = (
            sha256(canonical(launch_edition) + b"\n").hexdigest()
            if launch_edition is not None
            else None
        )
        self.solver_identity = solver_identity
        self.publications = dict(publications or {})
        require(
            exam_plan is None or not self.publications,
            "scripted exam excludes arbitrary live board publication; serve after exam",
        )
        if exam_plan is not None:
            require(
                (exam_plan.physical_command is not None) == (channel is not None)
                and timeout_seconds == 30,
                "physical channel or decision budget differs from plan",
            )
            assert solver_identity is not None and launch_edition is not None
            assert self.launch_edition_sha256 is not None
            require(
                validate_launch(
                    canonical(launch_edition) + b"\n", self.launch_edition_sha256, exam_plan
                )
                == launch_edition,
                "launch edition invalid",
            )
            require(
                select_solver(launch_edition, solver_identity["solver_id"]) == solver_identity,
                "solver differs from exact predeclared edition",
            )
            require(
                set(solver_identity) == {"solver_id", "artifact_sha256", "invocation_sha256"}
                and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", solver_identity["solver_id"]) is not None
                and all(
                    re.fullmatch(r"[a-f0-9]{64}", solver_identity[k]) is not None
                    for k in ("artifact_sha256", "invocation_sha256")
                ),
                "invalid operator-attested solver identity",
            )
        require(
            channel is None or mode != "benchmark-rehearsal",
            "physical intervention forbidden in rehearsal",
        )
        self.root = root.resolve()
        self.mode = mode
        self.operator_token = token_urlsafe(32)
        self.channel = channel
        self.company_profiles: list[dict[str, Any]] = []
        self.accepted: dict[str, dict[str, Any]] = (
            {e["event_id"]: e for e in exam_plan.compiled_events()} if exam_plan is not None else {}
        )
        self.exam_invocation: dict[str, Any] | None = None
        self.released: set[str] = set()
        self.corrected: set[str] = set()
        self.private_news: list[dict[str, Any]] = []
        self.journal_head = "0" * 64
        self.journal_count = 0
        self.public: PublicWindow | None = None
        self.logical_tick = 0
        self.formal_round = 0
        self.terminal_view: dict[str, Any] | None = None
        self.published_state: dict[str, Any] | None = None
        self.physical_submitted = False
        super().__init__(timeout_seconds)
        # Bounded service threads/connections; local loopback only, not internet-facing.
        self._server.config.limit_concurrency = 32
        self._server.config.timeout_keep_alive = 2
        # Protocol is verified on standard asyncio transports. Optional uvloop
        # must not be selected implicitly by uvicorn[standard] on Linux.
        self._server.config.loop = "asyncio"
        self._server.config.http = BoundedH11
        self._server.config.ws = "none"
        self._server.config.h11_max_incomplete_event_size = 16384

    def append(self, kind: str, data: dict[str, Any]) -> None:
        row = {"seq": self.journal_count + 1, "prev": self.journal_head, "kind": kind, "data": data}
        next_head = digest(row)
        with (self.root / "private-product-journal.jsonl").open("ab") as out:
            out.write(canonical({**row, "sha256": next_head}) + b"\n")
            out.flush()
            os.fsync(out.fileno())
        self.journal_count += 1
        self.journal_head = next_head

    def initialize_exam(self) -> None:
        if self.exam_plan is None:
            return
        source_files = host_source_files()
        assert self.launch_edition is not None and self.launch_edition_sha256 is not None
        invocation = {
            "plan_sha256": self.exam_plan.commitment,
            "launch_edition_sha256": self.launch_edition_sha256,
            "solver": self.solver_identity,
            "source_file_sha256": source_files,
            "host_source_sha256": digest(source_files),
            "operator_attested_identity_only": True,
            "formal_admission": "blocked",
        }
        with (self.root / "private-exam-manifest.json").open("xb") as out:
            out.write(self.exam_plan.canonical_bytes())
            out.flush()
            os.fsync(out.fileno())
        with (self.root / "private-exam-launch-edition.json").open("xb") as out:
            out.write(canonical(self.launch_edition) + b"\n")
            out.flush()
            os.fsync(out.fileno())
        with (self.root / "private-exam-invocation.json").open("xb") as out:
            out.write(canonical(invocation) + b"\n")
            out.flush()
            os.fsync(out.fileno())
        self.exam_invocation = invocation
        self.append(
            "scripted-plan",
            {
                "plan_sha256": self.exam_plan.commitment,
                "launch_edition_sha256": self.launch_edition_sha256,
                "host_source_sha256": invocation["host_source_sha256"],
            },
        )

    def release(self, public: PublicWindow, number: int, tick: int) -> PublicWindow:
        """Owner thread, before public sentiment and background matching."""
        with self._lock:
            require(self.formal_round + 1 == number, "nonsequential product window")
            self.formal_round = number
            self.logical_tick = tick
            due = [e for e in self.accepted.values() if e["release_round"] == number]
            for e in due:
                self.append("release", {"event_id": e["event_id"], "round": number})
                self.released.add(e["event_id"])
                if e["audience"] != "public":
                    self.private_news.append({"release_round": number, **e["news"]})
            self.public = replace(
                public,
                news=public.news
                + tuple(PublicNews(**e["news"]) for e in due if e["audience"] == "public"),
            )
            return self.public

    def enrich(self, request: dict[str, Any]) -> None:
        """Owner thread: only the one authenticated entrant's own projection."""
        if "public_company_profiles" in request:
            self.company_profiles = request["public_company_profiles"]
        request["public_company_profiles"] = self.company_profiles
        request["private_news"] = list(self.private_news)
        request["product_protocol"] = VERSION
        request["mode"] = self.mode
        if self.exam_plan is not None:
            request["exam_commitment"] = {
                **self.exam_plan.public_commitment(),
                "launch_edition_sha256": self.launch_edition_sha256,
            }
        request["quote_semantics"] = (
            "best_bid/ask = [price_ticks, first FIFO order remaining quantity]"
        )

    def decide_with_timeout(self, request: dict[str, Any], timeout_seconds: float) -> str:
        with self._lock:
            require(
                self.public is not None and request["round"] == self.formal_round,
                "product observation boundary differs",
            )
            self.append(
                "boundary",
                {
                    "round": request["round"],
                    "tick": request["tick"],
                    "revision": request["observation"]["market_revision"],
                    "public_sha256": digest(request["world"]),
                    "private_news_sha256": digest(request["private_news"]),
                    **(
                        {"private_fact_sha256": digest(request["private_physical_fact"])}
                        if "private_physical_fact" in request
                        else {}
                    ),
                },
            )
            # Cached only already-published participant view; no private operator journal.
            self.published_state = {
                k: request[k]
                for k in (
                    "round",
                    "tick",
                    "observation",
                    "world",
                    "public_company_profiles",
                    "private_news",
                    "own_orders",
                    "execution_updates",
                    "previous_receipts",
                    "trading_rules",
                    "mode",
                )
            }
        reply = super().decide_with_timeout(request, timeout_seconds)
        with self._lock:
            self.append("decision", {"round": request["round"], "decision": json.loads(reply)})
        return reply

    def _active(self) -> bool:
        return (
            self._pending is not None and self._reply is None and time.monotonic() < self._deadline
        )

    def _status(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "round": self._round,
            "logical_tick": self.logical_tick,
            "observed_revision": self._revision,
            "remaining_ms": max(0, int((self._deadline - time.monotonic()) * 1000))
            if self._active()
            else 0,
            "phase": "closed"
            if self._closed
            else "terminal"
            if self._completed_rounds is not None
            else "decision-open"
            if self._active()
            else "waiting",
            "total_decisions": 180,
            "rank_eligible": False,
        }

    def _app(self) -> FastAPI:
        from marketworld.scenarios.economic_trial import EconomicDecision

        app = super()._app()
        # Existing executable terminal/static pages are retained. Replace only the
        # bridge's decision admission route for typed pre-ACK validation in this version.
        app.router.routes = [
            r for r in app.router.routes if getattr(r, "path", None) != "/decision"
        ]

        def auth(request: Request, token: str) -> None:
            for name in ("authorization", "content-length", "transfer-encoding"):
                if len(request.headers.getlist(name)) > 1:
                    raise HTTPException(400, "ambiguous request framing or credential")
            if request.headers.get("content-length") and request.headers.get("transfer-encoding"):
                raise HTTPException(400, "ambiguous request framing")
            header = request.headers.get("Authorization", "")
            if (
                not header.isascii()
                or len(header) > 136
                or not compare_digest(header, "Bearer " + token)
            ):
                raise HTTPException(401, "scope credential required")

        @app.middleware("http")
        async def reject_ambiguous(
            request: Request, call_next: Callable[[Request], Awaitable[Response]]
        ) -> Response:
            if any(
                len(request.headers.getlist(name)) > 1
                for name in ("authorization", "content-length", "transfer-encoding")
            ) or (
                request.headers.get("content-length") and request.headers.get("transfer-encoding")
            ):
                return JSONResponse({"detail": "ambiguous HTTP framing"}, status_code=400)
            if request.method == "POST" and request.url.path in ("/ready", "/terminal-ack"):
                # Both lifecycle endpoints intentionally accept an empty request
                # body. Reject declared bytes/chunking before any state mutation.
                length = request.headers.get("content-length", "0")
                if length != "0" or request.headers.get("transfer-encoding"):
                    return JSONResponse(
                        {"detail": "empty lifecycle body required"}, status_code=400
                    )
            if (
                self.mode in ("benchmark-rehearsal", "scripted-exam-demo")
                and request.url.path == "/ready"
                and request.method == "POST"
            ):
                credential = request.headers.get("Authorization", "")
                if not credential.isascii() or not compare_digest(
                    credential, "Bearer " + self.token
                ):
                    return JSONResponse({"detail": "entrant credential required"}, status_code=401)
                if request.headers.get("X-MarketWorld-Terminal-Ack") != "v1":
                    return JSONResponse(
                        {"detail": "exam/rehearsal requires terminal ACK capability v1"},
                        status_code=400,
                    )
            return await call_next(request)

        from marketworld.evaluation.exam_registry_research import router as public_board_router

        app.include_router(public_board_router(self.publications))

        @app.get("/contract")
        def contract() -> dict[str, Any]:
            return {
                "version": VERSION,
                "mode": self.mode,
                "ranking_eligible": False,
                "public_board": "/v1/research/leaderboards",
                **(
                    {
                        "exam_commitment": {
                            **self.exam_plan.public_commitment(),
                            "launch_edition_sha256": self.launch_edition_sha256,
                        }
                    }
                    if self.exam_plan is not None
                    else {}
                ),
                "decision_schema": EconomicDecision.model_json_schema(),
                "entrant": {
                    "ready": "POST /ready",
                    "window": "GET /window",
                    "status": "GET /status",
                    "public": "GET /public",
                    "decision": "POST /decision",
                    "terminal": "GET /terminal",
                    "ack": "POST /terminal-ack",
                    "explicit_hold": "actions: []",
                },
                "operator": {
                    "state": "GET /operator/state",
                    "information": "POST /operator/events",
                    "physical": "POST /operator/physical",
                    "event_common_fields": [
                        "event_id",
                        "kind",
                        "audience",
                        "industry",
                        "release_round",
                        "expected_round",
                        "expected_tick",
                        "expected_revision",
                    ],
                    "event_kind_fields": {
                        "truth": ["symbol"],
                        "rumor": ["headline", "signal_bps"],
                        "correction": ["corrects_event_id"],
                    },
                },
                "scope": "loopback bearer, remote clients need independently secured tunnel",
                "contest_status": "unranked research; no automatic execution of entrant code",
            }

        @app.get("/public", response_model=None)
        def public_view() -> dict[str, Any] | Response:
            with self._lock:
                if self.published_state is None:
                    return JSONResponse(
                        {"phase": "waiting-for-first-public-window"}, status_code=200
                    )
                data = self.published_state
                return {
                    "round": data["round"],
                    "tick": data["tick"],
                    "world": data["world"],
                    "issuers": data["public_company_profiles"],
                    "instruments": data["observation"]["instruments"],
                }

        @app.get("/status")
        def status(request: Request) -> dict[str, Any]:
            auth(request, self.token)
            with self._lock:
                return self._status()

        @app.get("/terminal", response_model=None)
        def terminal(request: Request) -> dict[str, Any] | Response:
            auth(request, self.token)
            with self._lock:
                if self.terminal_view is None:
                    return JSONResponse({"status": "not-verified"}, status_code=409)
                return self.terminal_view

        @app.post("/decision", status_code=202)
        async def submit(request: Request) -> dict[str, str]:
            auth(request, self.token)
            data = await bounded_object(request, MAX_REPLY_BYTES)
            try:
                decision = EconomicDecision.model_validate_json(canonical(data))
                reply = json.dumps(
                    decision.model_dump(mode="json"), separators=(",", ":"), allow_nan=False
                )
            except (ValidationError, ValueError):
                raise HTTPException(400, "typed decision invalid") from None
            with self._lock:
                key = (data["protocol"], data["round"], data["observed_revision"])
                if self._closed:
                    raise HTTPException(410, "session closed")
                if key == self._last_accepted_key:
                    if reply == self._last_accepted_reply:
                        return {"status": "already_received"}
                    raise HTTPException(409, "different retry")
                if not self._active() or key != (self._protocol, self._round, self._revision):
                    raise HTTPException(409, "stale, late or future decision")
                # Typed inner fields checked before transport receipt. The engine
                # remains authoritative for funds, quantities and execution.
                symbols = {p["symbol"] for p in self.company_profiles}
                if any(
                    a.kind == "submit" and a.instrument_id not in symbols for a in decision.actions
                ):
                    raise HTTPException(400, "unknown instrument")
                self._reply, self._reply_time = reply, time.monotonic()
                self._last_accepted_key, self._last_accepted_reply = key, reply
                self._lock.notify_all()
                return {"status": "received"}

        @app.get("/operator/state")
        def operator_state(request: Request) -> dict[str, Any]:
            auth(request, self.operator_token)
            with self._lock:
                return {
                    **self._status(),
                    "information_open": self.mode == "simulator" and self._active(),
                    "physical_boundary": self.channel.request
                    if self.mode == "simulator" and self.channel and not self.physical_submitted
                    else None,
                }

        @app.post("/operator/events", status_code=201)
        async def operator_event(request: Request) -> dict[str, Any]:
            auth(request, self.operator_token)
            body = await bounded_object(request, 4096)
            with self._lock:
                if self.mode != "simulator":
                    raise HTTPException(
                        403, "runtime intervention unavailable in frozen research mode"
                    )
                if not self._active() or self.public is None:
                    raise HTTPException(409, "operator boundary not open")
                try:
                    e = compile_event(
                        body,
                        round_number=self._round,
                        tick=self.logical_tick,
                        revision=self._revision,
                        public=self.public,
                        companies={x["symbol"]: x["industry"] for x in self.company_profiles},
                        accepted=self.accepted,
                        released=self.released,
                        corrected=self.corrected,
                    )
                except (ValueError, TypeError, KeyError) as exc:
                    raise HTTPException(409, str(exc)) from None
                self.append("accepted", e)
                self.accepted[e["event_id"]] = e
                if e["kind"] == "correction":
                    self.corrected.add(e["corrects_event_id"])
                return {
                    "status": "scheduled",
                    "event_id": e["event_id"],
                    "release_round": e["release_round"],
                }

        @app.post("/operator/physical", status_code=201)
        async def operator_physical(request: Request) -> dict[str, Any]:
            auth(request, self.operator_token)
            body = await bounded_object(request, 4096)
            with self._lock:
                ch = self.channel
                if self.mode != "simulator" or ch is None:
                    raise HTTPException(403, "physical intervention unavailable")
                if ch.request is None or self.physical_submitted:
                    raise HTTPException(409, "physical boundary not open")
                try:
                    require(
                        set(body) == {"request", "command"}
                        and canonical(body["request"]) == canonical(ch.request),
                        "stale boundary",
                    )
                    command = PhysicalShock(**body["command"])
                    require(asdict(command) == body["command"], "typed physical command differs")
                    publish(
                        ch.directory / "response.json", signed_response(ch.key, ch.request, command)
                    )
                except (ValueError, TypeError, KeyError, FileExistsError) as exc:
                    raise HTTPException(409, str(exc)) from None
                self.physical_submitted = True
                return {
                    "status": "submitted-to-trusted-operator-channel",
                    "note": "acceptance only after actual engine verifies command",
                }

        return app

    def verify_projection(
        self, world: EconomicWorld | NetworkWorld, fact_packet: dict[str, Any] | None = None
    ) -> tuple[EconomicWorld | NetworkWorld, dict[str, Any]]:
        """Independent regeneration of admitted causal projection. No trust in live queue."""
        rows = []
        head = "0" * 64
        with (self.root / "private-product-journal.jsonl").open("rb") as f:
            for i, line in enumerate(f, 1):
                row = json.loads(line)
                h = row.pop("sha256")
                require(
                    row["seq"] == i and row["prev"] == head and digest(row) == h, "journal mismatch"
                )
                head = h
                rows.append(row)
        require(head == self.journal_head and len(rows) == self.journal_count, "journal commitment")
        events: dict[str, dict[str, Any]] = {}
        plan_seen = False
        if self.exam_plan is not None:
            plan = load_exam_plan(
                self.root / "private-exam-manifest.json", self.exam_plan.commitment
            )
            require(plan.canonical_bytes() == self.exam_plan.canonical_bytes(), "exam plan changed")
            require(self.exam_invocation is not None, "invocation missing")
            assert self.exam_invocation is not None and self.launch_edition_sha256 is not None
            retained_edition = validate_launch(
                (self.root / "private-exam-launch-edition.json").read_bytes(),
                self.launch_edition_sha256,
                plan,
            )
            require(retained_edition == self.launch_edition, "launch edition changed")
            require(
                (self.root / "private-exam-invocation.json").read_bytes()
                == canonical(self.exam_invocation) + b"\n",
                "exam invocation changed",
            )
            events = {e["event_id"]: e for e in plan.compiled_events()}
        else:
            plan = None
        released: set[str] = set()
        corrected: set[str] = set()
        completed = 0
        boundary: dict[str, Any] | None = None
        windows: list[PublicWindow] = []
        private_news: list[dict[str, Any]] = []
        release_ids: list[str] = []
        companies = {f.symbol: f.industry for f in world.firms}
        fact_round = (
            None
            if fact_packet is None
            else (fact_packet["release_day"] * 6 + fact_packet["release_window"] + 1)
        )
        for row in rows:
            kind, data = row["kind"], row["data"]
            if kind == "scripted-plan":
                require(
                    plan is not None
                    and not plan_seen
                    and row["seq"] == 1
                    and self.exam_invocation is not None,
                    "unexpected scripted commitment",
                )
                assert plan is not None and self.exam_invocation is not None
                require(
                    data
                    == {
                        "plan_sha256": plan.commitment,
                        "launch_edition_sha256": self.launch_edition_sha256,
                        "host_source_sha256": self.exam_invocation["host_source_sha256"],
                    },
                    "scripted plan commitment differs",
                )
                plan_seen = True
            elif kind == "release":
                require(
                    boundary is None
                    and data["round"] == completed + 1
                    and data["event_id"] in events
                    and data["event_id"] not in released
                    and events[data["event_id"]]["release_round"] == data["round"],
                    "bad release order",
                )
                release_ids.append(data["event_id"])
                released.add(data["event_id"])
            elif kind == "boundary":
                require(
                    boundary is None
                    and data["round"] == completed + 1
                    and data["tick"] == 120 + data["round"],
                    "bad boundary",
                )
                due = [e for e in events.values() if e["release_round"] == data["round"]]
                require(release_ids == [e["event_id"] for e in due], "release set differs")
                pub = world.trading[completed]
                public = replace(
                    pub,
                    news=pub.news
                    + tuple(PublicNews(**e["news"]) for e in due if e["audience"] == "public"),
                )
                private_news.extend(
                    {"release_round": data["round"], **e["news"]}
                    for e in due
                    if e["audience"] != "public"
                )
                require(
                    digest(asdict(public)) == data["public_sha256"]
                    and digest(private_news) == data["private_news_sha256"],
                    "released view differs",
                )
                expected_fact = digest(fact_packet) if data["round"] == fact_round else None
                if expected_fact is None:
                    require("private_fact_sha256" not in data, "ungranted fact digest")
                else:
                    require(
                        data.get("private_fact_sha256") == expected_fact,
                        "authorized fact packet digest differs",
                    )
                windows.append(public)
                release_ids = []
                boundary = data
            elif kind == "accepted":
                require(self.mode == "simulator" and boundary is not None, "invalid intervention")
                assert boundary is not None
                new = compile_event(
                    {k: v for k, v in data.items() if k != "news"},
                    round_number=boundary["round"],
                    tick=boundary["tick"],
                    revision=boundary["revision"],
                    public=windows[-1],
                    companies=companies,
                    accepted=events,
                    released=released,
                    corrected=corrected,
                )
                require(new == data, "event regenerated differently")
                events[new["event_id"]] = new
                if new["kind"] == "correction":
                    corrected.add(new["corrects_event_id"])
            elif kind == "decision":
                require(
                    boundary is not None
                    and data["round"] == boundary["round"]
                    and data["decision"]["round"] == boundary["round"]
                    and data["decision"]["observed_revision"] == boundary["revision"],
                    "decision boundary differs",
                )
                completed += 1
                boundary = None
            else:
                raise ValueError("unknown journal row")
        require(
            completed == 180
            and boundary is None
            and set(events) == released
            and plan_seen == (plan is not None),
            "incomplete product journal",
        )
        return replace(world, trading=tuple(windows)), {
            "journal_sha256": head,
            "rows": len(rows),
            "events": len(events),
            "public_events": sum(e["audience"] == "public" for e in events.values()),
            "private_events": sum(e["audience"] != "public" for e in events.values()),
            "verified_physical_fact_round": fact_round,
            **(
                {
                    "exam_plan_sha256": plan.commitment,
                    "scripted_events": len(events),
                    "host_source_sha256": self.exam_invocation["host_source_sha256"],
                    "launch_edition_sha256": self.launch_edition_sha256,
                }
                if plan is not None and self.exam_invocation is not None
                else {}
            ),
        }
