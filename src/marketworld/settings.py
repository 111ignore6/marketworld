"""Runtime settings shared by the API and operator CLI."""

from __future__ import annotations

import os


DEFAULT_CHECKPOINT_INTERVAL_EVENTS = 1_000


def checkpoint_interval_events_from_environment() -> int | None:
    """Read the operational checkpoint cadence without changing run semantics.

    The interval counts durable timeline records after the latest checkpoint.
    Set MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS=0 (or off/disabled/none) to
    disable automatic checkpointing. Invalid values fail at startup rather
    than silently selecting a different storage policy.
    """
    raw = os.environ.get("MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS")
    if raw is None:
        return DEFAULT_CHECKPOINT_INTERVAL_EVENTS
    value = raw.strip().lower()
    if value in {"0", "off", "disabled", "none"}:
        return None
    try:
        interval = int(value)
    except ValueError as exc:
        raise ValueError(
            "MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS must be a positive integer or 0"
        ) from exc
    if interval <= 0:
        raise ValueError(
            "MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS must be a positive integer or 0"
        )
    return interval
