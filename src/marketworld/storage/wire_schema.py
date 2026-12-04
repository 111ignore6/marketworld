"""Frozen wire schemas for MWNEXT v1 and MWARCH v1; never reorder or reuse tags."""

from __future__ import annotations

TIMELINE = (
    ("run_id", "TEXT NOT NULL"), ("sequence", "INTEGER NOT NULL"),
    ("tick", "INTEGER NOT NULL"), ("event_type", "TEXT NOT NULL"),
    ("participant_id", "TEXT"), ("action_id", "TEXT"),
    ("request_hash", "BLOB"), ("payload_json", "TEXT NOT NULL"),
    ("payload_blob", "BLOB"), ("accepted", "INTEGER"),
    ("response_json", "TEXT"), ("previous_hash", "BLOB"),
    ("event_hash", "BLOB NOT NULL"), ("hash_version", "INTEGER NOT NULL"),
    ("created_at", "TEXT NOT NULL"),
)
TRADES = (
    ("run_id", "TEXT NOT NULL"), ("sequence", "INTEGER NOT NULL"),
    ("trade_index", "INTEGER NOT NULL"), ("trade_id", "TEXT NOT NULL"),
    ("instrument_id", "TEXT NOT NULL"), ("buyer_id", "TEXT NOT NULL"),
    ("seller_id", "TEXT NOT NULL"), ("price_ticks", "INTEGER NOT NULL"),
    ("quantity", "INTEGER NOT NULL"), ("buy_order_id", "TEXT NOT NULL"),
    ("sell_order_id", "TEXT NOT NULL"), ("executed_at", "INTEGER NOT NULL"),
)
TABLES = (
    ("timeline", TIMELINE, ("run_id", "sequence")),
    ("action_trades", TRADES, ("run_id", "sequence", "trade_index")),
)

RUNS = (
    ("run_id", "TEXT NOT NULL"), ("config_json", "TEXT NOT NULL"),
    ("status", "TEXT NOT NULL"), ("current_tick", "INTEGER NOT NULL"),
    ("created_at", "TEXT NOT NULL"), ("updated_at", "TEXT NOT NULL"),
    ("head_sequence", "INTEGER NOT NULL"), ("head_hash", "BLOB"),
)
PARTICIPANTS = (
    ("run_id", "TEXT NOT NULL"), ("participant_id", "TEXT NOT NULL"),
    ("token_hash", "BLOB NOT NULL"), ("scopes_json", "TEXT NOT NULL"),
    ("initial_cash_minor", "INTEGER NOT NULL"), ("initial_positions_json", "TEXT NOT NULL"),
    ("created_at", "TEXT NOT NULL"),
)
CHECKPOINTS = (
    ("run_id", "TEXT NOT NULL"), ("sequence", "INTEGER NOT NULL"),
    ("tick", "INTEGER NOT NULL"), ("compression", "TEXT NOT NULL"),
    ("state_blob", "BLOB NOT NULL"), ("state_hash", "BLOB NOT NULL"),
    ("created_at", "TEXT NOT NULL"),
)
ARCHIVED_RUNS = (
    ("run_id", "TEXT NOT NULL"), ("head_sequence", "INTEGER NOT NULL"),
    ("head_hash", "BLOB NOT NULL"), ("archive_sha256", "TEXT NOT NULL"),
    ("archive_path", "TEXT NOT NULL"), ("backup_path", "TEXT NOT NULL"),
    ("reclaimed_at", "TEXT NOT NULL"),
)
ARCHIVE_TABLES = (
    ("runs", RUNS, ("run_id",)),
    ("participants", PARTICIPANTS, ("run_id", "participant_id")),
    *TABLES,
    ("checkpoints", CHECKPOINTS, ("run_id", "sequence")),
    ("archived_runs", ARCHIVED_RUNS, ("run_id",)),
)
type TableSpec = tuple[str, tuple[tuple[str, str], ...], tuple[str, ...]]
