"""Aggregate preregistered actual worlds, retaining missing or failed arms."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
from pathlib import Path

MANIFEST = Path(__file__).with_name("maker_anchor_research_manifest.json")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def get_arm(path, input_data):
    result_path = path / "result.json"
    if not result_path.exists():
        return {"status": "in_progress_or_interrupted", "input": input_data}
    r = load(result_path)
    r["input"] = input_data
    r["result_sha256"] = file_sha(result_path)
    if r["status"] == "completed_verified":
        for key in ("public-tape.jsonl", "durable-audit.json", "world/report.json"):
            r[key + "_sha256"] = file_sha(path / key)
    return r


def summarize_arm(r):
    if r is None:
        return {"status": "not_run"}
    if r["status"] != "completed_verified":
        return {k: r.get(k) for k in ("status", "error_type", "error_message", "result_sha256")}
    p = r["full_report_fields"]
    h = p["traded_prehistory"]
    return {
        "status": r["status"],
        "result_sha256": r["result_sha256"],
        "input": r["input"],
        "initial_untraded": len(r["initial_untraded_quotes"]),
        "history_never_traded": len(r["first"]["never_traded_prehistory_symbols"]),
        "initial_eligible": len(r["initial_eligible_symbols"]),
        "probe_attempts": r["probe_attempts"],
        "complete_round_trips": r["actual_complete_round_trips"],
        "positive_round_trips": r["positive_round_trips"],
        "next_window_sells": r["next_window_sells"],
        "net_completed_round_trip_minor": r["net_completed_round_trip_minor"],
        "gross_buy_completed_minor": r["gross_buy_completed_minor"],
        "return_on_completed_buy_notional": r["net_completed_round_trip_return"],
        "unclosed": r["filled_unclosed_symbols"],
        "background_fills": p["background_fills_on_actions"],
        "background_rejected": p["background_rejected"],
        "history_fills": h["trade_count"],
        "history_bars_without_trades": h["bars_without_trades"],
        "two_sided": p["two_sided_instrument_windows"],
        "instrument_windows": p["instrument_windows"],
        "durable_actions": p["storage_profile"]["durable_submit_cancel_actions"],
        "database_bytes": p["database_bytes"],
        "sampled_peak_workspace_bytes": p["storage_profile"]["sampled_peak_workspace_bytes"],
        "wall_seconds": p["wall_seconds"],
        "p95_ms": p["window_p95_ms"],
        "p99_ms": p["window_p99_ms"],
        "independent_metrics": p["independent_metrics"],
        "recovery_verified": p["recovery_verified"],
        "public_projection_sha256": p["public_projection_sha256"],
        "exogenous_observation_sha256": r["exogenous_observation_sha256"],
        "public_tape_sha256": r["public-tape.jsonl_sha256"],
        "durable_audit_sha256": r["durable-audit.json_sha256"],
        "report_sha256": r["world/report.json_sha256"],
    }


def compare(root):
    manifest = load(MANIFEST)
    records = {}
    paths = {}
    for path in sorted(root.iterdir()):
        if not path.is_dir() or not (path / "run-input.json").exists():
            continue
        i = load(path / "run-input.json")
        if i["manifest_sha256"] != file_sha(MANIFEST):
            raise ValueError(f"manifest mismatch: {path}")
        k = tuple(i[x] for x in ("scene", "seed", "arm", "policy"))
        if k in records:
            raise ValueError(f"duplicate arm: {k}")
        records[k] = get_arm(path, i)
        paths[k] = path
    pairs = []
    for scene, seed, policy in itertools.product(
        manifest["scenes"], manifest["seeds"], manifest["policies"]
    ):
        legacy = records.get((scene, seed, "legacy", policy))
        candidate = records.get((scene, seed, "reference-on-untraded-v1", policy))
        a, b = summarize_arm(legacy), summarize_arm(candidate)
        pair = {
            "scene": scene,
            "seed": seed,
            "policy": policy,
            "seed_scope": "engineering-known" if seed == 42 else "registered-second-seed",
            "legacy": a,
            "candidate": b,
        }
        if a["status"] == b["status"] == "completed_verified":
            pair["same_exogenous_projection"] = (
                a["public_projection_sha256"] == b["public_projection_sha256"]
                and a["exogenous_observation_sha256"] == b["exogenous_observation_sha256"]
            )
            pair["background_fill_relative_delta"] = (
                b["background_fills"] / a["background_fills"] - 1 if a["background_fills"] else None
            )
            pair["status"] = (
                "complete_matched" if pair["same_exogenous_projection"] else "projection_mismatch"
            )
        else:
            pair["status"] = "incomplete"
        if policy == "untraded-gap-probe" and legacy and legacy["status"] == "completed_verified":
            # Endogenous cash control trajectory for the EXACT symbol/window
            # without probe trades; not a causal identical counterfactual.
            k = (scene, seed, "legacy", "cash")
            cash = records.get(k)
            if cash and cash["status"] == "completed_verified":
                pair["legacy_cash_quote_context"] = []
                rows = [
                    json.loads(line)
                    for line in (paths[k] / "public-tape.jsonl").read_text().splitlines()
                ]
                for detail in legacy["probe_details"]:
                    n = detail["entry_round"]
                    s = detail["symbol"]
                    first = next(x for x in rows[n - 1]["quotes"] if x["symbol"] == s)
                    nextq = next(x for x in rows[n]["quotes"] if x["symbol"] == s)
                    pair["legacy_cash_quote_context"].append(
                        {
                            "symbol": s,
                            "round": n,
                            "cash_entry": first,
                            "cash_next": nextq,
                            "probe_entry": detail["entry"],
                            "probe_next": detail["next_window"],
                            "probe_realized_net_minor": detail["net_minor"],
                        }
                    )
        pairs.append(pair)
    return {
        "manifest_sha256": file_sha(MANIFEST),
        "planned_pairs": len(pairs),
        "completed_matched_pairs": sum(p["status"] == "complete_matched" for p in pairs),
        "pairs": pairs,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    result = compare(args.root)
    text = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
    if args.output:
        with args.output.open("w", encoding="utf-8") as f:
            f.write(text + "\n")
    else:
        print(text)


if __name__ == "__main__":
    main()
