"""Real loopback query lifecycle and causality, not just TestClient routing."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_trial import run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig, generate_world
from marketworld.scenarios.information_host import InformationHost
from marketworld.scenarios.process_decider import ProcessDecider
from marketworld.scenarios.public_catalog import PublicCompany


def test_loopback_information_host_releases_only_current_window_and_stops():
    world = generate_world(WorldConfig(42, "information_noise", firms=5, background_traders=5))
    profiles = [PublicCompany(f.symbol, f.industry, f.shares) for f in world.firms]
    with InformationHost(profiles, world.history) as host:
        meta = host.release(world.trading[0])
        url = meta["url"]
        through = meta["through"]
        token = meta["observation_token"]
        headers = {"Authorization": "Bearer " + token}
        with pytest.raises(HTTPError) as unauth:
            urlopen(url, timeout=2)
        assert unauth.value.code == 401
        with urlopen(Request(url + f"?through={through}&kind=news", headers=headers),
                     timeout=2) as response:
            page = json.load(response)
            assert page["through"] == through
        assert page["snapshot_release"] == {"day": 0, "window": 0}
        with pytest.raises(HTTPError) as future:
            urlopen(Request(url + f"?through={through + 1}", headers=headers), timeout=2)
        assert future.value.code == 400
        next_meta = host.release(world.trading[1])
        assert next_meta["through"] > through
        with urlopen(Request(url + f"?through={through}&kind=news", headers=headers),
                     timeout=2) as response:
            assert json.load(response) == page
        assert host.public_summary() == {
            "published_windows": 122, "published_records": next_meta["through"],
        }
    assert host.url is None and host._thread is not None and not host._thread.is_alive()


@pytest.mark.integration
def test_actual_external_http_information_trial_recovers(tmp_path):
    agent = tmp_path / "agent"
    agent.mkdir()
    probe = (
        Path(__file__).resolve().parents[1] / "examples/entrants/economic_information_probe.py"
    )
    command = [sys.executable, "-I", "-S", str(probe)]
    with ProcessDecider(command, agent, 10, env=_agent_environment(agent, {})) as decide:
        report = run_economic_trial(
            WorldConfig(42, "information_noise", firms=5, background_traders=5),
            tmp_path / "world", decide, public_information_http=True,
            maker_policy="inventory-v1", liquidity_profile="notional-v1", range_codec="zstd-9",
        )
    assert report["recovery_verified"] and report["decision_windows"] == 180
    assert report["entrant_actions"] > 0 and report["entrant_fills_on_actions"] > 0
    assert report["public_information_http"]["published_windows"] == 300
    assert report["public_information_http"]["published_records"] > 1000
    retained = (tmp_path / "world/report.json").read_text()
    assert "observation_token" not in retained and "http://127.0.0.1:" not in retained
