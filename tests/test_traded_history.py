"""Real separate V14 prehistory matching and formal score isolation."""
import json
from contextlib import closing
from pathlib import Path

from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.traded_history import HISTORY_RUN, audit_history
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.v10_init import read_manifest


def test_traded_history_real_through_recovery_and_isolated_formal_score(tmp_path: Path) -> None:
    config = WorldConfig(42, "supply_crisis", firms=5, background_traders=10)
    root = tmp_path / "history"
    seen = []

    def decide(request):
        if request["round"] == 1:
            seen.append(request)
            basis = request["public_traded_history_basis"]
            assert basis["continuous_with_formal_exchange"] is False
            assert len(request["public_traded_history"]) == 600
            assert {bar["day"] for bar in request["public_traded_history"]} == set(range(-120, 0))
            assert not request["execution_updates"]["fills"]
        else:
            assert "public_traded_history" not in request
        return cash_baseline(request)

    traded = run_economic_trial(config, root, decide, history_mode="traded-v1")
    control = run_economic_trial(config, tmp_path / "reference", cash_baseline)
    assert len(seen) == 1
    assert traded["decision_windows"] == control["decision_windows"] == 180
    for key in ("state_fingerprint", "independent_metrics", "terminal_liquidation",
                "public_projection_sha256", "background_fills_on_actions"):
        assert traded[key] == control[key]
    assert traded["traded_prehistory"]["recovery_verified"]
    manifest = read_manifest(root / "prehistory-manifest.json")
    assert manifest.seed != config.seed
    assert len(manifest.participants) == 10
    assert all(p.participant_id != "entrant" for p in manifest.participants)
    bars, fingerprint, actions = audit_history(
        root / "prehistory.sqlite3", manifest, list(range(-120, 0)),
    )
    assert actions > 0
    assert fingerprint == traded["traded_prehistory"]["state_fingerprint"]
    assert bars == json.loads((root / "public-traded-history.json").read_text())
    assert bars == seen[0]["public_traded_history"]
    # Independently reconstruct per-day per-symbol fills from the durable ledger.
    groups = {}
    with closing(_HybridReadStore(root / "prehistory.sqlite3")) as store:
        for event in store.iter_timeline(HISTORY_RUN, include_trades=True):
            if event["event_type"] != "submit_order":
                continue
            for trade in event["trades"]:
                key = (event["tick"] - 121, trade["instrument_id"])
                groups.setdefault(key, []).append((trade["price_ticks"], trade["quantity"]))
    assert groups
    assert len(groups) < len(bars)
    for bar in bars:
        executions = groups.get((bar["day"], bar["symbol"]), [])
        prices = [p for p, _ in executions]
        assert bar["trade_count"] == len(prices)
        assert bar["volume"] == sum(q for _, q in executions)
        expected = (prices[0], max(prices), min(prices), prices[-1]) if prices else (None,) * 4
        fields = ("open_ticks", "high_ticks", "low_ticks", "close_ticks")
        assert tuple(bar[k] for k in fields) == expected


def test_historical_public_inputs_do_not_depend_on_future_scenario() -> None:
    from marketworld.scenarios.economic_world import generate_world

    baseline = generate_world(WorldConfig(42, "normal", firms=5, background_traders=10))
    for scenario in ("speculation", "information_noise", "supply_crisis", "transition"):
        candidate = generate_world(WorldConfig(42, scenario, firms=5, background_traders=10))
        assert candidate.history == baseline.history
