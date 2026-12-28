"""Security utilities for Customer Desk Pro Cloud Portal.

- PBKDF2-HMAC-SHA256 (260,000 iterations) password & recovery code hashing
- HMAC-SHA256 session tokens with token_version + JTI revocation
- Strict input sanitization (anti-XSS, anti-prompt-injection, anti-SVG, magic-byte file verification)
- Sliding-window rate limiting + constant-time comparisons
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

PBKDF2_ITERATIONS = 260_000
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB per file

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
    ".txt",
}

CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".txt": "text/plain; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ttf": "font/ttf",
    ".woff2": "font/woff2",
}

# Core constant profile fields that cannot be shadowed/deleted as custom fields
PROTECTED_PROFILE_KEYS = {
    "id",
    "user_id",
    "username",
    "user id",
    "name",
    "full_name",
    "full name",
    "fullname",
    "dob",
    "date_of_birth",
    "date of birth",
    "address",
    "phone",
    "mobile",
    "mobile_number",
    "mobile number",
    "photo",
    "photo_base64",
    "password",
    "tier",
}

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_BIDI_ZERO_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")


def load_or_create_secret(env_name: str, fallback_file: Path) -> str:
    val = os.environ.get(env_name, "").strip()
    if val:
        return val
    if fallback_file.is_file():
        saved = fallback_file.read_text(encoding="utf-8").strip()
        if saved:
            return saved
    fallback_file.parent.mkdir(parents=True, exist_ok=True)
    generated = secrets.token_urlsafe(48)
    fallback_file.write_text(generated, encoding="utf-8")
    try:
        os.chmod(fallback_file, 0o600)
    except OSError:
        pass
    return generated


def hash_password(password: str, salt: str | None = None) -> str:
    """Return `pbkdf2_sha256$<iterations>$<salt_b64>$<hash_b64>`."""
    if salt is None:
        salt_bytes = secrets.token_bytes(16)
    else:
        salt_bytes = base64.urlsafe_b64decode(salt.encode("ascii"))
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_bytes,
        PBKDF2_ITERATIONS,
    )
    salt_b64 = base64.urlsafe_b64encode(salt_bytes).decode("ascii")
    dk_b64 = base64.urlsafe_b64encode(dk).decode("ascii")
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt_b64}${dk_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify password against stored PBKDF2 hash in constant time."""
    try:
        algo, iters_s, salt_b64, dk_b64 = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iters = int(iters_s)
        salt_bytes = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(dk_b64.encode("ascii"))
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt_bytes,
            iters,
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(txt: str) -> bytes:
    pad = "=" * ((4 - len(txt) % 4) % 4)
    return base64.urlsafe_b64decode((txt + pad).encode("ascii"))


def create_session_token(payload: dict[str, Any], secret: str, ttl_seconds: int = 86_400 * 7) -> str:
    """Create a compact HMAC-SHA256 signed session token (compatible with Web cookies & Bearer)."""
    body = dict(payload)
    now = int(time.time())
    body["exp"] = now + int(ttl_seconds)
    body["iat"] = now
    body["jti"] = secrets.token_hex(12)
    raw = _b64e(json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).digest()
    return f"{raw}.{_b64e(sig)}"


def verify_session_token(token: str, secret: str) -> dict[str, Any] | None:
    """Return payload if signature is valid and unexpired, else None."""
    if not token or "." not in token:
        return None
    try:
        raw, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).digest()
        actual_sig = _b64d(sig_b64)
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        payload = json.loads(_b64d(raw).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def sanitize_plain_text(value: Any, *, max_len: int = 240, multiline: bool = False) -> str:
    """Remove control chars, ANSI escapes, null bytes, and bidi spoofing characters."""
    s = str(value or "")
    s = s.replace("\x00", "")
    s = _ANSI_RE.sub("", s)
    s = _BIDI_ZERO_RE.sub("", s)
    if multiline:
        s = "".join(ch for ch in s if ch in ("\n", "\t") or ord(ch) >= 32)
    else:
        s = "".join(" " if ch in ("\r", "\n", "\t") else ch for ch in s if ch in ("\r", "\n", "\t") or ord(ch) >= 32)
    return s.strip()[:max_len]


def sanitize_filename(name: str) -> str:
    base = Path(sanitize_plain_text(name or "document", max_len=160)).name
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" .")
    if not cleaned:
        cleaned = "document"
    return cleaned[:120]


def validate_username(user_id: str) -> str:
    uid = sanitize_plain_text(user_id, max_len=32).upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{2,31}", uid):
        raise ValueError("User ID must be 3–32 characters (letters, digits, '-' or '_').")
    return uid


def validate_category_name(name: str) -> str:
    clean = sanitize_plain_text(name, max_len=36)
    clean = re.sub(r"\s+", " ", clean).strip()
    if len(clean) < 2:
        raise ValueError("Category name must be at least 2 characters.")
    if clean.upper() == "ALL":
        raise ValueError("'ALL' is reserved and cannot be used as a category name.")
    if not re.fullmatch(r"[A-Za-z0-9 _&/+().-]{2,36}", clean):
        raise ValueError("Category name contains unsupported characters.")
    return clean


