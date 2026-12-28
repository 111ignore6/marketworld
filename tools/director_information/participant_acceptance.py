"""Use only documented HTTP CLI endpoints; actual manual-style operator/entrant commands."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from participant_pilot import run
from pilot import canonical

HERE = Path(__file__).resolve().parent


def accept(root: Path):
    root.mkdir()
    commands = []
    with subprocess.Popen(
        [
            sys.executable,
            str(HERE / "participant_pilot.py"),
            str(root / "market"),
            "--seconds",
            "18",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as market:
        try:
            assert market.stdout is not None
            login = json.loads(market.stdout.readline())
            url = login["url"]
            # Each role's subprocess has its own credential; strip the other variable.
            clean = {k: v for k, v in os.environ.items() if not k.startswith("MW_DIRECTOR_")}
            operator = dict(clean, MW_DIRECTOR_OPERATOR_TOKEN=login["operator_token"])
            entrant = dict(clean, MW_DIRECTOR_ENTRANT_TOKEN=login["entrant_token"])

            def call(role, kind, body=None, expected=200):
                cmd = [sys.executable, str(HERE / "client.py"), url, kind]
                if body is not None:
                    cmd += [
                        "--action-json" if kind == "action" else "--event-json",
                        json.dumps(body),
                    ]
                r = subprocess.run(cmd, env=role, text=True, capture_output=True, timeout=6)
                assert r.stdout, (kind, r.stderr)
                response = json.loads(r.stdout)
                assert response["status"] == expected, (kind, response)
                commands.append({"kind": kind, "request": body, **response})
                return response["response"]

            def until(tick):
                end = time.monotonic() + 60
                while time.monotonic() < end:
                    s = call(entrant, "participant-state")
                    if s["tick"] == tick:
                        return s
                    assert s["tick"] < tick, s["tick"]
                    time.sleep(0.5)
                raise RuntimeError("missed boundary")

            def event(s, name, kind, audience, release, **extra):
                return {
                    "event_id": "director-" + name,
                    "kind": kind,
                    "audience": audience,
                    "industry": "materials",
                    "release_tick": release,
                    "expected_tick": s["tick"],
                    "expected_revision": s["revision"],
                    **extra,
                }

            def action(s, aid, kind, **extra):
                return {
                    "action_id": aid,
                    "kind": kind,
                    "expected_tick": s["tick"],
                    "expected_revision": s["revision"],
                    **extra,
                }

            s = until(1)
            op = call(operator, "state")
            rumor = event(
                op,
                "warning",
                "rumor",
                "entrant:entrant",
                3,
                headline="Unverified distributor warning: material shortage possible.",
                signal_bps=5000,
            )
            call(operator, "event", rumor, 201)
            call(operator, "event", event(op, "reference", "truth", "public", 2, symbol="F01"), 201)
            call(entrant, "action", action(s, "hold1", "hold"))
            assert call(entrant, "participant-state")["explicit_hold"]
            # Wrong scopes fail even with syntactically valid body.
            call(operator, "participant-state", expected=403)
            s = until(3)
            assert any(n["event_id"] == "director-warning" for n in s["news"])
            assert len(call(operator, "public")["news"]) == 1
            assert s["observation"]["account"]["available_cash_minor"] == 100_000_000
            quote = next(q for q in s["observation"]["instruments"] if q["instrument_id"] == "F01")
            assert quote["best_ask"] and quote["best_bid"]
            price, quantity = quote["best_ask"]
            qty = min(10, quantity)
            buy = action(
                s,
                "actual-buy",
                "submit",
                order_id="buy",
                symbol="F01",
                side="buy",
                limit_ticks=price,
                quantity=qty,
            )
            badenv = dict(clean, MW_DIRECTOR_ENTRANT_TOKEN=login["operator_token"])
            call(badenv, "action", buy, 403)
            actual = call(entrant, "action", buy)
            assert actual["receipt"]["accepted"] and actual["receipt"]["trades"]
            assert call(entrant, "action", buy) == actual
            r = call(entrant, "action", {**buy, "quantity": qty + 1}, 409)
            assert "different payload" in r["error"]
            stale = action(
                s,
                "stale",
                "submit",
                order_id="stale",
                symbol="F01",
                side="buy",
                limit_ticks=price,
                quantity=qty,
            )
            assert "stale" in call(entrant, "action", stale, 409)["error"]
            s = call(entrant, "participant-state")
            assert s["observation"]["account"]["cash_minor"] < 100_000_000
            assert any(
                p["instrument_id"] == "F01" and p["quantity"] == qty
                for p in s["observation"]["account"]["positions"]
            )
            resting = action(
                s,
                "rest-order",
                "submit",
                order_id="rest",
                symbol="F01",
                side="buy",
                limit_ticks=1,
                quantity=1,
            )
            rr = call(entrant, "action", resting)
            assert rr["receipt"]["accepted"] and rr["remaining_quantity"] == 1
            s = call(entrant, "participant-state")
            assert [o["order_id"] for o in s["own_orders"]] == ["rest"]
            cancelled = call(entrant, "action", action(s, "cancel-rest", "cancel", order_id="rest"))
            assert cancelled["receipt"]["accepted"]
            s = call(entrant, "participant-state")
            assert not s["own_orders"]
            op = call(operator, "state")
            corr = event(
                op,
                "retract",
                "correction",
                "entrant:entrant",
                5,
                corrects_event_id="director-warning",
            )
            err = call(operator, "event", {**corr, "headline": "wrong extra field"}, 409)
            assert "headline generated automatically" in err["error"]
            call(operator, "event", corr, 201)

            s = until(5)
            assert s["news"][-1]["corrects_event_id"] == "director-warning"
            quote = next(q for q in s["observation"]["instruments"] if q["instrument_id"] == "F01")
            sell = action(
                s,
                "actual-sell",
                "submit",
                order_id="sell",
                symbol="F01",
                side="sell",
                limit_ticks=quote["best_bid"][0],
                quantity=qty,
            )
            r = call(entrant, "action", sell)
            assert r["receipt"]["accepted"] and r["receipt"]["trades"]
            s = call(entrant, "participant-state")
            hold = action(s, "hold5", "hold")
            call(entrant, "action", hold)
            assert call(entrant, "action", hold)["accepted"]
            s = call(entrant, "participant-state")
            assert s["explicit_hold"]
            call(entrant, "action", action(s, "after-hold", "hold"), 409)
            assert all(p["quantity"] == 0 for p in s["observation"]["account"]["positions"])
            market.communicate(timeout=90)
            assert market.returncode == 0
            result = json.loads((root / "market/evidence.json").read_bytes())
            assert [x["event_type"] for x in result["actor_actions"]] == [
                "submit_order",
                "submit_order",
                "cancel_order",
                "submit_order",
            ]
            assert [x["tick"] for x in result["actor_actions"]] == [3, 3, 3, 5]
            replayed = run(root / "regenerated", 1, replay=root / "market/private-director.jsonl")
            for key in ("fingerprint", "journal_head", "trace", "actor_actions", "cash_minor"):
                assert result[key] == replayed[key], key
            (root / "acceptance.json").write_bytes(
                canonical(
                    {
                        "commands": commands,
                        "research_only": True,
                        "partial": True,
                        "real_exchange_actions": 4,
                        "explicit_holds": [1, 5],
                        "no_decision_tick_distinct": True,
                        "replay_equal": True,
                        "cash_delta_minor": result["cash_minor"] - 100_000_000,
                        "fingerprint": result["fingerprint"],
                        "journal_head": result["journal_head"],
                    }
                )
            )
        finally:
            if market.poll() is None:
                market.kill()
                market.communicate()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    accept(p.parse_args().output)
