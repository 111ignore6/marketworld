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
        compile_options = [str(row[0]) for row in db.execute("PRAGMA compile_options")]
        dbstat_unavailable_reason: str | None = None
        try:
            rows = db.execute(
                """
                SELECT s.type || ':' || d.name, SUM(d.pgsize)
                FROM dbstat AS d JOIN sqlite_schema AS s ON s.name = d.name
                GROUP BY s.type, d.name ORDER BY s.type, d.name
                """,
            ).fetchall()
        except sqlite3.OperationalError as exc:
            message = str(exc)
            lowered = message.strip().casefold()
            if lowered not in ("no such table: dbstat", "no such module: dbstat"):
                raise
            object_bytes = None
            dbstat_unavailable_reason = message
        else:
            object_bytes = {str(name): int(page_bytes) for name, page_bytes in rows}
            dbstat_unavailable_reason = None
    return {
        "file_family_bytes": family,
        "sqlite_page_count": page_count,
        "sqlite_page_size": page_size,
        "sqlite_freelist_pages": freelist_count,
        "sqlite_compile_options": compile_options,
        "sqlite_dbstat_available": object_bytes is not None,
        "sqlite_dbstat_unavailable_reason": dbstat_unavailable_reason,
        "sqlite_object_page_bytes": object_bytes,
    }
