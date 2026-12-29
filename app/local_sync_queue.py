"""Encrypted Local-First Offline Sync Queue for Customer Desk Pro Desktop (Linux & Windows).

- Every queued API method, endpoint, payload (documents/notes/profile edits), and error note
  is encrypted at rest with AES-256-GCM (CDPSQ2) before being written to local SQLite.
- Strictly scoped by `(portal_url, user_scope)` so queued items never cross user sessions.
- Flushes strictly FIFO over HTTPS/KeepAliveHttpClient when connectivity returns,
  distinguishing transient offline/5xx errors from permanent 4xx validation or TLS failures.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterator

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    _HAS_AES = True
except ImportError:  # pragma: no cover
    AESGCM = None  # type: ignore[assignment]
    _HAS_AES = False

try:
    from net_client import (
        HttpStatusError,
        KeepAliveHttpClient,
        cache_base_dir,
        harden_private_file,
        is_transient_sync_error,
        load_or_create_sealed_key,
        validate_portal_url,
    )
except ImportError:
    from app.net_client import (  # type: ignore[no-redef]
        HttpStatusError,
        KeepAliveHttpClient,
        cache_base_dir,
        harden_private_file,
        is_transient_sync_error,
        load_or_create_sealed_key,
        validate_portal_url,
    )

_QUEUE_MAGIC = b"CDPSQ2"


class LocalSyncQueue:
    """Fail-closed AES-256-GCM encrypted SQLite offline mutation queue with FIFO cloud flush."""

    def __init__(
        self,
        db_path: Path | str,
        base_url: str,
        *,
        cipher_key: bytes | None = None,
        user_scope: str = "",
    ) -> None:
        if not _HAS_AES or AESGCM is None:
            raise RuntimeError("AES-256-GCM cryptography backend is required for encrypted offline sync.")
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.base_url = validate_portal_url(base_url)
        self.user_scope = str(user_scope or "").strip().upper()
        if cipher_key is not None:
            if len(cipher_key) != 32:
                raise ValueError("Sync queue cipher_key must be exactly 32 bytes.")
            self._key = bytes(cipher_key)
        else:
            key_file = self.db_path.parent / f".{self.db_path.stem}.key"
            self._key = load_or_create_sealed_key(key_file)
        self._flush_lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._client = KeepAliveHttpClient(self.base_url)
        self._init_schema()

    def _scope_hash(self, user_scope: str | None = None) -> str:
        eff = self.user_scope if user_scope is None else str(user_scope).strip().upper()
        raw = f"{self.base_url.lower()}|{eff}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:32]

    def _harden_db_files(self) -> None:
        for suf in ("", "-wal", "-shm"):
            harden_private_file(Path(f"{self.db_path}{suf}"))

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            self._harden_db_files()
            with conn:
                yield conn
        finally:
            conn.close()

    def _seal(self, plain: bytes, scope_hash: str) -> bytes:
        if not _HAS_AES or AESGCM is None:
            raise RuntimeError("AES-256-GCM encryption unavailable.")
        nonce = secrets.token_bytes(12)
        aad = _QUEUE_MAGIC + nonce + scope_hash.encode("utf-8")
        ct = AESGCM(self._key).encrypt(nonce, plain, aad)
        return _QUEUE_MAGIC + nonce + ct

    def _open(self, blob: bytes, scope_hash: str) -> bytes:
        if not blob.startswith(_QUEUE_MAGIC) or len(blob) < len(_QUEUE_MAGIC) + 12 + 16:
            raise ValueError("Corrupted or unencrypted sync queue envelope rejected.")
        nonce = blob[len(_QUEUE_MAGIC) : len(_QUEUE_MAGIC) + 12]
        ct = blob[len(_QUEUE_MAGIC) + 12 :]
        aad = _QUEUE_MAGIC + nonce + scope_hash.encode("utf-8")
        return AESGCM(self._key).decrypt(nonce, ct, aad)

    def _seal_envelope(self, method: str, endpoint: str, payload: dict[str, Any] | None, scope_hash: str) -> bytes:
        body = {
            "method": str(method).upper(),
            "endpoint": str(endpoint),
            "payload": payload if isinstance(payload, dict) else {},
        }
        return self._seal(json.dumps(body, ensure_ascii=False).encode("utf-8"), scope_hash)

    def _open_envelope(self, blob: bytes, scope_hash: str) -> dict[str, Any]:
        plain = self._open(bytes(blob), scope_hash)
        obj = json.loads(plain.decode("utf-8"))
        if not isinstance(obj, dict) or not obj.get("endpoint"):
            raise ValueError("Invalid sync queue payload.")
        return obj

    def _seal_error(self, msg: str, scope_hash: str) -> bytes | None:
        clean = (msg or "").strip()[:240]
        if not clean:
            return None
        return self._seal(clean.encode("utf-8"), scope_hash)

    def _init_schema(self) -> None:
        needs_vacuum = False
        with self._connect() as conn:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(sync_queue)").fetchall()}
            if cols and "sealed_blob" not in cols:
                # Migrate any legacy unencrypted rows into AES-256-GCM envelopes and vacuum plaintext away.
                legacy_rows = conn.execute(
                    "SELECT method, endpoint, payload_json, status, attempts, last_error, created_at "
                    "FROM sync_queue WHERE status = 'pending' ORDER BY id ASC"
                ).fetchall()
                conn.execute("DROP TABLE sync_queue")
                self._create_table(conn)
                sh = self._scope_hash()
                for lr in legacy_rows:
                    try:
                        parsed = json.loads(lr["payload_json"] or "{}")
                    except Exception:
                        parsed = {}
                    sealed = self._seal_envelope(lr["method"], lr["endpoint"], parsed, sh)
                    err_b = self._seal_error(str(lr["last_error"] or ""), sh)
                    conn.execute(
                        "INSERT INTO sync_queue (scope_hash, op_tag, sealed_blob, status, attempts, error_blob, created_at) "
                        "VALUES (?, ?, ?, 'pending', ?, ?, ?)",
                        (sh, "migrated", sealed, int(lr["attempts"] or 0), err_b, float(lr["created_at"] or time.time())),
                    )
                needs_vacuum = True
            elif not cols:
                self._create_table(conn)
        if needs_vacuum:
            vac = sqlite3.connect(str(self.db_path), timeout=15, isolation_level=None)
            try:
                vac.execute("VACUUM")
            finally:
                vac.close()
                self._harden_db_files()

    @staticmethod
    def _create_table(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scope_hash TEXT NOT NULL,
                op_tag TEXT NOT NULL DEFAULT 'sync',
                sealed_blob BLOB NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                error_blob BLOB,
                created_at REAL NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sync_queue_scope_status ON sync_queue(scope_hash, status, id)")

    def enqueue(
        self,
        method: str,
        endpoint: str,
        payload: dict[str, Any] | None = None,
        *,
        op_tag: str = "sync",
        user_scope: str | None = None,
    ) -> int:
        sh = self._scope_hash(user_scope)
        clean_tag = "".join(ch for ch in str(op_tag or "sync") if ch.isalnum() or ch in ("_", "-"))[:24] or "sync"
        sealed = self._seal_envelope(method, endpoint, payload, sh)
        with self._flush_lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO sync_queue (scope_hash, op_tag, sealed_blob, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
                (sh, clean_tag, sealed, time.time()),
            )
            return int(cur.lastrowid)

    def pending_count(self, *, user_scope: str | None = None) -> int:
        sh = self._scope_hash(user_scope)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM sync_queue WHERE scope_hash = ? AND status = 'pending'",
                (sh,),
            ).fetchone()
        return int(row["c"]) if row else 0

    def failed_count(self, *, user_scope: str | None = None) -> int:
        sh = self._scope_hash(user_scope)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM sync_queue WHERE scope_hash = ? AND status = 'failed'",
                (sh,),
            ).fetchone()
        return int(row["c"]) if row else 0

    def list_pending_ops(self, *, user_scope: str | None = None) -> list[dict[str, Any]]:
        """Decrypt pending queue metadata in memory for UI display or diagnostics."""
        sh = self._scope_hash(user_scope)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, op_tag, sealed_blob, attempts, error_blob, created_at "
                "FROM sync_queue WHERE scope_hash = ? AND status = 'pending' ORDER BY id ASC",
                (sh,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                env = self._open_envelope(r["sealed_blob"], sh)
            except Exception:
                continue
            err_txt = ""
            if r["error_blob"]:
                try:
                    err_txt = self._open(bytes(r["error_blob"]), sh).decode("utf-8", errors="ignore")
                except Exception:
                    err_txt = ""
            out.append(
                {
                    "id": int(r["id"]),
                    "op_tag": str(r["op_tag"]),
                    "method": str(env.get("method", "")),
                    "endpoint": str(env.get("endpoint", "")),
                    "payload": env.get("payload", {}),
                    "attempts": int(r["attempts"] or 0),
                    "last_error": err_txt,
                    "created_at": float(r["created_at"] or 0.0),
                }
            )
        return out

    def clear_scope(self, *, user_scope: str | None = None) -> int:
        sh = self._scope_hash(user_scope)
        with self._flush_lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM sync_queue WHERE scope_hash = ?", (sh,))
            return int(cur.rowcount or 0)

    def flush_once(self, token: str, *, user_scope: str | None = None) -> dict[str, Any]:
        if not token:
            return {"synced": 0, "failed": 0, "pending": self.pending_count(user_scope=user_scope), "auth_required": True}

        sh = self._scope_hash(user_scope)
        synced = 0
        failed = 0
        auth_required = False

        with self._flush_lock:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT id, sealed_blob FROM sync_queue WHERE scope_hash = ? AND status = 'pending' ORDER BY id ASC LIMIT 25",
                    (sh,),
                ).fetchall()

            for r in rows:
                row_id = int(r["id"])
                try:
                    env = self._open_envelope(bytes(r["sealed_blob"]), sh)
                except Exception as exc:
                    err_b = self._seal_error(f"Decrypt error: {exc}", sh)
                    with self._connect() as conn:
                        conn.execute(
                            "UPDATE sync_queue SET status = 'failed', attempts = attempts + 1, error_blob = ? WHERE id = ?",
                            (err_b, row_id),
                        )
                    failed += 1
                    continue

                method = str(env["method"]).upper()
                endpoint = str(env["endpoint"])
                payload = env.get("payload")
                try:
                    self._client.request_json(
                        method,
                        endpoint,
                        payload if isinstance(payload, dict) else {},
                        token=token,
                        timeout=45.0,
                    )
                    with self._connect() as conn:
                        # Remove completed item immediately so zero stale payloads remain on disk
                        conn.execute("DELETE FROM sync_queue WHERE id = ?", (row_id,))
                    synced += 1
                except HttpStatusError as exc:
                    err_b = self._seal_error(str(exc), sh)
                    if exc.status == 401:
                        auth_required = True
                        with self._connect() as conn:
                            conn.execute(
                                "UPDATE sync_queue SET attempts = attempts + 1, error_blob = ? WHERE id = ?",
                                (err_b, row_id),
                            )
                        break
                    if is_transient_sync_error(exc):
                        with self._connect() as conn:
                            conn.execute(
                                "UPDATE sync_queue SET attempts = attempts + 1, error_blob = ? WHERE id = ?",
                                (err_b, row_id),
                            )
                        # Preserve FIFO order when cloud/network is temporarily unavailable
                        break
                    with self._connect() as conn:
                        conn.execute(
                            "UPDATE sync_queue SET status = 'failed', attempts = attempts + 1, error_blob = ? WHERE id = ?",
                            (err_b, row_id),
                        )
                    failed += 1
                except Exception as exc:
                    err_b = self._seal_error(str(exc), sh)
                    if is_transient_sync_error(exc):
                        with self._connect() as conn:
                            conn.execute(
                                "UPDATE sync_queue SET attempts = attempts + 1, error_blob = ? WHERE id = ?",
                                (err_b, row_id),
                            )
                        break
                    with self._connect() as conn:
                        conn.execute(
                            "UPDATE sync_queue SET status = 'failed', attempts = attempts + 1, error_blob = ? WHERE id = ?",
                            (err_b, row_id),
                        )
                    failed += 1

            return {
                "synced": synced,
                "failed": failed,
                "pending": self.pending_count(user_scope=user_scope),
                "auth_required": auth_required,
            }

    def send_or_enqueue(
        self,
        method: str,
        endpoint: str,
        payload: dict[str, Any] | None = None,
        *,
        token: str,
        op_tag: str = "sync",
        user_scope: str | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 45.0,
        upload_progress: Any = None,
    ) -> dict[str, Any]:
        """Execute mutation live over HTTPS, or encrypt & queue FIFO if network/cloud is unreachable."""
        with self._flush_lock:
            if self.pending_count(user_scope=user_scope) > 0:
                if token:
                    self.flush_once(token, user_scope=user_scope)
                if self.pending_count(user_scope=user_scope) > 0:
                    qid = self.enqueue(method, endpoint, payload, op_tag=op_tag, user_scope=user_scope)
                    return {
                        "ok": True,
                        "queued_offline": True,
                        "queue_id": qid,
                        "pending": self.pending_count(user_scope=user_scope),
                    }

            try:
                return self._client.request_json(
                    method,
                    endpoint,
                    payload,
                    token=token,
                    headers=headers,
                    timeout=timeout,
                    upload_progress=upload_progress,
                )
            except Exception as exc:
                if is_transient_sync_error(exc):
                    qid = self.enqueue(method, endpoint, payload, op_tag=op_tag, user_scope=user_scope)
                    return {
                        "ok": True,
                        "queued_offline": True,
                        "queue_id": qid,
                        "pending": self.pending_count(user_scope=user_scope),
                    }
                raise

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


def create_scoped_sync_queue(cache: Any, base_url: str, user_scope: str) -> LocalSyncQueue:
    """Create a per-user/per-portal AES-256-GCM offline sync queue backed by cache HKDF subkey."""
    db_file = cache_base_dir().parent / "offline_sync_queue.db"
    subkey = cache.derive_subkey(b"cdp-sync-queue-v2") if hasattr(cache, "derive_subkey") else None
    return LocalSyncQueue(db_file, base_url, cipher_key=subkey, user_scope=user_scope)

