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

PROTOCOL = "marketworld-decision-window-v1.1"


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    args = parser.parse_args()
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
                if message["protocol"] != PROTOCOL:
                    raise RuntimeError("unsupported decision protocol")
                reply = {
                    "protocol": PROTOCOL, "round": message["round"],
                    "observed_revision": message["observation"]["market_revision"],
                    "actions": choose(message),
                }
                process.stdin.write(json.dumps(reply, allow_nan=False) + "\n")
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
