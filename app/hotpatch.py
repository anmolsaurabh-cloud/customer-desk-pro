"""Ed25519 cryptographically signed hot-patch loader & verifier for Customer Desk Pro."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

try:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    _HAS_ED25519 = True
except ImportError:  # pragma: no cover
    InvalidSignature = Exception  # type: ignore[assignment,misc]
    Ed25519PublicKey = None  # type: ignore[assignment]
    _HAS_ED25519 = False

# Pinned 32-byte Ed25519 public key (private signing key stays offline / out of repo)
EMBEDDED_PUBLIC_KEY_HEX = "c04fe15b2446f344150821bf57f11cb67a1918d6a5bf9161caf5be2fd54e102c"


def patches_root_dir() -> Path:
    env_dir = os.environ.get("CUSTOMER_DESK_DATA")
    if env_dir:
        base = Path(env_dir)
    elif sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        base = Path(local_app) / "CustomerDesk"
    else:
        base = Path.home() / ".local" / "share" / "customer-desk"
    p = base / "patches"
    p.mkdir(parents=True, exist_ok=True)
    return p


def verify_ed25519_bytes(payload: bytes, signature: bytes, public_key_hex: str = EMBEDDED_PUBLIC_KEY_HEX) -> bool:
    if not _HAS_ED25519 or Ed25519PublicKey is None or len(signature) != 64:
        return False
    try:
        pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
        pub.verify(signature, payload)
        return True
    except (InvalidSignature, ValueError):
        return False


def _safe_patch_member(base_dir: Path, member: str) -> Path:
    norm = member.replace("\\", "/").lstrip("/")
    if not norm or norm.startswith("..") or "/../" in norm:
        raise ValueError(f"Blocked unsafe patch path: {member}")
    base_res = base_dir.resolve()
    dest = (base_res / norm).resolve()
    if dest != base_res and base_res not in dest.parents:
        raise ValueError(f"Patch path escapes sandbox: {member}")
    if dest.suffix.lower() not in ("", ".py", ".json", ".svg", ".ttf", ".txt"):
        raise ValueError(f"Disallowed file type in module patch: {dest.name}")
    return dest


def verify_and_install_hotpatch(
    zip_bytes: bytes,
    sig_bytes: bytes,
    *,
    patch_version: str = "patch",
    public_key_hex: str = EMBEDDED_PUBLIC_KEY_HEX,
    root_dir: Path | None = None,
) -> dict[str, Any]:
    """Verify Ed25519 signature over module zip and extract safely with rollback backup."""
    if not verify_ed25519_bytes(zip_bytes, sig_bytes, public_key_hex=public_key_hex):
        raise ValueError("Ed25519 signature verification failed — hot-patch rejected.")

    root = root_dir or patches_root_dir()
    current_dir = root / "current"
    backup_dir = root / "backup_prev"
    staging_dir = root / "staging"
    if staging_dir.exists():
        shutil.rmtree(staging_dir, ignore_errors=True)
    staging_dir.mkdir(parents=True, exist_ok=True)
    code_dir = staging_dir / "code"
    code_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            dest = _safe_patch_member(code_dir, info.filename)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(zf.read(info.filename))

    (staging_dir / "patch.zip").write_bytes(zip_bytes)
    (staging_dir / "patch.sig").write_bytes(sig_bytes)
    (staging_dir / "meta.json").write_text(
        json.dumps(
            {
                "version": patch_version,
                "sha256": hashlib.sha256(zip_bytes).hexdigest(),
                "pub": public_key_hex,
            }
        ),
        encoding="utf-8",
    )

    if backup_dir.exists():
        shutil.rmtree(backup_dir, ignore_errors=True)
    if current_dir.exists():
        shutil.move(str(current_dir), str(backup_dir))
    shutil.move(str(staging_dir), str(current_dir))
    return {"ok": True, "version": patch_version, "path": str(current_dir / "code")}


def rollback_hotpatch(root_dir: Path | None = None) -> bool:
    root = root_dir or patches_root_dir()
    current_dir = root / "current"
    backup_dir = root / "backup_prev"
    if current_dir.exists():
        shutil.rmtree(current_dir, ignore_errors=True)
    if backup_dir.exists():
        shutil.move(str(backup_dir), str(current_dir))
        return True
    return False


def activate_verified_hotpatches(root_dir: Path | None = None) -> str | None:
    """Re-verify Ed25519 signature at startup before putting patched modules on sys.path."""
    root = root_dir or patches_root_dir()
    cur = root / "current"
    zpath = cur / "patch.zip"
    spath = cur / "patch.sig"
    code_dir = cur / "code"
    if not (zpath.is_file() and spath.is_file() and code_dir.is_dir()):
        return None
    if not verify_ed25519_bytes(zpath.read_bytes(), spath.read_bytes()):
        rollback_hotpatch(root)
        return None
    resolved = str(code_dir.resolve())
    if resolved not in sys.path:
        sys.path.insert(0, resolved)
    try:
        meta = json.loads((cur / "meta.json").read_text(encoding="utf-8"))
        return str(meta.get("version") or "patched")
    except Exception:
        return "patched"


def fetch_and_apply_portal_hotpatch(
    portal_base_url: str,
    *,
    timeout: float = 12.0,
    status_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Query /api/desktop/patch-manifest and install newest Ed25519-signed module patch."""
    base = portal_base_url.strip().rstrip("/")
    req = urllib.request.Request(f"{base}/api/desktop/patch-manifest", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    manifest = data.get("manifest") or {}
    patches = manifest.get("patches") or []
    if not patches:
        return {"ok": True, "updated": False, "message": "App modules are already up to date."}
    latest = patches[-1]
    zip_url = str(latest.get("url") or "")
    sig_url = str(latest.get("sig_url") or "")
    ver = str(latest.get("version") or "patch")
    if not (zip_url.startswith("https://") or zip_url.startswith(base)):
        raise ValueError("Unsafe hot-patch download URL.")
    if status_cb:
        status_cb(f"Downloading verified security patch {ver}...")
    zbytes = urllib.request.urlopen(zip_url, timeout=20).read()
    if sig_url:
        sbytes = urllib.request.urlopen(sig_url, timeout=20).read()
    else:
        sbytes = bytes.fromhex(str(latest.get("sig_hex") or ""))
    res = verify_and_install_hotpatch(zbytes, sbytes, patch_version=ver)
    return {"ok": True, "updated": True, "version": ver, **res}
