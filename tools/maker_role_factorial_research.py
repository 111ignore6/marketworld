"""Orthogonal maker-anchor × roster study; exact independent matching and settled fills."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from maker_anchor_research import Recorder, digest, durable_audit, save, summarize

from marketworld.scenarios.economic_trial import TrialBudget, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig

MANIFEST_PATH = Path(__file__).with_name("maker_role_factorial_manifest.json")
MANIFEST = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def run(args: argparse.Namespace) -> int:
    if (
        args.scene not in MANIFEST["scenes"]
        or args.seed not in MANIFEST["seeds"]
        or args.arm not in MANIFEST["arms"]
    ):
        raise ValueError("outside precommitted factorial manifest")
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    w = MANIFEST["world"]
    result = {
        "source": args.source,
        "scene": args.scene,
        "seed": args.seed,
        "arm": args.arm,
        "status": "failed",
        "manifest_sha256": digest(MANIFEST_PATH),
    }
    world = root / "world"
    try:
        options = {
            k: w[k]
            for k in (
                "background_group_traders",
                "maker_policy",
                "liquidity_profile",
                "history_mode",
                "range_codec",
            )
        }
        options.update(MANIFEST["arms"][args.arm])
        with (root / "public-tape.jsonl").open("x", encoding="utf-8") as tape:
            rec = Recorder(MANIFEST["policy"], tape)
            report = run_economic_trial(
                WorldConfig(
                    args.seed,
                    args.scene,
                    firms=w["firms"],
                    background_traders=w["background_traders"],
                ),
                world,
                rec,
                budget=TrialBudget(
                    wall_seconds=w["wall_seconds"],
                    rss_bytes=w["rss_bytes"],
                    workspace_bytes=w["workspace_bytes"],
                ),
                **options,
            )
        if (
            report["status"] != "completed"
            or not report["recovery_verified"]
            or report["decision_windows"] != w["formal_windows"]
            or report["traded_prehistory"]["history_days"] != w["history_days"]
        ):
            raise ValueError("incomplete actual matching trial")
        for k, value in MANIFEST["arms"][args.arm].items():
            if report.get(k) != value:
                raise ValueError("policy provenance differs")
        audit = durable_audit(world, report)
        save(root / "durable-audit.json", audit)
        data = summarize(rec, report, audit)
        metrics = data["full_report_fields"]
        for k in ("resource_samples", "terminal_liquidation", "independent_metrics"):
            if k == "terminal_liquidation" and metrics.get(k):
                metrics[k] = {
                    key: val
                    for key, val in metrics[k].items()
                    if key not in ("positions", "participant_id")
                }
            elif k == "resource_samples":
                metrics.pop(k, None)
        result.update(data)
        result["policy_provenance"] = MANIFEST["arms"][args.arm]
        result["durable_database_sha256"] = audit["database_sha256"]
        result["status"] = "completed_verified"
    except Exception as exc:
        result.update(error_type=type(exc).__name__, error_message=str(exc))
        if (world / "failure.json").exists():
            failure = json.loads((world / "failure.json").read_text())
            result["world_failure"] = {
                key: failure.get(key)
                for key in (
                    "error_type",
                    "completed_windows",
                    "wall_seconds",
                    "budget_exceeded",
                )
            }
    save(root / "result.json", result)
    print(
        json.dumps(
            {
                k: result.get(k)
                for k in (
                    "scene",
                    "seed",
                    "arm",
                    "status",
                    "probe_attempts",
                    "actual_complete_round_trips",
                    "positive_round_trips",
                    "net_completed_round_trip_minor",
                    "error_message",
                )
            }
        ),
        flush=True,
    )
    return int(result["status"] != "completed_verified")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--arm", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", required=True)
    raise SystemExit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
