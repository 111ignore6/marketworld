"""Inert offline evidence comparison v2. No trading or raw-ledger certification."""
import argparse
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

LIVE_SHA = "feb043cfc3b352651159f6005b441a2cea4baf7c77d7ea586eafd330070c017c"
PRIOR_SHA = "72d34c4f95ff08beba1cf8cb80a2e831dd089747ef6254ada0fa2e65db323a4e"
SEMANTIC_FIELDS = (
    "complete_sealed_head_sequence", "complete_tape_trade_count",
    "durable_action_count", "ledger_and_tape_replayed",
    "ordered_actions_and_trades_sha256", "public_projection_sha256",
)
TOP_FIELDS = (
    "ledger_sha256", "history_boundary", "pre_release_public_sha256",
    "prehistory_sha256", "public_release", "valuation",
)
REACTION_FIELDS = (
    "pre_disclosure_prefix_sha256", "pre_disclosure_actions",
    "reaction_actions", "reaction_fills",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def member(raw, expected, name):
    require(hashlib.sha256(raw).hexdigest() == expected, "original ZIP digest differs")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        require(z.testzip() is None, "ZIP CRC differs")
        return json.loads(z.read(name))


def compare(live_bytes, prior_bytes):
    live = member(live_bytes, LIVE_SHA, "live-result.json")
    prior = member(prior_bytes, PRIOR_SHA, "pair-result.json")
    original_adverse = member(prior_bytes, PRIOR_SHA, "adverse.json")
    require(prior["status"] == "verified"
            and prior["rows"][1] == original_adverse
            and live["status"] == "comparison-mismatch",
            "original outcomes must be preserved")
    row = live["row"]
    base = original_adverse
    require(row["status"] == base["status"] == "verified"
            and row["score_eligible"] is base["score_eligible"] is False
            and row["ranking_eligible"] is base["ranking_eligible"] is False,
            "original individual qualification evidence differs")
    require(all(live["comparison"][key] == base[key]
                for key in (*TOP_FIELDS, "actual_tape", "reaction")),
            "embedded comparator differs from original prior artifact")
    left, right = row["actual_tape"], base["actual_tape"]
    require(left["ledger_and_tape_replayed"] is right["ledger_and_tape_replayed"] is True,
            "native individual chain/tape replay evidence required")
    require(set(left) == set(right) == set(SEMANTIC_FIELDS) | {"complete_sealed_head_sha256"},
            "unexpected comparator fields")
    for key in SEMANTIC_FIELDS:
        require(left[key] == right[key], "semantic tape mismatch: " + key)
    for key in TOP_FIELDS:
        require(row[key] == base[key], "economic/public mismatch: " + key)
    for key in REACTION_FIELDS:
        require(row["reaction"][key] == base["reaction"][key], "reaction mismatch: " + key)
    actual_head = left["complete_sealed_head_sha256"]
    prior_head = right["complete_sealed_head_sha256"]
    require(all(re.fullmatch(r"[0-9a-f]{64}", h) for h in (actual_head, prior_head))
            and actual_head != prior_head,
            "original cross-run chain mismatch must remain visible")
    receipt = row["live_receipt"]
    require(receipt["before"] == receipt["after"] == receipt["request"]["boundary"]
            and receipt["before"]["completed_decisions"] == 36
            and receipt["before"]["tick"] == 156,
            "live boundary evidence mismatch")
    return {
        "version": "physical-live-offline-semantic-comparison-v2",
        "status": "sanitized-evidence-semantic-match",
        "original_native_status": "comparison-mismatch",
        "original_native_ci_green": False,
        "raw_private_chain_reverified_offline": False,
        "native_individual_chain_tape_replay_evidence": True,
        "prior_zip_sha256": PRIOR_SHA, "live_zip_sha256": LIVE_SHA,
        "prior_raw_chain_head": prior_head, "live_raw_chain_head": actual_head,
        "semantic_field_count": len(SEMANTIC_FIELDS) + len(TOP_FIELDS) + len(REACTION_FIELDS),
        "scope": "offline original sanitized evidence comparison only; no new market run",
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("live_zip", type=Path)
    p.add_argument("prior_zip", type=Path)
    a = p.parse_args()
    print(json.dumps(compare(a.live_zip.read_bytes(), a.prior_zip.read_bytes()), sort_keys=True))
