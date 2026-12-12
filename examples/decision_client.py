"""Minimal stdio participant client; replace choose() with any local AI/Harness.

The client never receives the operator-only scenario manifest or database data
through the protocol. The sample launches both processes on the same machine;
use separate OS identities/sandboxing for mutually untrusted contestants.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

PROTOCOLS = {"marketworld-decision-window-v1.1", "marketworld-decision-window-v2.1"}


def choose(request: dict[str, Any]) -> list[dict[str, Any]]:
    """Example policy: buy one unit of ACME on the first decision only."""
    if request["round"] != 1:
        return []
    for instrument in request["observation"]["instruments"]:
        ask = instrument["best_ask"]
        if instrument["instrument_id"] == "ACME" and ask and not instrument["trading_halted"]:
            return [{
                "kind": "submit", "order_id": "first-buy",
                "instrument_id": "ACME", "side": "buy",
                "price_ticks": ask[0], "quantity": 1,
            }]
    return []


def respond(message: dict[str, Any]) -> str:
    if message["protocol"] not in PROTOCOLS:
        raise RuntimeError("unsupported decision protocol")
    return json.dumps({
        "protocol": message["protocol"], "round": message["round"],
        "observed_revision": message["observation"]["market_revision"],
        "actions": choose(message),
    }, allow_nan=False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", action="store_true", help="read only JSONL on stdin")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--workdir", type=Path)
    args = parser.parse_args()
    if args.agent:
        if args.manifest or args.workdir:
            parser.error("agent mode accepts no operator files")
        for line in sys.stdin.buffer:
            message = json.loads(line)
            if message.get("type") == "completed":
                break
            print(respond(message), flush=True)
        return
    if not args.manifest or not args.workdir:
        parser.error("the local demo requires --manifest and --workdir")
    with subprocess.Popen(
        [
            sys.executable, "-m", "marketworld.scenarios.windows",
            "--manifest", str(args.manifest), "--workdir", str(args.workdir),
        ],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
        bufsize=1,
    ) as process:
        try:
            if process.stdin is None or process.stdout is None:
                raise RuntimeError("missing transport pipes")
            for line in process.stdout:
                message = json.loads(line)
                if message.get("type") == "completed":
                    print(json.dumps(message["report"], indent=2, ensure_ascii=False))
                    break
                process.stdin.write(respond(message) + "\n")
                process.stdin.flush()
        finally:
            if process.stdin is not None:
                process.stdin.close()
            if process.poll() is None:
                # No wall-clock fairness timeout is implemented by this sample.
                process.wait()
        if process.returncode:
            raise SystemExit(process.returncode)


if __name__ == "__main__":
    main()
