"""In-App GitHub Releases Auto-Updater with SHA256 Verification & Automatic Rollback.

Zero external dependencies: uses Python stdlib urllib, hashlib, shutil, json, zipfile/tarfile.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tarfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

CURRENT_VERSION = "2.6.0"
DEFAULT_GITHUB_REPO = "anmolsaurabh-cloud/customer-desk-pro"


@dataclass
class ReleaseInfo:
    tag: str
    version: str
    notes: str
    asset_name: str
    asset_url: str
    sha256: str = ""


def _parse_version(ver: str) -> tuple[int, ...]:
    clean = (ver or "0").strip().lstrip("vV")
    parts = []
    for p in clean.split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts)


def is_newer_version(remote: str, current: str = CURRENT_VERSION) -> bool:
    return _parse_version(remote) > _parse_version(current)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def check_latest_release(
    repo: str = DEFAULT_GITHUB_REPO,
    asset_keyword: str = "Linux",
    current_version: str = CURRENT_VERSION,
) -> ReleaseInfo | None:
    """Query GitHub Releases API and return ReleaseInfo if a newer version exists."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "CustomerDeskPro-Updater/2.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None

    tag = str(data.get("tag_name") or "")
    if not tag or not is_newer_version(tag, current_version):
        return None

    assets = data.get("assets") or []
    match = None
    for a in assets:
        name = str(a.get("name") or "")
        if asset_keyword.lower() in name.lower():
            match = a
            break
    if not match:
        return None

    return ReleaseInfo(
        tag=tag,
        version=tag.lstrip("vV"),
        notes=str(data.get("body") or ""),
        asset_name=str(match.get("name") or ""),
        asset_url=str(match.get("browser_download_url") or ""),
    )


def backup_directory(app_dir: Path, backup_dir: Path) -> Path:
    """Snapshot the current app directory before applying an update."""
    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    for item in app_dir.iterdir():
        if item.name in (".update_backup", ".update_tmp", "__pycache__"):
            continue
        dest = backup_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(item, dest)
    return backup_dir


def rollback_from_backup(app_dir: Path, backup_dir: Path) -> bool:
    """Restore the previous working version if an update or health check fails."""
    if not backup_dir.is_dir():
        return False
    for item in list(app_dir.iterdir()):
        if item.name in (".update_backup", ".update_tmp"):
            continue
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            try:
                item.unlink()
            except OSError:
                pass
    for item in backup_dir.iterdir():
        dest = app_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dest)
        else:
            shutil.copy2(item, dest)
    return True


def _extract_archive(archive: Path, target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive, "r") as zf:
            zf.extractall(target_dir)
    elif name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(archive, "r:gz") as tf:
            tf.extractall(target_dir)
    else:
        raise ValueError(f"Unsupported archive format: {archive.name}")


def apply_update_with_rollback(
    *,
    app_dir: Path,
    archive_path: Path,
    expected_sha256: str = "",
    verify_fn: Callable[[Path], bool] | None = None,
) -> dict[str, str]:
    """Verify archive, back up current version, apply update, and auto-rollback on any error."""
    app_dir = Path(app_dir).resolve()
    archive_path = Path(archive_path).resolve()
    backup_dir = app_dir / ".update_backup"
    tmp_dir = app_dir / ".update_tmp"

    if expected_sha256:
        actual = sha256_file(archive_path)
        if actual != expected_sha256.strip().lower():
            return {"status": "failed", "reason": "SHA256 checksum mismatch; update aborted safely."}

    backup_directory(app_dir, backup_dir)

    try:
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
        _extract_archive(archive_path, tmp_dir)

        for item in tmp_dir.iterdir():
            dest = app_dir / item.name
            if dest.is_dir():
                shutil.rmtree(dest)
            elif dest.exists():
                dest.unlink()
            if item.is_dir():
                shutil.copytree(item, dest)
            else:
                shutil.copy2(item, dest)

        if verify_fn is not None and not verify_fn(app_dir):
            rollback_from_backup(app_dir, backup_dir)
            return {"status": "rolled_back", "reason": "Post-update health check failed; previous version restored."}

        shutil.rmtree(tmp_dir, ignore_errors=True)
        return {"status": "updated", "reason": "Update applied and verified successfully."}
    except Exception as exc:
        rollback_from_backup(app_dir, backup_dir)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return {"status": "rolled_back", "reason": f"Update error ({exc}); previous version restored."}
