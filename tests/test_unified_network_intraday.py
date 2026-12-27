"""Explicit model/cadence composition with real exchange, HTTP and independent audit."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from marketworld.control.api import control_app
from marketworld.control.economics import PROFILES, settings_for
from marketworld.control.registry import RunRegistry
from marketworld.scenarios import economic_trial
from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_trial import run_economic_trial
from marketworld.scenarios.economic_world import PublicSentiment, WorldConfig
from marketworld.scenarios.http_decider import HTTPDecisionBridge
from marketworld.scenarios.network_statements import (
    NETWORK_STATEMENT_VERSION,
    NetworkStatementProjector,
)
from marketworld.scenarios.network_world import WORLD_MODEL, generate_network_world
from marketworld.scenarios.pacing import NANOSECONDS, TrialTiming, WindowPacer

TOKEN = "local-intraday-network-operator"
AUTH = {"Authorization": "Bearer " + TOKEN}


def test_network_intraday_cadence_preserves_actual_daily_truth_and_release():
    for scenario in ("speculation", "supply_crisis", "information_noise", "transition"):
        config = WorldConfig(42, scenario, firms=5, background_traders=5)
        original = generate_network_world(config)
        fine = generate_network_world(replace(config, windows_per_day=24))
        assert original.truth == fine.truth and original.summary == fine.summary
        assert original.history == fine.history
        assert original.ledger_sha256 != fine.ledger_sha256  # different committed schedule
        assert len(original.trading) == 180 and len(fine.trading) == 720
        coarse_sentiment, fine_sentiment = PublicSentiment(6), PublicSentiment(24)
        coarse_projector = NetworkStatementProjector(original)
        fine_projector = NetworkStatementProjector(fine)
        for old, new in zip(original.history, fine.history, strict=True):
            assert coarse_sentiment.update(old) == fine_sentiment.update(new)
            assert coarse_projector.release(old) == fine_projector.release(new)
        for i, view in enumerate(fine.trading):
            statement = fine_projector.release(view)
            sentiment = fine_sentiment.update(view)
            if i % 4 == 0:
                public = original.trading[i // 4]
                assert replace(view, window=view.window // 4) == public
                assert sentiment == coarse_sentiment.update(public)
                assert statement == coarse_projector.release(public)
            else:
                assert not view.news and not view.disclosures and not statement


@pytest.mark.integration
def test_real_network_intraday_http_terminal_and_typed_audit(tmp_path: Path, monkeypatch):
    """Actual 720 market/180 HTTP decisions at test-only 5/5, injected pacing clock."""
    ticks = [100 * NANOSECONDS]

    def sleep(seconds):
        ticks[0] += round(seconds * NANOSECONDS)

    monkeypatch.setattr(
        economic_trial,
        "WindowPacer",
        lambda period, windows: WindowPacer(
            period,
            windows,
            clock_ns=lambda: ticks[0],
            sleeper=sleep,
        ),
    )
    # Small integration fixture only; production typed phase4 remains 12/50.
    monkeypatch.setitem(PROFILES, "phase4", (5, 5, 30))
    with RunRegistry(tmp_path / "registry") as registry:
        with TestClient(control_app(registry, token=TOKEN)) as client:
            created = client.post(
                "/control/runs/economic",
                headers=AUTH,
                json={
                    "request_id": "network-intraday-fixture",
                    "settings": {
                        "seed": 42,
                        "scenario": "information_noise",
                        "profile": "phase4",
                        "world_model": WORLD_MODEL,
                        "timing_mode": "paced-intraday",
                        "decision_timeout_seconds": 4.0,
                        "entrant": "http",
                        "max_wall_seconds": 4500,
                        "public_information_http": True,
                        "public_statements_http": True,
                        "history_mode": "continuous-v1",
                    },
                },
            )
            assert created.status_code == 201
            run_id = created.json()["run_id"]
            record = registry.get(run_id)
            settings = settings_for(record)
            world = Path(record.workspace) / "world"
            route = "/control/runs/" + run_id
            assert client.get(route + "/economic-evaluation", headers=AUTH).status_code == 400
            registry.transition(run_id, "start")
            agent = tmp_path / "agent"
            agent.mkdir()
            session = tmp_path / "session.private.json"
            script = (
                Path(__file__).resolve().parents[1] / "examples/entrants/economic_http_entrant.py"
            )
            with HTTPDecisionBridge(4) as bridge:
                session.write_text(
                    json.dumps(
                        {
                            "url": bridge.url,
                            "entrant_token": bridge.token,
                        }
                    ),
                    encoding="utf-8",
                )
                entrant = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-S",
                        str(script),
                        "--session",
                        str(session),
                        "--check-intraday",
                        "--check-information",
                        "--idle-timeout",
                        "180",
                    ],
                    env=_agent_environment(agent, {}),
                    cwd=agent,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                try:
                    report = run_economic_trial(
                        settings.world_config(),
                        world,
                        bridge,
                        budget=settings.budget(),
                        background_group_traders=settings.background_group_traders,
                        timing=TrialTiming("paced-intraday", 4),
                        public_information_http=True,
                        public_statements_http=True,
                        history_mode="continuous-v1",
                        maker_policy="inventory-v1",
                        liquidity_profile="notional-v1",
                        range_codec="zstd-9",
                        world_model=WORLD_MODEL,
                    )
                    assert entrant.wait(timeout=10) == 0
                finally:
                    session.unlink(missing_ok=True)
                    if entrant.poll() is None:
                        entrant.kill()
                        entrant.wait(timeout=10)
            assert report["background_group_traders"] == settings.background_group_traders
            assert report["http_terminal_acknowledged"] is True
            assert report["market_windows"] == 720 and report["decision_windows"] == 180
            assert report["timing"]["schedule"]["completed_windows"] == 720
            assert report["timing"]["schedule"]["observed_formal_seconds"] == 3600
            assert report["entrant_accepted"] > 0 and report["entrant_fills_on_actions"] > 0
            assert report["formal_tick_offset"] == 120
            assert report["independent_metrics"]["observation_count"] == 722
            assert report["independent_metrics"]["end_tick"] == 841
            assert report["network_accounting"]["independent_recovery_verified"]
            assert report["public_information_http"]["financial_statement_version"] == (
                NETWORK_STATEMENT_VERSION
            )
            assert report["public_information_http"]["published_financial_statements"] == 740
            assert report["public_information_http"]["published_windows"] == 840
            registry.transition(run_id, "complete")
            result = client.get(route + "/economic-evaluation", headers=AUTH)
            assert result.status_code == 200, result.text
            verified = result.json()
            assert verified["market_windows"] == 720 and verified["decision_windows"] == 180
            assert verified["network_accounting"] == report["network_accounting"]
            assert verified["market_quote_tape_sha256"] == report["market_quote_tape_sha256"]
            assert verified["state_fingerprint"] == report["state_fingerprint"]
            assert (
                client.get(
                    route + "/artifacts/world/private-network-ledger.jsonl", headers=AUTH
                ).status_code
                == 404
            )
            snapshot = client.get(route + "/economic-market", headers=AUTH).json()
            assert snapshot["verified_completed_artifact"] and snapshot["latest_window"] == 720
            tape_path = world / "public-market-tape.jsonl"
            tape = tape_path.read_bytes()
            rows = [json.loads(line) for line in tape.splitlines()]
            assert len(rows) == 720 and [r["logical_tick"] for r in rows] == list(range(121, 841))
            rows[400]["quotes"][0]["cumulative_volume"] += 1
            tampered = b"".join(
                json.dumps(
                    row,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode()
                + b"\n"
                for row in rows
            )
            tape_path.write_bytes(tampered)
            assert client.get(route + "/economic-market", headers=AUTH).status_code == 400
            # Even the recomputed declaration cannot forge the actual quote replay.
            report_path = world / "report.json"
            original_report = report_path.read_bytes()
            try:
                changed = {**report, "market_quote_tape_sha256": sha256(tampered).hexdigest()}
                report_path.write_text(json.dumps(changed), encoding="utf-8")
                assert client.get(route + "/economic-evaluation", headers=AUTH).status_code == 400
            finally:
                tape_path.write_bytes(tape)
                report_path.write_bytes(original_report)
            print(
                json.dumps(
                    {
                        "scope": "injected pacing clock; actual matching/HTTP/independent replay",
                        "market_windows": report["market_windows"],
                        "decision_windows": 180,
                        "entrant_fills": report["entrant_fills_on_actions"],
                        "state_fingerprint": report["state_fingerprint"],
                        "wall_seconds": report["wall_seconds"],
                        "tape_sha256": report["market_quote_tape_sha256"],
                        "network_sha256": report["network_accounting"]["ledger_sha256"],
                        "network_cash_minor": report["network_accounting"]["final_money_minor"],
                        "terminal_ack": True,
                        "formal_samples": 722,
                    }
                )
            )
