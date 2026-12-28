import pathlib, json, sys, os, time, subprocess, urllib.request, urllib.error, concurrent.futures, statistics

P = pathlib.Path(sys.argv[1]).resolve()
P.mkdir()

# Verify the exact known fixture bytes independently; native wheel default may have CRLF.
import hashlib
import marketworld
expected_fixture = '2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5'
installed_fixture = pathlib.Path(marketworld.__file__).parent / 'scenarios/fixtures/exam_stimulus_known_demo.json'
installed_sha = hashlib.sha256(installed_fixture.read_bytes()).hexdigest() if installed_fixture.is_file() else None
explicit_fixture = pathlib.Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else installed_fixture
assert hashlib.sha256(explicit_fixture.read_bytes()).hexdigest() == expected_fixture
fallback = installed_sha != expected_fixture
print(json.dumps({'installed_fixture_sha256': installed_sha, 'expected_fixture_sha256': expected_fixture, 'explicit_fixture_fallback': fallback}), flush=True)


def arm(on):
    d = P / ("on" if on else "off")
    d.mkdir()
    with (d / "stderr").open("w") as err:
        p = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "marketworld.scenarios.paced_http_full_runtime",
                str(d / "run"),
                "--profile",
                "v2-scripted",
                *(["--source-plan", str(explicit_fixture)] if fallback else []),
                *(["--aggregate-top-depth"] if on else []),
            ],
            env=os.environ.copy(),
            stdout=subprocess.PIPE,
            stderr=err,
            text=True,
        )
        try:
            line = p.stdout.readline()
            if not line:
                err.flush()
                # No credential line was received: retain bounded exception type/message, never stdout or raw trace.
                last = (d / "stderr").read_text(encoding="utf-8", errors="replace").splitlines()[-1:]
                raise RuntimeError("host startup before credentials: " + (last[0][:350] if last else "no stderr"))
            h = json.loads(line)
            base = h["url"]
            token = h["entrant_token"]

            def req(path, method="GET", body=None, bearer=False):
                hdr = {"X-MarketWorld-Terminal-Ack": "v1"}
                if bearer:
                    hdr["Authorization"] = "Bearer " + token
                data = (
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
                        urllib.request.Request(base + path, method=method, data=data, headers=hdr),
                        timeout=3,
                    ) as r:
                        return r.status, None if r.status == 204 else json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, None

            c, contract = req("/contract")
            assert c == 200 and ("market_depth" in contract) == on
            c, depth = req("/market-depth?after=0")
            assert c == (200 if on else 404)
            if on:
                assert depth["latest_market_window"] == 0 and not depth["windows"]
                assert req("/market-depth?after=1")[0] == 409
            while True:
                c, hist = req("/history")
                if c == 200:
                    break
                assert c == 409
                time.sleep(0.03)
            assert req("/ready", "POST", bearer=True)[0] == 200
            for i in range(1, 5):
                while True:
                    c, w = req("/window", bearer=True)
                    if c == 200:
                        break
                    assert c == 204
                    time.sleep(0.01)
                assert w["round"] == i
                if i == 4:
                    c, feed = req("/market-feed?after=0")
                    assert c == 200 and len(feed["windows"]) == 13
                    if on:
                        c, depth = req("/market-depth?after=0")
                        assert c == 200 and len(depth["windows"]) == 13
                        assert req("/market-depth?after=0") == (200, depth)
                        assert (
                            req("/market-depth?after=14")[0] == 409
                            and req("/market-depth?after=-1")[0] == 409
                        )
                        for f, v in zip(feed["windows"], depth["windows"]):
                            assert (
                                f["market_window"] == v["market_window"]
                                and f["logical_tick"] == v["logical_tick"]
                                and f["market_revision"] == v["market_revision"]
                            )
                            for q, z in zip(f["quotes"], v["instruments"]):
                                assert set(z) == {"instrument_id", "bid", "ask", "trading_halted"}
                                for side in ("bid", "ask"):
                                    a = z[side]
                                    qv = q["best_" + side]
                                    if a is None:
                                        assert qv is None
                                    else:
                                        assert (
                                            set(a)
                                            == {
                                                "price_ticks",
                                                "first_fifo_quantity",
                                                "aggregate_quantity",
                                            }
                                            and [a["price_ticks"], a["first_fifo_quantity"]] == qv
                                            and a["aggregate_quantity"]
                                            >= a["first_fifo_quantity"]
                                            > 0
                                        )
                    else:
                        depth = None
                    return feed, depth, hist["history_sha256"], contract
                assert (
                    req(
                        "/decision",
                        "POST",
                        {
                            "protocol": w["protocol"],
                            "round": i,
                            "observed_revision": w["observation"]["market_revision"],
                            "actions": [],
                        },
                        bearer=True,
                    )[0]
                    == 202
                )
        finally:
            p.terminate()
            p.wait(timeout=10)


from marketworld.market.compact_book import CompactOrderBook
from marketworld.market.models import Order, Side

book = CompactOrderBook("F01")
for i, qty in enumerate((1, 999)):
    assert book.submit(Order(str(i), str(i), "F01", Side.SELL, 100, qty, 0)) == []
assert book.best_ask == (100, 1)
level = book.top_price_depth(Side.SELL)
assert level and level.first_fifo_quantity == 1 and level.aggregate_quantity == 1000
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
    a, b = ex.map(arm, [False, True])
assert a[2] == b[2]
assert [x["projection_sha256"] for x in a[0]["windows"]] == [
    x["projection_sha256"] for x in b[0]["windows"]
]
d = b[1]["windows"]
diff = [
    {
        "market_window": x["market_window"],
        "instrument_id": q["instrument_id"],
        "side": side,
        **q[side],
    }
    for x in d
    for q in x["instruments"]
    for side in ("bid", "ask")
    if q[side] and q[side]["aggregate_quantity"] != q[side]["first_fifo_quantity"]
]
result = {
    "scope": "actual short 20/100 Linux source, opt-in vs default, exact same public projection all13; intentional stop round4 pending",
    "actual_windows": 13,
    "same_old_projection": True,
    "depth_cells": 13 * 20 * 2,
    "non_equal_fifo_aggregate_cells": len(diff),
    "sample": diff[:10],
    "median_capture_ms": statistics.median([q["capture_elapsed_ns"] / 1e6 for q in d]),
    "max_capture_ms": max(q["capture_elapsed_ns"] / 1e6 for q in d),
    "default_route404": True,
    "future_negative_cursor409": True,
    "exact_repeat": True,
    "installed_fixture_sha256": installed_sha,
    "explicit_fixture_fallback": fallback,
    "fixture_fifo1_aggregate1000": True,
}
assert diff
(P / "safe-result.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
print(json.dumps(result))
