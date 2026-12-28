"""Optional stdlib external demo: hold or one observed-book buy; not a strategy benchmark."""
from __future__ import annotations

import argparse
import json
import os
import time
from hashlib import sha256
from typing import Any

try:
    from marketworld.scenarios.product_client import call
except ModuleNotFoundError:
    from product_client import call


def digest(value: Any) -> str:
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("url")
    p.add_argument("--policy", choices=("hold", "one-buy"), default="hold")
    p.add_argument("--expected-plan-sha")
    p.add_argument("--expected-launch-sha")
    a = p.parse_args()
    if (a.expected_plan_sha is None) != (a.expected_launch_sha is None):
        p.error("expected plan and launch edition SHA required together")
    token = os.environ.get("MW_PRODUCT_ENTRANT_TOKEN")
    if not token:
        p.error("entrant token environment variable required")
    code, contract = call(a.url, "/contract")
    if (
        code != 200
        or contract.get("version") != "marketworld-product-http-scripted-exam-research-v3"
        or contract.get("ranking_eligible") is not False
        or contract.get("entrant", {}).get("window") != "GET /window"
        or contract.get("entrant", {}).get("decision") != "POST /decision"
    ):
        raise RuntimeError("unexpected product contract before readiness")
    if a.expected_plan_sha is not None:
        commit = contract.get("exam_commitment", {})
        if (
            contract.get("mode") != "scripted-exam-demo"
            or commit.get("plan_sha256") != a.expected_plan_sha
            or commit.get("launch_edition_sha256") != a.expected_launch_sha
        ):
            raise RuntimeError("exam contract commitment differs before readiness")
    if call(a.url, "/ready", token, ready=True)[0] != 200:
        raise RuntimeError("entrant readiness rejected")
    count = 0
    submits = 0
    accepted = 0
    fills = 0
    filled_quantity = 0
    facts: list[dict[str, Any]] = []
    public_events: list[dict[str, Any]] = []
    start = time.monotonic()
    while time.monotonic() - start <= 600:
        code, window = call(a.url, "/window", token)
        if code == 204:
            time.sleep(0.025)
            continue
        if code != 200:
            raise RuntimeError("entrant window unavailable")
        if window.get("terminal") == "completed":
            if window["completed_rounds"] != count:
                raise RuntimeError("terminal decision count differs")
            terminal_code, terminal = call(a.url, "/terminal", token)
            if terminal_code != 200 or terminal["score_eligible"] is not False:
                raise RuntimeError("unexpected terminal result")
            ack = call(a.url, f"/terminal-ack?completed_rounds={count}", token, post=True)
            if ack[0] != 200:
                raise RuntimeError("terminal acknowledgement rejected")
            print(json.dumps({
                "status": "completed", "decisions": count, "submitted": submits,
                "accepted_receipts": accepted, "actual_own_fills": fills,
                "actual_filled_quantity": filled_quantity,
                "private_fact_receipts": facts, "public_event_receipts": public_events,
                "terminal_acknowledged": True, "ranking_eligible": False,
            },sort_keys=True))
            return
        if window["round"] != count + 1:
            raise RuntimeError("unexpected decision sequence")
        count += 1
        if a.expected_plan_sha is not None:
            commit = window.get("exam_commitment", {})
            if (
                commit.get("plan_sha256") != a.expected_plan_sha
                or commit.get("launch_edition_sha256") != a.expected_launch_sha
            ):
                raise RuntimeError("exam commitment differs")
        for receipt in window["previous_receipts"]:
            accepted += int(receipt.get("accepted") is True)
        for fill in window["execution_updates"]["fills"]:
            if fill.get("order_id") == "example-buy" and fill.get("side") == "buy":
                fills += 1
                filled_quantity += fill["quantity"]
        for event in window["world"]["news"]:
            if event["event_id"].startswith(("director-", "physical-director-")):
                public_events.append({"round":count,"event_id":event["event_id"]})
        if "private_physical_fact" in window:
            fact = window["private_physical_fact"]
            facts.append({"round":count,"packet_sha256":digest(fact)})
        obs = window["observation"]
        actions = []
        if a.policy == "one-buy" and count == 1:
            cash = obs["account"]["available_cash_minor"]
            for quote in obs["instruments"]:
                ask = quote["best_ask"]
                symbol = quote["instrument_id"]
                lot = window["trading_rules"]["lot_sizes"][symbol]
                if ask is not None and ask[1] >= lot and ask[0] * lot * 2 <= cash:
                    actions.append({
                        "kind":"submit","order_id":"example-buy","instrument_id":symbol,
                        "side":"buy","price_ticks":ask[0],"quantity":lot,
                    })
                    break
        code, _ = call(a.url, "/decision", token, {
            "protocol":window["protocol"],"round":count,
            "observed_revision":obs["market_revision"],"actions":actions,
        })
        if code != 202:
            raise RuntimeError("decision transport refused observation-bound action")
        submits += len(actions)
    raise RuntimeError("reference agent wall deadline")


if __name__ == "__main__":
    main()
