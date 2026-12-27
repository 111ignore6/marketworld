"""Storage accounting must distinguish page holes from physical file size."""

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

from marketworld.scenarios.economic_storage import storage_profile


def test_storage_profile_is_read_only_and_counts_freelist(tmp_path: Path) -> None:
    database = tmp_path / "test market.sqlite3"
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("CREATE TABLE events (data BLOB)")
        conn.executemany("INSERT INTO events VALUES (?)", [(b"x" * 4096,)] * 32)
        conn.commit()
        conn.execute("DELETE FROM events")
        conn.commit()
    (tmp_path / "other.log").write_bytes(b"other evidence")
    digest = hashlib.sha256(database.read_bytes()).hexdigest()
    retained = database.stat().st_size
    rows = {
        "stage": {
            "sampled_peak_workspace_bytes": retained * 2,
            "sampled_peak_rss_bytes": 123456,
            "sampled_peak_sqlite_sidecar_bytes": 45678,
        },
    }
    profile = storage_profile(database, rows, 32)
    assert profile["retained_database_bytes"] == retained
    assert profile["retained_workspace_before_report_bytes"] == retained + 14
    assert profile["sampled_peak_workspace_bytes"] == retained * 2
    assert profile["sampled_peak_rss_bytes"] == 123456
    assert profile["sampled_peak_sqlite_sidecar_bytes"] == 45678
    assert profile["sqlite_freelist_pages"] > 0
    assert profile["sqlite_reusable_page_bytes"] + profile["sqlite_nonfree_page_bytes"] == retained
    assert profile["retained_database_bytes_per_submit_cancel_action"] == retained / 32
    no_actions = storage_profile(database, {}, 0)
    assert no_actions["retained_database_bytes_per_submit_cancel_action"] is None
    assert hashlib.sha256(database.read_bytes()).hexdigest() == digest
