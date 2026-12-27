"""Pooled psycopg2 compatibility wrapper matching sqlite3's connection API."""

from __future__ import annotations

import os
import re
import threading
from typing import Any

_POOLS: dict[str, Any] = {}
_POOL_LOCK = threading.Lock()


def has_postgres_url() -> bool:
    url = os.environ.get("DATABASE_URL", "").strip()
    return url.startswith("postgres://") or url.startswith("postgresql://")


def _get_pool(dsn: str):
    import psycopg2.extras
    import psycopg2.pool

    if dsn.startswith("postgres://"):
        dsn = "postgresql://" + dsn[len("postgres://"):]
    with _POOL_LOCK:
        pool = _POOLS.get(dsn)
        if pool is None:
            pool = psycopg2.pool.ThreadedConnectionPool(
                1,
                10,
                dsn=dsn,
                cursor_factory=psycopg2.extras.RealDictCursor,
                connect_timeout=10,
            )
            _POOLS[dsn] = pool
        return pool


def _translate_sql(sql: str) -> str:
    s = sql.strip()
    has_or_ignore = bool(re.search(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", s, flags=re.I))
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
        self._pool = _get_pool(dsn)
        self._conn = self._pool.getconn()
        # Verify pooled socket isn't closed by Neon serverless idle timeout
        if getattr(self._conn, "closed", 0) != 0:
            self._pool.putconn(self._conn, close=True)
            self._conn = self._pool.getconn()
        self._dead = False

    def __enter__(self) -> "PgConnectionWrapper":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if exc_type is not None:
                try:
                    self._conn.rollback()
                except Exception:
                    self._dead = True
            else:
                try:
                    self._conn.commit()
                except Exception:
                    self._dead = True
        finally:
            self._pool.putconn(self._conn, close=self._dead or getattr(self._conn, "closed", 0) != 0)

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _PgCursorWrapper:
        tsql = _translate_sql(sql)
        if (
            re.match(r"^\s*INSERT\s+INTO\s+", tsql, flags=re.I)
            and "RETURNING" not in tsql.upper()
            and "ON CONFLICT" not in tsql.upper()
            and not re.search(r"\bINTO\s+portal_settings\b", tsql, flags=re.I)
        ):
            tsql = tsql.rstrip(";") + " RETURNING id"

        import psycopg2
        for attempt in (0, 1):
            try:
                cur = self._conn.cursor()
                cur.execute(tsql, params)
                return _PgCursorWrapper(cur)
            except (psycopg2.InterfaceError, psycopg2.OperationalError):
                if attempt == 1:
                    self._dead = True
                    raise
                self._pool.putconn(self._conn, close=True)
                self._conn = self._pool.getconn()
        raise RuntimeError("Unreachable")

    def executescript(self, script: str) -> None:
        cur = self._conn.cursor()
        for stmt in script.split(";"):
            clean = _translate_sql(stmt)
            if clean:
                cur.execute(clean)
        self._conn.commit()
