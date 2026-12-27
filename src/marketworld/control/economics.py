"""Typed operator admission, supervision and independently verified economic scores."""

from __future__ import annotations

import json
import sqlite3
import sys
from dataclasses import asdict
from hashlib import file_digest, sha256
from typing import TYPE_CHECKING, Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from marketworld.control.artifacts import ArtifactError, ArtifactManager
from marketworld.control.registry import InvalidRequest, RunRecord, RunRegistry, RunState
from marketworld.control.resources import ResourceLimits
from marketworld.control.worker import WorkerSpec
from marketworld.scenarios.economic_world import Scenario, WorldConfig, generate_world
from marketworld.scenarios.financial_statements import (
    FinancialStatementProjector,
    statement_release_bytes,
)
from marketworld.scenarios.intraday_audit import MAX_TAPE_ROW
from marketworld.scenarios.pacing import TimingMode, TrialTiming
from marketworld.scenarios.traded_history import HistoryMode
from marketworld.storage.sqlite import StorageError

if TYPE_CHECKING:
    from marketworld.scenarios.economic_trial import TrialBudget

ECONOMIC_KIND = "economic-v1"
MIB = 1024 * 1024
SESSION_NAME = "operator-session.private.json"
PROFILES = {
    "phase4": (12, 50, 30), "standard": (20, 100, 30),
    "pressure": (50, 500, 60), "extreme": (100, 1000, 60),
}


