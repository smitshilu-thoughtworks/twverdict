"""Response cache: re-running after a crash or a small change costs almost nothing.

Key = sha256 over (prompt template hash, rendered input hash, provider, model,
params including temperature/seed, repeat index). Value = the completion text,
token counts, original latency and raw body. Stored in SQLite (WAL mode) under
the storage root so it is shared across runs and is safe across threads.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any


def cache_key(**parts: Any) -> str:
    canonical = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


class ResponseCache:
    def __init__(self, path: Path, enabled: bool = True):
        self.enabled = enabled
        self.path = path
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        if enabled:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(path), check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS responses ("
                " key TEXT PRIMARY KEY, value TEXT NOT NULL,"
                " created_at TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            self._conn.commit()

    def get(self, key: str) -> dict[str, Any] | None:
        if not self._conn:
            return None
        with self._lock:
            row = self._conn.execute("SELECT value FROM responses WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key: str, value: dict[str, Any]) -> None:
        if not self._conn:
            return
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO responses (key, value) VALUES (?, ?)",
                (key, json.dumps(value, default=str)),
            )
            self._conn.commit()

    def close(self) -> None:
        if self._conn:
            with self._lock:
                self._conn.close()
                self._conn = None
