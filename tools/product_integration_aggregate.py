"""Independent cross-artifact product research proof, not official admission."""

import argparse
import json
from pathlib import Path

from marketworld.scenarios.product_research import digest


def aggregate(root: Path, source: str, native: bool = True) -> dict:
    arms = {}
    summaries = {}
    for arm in ("physical", "public", "rehearsal", "fact-control", "fact-selective"):
        folder = root / arm
        evidence = json.loads((folder / "summary.json").read_bytes())
        if native:
            assert evidence["platform"] == "Windows" and evidence["pointer_bits"] == 64
            assert evidence["machine"].lower() in ("amd64", "x86_64")
            assert evidence["source"] == source
        report = evidence["report"]
        assert evidence["research_only"] and not evidence["rank_eligible"]
        assert report["http_terminal_acknowledged"] and report["decision_windows"] == 180
        assert report["ranking_eligible"] is False and report["score_eligible"] is False
        prev = "0" * 64
        rows = (folder / "market/private-product-journal.jsonl").read_bytes().splitlines()
        for i, line in enumerate(rows, 1):
            row = json.loads(line)
            h = row.pop("sha256")
            assert row["seq"] == i and row["prev"] == prev and digest(row) == h
            prev = h
        assert report["product_proof"]["journal"]["journal_sha256"] == prev
        assert report["product_proof"]["journal"]["rows"] == len(rows)
        tape = [
            json.loads(line)
            for line in (folder / "market/public-window-evidence.jsonl").read_text().splitlines()
        ]
        assert len(tape) == 180
        arms[arm] = (report, tape)
        summaries[arm] = evidence
    p, b = arms["public"], arms["rehearsal"]
    assert p[1][:2] == b[1][:2]
    assert [row["public_sentiment_bps"]["materials"] for row in p[1][:5]] == [0, 0, 5000, 4843, 0]
    assert [row["public_sentiment_bps"]["materials"] for row in b[1][:5]] == [0] * 5
    assert p[0]["product_proof"]["journal"]["public_events"] == 2
    assert b[0]["product_proof"]["journal"]["events"] == 0
    assert (
        p[0]["product_proof"]["market"]["ordered_actions_and_trades_sha256"]
        != (b[0]["product_proof"]["market"]["ordered_actions_and_trades_sha256"])
    )
    control, selective = arms["fact-control"][0], arms["fact-selective"][0]
    assert control["public_projection_sha256"] == selective["public_projection_sha256"]
    assert (
        control["network_accounting"]["ledger_sha256"]
        == selective["network_accounting"]["ledger_sha256"]
    )
    assert (
        summaries["fact-control"]["pre_d6_action_sha256"]
        == summaries["fact-selective"]["pre_d6_action_sha256"]
    )
    assert (
        summaries["fact-control"]["pre_d6_action_count"]
        == summaries["fact-selective"]["pre_d6_action_count"]
        == 31603
    )
    assert control["product_proof"]["journal"]["verified_physical_fact_round"] is None
    assert selective["product_proof"]["journal"]["verified_physical_fact_round"] == 37
    assert "private_physical_fact_evidence" not in control
    assert selective["private_physical_fact_evidence"]["delivery_count"] == 1
    return {
        "research_only": True,
        "score_eligible": False,
        "ranking_eligible": False,
        "source": source,
        "arms": list(arms),
        "fact_pair_same_public_economy_and_pre_D6_tape": True,
        "fact_selective_executable_return": selective["research_terminal_liquidation"][
            "full_liquidation_return"
        ],
        "fact_control_executable_return": control["research_terminal_liquidation"][
            "full_liquidation_return"
        ],
        "public_prefix_equal": True,
        "background_submit_delta": p[0]["background_submitted"] - b[0]["background_submitted"],
        "background_fill_delta": p[0]["background_fills_on_actions"]
        - b[0]["background_fills_on_actions"],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--source", required=True)
    p.add_argument("--local", action="store_true")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    result = aggregate(a.root, a.source, native=not a.local)
    a.output.write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
    print(result)
