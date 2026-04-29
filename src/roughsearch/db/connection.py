from __future__ import annotations

import threading
from pathlib import Path

import duckdb

from roughsearch.db.schema import SCHEMA_SQL, create_fts_index_sql


class DuckDBManager:
    def __init__(self, db_path: str, create: bool = False) -> None:
        path = Path(db_path)
        if not create and not path.exists():
            raise FileNotFoundError(f"database not initialized: {path}")
        self.db_path = str(path)
        self._conn = duckdb.connect(self.db_path)
        self._lock = threading.RLock()
        self.initialize()

    def initialize(self) -> None:
        with self._lock:
            self._conn.execute("INSTALL fts;")
            self._conn.execute("LOAD fts;")
            self._conn.execute(SCHEMA_SQL)
            try:
                self._conn.execute(create_fts_index_sql(overwrite=False))
            except duckdb.Error:
                pass

    def execute(self, query: str, params: tuple | list | None = None):
        with self._lock:
            if params is None:
                return self._conn.execute(query)
            return self._conn.execute(query, params)

    def executemany(self, query: str, params: list[tuple]) -> None:
        with self._lock:
            self._conn.executemany(query, params)

    def rebuild_fts_index(self) -> None:
        with self._lock:
            self._conn.execute(create_fts_index_sql(overwrite=True))

    def get_metadata(self, key: str) -> str | None:
        row = self.execute("SELECT value FROM app_metadata WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()
