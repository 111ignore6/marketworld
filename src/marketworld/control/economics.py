"""Typed operator admission, supervision and independently verified economic scores."""

from __future__ import annotations

import json
import sqlite3
import sys
from dataclasses import asdict
from hashlib import file_digest, sha256
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from marketworld.control.artifacts import ArtifactError, ArtifactManager
from marketworld.control.economic_progress import PROGRESS_ENV
from marketworld.control.registry import InvalidRequest, RunRecord, RunRegistry, RunState
from marketworld.control.resources import ResourceLimits
from marketworld.control.worker import WorkerSpec
from marketworld.evaluation.liquidation import TerminalLiquidation
from marketworld.evaluation.metrics import EvaluationResult
from marketworld.scenarios.background_market import (
    DEFAULT_BACKGROUND_ROLE_ALLOCATION,
    DEFAULT_MAKER_QUOTE_ANCHOR,
    DEFAULT_WILLINGNESS_POLICY,
)
from marketworld.scenarios.economic_world import Scenario, WorldConfig, generate_world
from marketworld.scenarios.financial_statements import (
    STATEMENT_VERSION,
    FinancialStatementProjector,
    statement_release_bytes,
)
from marketworld.scenarios.intraday_audit import MAX_TAPE_ROW
from marketworld.scenarios.network_statements import (
    NETWORK_STATEMENT_VERSION,
    NetworkStatementProjector,
)
from marketworld.scenarios.network_world import WORLD_MODEL as NETWORK_MODEL
from marketworld.scenarios.network_world import (
    NetworkWorld,
    generate_network_world,
    verify_network_ledger,
)
from marketworld.scenarios.pacing import TimingMode, TrialTiming
from marketworld.scenarios.traded_history import HistoryMode
from marketworld.storage.sqlite import StorageError

if TYPE_CHECKING:
    from marketworld.scenarios.economic_trial import TrialBudget

ECONOMIC_KIND = "economic-v1"
MIB = 1024 * 1024
SESSION_NAME = "operator-session.private.json"
NETWORK_LEDGER_NAME = "private-network-ledger.jsonl"
MAX_NETWORK_LEDGER_BYTES = 256 * MIB
MAX_MARKET_TAPE_BYTES = 720 * (MAX_TAPE_ROW + 1)
DEFAULT_WORLD_MODEL = "economic-world-v1"
LEGACY_BACKGROUND_GROUP_TRADERS = 16
DEFAULT_BACKGROUND_GROUP_TRADERS = 64
SETTINGS_DEFAULTS_VERSION = "group64-v1"
SETTINGS_DEFAULTS_KEY = "economic_settings_defaults"
PROFILES = {
    "phase4": (12, 50, 30), "standard": (20, 100, 30),
    "pressure": (50, 500, 60), "extreme": (100, 1000, 60),
}