class EconomicSettings(BaseModel):
    """No unrestricted command strings or operator artifact paths in this API."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    profile: Literal["phase4", "standard", "pressure", "extreme"] = "standard"
    scenario: Scenario = "normal"
    seed: Annotated[int, Field(ge=0, le=2**63 - 1)]
    entrant: Literal["cash", "http"] = "cash"
    background_group_traders: Annotated[int, Field(ge=1, le=64)] = 16
    maker_depth_multiplier: Annotated[int, Field(ge=1, le=16)] = 1
    maker_policy: Literal["legacy", "inventory-v1"] = "inventory-v1"
    liquidity_profile: Literal["legacy", "notional-v1"] = "notional-v1"
    history_mode: HistoryMode = "continuous-v1"
    range_codec: Literal["zstd-3", "zstd-5", "zstd-9", "zstd-19"] = "zstd-9"
    timing_mode: TimingMode = "fast-forward"
    decision_timeout_seconds: float | None = None
    public_information_http: bool = True
    public_statements_http: bool = True
    max_wall_seconds: Annotated[int | None, Field(ge=1, le=28800)] = None
    max_rss_mib: Annotated[int, Field(ge=1, le=4096)] = 1024
    max_workspace_mib: Annotated[int, Field(ge=1, le=4096)] = 1024
    http_ready_timeout_seconds: Annotated[float, Field(gt=0, le=300)] = 30.0

    def world_config(self) -> WorldConfig:
        companies, background, days = PROFILES[self.profile]
        return WorldConfig(
            self.seed, self.scenario, firms=companies, background_traders=background,
            trading_days=days, real_seconds=days * 120,
            windows_per_day=24 if self.timing_mode == "paced-intraday" else 6,
        )

    def budget(self) -> TrialBudget:
        from marketworld.scenarios.economic_trial import TrialBudget

        config = self.world_config()
        timing = TrialTiming(self.timing_mode, self.decision_timeout_seconds)
        windows = config.trading_days * config.windows_per_day
        nominal = timing.nominal_formal_seconds(windows)
        default_wall = 900
        if nominal is not None:
            default_wall += int(nominal)
        elif timing.mode == "budgeted":
            assert timing.decision_budget_seconds is not None
            default_wall += int(windows * timing.decision_budget_seconds)
        return TrialBudget(
            self.max_wall_seconds if self.max_wall_seconds is not None else default_wall,
            self.max_rss_mib * MIB, self.max_workspace_mib * MIB,
        )

    @model_validator(mode="after")
    def valid_trial(self) -> EconomicSettings:
        if self.liquidity_profile == "notional-v1" and (
            self.maker_policy != "inventory-v1" or self.maker_depth_multiplier != 1
        ):
            raise ValueError("notional-v1 requires finite inventory-v1 at depth one")
        if self.public_statements_http and not self.public_information_http:
            raise ValueError("public statements require the public information service")
        timing = TrialTiming(self.timing_mode, self.decision_timeout_seconds)
        if timing.mode == "paced-intraday" and (
            self.profile not in ("phase4", "standard") or not self.public_information_http
        ):
            raise ValueError(
                "intraday mode requires public information and a standard-scale profile"
            )
        config = self.world_config()
        budget = self.budget()
        nominal = timing.nominal_formal_seconds(config.trading_days * config.windows_per_day)
        if nominal is not None and budget.wall_seconds <= nominal:
            raise ValueError("wall budget must exceed the formal schedule")
        if timing.externally_budgeted and (
            timing.decision_budget_seconds is None
            or budget.wall_seconds <= timing.decision_budget_seconds
        ):
            raise ValueError("wall budget must exceed one external decision")
        return self


def register_economic(
    registry: RunRegistry, *, request_id: str, settings: EconomicSettings,
    label: str | None = None,
) -> RunRecord:
    return registry.create(
        request_id=request_id, label=label, seed=settings.seed,
        config={"kind": ECONOMIC_KIND, "settings": settings.model_dump(mode="json"),
                "result_database": "world/market.sqlite3"},
    )


def settings_for(record: RunRecord) -> EconomicSettings:
    if record.config.get("kind") != ECONOMIC_KIND:
        raise InvalidRequest("not a typed economic run")
    try:
        settings = EconomicSettings.model_validate(record.config["settings"])
        if (
            settings.seed != record.seed
            or record.config.get("result_database") != "world/market.sqlite3"
        ):
            raise ValueError("registered economic settings differ")
        return settings
    except (ValidationError, KeyError, ValueError) as exc:
        raise InvalidRequest("invalid typed economic settings") from exc


def economic_worker_spec(record: RunRecord) -> WorkerSpec:
    settings = settings_for(record)
    budget = settings.budget()
    args = [
        sys.executable, "-IB", "-X", "utf8", "-m", "marketworld.scenarios.economic_trial",
        "--output", "world", "--profile", settings.profile, "--scenario", settings.scenario,
        "--seed", str(settings.seed), "--background-group-traders",
        str(settings.background_group_traders), "--maker-depth-multiplier",
        str(settings.maker_depth_multiplier), "--maker-policy", settings.maker_policy,
        "--liquidity-profile", settings.liquidity_profile, "--history-mode", settings.history_mode,
        "--range-codec", settings.range_codec, "--timing-mode", settings.timing_mode,
        "--max-wall-seconds", str(budget.wall_seconds), "--max-rss-mib", str(settings.max_rss_mib),
        "--max-workspace-mib", str(settings.max_workspace_mib),
    ]
    if settings.decision_timeout_seconds is not None:
        args += ["--decision-timeout", str(settings.decision_timeout_seconds)]
    if settings.public_information_http:
        args += ["--public-info-http"]
    if settings.public_statements_http:
        args += ["--public-statements-http"]
    if settings.entrant == "http":
        args += ["--http-entrant-session", SESSION_NAME,
                 "--http-ready-timeout", str(settings.http_ready_timeout_seconds)]
    return WorkerSpec(
        command=tuple(args), timeout_seconds=budget.wall_seconds + 30,
        limits=ResourceLimits(rss_bytes=budget.rss_bytes, workspace_bytes=budget.workspace_bytes),
    )


def economic_session(registry: RunRegistry, run_id: str) -> dict[str, Any]:
    record = registry.get(run_id)
    settings = settings_for(record)
    if settings.entrant != "http" or record.state is not RunState.RUNNING:
        raise InvalidRequest("no active HTTP economic entrant session")
    try:
        root = registry.runs_dir.resolve() / run_id
        file = root / SESSION_NAME
        if file.is_symlink() or file.resolve().parent != root:
            raise ValueError("invalid session location")
        with file.open("rb") as stream:
            data = stream.read(4097)
        if len(data) > 4096:
            raise ValueError("invalid session size")
        session = json.loads(data)
        if not isinstance(session, dict):
            raise ValueError("invalid session object")
        url = urlsplit(session["url"])
        token = session["entrant_token"]
        if (
            url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port
            or not isinstance(token, str) or not 32 <= len(token) <= 128
            or not token.isascii()
        ):
            raise ValueError("invalid loopback session")
        return session
    except (ArtifactError, ValueError, OSError, KeyError, TypeError) as exc:
        raise InvalidRequest("HTTP entrant session not ready") from exc


class LiveQuote(BaseModel):
    """Public instrument state only; reject additional or private fields."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    instrument_id: str
    name: str
    revision: int
    best_bid: list[int] | None
    best_ask: list[int] | None
    last_price_ticks: int | None
    open_price_ticks: int | None
    high_price_ticks: int | None
    low_price_ticks: int | None
    cumulative_volume: int
    cumulative_turnover_minor: int
    last_trade_tick: int | None
    trading_halted: bool
    halt_reason: str | None

    @model_validator(mode="after")
    def validate_quote(self) -> LiveQuote:
        if not self.instrument_id or len(self.instrument_id) > 128 or len(self.name) > 128:
            raise ValueError("invalid quote identity")
        for levels in (self.best_bid, self.best_ask):
            if levels is not None and (len(levels) != 2 or any(
                not 0 < value < 2**63 for value in levels
            )):
                raise ValueError("invalid top of book")
        for ticks in (
            self.last_price_ticks, self.open_price_ticks, self.high_price_ticks,
            self.low_price_ticks,
        ):
            if ticks is not None and not 0 < ticks < 2**63:
                raise ValueError("invalid quoted price")
        if (
            not 0 <= self.revision < 2**63
            or not 0 <= self.cumulative_volume < 2**63
            or not 0 <= self.cumulative_turnover_minor < 2**63
            or (self.last_trade_tick is not None and self.last_trade_tick < 0)
        ):
            raise ValueError("invalid quoted counters")
        return self


class LiveMarketWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    market_window: Annotated[int, Field(ge=1, le=720)]
    logical_tick: Annotated[int, Field(ge=1, le=840)]
    market_revision: Annotated[int, Field(ge=0)]
    quotes: Annotated[list[LiveQuote], Field(min_length=5, max_length=20)]


def economic_market(
    registry: RunRegistry, run_id: str, after_window: int = 0,
) -> dict[str, Any]:
    """Read the latest complete public cohort without scanning live history or DB.

    Unfinished or failed runs expose diagnostic quotes, never certified scores.
    A completed run must open a hash-verified artifact. The bounded reader can
    return an earlier complete row while a writer is publishing the next one.
    """
    record = registry.get(run_id)
    settings = settings_for(record)
    if settings.timing_mode != "paced-intraday":
        raise InvalidRequest("live market tape requires intraday cadence")
    if type(after_window) is not int or not 0 <= after_window <= 720:
        raise InvalidRequest("market cursor outside formal cadence")
    result: dict[str, Any] = {
        "run_id": record.run_id, "run_state": record.state.value,
        "market_windows": 720, "decision_windows": 180,
        "market_period_seconds": 5, "latest_window": 0,
        "verified_completed_artifact": False, "snapshot": None,
    }
    try:
        root = registry.runs_dir.resolve() / record.run_id
        parent = root / "world"
        tape = parent / "public-market-tape.jsonl"
        if parent.is_symlink() or tape.is_symlink() or tape.resolve().parent != parent:
            raise ValueError("invalid market tape location")
        if record.state is RunState.COMPLETED:
            tape = ArtifactManager(registry).open_artifact(run_id, "world/public-market-tape.jsonl")
            result["verified_completed_artifact"] = True
        elif not tape.exists():
            return result
        with tape.open("rb") as stream:
            stream.seek(0, 2)
            size = stream.tell()
            # Last complete newline plus one preceding full row can fit in
            # this fixed bound, even if the newest row is only partly written.
            start = max(0, size - (2 * MAX_TAPE_ROW + 2))
            stream.seek(start)
            tail = stream.read(size - start)
        ending = tail.rfind(b"\n")
        if ending < 0:
            if size > MAX_TAPE_ROW:
                raise ValueError("oversized partial tape row")
            return result
        beginning = tail.rfind(b"\n", 0, ending)
        if beginning < 0 and start:
            raise ValueError("oversized complete tape row")
        line = tail[beginning + 1:ending]
        if not line or len(line) > MAX_TAPE_ROW:
            raise ValueError("invalid complete tape row size")
        snapshot = LiveMarketWindow.model_validate_json(line)
        expected_symbols = {f"F{i+1:02}" for i in range(settings.world_config().firms)}
        expected_offset = 120 if settings.history_mode == "continuous-v1" else 0
        if (
            snapshot.logical_tick != expected_offset + snapshot.market_window
            or {q.instrument_id for q in snapshot.quotes} != expected_symbols
            or len(snapshot.quotes) != len(expected_symbols)
            or any(q.revision != snapshot.market_revision or (
                q.last_trade_tick is not None and q.last_trade_tick > snapshot.logical_tick
            ) for q in snapshot.quotes)
            or record.state is RunState.COMPLETED and snapshot.market_window != 720
        ):
            raise ValueError("market cohort does not match the registered run")
        result["latest_window"] = snapshot.market_window
        if after_window < snapshot.market_window:
            result["snapshot"] = snapshot.model_dump(mode="json")
        return result
    except (ArtifactError, OSError, ValueError, TypeError) as exc:
        raise InvalidRequest("public market tape unavailable or invalid") from exc


