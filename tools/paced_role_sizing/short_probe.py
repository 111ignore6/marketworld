"""Actual short local entrant test of explicit role sizing; no completed trial."""

import concurrent.futures
import hashlib
import json
import os
import pathlib
import platform
import subprocess
import sys
import time
import urllib.error
import urllib.request

from marketworld.scenarios.paced_http_full_plan import LADDER_SHAPE, ROLE_SIZING, ROLE_SIZING_SOURCE_SHA, Plan
from marketworld.scenarios.paced_http_full_runtime import KNOWN_LADDER_PLAN, KNOWN_SIZING_PLAN, KNOWN_PLANS
import marketworld

ROOT = pathlib.Path(sys.argv[1]).resolve()
ROOT.mkdir()
fixture = (
    pathlib.Path(marketworld.__file__).parent / "scenarios/fixtures/exam_stimulus_known_demo.json"
)
assert (
    hashlib.sha256(fixture.read_bytes()).hexdigest()
    == "2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
)
for p in ("v1", "v2-scripted"):
    assert Plan(p, fixture).commitment == KNOWN_PLANS[p]
assert Plan("v2-scripted", fixture, market_shape=LADDER_SHAPE).commitment == KNOWN_LADDER_PLAN
try:
    Plan("v1", fixture, market_shape=LADDER_SHAPE)
except ValueError:
    pass
else:
    raise AssertionError("unsupported mode admitted")


assert Plan("v2-scripted", fixture, role_sizing=ROLE_SIZING).commitment == KNOWN_SIZING_PLAN
for fmt,shape in (("v1",None),("v2-scripted",LADDER_SHAPE)):
    try:
        Plan(fmt,fixture,market_shape=shape,role_sizing=ROLE_SIZING)
    except ValueError:
        pass
    else:
        raise AssertionError("unsupported sizing combination admitted")

