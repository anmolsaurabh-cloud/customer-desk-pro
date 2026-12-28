"""High-speed Keep-Alive HTTP Client, AES-256-GCM Encrypted Disk Cache, and Qt Worker."""

from __future__ import annotations

import base64
import gzip
import hashlib
import http.client
import json
import os
import re
import secrets
import ssl
import sys
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Callable

try:
    from PySide6.QtCore import QThread, Signal
except ImportError:  # pragma: no cover - headless non-GUI usage
    QThread = object  # type: ignore[assignment,misc]
    Signal = lambda *_a, **_kw: None  # type: ignore[assignment]

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    _HAS_AES = True
except ImportError:  # pragma: no cover
    AESGCM = None  # type: ignore[assignment]
    _HAS_AES = False

USER_AGENT = "CustomerDeskPro-Desktop/3.0"
_CACHE_MAGIC = b"CDPC2"


def cache_base_dir() -> Path:
    env_dir = os.environ.get("CUSTOMER_DESK_DATA")
    if env_dir:
        base = Path(env_dir)
    elif sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        base = Path(local_app) / "CustomerDesk"
    else:
        base = Path.home() / ".local" / "share" / "customer-desk"
    p = base / "portal_cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


class DesktopDiskCache:
    """AES-256-GCM encrypted offline-first cache for JSON metadata & document bytes."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or cache_base_dir()
        self.meta_dir = self.root / "meta"
        self.blob_dir = self.root / "blobs"
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.blob_dir.mkdir(parents=True, exist_ok=True)
        self._key = self._load_or_create_key()

    def _load_or_create_key(self) -> bytes:
        kf = self.root / ".cache_key"
        if kf.is_file():
            try:
                raw = base64.urlsafe_b64decode(kf.read_text(encoding="utf-8").strip().encode("ascii"))
                if len(raw) == 32:
                    return raw
            except Exception:
                pass
        key = secrets.token_bytes(32)
        try:
            kf.write_text(base64.urlsafe_b64encode(key).decode("ascii"), encoding="utf-8")
            os.chmod(kf, 0o600)
        except OSError:
            pass
        return key

    def _seal(self, plain: bytes, aad: bytes) -> bytes:
        if not _HAS_AES or AESGCM is None:
            return plain
        nonce = secrets.token_bytes(12)
        ct = AESGCM(self._key).encrypt(nonce, plain, _CACHE_MAGIC + nonce + aad)
        return _CACHE_MAGIC + nonce + ct

    def _open(self, blob: bytes, aad: bytes) -> bytes | None:
        if blob.startswith(_CACHE_MAGIC):
            if not _HAS_AES or AESGCM is None or len(blob) < len(_CACHE_MAGIC) + 12 + 16:
                return None
            nonce = blob[len(_CACHE_MAGIC) : len(_CACHE_MAGIC) + 12]
            ct = blob[len(_CACHE_MAGIC) + 12 :]
            try:
                return AESGCM(self._key).decrypt(nonce, ct, _CACHE_MAGIC + nonce + aad)
            except Exception:
                return None
        # Transparently migrate/read legacy unencrypted cache files
        return blob

    @staticmethod
    def _safe(key: str) -> str:
        return re.sub(r"[^A-Za-z0-9_.-]+", "_", key)[:120]

    def load_json(self, key: str) -> Any | None:
        sk = self._safe(key)
        f = self.meta_dir / f"{sk}.json"
        if not f.is_file():
            return None
        try:
            raw = self._open(f.read_bytes(), sk.encode("utf-8"))
            if raw is None:
                return None
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return None

    def save_json(self, key: str, value: Any) -> None:
        try:
            sk = self._safe(key)
            f = self.meta_dir / f"{sk}.json"
            raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
            f.write_bytes(self._seal(raw, sk.encode("utf-8")))
            try:
                os.chmod(f, 0o600)
            except OSError:
                pass
        except Exception:
            pass

    def get_bytes(self, key: str) -> bytes | None:
        sk = self._safe(key)
        f = self.blob_dir / sk
        if f.is_file() and f.stat().st_size > 0:
            try:
                return self._open(f.read_bytes(), sk.encode("utf-8"))
            except Exception:
                return None
        return None

    def put_bytes(self, key: str, raw: bytes) -> None:
        try:
            sk = self._safe(key)
            f = self.blob_dir / sk
            f.write_bytes(self._seal(raw, sk.encode("utf-8")))
            try:
                os.chmod(f, 0o600)
            except OSError:
                pass
        except Exception:
            pass

    def clear_prefix(self, prefix: str) -> None:
        sp = self._safe(prefix)
        for folder in (self.meta_dir, self.blob_dir):
            for f in folder.glob(f"{sp}*"):
                try:
                    f.unlink()
                except OSError:
                    pass


class KeepAliveHttpClient:
    """Thread-safe HTTP/1.1 Keep-Alive + Gzip client (avoids repeated TLS handshakes)."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        parsed = urllib.parse.urlparse(self.base_url)
        self.scheme = parsed.scheme or "https"
        self.host = parsed.hostname or "localhost"
        self.port = parsed.port or (443 if self.scheme == "https" else 80)
        self.base_path = parsed.path.rstrip("/")
        self._lock = threading.Lock()
        self._conn: http.client.HTTPConnection | None = None
        self._ssl_ctx = ssl.create_default_context() if self.scheme == "https" else None

    def _new_conn(self, timeout: float) -> http.client.HTTPConnection:
        if self.scheme == "https":
            return http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=self._ssl_ctx)
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)

    def _close_conn(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def request_raw(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 25.0,
    ) -> tuple[int, bytes]:
        hdrs = {
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "gzip",
            "Connection": "keep-alive",
        }
        if headers:
            hdrs.update(headers)
        target_path = f"{self.base_path}{path}"

        with self._lock:
            for attempt in (0, 1):
                if self._conn is None:
                    self._conn = self._new_conn(timeout)
                else:
                    self._conn.timeout = timeout
                try:
                    self._conn.request(method, target_path, body=body, headers=hdrs)
                    resp = self._conn.getresponse()
                    raw = resp.read()
                    enc = (resp.getheader("Content-Encoding") or "").lower()
                    if enc == "gzip" and raw:
                        raw = gzip.decompress(raw)
                    if (resp.getheader("Connection") or "").lower() == "close":
                        self._close_conn()
                    return resp.status, raw
                except (
                    http.client.HTTPException,
                    ConnectionResetError,
                    BrokenPipeError,
                    TimeoutError,
                    OSError,
                ):
                    self._close_conn()
                    if attempt == 1:
                        raise
        raise RuntimeError("Request failed")

    def request_json(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        token: str = "",
        timeout: float = 25.0,
    ) -> dict[str, Any]:
        hdrs = {"Content-Type": "application/json", "Accept": "application/json"}
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        status, raw = self.request_raw(method, path, body=payload, headers=hdrs, timeout=timeout)
        txt = raw.decode("utf-8", errors="ignore")
        try:
            obj = json.loads(txt) if txt else {}
        except Exception:
            obj = {}
        if status < 200 or status >= 300 or obj.get("ok") is False:
            raise RuntimeError(str(obj.get("error") or f"HTTP {status}"))
        return obj


class _BgWorker(QThread):
    done = Signal(object)
    fail = Signal(str)

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self._fn())
        except Exception as exc:
            self.fail.emit(str(exc))


def run_bg(owner: Any, fn: Callable[[], Any], on_ok: Callable[[Any], None], on_err: Callable[[str], None] | None = None) -> None:
    """Execute `fn` on a background QThread without blocking the Qt UI."""
    pool = getattr(owner, "_bg_workers", None)
    if pool is None:
        pool = set()
        setattr(owner, "_bg_workers", pool)
    w = _BgWorker(fn)
    pool.add(w)

    def _cleanup() -> None:
        pool.discard(w)
        w.deleteLater()

    w.done.connect(lambda res: (_cleanup(), on_ok(res)))
    w.fail.connect(lambda msg: (_cleanup(), on_err(msg) if on_err else None))
    w.start()
