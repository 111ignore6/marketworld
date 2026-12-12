"""Read-only access to existing SQLite market evidence."""

import sqlite3
from pathlib import Path
from threading import RLock

from marketworld.storage.sqlite import SQLiteStore


class ReadOnlyV8Store(SQLiteStore):
    """SQLiteStore read API without WAL/configuration writes to the source file."""

    def __init__(self, path: Path) -> None:
        resolved = path.resolve(strict=True)
        self.path = str(resolved)
        self._lock = RLock()
        self._closed = False
        self._connection = sqlite3.connect(
            resolved.as_uri() + "?mode=ro", uri=True, isolation_level=None,
            check_same_thread=False,
        )
        self._connection.row_factory = sqlite3.Row

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._connection.close()
                self._closed = True
