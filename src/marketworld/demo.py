"""Run the installed Backend Preview through its public loopback HTTP API."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import socket
import sqlite3
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import closing
from importlib import resources
from pathlib import Path
from typing import cast
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from marketworld import __version__
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.scenarios.manifest import (
    MAX_MANIFEST_BYTES,
    ScenarioManifest,
)
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.sdk import MarketWorldClient
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10

DEFAULT_SCENARIO = "reference-liquidity-halt-v1.json"
PARTICIPANTS = ("reference-provider", "reference-taker")
MAX_HTTP_RESPONSE_BYTES = 16 * 1024 * 1024


class _RejectRedirectHandler(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> None:
        """Do not forward the operator bearer token to a redirect target."""
        return None


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _write_json(path: Path, value: object) -> None:
    """Publish a JSON artifact atomically without recording wall-clock data."""
    temporary = path.with_name(path.name + ".tmp")
    payload = json.dumps(
        value,
        sort_keys=True,
        indent=2,
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8") + b"\n"
    with temporary.open("wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _default_scenario_bytes() -> bytes:
    packaged = resources.files("marketworld.scenarios").joinpath(DEFAULT_SCENARIO)
    if packaged.is_file():
        return packaged.read_bytes()
    # Editable/source checkouts retain the canonical example at repository root.
    checkout = Path(__file__).resolve().parents[2] / "scenarios" / DEFAULT_SCENARIO
    return checkout.read_bytes()


def _read_scenario(path: Path | None) -> tuple[ScenarioManifest, bytes]:
    if path is None:
        raw = _default_scenario_bytes()
    else:
        with path.expanduser().open("rb") as stream:
            raw = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError("scenario manifest exceeds the 1 MiB input budget")
    manifest = ScenarioManifest.model_validate_json(raw)
    canonical = _canonical_json(manifest.model_dump(mode="json"))
    return manifest, canonical


def _build_init_manifest(scenario: ScenarioManifest, run_id: str) -> InitManifest:
    rounds = scenario.rounds
    cash_minor = sum(
        item.max_price_ticks * item.lot_size * rounds * 3
        for item in scenario.instruments
    )
    positions = {
        item.instrument_id: item.lot_size * rounds
        for item in scenario.instruments
    }
    return InitManifest.model_validate({
        "run_id": run_id,
        "seed": scenario.seed,
        "duration_ticks": scenario.duration_ticks,
        "fee_bps": scenario.fee_bps,
        "equity_sample_interval_ticks": scenario.equity_sample_interval_ticks,
        "instruments": [
            {
                "instrument_id": item.instrument_id,
                "name": item.name,
                "lot_size": item.lot_size,
                "min_price_ticks": item.min_price_ticks,
                "max_price_ticks": item.max_price_ticks,
                "initial_price_ticks": item.initial_price_ticks,
            }
            for item in scenario.instruments
        ],
        "participants": [
            {
                "participant_id": participant_id,
                "cash_minor": cash_minor,
                "positions": positions,
                "scopes": [RunManager.OBSERVATION_SCOPE, RunManager.TRADING_SCOPE],
            }
            for participant_id in PARTICIPANTS
        ],
        "events": [
            {
                "event_id": event.event_id,
                "event_type": "market.trading_halt",
                "schema_version": 1,
                "tick": event.tick,
                "payload": event.event().payload,
            }
            for event in scenario.events
        ],
    })


def _selected_round_indices(scenario: ScenarioManifest, *, limit: int = 6) -> tuple[int, ...]:
    """Select deterministic quote rounds around scenario transitions.

    The logical clock still traverses the complete scenario and dispatches every
    event. Fewer HTTP decisions keep the one-command preview responsive without
    changing engine rules or the configured logical duration.
    """
    rounds = scenario.rounds
    if rounds <= limit:
        return tuple(range(1, rounds + 1))
    interval = scenario.reference_policy.interval_ticks
    candidates = {1, rounds}
    for event in scenario.events:
        event_round = min(rounds, max(1, (event.tick + interval - 1) // interval))
        candidates.add(event_round)
        if event.halted:
            candidates.add(max(1, event_round - 1))
    if len(candidates) <= limit:
        return tuple(sorted(candidates))
    endpoints = {1, rounds}
    transitions = sorted(candidates - endpoints)
    selected = set(endpoints)
    selected.update(transitions[:2])
    selected.update(transitions[-2:])
    return tuple(sorted(selected))


def _http_json(
    base_url: str,
    path: str,
    *,
    token: str | None = None,
    body: Mapping[str, object] | None = None,
) -> dict[str, object]:
    headers = {"Accept": "application/json"}
    data: bytes | None = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = _canonical_json(dict(body))
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(
        f"{base_url.rstrip('/')}/{path.lstrip('/')}",
        data=data,
        headers=headers,
        method="POST" if body is not None else "GET",
    )
    opener = build_opener(_RejectRedirectHandler())
    try:
        with opener.open(request, timeout=10.0) as response:
            raw = response.read(MAX_HTTP_RESPONSE_BYTES + 1)
            status = response.status
    except HTTPError as exc:
        try:
            raw = exc.read(MAX_HTTP_RESPONSE_BYTES + 1)
        finally:
            exc.close()
        code: str | None = None
        if len(raw) <= MAX_HTTP_RESPONSE_BYTES:
            try:
                payload = json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError):
                payload = None
            if isinstance(payload, dict) and isinstance(payload.get("code"), str):
                code = payload["code"]
        suffix = f" ({code})" if code else ""
        raise RuntimeError(f"MarketWorld operator API returned HTTP {exc.code}{suffix}") from None
    except (OSError, URLError):
        raise RuntimeError("MarketWorld operator API request failed") from None
    if len(raw) > MAX_HTTP_RESPONSE_BYTES:
        raise RuntimeError("MarketWorld operator API response exceeded its size limit")
    if not 200 <= status < 300:
        raise RuntimeError(f"MarketWorld operator API returned HTTP {status}")
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("MarketWorld operator API returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise RuntimeError("MarketWorld operator API response must be a JSON object")
    return cast(dict[str, object], value)


class _LoopbackServer:
    """One-process Uvicorn server bound to an ephemeral loopback port."""

    def __init__(self, database: Path, operator_token: str) -> None:
        import uvicorn

        from marketworld.api.app import create_app

        app = create_app(v10_path=database, operator_token=operator_token)
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=0,
            log_level="critical",
            access_log=False,
            log_config=None,
            workers=1,
            lifespan="on",
            timeout_keep_alive=1,
        )
        self._server = uvicorn.Server(config)
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._failure: BaseException | None = None
        self.base_url: str | None = None

    def _serve(self, server_socket: socket.socket) -> None:
        try:
            self._server.run(sockets=[server_socket])
        except BaseException as exc:
            self._failure = exc

    def start(self) -> str:
        server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server_socket.bind(("127.0.0.1", 0))
            server_socket.listen(128)
            port = int(server_socket.getsockname()[1])
            self._socket = server_socket
            self._thread = threading.Thread(
                target=self._serve,
                args=(server_socket,),
                name="marketworld-demo-http",
                daemon=True,
            )
            self._thread.start()
            deadline = time.monotonic() + 15.0
            while not self._server.started:
                if self._failure is not None:
                    raise RuntimeError("MarketWorld HTTP service failed to start") from None
                if self._thread is None or not self._thread.is_alive():
                    raise RuntimeError("MarketWorld HTTP service stopped during startup")
                if time.monotonic() >= deadline:
                    raise TimeoutError("MarketWorld HTTP service startup timed out")
                time.sleep(0.01)
            self.base_url = f"http://127.0.0.1:{port}"
            if _http_json(self.base_url, "/health").get("status") != "ok":
                raise RuntimeError("MarketWorld HTTP health check failed")
            return self.base_url
        except BaseException:
            self.stop()
            raise

    def stop(self) -> None:
        self._server.should_exit = True
        thread = self._thread
        if thread is not None:
            thread.join(timeout=15.0)
            if thread.is_alive():
                raise TimeoutError("MarketWorld HTTP service did not stop cleanly")
            self._thread = None
        server_socket = self._socket
        self._socket = None
        if server_socket is not None:
            server_socket.close()


class _ReferenceAgent:
    """A deterministic participant client using only the published HTTP SDK."""

    def __init__(
        self, participant_id: str, token: str, base_url: str, run_id: str, log_path: Path,
    ) -> None:
        self.participant_id = participant_id
        self._token = token
        self._run_id = run_id
        self.client = MarketWorldClient(base_url, run_id, token, timeout=10.0)
        self.action_ids: list[str] = []
        self._log = log_path.open("x", encoding="utf-8", newline="\n")

    def close(self) -> None:
        self._log.close()

    def reconnect(self, base_url: str) -> None:
        self.client = MarketWorldClient(base_url, self._run_id, self._token, timeout=10.0)

    def _record(self, value: Mapping[str, object]) -> None:
        record = {"agent_id": self.participant_id, **value}
        self._log.write(_canonical_json(record).decode("utf-8") + "\n")
        self._log.flush()

    def observe(self, *, record: bool = True) -> dict[str, object]:
        observation = self.client.observation()
        if record:
            self._record({
                "kind": "observation",
                "tick": observation.get("current_tick"),
                "market_revision": observation.get("market_revision"),
                "instruments": observation.get("instruments"),
                "account": observation.get("account"),
            })
        return observation

    @staticmethod
    def _revision(observation: Mapping[str, object]) -> int:
        value = observation.get("market_revision")
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise RuntimeError("participant observation has an invalid market revision")
        return value

    def submit(
        self,
        *,
        action_id: str,
        order_id: str,
        instrument_id: str,
        side: Side,
        price_ticks: int,
        quantity: int,
    ) -> dict[str, object]:
        observation = self.observe()
        receipt = self.client.submit_order(
            order_id=order_id,
            instrument_id=instrument_id,
            side=side,
            price_ticks=price_ticks,
            quantity=quantity,
            expected_revision=self._revision(observation),
            idempotency_key=action_id,
        )
        self._record({
            "kind": "submit_order",
            "action_id": action_id,
            "order_id": order_id,
            "instrument_id": instrument_id,
            "side": side.value,
            "price_ticks": price_ticks,
            "quantity": quantity,
            "receipt": receipt,
        })
        self.action_ids.append(action_id)
        if receipt.get("accepted") is not True:
            raise RuntimeError("reference Agent order was rejected")
        return receipt

    def cancel(self, *, action_id: str, order_id: str) -> dict[str, object]:
        observation = self.observe()
        receipt = self.client.cancel_order(
            order_id,
            expected_revision=self._revision(observation),
            idempotency_key=action_id,
        )
        self._record({
            "kind": "cancel_order",
            "action_id": action_id,
            "order_id": order_id,
            "receipt": receipt,
        })
        self.action_ids.append(action_id)
        if receipt.get("accepted") is not True:
            raise RuntimeError("reference Agent cancellation was rejected")
        return receipt


def _operator_status(base_url: str, token: str) -> dict[str, object]:
    return _http_json(base_url, "/api/v1/operator/run", token=token)


def _read_all_fills(agent: _ReferenceAgent) -> list[dict[str, object]]:
    sequence = 1
    trade_index = 0
    result: list[dict[str, object]] = []
    while True:
        page = agent.client.fills(sequence=sequence, trade_index=trade_index, limit=256)
        fills = page.get("fills")
        if not isinstance(fills, list):
            raise RuntimeError("participant fill response does not contain a fill list")
        result.extend(cast(list[dict[str, object]], fills))
        if page.get("has_more") is not True:
            return result
        next_sequence = page.get("next_sequence")
        next_trade_index = page.get("next_trade_index")
        if (
            isinstance(next_sequence, bool) or not isinstance(next_sequence, int)
            or isinstance(next_trade_index, bool) or not isinstance(next_trade_index, int)
            or (next_sequence, next_trade_index) <= (sequence, trade_index)
        ):
            raise RuntimeError("participant fill cursor did not advance")
        sequence, trade_index = next_sequence, next_trade_index


def _capture_snapshot(
    agents: Sequence[_ReferenceAgent], base_url: str, operator_token: str,
) -> dict[str, object]:
    status = _operator_status(base_url, operator_token)
    stable_status = {
        key: status.get(key)
        for key in ("run_id", "status", "current_tick", "duration_ticks", "market_revision")
    }
    participants: dict[str, object] = {}
    for agent in agents:
        receipts = {
            action_id: agent.client.receipt(action_id)
            for action_id in agent.action_ids
        }
        participants[agent.participant_id] = {
            "observation": agent.observe(record=False),
            "fills": _read_all_fills(agent),
            "receipts": receipts,
            "evaluation": _http_json(
                base_url,
                f"/api/v1/operator/evaluation/{quote(agent.participant_id, safe='')}",
                token=operator_token,
            ),
        }
    return {"run": stable_status, "participants": participants}


def _hash_chain_metadata(database: Path, run_id: str) -> tuple[int, str, str]:
    with closing(sqlite3.connect(database)) as connection:
        integrity = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
        if integrity != "ok":
            raise RuntimeError("demo SQLite integrity check failed")
        row = connection.execute(
            "SELECT head_sequence,head_hash FROM runs WHERE run_id=?", (run_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("demo SQLite run metadata is missing")
        sequence = int(row[0])
        head_hash = bytes(row[1]).hex()
        return sequence, head_hash, integrity


def _phase(root: Path, phase: str, *, status: str = "running") -> None:
    _write_json(root / "lifecycle.json", {
        "lifecycle_version": 1,
        "status": status,
        "phase": phase,
    })


def run_demo(
    output: Path,
    *,
    scenario_path: Path | None = None,
    run_id: str = "demo",
) -> dict[str, object]:
    """Run the default market through V10, two HTTP agents, and a restart audit.

    The output path must be new. A failed run is deliberately retained for
    diagnosis and must be inspected or moved by the operator before retrying.
    Participant and operator tokens exist only in this process's memory.
    """
    if sys.version_info < (3, 12):  # noqa: UP036 -- give source users a clear runtime error.
        raise RuntimeError("MarketWorld Backend Preview requires Python 3.12 or newer")
    import fastapi  # noqa: F401 -- fail early with the dependency import error.
    import uvicorn  # noqa: F401 -- required by the real loopback HTTP demo.

    if not isinstance(output, Path):
        raise TypeError("output must be a pathlib.Path")
    scenario, scenario_bytes = _read_scenario(scenario_path)
    init_manifest = _build_init_manifest(scenario, run_id)

    requested_output = output.expanduser()
    if requested_output.exists() or requested_output.is_symlink():
        raise FileExistsError(f"demo output already exists: {requested_output}")
    requested_output.parent.mkdir(parents=True, exist_ok=True)
    root = requested_output.resolve()
    root.mkdir(exist_ok=False)
    (root / "agents").mkdir()

    database = root / "market.sqlite3"
    manifest_dict = init_manifest.model_dump(mode="json")
    scenario_dict = scenario.model_dump(mode="json")
    scenario_sha256 = hashlib.sha256(scenario_bytes).hexdigest()
    _write_json(root / "manifest.json", manifest_dict)
    _write_json(root / "scenario.json", scenario_dict)
    _phase(root, "initializing")

    participants: dict[str, str] = {}
    agents: list[_ReferenceAgent] = []
    operator_token = secrets.token_urlsafe(32)
    current_phase = "initializing"
    try:
        initialized = initialize_v10(database, init_manifest, codec="deflate")
        raw_tokens = initialized.get("participant_tokens")
        if not isinstance(raw_tokens, dict):
            raise RuntimeError("V10 initialization did not return in-memory participant tokens")
        for participant_id in PARTICIPANTS:
            token = raw_tokens.get(participant_id)
            if not isinstance(token, str):
                raise RuntimeError("V10 initialization omitted a reference Agent token")
            participants[participant_id] = token

        current_phase = "service_running"
        _phase(root, current_phase)
        server = _LoopbackServer(database, operator_token)
        base_url = server.start()
        try:
            protocol = _http_json(base_url, "/api/v1/protocol")
            protocol_version = protocol.get("protocol_version")
            if not isinstance(protocol_version, str) or not protocol_version.startswith("1."):
                raise RuntimeError("MarketWorld participant protocol is not a supported v1 minor")
            status = _operator_status(base_url, operator_token)
            if status.get("run_id") != run_id or status.get("status") != "running":
                raise RuntimeError("initialized V10 run is not serving in running state")

            for participant_id in PARTICIPANTS:
                agents.append(_ReferenceAgent(
                    participant_id,
                    participants[participant_id],
                    base_url,
                    run_id,
                    root / "agents" / f"{participant_id}.jsonl",
                ))
            provider, taker = agents
            current_phase = "agents_trading"
            _phase(root, current_phase)

            policy = scenario.reference_policy
            rng = SeededRandomStreams(scenario.seed)
            midpoints = {
                item.instrument_id: item.initial_price_ticks
                for item in scenario.instruments
            }
            decision_plan: dict[int, dict[str, tuple[int, bool]]] = {}
            for round_index in range(1, scenario.rounds + 1):
                round_plan: dict[str, tuple[int, bool]] = {}
                for item in scenario.instruments:
                    instrument_id = item.instrument_id
                    movement = rng.stream(f"reference-mid-v1:{instrument_id}").randint(
                        -policy.max_mid_move_ticks,
                        policy.max_mid_move_ticks,
                    )
                    take_buy = bool(
                        rng.stream(f"reference-side-v1:{instrument_id}").getrandbits(1)
                    )
                    spread = policy.half_spread_ticks
                    midpoint = min(
                        item.max_price_ticks - spread,
                        max(item.min_price_ticks + spread, midpoints[instrument_id] + movement),
                    )
                    midpoints[instrument_id] = midpoint
                    round_plan[instrument_id] = (midpoint, take_buy)
                decision_plan[round_index] = round_plan
            selected_rounds = _selected_round_indices(scenario)
            skipped_halted_rounds = 0
            accepted_trade_receipts: list[dict[str, object]] = []
            volume = 0

            for round_index in selected_rounds:
                tick = round_index * policy.interval_ticks
                advanced = _http_json(
                    base_url,
                    "/api/v1/operator/advance",
                    token=operator_token,
                    body={"until_tick": tick, "max_events": 1000},
                )
                if advanced.get("current_tick") != tick:
                    raise RuntimeError("operator API did not advance to the requested tick")

                for instrument_index, item in enumerate(scenario.instruments):
                    instrument_id = item.instrument_id
                    midpoint, take_buy = decision_plan[round_index][instrument_id]
                    spread = policy.half_spread_ticks

                    provider_observation = provider.observe()
                    taker.observe()
                    snapshots = provider_observation.get("instruments")
                    if not isinstance(snapshots, list):
                        raise RuntimeError("provider observation omitted market snapshots")
                    snapshot = next(
                        (
                            entry for entry in snapshots
                            if isinstance(entry, dict)
                            and entry.get("instrument_id") == instrument_id
                        ),
                        None,
                    )
                    if not isinstance(snapshot, dict):
                        raise RuntimeError("provider observation omitted a declared instrument")
                    if snapshot.get("trading_halted") is True:
                        skipped_halted_rounds += 1
                        continue

                    key = f"ref-{round_index:03d}-{instrument_index:02d}-{instrument_id}"
                    bid_id, ask_id = key + "-bid", key + "-ask"
                    quantity = item.lot_size
                    provider.submit(
                        action_id=bid_id,
                        order_id=bid_id,
                        instrument_id=instrument_id,
                        side=Side.BUY,
                        price_ticks=midpoint - spread,
                        quantity=quantity,
                    )
                    provider.submit(
                        action_id=ask_id,
                        order_id=ask_id,
                        instrument_id=instrument_id,
                        side=Side.SELL,
                        price_ticks=midpoint + spread,
                        quantity=quantity,
                    )

                    live = taker.observe()
                    live_instruments = live.get("instruments")
                    if not isinstance(live_instruments, list):
                        raise RuntimeError("taker observation omitted market snapshots")
                    live_snapshot = next(
                        (
                            entry for entry in live_instruments
                            if isinstance(entry, dict)
                            and entry.get("instrument_id") == instrument_id
                        ),
                        None,
                    )
                    if not isinstance(live_snapshot, dict):
                        raise RuntimeError("taker observation omitted the quoted instrument")
                    quote_key = "best_ask" if take_buy else "best_bid"
                    best_quote = live_snapshot.get(quote_key)
                    if not isinstance(best_quote, (list, tuple)) or len(best_quote) != 2:
                        raise RuntimeError("reference Agent could not observe the expected quote")
                    if any(
                        isinstance(value, bool) or not isinstance(value, int)
                        for value in best_quote
                    ):
                        raise RuntimeError("reference Agent observed a malformed quote")
                    take_id = key + "-take"
                    take_receipt = taker.submit(
                        action_id=take_id,
                        order_id=take_id,
                        instrument_id=instrument_id,
                        side=Side.BUY if take_buy else Side.SELL,
                        price_ticks=best_quote[0],
                        quantity=quantity,
                    )
                    trades = take_receipt.get("trades")
                    if not isinstance(trades, list) or len(trades) != 1:
                        raise RuntimeError("reference crossing order did not produce one trade")
                    trade = trades[0]
                    if not isinstance(trade, dict) or trade.get("quantity") != quantity:
                        raise RuntimeError("reference crossing order did not clear one lot")
                    accepted_trade_receipts.append(take_receipt)
                    volume += quantity

                    unused_order = bid_id if take_buy else ask_id
                    provider.cancel(
                        action_id=key + "-cancel",
                        order_id=unused_order,
                    )

            final_advance = _http_json(
                base_url,
                "/api/v1/operator/advance",
                token=operator_token,
                body={"until_tick": scenario.duration_ticks, "max_events": 1000},
            )
            if final_advance.get("status") != "completed":
                raise RuntimeError("reference run did not reach completed state")
            current_phase = "completed"
            _phase(root, current_phase)
            metrics = {
                participant_id: _http_json(
                    base_url,
                    f"/api/v1/operator/evaluation/{quote(participant_id, safe='')}",
                    token=operator_token,
                )
                for participant_id in PARTICIPANTS
            }
            before_snapshot = _capture_snapshot(agents, base_url, operator_token)
        finally:
            server.stop()

        current_phase = "independent_recovery"
        _phase(root, current_phase)
        before_recovery = recover_hybrid(database)
        if before_recovery.get("verified") is not True:
            raise RuntimeError("independent V10 recovery verification failed")
        recovered_runs = before_recovery.get("runs")
        if not isinstance(recovered_runs, dict):
            raise RuntimeError("independent V10 recovery omitted run metadata")
        recovered_run = recovered_runs.get(run_id)
        if not isinstance(recovered_run, dict):
            raise RuntimeError("independent V10 recovery omitted the demo run")
        state_fingerprint = recovered_run.get("state_fingerprint")
        if not isinstance(state_fingerprint, str):
            raise RuntimeError("independent V10 recovery omitted the state fingerprint")
        head_sequence, head_hash, integrity = _hash_chain_metadata(database, run_id)
        if recovered_run.get("head_sequence") != head_sequence:
            raise RuntimeError("recovery head does not match the durable SQLite head")

        current_phase = "service_restarted"
        _phase(root, current_phase)
        restarted = _LoopbackServer(database, operator_token)
        restarted_url = restarted.start()
        try:
            for agent in agents:
                agent.reconnect(restarted_url)
            after_snapshot = _capture_snapshot(agents, restarted_url, operator_token)
            if _canonical_json(after_snapshot) != _canonical_json(before_snapshot):
                raise RuntimeError("API state, fills, receipts, or metrics changed after restart")
        finally:
            restarted.stop()
        after_recovery = recover_hybrid(database)
        if after_recovery.get("verified") is not True:
            raise RuntimeError("post-restart independent recovery verification failed")
        after_runs = after_recovery.get("runs")
        after_run = after_runs.get(run_id) if isinstance(after_runs, dict) else None
        if (
            not isinstance(after_run, dict)
            or after_run.get("state_fingerprint") != state_fingerprint
            or after_run.get("head_sequence") != head_sequence
        ):
            raise RuntimeError("independent recovery changed the durable run state")

        all_receipts = {
            action_id: receipt
            for participant in cast(dict[str, object], before_snapshot["participants"]).values()
            if isinstance(participant, dict)
            for action_id, receipt in cast(dict[str, object], participant["receipts"]).items()
        }
        trade_ids: set[str] = set()
        trade_count = 0
        for receipt in accepted_trade_receipts:
            trades = receipt.get("trades")
            if isinstance(trades, list):
                for trade in trades:
                    if isinstance(trade, dict) and isinstance(trade.get("trade_id"), str):
                        trade_ids.add(str(trade["trade_id"]))
                        trade_count += 1
        if trade_count != len(trade_ids):
            raise RuntimeError("reference demo produced duplicate trade identifiers")
        if trade_count == 0:
            raise RuntimeError("reference demo produced no real trades")
        participants_snapshot = cast(dict[str, object], before_snapshot["participants"])
        private_fill_records: list[dict[str, object]] = []
        for participant_snapshot in participants_snapshot.values():
            if not isinstance(participant_snapshot, dict):
                raise RuntimeError("participant recovery snapshot is malformed")
            participant_fills = participant_snapshot.get("fills")
            if not isinstance(participant_fills, list):
                raise RuntimeError("participant recovery snapshot omitted fills")
            private_fill_records.extend(cast(list[dict[str, object]], participant_fills))
        fill_counts: dict[str, int] = {}
        fill_volume = 0
        for fill in private_fill_records:
            fill_id = fill.get("trade_id")
            fill_quantity = fill.get("quantity")
            if (
                not isinstance(fill_id, str)
                or isinstance(fill_quantity, bool)
                or not isinstance(fill_quantity, int)
                or fill_quantity <= 0
            ):
                raise RuntimeError("participant recovery snapshot contains an invalid fill")
            fill_counts[fill_id] = fill_counts.get(fill_id, 0) + 1
            fill_volume += fill_quantity
        if (
            set(fill_counts) != trade_ids
            or any(count != 2 for count in fill_counts.values())
            or fill_volume != volume * 2
        ):
            raise RuntimeError("participant private fills do not reconcile to trade receipts")

        snapshot_sha256 = hashlib.sha256(_canonical_json(before_snapshot)).hexdigest()
        agent_log_hashes = {
            participant_id: hashlib.sha256(
                (root / "agents" / f"{participant_id}.jsonl").read_bytes(),
            ).hexdigest()
            for participant_id in PARTICIPANTS
        }
        stable_result: dict[str, object] = {
            "report_version": 1,
            "engine_version": __version__,
            "run_id": run_id,
            "scenario_id": scenario.scenario_id,
            "scenario_sha256": scenario_sha256,
            "seed": scenario.seed,
            "duration_ticks": scenario.duration_ticks,
            "reference_rounds": [
                round_index * policy.interval_ticks for round_index in selected_rounds
            ],
            "scenario_rounds": scenario.rounds,
            "round_selection_policy": "first-and-transition-rounds-v1",
            "api_protocol_version": protocol_version,
            "state_fingerprint": state_fingerprint,
            "head_sequence": head_sequence,
            "actions": sum(len(agent.action_ids) for agent in agents),
            "fills": trade_count,
            "private_fill_records": len(private_fill_records),
            "volume": volume,
            "skipped_halted_rounds": skipped_halted_rounds,
            "operator_bearer_token_persisted": False,
            "participant_bearer_tokens_persisted": False,
            "participant_token_hashes_persisted_in_database": True,
            "snapshot_sha256": snapshot_sha256,
            "agent_log_sha256": agent_log_hashes,
            "independent_metrics": metrics,
        }
        deterministic_result_sha256 = hashlib.sha256(_canonical_json(stable_result)).hexdigest()
        evidence_summary: dict[str, object] = {
            "evidence_version": 1,
            "run_id": run_id,
            "hash_chain_verified": True,
            "sqlite_integrity_check": integrity,
            "head_sequence": head_sequence,
            "head_hash": head_hash,
            "head_hash_is_run_specific": True,
            "recovered_state_fingerprint": state_fingerprint,
            "distinct_trades": trade_count,
            "private_fill_records": len(private_fill_records),
            "private_fills_reconciled": True,
            "volume": volume,
            "snapshot_sha256": snapshot_sha256,
            "deterministic_result_sha256": deterministic_result_sha256,
            "determinism_scope": (
                "semantic results exclude fresh bearer tokens, their persisted digests, "
                "and wall-clock timestamps; head_hash authenticates this individual run"
            ),
        }
        _write_json(root / "evidence-summary.json", evidence_summary)
        _write_json(root / "metrics.json", {
            "metric_version": "marketworld-equity-v1",
            "independent_metrics": metrics,
        })
        report: dict[str, object] = {
            **stable_result,
            "agent_count": len(agents),
            "receipt_count_verified": len(all_receipts),
            "recovery_verified": True,
            "recovery_comparison_sha256": snapshot_sha256,
            "deterministic_result_sha256": deterministic_result_sha256,
            "scope": (
                "deterministic local reference demo using two independent HTTP clients; "
                "not an isolated competition sandbox or fairness certification"
            ),
        }
        _write_json(root / "report.json", report)
        current_phase = "recovery_verified"
        _phase(root, current_phase, status="completed")
        return report
    except BaseException as exc:
        _phase(root, current_phase, status="failed")
        _write_json(root / "failure.json", {
            "failure_version": 1,
            "phase": current_phase,
            "error_type": type(exc).__name__,
        })
        raise
    finally:
        for agent in agents:
            agent.close()


def main(argv: Sequence[str] | None = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scenario", type=Path)
    parser.add_argument("--run-id", default="demo")
    args = parser.parse_args(argv)
    result = run_demo(args.output, scenario_path=args.scenario, run_id=args.run_id)
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
