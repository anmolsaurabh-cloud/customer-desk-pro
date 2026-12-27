"""Local-First Offline Sync Queue for Customer Desk Pro Desktop (Linux & Windows).

- Writes every pending action to a durable local SQLite queue first (instant speed, zero data loss).
- Background worker flushes pending items to the live cloud portal whenever internet is available.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import urllib.request
from pathlib import Path


class LocalSyncQueue:
    def __init__(self, db_path: Path | str, base_url: str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.base_url = base_url.rstrip("/")
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sync_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    method TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT DEFAULT '',
                    created_at REAL NOT NULL
                )
                """
            )

    def enqueue(self, method: str, endpoint: str, payload: dict) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO sync_queue (method, endpoint, payload_json, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
                (method.upper(), endpoint, json.dumps(payload), time.time()),
            )
            return int(cur.lastrowid)

    def pending_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM sync_queue WHERE status = 'pending'").fetchone()
        return int(row["c"]) if row else 0

    def flush_once(self, token: str) -> dict[str, int]:
        synced = 0
        failed = 0
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "CustomerDeskPro-Desktop/2.5",
        }
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sync_queue WHERE status = 'pending' ORDER BY id ASC LIMIT 25"
            ).fetchall()
        for r in rows:
            req = urllib.request.Request(
                f"{self.base_url}{r['endpoint']}",
                data=r["payload_json"].encode("utf-8"),
                headers=headers,
                method=r["method"],
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    if 200 <= resp.status < 300:
                        with self._connect() as conn:
                            conn.execute("UPDATE sync_queue SET status = 'synced', last_error = '' WHERE id = ?", (r["id"],))
                        synced += 1
                    else:
                        raise RuntimeError(f"HTTP {resp.status}")
            except Exception as exc:
                with self._connect() as conn:
                    conn.execute(
                        "UPDATE sync_queue SET attempts = attempts + 1, last_error = ? WHERE id = ?",
                        (str(exc)[:200], r["id"]),
                    )
                failed += 1
        return {"synced": synced, "failed": failed}

    def start_background(self, token_provider, interval_sec: float = 15.0) -> None:
        if self._thread and self._thread.is_alive():
            return

        def _loop() -> None:
            while not self._stop.is_set():
                tok = token_provider() if callable(token_provider) else ""
                if tok and self.pending_count() > 0:
                    try:
                        self.flush_once(tok)
                    except Exception:
                        pass
                self._stop.wait(interval_sec)

        self._thread = threading.Thread(target=_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
