"""Independent accelerated actual-world validator; publish only safe aggregate proof."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import struct
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from plan import Plan

from marketworld.evaluation.intraday_research_scoring import _match_action
from marketworld.participants.service import ParticipantPrincipal, RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.continuous_history import audit_continuous_prefix
from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.scenarios.intraday_audit import audit_market_tape
from marketworld.scenarios.network_world import verify_network_ledger
from marketworld.scenarios.physical_research_world import verify_physical_ledger
from marketworld.scenarios.product_research import canonical, digest
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.v10_init import InitManifest


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def lines(path):
    return [json.loads(s) for s in path.read_bytes().splitlines()]


def verify(root, plan):
    x = read(root / "full-evidence.json")
    require(
        x["research_only"] is True
        and x["ranking_eligible"] is False
        and x["score_eligible"] is False
        and x["full_hour_completed"] is False
        and x["full_logical_session_completed"] is True
        and x["actual_http_client"] is True,
        "scope",
    )
    require(
        x["plan_commitment"] == plan.commitment
        and x["model"] == plan.model
        and x["profile"] == plan.profile
        and x["clock_mode"] == "accelerated-no-real-window-wait"
        and x["history_sessions"] == 120
        and x["market_windows"] == 720
        and x["decision_windows"] == 180
        and x["nominal_formal_seconds"] == 3600,
        "world/cadence identity",
    )
    require(
        canonical(read(root / "private-accelerated-plan.json")) == canonical(plan.identity),
        "operator frozen plan changed",
    )
    feed = x["actual_public_feed"]
    ds = x["decision_ingress"]
    ex = x["execution_receipts"]
    client = lines(root / "client.jsonl")
    tape = lines(root / "public-market-tape.jsonl")
    traces = x["window_trace"]
    cfeed = [r["row"] for r in client if r["type"] == "feed"]
    cd = [r for r in client if r["type"] == "decision"]
    require(
        len(feed) == len(tape) == len(traces) == len(cfeed) == 720
        and len(ds) == len(ex) == len(cd) == 180,
        "incomplete market/decision coverage",
    )
    require(
        canonical(feed) == canonical(cfeed)
        and sha(root / "client.jsonl") == x["client_trace_sha256"]
        and sha(root / "public-market-tape.jsonl") == x["quote_tape_sha256"],
        "actual delivered feed/trace/tape",
    )
    world = plan.world()
    physical = plan.command is not None
    fact = None
    receipt = None
    if physical:
        baseline_sha, regen = verify_network_ledger(world, root / "private-network-ledger.jsonl")
        candidate_sha, branch = verify_physical_ledger(
            plan.config, plan.command, root / "private-physical-ledger.jsonl"
        )
        require(
            regen == world
            and baseline_sha == x["baseline_ledger_sha256"]
            and candidate_sha == x["candidate_ledger_sha256"],
            "independent V2 ledger",
        )
        receipt = read(root / "private-physical-receipt.json")
        require(
            receipt == x["physical_receipt"]
            and receipt["plan_sha256"] == plan.commitment
            and receipt["command"] == asdict(plan.command)
            and receipt["candidate_ledger_sha256"] == candidate_sha
            and receipt["prefix_truth_sha256"] == branch.prefix_truth_sha256
            and receipt["prefix_public_sha256"] == branch.prefix_public_sha256
            and receipt["boundary"]["revision"]
            == receipt["after_revision"]
            == tape[143]["market_revision"]
            and receipt["boundary"]["tick"] == 264
            and receipt["boundary"]["market_window"] == 144
            and receipt["boundary"]["completed_decisions"] == 36,
            "actual physical boundary receipt",
        )
        fact = plan.fact(receipt)
        require(digest(fact) == x["private_fact_sha256"], "private fact digest")
        world = branch._projection
    else:
        require(
            x["physical_receipt"] is None and x["private_fact_sha256"] is None,
            "unexpected physical data",
        )
    released = []
    last_pub = -1
    for w, (r, t, tr) in enumerate(zip(feed, tape, traces, strict=True), 1):
        require(
            r["market_window"] == t["market_window"] == tr["market_window"] == w
            and r["logical_tick"] == t["logical_tick"] == tr["tick"] == 120 + w
            and r["market_revision"] == t["market_revision"]
            and r["quotes"] == t["quotes"]
            and len(r["quotes"]) == 20,
            "actual market coordinate/tape",
        )
        require(
            set(r)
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
            "private field in public feed",
        )
        expected = plan.public(world, w)
        require(
            canonical(r["world"]) == canonical(asdict(expected)),
            "independent actual public release differs",
        )
        require(
            r["projection_sha256"]
            == digest(
                {
                    k: v
                    for k, v in r.items()
                    if k not in ("projection_sha256", "published_elapsed_ns")
                }
            )
            == tr["public_projection_sha256"]
            and last_pub < r["published_elapsed_ns"] <= tr["completed_elapsed_ns"],
            "publication sequence",
        )
        last_pub = r["published_elapsed_ns"]
        released.extend({"market_window": w, "event_id": n["event_id"]} for n in r["world"]["news"])
    if physical:
        require(
            released
            == [
                {"market_window": 9, "event_id": "director-rumor"},
                {"market_window": 17, "event_id": "director-correction"},
                {"market_window": 241, "event_id": "physical-director-materials"},
            ],
            "actual script chronology",
        )
    else:
        require(not released, "unexpected V1 public event")
    acts = {}
    holds = 0
    observed_fact = []
    latencies = []
    for n, (d, e, c) in enumerate(zip(ds, ex, cd, strict=True), 1):
        w = 1 + 4 * (n - 1)
        r = feed[w - 1]
        require(
            d["round"] == e["round"] == c["round"] == n
            and d["origin_market_window"]
            == e["origin_market_window"]
            == d["apply_market_window"]
            == e["apply_market_window"]
            == w
            and d["origin_tick"] == 120 + w
            and d["origin_revision"]
            == e["origin_revision"]
            == e["apply_revision_before"]
            == r["market_revision"],
            "decision/origin/application coordinate",
        )
        require(
            d["public_projection_sha256"] == r["projection_sha256"]
            and d["decision_sha256"] == digest(e["decision"]) == c["decision_sha256"]
            and d["frozen_request_sha256"] == c["window_sha256"]
            and c["status"] == 202
            and d["transport_ack_is_execution"] is False,
            "actual admission vs execution",
        )
        require(
            r["published_elapsed_ns"]
            <= d["exchange_begin_ns"]
            <= d["accepted_ns"]
            <= d["exchange_return_ns"]
            and d["accepted_ns"] < d["exchange_begin_ns"] + 2_000_000_000,
            "actual 2s HTTP budget",
        )
        latencies.append((d["accepted_ns"] - d["exchange_begin_ns"]) / 1e6)
        require(
            c["news_event_ids"] == [news["event_id"] for news in r["world"]["news"]],
            "participant public news differs",
        )
        if c["private_fact_sha256"] is not None:
            observed_fact.append((n, c["private_fact_sha256"]))
        actions = e["decision"]["actions"]
        require(len(actions) == len(e["receipts"]), "missing execution receipts")
        holds += not actions
        for slot, a in enumerate(actions):
            acts[f"paced-http-full:{n}:{slot}"] = [a, {"tick": 120 + w}]
    require(
        observed_fact == ([(37, digest(fact))] if physical else []),
        "private fact recipient/cutoff differs",
    )
    require(
        x["terminal_ack"]
        and x["recovery_verified"]
        and client[-1]["type"] == "terminal"
        and client[-1]["ack"]
        and client[-1]["terminal"] == x["terminal"]
        and x["terminal"]["completed_rounds"] == 180
        and x["terminal"]["actual_final_tick"] == 841,
        "terminal receipt",
    )
    manifest = InitManifest.model_validate(read(root / "market-manifest.json"))
    require(manifest.duration_ticks == 841, "full actual exchange manifest")
    db = root / "full.sqlite3"
    before = sha(db)
    require(before == x["db_sha256"], "sealed DB commitment")
    actor = []
    trades = background = 0
    head_at_boundary = None
    actual_fact_actions = 0
    with closing(_HybridReadStore(db)) as store:
        require(store.verify_hash_chain(RUN_ID), "independent chain")
        audit_market_tape(
            store,
            manifest,
            ENTRANT,
            offset=120,
            path=root / "public-market-tape.jsonl",
            expected_digest=x["quote_tape_sha256"],
            market_windows=720,
        )
        prefix = audit_continuous_prefix(store, manifest, ENTRANT, replay=True)
        require(
            canonical(read(root / "history-bars.json")) == canonical(prefix.bars),
            "actual120 history differs",
        )
        manager = RunManager(store)
        run = manager.get_run(RUN_ID)
        require(
            run.current_tick == 841 and stream_state_fingerprint(run) == x["state_fingerprint"],
            "terminal replay differs",
        )
        entrant = next(p for p in manifest.participants if p.participant_id == ENTRANT)
        principal = ParticipantPrincipal(RUN_ID, ENTRANT, frozenset(entrant.scopes))
        require(
            canonical(asdict(manager.observation(principal).account))
            == canonical(x["terminal"]["actual_account"]),
            "actual terminal account differs",
        )
        tick, valuation = run.value_portfolio(ENTRANT)
        for row in store.iter_timeline(RUN_ID, include_trades=True):
            if physical and row["tick"] == 264:
                head_at_boundary = row["sequence"]
            if row["event_type"] not in ("submit_order", "cancel_order"):
                continue
            if row["participant_id"] == ENTRANT:
                expected = acts.pop(row["action_id"], None)
                require(expected is not None, "unexpected entrant durable action")
                _match_action(row, expected)
                actor.append(
                    {
                        "tick": row["tick"],
                        "kind": row["event_type"],
                        "payload": row["payload"],
                        "accepted": row["accepted"],
                    }
                )
                trades += len(row["trades"])
                if row["tick"] == 265 and row["accepted"]:
                    actual_fact_actions += 1
            elif row["tick"] > 120:
                background += 1
        require(
            not acts
            and actor == x["durable_actor_actions"]
            and trades == x["durable_actor_fills"]
            and background == x["durable_background_actions"],
            "actual durable actions/fills mismatch",
        )
        if physical:
            require(
                head_at_boundary == receipt["boundary"]["head_sequence"],
                "actual physical boundary durable sequence",
            )
    require(sha(db) == before, "independent verification changed DB")
    require(
        x["actual_wall_seconds"] > 0 and x["actual_wall_seconds"] < 1200,
        "accelerated actual elapsed",
    )
    positions = valuation.positions
    # No position identifiers or raw decision/fact/private ledgers on public board.
    v = {
        "native_windows_x64": (
            x["platform"] == "Windows"
            and platform.system() == "Windows"
            and struct.calcsize("P") == 8
        ),
        "profile": plan.profile,
        "model": plan.model,
        "plan_sha256": plan.commitment,
        "actual_market_windows": 720,
        "actual_decisions": 180,
        "actual_http_public_quotes": 14400,
        "actual_decision_holds": holds,
        "actual_durable_actions": len(actor),
        "actual_entrant_fills": trades,
        "actual_background_actions": background,
        "actual_fact_response_actions": actual_fact_actions,
        "actual_terminal_cash_minor": valuation.cash_minor,
        "actual_terminal_mark_equity_minor": valuation.equity_minor,
        "actual_terminal_residual_issuer_count": len(positions),
        "actual_terminal_residual_mark_minor": valuation.equity_minor - valuation.cash_minor,
        "actual_terminal_tick": tick,
        "actual_liquidated": False,
        "public_releases": released,
        "authorized_fact_rounds": [n for n, _ in observed_fact],
        "actual_wall_seconds": x["actual_wall_seconds"],
        "actual_decision_ingress_max_ms": max(latencies),
        "db_bytes": x["db_bytes"],
        "db_sha256": before,
        "market_tape_sha256": x["quote_tape_sha256"],
        "client_trace_sha256": x["client_trace_sha256"],
        "state_fingerprint": x["state_fingerprint"],
        "physical_candidate_ledger_sha256": x["candidate_ledger_sha256"],
        "independent_replay": True,
        "terminal_ack": True,
        "full_hour_completed": False,
        "ranking_eligible": False,
        "score_eligible": False,
    }
    return v


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--source-plan", type=Path, required=True)
    p.add_argument("--profile", choices=("v1", "v2-scripted"), required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    v = verify(a.root, Plan(a.profile, a.source_plan))
    a.out.write_bytes(canonical(v) + b"\n")
    print(json.dumps(v, sort_keys=True))


if __name__ == "__main__":
    main()
