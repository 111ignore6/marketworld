"""Actual standard market external-client research probe; server executes no entrant code."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import struct
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.scenarios.product_client import call
from marketworld.scenarios.product_research import canonical, digest
from marketworld.storage.hybrid_recovery import _HybridReadStore

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = json.loads((ROOT / "tools/physical_live_manifest.json").read_text())
SCOPE = ("physical", "public", "rehearsal")


def entrant(url: str, arm: str, output: Path) -> None:
    token = os.environ["MW_PRODUCT_ENTRANT_TOKEN"]
    assert call(url, "/ready", token, ready=True)[0] == 200
    assert call(url, "/operator/state", token)[0] == 401
    child = None
    trace = []
    rejected = []
    if arm == "physical":
        # External test entrant executes its own frozen local policy, not server.
        child = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-S",
                str(ROOT / REFERENCE["entrant"]["path"]),
                "--baseline",
                str(ROOT / REFERENCE["baseline"]["path"]),
                "--policy-seed",
                str(REFERENCE["policy_seed"]),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
    try:
        round_ = 0
        end = time.monotonic() + 600
        while time.monotonic() < end:
            code, req = call(url, "/window", token)
            if code == 204:
                time.sleep(0.01)
                continue
            assert code == 200, code
            if req.get("terminal") == "completed":
                c, terminal = call(url, "/terminal", token)
                assert (
                    c == 200 and terminal["score_eligible"] is False and not terminal["liquidated"]
                )
                assert terminal["completed_rounds"] == 180
                assert req["completed_rounds"] == 180 and round_ == 180
                assert call(url, "/terminal-ack?completed_rounds=180", token, post=True)[0] == 200
                output.write_bytes(
                    canonical({"trace": trace, "rejected": rejected, "terminal": terminal})
                )
                return
            assert req["round"] == round_ + 1
            round_ += 1
            assert req["mode"] == ("benchmark-rehearsal" if arm == "rehearsal" else "simulator")
            assert len(req["public_company_profiles"]) == 20
            assert set(req["public_company_profiles"][0]) == {"symbol", "industry", "shares"}
            assert "seed" not in req and "private_events" not in req
            if round_ in (1, 3):
                # Leave enough active decision time for independent trusted operator commands;
                # no changed market clock or delayed-intent claim.
                time.sleep(0.3)
            if child is not None:
                assert child.stdin and child.stdout
                child.stdin.write(json.dumps(req, separators=(",", ":")) + "\n")
                child.stdin.flush()
                response = json.loads(child.stdout.readline())
            else:
                response = {
                    "protocol": req["protocol"],
                    "round": round_,
                    "observed_revision": req["observation"]["market_revision"],
                    "actions": [],
                }
            if round_ == 1:
                bad = {
                    **response,
                    "actions": [
                        {
                            "kind": "submit",
                            "order_id": "bad",
                            "instrument_id": "F01",
                            "side": "buy",
                            "price_ticks": -1,
                            "quantity": 1,
                        }
                    ],
                }
                assert call(url, "/decision", token, bad)[0] == 400
                stale = {**response, "observed_revision": response["observed_revision"] + 1}
                assert call(url, "/decision", token, stale)[0] == 409
                rejected.extend(["invalid-action-before-ack", "future-revision"])
            code, r = call(url, "/decision", token, response)
            assert code == 202 and r["status"] == "received"
            if round_ == 1:
                assert call(url, "/decision", token, response) == (
                    202,
                    {"status": "already_received"},
                )
                altered = {
                    **response,
                    "actions": [] if response["actions"] else [{"kind": "cancel", "order_id": "x"}],
                }
                assert call(url, "/decision", token, altered)[0] == 409
            trace.append(
                {
                    "round": round_,
                    "revision": req["observation"]["market_revision"],
                    "tick": req["tick"],
                    "public_news": req["world"]["news"],
                    "private_news": req["private_news"],
                    "action_count": len(response["actions"]),
                    "own_fills": req["execution_updates"]["fills"],
                    "previous_receipts": req["previous_receipts"],
                    "own_order_count": len(req["own_orders"]),
                }
            )
        raise RuntimeError("external entrant terminal not reached")
    finally:
        if child is not None:
            child.stdin.close()
            child.wait(timeout=5)


def operator(url: str, arm: str, output: Path) -> None:
    token = os.environ["MW_PRODUCT_OPERATOR_TOKEN"]
    log = []
    done = set()
    assert call(url, "/window", token)[0] == 401
    start = time.monotonic()
    while time.monotonic() - start < 600:
        code, state = call(url, "/operator/state", token)
        if code != 200:
            time.sleep(0.01)
            continue
        # Benchmark rehearsal rejects any valid operator submission before mutation.
        if state["information_open"] or (arm == "rehearsal" and state["phase"] == "decision-open"):
            round_ = state["round"]
            if round_ in (1, 3) and round_ not in done:
                body = {
                    "event_id": "director-rumor" if round_ == 1 else "director-correction",
                    "kind": "rumor" if round_ == 1 else "correction",
                    "audience": "public" if arm == "public" else "entrant:entrant",
                    "industry": "materials",
                    "release_round": 3 if round_ == 1 else 5,
                    "expected_round": round_,
                    "expected_tick": state["logical_tick"],
                    "expected_revision": state["observed_revision"],
                }
                if round_ == 1:
                    body.update(
                        headline="Unconfirmed distributor warning; shortage possible.",
                        signal_bps=5000,
                    )
                else:
                    body["corrects_event_id"] = "director-rumor"
                public_code, public = call(url, "/public")
                assert public_code == 200 and public["round"] == round_
                assert set(public) == {"round", "tick", "world", "issuers", "instruments"}
                code, res = call(url, "/operator/events", token, body)
                assert code == (403 if arm == "rehearsal" else 201), (code, res, state)
                log.append({"status": code, "request": body, "response": res})
                done.add(round_)
        if state["physical_boundary"] is not None and arm == "physical" and "physical" not in done:
            command = {"request": state["physical_boundary"], "command": REFERENCE["command"]}
            assert call(url, "/operator/physical", token, {**command, "request": {}})[0] == 409
            code, res = call(url, "/operator/physical", token, command)
            assert code == 201, (code, res)
            log.append({"status": code, "request": command, "response": res})
            done.add("physical")
        if done == ({1, 3, "physical"} if arm == "physical" else {1, 3}):
            output.write_bytes(canonical(log))
            return
        time.sleep(0.01)
    raise RuntimeError("operator boundary missed")


def server(arm: str, work: Path) -> dict:
    work.mkdir()
    for key in ("entrant", "baseline"):
        source_file = ROOT / REFERENCE[key]["path"]
        assert hashlib.sha256(source_file.read_bytes()).hexdigest() == REFERENCE[key]["sha256"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("MW_PRODUCT_")}
    command = [
        sys.executable,
        "-m",
        "marketworld.scenarios.run_product_research",
        str(work / "market"),
        "--mode",
        "benchmark-rehearsal" if arm == "rehearsal" else "simulator",
    ]
    if arm == "physical":
        command.append("--physical")
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env
    ) as host:
        children = []
        try:
            login = json.loads(host.stdout.readline())
            url = login["url"]
            for role in ("operator", "entrant"):
                token = login[role + "_token"]
                args = [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--role",
                    role,
                    "--url",
                    url,
                    "--arm",
                    arm,
                    "--output",
                    str(work / (role + ".json")),
                ]
                child = subprocess.Popen(
                    args, env=dict(env, **{"MW_PRODUCT_" + role.upper() + "_TOKEN": token})
                )
                children.append(child)
            out, err = host.communicate(timeout=620)
            if host.returncode:
                raise RuntimeError(f"standard market failed: {err[-2000:]}")
            for child in children:
                assert child.wait(timeout=20) == 0
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
            if host.poll() is None:
                host.kill()
                host.wait()
    root = work / "market"
    report = json.loads((root / "product-research-report.json").read_bytes())
    assert report["status"] == "research-completed" and report["ranking_eligible"] is False
    assert report["http_terminal_acknowledged"] is True and not (root / "report.json").exists()
    assert report["decision_windows"] == 180 and report["formal_tick_offset"] == 120
    assert report["product_mode"] == ("benchmark-rehearsal" if arm == "rehearsal" else "simulator")
    before = hashlib.sha256((root / "market.sqlite3").read_bytes()).hexdigest()
    with closing(_HybridReadStore(root / "market.sqlite3")) as store:
        assert store.verify_hash_chain(RUN_ID)
    assert before == hashlib.sha256((root / "market.sqlite3").read_bytes()).hexdigest()
    participant = json.loads((work / "entrant.json").read_bytes())
    trace = participant["trace"]
    assert len(trace) == 180
    if arm == "physical":
        # Every independent chain is verified; registration token hashes normally differ.
        # Compare actual semantics, not random-identity hash across independent runs.
        actual = report["product_proof"]["market"]
        expected = REFERENCE["comparison"]["actual_tape"]
        assert {k: v for k, v in actual.items() if k != "complete_sealed_head_sha256"} == {
            k: v for k, v in expected.items() if k != "complete_sealed_head_sha256"
        }
        assert (
            report["network_accounting"]["ledger_sha256"]
            == REFERENCE["comparison"]["ledger_sha256"]
        )
        assert report["live_operator_receipt"]["before"] == report["live_operator_receipt"]["after"]
        assert (
            report["traded_prehistory"]["boundary_state_fingerprint"]
            == REFERENCE["comparison"]["history_boundary"]
        )
        assert (
            hashlib.sha256((root / "public-traded-history.json").read_bytes()).hexdigest()
            == REFERENCE["comparison"]["prehistory_sha256"]
        )
        rows = [
            json.loads(line)
            for line in (root / "public-window-evidence.jsonl").read_text().splitlines()
        ]
        assert (
            digest([row["public_window_sha256"] for row in rows if row["logical_tick"] < 181])
            == REFERENCE["comparison"]["pre_release_public_sha256"]
        )
        m = report["research_metrics"]
        liquidation = report["research_terminal_liquidation"]
        valuation = {
            "marked_return": m["total_return"],
            "maximum_drawdown": m["maximum_drawdown"],
            "full_liquidation_return": liquidation["full_liquidation_return"],
            "fully_executable": liquidation["fully_executable"],
            "marked_inventory_executable_fraction": liquidation[
                "marked_inventory_executable_fraction"
            ],
        }
        assert valuation == REFERENCE["comparison"]["valuation"]
        from physical_live_boundary import durable_reaction

        reaction = durable_reaction(root / "market.sqlite3", 181)
        assert {k: v for k, v in reaction.items() if k != "database_sha256"} == {
            k: v for k, v in REFERENCE["comparison"]["reaction"].items() if k != "database_sha256"
        }

        assert trace[2]["private_news"][0]["event_id"] == "director-rumor"
        assert trace[4]["private_news"][-1]["corrects_event_id"] == "director-rumor"
        assert not any(
            n["event_id"].startswith("director-") for x in trace for n in x["public_news"]
        )
    elif arm == "public":
        assert trace[2]["public_news"][0]["event_id"] == "director-rumor"
        assert trace[4]["public_news"][0]["corrects_event_id"] == "director-rumor"
        assert not any(x["private_news"] for x in trace)
    else:
        assert report["product_proof"]["journal"]["events"] == 0
    assert json.loads((root / "participant-result.json").read_bytes()) == participant["terminal"]
    result = {
        "source": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "platform": platform.system(),
        "machine": platform.machine(),
        "pointer_bits": struct.calcsize("P") * 8,
        "arm": arm,
        "research_only": True,
        "rank_eligible": False,
        "report_sha256": hashlib.sha256(
            (root / "product-research-report.json").read_bytes()
        ).hexdigest(),
        "market_chain_verified": True,
        "database_bytes": (root / "market.sqlite3").stat().st_size,
        "report": report,
        "participant_result": participant["terminal"],
    }
    (work / "summary.json").write_bytes(canonical(result))
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--arm", choices=SCOPE, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--role", choices=("entrant", "operator"))
    p.add_argument("--url")
    a = p.parse_args()
    if a.role:
        (entrant if a.role == "entrant" else operator)(a.url, a.arm, a.output)
    else:
        result = server(a.arm, a.output)
        print(
            json.dumps(
                {
                    "arm": a.arm,
                    "status": result["report"]["status"],
                    "journal": result["report"]["product_proof"]["journal"],
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
