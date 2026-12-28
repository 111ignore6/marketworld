"""Replay a fixed independently observed manual order fixture through actual live HTTP."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from participant_pilot import run
from pilot import canonical, request

HERE = Path(__file__).resolve().parent
# Original independent first-use fixture, archived before this metadata patch.
FIXTURE_SOURCE = "5c0457cd0ec3c4cdc34ddde0bac07cf10837ec5a"


def main(root: Path):
    root.mkdir()
    log = []
    with subprocess.Popen(
        [
            sys.executable,
            str(HERE / "participant_pilot.py"),
            str(root / "market"),
            "--seconds",
            "3",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as proc:
        try:
            login = json.loads(proc.stdout.readline())
            url, token = login["url"], login["entrant_token"]

            def state(tick):
                end = time.monotonic() + 30
                while time.monotonic() < end:
                    status, s = request(url, "/participant/state", token=token)
                    assert status == 200 and s["tick"] <= tick
                    if s["tick"] == tick:
                        assert s["accepting"] and 0 < s["remaining_ms"] <= 3000
                        log.append({"kind": "state", "value": s})
                        return s
                    time.sleep(0.05)
                raise RuntimeError("missed input window")

            def submit(s, aid, kind, **kwargs):
                body = {
                    "action_id": aid,
                    "kind": kind,
                    "expected_tick": s["tick"],
                    "expected_revision": s["revision"],
                    **kwargs,
                }
                code, response = request(url, "/participant/actions", token=token, body=body)
                assert code == 200 and response["receipt"]["accepted"]
                log.append({"kind": "action", "body": body, "value": response})
                return response

            s = state(1)
            assert s["revision"] == 104 and s["own_fill_feed"]["total_seen"] == 0
            entry = submit(
                s,
                "entry-f08",
                "submit",
                order_id="buy-f08",
                symbol="F08",
                side="buy",
                limit_ticks=1231,
                quantity=7,
            )
            assert entry["receipt"]["trades"][0]["quantity"] == 7
            s = state(2)
            assert s["revision"] == 288 and s["own_fill_feed"]["total_seen"] == 1
            q = next(x for x in s["observation"]["instruments"] if x["instrument_id"] == "F08")
            assert q["best_bid"] == [1231, 2] and q["best_ask"] == [1232, 11828]
            passive = submit(
                s,
                "rest-f08",
                "submit",
                order_id="rest-f08-order",
                symbol="F08",
                side="buy",
                limit_ticks=1230,
                quantity=11,
            )
            assert passive["remaining_quantity"] == 11 and passive["receipt"]["trades"] == []
            s = state(3)
            assert s["revision"] == 475
            own = s["own_orders"]
            assert (
                len(own) == 1
                and own[0]["order_id"] == "rest-f08-order"
                and own[0]["remaining_quantity"] == 4
            )
            # Crucial: genuine durable own fill after originating submit receipt, not inference.
            rows = [f for f in s["own_fill_feed"]["recent"] if f["order_id"] == "rest-f08-order"]
            assert sum(f["quantity"] for f in rows) == 7
            assert all(f["executed_at"] == 3 and f["price_ticks"] == 1230 for f in rows)
            assert s["own_fill_feed"]["total_seen"] == 1 + len(rows)
            assert "own_fill_feed" not in request(url, "/public")[1]
            cancelled = submit(s, "cancel-rest", "cancel", order_id="rest-f08-order")
            assert cancelled["receipt"]["remaining_quantity"] == 4
            assert cancelled["receipt"]["released_cash_minor"] == 4923
            # No forced liquidation: reviewer had residual shares; keep exact positions.
            s = state(8)
            assert s["last_window"] and s["total_windows"] == 8
            proc.communicate(timeout=10)
            assert proc.returncode == 0
            final = json.loads((root / "market/participant-result.json").read_bytes())
            assert final["pilot_session_closed"] and not final["liquidated"]
            assert final["participant_state"]["remaining_ms"] == 0
            pos = next(p for p in final["valuation"]["positions"] if p["instrument_id"] == "F08")
            assert pos["quantity"] == 14
            ev = json.loads((root / "market/evidence.json").read_bytes())
            regen = run(root / "regenerated", 1, replay=root / "market/private-director.jsonl")
            for key in ("fingerprint", "journal_head", "trace", "actor_actions", "cash_minor"):
                assert ev[key] == regen[key], key
            (root / "passive-acceptance.json").write_bytes(
                canonical(
                    {
                        "fixture_source": FIXTURE_SOURCE,
                        "research_only": True,
                        "partial": True,
                        "passive_actual_fills": rows,
                        "partial_cancel_remaining": 4,
                        "terminal_residual": pos,
                        "terminal_mark": final["valuation"],
                        "commands": log,
                        "replay_equal": True,
                        "fingerprint": ev["fingerprint"],
                    }
                )
            )
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    main(p.parse_args().output)