class EconomicSettings(BaseModel):
    """No unrestricted command strings or operator artifact paths in this API."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    profile: Literal["phase4", "standard", "pressure", "extreme"] = "standard"
    scenario: Scenario = "normal"
    world_model: Literal["economic-world-v1", "economic-network-accounting-v2"] = (
        "economic-world-v1"
    )
    seed: Annotated[int, Field(ge=0, le=2**63 - 1)]
    entrant: Literal["cash", "http"] = "cash"
    background_group_traders: Annotated[int, Field(ge=1, le=64)] = DEFAULT_BACKGROUND_GROUP_TRADERS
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


class EconomicSessionView(BaseModel):
    """Scoped authenticated participant handoff; no operator credential."""

    protocol: Literal["marketworld-economic-window-v1"]
    url: str
    entrant_token: str
    readiness_timeout_seconds: float | None = None


class NetworkAccountingEvaluation(BaseModel):
    """Recomputed aggregate only, never raw firm rows, seed, or credentials."""

    model_config = ConfigDict(extra="forbid", strict=True)
    days: int
    firms: int
    initial_money_minor: int
    final_money_minor: int
    opening_external_cash_minor: int
    closing_external_cash_minor: int
    intercompany_paid_minor: int
    final_paid_minor: int
    service_paid_minor: int
    internal_shipped_units: int
    final_consumed_units: int
    produced_units: int
    ledger_sha256: str
    independent_recovery_verified: Literal[True]


class EconomicEvaluationView(BaseModel):
    """Independent score and worker-recorded diagnostic metadata."""

    run_id: str
    state_fingerprint: str
    independent_metrics: EvaluationResult | None
    evaluation_error: str | None
    terminal_liquidation: TerminalLiquidation
    formal_tick_offset: int
    database_sha256: str
    report_sha256: str
    worker_reported_storage: dict[str, int | float | None]
    worker_reported_timing: dict[str, Any]
    world_model: Literal["economic-network-accounting-v2"] | None = None
    network_accounting: NetworkAccountingEvaluation | None = None
    market_windows: int | None = None
    decision_windows: int | None = None
    market_quote_tape_sha256: str | None = None


def register_economic(
    registry: RunRegistry, *, request_id: str, settings: EconomicSettings,
    label: str | None = None,
) -> RunRecord:
    # Persist the version of implicit defaults for *new* registrations.
    # Old registrations used 16 and did not record a version or field-set
    # metadata. On replay, apply the old omission rule, not the old row's
    # chosen group: an old explicit 64 + omitted retry used to conflict.
    existing = registry.get_by_request(request_id)
    legacy = False
    if existing is not None and existing.config.get("kind") == ECONOMIC_KIND:
        version = existing.config.get(SETTINGS_DEFAULTS_KEY)
        if SETTINGS_DEFAULTS_KEY not in existing.config:
            legacy = True
        elif version != SETTINGS_DEFAULTS_VERSION:
            raise InvalidRequest("unknown economic settings defaults version")
    stored_settings = settings.model_dump(mode="json")
    if legacy and "background_group_traders" not in settings.model_fields_set:
        stored_settings["background_group_traders"] = LEGACY_BACKGROUND_GROUP_TRADERS
    if settings.world_model == DEFAULT_WORLD_MODEL:
        # Preserve historical v1 registration/config identity and idempotency.
        stored_settings.pop("world_model")
    return registry.create(
        request_id=request_id, label=label, seed=settings.seed,
        config={"kind": ECONOMIC_KIND, "settings": stored_settings,
                "result_database": "world/market.sqlite3",
                **({SETTINGS_DEFAULTS_KEY: SETTINGS_DEFAULTS_VERSION} if not legacy else {})},
    )


def settings_for(record: RunRecord) -> EconomicSettings:
    if record.config.get("kind") != ECONOMIC_KIND:
        raise InvalidRequest("not a typed economic run")
    try:
        raw = record.config["settings"]
        version = record.config.get(SETTINGS_DEFAULTS_KEY)
        if not isinstance(raw, dict):
            raise ValueError("invalid persisted economic settings")
        if SETTINGS_DEFAULTS_KEY not in record.config:
            # Old persisted defaults must never be reinterpreted by the
            # current request schema, including incomplete legacy records.
            raw = {"background_group_traders": LEGACY_BACKGROUND_GROUP_TRADERS, **raw}
        elif version != SETTINGS_DEFAULTS_VERSION or "background_group_traders" not in raw:
            raise ValueError("invalid economic settings defaults version or resolved group")
        settings = EconomicSettings.model_validate(raw)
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
    if settings.world_model != DEFAULT_WORLD_MODEL:
        args += ["--world-model", settings.world_model]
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
        command=tuple(args), environment={PROGRESS_ENV: "1"},
        timeout_seconds=budget.wall_seconds + 30,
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


def _private_network_ledger(registry: RunRegistry, record: RunRecord) -> Path:
    """Read an exclusively operator-local evidence file, not an artifact endpoint."""
    run_root = registry.runs_dir.resolve() / record.run_id
    root = Path(record.workspace)
    world = run_root / "world"
    ledger = world / NETWORK_LEDGER_NAME
    if (
        root.resolve(strict=True) != run_root or root.is_symlink() or root.is_junction()
        or world.is_symlink() or world.is_junction() or ledger.is_symlink()
        or ledger.resolve(strict=True) != ledger or not ledger.is_file()
        or not 0 < ledger.stat().st_size <= MAX_NETWORK_LEDGER_BYTES
    ):
        raise ValueError("invalid operator-private network evidence path or size")
    return ledger


def _bounded_digest(path: Path, limit: int) -> str:
    digest = sha256()
    used = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(MIB), b""):
            used += len(chunk)
            if used > limit:
                raise ValueError("operator evidence exceeds byte budget")
            digest.update(chunk)
    return digest.hexdigest()


def _ledger_digest(path: Path) -> str:
    return _bounded_digest(path, MAX_NETWORK_LEDGER_BYTES)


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
        if (not self.instrument_id or len(self.instrument_id) > 128 or len(self.name) > 128
                or (self.halt_reason is not None and len(self.halt_reason) > 1024)):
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


class LiveMarketView(BaseModel):
    """Bounded last public cohort, not a substitute for independent evaluation."""

    model_config = ConfigDict(extra="forbid")
    run_id: str
    run_state: str
    market_windows: int
    decision_windows: int
    market_period_seconds: int
    latest_window: int
    verified_completed_artifact: bool
    snapshot: LiveMarketWindow | None


def economic_market(
    registry: RunRegistry, run_id: str, after_window: int = 0,
) -> dict[str, Any]:
    """Read the latest complete public cohort without scanning live history or DB.

    Unfinished or failed runs expose diagnostic quotes, never certified scores.
    A completed run must match its committed report tape digest. The bounded reader can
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
        committed_tape_digest = None
        root = registry.runs_dir.resolve() / record.run_id
        parent = root / "world"
        tape = parent / "public-market-tape.jsonl"
        if (
            Path(record.workspace).resolve(strict=True) != root
            or parent.is_symlink() or parent.is_junction()
            or tape.is_symlink() or tape.resolve().parent != parent
        ):
            raise ValueError("invalid market tape location")
        if record.state is RunState.COMPLETED:
            artifacts = ArtifactManager(registry)
            tape = artifacts.open_artifact(run_id, "world/public-market-tape.jsonl")
            report_file = artifacts.open_artifact(run_id, "world/report.json")
            with report_file.open("rb") as report_stream:
                report_bytes = report_stream.read(8 * MIB + 1)
            if len(report_bytes) > 8 * MIB:
                raise ValueError("completed report exceeds byte budget")
            report = json.loads(report_bytes)
            if not isinstance(report, dict):
                raise ValueError("completed economic report must be an object")
            if (
                report.get("status") != "completed" or report.get("recovery_verified") is not True
                or report.get("market_windows") != 720 or report.get("decision_windows") != 180
                or _bounded_digest(tape, MAX_MARKET_TAPE_BYTES)
                != report.get("market_quote_tape_sha256")
            ):
                raise ValueError("completed market tape commitment differs")
            committed_tape_digest = report["market_quote_tape_sha256"]
            result["verified_completed_artifact"] = True
        elif not tape.exists():
            return result
        with tape.open("rb") as stream:
            stream.seek(0, 2)
            size = stream.tell()
            if size > MAX_MARKET_TAPE_BYTES:
                raise ValueError("market tape exceeds byte budget")
            # Last complete newline plus one preceding full row can fit in
            # this fixed bound, even if the newest row is only partly written.
            start = max(0, size - (2 * MAX_TAPE_ROW + 2))
            stream.seek(start)
            tail = stream.read(size - start)
        ending = tail.rfind(b"\n")
        if record.state is RunState.COMPLETED and ending != len(tail) - 1:
            raise ValueError("completed market tape has a partial tail")
        if ending < 0:
            if record.state is RunState.COMPLETED:
                raise ValueError("completed market tape is empty")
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
        if committed_tape_digest is not None and (
            _bounded_digest(tape, MAX_MARKET_TAPE_BYTES) != committed_tape_digest
        ):
            raise ValueError("completed market tape changed during read")
        result["latest_window"] = snapshot.market_window
        if after_window < snapshot.market_window:
            result["snapshot"] = snapshot.model_dump(mode="json")
        return result
    except (ArtifactError, OSError, ValueError, TypeError) as exc:
        raise InvalidRequest("public market tape unavailable or invalid") from exc


