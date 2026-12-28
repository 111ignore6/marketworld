"""Small stdlib external client for installed accelerated paced research sessions."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Sequence
from pathlib import Path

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
            "decision",
            "terminal",
            "ack",
        ),
    )
    p.add_argument("--after", type=int, default=0)
    p.add_argument("--file", type=Path)
    p.add_argument("--json")
    p.add_argument("--rounds", type=int, default=180)
    a = p.parse_args(argv)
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
    body = json.loads(a.json or a.file.read_text(encoding="utf-8")) if (a.json or a.file) else None
    code, response = call(
        a.url, path, token, body, ready=a.command == "ready", post=a.command == "ack"
    )
    print(json.dumps({"status": code, "response": response}, ensure_ascii=False))
    if code >= 400:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