def arm(sizing):
    d = ROOT / ("sizing" if sizing else "default")
    d.mkdir()
    with (d / "stderr").open("w", encoding="utf-8") as err:
        p = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                "-m",
                "marketworld.scenarios.paced_http_full_runtime",
                str(d / "market"),
                "--profile",
                "v2-scripted",
                "--aggregate-top-depth",
                *(["--role-sizing", ROLE_SIZING] if sizing else []),
            ],
            env=os.environ.copy(),
            stdout=subprocess.PIPE,
            stderr=err,
            text=True,
            encoding="utf-8",
        )
        try:
            line = p.stdout.readline()
            if not line:
                err.flush()
                last = (d / "stderr").read_text(errors="replace").splitlines()[-1:]
                raise RuntimeError(
                    "startup before credential: " + (last[0][:350] if last else "no stderr")
                )
            h = json.loads(line)
            base = h["url"]
            token = h["entrant_token"]
            expected = KNOWN_SIZING_PLAN if sizing else KNOWN_PLANS["v2-scripted"]

            def request(path, method="GET", body=None, auth=False):
                hdr = {"X-MarketWorld-Terminal-Ack": "v1"}
                if auth:
                    hdr["Authorization"] = "Bearer " + token
                raw = (
                    json.dumps(body).encode()
                    if body is not None
                    else b""
                    if method == "POST"
                    else None
                )
                if body is not None:
                    hdr["Content-Type"] = "application/json"
                try:
                    with urllib.request.urlopen(
                        urllib.request.Request(base + path, method=method, data=raw, headers=hdr),
                        timeout=5,
                    ) as r:
                        return r.status, None if r.status == 204 else json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, None

            status, c = request("/contract")
            assert (
                status == 200
                and c["plan_commitment"] == expected
                and h["plan_commitment"] == expected
            )
            assert (
                ("role_sizing" in c) == sizing
                and not c["ranking_eligible"]
                and not c["score_eligible"]
            )
            if sizing:
                assert c["role_sizing"]["candidate_source_sha256"] == ROLE_SIZING_SOURCE_SHA
            deadline = time.monotonic() + 360
            while time.monotonic() < deadline:
                status, history = request("/history")
                if status == 200:
                    break
                assert status == 409
                time.sleep(0.05)
            else:
                raise AssertionError("history incomplete")
            assert (
                len(history["reference_history"]) == 120 and len(history["traded_history"]) == 2400
            )
            status, ready = request("/ready", "POST", auth=True)
            assert status == 200 and ready["terminal_ack"] == "v1"
            receipt = None
            chosen = None
            for i in range(1, 5):
                while True:
                    status, w = request("/window", auth=True)
                    if status == 200:
                        break
                    assert status == 204
                    time.sleep(0.01)
                assert w["round"] == i and w["plan_commitment"] == expected
                if i == 1:
                    q = next(
                        q
                        for q in sorted(
                            w["observation"]["instruments"], key=lambda x: x["instrument_id"]
                        )
                        if q["best_ask"] and not q["trading_halted"]
                    )
                    chosen = q["instrument_id"]
                    actions = [
                        {
                            "kind": "submit",
                            "order_id": "short-shape-one-share",
                            "instrument_id": chosen,
                            "side": "buy",
                            "price_ticks": q["best_ask"][0],
                            "quantity": 1,
                        }
                    ]
                else:
                    actions = []
                if i == 2:
                    receipt = w["previous_receipts"][0]
                    assert (
                        receipt["accepted"] and sum(x["quantity"] for x in receipt["trades"]) == 1
                    )
                    assert len(w["execution_updates"]["fills"]) == 1
                if i == 4:
                    status, feed = request("/market-feed?after=0")
                    assert status == 200 and len(feed["windows"]) == 13
                    status, depth = request("/market-depth?after=0")
                    assert status == 200 and len(depth["windows"]) == 13
                    assert request("/market-depth?after=0") == (200, depth)
                    assert (
                        request("/terminal", auth=True)[0] == 409
                        and request("/terminal-ack?completed_rounds=180", "POST", auth=True)[0]
                        == 409
                    )
                    for a, b in zip(feed["windows"], depth["windows"]):
                        assert (
                            a["market_revision"] == b["market_revision"]
                            and a["logical_tick"] == b["logical_tick"]
                        )
                        for q, z in zip(a["quotes"], b["instruments"]):
                            assert q["instrument_id"] == z["instrument_id"] and set(z) == {
                                "instrument_id",
                                "trading_halted",
                                "bid",
                                "ask",
                            }
                            for side in ("bid", "ask"):
                                if z[side] is not None:
                                    assert [
                                        z[side]["price_ticks"],
                                        z[side]["first_fifo_quantity"],
                                    ] == q["best_" + side] and z[side]["aggregate_quantity"] >= z[
                                        side
                                    ]["first_fifo_quantity"]
                    return {
                        "history": history["history_sha256"],
                        "contract_plan": expected,
                        "world": [x["world"] for x in feed["windows"]],
                        "first_depth": depth["windows"][0]["instruments"],
                        "first_quote_hash": feed["windows"][0]["projection_sha256"],
                        "instrument": chosen,
                        "first_fill": receipt["trades"][0],
                        "terminal_rejected_before_completion": True,
                        "last_market_window": 13,
                    }
                status, reply = request(
                    "/decision",
                    "POST",
                    {
                        "protocol": w["protocol"],
                        "round": i,
                        "observed_revision": w["observation"]["market_revision"],
                        "actions": actions,
                    },
                    auth=True,
                )
                assert status == 202 and reply["status"] == "received"
        finally:
            p.terminate()
            p.wait(timeout=10)


with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
    a, b = ex.map(arm, [False, True])
assert (
    a["history"] == b["history"]
    and a["world"] == b["world"]
    and a["contract_plan"] != b["contract_plan"]
)
assert a["first_quote_hash"] != b["first_quote_hash"] and a["instrument"] == b["instrument"]


def safe(x):
    return {k: v for k, v in x.items() if k not in ("world", "first_depth")} | {
        "first_depth_chosen": next(
            q for q in x["first_depth"] if q["instrument_id"] == x["instrument"]
        )
    }


result = {
    "platform": platform.platform(),
    "actual_short_market_windows_each": 13,
    "same_history_and_public_world": True,
    "independent_known_plans": True,
    "intentional_stop_before_fourth_decision": True,
    "no_terminal_completion_or_ack": True,
    "default": safe(a),
    "sizing": safe(b),
    "candidate_source_sha256": ROLE_SIZING_SOURCE_SHA,
}
(ROOT / "safe-result.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
print(json.dumps(result), flush=True)
