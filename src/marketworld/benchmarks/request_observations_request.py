"""Validation for the push marker that requests a small observation benchmark."""

from __future__ import annotations

import re
from typing import Any

MARKER_PATH = ".github/benchmark-requests/request-observations.json"
SAFE_BRANCH = "refs/heads/work/next-stage-observatory"
SCHEMA = "marketworld-http-observation-benchmark-request-v1"
EXPECTED = {
    "schema": SCHEMA,
    "requests_per_arm_per_pair": 500,
    "pairs": 3,
    "warmup_requests_per_arm": 20,
    "randomization_seed": 20261206,
    "rss_sample_interval_ms": 250,
}


def validate_push_request(
    request: Any, *, before_sha: str, event_sha: str, event_ref: str,
    changed_paths: set[str],
) -> dict[str, str]:
    """Fail closed unless a push changes only the exact fixed-contract marker."""
    if not re.fullmatch(r"[0-9a-f]{40}", before_sha):
        raise ValueError("push parent SHA must be a full lowercase Git SHA")
    if not re.fullmatch(r"[0-9a-f]{40}", event_sha):
        raise ValueError("push event SHA must be a full lowercase Git SHA")
    if event_ref != SAFE_BRANCH:
        raise ValueError("request marker is accepted only on the dedicated benchmark branch")
    if changed_paths != {MARKER_PATH}:
        raise ValueError("request push must change only the request marker")
    if not isinstance(request, dict):
        raise ValueError("request marker must contain a JSON object")
    if set(request) != set(EXPECTED) | {"request_id", "base_code_sha"}:
        raise ValueError("request marker has missing or unknown fields")
    if any(request.get(key) != value for key, value in EXPECTED.items()):
        raise ValueError("request marker differs from the fixed benchmark contract")
    request_id = request.get("request_id")
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", request_id):
        raise ValueError("request ID must contain 8-96 letters, digits, underscores or hyphens")
    if request.get("base_code_sha") != before_sha:
        raise ValueError("base_code_sha must equal the marker commit parent")
    return {"request_id": request_id, "benchmark_source_sha": before_sha}
