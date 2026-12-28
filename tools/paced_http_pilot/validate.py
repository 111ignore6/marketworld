"""Independently reconcile retained short HTTP pilot evidence; publish safe aggregates only."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import struct
from pathlib import Path

from marketworld.scenarios.product_research import canonical, digest


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_lines(p):
    return [json.loads(line) for line in p.read_bytes().splitlines()]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--source-only", action="store_true")
    a = p.parse_args()
    x = json.loads((a.root / "pilot-evidence.json").read_bytes())
    feed = x["actual_public_feed"]
    traces = x["window_trace"]
    d = x["decision_ingress"]
    ex = x["execution_receipts"]
    require(
        x["ranking_eligible"] is False
        and x["score_eligible"] is False
        and x["research_only"] is True
        and x["full_hour_completed"] is False
        and x["actual_http_client"] is True,
        "pilot admission scope",
    )
    require(
        a.source_only
        or (
            x["platform"] == "Windows"
            and platform.system() == "Windows"
            and struct.calcsize("P") == 8
        ),
        "native Windows x64 required",
    )
    require(
        x["history_sessions"] == 120
        and x["market_windows"] == 12
        and x["decision_windows"] == 3
        and x["formal_seconds"] == 60
        and x["model"] == "economic-world-v1",
        "pilot coordinates",
    )
    require(
        x["terminal_ack"] is True
        and x["recovery_verified"] is True
        and x["terminal"]["completed_rounds"] == 3
        and x["terminal"]["actual_final_tick"] == 133,
        "terminal proof",
    )
    require(
        x["schedule"]["schedule_finished"] is True
        and x["schedule"]["completed_windows"] == 12
        and 60 <= x["schedule"]["observed_formal_seconds"] <= 60.05
        and x["schedule"]["wake_tolerance_seconds"] == 0.05,
        "actual pacing",
    )
    tape_path = a.root / "public-market-tape.jsonl"
    tape = read_lines(tape_path)
    client = read_lines(a.root / "client.jsonl")
    delivered = [r["row"] for r in client if r["type"] == "feed"]
    client_decisions = [r for r in client if r["type"] == "decision"]
    require(
        len(feed) == len(tape) == len(traces) == len(delivered) == 12
        and len(d) == len(ex) == len(client_decisions) == 3,
        "market/decision coverage",
    )
    require(
        canonical(delivered) == canonical(feed)
        and hashlib.sha256(tape_path.read_bytes()).hexdigest() == x["quote_tape_sha256"],
        "wire/tape identity",
    )
    require(
        hashlib.sha256((a.root / "client.jsonl").read_bytes()).hexdigest()
        == x["client_trace_sha256"]
        and client[-1]["type"] == "terminal"
        and client[-1]["ack"] is True,
        "actual client trace/ack",
    )
    for w, (f, t, tr) in enumerate(zip(feed, tape, traces, strict=True), 1):
        require(
            f["market_window"] == t["market_window"] == tr["market_window"] == w
            and f["logical_tick"] == t["logical_tick"] == tr["tick"] == 120 + w,
            "logical tick",
        )
        require(
            f["quotes"] == t["quotes"]
            and f["market_revision"] == t["market_revision"]
            and len(f["quotes"]) == 20,
            "actual quote projection",
        )
        require(
            f["projection_sha256"]
            == digest(
                {
                    k: v
                    for k, v in f.items()
                    if k not in ("projection_sha256", "published_elapsed_ns")
                }
            )
            == tr["public_projection_sha256"],
            "public digest",
        )
        require(
            set(f)
            == {
                "market_window",
                "logical_tick",
                "market_revision",
                "world",
                "issuers",
                "quotes",
                "projection_sha256",
                "published_elapsed_ns",
            },
            "public field scope",
        )
        ev = tr["pacing"]
        pub = f["published_elapsed_ns"] / 1e9
        require(
            ev["scheduled_start_seconds"] == (w - 1) * 5
            and ev["scheduled_end_seconds"] == w * 5
            and (w - 1) * 5 <= ev["observed_start_seconds"] <= (w - 1) * 5 + 0.05
            and ev["observed_start_seconds"]
            <= pub
            <= ev["observed_actions_completed_seconds"]
            <= w * 5,
            "actual publish and deadline",
        )
    for n, (r, e, c) in enumerate(zip(d, ex, client_decisions, strict=True), 1):
        w = 1 + 4 * (n - 1)
        f = feed[w - 1]
        require(
            r["round"] == e["round"] == c["round"] == n
            and r["origin_market_window"]
            == e["origin_market_window"]
            == r["apply_market_window"]
            == e["apply_market_window"]
            == w
            and r["origin_tick"] == 120 + w,
            "decision origin",
        )
        require(
            r["origin_revision"]
            == e["origin_revision"]
            == e["apply_revision_before"]
            == f["market_revision"]
            and r["public_projection_sha256"] == f["projection_sha256"],
            "as-of revision",
        )
        require(
            r["frozen_request_sha256"] == c["window_sha256"]
            and r["decision_sha256"] == c["decision_sha256"] == digest(e["decision"])
            and c["status"] == 202
            and r["transport_ack_is_execution"] is False,
            "admission/receipt distinction",
        )
        require(
            f["published_elapsed_ns"]
            <= r["exchange_begin_ns"]
            <= r["accepted_ns"]
            <= r["exchange_return_ns"]
            and r["accepted_ns"] < r["exchange_begin_ns"] + 2_000_000_000
            and r["exchange_return_ns"] <= w * 5_000_000_000,
            "2s deadline",
        )
    actor = x["durable_actor_actions"]
    require(
        len(actor) == 2
        and [r["tick"] for r in actor] == [121, 125]
        and all(r["accepted"] for r in actor)
        and x["durable_actor_fills"] == 2
        and ex[-1]["decision"]["actions"] == [],
        "actual buy/sell and explicit hold",
    )
    require(
        hashlib.sha256((a.root / "pilot.sqlite3").read_bytes()).hexdigest() == x["db_sha256"],
        "sealed DB hash",
    )
    safe = {
        "source_only": a.source_only,
        "scope": (
            "20/100 V1 continuous 120 + short actual 12-window/60s HTTP pilot; "
            "no full-hour/LLM/rank"
        ),
        "history_sessions": 120,
        "market_windows": 12,
        "decision_windows": 3,
        "quote_rows": 240,
        "durable_entrant_actions": 2,
        "durable_entrant_fills": 2,
        "durable_background_actions": x["durable_background_actions"],
        "db_bytes": x["db_bytes"],
        "db_sha256": x["db_sha256"],
        "state_fingerprint": x["state_fingerprint"],
        "public_quote_tape_sha256": x["quote_tape_sha256"],
        "client_trace_sha256": x["client_trace_sha256"],
        "independent_replay": True,
        "terminal_ack": True,
        "ranking_eligible": False,
        "schedule": x["schedule"],
        "publish_elapsed_ns": [f["published_elapsed_ns"] for f in feed],
        "decision_ingress_ms": [(r["accepted_ns"] - r["exchange_begin_ns"]) / 1e6 for r in d],
        "decision_origins": [r["origin_tick"] for r in d],
        "decision_apply_windows": [r["apply_market_window"] for r in d],
        "public_projection_sha256s": [f["projection_sha256"] for f in feed],
    }
    a.out.write_bytes(canonical(safe) + b"\n")
    print(json.dumps(safe, sort_keys=True))


if __name__ == "__main__":
    main()
