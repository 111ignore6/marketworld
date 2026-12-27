"""Verify exact four paired native research cells against frozen PR29 comparator."""

import argparse
import json
from pathlib import Path

from stochastic_joint_research_validation import (
    read_json,
    source_hashes,
    validate_cell_provenance,
    verify_native_checkout,
)

JOINT_VERSION = "joint-schedule-anchor-role-v1-research"
JOINT_ANCHOR = "reference-on-untraded-v1"
JOINT_ROLES = "seeded-stratified-v1"
SCENES = ("information_noise", "supply_crisis")
MODELS = ("economic-world-v1", "economic-network-accounting-v2")


def aggregate(directory: Path, source: str, reference: dict, modules: dict) -> dict:
    expected = {(r["scene"], r["model"]): r for r in reference["results"]}
    required = {(s, m) for s in SCENES for m in MODELS}
    if set(expected) != required or len(reference["results"]) != 4:
        raise ValueError("invalid frozen reference coverage")
    found = {}
    for file in directory.rglob("result.json"):
        row = read_json(file)
        validate_cell_provenance(row, read_json(file.with_name("input.json")), source, modules)
        inp = row["input"]
        key = (inp["scene"], inp["model"])
        if key not in required or key in found:
            raise ValueError("unexpected or duplicate research cell")
        assert inp["source"] == source and inp["platform"] == "Windows"
        assert inp["firms"] == 20 and inp["background_traders"] == 100
        assert inp["history_days"] == 120 and inp["formal_windows"] == 180
        assert inp["joint_version"] == JOINT_VERSION
        assert row["status"] == "research-completed"
        assert all(
            row[k] is True
            for k in (
                "recovery_verified",
                "offline_read_only_replay_verified",
                "joint_manifest_verified",
                "no_official_report",
                "matrix_admission_rejected",
                "public_prefix_verified",
            )
        )
        assert row["observations"]["seen"] == 180 and row["observations"]["hidden_keys"] == 0
        joint = row["joint_manifest"]
        assert joint["joint_version"] == JOINT_VERSION
        assert joint["market_policy_settings"]["maker_quote_anchor_policy"] == JOINT_ANCHOR
        assert joint["market_policy_settings"]["background_role_allocation_policy"] == JOINT_ROLES
        assert joint["schedule"] == inp["schedule_commitment"]

        old = expected[key]
        assert inp["seed"] == old["seed"]
        assert inp["schedule_commitment"] == old["schedule_commitment"]
        assert row["observations"]["world_projection_sha256"] == old["world_projection_sha256"]
        assert row["observations"]["news"] == old["news"]
        assert row["eligibility"] == old["eligibility"]
        found[key] = {
            "result": row,
            "paired_exogenous_match": True,
            "durable_action_delta": row["durable_actions"] - old["durable_actions"],
            "database_byte_delta": row["database_bytes"] - old["database_bytes"],
        }
    if set(found) != required:
        raise ValueError("missing required research cells")
    return {
        "status": "all-joint-research-cells-verified",
        "source": source,
        "reference_source": reference["source"],
        "reference_run": reference["run"],
        "cells": 4,
        "observations": 720,
        "source_module_sha256": modules,
        "results": list(found.values()),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    verify_native_checkout(args.source)
    reference = read_json(Path(__file__).with_name("stochastic_joint_reference.json"))
    result = aggregate(args.input, args.source, reference, source_hashes())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
