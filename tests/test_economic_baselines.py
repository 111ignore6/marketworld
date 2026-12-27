"""Public-only benchmark comparators and a bounded operator plan."""
from __future__ import annotations

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

from marketworld.scenarios.baseline_matrix import STRATEGIES, plan_baseline_matrix
from marketworld.scenarios.economic_trial import EconomicDecision, cash_baseline, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig

SCRIPT = Path(__file__).resolve().parents[1] / "examples/entrants/economic_baseline.py"


@pytest.fixture(scope="module")
def public_windows(tmp_path_factory):
    """Actual engine windows; deliberately stop before expensive full matrix."""
    requests = []
    class EnoughPublicWindows(RuntimeError):
        pass
    def capture(request):
        requests.append(json.loads(json.dumps(request)))
        if len(requests) == 14:
            raise EnoughPublicWindows()
        return cash_baseline(request)

    with pytest.raises(EnoughPublicWindows):
        run_economic_trial(
            WorldConfig(3, firms=5, background_traders=5),
            tmp_path_factory.mktemp("baseline-capture") / "world",
            capture,
        )
    return requests


def _external(strategy, requests, seed=123):
    proc = subprocess.run(
        [sys.executable, "-I", "-S", str(SCRIPT), "--strategy", strategy,
         "--policy-seed", str(seed)],
        input="".join(json.dumps(r) + "\n" for r in requests),
        encoding="utf-8", capture_output=True,
        timeout=30, check=True,
    )
    return [json.loads(line) for line in proc.stdout.splitlines()]


def _assert_executable_budget(request, response):
    reply = EconomicDecision.model_validate_json(json.dumps(response))
    assert reply.round == request["round"]
    assert reply.observed_revision == request["observation"]["market_revision"]
    assert len(reply.actions) <= request["max_actions"]
    observation = request["observation"]
    quotes = {q["instrument_id"]: q for q in observation["instruments"]}
    positions = {p["instrument_id"]: p["available_quantity"]
                 for p in observation["account"]["positions"]}
    rules = request.get("trading_rules", {
        "fee_bps": 5, "lot_sizes": dict.fromkeys(quotes, 1),
    })
    cost = 0
    seen = set()
    for action in response["actions"]:
        assert action["kind"] == "submit"
        symbol = action["instrument_id"]
        assert symbol not in seen
        seen.add(symbol)
        quote = quotes[symbol]
        assert not quote["trading_halted"]
        best = quote["best_ask" if action["side"] == "buy" else "best_bid"]
        assert best is not None and action["price_ticks"] == best[0]
        quantity = action["quantity"]
        assert 0 < quantity <= best[1]
        assert quantity % rules["lot_sizes"][symbol] == 0
        if action["side"] == "buy":
            notional = best[0] * quantity
            cost += notional + notional * rules["fee_bps"] // 10_000
        else:
            assert quantity <= positions.get(symbol, 0)
    assert cost <= observation["account"]["available_cash_minor"]


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_actual_public_windows_standard_library_and_determinism(strategy, public_windows):
    assert public_windows[0]["trading_rules"]["fee_bps"] == 5
    assert set(public_windows[0]["trading_rules"]["lot_sizes"].values()) == {1}
    responses = _external(strategy, public_windows)
    assert len(responses) == len(public_windows)
    assert responses == _external(strategy, public_windows)
    for request, response in zip(public_windows, responses, strict=True):
        _assert_executable_budget(request, response)
    if strategy == "cash":
        assert all(not response["actions"] for response in responses)
    elif strategy in ("buy-hold", "equal-weight", "random"):
        assert any(response["actions"] for response in responses)
    elif strategy in ("momentum", "mean-reversion"):
        assert all(not response["actions"] for response in responses[:6])


def _fixture(round_number=1, *, cash=10000):
    return {
        "protocol": "marketworld-economic-window-v1", "round": round_number,
        "max_actions": 16, "observation": {
            "market_revision": round_number,
            "account": {"cash_minor": cash, "available_cash_minor": cash,
                        "reserved_cash_minor": 0, "positions": []},
            "instruments": [
                {"instrument_id": s, "best_bid": [99, 13], "best_ask": [100, 13],
                 "trading_halted": False} for s in ("A", "B", "C", "D", "E", "F")
            ],
        },
        "world": {"day": (round_number - 1) // 6, "reference_ticks": [
            [s, 100] for s in ("A", "B", "C", "D", "E", "F")
        ], "disclosures": []},
        "trading_rules": {"fee_bps": 500, "lot_sizes": dict.fromkeys("ABCDEF", 7)},
        "previous_receipts": [],
    }


def test_rules_cash_depth_halts_and_old_fixed_rules():
    request = _fixture(cash=8000)
    request["observation"]["instruments"][0]["best_ask"] = None
    request["observation"]["instruments"][1]["trading_halted"] = True
    request["observation"]["instruments"][2]["best_ask"] = [100, 3]
    response = _external("equal-weight", [request])[0]
    _assert_executable_budget(request, response)
    assert {a["instrument_id"] for a in response["actions"]} == {"D", "E", "F"}
    assert all(a["quantity"] == 7 for a in response["actions"])
    old = deepcopy(request)
    old.pop("trading_rules")
    old_response = _external("equal-weight", [old])[0]
    _assert_executable_budget(old, old_response)
    assert any(a["quantity"] % 7 for a in old_response["actions"])
    malformed = deepcopy(request)
    malformed["trading_rules"]["lot_sizes"].pop("B")
    with pytest.raises(subprocess.CalledProcessError):
        _external("equal-weight", [malformed])


