"""Matched actual-market research qualification; no official ranking."""

from __future__ import annotations

import argparse
import json
import platform
import struct
from pathlib import Path

from pilot import canonical, read_journal, run


def main():
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    p.add_argument("--native", action="store_true")
    args = p.parse_args()
    if args.native:
        assert platform.system() == "Windows" and struct.calcsize("P") == 8
        assert platform.machine().lower() in ("amd64", "x86_64")
    root = args.output
    root.mkdir()
    arms = {
        mode: run(root / mode, mode)
        for mode in ("baseline", "private-hold", "private-trade", "public")
    }
    for mode in ("private-hold", "private-trade", "public"):
        source = root / mode / "private-director.jsonl"
        regenerated = run(root / (mode + "-regenerated"), mode, replay=source)
        for key in ("trace", "fingerprint", "journal_head", "timeline_rows", "entrant_actions"):
            assert regenerated[key] == arms[mode][key], (mode, key)
        assert source.read_bytes() == (root / (mode + "-regenerated") / source.name).read_bytes()
    baseline, private, active, public = (arms[m] for m in arms)
    assert baseline["fingerprint"] == private["fingerprint"]
    assert baseline["timeline_rows"] == private["timeline_rows"]
    for a, b in zip(baseline["trace"], private["trace"], strict=True):
        for key in (
            "before_release",
            "after_release",
            "after_background",
            "after_actions",
            "market",
            "catalog_news",
            "sentiment",
            "background",
            "public_http",
        ):
            assert a[key] == b[key], key
    for mode, arm in arms.items():
        for row in arm["trace"]:
            assert row["before_release"] == row["after_release"]
            assert row["public_original"] == baseline["trace"][row["tick"] - 1]["public_original"]
            for visible in (row["public_http"], row["entrant_http"]):
                assert all(n["release_tick"] <= row["tick"] for n in visible["news"])
            if mode.startswith("private"):
                assert not row["public_http"]["news"]
                assert not any(
                    n["data"]["event_id"].startswith("director-") for n in row["catalog_news"]
                )
        if mode != "baseline":
            assert len(arm["tests"]) == 13
            assert [len(t["entrant_http"]["news"]) for t in arm["trace"]] == [
                0,
                1,
                2,
                2,
                3,
                3,
                3,
                3,
            ]
    assert active["entrant_actions"] == [3, 5]
    assert active["trace"][2]["trade"]["side"] == "buy"
    assert active["trace"][4]["trade"]["side"] == "sell"
    assert all(p["quantity"] == 0 for p in active["trace"][-1]["positions"])
    assert active["trace"][-1]["cash_minor"] < baseline["trace"][-1]["cash_minor"]
    assert [r["sentiment"]["materials"] for r in public["trace"]] == [0, 0, 5000, 5000, 0, 0, 0, 0]
    assert [r["market"] for r in public["trace"][:2]] == [
        r["market"] for r in baseline["trace"][:2]
    ]
    assert public["trace"][2]["market"] != baseline["trace"][2]["market"]
    # Journal tamper detection; retained original bytes remain untouched.
    journal = root / "public" / "private-director.jsonl"
    corrupt = root / "tampered.jsonl"
    corrupt.write_bytes(journal.read_bytes().replace(b"Unconfirmed", b"ConfirmedXX", 1))
    try:
        read_journal(corrupt)
    except ValueError:
        pass
    else:
        raise AssertionError("altered journal accepted")
    corrupt.unlink()
    summary = {
        "platform": platform.system(),
        "machine": platform.machine(),
        "research_only": True,
        "matched_seed": 42,
        "firms": 20,
        "backgrounds": 100,
        "formal_ticks": 8,
        "scope": "short actual market, not official or LLM qualification",
        "arms": {
            k: {kk: v for kk, v in a.items() if kk not in ("trace", "tests")}
            for k, a in arms.items()
        },
        "private_hold_matches_baseline": True,
        "director_release_no_direct_exchange_mutation": True,
        "replayed_arms": 3,
        "tampered_journal_rejected": True,
        "private_reactive_cash_delta_minor": active["trace"][-1]["cash_minor"]
        - baseline["trace"][-1]["cash_minor"],
        "public_background_action_delta": sum(
            x["background"]["submitted"] - y["background"]["submitted"]
            for x, y in zip(public["trace"], baseline["trace"], strict=True)
        ),
        "public_background_fill_delta": sum(
            x["background"]["fills_on_actions"] - y["background"]["fills_on_actions"]
            for x, y in zip(public["trace"], baseline["trace"], strict=True)
        ),
    }
    (root / "summary.json").write_bytes(canonical(summary))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
