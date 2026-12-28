"""Small stdlib reference CLI/client. Never sends paths or agent source to server."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def call(
    url: str,
    path: str,
    token: str = "",
    body: Any = None,
    *,
    ready: bool = False,
    post: bool = False,
) -> tuple[int, Any]:
    u = urlsplit(url)
    if not (
        u.scheme == "http"
        and u.hostname == "127.0.0.1"
        and u.port
        and not (u.path or u.query or u.fragment or u.username or u.password)
    ):
        raise ValueError("explicit loopback URL required; use secured tunnel for external host")
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    if ready:
        headers["X-MarketWorld-Terminal-Ack"] = "v1"
    req = Request(
        url + path,
        data=json.dumps(body, separators=(",", ":")).encode()
        if body is not None
        else b""
        if (ready or post)
        else None,
        headers=headers,
    )
    try:
        with urlopen(req, timeout=5) as r:
            return r.status, None if r.status == 204 else json.load(r)
    except HTTPError as r:
        return r.code, json.load(r)


def summary(window: dict[str, Any]) -> dict[str, Any]:
    profiles = {r["symbol"]: r["industry"] for r in window["public_company_profiles"]}
    obs = window["observation"]
    return {
        "round": window["round"],
        "tick": window["tick"],
        "observed_revision": obs["market_revision"],
        "protocol": window["protocol"],
        "max_actions": window["max_actions"],
        "issuer_quotes": [
            {
                "symbol": q["instrument_id"],
                "industry": profiles[q["instrument_id"]],
                "best_bid": q["best_bid"],
                "best_ask": q["best_ask"],
                "last_price_ticks": q["last_price_ticks"],
                "last_trade_tick": q["last_trade_tick"],
            }
            for q in obs["instruments"]
        ],
        "public_news": [
            {**n, "affected_issuers": [k for k, v in profiles.items() if v == n["industry"]]}
            for n in window["world"]["news"]
        ],
        "private_news": [
            {**n, "affected_issuers": [k for k, v in profiles.items() if v == n["industry"]]}
            for n in window["private_news"]
        ],
        "own_account": obs["account"],
        "own_orders": window["own_orders"],
        "execution_updates": window["execution_updates"],
        "previous_receipts": window["previous_receipts"],
        **(
            {"private_physical_fact": window["private_physical_fact"]}
            if "private_physical_fact" in window
            else {}
        ),
        **({"exam_commitment": window["exam_commitment"]} if "exam_commitment" in window else {}),
        "quote_semantics": window["quote_semantics"],
        "trading_rules": window["trading_rules"],
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("url")
    p.add_argument(
        "command",
        choices=(
            "contract",
            "ready",
            "status",
            "window",
            "public",
            "decision",
            "terminal",
            "ack",
            "operator-state",
            "event",
            "physical",
        ),
    )
    p.add_argument("--json")
    p.add_argument("--file", type=Path, help="read JSON locally, never transmit a filesystem path")
    p.add_argument("--rounds", type=int)
    p.add_argument("--summary", action="store_true", help="concise current scoped decision view")
    a = p.parse_args()
    paths = {
        "contract": "/contract",
        "ready": "/ready",
        "status": "/status",
        "window": "/window",
        "public": "/public",
        "decision": "/decision",
        "terminal": "/terminal",
        "ack": "/terminal-ack",
        "operator-state": "/operator/state",
        "event": "/operator/events",
        "physical": "/operator/physical",
    }
    role = "OPERATOR" if a.command in ("operator-state", "event", "physical") else "ENTRANT"
    token = os.environ.get("MW_PRODUCT_" + role + "_TOKEN", "")
    if a.command == "ack":
        if not a.rounds or a.rounds < 1:
            p.error("--rounds required")
        paths["ack"] += f"?completed_rounds={a.rounds}"
    if a.json and a.file:
        p.error("provide one JSON source")
    body = json.loads(a.json or a.file.read_text()) if (a.json or a.file) else None
    status, result = call(
        a.url, paths[a.command], token, body, ready=a.command == "ready", post=a.command == "ack"
    )
    if a.summary and a.command == "window" and status == 200 and "observation" in result:
        result = summary(result)
    print(json.dumps({"status": status, "response": result}, ensure_ascii=False))
    if status >= 400:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