def test_buy_hold_does_not_sell_and_stops_building_and_random_seed_changes_targets():
    requests = [_fixture(i) for i in range(1, 33)]
    response = _external("buy-hold", requests)
    assert all(a["side"] == "buy" for r in response for a in r["actions"])
    assert all(not r["actions"] for r in response[30:])
    selections = {
        tuple(a["instrument_id"] for a in _external("random", [_fixture()], seed)[0]["actions"])
        for seed in range(10)
    }
    assert len(selections) > 1


def test_random_rebalances_without_assuming_sale_proceeds():
    rows = [_fixture(i, cash=10000) for i in range(1, 7)]
    final = _fixture(7, cash=0)
    final["observation"]["account"]["positions"] = [
        {"instrument_id": s, "quantity": 14, "available_quantity": 7, "reserved_quantity": 7}
        for s in "ABCDEF"
    ]
    # Unexpected reservation -> cancel only previous submitted own IDs; no new orders.
    result = _external("random", rows + [final])
    assert all(action["kind"] == "cancel" for action in result[-1]["actions"])
    assert all(a["order_id"] in {b["order_id"] for b in result[-2]["actions"]}
               for a in result[-1]["actions"])
    for p in final["observation"]["account"]["positions"]:
        p["available_quantity"] = p["quantity"]
        p["reserved_quantity"] = 0
    result = _external("random", rows + [final])
    _assert_executable_budget(final, result[-1])
    assert result[-1]["actions"]
    assert all(a["side"] == "sell" for a in result[-1]["actions"])


def test_matrix_exact_pairs_seed_domains_and_no_dispatch(tmp_path):
    seeds = [123_001, 123_002, 123_003, 123_004, 123_005]
    plan = plan_baseline_matrix(seeds, policy_seed_root=999, entrant_script=SCRIPT)
    assert plan["trial_count"] == 175
    assert len({t["trial_id"] for t in plan["trials"]}) == 175
    pairs = {}
    for t in plan["trials"]:
        pairs.setdefault(t["pair_id"], []).append(t)
        assert t["state"] == "planned"
        assert str(t["world_config"]["seed"]) not in t["entrant_command"]
        assert "--policy-seed" in t["entrant_command"]
    assert len(pairs) == 25
    for trials in pairs.values():
        assert len(trials) == 7
        assert {t["strategy"] for t in trials} == set(STRATEGIES)
        assert len({json.dumps(t["world_config"], sort_keys=True) for t in trials}) == 1
        assert len({t["policy_seed"] for t in trials}) == 1
    alternate = plan_baseline_matrix(
        [x + 100 for x in seeds], policy_seed_root=999, entrant_script=SCRIPT,
    )
    assert [t["policy_seed"] for t in plan["trials"]] == [
        t["policy_seed"] for t in alternate["trials"]
    ]
    assert plan["plan_sha256"] != alternate["plan_sha256"]
    assert plan == plan_baseline_matrix(seeds, policy_seed_root=999, entrant_script=SCRIPT)
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(ValueError):
        plan_baseline_matrix([1, 1], policy_seed_root=1, entrant_script=SCRIPT)
    with pytest.raises(ValueError):
        plan_baseline_matrix(list(range(33)), policy_seed_root=1, entrant_script=SCRIPT)


def test_signal_baselines_choose_opposite_visible_directions_and_disclosed_value():
    requests = []
    for number in range(1, 8):
        request = _fixture(number, cash=100_000)
        request["trading_rules"]["lot_sizes"] = dict.fromkeys("ABCDEF", 1)
        for q in request["observation"]["instruments"]:
            if q["instrument_id"] == "A":
                q["best_bid"], q["best_ask"] = [99 + number, 100], [100 + number, 100]
            elif q["instrument_id"] == "B":
                q["best_bid"], q["best_ask"] = [99 - number, 100], [100 - number, 100]
        requests.append(request)
    rising = _external("momentum", requests)[-1]
    falling = _external("mean-reversion", requests)[-1]
    assert {a["instrument_id"] for a in rising["actions"]} == {"A"}
    assert {a["instrument_id"] for a in falling["actions"]} == {"B"}
    _assert_executable_budget(requests[-1], rising)
    _assert_executable_budget(requests[-1], falling)

    fundamental = _fixture(cash=100_000)
    fundamental["public_company_profiles"] = [{"symbol": s, "shares": 100} for s in "ABCDEF"]
    fundamental["world"]["disclosures"] = [
        {"symbol": s, "published_day": 0, "book_equity_minor": book, "income_minor": income}
        for s, book, income in (("A", 30000, 100), ("B", 10000, 0), ("C", 20000, 10))
    ]
    chosen = _external("fundamental", [fundamental])[0]
    assert {a["instrument_id"] for a in chosen["actions"]} == {"A", "C"}
    _assert_executable_budget(fundamental, chosen)
    fundamental["world"]["disclosures"][0]["published_day"] = 1
    with pytest.raises(subprocess.CalledProcessError):
        _external("fundamental", [fundamental])


def test_multiple_buys_exact_fee_budget():
    request = _fixture(cash=1050)
    request["trading_rules"] = {"fee_bps": 5000, "lot_sizes": dict.fromkeys("ABCDEF", 1)}
    response = _external("random", [request])[0]
    _assert_executable_budget(request, response)
    assert len(response["actions"]) == 2
    assert sum(a["quantity"] for a in response["actions"]) == 7
