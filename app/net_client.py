"""High-speed Keep-Alive HTTPS Client, DPAPI-Backed AES-256-GCM Encrypted Disk Cache, and Qt Worker."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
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
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any, Callable

try:
    from PySide6.QtCore import QThread, Qt, Signal
except ImportError:  # pragma: no cover - headless non-GUI usage
    QThread = object  # type: ignore[assignment,misc]
    Qt = None  # type: ignore[assignment]
    Signal = lambda *_a, **_kw: None  # type: ignore[assignment]

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    _HAS_AES = True
except ImportError:  # pragma: no cover
    AESGCM = None  # type: ignore[assignment]
    HKDF = None  # type: ignore[assignment]
    hashes = None  # type: ignore[assignment]
    _HAS_AES = False

USER_AGENT = "CustomerDeskPro-Desktop/4.2"
_CACHE_MAGIC = b"CDPC2"
_DPAPI_PREFIX = "CDP_DPAPI1:"
_DPAPI_ENTROPY = b"CustomerDeskPro-LocalKey-v2"
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class HttpStatusError(RuntimeError):
    """HTTP error carrying status code so sync clients can separate transient vs permanent failures."""

    def __init__(self, status: int, error: str) -> None:
        self.status = int(status)
        self.error = str(error or f"HTTP {status}")
        super().__init__(self.error)


def validate_portal_url(url: str, *, allow_insecure_loopback: bool = True) -> str:
    """Validate server URL, requiring HTTPS for all non-loopback hosts."""
    clean = (url or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(clean)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if scheme not in ("https", "http") or not host:
        raise ValueError("Enter a valid https:// portal URL.")
    if scheme == "http" and not (allow_insecure_loopback and host in _LOOPBACK_HOSTS):
        raise ValueError("Insecure http:// is blocked for remote servers. Use https:// instead.")
    return clean


def is_transient_sync_error(exc: Exception) -> bool:
    """Return True if an exception represents an offline/transient network or 5xx error safe to retry."""
    if isinstance(exc, (ssl.SSLCertVerificationError, ValueError)):
        return False
    if isinstance(exc, HttpStatusError):
        return exc.status >= 500 or exc.status in (408, 429)
    return isinstance(exc, (TimeoutError, ConnectionError, http.client.HTTPException, urllib.error.URLError, OSError))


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


def harden_private_file(path: Path) -> None:
    """Restrict local private file permissions where supported by the OS."""
    try:
        if path.exists():
            os.chmod(path, 0o600)
    except OSError:
        pass


def _dpapi_call(data: bytes, *, encrypt: bool) -> bytes:
    """Protect or unprotect secret bytes with Windows DPAPI scoped to the active Windows user."""
    if sys.platform != "win32":  # pragma: no cover - platform guard
        raise RuntimeError("DPAPI is only available on Windows.")

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]

    def _make_blob(raw: bytes) -> tuple[_DATA_BLOB, Any]:
        buf = ctypes.create_string_buffer(raw, len(raw))
        blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
        return blob, buf

    in_blob, _in_buf = _make_blob(data)
    ent_blob, _ent_buf = _make_blob(_DPAPI_ENTROPY)
    out_blob = _DATA_BLOB()
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    args = (
        (ctypes.byref(in_blob), "CustomerDeskPro", ctypes.byref(ent_blob), None, None, 0x01, ctypes.byref(out_blob))
        if encrypt
        else (ctypes.byref(in_blob), None, ctypes.byref(ent_blob), None, None, 0x01, ctypes.byref(out_blob))
    )
    ok = fn(*args)
    if not ok:
        raise ctypes.WinError()  # type: ignore[attr-defined]
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def protect_local_key_bytes(raw: bytes) -> str:
    """Encode a 32-byte local key, sealing it via Windows DPAPI when running on Windows."""
    if sys.platform == "win32":
        sealed = _dpapi_call(raw, encrypt=True)
        return _DPAPI_PREFIX + base64.urlsafe_b64encode(sealed).decode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def unprotect_local_key_text(text: str) -> tuple[bytes | None, bool]:
    """Decode a stored local key string, returning `(key_bytes, needs_upgrade_to_dpapi)`."""
    clean = (text or "").strip()
    if not clean:
        return None, False
    if clean.startswith(_DPAPI_PREFIX):
        if sys.platform != "win32":
            return None, False
        raw_sealed = base64.urlsafe_b64decode(clean[len(_DPAPI_PREFIX) :].encode("ascii"))
        unsealed = _dpapi_call(raw_sealed, encrypt=False)
        return (unsealed if len(unsealed) == 32 else None), False
    raw = base64.urlsafe_b64decode(clean.encode("ascii"))
    if len(raw) != 32:
        return None, False
    return raw, sys.platform == "win32"


def load_or_create_sealed_key(key_path: Path) -> bytes:
    """Load a 256-bit local encryption key (DPAPI-sealed on Windows) or generate one securely."""
    key_path = Path(key_path)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.is_file():
        try:
            raw, needs_upgrade = unprotect_local_key_text(key_path.read_text(encoding="utf-8"))
            if raw is not None and len(raw) == 32:
                if needs_upgrade:
                    try:
                        key_path.write_text(protect_local_key_bytes(raw), encoding="utf-8")
                    except Exception:
                        pass
                harden_private_file(key_path)
                return raw
        except Exception:
            pass
    key = secrets.token_bytes(32)
    try:
        key_path.write_text(protect_local_key_bytes(key), encoding="utf-8")
    except Exception:
        # Only fall back to bare key encoding if Windows DPAPI is unavailable in restricted service context
        key_path.write_text(base64.urlsafe_b64encode(key).decode("ascii"), encoding="utf-8")
    harden_private_file(key_path)
    return key


class DesktopDiskCache:
    """Fail-closed AES-256-GCM encrypted offline-first cache for JSON metadata & document bytes."""

    def __init__(self, root: Path | None = None) -> None:
        if not _HAS_AES or AESGCM is None:
            raise RuntimeError("AES-256-GCM cryptography backend is required for encrypted disk cache.")
        self.root = root or cache_base_dir()
        self.meta_dir = self.root / "meta"
        self.blob_dir = self.root / "blobs"
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.blob_dir.mkdir(parents=True, exist_ok=True)
        self._key = load_or_create_sealed_key(self.root / ".cache_key")

    def derive_subkey(self, purpose: bytes) -> bytes:
        """Derive an isolated 256-bit purpose-specific key using HKDF-SHA256."""
        if HKDF is not None and hashes is not None:
            return HKDF(
                algorithm=hashes.SHA256(),
                length=32,
                salt=b"CustomerDeskPro-LocalSubkey-v2",
                info=purpose,
            ).derive(self._key)
        return hashlib.sha256(self._key + b"|" + purpose).digest()

    def _seal(self, plain: bytes, aad: bytes) -> bytes:
        if not _HAS_AES or AESGCM is None:
            raise RuntimeError("AES-256-GCM encryption unavailable.")
        nonce = secrets.token_bytes(12)
        ct = AESGCM(self._key).encrypt(nonce, plain, _CACHE_MAGIC + nonce + aad)
        return _CACHE_MAGIC + nonce + ct

    def _open(self, blob: bytes, aad: bytes) -> bytes | None:
        if not blob.startswith(_CACHE_MAGIC):
            # Reject untrusted / legacy plaintext cache blobs so only authenticated ciphertexts are trusted
            return None
        if not _HAS_AES or AESGCM is None or len(blob) < len(_CACHE_MAGIC) + 12 + 16:
            return None
        nonce = blob[len(_CACHE_MAGIC) : len(_CACHE_MAGIC) + 12]
        ct = blob[len(_CACHE_MAGIC) + 12 :]
        try:
            return AESGCM(self._key).decrypt(nonce, ct, _CACHE_MAGIC + nonce + aad)
        except Exception:
            return None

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
            harden_private_file(f)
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
            harden_private_file(f)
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

    def delete_bytes(self, key: str) -> None:
        sk = self._safe(key)
        for target in (self.blob_dir / sk, self.meta_dir / f"{sk}.json"):
            try:
                if target.exists():
                    target.unlink()
            except OSError:
                pass


class KeepAliveHttpClient:
    """Thread-safe HTTP/1.1 Keep-Alive + Gzip client enforcing HTTPS/TLSv1.2+ on remote servers."""

    def __init__(self, base_url: str) -> None:
        self.base_url = validate_portal_url(base_url)
        parsed = urllib.parse.urlparse(self.base_url)
        self.scheme = parsed.scheme or "https"
        self.host = parsed.hostname or "localhost"
        self.port = parsed.port or (443 if self.scheme == "https" else 80)
        self.base_path = parsed.path.rstrip("/")
        self._lock = threading.Lock()
        self._conn: http.client.HTTPConnection | None = None
        if self.scheme == "https":
            ctx = ssl.create_default_context()
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            self._ssl_ctx: ssl.SSLContext | None = ctx
        else:
            self._ssl_ctx = None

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
        upload_progress: Callable[[int, int], None] | None = None,
        download_progress: Callable[[int, int], None] | None = None,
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
                    if upload_progress is not None and body is not None and len(body) > 0:
                        total_up = len(body)
                        try:
                            upload_progress(0, total_up)
                        except Exception:
                            pass
                        self._conn.putrequest(method, target_path)
                        has_cl = False
                        for hk, hv in hdrs.items():
                            if hk.lower() == "content-length":
                                has_cl = True
                            self._conn.putheader(hk, hv)
                        if not has_cl:
                            self._conn.putheader("Content-Length", str(total_up))
                        self._conn.endheaders()
                        chunk_sz = max(2048, min(32768, total_up // 20 or 2048))
                        sent = 0
                        mv = memoryview(body)
                        while sent < total_up:
                            end = min(total_up, sent + chunk_sz)
                            self._conn.send(mv[sent:end])
                            sent = end
                            try:
                                upload_progress(sent, total_up)
                            except Exception:
                                pass
                    else:
                        self._conn.request(method, target_path, body=body, headers=hdrs)
                    resp = self._conn.getresponse()
                    if download_progress is not None:
                        cl_hdr = resp.getheader("Content-Length") or "0"
                        try:
                            total_dn = max(0, int(cl_hdr))
                        except ValueError:
                            total_dn = 0
                        try:
                            download_progress(0, total_dn)
                        except Exception:
                            pass
                        chunks = bytearray()
                        while True:
                            part = resp.read(16384)
                            if not part:
                                break
                            chunks.extend(part)
                            try:
                                download_progress(len(chunks), total_dn or len(chunks))
                            except Exception:
                                pass
                        raw = bytes(chunks)
                        try:
                            download_progress(len(raw), max(total_dn, len(raw)))
                        except Exception:
                            pass
                    else:
                        raw = resp.read()
                    enc = (resp.getheader("Content-Encoding") or "").lower()
                    if enc == "gzip" and raw:
                        raw = gzip.decompress(raw)
                    if (resp.getheader("Connection") or "").lower() == "close":
                        self._close_conn()
                    return resp.status, raw
                except ssl.SSLCertVerificationError:
                    self._close_conn()
                    raise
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
        headers: dict[str, str] | None = None,
        timeout: float = 25.0,
        upload_progress: Callable[[int, int], None] | None = None,
        download_progress: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        hdrs = {"Content-Type": "application/json", "Accept": "application/json"}
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
        if headers:
            hdrs.update(headers)
        payload = json.dumps(body).encode("utf-8") if body is not None else None
        status, raw = self.request_raw(
            method,
            path,
            body=payload,
            headers=hdrs,
            timeout=timeout,
            upload_progress=upload_progress,
            download_progress=download_progress,
        )
        txt = raw.decode("utf-8", errors="ignore")
        try:
            obj = json.loads(txt) if txt else {}
        except Exception:
            obj = {}
        if status < 200 or status >= 300 or obj.get("ok") is False:
            raise HttpStatusError(status, str(obj.get("error") or f"HTTP {status}"))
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


def wait_bg_workers(owner: Any, timeout_ms: int = 3000) -> None:
    """Wait cleanly for active background QThreads on owner before teardown."""
    pool = getattr(owner, "_bg_workers", None)
    if not pool:
        return
    for w in list(pool):
        try:
            if hasattr(w, "isRunning") and w.isRunning():
                w.wait(max(100, int(timeout_ms)))
        except RuntimeError:
            pass


def run_bg(owner: Any, fn: Callable[[], Any], on_ok: Callable[[Any], None], on_err: Callable[[str], None] | None = None) -> None:
    """Execute `fn` on a background QThread without blocking or destroying the Qt thread early."""
    pool = getattr(owner, "_bg_workers", None)
    if pool is None:
        pool = set()
        setattr(owner, "_bg_workers", pool)
    w = _BgWorker(fn)
    pool.add(w)

    def _finish_cleanup() -> None:
        pool.discard(w)
        try:
            w.deleteLater()
        except RuntimeError:
            pass

    def _deliver_ok(res: Any) -> None:
        try:
            on_ok(res)
        except RuntimeError:
            pass

    def _deliver_err(msg: str) -> None:
        if on_err is None:
            return
        try:
            on_err(msg)
        except RuntimeError:
            pass

    conn_type = Qt.ConnectionType.QueuedConnection if Qt is not None else None
    if conn_type is not None:
        w.done.connect(_deliver_ok, conn_type)
        w.fail.connect(_deliver_err, conn_type)
        w.finished.connect(_finish_cleanup, conn_type)
    else:
        w.done.connect(_deliver_ok)
        w.fail.connect(_deliver_err)
        w.finished.connect(_finish_cleanup)
    w.start()
