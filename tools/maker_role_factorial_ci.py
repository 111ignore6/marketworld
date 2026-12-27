"""Native Windows-only factorial orchestration and sanitized evidence aggregation.

All 60 planned arms are required. A failed/missing/invalid arm is evidence of
incomplete execution, not a zero return or a successful scientific result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
MANIFEST_PATH = TOOLS / "maker_role_factorial_manifest.json"
SCENES = ("normal", "speculation", "supply_crisis", "information_noise", "transition")
SEEDS = (42, 43, 15491385149456380298)
ARMS = ("legacy", "anchor-only", "roles-only", "combined")
ANCHOR = "maker_quote_anchor_policy"
ROLES = "background_role_allocation_policy"
LEGACY_ANCHOR = "initial-or-last-v1"
NEW_ANCHOR = "reference-on-untraded-v1"
LEGACY_ROLES = "cyclic-v1"
NEW_ROLES = "seeded-stratified-v1"
POLICIES = {
    "legacy": {ANCHOR: LEGACY_ANCHOR, ROLES: LEGACY_ROLES},
    "anchor-only": {ANCHOR: NEW_ANCHOR, ROLES: LEGACY_ROLES},
    "roles-only": {ANCHOR: LEGACY_ANCHOR, ROLES: NEW_ROLES},
    "combined": {ANCHOR: NEW_ANCHOR, ROLES: NEW_ROLES},
}
EXPECTED_WORLD = {
    "firms": 20,
    "background_traders": 100,
    "history_days": 120,
    "formal_windows": 180,
    "background_group_traders": 64,
    "maker_policy": "inventory-v1",
    "liquidity_profile": "notional-v1",
    "history_mode": "continuous-v1",
    "range_codec": "zstd-9",
    "wall_seconds": 300,
    "rss_bytes": 1073741824,
    "workspace_bytes": 1073741824,
}
RESULT_FIELDS = (
    "scene",
    "seed",
    "arm",
    "status",
    "first",
    "initial_untraded_quotes",
    "initial_eligible_symbols",
    "probe_attempts",
    "actual_complete_round_trips",
    "positive_round_trips",
    "next_window_sells",
    "net_completed_round_trip_minor",
    "gross_buy_completed_minor",
    "net_completed_round_trip_return",
    "filled_unclosed_symbols",
    "probe_details",
    "observed_entrant_fill_count",
    "observed_fill_page_has_more",
    "exogenous_observation_sha256",
    "full_report_fields",
    "policy_provenance",
    "durable_database_sha256",
)
PRIVATE_FIELDS = {
    "account",
    "participant_id",
    "positions",
    "initial_cash_minor",
    "boundary_entrant_cash_minor",
    "settled_cash_minor",
    "reserved_cash_minor",
    "initial_equity_minor",
    "final_equity_minor",
    "initial_marked_equity_minor",
    "terminal_marked_equity_minor",
    "partial_liquidation_cash_minor",
    "full_liquidation_equity_minor",
}
SOURCE_FILES = (
    "maker_role_factorial_manifest.json",
    "maker_role_factorial_research.py",
    "maker_anchor_research.py",
    "maker_anchor_research_manifest.json",
    "maker_role_factorial_ci.py",
)


class InvalidEvidence(ValueError):
    """Stable non-secret error message suitable for published CI evidence."""


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise InvalidEvidence(reason)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique_object(items):
    result = {}
    for key, value in items:
        require(key not in result, "duplicate JSON field")
        result[key] = value
    return result


def load(path: Path):
    with path.open(encoding="utf-8") as stream:
        return json.load(
            stream,
            object_pairs_hook=unique_object,
            parse_constant=lambda _: (_ for _ in ()).throw(
                InvalidEvidence("nonfinite JSON number")
            ),
        )


def save(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)


def is_sha(value, length=64):
    return (
        isinstance(value, str)
        and re.fullmatch(rf"[0-9a-f]{{{length}}}", value) is not None
    )


def integer(value, minimum=0):
    return type(value) is int and value >= minimum


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def manifest():
    m = load(MANIFEST_PATH)
    require(
        m["version"] == "marketworld-orthogonal-anchor-role-v1",
        "manifest version changed",
    )
    require(
        tuple(m["scenes"]) == SCENES
        and tuple(m["seeds"]) == SEEDS
        and m["arms"] == POLICIES
        and m["world"] == EXPECTED_WORLD
        and m["policy"] == "untraded-gap-probe"
        and m["native_planned_arms"] == 60
        and m["no_assumed_fills"] is True,
        "manifest design changed",
    )
    return m


def file_provenance(source: str) -> dict:
    require(is_sha(source, 40), "invalid source commit")
    return {
        "source": source,
        "manifest_sha256": digest(MANIFEST_PATH),
        "tool_sha256": {name: digest(TOOLS / name) for name in SOURCE_FILES},
    }


def sanitize(value):
    # Preserve exact synthetic trade quantities/prices/order IDs; remove account
    # snapshots and account-value fields. Never archive a whole tape or ledger.
    if isinstance(value, dict):
        return {k: sanitize(v) for k, v in value.items() if k not in PRIVATE_FIELDS}
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    return value


def metrics(result):
    f = result["full_report_fields"]
    h = f["traded_prehistory"]
    s = f["storage_profile"]
    return {
        "probe_attempts": result["probe_attempts"],
        "completed_round_trips": result["actual_complete_round_trips"],
        "positive_round_trips": result["positive_round_trips"],
        "net_completed_minor": result["net_completed_round_trip_minor"],
        "initial_eligible_symbols": len(result["initial_eligible_symbols"]),
        "never_traded_symbols": len(result["first"]["never_traded_prehistory_symbols"]),
        "historical_trades": h["trade_count"],
        "formal_background_fills": f["background_fills_on_actions"],
        "actual_entrant_fills": result["durable_audit"]["entrant_fill_count"],
        "two_sided_quote_fraction": f["two_sided_instrument_windows"]
        / f["instrument_windows"],
        "wall_seconds": f["wall_seconds"],
        "window_p95_ms": f["window_p95_ms"],
        "window_p99_ms": f["window_p99_ms"],
        "database_bytes": f["database_bytes"],
        "peak_workspace_bytes": s["sampled_peak_workspace_bytes"],
        "peak_rss_bytes": s["sampled_peak_rss_bytes"],
        "durable_actions": s["durable_submit_cancel_actions"],
        "prehistory_cpu_seconds": result["phase_resources"][
            "continuous_traded_prehistory"
        ]["cpu_seconds"],
        "matching_cpu_seconds": result["phase_resources"]["matching_and_decisions"][
            "cpu_seconds"
        ],
        "seal_replay_cpu_seconds": result["phase_resources"][
            "seal_and_independent_replay"
        ]["cpu_seconds"],
        "seal_replay_wall_seconds": result["phase_resources"][
            "seal_and_independent_replay"
        ]["wall_seconds"],
    }


def fill_key(fill):
    require(
        set(fill)
        == {"side", "order_id", "symbol", "price", "quantity", "tick", "trade_id"},
        "malformed durable fill",
    )
    require(
        fill["side"] in ("buy", "sell")
        and integer(fill["price"], 1)
        and integer(fill["quantity"], 1)
        and integer(fill["tick"], 121)
        and fill["tick"] <= 301
        and re.fullmatch(r"F\d{2}", fill["symbol"]) is not None
        and isinstance(fill["order_id"], str)
        and isinstance(fill["trade_id"], str),
        "invalid durable fill",
    )
    return (
        fill["symbol"],
        fill["trade_id"],
        fill["side"],
        fill["order_id"],
        fill["price"],
        fill["quantity"],
        fill["tick"],
    )


def verify_completed(r, inp, source):
    m = manifest()
    provenance = file_provenance(source)
    for key, value in provenance.items():
        require(
            inp.get(key) == value and r.get(key) == value,
            "source or input digest differs",
        )
    require(
        inp["native_platform"] == "Windows"
        and inp["python_version"].startswith("3.12.")
        and inp["architecture"].lower() in ("amd64", "x86_64"),
        "non-native Windows evidence",
    )
    return verify_contents(r, inp, m)


def verify_contents(r, inp, m):
    """Verify actual results independently of the outer OS/source admission."""
    for key in ("scene", "seed", "arm"):
        require(r[key] == inp[key], "result identity differs")
    require(
        r["scene"] in SCENES
        and r["seed"] in SEEDS
        and r["arm"] in ARMS
        and type(r["seed"]) is int,
        "result not in manifest",
    )
    require(
        inp["world"] == m["world"]
        and inp["policy"] == m["policy"]
        and inp["policy_provenance"] == m["arms"][r["arm"]]
        and r["policy_provenance"] == inp["policy_provenance"],
        "policy/input mismatch",
    )
    require(
        r["status"] == "completed_verified" and r["subprocess_exit_code"] == 0,
        "arm failed",
    )
    require(
        is_sha(r["exogenous_observation_sha256"])
        and is_sha(r["report_sha256"])
        and is_sha(r["durable_database_sha256"]),
        "missing evidence digest",
    )
    audit = r["durable_audit"]
    require(
        audit["database_sha256_before"]
        == r["durable_database_sha256"]
        == audit["database_sha256_after"]
        and audit["hash_chain_verified"] is True,
        "read-only durable audit missing",
    )
    f = r["full_report_fields"]
    h = f["traded_prehistory"]
    s = f["storage_profile"]
    require(
        f["recovery_verified"] is True
        and f["evaluation_error"] is None
        and h["recovery_verified"] is True
        and h["continuous_with_formal_exchange"] is True
        and f["decision_windows"] == 180
        and h["history_days"] == 120
        and h["formal_tick_offset"] == 120
        and h["mode"] == "continuous-v1"
        and f["instrument_windows"] == 3600
        and r["first"]["history_bars"] == 2400,
        "incomplete full-world recovery or schedule",
    )
    require(
        all(h.get(k) == v for k, v in inp["policy_provenance"].items()),
        "history policy provenance differs",
    )
    require(
        is_sha(f["public_projection_sha256"])
        and is_sha(f["state_fingerprint"])
        and is_sha(h["public_bars_sha256"])
        and is_sha(h["boundary_state_fingerprint"]),
        "missing independent report digest",
    )
    require(
        f["independent_metrics"]["start_tick"] == 120
        and f["independent_metrics"]["end_tick"] == 301
        and f["independent_metrics"]["observation_count"] == 182,
        "formal score boundary differs",
    )
    require(
        audit["durable_action_count"]
        == s["durable_submit_cancel_actions"]
        == h["actions"]
        + f["background_submitted"]
        + f["background_cancelled"]
        + f["entrant_actions"]
        and audit["durable_trade_count"]
        == h["trade_count"]
        + f["background_fills_on_actions"]
        + f["entrant_fills_on_actions"],
        "durable action/trade counts differ",
    )
    require(
        audit["entrant_action_count"] == f["entrant_actions"]
        and audit["entrant_accepted_count"] == f["entrant_accepted"]
        and audit["entrant_fill_count"] == len(audit["entrant_fills"])
        and audit["background_only_trade_count"] + audit["entrant_fill_count"]
        == audit["durable_trade_count"],
        "actual fill reconciliation failed",
    )
    all_fills = [fill_key(x) for x in audit["entrant_fills"]]
    require(len(set(all_fills)) == len(all_fills), "duplicate actual fill")
    probe_fills = []
    complete = positive = next_sell = net = gross = 0
    seen = set()
    unclosed = set()
    for probe in r["probe_details"]:
        symbol = probe["symbol"]
        require(symbol not in seen, "duplicate probe symbol")
        seen.add(symbol)
        actual = probe["actual"]
        buys, sells = actual["buy_fills"], actual["sell_fills"]
        for side, fills in (("buy", buys), ("sell", sells)):
            require(
                all(x["side"] == side and x["symbol"] == symbol for x in fills),
                "fill side or symbol mismatch",
            )
            require(
                sum(x["quantity"] for x in fills) == actual[side + "_qty"]
                and sum(x["price"] * x["quantity"] for x in fills)
                == actual[side + "_notional"],
                "fill quantity/notional differs",
            )
            probe_fills.extend(fill_key(x) for x in fills)
        fees = sum(x["price"] * x["quantity"] * 5 // 10000 for x in buys + sells)
        require(fees == actual["fees"], "actual fee differs")
        completed = actual["buy_qty"] == actual["sell_qty"] == 1
        require(probe["complete_round_trip"] is completed, "assumed or missing fill")
        entry_round = probe["entry_round"]
        entry = probe["entry"]
        require(
            integer(entry_round, 1)
            and entry_round <= 178
            and entry["symbol"] == symbol
            and entry["last_trade_tick"] is None
            and entry["halted"] is False
            and entry["bid"]
            and entry["ask"]
            and entry["ask_discount_bps"] >= 100,
            "probe entry violates preregistered signal",
        )
        require(
            all(x["tick"] >= 120 + entry_round for x in buys + sells),
            "fill precedes actual probe entry",
        )
        require(
            probe["next_window_sell_fill"]
            is (completed and sells[0]["tick"] == 121 + entry_round),
            "next-window sell classification differs",
        )
        if actual["buy_qty"] != actual["sell_qty"]:
            unclosed.add(symbol)
        if completed:
            amount = actual["sell_notional"] - actual["buy_notional"] - fees
            require(probe["net_minor"] == amount, "settled net differs")
            complete += 1
            positive += amount > 0
            net += amount
            gross += actual["buy_notional"]
            next_sell += probe["next_window_sell_fill"] is True
        else:
            require(probe["net_minor"] is None, "unclosed trade scored as profit")
    require(
        sorted(probe_fills) == sorted(all_fills)
        and r["probe_attempts"] == len(seen)
        and r["actual_complete_round_trips"] == complete
        and r["positive_round_trips"] == positive
        and r["next_window_sells"] == next_sell
        and r["net_completed_round_trip_minor"] == net
        and r["gross_buy_completed_minor"] == gross
        and set(r["filled_unclosed_symbols"]) == unclosed
        and r["observed_entrant_fill_count"] <= len(all_fills),
        "probe summary differs",
    )
    require(
        r["net_completed_round_trip_return"] == (net / gross if gross else None),
        "conditional round-trip return differs",
    )
    values = metrics(r)
    require(
        all(finite(v) for v in values.values())
        and values["peak_rss_bytes"] <= m["world"]["rss_bytes"]
        and values["peak_workspace_bytes"] <= m["world"]["workspace_bytes"]
        and values["wall_seconds"] <= m["world"]["wall_seconds"]
        and 0 <= values["two_sided_quote_fraction"] <= 1,
        "invalid resource or market coverage evidence",
    )
    return values


def sanitized_arm(raw, audit, report_path, db_path, inp, returncode):
    """Cross-check private artifacts before producing explicit allowlisted public data."""
    report_before, db_before = digest(report_path), digest(db_path)
    report = load(report_path)
    require(
        raw["source"] == inp["source"]
        and raw["manifest_sha256"] == inp["manifest_sha256"]
        and report["status"] == "completed"
        and report["recovery_verified"] is True,
        "wrapper source or report invalid",
    )
    for key, value in inp["policy_provenance"].items():
        require(report[key] == value, "main report policy differs")
    for result_key, report_key in (
        ("firms", "companies"),
        ("background_traders", "background_traders"),
        ("formal_windows", "decision_windows"),
        ("background_group_traders", "background_group_traders"),
        ("maker_policy", "maker_policy"),
        ("liquidity_profile", "liquidity_profile"),
        ("history_mode", "history_mode"),
        ("range_codec", "range_codec"),
    ):
        require(
            report[report_key] == inp["world"][result_key],
            "actual report world differs",
        )
    require(
        report["scenario"] == inp["scene"]
        and report["trade_days"] == 30
        and report["observed_resource_budget"]
        == {
            "wall_seconds": inp["world"]["wall_seconds"],
            "rss_bytes": inp["world"]["rss_bytes"],
            "workspace_bytes": inp["world"]["workspace_bytes"],
        },
        "actual world budget or scenario differs",
    )
    for key, value in raw["full_report_fields"].items():
        require(
            sanitize(value) == sanitize(report[key]), "wrapper report field differs"
        )
    require(
        audit["database_sha256"] == db_before == raw["durable_database_sha256"],
        "durable database digest differs",
    )
    out = {key: sanitize(raw[key]) for key in RESULT_FIELDS}
    out.update({key: inp[key] for key in ("source", "manifest_sha256", "tool_sha256")})
    out["report_sha256"] = report_before
    out["subprocess_exit_code"] = returncode
    out["durable_audit"] = {
        "database_sha256_before": audit["database_sha256"],
        "database_sha256_after": digest(db_path),
        # The wrapper returned only after actual hash-chain verification.
        "hash_chain_verified": True,
        "durable_action_count": audit["durable_action_count"],
        "durable_trade_count": audit["durable_trade_count"],
        "background_only_trade_count": audit["background_only_trade_count"],
        "entrant_action_count": len(audit["entrant_actions"]),
        "entrant_accepted_count": sum(
            x["accepted"] is True for x in audit["entrant_actions"]
        ),
        "entrant_fill_count": len(audit["entrant_fills"]),
        "entrant_fills": sanitize(audit["entrant_fills"]),
    }
    require(report_before == digest(report_path), "report modified during sanitation")
    out["phase_resources"] = {
        name: {
            field: report["resource_samples"][name][field]
            for field in (
                "wall_seconds",
                "cpu_seconds",
                "sampled_peak_rss_bytes",
                "sampled_peak_workspace_bytes",
            )
        }
        for name in (
            "continuous_traded_prehistory",
            "matching_and_decisions",
            "seal_and_independent_replay",
        )
    }
    return out


def run_cell(args):
    m = manifest()
    require(platform.system() == "Windows", "native Windows only")
    require(args.scene in SCENES and args.seed in SEEDS, "cell not in manifest")
    head = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=TOOLS.parent, text=True
    ).strip()
    require(head == args.source, "checkout source SHA differs")
    args.work.mkdir(parents=True, exist_ok=False)
    args.output.mkdir(parents=True, exist_ok=False)
    failed = False
    for arm in ARMS:
        inp = {
            **file_provenance(args.source),
            "scene": args.scene,
            "seed": args.seed,
            "arm": arm,
            "world": m["world"],
            "policy": m["policy"],
            "policy_provenance": m["arms"][arm],
            "native_platform": platform.system(),
            "architecture": platform.machine(),
            "python_version": platform.python_version(),
        }
        output = args.output / arm
        save(output / "input.json", inp)
        work = args.work / arm
        result = {
            key: inp[key]
            for key in (
                "source",
                "manifest_sha256",
                "tool_sha256",
                "scene",
                "seed",
                "arm",
                "policy_provenance",
            )
        }
        result["status"] = "failed"
        start = time.monotonic()
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    str(TOOLS / "maker_role_factorial_research.py"),
                    "--scene",
                    args.scene,
                    "--seed",
                    str(args.seed),
                    "--arm",
                    arm,
                    "--source",
                    args.source,
                    "--output",
                    str(work),
                ],
                cwd=TOOLS.parent,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=m["world"]["wall_seconds"] + 60,
                check=False,
            )
            result["subprocess_exit_code"] = proc.returncode
            raw = load(work / "result.json") if (work / "result.json").is_file() else {}
            if proc.returncode == 0:
                require(
                    raw.get("status") == "completed_verified",
                    "wrapper did not complete",
                )
                checked = sanitized_arm(
                    raw,
                    load(work / "durable-audit.json"),
                    work / "world/report.json",
                    work / "world/market.sqlite3",
                    inp,
                    proc.returncode,
                )
                verify_completed(checked, inp, args.source)
                result = checked
            else:
                # No exception text, paths, tokens or private tape are published.
                kind = raw.get("error_type", "WorkerExit")
                result["error_type"] = (
                    kind
                    if isinstance(kind, str)
                    and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", kind)
                    else "WorkerExit"
                )
                failure = raw.get("world_failure", {})
                result["world_failure"] = {
                    key: failure[key]
                    for key in ("completed_windows", "wall_seconds")
                    if key in failure and finite(failure[key])
                }
                budget = failure.get("budget_exceeded")
                if isinstance(budget, dict):
                    result["world_failure"]["budget_exceeded"] = {
                        key: value
                        for key, value in budget.items()
                        if finite(value)
                        or (
                            key == "resource"
                            and value
                            in ("rss_bytes", "workspace_bytes", "wall_seconds")
                        )
                    }
        except Exception as exc:  # noqa: BLE001 - retain failed arm or invalid evidence
            result["error_type"] = type(exc).__name__
            if isinstance(exc, InvalidEvidence):
                result["reason"] = str(exc)
        result["process_elapsed_seconds"] = time.monotonic() - start
        save(output / "result.json", result)
        print(f"{args.scene}/{args.seed}/{arm}: {result['status']}", flush=True)
        failed |= result["status"] != "completed_verified"
    return int(failed)


def effect_row(a):
    result = {}
    for name in a["legacy"]:
        legacy, anchor, roles, combined = [a[arm][name] for arm in ARMS]
        result[name] = {
            "anchor_when_cyclic": anchor - legacy,
            "anchor_when_stratified": combined - roles,
            "roles_when_legacy_anchor": roles - legacy,
            "roles_when_new_anchor": combined - anchor,
            "anchor_main_effect": ((anchor - legacy) + (combined - roles)) / 2,
            "role_main_effect": ((roles - legacy) + (combined - anchor)) / 2,
            "interaction": combined - anchor - roles + legacy,
        }
    return result


def aggregate(inputs: Path, source: str):
    m = manifest()
    planned = {(scene, seed, arm) for scene in SCENES for seed in SEEDS for arm in ARMS}
    found: dict[tuple, Any] = {}
    invalid = []
    seen = set()
    duplicate = set()
    for p in sorted(inputs.rglob("input.json")):
        if not p.with_name("result.json").is_file():
            invalid.append(
                {
                    "arm_id": None,
                    "error_type": "MissingOutcome",
                    "reason": "input without terminal result artifact",
                }
            )
    for p in sorted(inputs.rglob("result.json")):
        identity = None
        try:
            r = load(p)
            inp = load(p.with_name("input.json"))
            possible = (inp["scene"], inp["seed"], inp["arm"])
            require(
                type(possible[0]) is str
                and type(possible[1]) is int
                and type(possible[2]) is str,
                "invalid arm identity types",
            )
            identity = possible
            require(identity in planned, "unplanned arm")
            if identity in seen:
                duplicate.add(identity)
                raise InvalidEvidence("duplicate arm identity")
            seen.add(identity)
            for key, value in file_provenance(source).items():
                require(
                    inp.get(key) == value and r.get(key) == value,
                    "source provenance differs",
                )
            require(
                all(r[k] == inp[k] for k in ("scene", "seed", "arm")),
                "identity differs",
            )
            if r["status"] != "completed_verified":
                found[identity] = {"status": "failed"}
            else:
                found[identity] = {
                    "status": "completed_verified",
                    "metrics": verify_completed(r, inp, source),
                    "exogenous": r["exogenous_observation_sha256"],
                    "projection": r["full_report_fields"]["public_projection_sha256"],
                    "report_sha256": r["report_sha256"],
                    "database_sha256": r["durable_database_sha256"],
                }
        except Exception as exc:  # noqa: BLE001 - retain failed arm or invalid evidence
            invalid.append(
                {
                    "arm_id": list(identity) if identity in planned else None,
                    "error_type": type(exc).__name__,
                    "reason": str(exc)
                    if isinstance(exc, InvalidEvidence)
                    else "malformed evidence",
                }
            )
            if identity in planned:
                found[identity] = {"status": "invalid"}
    for identity in duplicate:
        found[identity] = {"status": "invalid"}
    cells = []
    for scene in SCENES:
        for seed in SEEDS:
            rows = {
                arm: found.get((scene, seed, arm), {"status": "missing"})
                for arm in ARMS
            }
            cell = {"scene": scene, "seed": seed, "arms": rows, "status": "incomplete"}
            if all(row["status"] == "completed_verified" for row in rows.values()):
                if (
                    len({row["exogenous"] for row in rows.values()}) == 1
                    and len({row["projection"] for row in rows.values()}) == 1
                ):
                    cell["status"] = "paired_verified"
                    cell["effects"] = effect_row(
                        {arm: row["metrics"] for arm, row in rows.items()}
                    )
                else:
                    cell["status"] = "projection_mismatch"
            cells.append(cell)
    counts = {
        state: sum(
            found.get(i, {"status": "missing"})["status"] == state for i in planned
        )
        for state in ("completed_verified", "failed", "invalid", "missing")
    }
    complete = (
        not invalid
        and counts["completed_verified"] == 60
        and all(cell["status"] == "paired_verified" for cell in cells)
    )
    result = {
        **file_provenance(source),
        "manifest_version": m["version"],
        "status": "complete_verified" if complete else "incomplete_or_invalid",
        "expected_arms": 60,
        "counts": counts,
        "invalid_artifacts": invalid,
        "paired_verified_cells": sum(
            cell["status"] == "paired_verified" for cell in cells
        ),
        "cells": cells,
        "interpretation": "Engineering factorial: one paired scene/seed world is the unit; "
        "same-seed scenes are not independent replicates; no trade-level "
        "pseudo-replication, p-values, or model ranking.",
    }
    # No pooled efficacy estimate from incomplete selection of successful cells.
    if complete:
        result["arm_summary"] = {
            arm: {
                name: {
                    "mean": statistics.mean(
                        cell["arms"][arm]["metrics"][name] for cell in cells
                    ),
                    "min": min(cell["arms"][arm]["metrics"][name] for cell in cells),
                    "max": max(cell["arms"][arm]["metrics"][name] for cell in cells),
                }
                for name in cells[0]["arms"][arm]["metrics"]
            }
            for arm in ARMS
        }
        result["paired_effect_summary"] = {
            name: {
                effect: {
                    "mean": statistics.mean(c["effects"][name][effect] for c in cells),
                    "median": statistics.median(
                        c["effects"][name][effect] for c in cells
                    ),
                    "min": min(c["effects"][name][effect] for c in cells),
                    "max": max(c["effects"][name][effect] for c in cells),
                }
                for effect in effects
            }
            for name, effects in cells[0]["effects"].items()
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True)
    cell = cmd.add_parser("cell")
    cell.add_argument("--scene", required=True)
    cell.add_argument("--seed", required=True, type=int)
    cell.add_argument("--source", required=True)
    cell.add_argument("--work", required=True, type=Path)
    cell.add_argument("--output", required=True, type=Path)
    combine = cmd.add_parser("aggregate")
    combine.add_argument("--inputs", required=True, type=Path)
    combine.add_argument("--source", required=True)
    combine.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "cell":
        return run_cell(args)
    result = aggregate(args.inputs, args.source)
    save(args.output, result)
    print(
        json.dumps(
            {
                key: result[key]
                for key in (
                    "status",
                    "counts",
                    "paired_verified_cells",
                )
            }
        ),
        flush=True,
    )
    return int(result["status"] != "complete_verified")


if __name__ == "__main__":
    raise SystemExit(main())