def _reject_research_report(report: dict[str, Any]) -> None:
    """Fail before replay or score reconstruction for noncompetitive experiment evidence."""
    if report.get("research_only") is True or report.get("score_eligible") is False:
        raise ValueError("research-only trial evidence is not a typed control result")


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
        _reject_research_report(report)
        if any(name.startswith("research_") for name in report):
            raise ValueError("standalone research evidence is not a typed control result")
        if "experimental_terminal_copy_seal" in report or "terminal_copy_seal" in report:
            raise ValueError("standalone terminal copy evidence is not a typed control result")
        config_path = artifacts.open_artifact(run_id, "world/world-config.json")
        if json.loads(config_path.read_text(encoding="utf-8")) != asdict(settings.world_config()):
            raise ValueError("world configuration differs")
        world = (
            generate_network_world(settings.world_config())
            if settings.world_model == NETWORK_MODEL else generate_world(settings.world_config())
        )
        network_result = None
        ledger_path = None
        if isinstance(world, NetworkWorld):
            if report.get("world_model") != NETWORK_MODEL:
                raise ValueError("economic world version differs")
            ledger_path = _private_network_ledger(registry, record)
            ledger_hash, world = verify_network_ledger(world, ledger_path)
            network_result = {
                **world.summary, "ledger_sha256": ledger_hash,
                "independent_recovery_verified": True,
            }
            if _canonical(report.get("network_accounting")) != _canonical(network_result):
                raise ValueError("network accounting report differs from independent replay")
        elif (
            report.get("world_model", DEFAULT_WORLD_MODEL) != DEFAULT_WORLD_MODEL
            or "network_accounting" in report
        ):
            raise ValueError("incompatible network accounting in v1 result")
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
            # Research-only policies are never compatible with an existing
            # registered baseline configuration. Historical reports predate this key.
            or report.get("maker_quote_anchor_policy", DEFAULT_MAKER_QUOTE_ANCHOR)
            != DEFAULT_MAKER_QUOTE_ANCHOR
            or report.get("background_role_allocation_policy", DEFAULT_BACKGROUND_ROLE_ALLOCATION)
            != DEFAULT_BACKGROUND_ROLE_ALLOCATION
            or report.get("willingness_policy", DEFAULT_WILLINGNESS_POLICY)
            != DEFAULT_WILLINGNESS_POLICY
            or report["maker_depth_multiplier"] != settings.maker_depth_multiplier
            or type(report.get("background_group_traders")) is not int
            or report["background_group_traders"] != settings.background_group_traders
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
            projector = (
                NetworkStatementProjector(world) if isinstance(world, NetworkWorld)
                else FinancialStatementProjector(world)
            )
            statement_digest = sha256()
            statement_count = 0
            for public in (*world.history, *world.trading):
                statements = projector.release(public)
                statement_count += len(statements)
                statement_digest.update(statement_release_bytes(public, statements))
            summary = report["public_information_http"]
            if (
                summary.get("financial_statement_version", STATEMENT_VERSION) != (
                    NETWORK_STATEMENT_VERSION if isinstance(world, NetworkWorld)
                    else STATEMENT_VERSION
                )
                or summary["published_financial_statements"] != statement_count
                or summary["financial_statement_release_sha256"] != statement_digest.hexdigest()
            ):
                raise ValueError("financial statement projection differs")
        tape_digest = None
        tape = None
        if timing.mode == "paced-intraday":
            if report["market_windows"] != len(world.trading):
                raise ValueError("intraday market window count differs")
            tape = artifacts.open_artifact(run_id, "world/public-market-tape.jsonl")
            tape_digest = _bounded_digest(tape, MAX_MARKET_TAPE_BYTES)
            if tape_digest != report["market_quote_tape_sha256"]:
                raise ValueError("intraday market tape digest differs")
        elif "market_windows" in report or "market_quote_tape_sha256" in report:
            raise ValueError("intraday evidence cannot be admitted as original cadence")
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
        if ledger_path is not None and (
            network_result is None or _ledger_digest(ledger_path) != network_result["ledger_sha256"]
        ):
            raise ValueError("network ledger changed during independent verification")
        if tape is not None and _bounded_digest(tape, MAX_MARKET_TAPE_BYTES) != tape_digest:
            raise ValueError("market tape changed during independent verification")
        return {
            **({"market_windows": len(world.trading),
                "decision_windows": report["decision_windows"],
                "market_quote_tape_sha256": tape_digest} if tape_digest is not None else {}),
            **({"world_model": NETWORK_MODEL, "network_accounting": network_result}
               if network_result is not None else {}),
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
