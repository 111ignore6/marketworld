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
from marketworld.control.registry import InvalidRequest, RunRecord, RunRegistry, RunState
from marketworld.control.resources import ResourceLimits
from marketworld.control.worker import WorkerSpec
from marketworld.evaluation.liquidation import TerminalLiquidation
from marketworld.evaluation.metrics import EvaluationResult
from marketworld.scenarios.economic_world import Scenario, WorldConfig, generate_world
from marketworld.scenarios.financial_statements import (
    STATEMENT_VERSION,
    FinancialStatementProjector,
    statement_release_bytes,
)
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
DEFAULT_WORLD_MODEL = "economic-world-v1"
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


def register_economic(
    registry: RunRegistry, *, request_id: str, settings: EconomicSettings,
    label: str | None = None,
) -> RunRecord:
    stored_settings = settings.model_dump(mode="json")
    if settings.world_model == DEFAULT_WORLD_MODEL:
        # Preserve historical v1 registration/config identity and idempotency.
        stored_settings.pop("world_model")
    return registry.create(
        request_id=request_id, label=label, seed=settings.seed,
        config={"kind": ECONOMIC_KIND, "settings": stored_settings,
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


def _ledger_digest(path: Path) -> str:
    digest = sha256()
    used = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(MIB), b""):
            used += len(chunk)
            if used > MAX_NETWORK_LEDGER_BYTES:
                raise ValueError("network ledger exceeds evidence budget")
            digest.update(chunk)
    return digest.hexdigest()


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
        if (
            report["status"] != "completed" or report["recovery_verified"] is not True
            or report["history_mode"] != settings.history_mode
            or report["liquidity_profile"] != settings.liquidity_profile
            or report["maker_policy"] != settings.maker_policy
            or report["maker_depth_multiplier"] != settings.maker_depth_multiplier
            or report["decision_windows"] != (
                world.config.trading_days * world.config.windows_per_day
            )
            or report["public_projection_sha256"] != public_digest
        ):
            raise ValueError("report settings or state differ")
        timing = TrialTiming(settings.timing_mode, settings.decision_timeout_seconds)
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
        database = artifacts.open_artifact(run_id, "world/market.sqlite3")
        with database.open("rb") as stream:
            database_hash = file_digest(stream, "sha256").hexdigest()
        replay = _replay(
            database,
            world, settings.maker_depth_multiplier, report,
            settings.liquidity_profile, history_mode=settings.history_mode,
            expected_history=report.get("traded_prehistory")
            if settings.history_mode == "continuous-v1" else None,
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
        return {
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