def validate_custom_fields(raw_fields: Any) -> list[dict[str, str]]:
    if raw_fields is None:
        return []
    if not isinstance(raw_fields, list):
        raise ValueError("custom_fields must be a list of {key, value} items.")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw_fields:
        if not isinstance(item, dict):
            raise ValueError("Each custom field must be an object with 'key' and 'value'.")
        k = sanitize_plain_text(item.get("key", ""), max_len=40)
        v = sanitize_plain_text(item.get("value", ""), max_len=240)
        if not k:
            continue
        kl = k.lower()
        if kl in PROTECTED_PROFILE_KEYS:
            raise ValueError(f"'{k}' is a protected core field and cannot be modified here.")
        if kl in seen:
            raise ValueError(f"Duplicate custom field '{k}'.")
        seen.add(kl)
        out.append({"key": k, "value": v})
        if len(out) > 25:
            raise ValueError("Maximum 25 custom profile fields allowed.")
    return out


def validate_upload_extension(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise ValueError(f"Unsupported file type '{ext or 'none'}'. Allowed: {allowed}")
    return ext


def validate_file_magic(ext: str, raw: bytes) -> None:
    """Verify uploaded bytes actually match the declared file extension (blocks disguised payloads)."""
    if not raw:
        raise ValueError("Uploaded file is empty.")
    e = ext.lower()
    head = raw[:16]
    if head.startswith((b"MZ", b"\x7fELF", b"#!")):
        raise ValueError("Executable scripts/binaries are blocked for security.")
    if e == ".pdf":
        if b"%PDF-" not in raw[:1024]:
            raise ValueError("Invalid PDF file header.")
    elif e == ".png":
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Invalid PNG image header.")
    elif e in (".jpg", ".jpeg"):
        if not raw.startswith(b"\xff\xd8\xff"):
            raise ValueError("Invalid JPEG image header.")
    elif e == ".webp":
        if not (len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"):
            raise ValueError("Invalid WEBP image header.")
    elif e == ".bmp":
        if not raw.startswith(b"BM"):
            raise ValueError("Invalid BMP image header.")
    elif e in (".tif", ".tiff"):
        if not raw.startswith((b"II*\x00", b"MM\x00*")):
            raise ValueError("Invalid TIFF image header.")
    elif e == ".txt":
        if b"\x00" in raw:
            raise ValueError("Binary data not allowed in .txt files.")
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("Text files must be valid UTF-8.") from exc


def validate_raster_data_url(data_url: str, max_bytes: int = 2 * 1024 * 1024) -> str:
    """Strictly allow raster PNG/JPEG/WEBP data URLs (blocks SVG XSS payloads)."""
    s = (data_url or "").strip()
    m = re.match(r"^data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=]+)$", s)
    if not m:
        raise ValueError("Only PNG, JPEG, or WEBP base64 images are allowed.")
    mime, b64_part = m.group(1), m.group(2)
    try:
        raw = base64.b64decode(b64_part, validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 image encoding.") from exc
    if not raw or len(raw) > max_bytes:
        raise ValueError(f"Profile photo must be between 1 B and {max_bytes // 1024} KB.")
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[mime]
    validate_file_magic(ext, raw)
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
    except ImportError:
        pass
    except Exception as exc:
        raise ValueError("Corrupted or invalid image data.") from exc
    return f"data:{mime};base64,{b64_part}"


def validate_password_strength(password: str) -> None:
    pw = password or ""
    if len(pw) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    if len(pw) > 256:
        raise ValueError("Password must not exceed 256 characters.")
    if len(set(pw)) < 3:
        raise ValueError("Password is too repetitive. Mix different characters.")
    weak = {"password", "password1", "12345678", "123456789", "1234567890", "qwerty123", "iloveyou"}
    if pw.lower() in weak:
        raise ValueError("This password is too common. Choose a stronger password.")
    classes = sum(
        [
            any(c.islower() for c in pw),
            any(c.isupper() for c in pw),
            any(c.isdigit() for c in pw),
            any(not c.isalnum() for c in pw),
        ]
    )
    if classes < 2:
        raise ValueError("Password must mix at least 2 types (letters, numbers, or symbols).")


class LoginRateLimiter:
    """Thread-safe sliding-window rate limiter supporting IP + account throttling."""

    def __init__(self, max_attempts: int = 8, window_seconds: int = 300) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._attempts: dict[str, list[float]] = {}

    def is_allowed(self, *keys: str) -> bool:
        now = time.time()
        cutoff = now - self.window_seconds
        with self._lock:
            for key in keys:
                if not key:
                    continue
                recent = [t for t in self._attempts.get(key, []) if t >= cutoff]
                if recent:
                    self._attempts[key] = recent
                else:
                    self._attempts.pop(key, None)
                if len(recent) >= self.max_attempts:
                    return False
            return True

    def record_failure(self, *keys: str) -> None:
        now = time.time()
        with self._lock:
            for key in keys:
                if key:
                    self._attempts.setdefault(key, []).append(now)

    def reset(self, *keys: str) -> None:
        with self._lock:
            for key in keys:
                if key:
                    self._attempts.pop(key, None)


class SessionRevocationStore:
    """In-memory JTI revocation store so logged-out tokens cannot be replayed."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._revoked: dict[str, float] = {}

    def revoke(self, jti: str, exp_ts: int | float) -> None:
        if not jti:
            return
        now = time.time()
        with self._lock:
            self._revoked = {k: v for k, v in self._revoked.items() if v > now}
            self._revoked[jti] = float(exp_ts or (now + 86_400 * 7))

    def is_revoked(self, jti: str) -> bool:
        if not jti:
            return False
        now = time.time()
        with self._lock:
            exp = self._revoked.get(jti)
            if exp is None:
                return False
            if exp <= now:
                self._revoked.pop(jti, None)
                return False
            return True
