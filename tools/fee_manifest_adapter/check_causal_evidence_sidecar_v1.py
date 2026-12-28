"""Offline check for the exact unranked v3 causal evidence sidecar; no market."""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

from marketworld.evaluation.bound_causal_evidence_sidecar_v1 import reduce_causal_sidecar


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board_directory", type=Path)
    parser.add_argument("--expected-anchor-sha256", required=True)
    args = parser.parse_args()
    root = args.board_directory
    side = root / "causal-v1"
    board = reduce_causal_sidecar(
        (root / "portable-unranked-board-v3.json").read_bytes(),
        base64.b64decode((side / "original-safe-artifact.zip.b64").read_bytes(), validate=True),
        (side / "causal-evidence-anchor.json").read_bytes(),
        args.expected_anchor_sha256,
    )
    raw = json.dumps(board, sort_keys=True, separators=(",",":"), ensure_ascii=False, allow_nan=False).encode()
    if raw != (side / "causal-unranked-sidecar-v1.json").read_bytes():
        raise ValueError("archived sidecar differs from reducer output")
    print(json.dumps({"sidecar_sha256":board["sidecar_sha256"],"participant_delivery_observations":2,"causal_study_rows":1,"independent_seed_count":1,"ranking_eligible":False,"scope":"exact archived safe evidence arithmetic, not a fresh market or raw DB replay"},sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
