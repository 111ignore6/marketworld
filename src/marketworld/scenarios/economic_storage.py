"""Read-only storage accounting for sealed economic trial evidence."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

from marketworld.control.resources import workspace_size


def storage_profile(
    database: Path, resource_samples: Mapping[str, Mapping[str, Any]], durable_actions: int,
) -> dict[str, Any]:
    """Distinguish retained DB bytes, live workspace peak and reusable pages.

    Page usage includes SQLite structural overhead; it is not a measurement of
    encoded business payload alone. The workspace size excludes the report
    itself, which has not yet been written. Peaks are samples, not hard limits.
    """
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        page_size = int(conn.execute("PRAGMA page_size").fetchone()[0])
        page_count = int(conn.execute("PRAGMA page_count").fetchone()[0])
        free_pages = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
    retained = database.stat().st_size
    workspace = workspace_size(database.parent)
    peak_workspace = max(
        (int(row.get("sampled_peak_workspace_bytes") or 0) for row in resource_samples.values()),
        default=0,
    )
    peak_rss = max(
        (int(row.get("sampled_peak_rss_bytes") or 0) for row in resource_samples.values()),
        default=0,
    )
    peak_sidecar = max(
        (
            int(row.get("sampled_peak_sqlite_sidecar_bytes") or 0)
            for row in resource_samples.values()
        ),
        default=0,
    )
    return {
        "durable_submit_cancel_actions": durable_actions,
        "retained_database_bytes": retained,
        "retained_workspace_before_report_bytes": workspace,
        "sampled_peak_workspace_bytes": max(peak_workspace, workspace),
        "sampled_peak_rss_bytes": peak_rss,
        "sampled_peak_sqlite_sidecar_bytes": peak_sidecar,
        "sqlite_page_size_bytes": page_size,
        "sqlite_page_count": page_count,
        "sqlite_freelist_pages": free_pages,
        "sqlite_reusable_page_bytes": page_size * free_pages,
        "sqlite_nonfree_page_bytes": page_size * (page_count - free_pages),
        "retained_database_bytes_per_submit_cancel_action": (
            retained / durable_actions if durable_actions else None
        ),
    }
