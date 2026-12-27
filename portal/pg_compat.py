"""Lightweight psycopg2 compatibility wrapper matching sqlite3's connection API."""

from __future__ import annotations

import os
import re
from typing import Any


def has_postgres_url() -> bool:
    url = os.environ.get("DATABASE_URL", "").strip()
    return url.startswith("postgres://") or url.startswith("postgresql://")


def _translate_sql(sql: str) -> str:
    s = sql.strip()
    has_or_ignore = bool(re.search(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", s, flags=re.I))
    # SQLite -> PostgreSQL syntax adjustments
    s = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "SERIAL PRIMARY KEY", s, flags=re.I)
    s = re.sub(r"\bCOLLATE\s+NOCASE\b", "", s, flags=re.I)
    s = re.sub(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", s, flags=re.I)
    s = re.sub(r"ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(?!IF\s+NOT\s+EXISTS)", r"ALTER TABLE \1 ADD COLUMN IF NOT EXISTS ", s, flags=re.I)
    s = s.replace("?", "%s")
    if (has_or_ignore or "INSERT INTO categories" in s) and "ON CONFLICT" not in s.upper():
        s = s.rstrip(";") + " ON CONFLICT DO NOTHING"
    return s


class _PgCursorWrapper:
    def __init__(self, cur) -> None:
        self._cur = cur

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    @property
    def lastrowid(self) -> int:
        try:
            row = self._cur.fetchone()
            if isinstance(row, dict):
                return int(next(iter(row.values())))
            return int(row[0]) if row else 0
        except Exception:
            return 0

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()


class PgConnectionWrapper:
    def __init__(self, dsn: str) -> None:
        import psycopg2
        import psycopg2.extras
        if dsn.startswith("postgres://"):
            dsn = "postgresql://" + dsn[len("postgres://"):]
        self._conn = psycopg2.connect(dsn, cursor_factory=psycopg2.extras.RealDictCursor)

    def __enter__(self) -> "PgConnectionWrapper":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self._conn.rollback()
        else:
            self._conn.commit()
        self._conn.close()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _PgCursorWrapper:
        tsql = _translate_sql(sql)
        cur = self._conn.cursor()
        # Append RETURNING id for INSERTs into serial-id tables so lastrowid works seamlessly
        if (
            re.match(r"^\s*INSERT\s+INTO\s+", tsql, flags=re.I)
            and "RETURNING" not in tsql.upper()
            and "ON CONFLICT" not in tsql.upper()
            and not re.search(r"\bINTO\s+portal_settings\b", tsql, flags=re.I)
        ):
            tsql = tsql.rstrip(";") + " RETURNING id"
        cur.execute(tsql, params)
        return _PgCursorWrapper(cur)

    def executescript(self, script: str) -> None:
        cur = self._conn.cursor()
        for stmt in script.split(";"):
            clean = _translate_sql(stmt)
            if clean:
                cur.execute(clean)
        self._conn.commit()
