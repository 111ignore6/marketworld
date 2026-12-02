"""Physical file-family and SQLite page diagnostics for isolated benchmarks."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any


def storage_diagnostics(path: Path) -> dict[str, Any]:
    """Measure retained sidecars and SQLite page ownership when dbstat exists."""
    family: dict[str, int] = {}
    for suffix in ("", "-wal", "-shm", "-journal"):
        name = path.name + suffix
        try:
            family[name] = path.with_name(name).stat().st_size
        except FileNotFoundError:
            continue

    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        page_count = int(db.execute("PRAGMA page_count").fetchone()[0])
        page_size = int(db.execute("PRAGMA page_size").fetchone()[0])
        freelist_count = int(db.execute("PRAGMA freelist_count").fetchone()[0])
        try:
            rows = db.execute(
                """
                SELECT s.type || ':' || d.name, SUM(d.pgsize)
                FROM dbstat AS d JOIN sqlite_schema AS s ON s.name = d.name
                GROUP BY s.type, d.name ORDER BY s.type, d.name
                """,
            ).fetchall()
        except sqlite3.OperationalError:
            object_bytes = None
        else:
            object_bytes = {str(name): int(page_bytes) for name, page_bytes in rows}
    return {
        "file_family_bytes": family,
        "sqlite_page_count": page_count,
        "sqlite_page_size": page_size,
        "sqlite_freelist_pages": freelist_count,
        "sqlite_object_page_bytes": object_bytes,
    }
