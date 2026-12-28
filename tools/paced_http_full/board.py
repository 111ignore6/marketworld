"""Unranked actual full accelerated V1/V2 functional diagnostics, not a contest ranking."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from marketworld.scenarios.product_research import canonical, digest

PRECOMMIT_SHA = "ea7a334d637850810a96ba74f0c5391c7d1907b53663b084978858d83f0bd7c8"
PLANS = {
    "v1": "bca0315b1f11eeb2bf897ca387af997a1fa2fa0b7e7d8a88afe2762bb341d1fc",
    "v2-scripted": "827c61370b98c1362558f906163ceba639620372bcd3445f751d7b900fd22ff4",
}


def make_board(precommit: Path, summaries: list[Path], native: bool):
    if hashlib.sha256(precommit.read_bytes()).hexdigest() != PRECOMMIT_SHA:
        raise ValueError("wrong frozen precommit")
    rows = [json.loads(p.read_bytes()) for p in summaries]
    if len(rows) != 2 or {r["profile"] for r in rows} != set(PLANS):
        raise ValueError("missing/duplicate functional profile")
    for r in rows:
        if native and r.get("native_windows_x64") is not True:
            raise ValueError("native board requires actual Windows receipts")
        if (
            r["plan_sha256"] != PLANS[r["profile"]]
            or r["actual_market_windows"] != 720
            or r["actual_decisions"] != 180
            or r["actual_http_public_quotes"] != 14400
            or r["independent_replay"] is not True
            or r["terminal_ack"] is not True
            or r["ranking_eligible"] is not False
            or r["score_eligible"] is not False
            or r["full_hour_completed"] is not False
        ):
            raise ValueError("incomplete actual profile")
    rows.sort(key=lambda r: r["profile"])
    return {
        "schema": "marketworld-exam-registry-research-v1",
        "edition_sha256": PRECOMMIT_SHA,
        "receipt_root_sha256": digest(rows),
        "public_board": {
            "schema": "marketworld-paced-accelerated-engineering-board-v1",
            "manifest_sha256": PRECOMMIT_SHA,
            "formal_admission": "blocked",
            "ranking_eligible": False,
            "score_eligible": False,
            "verified_profiles": 2,
            "native_windows": native,
            "profiles": rows,
            "composite": None,
            "note": (
                "Different V1/V2 market models: functional diagnostics only, no ranking or "
                "common-seed skill inference. Full 720/180; actual hour not run."
            ),
        },
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--precommit", type=Path, required=True)
    p.add_argument("--summary", type=Path, action="append", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--native", action="store_true")
    a = p.parse_args()
    b = make_board(a.precommit, a.summary, a.native)
    a.out.write_bytes(canonical(b) + b"\n")
    print(digest(b))


if __name__ == "__main__":
    main()
