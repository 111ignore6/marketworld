"""Independent entrant verifies every intervening public market quote cohort."""
import json
import runpy
import sys
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

probe = runpy.run_path(str(Path(__file__).with_name("economic_information_probe.py")))


def verify_quote_cohorts(request, previous=0, previous_tick=None):
    """Read the complete causal cohort since the previous decision cursor."""
    assert request["timing"]["mode"] == "paced-intraday"
    if "market_window" in request:  # explicit cadence metadata on unified host
        assert request["market_window"] == 4 * (request["round"] - 1) + 1
        assert request["timing"]["market_window_period_seconds"] == 5
        assert request["timing"]["decision_stride"] == 4
        assert request["timing"]["decision_period_seconds"] == 20
    info = request["public_information_http"]
    endpoint = info["url"]
    assert urlsplit(endpoint).hostname == "127.0.0.1"
    header = {"Authorization": "Bearer " + info["observation_token"]}
    query = urlencode({
        "through": info["through"], "after": previous, "kind": "market-quote", "limit": 128,
    })
    with urlopen(Request(endpoint + "?" + query, headers=header), timeout=2) as response:
        page = json.load(response)
    assert not page["has_more"] and page["through"] == info["through"]
    current = request["tick"]
    observations = {q["instrument_id"]: q for q in request["observation"]["instruments"]}
    ticks = [current] if previous_tick is None else list(range(previous_tick + 1, current + 1))
    expected = {(tick, symbol) for tick in ticks for symbol in observations}
    seen = set()
    for row in page["records"]:
        data, symbol = row["data"], row["symbol"]
        key = data["logical_tick"], symbol
        assert key in expected and key not in seen
        seen.add(key)
        if key[0] == current:
            observed = observations[symbol]
            for field in (
                "best_bid", "best_ask", "last_price_ticks", "last_trade_tick",
                "cumulative_volume", "cumulative_turnover_minor", "trading_halted",
            ):
                assert data[field] == observed[field]
            assert data["market_revision"] == request["observation"]["market_revision"]
    assert seen == expected
    return info["through"], current


def main():
    previous = 0
    previous_tick = None
    for line in sys.stdin:
        request = json.loads(line)
        probe["verify_information"](request)
        previous, previous_tick = verify_quote_cohorts(request, previous, previous_tick)
        print(json.dumps(probe["decide"](request)), flush=True)


if __name__ == "__main__":
    main()
