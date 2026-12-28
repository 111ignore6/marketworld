"""Small stdlib external client for installed accelerated paced research sessions."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlencode

from marketworld.scenarios.product_client import call


def main(argv: Sequence[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("url")
    p.add_argument(
        "command",
        choices=(
            "contract",
            "history",
            "feed",
            "public",
            "ready",
            "status",
            "window",
            "private-fills",
            "decision",
            "terminal",
            "ack",
        ),
    )
    p.add_argument("--after", type=int, default=0)
    p.add_argument("--file", type=Path)
    p.add_argument("--json")
    p.add_argument("--rounds", type=int, default=180)
    p.add_argument("--snapshot-id")
    p.add_argument("--observed-revision", type=int)
    p.add_argument("--sequence", type=int)
    p.add_argument("--trade-index", type=int)
    p.add_argument("--terminal-sha256")
    a = p.parse_args(argv)
    if a.terminal_sha256 is not None and (a.command != "ack" or len(a.terminal_sha256) != 64
            or any(x not in "0123456789abcdef" for x in a.terminal_sha256)):
        p.error("terminal digest must be 64 lowercase hex characters on ack")
    if a.command == "private-fills" and (not a.snapshot_id or a.observed_revision is None
            or a.sequence is None or a.trade_index is None):
        p.error("private-fills requires snapshot id, observed revision, sequence and trade index")
    if a.command == "feed" and a.after < 0:
        p.error("nonnegative feed cursor required")
    if (a.file or a.json) and a.command != "decision":
        p.error("decision payload only")
    if a.file and a.json:
        p.error("provide one JSON source")
    if a.command == "decision" and not (a.file or a.json):
        p.error("decision requires JSON body")
    token = os.environ.get("MW_PRODUCT_ENTRANT_TOKEN", "")
    path = "/" + a.command
    if a.command == "feed":
        path = f"/market-feed?after={a.after}"
    if a.command == "ack":
        path = f"/terminal-ack?completed_rounds={a.rounds}"
        if a.terminal_sha256 is not None:
            path += f"&terminal_sha256={a.terminal_sha256}"
    if a.command == "private-fills":
        path += "?" + urlencode({"snapshot_id": a.snapshot_id, "round": a.rounds,
                                "observed_revision": a.observed_revision,
                                "sequence": a.sequence, "trade_index": a.trade_index})
    body = json.loads(a.json or a.file.read_text(encoding="utf-8")) if (a.json or a.file) else None
    code, response = call(
        a.url, path, token, body, ready=a.command == "ready", post=a.command == "ack"
    )
    print(json.dumps({"status": code, "response": response}, ensure_ascii=False))
    if code >= 400:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
