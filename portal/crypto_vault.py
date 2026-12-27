"""Authenticated At-Rest Vault Encryption (zero external dependencies).

Format:
    b"CDP1" (4B) | nonce (16B) | ciphertext (N B) | hmac_sha256 (32B)

- Uses PBKDF2-HMAC-SHA256 key derivation per file nonce (unique stream key per file).
- Uses SHA-256 counter-mode keystream XOR encryption.
- Verifies HMAC-SHA256 in constant time BEFORE decrypting (tamper-proof).
- Backward compatible: transparently returns legacy unencrypted bytes if header != b"CDP1".
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path

from portal.security import load_or_create_secret

MAGIC = b"CDP1"
NONCE_LEN = 16
TAG_LEN = 32


def _derive_keys(master_secret: str, nonce: bytes) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", master_secret.encode("utf-8"), nonce, 20_000, dklen=64)
    return dk[:32], dk[32:]


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        blk = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        out.extend(blk)
        counter += 1
    return bytes(out[:length])


def _xor_bytes(data: bytes, mask: bytes) -> bytes:
    """Fast C-level chunked XOR via CPython big-int arithmetic (~100x faster than Python loop)."""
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


def encrypt_bytes(plain: bytes, master_secret: str) -> bytes:
    nonce = secrets.token_bytes(NONCE_LEN)
    enc_key, mac_key = _derive_keys(master_secret, nonce)
    ks = _keystream(enc_key, nonce, len(plain))
    ct = _xor_bytes(plain, ks)
    header = MAGIC + nonce
    tag = hmac.new(mac_key, header + ct, hashlib.sha256).digest()
    return header + ct + tag


def decrypt_bytes(blob: bytes, master_secret: str) -> bytes:
    if not blob.startswith(MAGIC):
        # Legacy plaintext file created before encryption was enabled
        return blob
    if len(blob) < len(MAGIC) + NONCE_LEN + TAG_LEN:
        raise ValueError("Corrupted encrypted vault blob.")
    nonce = blob[len(MAGIC) : len(MAGIC) + NONCE_LEN]
    ct = blob[len(MAGIC) + NONCE_LEN : -TAG_LEN]
    tag = blob[-TAG_LEN:]
    enc_key, mac_key = _derive_keys(master_secret, nonce)
    expected = hmac.new(mac_key, MAGIC + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, tag):
        raise ValueError("Vault integrity check failed (wrong key or tampered file).")
    ks = _keystream(enc_key, nonce, len(ct))
    return _xor_bytes(ct, ks)


def get_vault_master_key(data_dir: Path) -> str:
    return load_or_create_secret("PORTAL_VAULT_KEY", data_dir / ".vault_key")
