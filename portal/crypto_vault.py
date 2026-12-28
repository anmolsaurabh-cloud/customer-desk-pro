"""Authenticated At-Rest Vault Encryption (AES-256-GCM Primary + Legacy CDP1 Fallback).

Formats:
- CDP2 (Primary, 256-bit AES-256-GCM via `cryptography`):
    b"CDP2" (4B) | nonce (12B) | aes256_gcm_ciphertext_and_tag (N + 16B)
  Uses 256-bit per-file key derived via HKDF-SHA256 from PBKDF2-stretched master secret.
  Binds b"CDP2" | nonce | aad as Associated Authenticated Data (tamper-proof).
- CDP1 (Legacy fallback / backward compatibility):
    b"CDP1" (4B) | nonce (16B) | ciphertext (N B) | hmac_sha256 (32B)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
from pathlib import Path

from portal.security import load_or_create_secret

MAGIC_V1 = b"CDP1"
MAGIC_V2 = b"CDP2"
NONCE_LEN_V1 = 16
NONCE_LEN_V2 = 12
TAG_LEN_V1 = 32
ENC_TEXT_PREFIX = "enc:CDP2:"
ENC_TEXT_PREFIX_V1 = "enc:CDP1:"

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    HAS_AES_GCM = True
except ImportError:  # pragma: no cover
    AESGCM = None  # type: ignore[assignment]
    HKDF = None  # type: ignore[assignment]
    hashes = None  # type: ignore[assignment]
    HAS_AES_GCM = False

_ROOT_KEY_LOCK = threading.Lock()
_ROOT_KEY_CACHE: dict[str, bytes] = {}


def _get_stretched_root_key(master_secret: str) -> bytes:
    """Derive a 256-bit root key from master_secret once and cache safely in memory."""
    if not master_secret:
        raise ValueError("Vault master secret cannot be empty.")
    digest_id = hashlib.sha256(master_secret.encode("utf-8")).hexdigest()
    with _ROOT_KEY_LOCK:
        cached = _ROOT_KEY_CACHE.get(digest_id)
        if cached is not None:
            return cached
    root = hashlib.pbkdf2_hmac(
        "sha256",
        master_secret.encode("utf-8"),
        b"CustomerDeskPro-AES256GCM-Root-v2",
        100_000,
        dklen=32,
    )
    with _ROOT_KEY_LOCK:
        if len(_ROOT_KEY_CACHE) > 32:
            _ROOT_KEY_CACHE.clear()
        _ROOT_KEY_CACHE[digest_id] = root
    return root


def _derive_v2_file_key(master_secret: str, nonce: bytes) -> bytes:
    root = _get_stretched_root_key(master_secret)
    if HAS_AES_GCM and HKDF is not None and hashes is not None:
        return HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=nonce,
            info=b"cdp2-aes256gcm-file-key",
        ).derive(root)
    return hmac.new(root, b"cdp2-key" + nonce, hashlib.sha256).digest()


def _derive_keys_v1(master_secret: str, nonce: bytes) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", master_secret.encode("utf-8"), nonce, 20_000, dklen=64)
    return dk[:32], dk[32:]


def _keystream_v1(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        blk = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        out.extend(blk)
        counter += 1
    return bytes(out[:length])


def _xor_bytes(data: bytes, mask: bytes) -> bytes:
    n = len(data)
    if n == 0:
        return b""
    chunk = 262_144
    if n <= chunk:
        return (int.from_bytes(data, "big") ^ int.from_bytes(mask, "big")).to_bytes(n, "big")
    out = bytearray(n)
    mv_d = memoryview(data)
    mv_m = memoryview(mask)
    for i in range(0, n, chunk):
        j = min(i + chunk, n)
        sz = j - i
        out[i:j] = (int.from_bytes(mv_d[i:j], "big") ^ int.from_bytes(mv_m[i:j], "big")).to_bytes(sz, "big")
    return bytes(out)


def _encrypt_v1(plain: bytes, master_secret: str) -> bytes:
    nonce = secrets.token_bytes(NONCE_LEN_V1)
    enc_key, mac_key = _derive_keys_v1(master_secret, nonce)
    ks = _keystream_v1(enc_key, nonce, len(plain))
    ct = _xor_bytes(plain, ks)
    header = MAGIC_V1 + nonce
    tag = hmac.new(mac_key, header + ct, hashlib.sha256).digest()
    return header + ct + tag


def _decrypt_v1(blob: bytes, master_secret: str) -> bytes:
    if len(blob) < len(MAGIC_V1) + NONCE_LEN_V1 + TAG_LEN_V1:
        raise ValueError("Corrupted CDP1 encrypted vault blob.")
    nonce = blob[len(MAGIC_V1) : len(MAGIC_V1) + NONCE_LEN_V1]
    ct = blob[len(MAGIC_V1) + NONCE_LEN_V1 : -TAG_LEN_V1]
    tag = blob[-TAG_LEN_V1:]
    enc_key, mac_key = _derive_keys_v1(master_secret, nonce)
    expected = hmac.new(mac_key, MAGIC_V1 + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, tag):
        raise ValueError("Vault integrity check failed (wrong key or tampered file).")
    ks = _keystream_v1(enc_key, nonce, len(ct))
    return _xor_bytes(ct, ks)


def encrypt_bytes(plain: bytes, master_secret: str, *, aad: bytes = b"") -> bytes:
    """Encrypt bytes using 256-bit AES-256-GCM (CDP2) when available, else CDP1."""
    if HAS_AES_GCM and AESGCM is not None:
        nonce = secrets.token_bytes(NONCE_LEN_V2)
        key = _derive_v2_file_key(master_secret, nonce)
        ct = AESGCM(key).encrypt(nonce, plain, MAGIC_V2 + nonce + aad)
        return MAGIC_V2 + nonce + ct
    return _encrypt_v1(plain, master_secret)


def decrypt_bytes(blob: bytes, master_secret: str, *, aad: bytes = b"", allow_legacy_plaintext: bool = True) -> bytes:
    """Decrypt CDP2 (AES-256-GCM), CDP1 (legacy), or optionally legacy plaintext bytes."""
    if blob.startswith(MAGIC_V2):
        if not HAS_AES_GCM or AESGCM is None:
            raise RuntimeError("AES-256-GCM requires the 'cryptography' package to decrypt CDP2 data.")
        if len(blob) < len(MAGIC_V2) + NONCE_LEN_V2 + 16:
            raise ValueError("Corrupted CDP2 encrypted vault blob.")
        nonce = blob[len(MAGIC_V2) : len(MAGIC_V2) + NONCE_LEN_V2]
        ct = blob[len(MAGIC_V2) + NONCE_LEN_V2 :]
        key = _derive_v2_file_key(master_secret, nonce)
        try:
            return AESGCM(key).decrypt(nonce, ct, MAGIC_V2 + nonce + aad)
        except Exception as exc:
            raise ValueError("Vault AES-256-GCM integrity check failed (wrong key or tampered data).") from exc

    if blob.startswith(MAGIC_V1):
        return _decrypt_v1(blob, master_secret)

    if allow_legacy_plaintext:
        return blob
    raise ValueError("Unencrypted vault blob rejected.")


def is_encrypted_blob(blob: bytes) -> bool:
    return blob.startswith(MAGIC_V2) or blob.startswith(MAGIC_V1)


def encrypt_text(plain: str, master_secret: str, *, context: str = "db_pii") -> str:
    """Encrypt a UTF-8 field value for DB storage at rest."""
    if not plain:
        return ""
    if plain.startswith(ENC_TEXT_PREFIX) or plain.startswith(ENC_TEXT_PREFIX_V1):
        return plain
    blob = encrypt_bytes(plain.encode("utf-8"), master_secret, aad=context.encode("utf-8"))
    prefix = ENC_TEXT_PREFIX if blob.startswith(MAGIC_V2) else ENC_TEXT_PREFIX_V1
    return prefix + base64.urlsafe_b64encode(blob).decode("ascii")


def decrypt_text(value: str, master_secret: str, *, context: str = "db_pii") -> str:
    """Decrypt an encrypted DB field value (transparently returns legacy plaintext)."""
    if not value:
        return ""
    if value.startswith(ENC_TEXT_PREFIX):
        raw = base64.urlsafe_b64decode(value[len(ENC_TEXT_PREFIX) :].encode("ascii"))
        return decrypt_bytes(raw, master_secret, aad=context.encode("utf-8"), allow_legacy_plaintext=False).decode("utf-8")
    if value.startswith(ENC_TEXT_PREFIX_V1):
        raw = base64.urlsafe_b64decode(value[len(ENC_TEXT_PREFIX_V1) :].encode("ascii"))
        return decrypt_bytes(raw, master_secret, allow_legacy_plaintext=False).decode("utf-8")
    return value


def encryption_backend_info() -> dict[str, object]:
    return {
        "cipher": "AES-256-GCM" if HAS_AES_GCM else "SHA256-CTR-HMAC",
        "key_bits": 256,
        "format": "CDP2" if HAS_AES_GCM else "CDP1",
        "aes_gcm_enabled": HAS_AES_GCM,
    }


def get_vault_master_key(data_dir: Path) -> str:
    return load_or_create_secret("PORTAL_VAULT_KEY", data_dir / ".vault_key")
