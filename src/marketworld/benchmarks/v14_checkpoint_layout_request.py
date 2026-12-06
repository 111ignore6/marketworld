"""Fixed request contract for the complete V14 checkpoint layout screen."""

from __future__ import annotations

import re
from typing import Any

FULL_SCREEN_REQUEST_SCHEMA = "marketworld-v14-checkpoint-layout-full-screen-request-v1"
FULL_SCREEN_MARKER_PATH = (
    ".github/benchmark-requests/v14-checkpoint-layout-full-screen.json"
)
FULL_SCREEN_LAYOUTS = ("default", "lab-reservation-history-v1")
FULL_SCREEN_REPEATS = 2
FULL_SCREEN_CASES = tuple(
    {
        "case_id": f"{identifiers}-{workload}-{codec}",
        "pairs": pairs,
        "identifiers": identifiers,
        "workload": workload,
        "range_codec": codec,
        "durable_actions": 100_000,
        "fills": fills,
    }
    for identifiers in ("short", "long")
    for workload, pairs, fills in (
        ("matched", 50_000, 50_000),
        ("resting", 100_000, 0),
        ("cancel", 50_000, 0),
        ("multi", 50_000, 50_000),
        ("mixed", 57_143, 28_571),
    )
    for codec in ("zstd-5", "zstd-19")
)
FULL_SCREEN_CASE_BY_ID = {case["case_id"]: case for case in FULL_SCREEN_CASES}
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,96}$")


def full_screen_matrix() -> list[dict[str, Any]]:
    """Return the fixed 2 OS × 2 IDs × 5 workloads × 2 codecs matrix."""
    return [
        {"os": os_name, **case}
        for case in FULL_SCREEN_CASES
        for os_name in ("ubuntu-latest", "windows-latest")
    ]


def validate_full_screen_request(
    request: object,
    *,
    parent_sha: str,
) -> dict[str, Any]:
    """Validate a marker-only full-screen request against its direct parent."""
    if not isinstance(request, dict):
        raise ValueError("full-screen request marker must be an object")
    expected_keys = {
        "schema", "base_code_sha", "request_id", "repeats", "checkpoint_layouts",
    }
    if set(request) != expected_keys:
        raise ValueError("full-screen request marker has missing or unknown fields")
    if request.get("schema") != FULL_SCREEN_REQUEST_SCHEMA:
        raise ValueError("unsupported full-screen request marker schema")
    base_sha = request.get("base_code_sha")
    if not isinstance(base_sha, str) or not _SHA_RE.fullmatch(base_sha):
        raise ValueError("full-screen base_code_sha must be a full lowercase Git SHA")
    if base_sha != parent_sha:
        raise ValueError("full-screen base_code_sha must equal the marker commit parent")
    request_id = request.get("request_id")
    if not isinstance(request_id, str) or not _REQUEST_ID_RE.fullmatch(request_id):
        raise ValueError("full-screen request ID is invalid")
    if type(request.get("repeats")) is not int or request["repeats"] != FULL_SCREEN_REPEATS:
        raise ValueError("full-screen request must use exactly two repeats")
    if request.get("checkpoint_layouts") != list(FULL_SCREEN_LAYOUTS):
        raise ValueError("full-screen request must compare exactly default and lab layouts")
    return dict(request)
