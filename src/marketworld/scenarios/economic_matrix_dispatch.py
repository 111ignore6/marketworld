"""Bounded operator execution and independent paired economic evidence aggregation."""
from __future__ import annotations

import argparse
import inspect
import json
import math
import os
import statistics
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import Any, Final

from marketworld.evaluation.economic_dimensions import economic_dimensions
from marketworld.scenarios.background_market import (
    DEFAULT_BACKGROUND_ROLE_ALLOCATION,
    DEFAULT_MAKER_QUOTE_ANCHOR,
    DEFAULT_WILLINGNESS_POLICY,
)
from marketworld.scenarios.baseline_matrix import MAX_PAIRED_SEEDS, SCENARIOS, STRATEGIES
from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_trial import (
    MIB,
    PROTOCOL,
    TrialBudget,
    _replay,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import WorldConfig, generate_world
from marketworld.scenarios.process_decider import ProcessDecider

MAX_DISPATCH_TRIALS: Final = 14
MAX_PLAN_BYTES: Final = 8 * MIB
MAX_ARTIFACT_BYTES: Final = MIB
REFERENCE_HISTORY: Final = "120 actual economic days; public reference marks, not traded OHLC"
CONTINUOUS_HISTORY: Final = (
    "120 continuous predecessor exchange days, matched OHLCV; no account reset"
)
EQUITY_METRICS: Final = (
    "total_return", "maximum_drawdown", "period_volatility",
    "downside_deviation", "positive_period_ratio",
)
LIQUIDITY_METRICS: Final = ("full_liquidation_return", "marked_inventory_executable_fraction")
STATUSES = ("scored", "unscored", "failed", "missing", "invalid_evidence")


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _read(path: Path, limit: int = MAX_PLAN_BYTES) -> dict[str, Any]:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("JSON evidence exceeds byte budget")
    value = json.loads(data, object_pairs_hook=_unique_object)
    if not isinstance(value, dict):
        raise ValueError("invalid JSON evidence object")
    return value


def _write_new(path: Path, value: object) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def _hash_file(path: Path, limit: int | None = None) -> str:
    if not path.is_file() or path.is_symlink():
        raise ValueError("evidence is not a regular local file")
    digest = sha256()
    total = 0
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            total += len(block)
            if limit is not None and total > limit:
                raise ValueError("artifact exceeds byte budget")
            digest.update(block)
    return digest.hexdigest()


def _keys(value: Any, expected: set[str]) -> None:
    if not isinstance(value, dict) or set(value) != expected:
        raise ValueError("invalid committed object fields")


def _int(value: Any, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid committed integer")
    return value


def _absolute_name(value: str) -> bool:
    return "\x00" not in value and any(
        p.is_absolute() and ".." not in p.parts
        for p in (PurePosixPath(value), PureWindowsPath(value))
    )


@dataclass(frozen=True)
class MatrixPlan:
    digest: str
    artifact: Path
    artifact_hash: str
    settings: dict[str, Any]
    trials: tuple[dict[str, Any], ...]
    paired_seed_count: int


def _settings(data: Any, plan_version: int) -> dict[str, Any]:
    fields = {
        "background_group_traders", "maker_depth_multiplier", "maker_policy",
        "enable_public_sentiment", "compact_terminal_storage", "range_codec",
        "decision_timeout_seconds", "max_wall_seconds", "max_rss_mib", "max_workspace_mib",
    }
    if plan_version >= 2:
        fields.add("liquidity_profile")
    if plan_version == 3:
        fields.add("history_mode")
    _keys(data, fields)
    _int(data["background_group_traders"], 1, 64)
    _int(data["maker_depth_multiplier"], 1, 16)
    _int(data["decision_timeout_seconds"], 1, 3600)
    _int(data["max_wall_seconds"], 1, 3600)
    _int(data["max_rss_mib"], 1, 4096)
    _int(data["max_workspace_mib"], 1, 4096)
    if (
        data["maker_policy"] not in ("legacy", "inventory-v1")
        or data["range_codec"] not in ("zstd-3", "zstd-5", "zstd-9", "zstd-19")
        or data["decision_timeout_seconds"] > data["max_wall_seconds"]
        or type(data["enable_public_sentiment"]) is not bool
        or type(data["compact_terminal_storage"]) is not bool
    ):
        raise ValueError("invalid committed trial settings")
    profile = data.get("liquidity_profile", "legacy")
    if (plan_version == 2 and profile != "notional-v1") or profile not in (
        "legacy", "notional-v1",
    ) or (profile == "notional-v1" and (
        data["maker_policy"] != "inventory-v1"
        or data["maker_depth_multiplier"] != 1
    )):
        raise ValueError("invalid v2 finite liquidity commitment")
    history = data.get("history_mode", "reference")
    if plan_version == 3 and history != "continuous-v1":
        raise ValueError("invalid v3 continuous history commitment")
    return {**data, "liquidity_profile": profile, "history_mode": history}


def load_matrix_plan(
    path: Path, expected_digest: str, *, verify_source: bool = True,
) -> MatrixPlan:
    """Admit complete planner commitment. Archived aggregation uses frozen artifact."""
    data = _read(path)
    _keys(data, {
        "plan_version", "protocol", "scope", "pairing_basis", "scenarios", "strategies",
        "paired_seed_count", "trial_count", "trial_settings", "trials", "plan_sha256",
    })
    digest = sha256(_canonical({k: v for k, v in data.items() if k != "plan_sha256"})).hexdigest()
    if (
        data["plan_sha256"] != digest or expected_digest != digest
        or type(data["plan_version"]) is not int or data["plan_version"] not in (1, 2, 3)
        or data["protocol"] != PROTOCOL
        or data["scope"] != "operator-private planning manifest, no execution or ranking"
        or data["pairing_basis"] != (
            "same scenario and private exogenous world seed; separate exchange"
        )
        or data["scenarios"] != list(SCENARIOS) or data["strategies"] != list(STRATEGIES)
    ):
        raise ValueError("matrix commitment differs")
    count = _int(data["paired_seed_count"], 1, MAX_PAIRED_SEEDS)
    expected_count = len(SCENARIOS) * len(STRATEGIES) * count
    trials = data["trials"]
    if (
        _int(data["trial_count"], 1, expected_count) != expected_count
        or not isinstance(trials, list) or len(trials) != expected_count
    ):
        raise ValueError("matrix trial catalog differs")
    settings = _settings(data["trial_settings"], data["plan_version"])
    artifact: Path | None = None
    artifact_hash: str | None = None
    interpreter: str | None = None
    shared_config: dict[str, Any] | None = None
    first_seeds: list[int] = []
    policy_seeds: set[int] = set()
    trial_index = 0
    for scenario in SCENARIOS:
        for index in range(count):
            pair = f"{scenario}-pair-{index + 1:02d}"
            pair_config: dict[str, Any] | None = None
            pair_seed: int | None = None
            for strategy in STRATEGIES:
                row = trials[trial_index]
                trial_index += 1
                _keys(row, {
                    "trial_id", "pair_id", "strategy", "world_config", "policy_seed",
                    "entrant_command", "entrant_sha256", "state",
                })
                if (
                    row["trial_id"] != f"{pair}-{strategy}" or row["pair_id"] != pair
                    or row["strategy"] != strategy or row["state"] != "planned"
                ):
                    raise ValueError("matrix trial identity differs")
                cfg = row["world_config"]
                if not isinstance(cfg, dict):
                    raise ValueError("invalid world config")
                try:
                    config = WorldConfig(**cfg)
                except (TypeError, ValueError):
                    raise ValueError("invalid world config") from None
                if _canonical(asdict(config)) != _canonical(cfg) or config.scenario != scenario:
                    raise ValueError("world config differs")
                if config.windows_per_day != 6:
                    raise ValueError("v1-v3 baseline plans require original six-window cadence")
                for field in (
                    "seed", "firms", "background_traders", "history_days", "trading_days",
                    "windows_per_day", "initial_participant_cash_minor", "fee_bps", "real_seconds",
                ):
                    _int(cfg[field], 0, 2**256 - 1)
                policy_seed = _int(row["policy_seed"], 0, 2**128 - 1)
                if policy_seed == config.seed:
                    raise ValueError("policy seed must not disclose the world seed")
                if pair_config is None:
                    pair_config, pair_seed = cfg, policy_seed
                    if scenario == SCENARIOS[0]:
                        if config.seed in first_seeds:
                            raise ValueError("duplicate world seed")
                        first_seeds.append(config.seed)
                    elif config.seed != first_seeds[index]:
                        raise ValueError("scenario paired seed differs")
                    if policy_seed in policy_seeds:
                        raise ValueError("duplicate pair policy seed")
                    policy_seeds.add(policy_seed)
                elif pair_config != cfg or pair_seed != policy_seed:
                    raise ValueError("paired strategy config differs")
                common = {k: v for k, v in cfg.items() if k not in ("seed", "scenario")}
                if shared_config is None:
                    shared_config = common
                elif shared_config != common:
                    raise ValueError("world profile differs across matrix")
                command = row["entrant_command"]
                if (
                    not isinstance(command, list) or len(command) != 8
                    or not all(isinstance(part, str) and part for part in command)
                    or command[1:3] != ["-I", "-S"]
                    or command[4:] != ["--strategy", strategy, "--policy-seed", str(policy_seed)]
                ):
                    raise ValueError("entrant command differs")
                source = Path(command[3])
                if not _absolute_name(command[3]) or (verify_source and (
                    not source.is_absolute() or source.is_symlink() or source.resolve() != source
                )):
                    raise ValueError("entrant artifact path differs")
                if command[0] != "python" and (
                    not _absolute_name(command[0]) or (verify_source
                    and Path(command[0]).resolve() != Path(sys.executable).resolve())
                ):
                    raise ValueError("unsupported committed Python interpreter")
                if artifact is None:
                    artifact, artifact_hash, interpreter = source, row["entrant_sha256"], command[0]
                    if (
                        not isinstance(artifact_hash, str) or len(artifact_hash) != 64
                        or any(c not in "0123456789abcdef" for c in artifact_hash)
                        or (verify_source and
                            _hash_file(source, MAX_ARTIFACT_BYTES) != artifact_hash)
                    ):
                        raise ValueError("entrant artifact hash differs")
                elif (source, row["entrant_sha256"], command[0]) != (
                    artifact, artifact_hash, interpreter,
                ):
                    raise ValueError("entrant artifact differs across matrix")
    assert artifact is not None and artifact_hash is not None
    return MatrixPlan(digest, artifact, artifact_hash, settings, tuple(trials), count)


def _budget(settings: dict[str, Any]) -> TrialBudget:
    return TrialBudget(
        settings["max_wall_seconds"], settings["max_rss_mib"] * MIB,
        settings["max_workspace_mib"] * MIB,
    )


def _root_file(root: Path, name: str) -> Path:
    path = root / name
    if path.is_symlink() or path.resolve().parent != root:
        raise ValueError("evidence path escaped its root")
    return path


def _validate_report(
    report: dict[str, Any], row: dict[str, Any], settings: dict[str, Any],
) -> str:
    if report.get("research_only") is True or report.get("score_eligible") is False:
        raise ValueError("research-only trial evidence cannot enter official matrix")
    if any(name.startswith("research_") for name in report):
        raise ValueError("standalone research evidence is not a matrix result")
    if any(name in report for name in (
        "checkpoint_layout", "experimental_checkpoint_cadence",
        "experimental_large_background_groups", "experimental_durability",
        "experimental_verified_count_fusion", "experimental_phase_progress",
        "experimental_terminal_copy_seal", "terminal_copy_seal",
    )):
        raise ValueError("uncommitted experimental storage settings")
    cfg = row["world_config"]
    expected = {
        "protocol": PROTOCOL, "storage_engine": "v14-lab", "scenario": cfg["scenario"],
        "companies": cfg["firms"], "background_traders": cfg["background_traders"],
        "background_group_traders": settings["background_group_traders"],
        "maker_depth_multiplier": settings["maker_depth_multiplier"],
        "maker_policy": settings["maker_policy"],
        "background_uses_public_sentiment": settings["enable_public_sentiment"],
        "trade_days": cfg["trading_days"],
        "decision_windows": cfg["trading_days"] * cfg["windows_per_day"],
        "range_codec": settings["range_codec"], "history_basis": (
            CONTINUOUS_HISTORY if settings["history_mode"] == "continuous-v1" else REFERENCE_HISTORY
        ),
        "paced": False, "observed_resource_budget": asdict(_budget(settings)),
    }
    if any(_canonical(report.get(k)) != _canonical(v) for k, v in expected.items()):
        raise ValueError("trial evidence settings differ")
    if report.get("maker_quote_anchor_policy", DEFAULT_MAKER_QUOTE_ANCHOR) != (
        DEFAULT_MAKER_QUOTE_ANCHOR
    ):
        raise ValueError("uncommitted experimental maker quote anchor")
    if report.get("background_role_allocation_policy", DEFAULT_BACKGROUND_ROLE_ALLOCATION) != (
        DEFAULT_BACKGROUND_ROLE_ALLOCATION
    ):
        raise ValueError("uncommitted experimental background role allocation")
    if report.get("willingness_policy", DEFAULT_WILLINGNESS_POLICY) != DEFAULT_WILLINGNESS_POLICY:
        raise ValueError("uncommitted experimental background willingness")
    if report.get("history_mode", "reference") != settings["history_mode"]:
        raise ValueError("trial history mode differs")
    if settings["history_mode"] == "continuous-v1" and (
        report.get("formal_tick_offset") != 120
        or not isinstance(report.get("traded_prehistory"), dict)
        or report["traded_prehistory"].get("recovery_verified") is not True
    ):
        raise ValueError("continuous prehistory is not independently verified")
    if report.get("liquidity_profile", "legacy") != settings["liquidity_profile"]:
        raise ValueError("trial liquidity profile differs")
    if report.get("public_information_http") is not None:
        raise ValueError("uncommitted external information interface")
    timing = report.get("timing")
    if timing is not None and (
        not isinstance(timing, dict) or timing.get("mode") != "fast-forward"
        or timing.get("external_decision_enforced") is not True
        or timing.get("transport") not in (None, "process")
        or timing.get("decision_budget_seconds") != settings["decision_timeout_seconds"]
    ):
        raise ValueError("trial decision timing differs")
    if (report.get("terminal_compaction") is not None) != settings["compact_terminal_storage"]:
        raise ValueError("trial compaction setting differs")
    if report.get("status") != "completed" or report.get("recovery_verified") is not True:
        raise ValueError("trial has no independently verified completion")
    return "scored" if report.get("independent_metrics") is not None else "unscored"


def _commitment(plan: MatrixPlan, selected: list[str]) -> dict[str, Any]:
    return {
        "dispatch_version": 1, "plan_sha256": plan.digest,
        "history_mode": plan.settings["history_mode"],
        "entrant_sha256": plan.artifact_hash, "selected_trial_ids": selected,
    }


def dispatch_matrix(
    plan: MatrixPlan, root: Path, *, pair_ids: Sequence[str], strategies: Sequence[str],
    max_trials: int,
) -> dict[str, Any]:
    """Run only explicitly selected arms in a fresh private workspace."""
    _int(max_trials, 1, MAX_DISPATCH_TRIALS)
    pairs = {row["pair_id"] for row in plan.trials}
    if (
        not pair_ids or len(set(pair_ids)) != len(pair_ids) or not set(pair_ids) <= pairs
        or not strategies or len(set(strategies)) != len(strategies)
        or not set(strategies) <= set(STRATEGIES)
    ):
        raise ValueError("invalid explicit trial selection")
    chosen = [row for row in plan.trials
              if row["pair_id"] in pair_ids and row["strategy"] in strategies]
    if not 1 <= len(chosen) <= max_trials:
        raise ValueError("selected trial count exceeds explicit dispatch bound")
    if _hash_file(plan.artifact, MAX_ARTIFACT_BYTES) != plan.artifact_hash:
        raise ValueError("entrant artifact changed")
    with plan.artifact.open("rb") as source:
        payload = source.read(MAX_ARTIFACT_BYTES + 1)
    if len(payload) > MAX_ARTIFACT_BYTES or sha256(payload).hexdigest() != plan.artifact_hash:
        raise ValueError("entrant artifact changed during admission")
    if root.is_symlink():
        raise ValueError("dispatch root must not be a symbolic link")
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    script = root / "entrant.py"
    with script.open("xb") as stream:
        stream.write(payload)
    _write_new(root / "dispatch-commitment.json", _commitment(
        plan, [row["trial_id"] for row in chosen],
    ))
    for row in chosen:
        trial_id = row["trial_id"]
        slot = _root_file(root, trial_id)
        slot.mkdir(exist_ok=False)
        trial = slot / "world"
        receipt: dict[str, Any] = {"trial_id": trial_id}
        try:
            if _hash_file(script, MAX_ARTIFACT_BYTES) != plan.artifact_hash:
                raise ValueError("frozen entrant artifact changed")
            cfg = WorldConfig(**row["world_config"])
            settings = plan.settings
            kwargs: dict[str, Any] = {
                "background_group_traders": settings["background_group_traders"],
                "budget": _budget(settings),
                "maker_depth_multiplier": settings["maker_depth_multiplier"],
                "maker_policy": settings["maker_policy"],
                "enable_public_sentiment": settings["enable_public_sentiment"],
                "compact_terminal_storage": settings["compact_terminal_storage"],
                "range_codec": settings["range_codec"],
                "liquidity_profile": settings["liquidity_profile"],
            }
            if "history_mode" in inspect.signature(run_economic_trial).parameters:
                kwargs["history_mode"] = settings["history_mode"]
            with TemporaryDirectory(prefix="economic-matrix-agent-") as directory:
                agent = Path(directory)
                agent_script = agent / "entrant.py"
                with agent_script.open("xb") as stream:
                    stream.write(payload)
                command = [
                    sys.executable, "-I", "-S", str(agent_script), "--strategy", row["strategy"],
                    "--policy-seed", str(row["policy_seed"]),
                ]
                with ProcessDecider(command, agent, settings["decision_timeout_seconds"],
                                    env=_agent_environment(agent, {})) as decide:
                    report = run_economic_trial(cfg, trial, decide, **kwargs)
                if _hash_file(agent_script, MAX_ARTIFACT_BYTES) != plan.artifact_hash:
                    raise ValueError("executed entrant artifact changed")
            state = _validate_report(report, row, settings)
            if _hash_file(script, MAX_ARTIFACT_BYTES) != plan.artifact_hash:
                raise ValueError("frozen entrant artifact changed")
            if _canonical(_read(trial / "report.json")) != _canonical(report):
                raise ValueError("completed trial report differs")
            receipt.update({
                "status": state, "database_sha256": _hash_file(
                    trial / "market.sqlite3", settings["max_workspace_mib"] * MIB,
                ),
                "report_sha256": _hash_file(trial / "report.json", MAX_PLAN_BYTES),
            })
        except Exception:  # noqa: BLE001 - retain failures without private messages
            receipt["status"] = "failed"
        _write_new(slot / "receipt.json", receipt)
    return aggregate_matrix(plan, [root])


def _verify_completed(
    slot: Path, row: dict[str, Any], receipt: dict[str, Any], settings: dict[str, Any],
) -> dict[str, Any]:
    """Reopen the completed evidence read-only and independently replay scores."""
    _keys(receipt, {"trial_id", "status", "database_sha256", "report_sha256"})
    trial = _root_file(slot, "world")
    report_path, db_path = _root_file(trial, "report.json"), _root_file(trial, "market.sqlite3")
    if _hash_file(report_path, MAX_PLAN_BYTES) != receipt["report_sha256"]:
        raise ValueError("trial report hash differs")
    db_limit = settings["max_workspace_mib"] * MIB
    if _hash_file(db_path, db_limit) != receipt["database_sha256"]:
        raise ValueError("trial database hash differs")
    if (trial / "failure.json").exists():
        raise ValueError("conflicting failed trial evidence")
    report = _read(report_path)
    state = _validate_report(report, row, settings)
    if state != receipt["status"]:
        raise ValueError("trial receipt differs")
    if _canonical(_read(_root_file(trial, "world-config.json"))) != _canonical(row["world_config"]):
        raise ValueError("trial committed world differs")
    world = generate_world(WorldConfig(**row["world_config"]))
    expected_projection = sha256(_canonical({
        "history": [asdict(view) for view in world.history],
        "trading": [asdict(view) for view in world.trading],
    })).hexdigest()
    if report.get("public_projection_sha256") != expected_projection:
        raise ValueError("trial public projection differs")
    # Check the actual sequentially released evidence, not just the final
    # projection digest in a report. Read one bounded line per committed window.
    log = _root_file(trial, "public-window-evidence.jsonl")
    if not log.is_file():
        raise ValueError("missing public window evidence")
    with log.open("rb") as stream:
        for number, public in enumerate(world.trading, 1):
            line = stream.readline(64 * 1024 + 1)
            if not line or len(line) > 64 * 1024:
                raise ValueError("missing or oversized public window evidence")
            released = json.loads(line, object_pairs_hook=_unique_object)
            if (
                not isinstance(released, dict) or type(released.get("round")) is not int
                or released["round"] != number
                or (settings["history_mode"] == "continuous-v1"
                    and released.get("logical_tick") != 120 + number)
                or released.get("public_window_sha256") != sha256(
                    _canonical(asdict(public))
                ).hexdigest()
            ):
                raise ValueError("public window evidence differs")
        if stream.read(1):
            raise ValueError("unexpected additional public window evidence")
    replay = _replay(
        db_path, world, settings["maker_depth_multiplier"], report, settings["liquidity_profile"],
        history_mode=settings["history_mode"],
        expected_history=report.get("traded_prehistory")
        if settings["history_mode"] == "continuous-v1" else None,
    )
    expected = (
        report["state_fingerprint"], report["independent_metrics"],
        report["evaluation_error"], report["terminal_liquidation"],
    )
    if _canonical(replay) != _canonical(expected):
        raise ValueError("trial independent score replay differs")
    if _hash_file(db_path, db_limit) != receipt["database_sha256"]:
        raise ValueError("independent replay modified database")
    if _hash_file(report_path, MAX_PLAN_BYTES) != receipt["report_sha256"]:
        raise ValueError("trial report changed during replay")
    values = {}
    if state == "scored":
        for name in EQUITY_METRICS:
            values[name] = _finite(report["independent_metrics"].get(name))
        for name in LIQUIDITY_METRICS:
            values[name] = _finite(report["terminal_liquidation"].get(name))
    return {"status": state, "projection": expected_projection, "metrics": values}


def _finite(value: Any) -> float | None:
    try:
        if type(value) not in (float, int) or not math.isfinite(value):
            return None
        return float(value)
    except OverflowError:
        return None


def _contrast(
    plan: MatrixPlan, evidence: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    output = []
    for scenario in SCENARIOS:
        for reference in ("cash", "buy-hold"):
            for strategy in STRATEGIES:
                if strategy == reference:
                    continue
                pairs: list[dict[str, Any]] = []
                for index in range(plan.paired_seed_count):
                    pair = f"{scenario}-pair-{index + 1:02d}"
                    a = evidence.get(f"{pair}-{strategy}", {})
                    b = evidence.get(f"{pair}-{reference}", {})
                    if (
                        a.get("status") != "scored" or b.get("status") != "scored"
                        or not isinstance(a.get("projection"), str)
                        or a.get("projection") != b.get("projection")
                    ):
                        continue
                    deltas = {}
                    for name in (*EQUITY_METRICS, *LIQUIDITY_METRICS):
                        x, y = a["metrics"].get(name), b["metrics"].get(name)
                        deltas[name] = _finite(x - y) if x is not None and y is not None else None
                    pairs.append({"pair_id": pair, "strategy_minus_reference": deltas})
                summaries = {}
                for name in (*EQUITY_METRICS, *LIQUIDITY_METRICS):
                    values = [p["strategy_minus_reference"][name] for p in pairs
                              if p["strategy_minus_reference"][name] is not None]
                    summaries[name] = {
                        "defined_pairs": len(values),
                        "undefined_or_missing_pairs": plan.paired_seed_count - len(values),
                        "cross_seed_summary": ({
                            "mean": statistics.mean(values),
                            "median": statistics.median(values),
                            "sample_sd": statistics.stdev(values),
                            "min": min(values), "max": max(values),
                        } if len(values) >= 2 else None),
                    }
                output.append({
                    "scenario": scenario, "strategy": strategy, "reference": reference,
                    "expected_pairs": plan.paired_seed_count, "matched_scored_pairs": len(pairs),
                    "pair_coverage_complete": len(pairs) == plan.paired_seed_count,
                    "pairs": pairs, "metrics": summaries,
                })
    return output


def aggregate_matrix(plan: MatrixPlan, roots: Sequence[Path]) -> dict[str, Any]:
    """Aggregate explicitly provided fresh dispatches, rejecting overlapping trials."""
    known = {row["trial_id"]: row for row in plan.trials}
    evidence: dict[str, dict[str, Any]] = {}
    claimed: set[str] = set()
    for supplied in roots:
        root = supplied.resolve(strict=True)
        commitment = _read(_root_file(root, "dispatch-commitment.json"))
        selected = commitment.get("selected_trial_ids")
        if (
            not isinstance(selected, list) or not 1 <= len(selected) <= MAX_DISPATCH_TRIALS
            or not all(isinstance(item, str) and item in known for item in selected)
            or len(set(selected)) != len(selected) or claimed.intersection(selected)
            or commitment != _commitment(plan, selected)
        ):
            raise ValueError("dispatch commitment differs or overlaps another dispatch")
        if _hash_file(_root_file(root, "entrant.py"), MAX_ARTIFACT_BYTES) != plan.artifact_hash:
            raise ValueError("dispatch frozen artifact differs")
        claimed.update(selected)
        for trial_id in selected:
            try:
                slot = _root_file(root, trial_id)
                receipt_path = _root_file(slot, "receipt.json")
                if not receipt_path.exists():
                    evidence[trial_id] = {"status": "missing"}
                    continue
                receipt = _read(receipt_path)
                if receipt.get("trial_id") != trial_id:
                    raise ValueError("receipt identity differs")
                if receipt.get("status") == "failed":
                    _keys(receipt, {"trial_id", "status"})
                    evidence[trial_id] = {"status": "failed"}
                else:
                    evidence[trial_id] = _verify_completed(
                        slot, known[trial_id], receipt, plan.settings,
                    )
            except Exception:  # noqa: BLE001 - no private evidence text
                evidence[trial_id] = {"status": "invalid_evidence"}
    counts = Counter(evidence.get(trial_id, {"status": "missing"})["status"]
                     for trial_id in known)
    claimed_counts = Counter(evidence.get(trial_id, {"status": "missing"})["status"]
                             for trial_id in claimed)
    contrasts = _contrast(plan, evidence)
    return {
        "report_version": 1, "plan_sha256": plan.digest,
        "history_mode": plan.settings["history_mode"],
        "scope": "independent paired evidence; no composite or ranking",
        "planned_trials": len(known), "claimed_trials": len(claimed),
        "counts": {key: counts[key] for key in STATUSES},
        "claimed_counts": {key: claimed_counts[key] for key in STATUSES},
        "matrix_complete": counts["scored"] == len(known),
        "trials": [{"trial_id": trial_id, "status": evidence.get(
            trial_id, {"status": "missing"},
        )["status"]} for trial_id in known],
        "contrasts": contrasts,
        "dimensions": economic_dimensions(
            plan.trials, evidence, claimed, contrasts,
            scenarios=SCENARIOS, strategies=STRATEGIES, seeds_per_scenario=plan.paired_seed_count,
        ),
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--expected-plan-sha256", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("dispatch")
    run.add_argument("--root", type=Path, required=True)
    run.add_argument("--pair-id", action="append", required=True)
    run.add_argument("--strategy", action="append", choices=STRATEGIES, required=True)
    run.add_argument("--max-trials", type=int, required=True)
    aggregate = commands.add_parser("aggregate")
    aggregate.add_argument("--root", type=Path, action="append", required=True)
    aggregate.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        plan = load_matrix_plan(
            args.plan, args.expected_plan_sha256, verify_source=args.command == "dispatch",
        )
        if args.command == "dispatch":
            result = dispatch_matrix(
                plan, args.root, pair_ids=args.pair_id, strategies=args.strategy,
                max_trials=args.max_trials,
            )
            output = args.root / "public-aggregate.json"
        else:
            result = aggregate_matrix(plan, args.root)
            output = args.output
        _write_new(output, result)
    except Exception:  # noqa: BLE001 - do not leak private execution details
        parser.exit(2, "matrix admission, dispatch or evidence publication failed\n")
    print(json.dumps({"planned_trials": result["planned_trials"], "counts": result["counts"]}))
    if any(result["claimed_counts"][key] for key in (
        "failed", "unscored", "missing", "invalid_evidence",
    )):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