def evaluate_economic(registry: RunRegistry, run_id: str) -> dict[str, Any]:
    """Replay the typed world; generic full-curve scoring is not substituted."""
    from marketworld.scenarios.economic_trial import _canonical, _replay

    record = registry.get(run_id)
    settings = settings_for(record)
    if record.state is not RunState.COMPLETED:
        raise InvalidRequest("economic evaluation requires completed run")
    artifacts = ArtifactManager(registry)
    try:
        report_path = artifacts.open_artifact(run_id, "world/report.json")
        with report_path.open("rb") as stream:
            raw = stream.read(8 * MIB + 1)
        if len(raw) > 8 * MIB:
            raise ValueError("report exceeds budget")
        report_hash = sha256(raw).hexdigest()
        report = json.loads(raw)
        config_path = artifacts.open_artifact(run_id, "world/world-config.json")
        if json.loads(config_path.read_text(encoding="utf-8")) != asdict(settings.world_config()):
            raise ValueError("world configuration differs")
        world = generate_world(settings.world_config())
        public_digest = sha256(_canonical({
            "history": [asdict(view) for view in world.history],
            "trading": [asdict(view) for view in world.trading],
        })).hexdigest()
        timing = TrialTiming(settings.timing_mode, settings.decision_timeout_seconds)
        if (
            report["status"] != "completed" or report["recovery_verified"] is not True
            or report["history_mode"] != settings.history_mode
            or report["liquidity_profile"] != settings.liquidity_profile
            or report["maker_policy"] != settings.maker_policy
            or report["maker_depth_multiplier"] != settings.maker_depth_multiplier
            or report["decision_windows"] != (
                world.config.trading_days * world.config.windows_per_day // timing.decision_stride
            )
            or report["public_projection_sha256"] != public_digest
        ):
            raise ValueError("report settings or state differ")
        expected_transport = (
            "http" if settings.entrant == "http" else
            "process" if timing.externally_budgeted else "in-process"
        )
        expected_deadline = timing.decision_budget_seconds or (
            30.0 if expected_transport == "http" else None
        )
        if (
            report["timing"]["mode"] != settings.timing_mode
            or report["timing"]["transport"] != expected_transport
            or report["timing"]["decision_budget_seconds"] != expected_deadline
            or (report["public_information_http"] is not None) != settings.public_information_http
        ):
            raise ValueError("economic timing or information policy differs")
        if settings.public_statements_http:
            projector = FinancialStatementProjector(world)
            statement_digest = sha256()
            statement_count = 0
            for public in (*world.history, *world.trading):
                statements = projector.release(public)
                statement_count += len(statements)
                statement_digest.update(statement_release_bytes(public, statements))
            summary = report["public_information_http"]
            if (
                summary["published_financial_statements"] != statement_count
                or summary["financial_statement_release_sha256"] != statement_digest.hexdigest()
            ):
                raise ValueError("financial statement projection differs")
        tape_digest = None
        if timing.mode == "paced-intraday":
            if report["market_windows"] != len(world.trading):
                raise ValueError("intraday market window count differs")
            tape = artifacts.open_artifact(run_id, "world/public-market-tape.jsonl")
            with tape.open("rb") as stream:
                tape_digest = file_digest(stream, "sha256").hexdigest()
            if tape_digest != report["market_quote_tape_sha256"]:
                raise ValueError("intraday market tape digest differs")
        database = artifacts.open_artifact(run_id, "world/market.sqlite3")
        with database.open("rb") as stream:
            database_hash = file_digest(stream, "sha256").hexdigest()
        replay = _replay(
            database,
            world, settings.maker_depth_multiplier, report,
            settings.liquidity_profile, history_mode=settings.history_mode,
            expected_history=report.get("traded_prehistory")
            if settings.history_mode == "continuous-v1" else None,
            expected_market_tape_sha256=tape_digest,
        )
        expected = (
            report["state_fingerprint"], report["independent_metrics"],
            report["evaluation_error"], report["terminal_liquidation"],
        )
        if json.dumps(replay, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise ValueError("independent economic replay differs")
        with database.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != database_hash:
                raise ValueError("economic database changed during verification")
        with report_path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != report_hash:
                raise ValueError("economic report changed during verification")
        return {
            "run_id": run_id, "state_fingerprint": replay[0],
            "independent_metrics": replay[1], "evaluation_error": replay[2],
            "terminal_liquidation": replay[3],
            "formal_tick_offset": report["formal_tick_offset"],
            "database_sha256": database_hash, "report_sha256": report_hash,
            "worker_reported_storage": report["storage_profile"],
            "worker_reported_timing": report["timing"],
        }
    except (
        ArtifactError, StorageError, sqlite3.Error, OSError, ValueError, KeyError, TypeError,
    ) as exc:
        raise InvalidRequest("cannot independently verify economic result") from exc
