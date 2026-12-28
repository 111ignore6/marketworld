"""Distinct operator and recipient CLI processes on a running 20/100 market."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def manual(root: Path) -> None:
    root.mkdir()
    commands = []
    with subprocess.Popen(
        [
            sys.executable,
            str(HERE / "pilot.py"),
            str(root / "market"),
            "--mode",
            "interactive",
            "--seconds",
            "6",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as market:
        try:
            assert market.stdout is not None
            login = json.loads(market.stdout.readline())
            url = login["url"]
            operator = dict(os.environ, MW_DIRECTOR_OPERATOR_TOKEN=login["operator_token"])
            participant = dict(os.environ, MW_DIRECTOR_ENTRANT_TOKEN=login["entrant_token"])

            def call(action, env, *, body=None, expected=200):
                command = [sys.executable, str(HERE / "client.py"), url, action]
                if body is not None:
                    command += ["--event-json", json.dumps(body)]
                r = subprocess.run(command, env=env, capture_output=True, text=True, timeout=5)
                data = json.loads(r.stdout)
                assert data["status"] == expected, (action, data)
                commands.append({"action": action, "body": body, **data})
                return data["response"]

            def until(tick):
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    s = call("state", operator)
                    if s["tick"] == tick:
                        return s
                    assert s["tick"] < tick, s
                    time.sleep(0.1)
                raise RuntimeError("missed live operator window")

            s = until(1)

            def event(name, kind, audience, target, **extra):
                return {
                    "event_id": "director-" + name,
                    "kind": kind,
                    "audience": audience,
                    "industry": "materials",
                    "release_tick": target,
                    "expected_tick": s["tick"],
                    "expected_revision": s["revision"],
                    **extra,
                }

            rumor = event(
                "early-report",
                "rumor",
                "entrant:entrant",
                3,
                headline="Distributor's unconfirmed warning of possible materials shortage.",
                signal_bps=5000,
            )
            call("event", participant, body=rumor, expected=403)
            call("event", operator, body=rumor, expected=201)
            call(
                "event",
                operator,
                body=event("observed-fact", "truth", "public", 2, symbol="F01"),
                expected=201,
            )
            before = call("public", participant)
            assert not before["news"]
            s = until(3)
            private = call("entrant", participant)
            public = call("public", participant)
            assert [n["event_id"] for n in private["news"]] == [
                "director-observed-fact",
                "director-early-report",
            ]
            assert [n["event_id"] for n in public["news"]] == ["director-observed-fact"]
            call("entrant", operator, expected=403)
            s = until(4)
            call(
                "event",
                operator,
                body=event(
                    "retract",
                    "correction",
                    "entrant:entrant",
                    5,
                    corrects_event_id="director-early-report",
                ),
                expected=201,
            )
            s = until(5)
            after = call("entrant", participant)
            assert after["news"][-1]["corrects_event_id"] == "director-early-report"
            assert len(call("public", participant)["news"]) == 1
            market.communicate(timeout=30)
            assert market.returncode == 0
            evidence = json.loads((root / "market/evidence.json").read_bytes())
            assert evidence["entrant_actions"] == [] and evidence["recovered_read_only"]
            (root / "manual-cli.json").write_text(
                json.dumps(
                    {
                        "operator_and_recipient_separate_processes": True,
                        "scripted_manual_choices": True,
                        "operator_choice": (
                            "public verified reference; selective unconfirmed rumor; "
                            "scoped correction"
                        ),
                        "recipient_choice": (
                            "hold; no participant strategy integration in interactive mode"
                        ),
                        "commands": commands,
                        "partial_fingerprint": evidence["fingerprint"],
                        "journal_head": evidence["journal_head"],
                    },
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
        finally:
            if market.poll() is None:
                market.kill()
                market.communicate()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    manual(p.parse_args().output)
