"""In-App GitHub Releases Auto-Updater with SHA256 Verification, Zip-Slip Guard & Rollback."""

from __future__ import annotations

import hashlib
import json
import shutil
import ssl
import tarfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

CURRENT_VERSION = "4.2.3"
DEFAULT_GITHUB_REPO = "anmolsaurabh-cloud/customer-desk-pro"
_SKIP_UPD_NAMES = frozenset({".update_backup", ".update_tmp", "__pycache__", ".venv", "venv", ".git", "dist", "build", ".pytest_cache"})


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # type: ignore[import-not-found]

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


@dataclass
class ReleaseInfo:
    tag: str
    version: str
    notes: str
    asset_name: str
    asset_url: str
    sha256: str = ""
    size_bytes: int = 0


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
    *,
    raise_on_error: bool = False,
) -> ReleaseInfo | None:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "CustomerDeskPro-Updater/4.2"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15, context=_ssl_context()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        if raise_on_error:
            raise
        return None

    tag = str(data.get("tag_name") or "")
    if not tag or not is_newer_version(tag, current_version):
        return None

    assets = data.get("assets") or []
    matches = [a for a in assets if asset_keyword.lower() in str(a.get("name") or "").lower()]
    if not matches:
        return None
    # Prefer proper Windows Setup installer (.exe) over portable zip when checking Windows updates
    match = next(
        (a for a in matches if "setup" in str(a.get("name") or "").lower() and str(a.get("name") or "").lower().endswith(".exe")),
        matches[0],
    )
    asset_name = str(match.get("name") or "")
    asset_url = str(match.get("browser_download_url") or "")
    expected_sha = ""
    sum_asset = next(
        (
            a
            for a in assets
            if str(a.get("name") or "").lower() in (f"sha256sums-{asset_keyword.lower()}.txt", "sha256sums.txt")
        ),
        None,
    )
    if sum_asset and str(sum_asset.get("browser_download_url") or "").startswith("https://"):
        try:
            sreq = urllib.request.Request(
                str(sum_asset["browser_download_url"]),
                headers={"User-Agent": "CustomerDeskPro-Updater/4.2"},
            )
            with urllib.request.urlopen(sreq, timeout=10, context=_ssl_context()) as sresp:
                for line in sresp.read().decode("utf-8", errors="ignore").splitlines():
                    parts = line.strip().split()
                    if len(parts) >= 2 and parts[-1].lstrip("*").endswith(asset_name) and len(parts[0]) == 64:
                        expected_sha = parts[0].lower()
                        break
        except Exception:
            expected_sha = ""

    return ReleaseInfo(
        tag=tag,
        version=tag.lstrip("vV"),
        notes=clean_release_notes(str(data.get("body") or "")),
        asset_name=asset_name,
        asset_url=asset_url,
        sha256=expected_sha,
        size_bytes=int(match.get("size") or 0),
    )


def clean_release_notes(notes: str) -> str:
    lines = []
    for raw in (notes or "").splitlines():
        s = raw.strip().lstrip("#*-• ").strip()
        if s and not s.startswith("<!--"):
            lines.append(f"• {s}")
        if len(lines) >= 6:
            break
    return "\n".join(lines) if lines else "Performance, security, and UI enhancements."


def download_file_with_progress(
    url: str,
    dest: Path,
    *,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    timeout: float = 45.0,
) -> Path:
    if not str(url or "").strip().lower().startswith("https://"):
        raise ValueError("Blocked non-HTTPS update download URL.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "CustomerDeskPro-Updater/4.2"})
    downloaded = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            if progress_cb:
                progress_cb(0, total)
            with tmp_path.open("wb") as out:
                while True:
                    if cancel_check and cancel_check():
                        raise InterruptedError("Download cancelled.")
                    chunk = resp.read(32768)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb:
                        progress_cb(downloaded, total)
        tmp_path.replace(dest)
        return dest
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _ignore_non_app(_dir: str, names: list[str]) -> list[str]:
    return [n for n in names if n in ("__pycache__", "data", ".venv", ".git") or n.endswith(".pyc")]


def backup_directory(app_dir: Path, backup_dir: Path) -> Path:
    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    for item in app_dir.iterdir():
        if item.name in _SKIP_UPD_NAMES or item.name.endswith(".db"):
            continue
        dest = backup_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dest, ignore=_ignore_non_app, symlinks=True)
        else:
            shutil.copy2(item, dest)
    return backup_dir


def rollback_from_backup(app_dir: Path, backup_dir: Path) -> bool:
    if not backup_dir.is_dir():
        return False
    for item in list(app_dir.iterdir()):
        if item.name in _SKIP_UPD_NAMES or item.name.endswith(".db"):
            continue
        if item.name == "portal" and (item / "data").exists():
            for child in list(item.iterdir()):
                if child.name == "data":
                    continue
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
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
            shutil.copytree(item, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dest)
    return True


def _merge_tree(src: Path, dst: Path) -> None:
    if src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        for child in src.iterdir():
            if child.name in ("__pycache__", "data") and src.name == "portal":
                continue
            _merge_tree(child, dst / child.name)
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _safe_member_path(base_dir: Path, member_name: str) -> Path:
    base_res = base_dir.resolve()
    dest = (base_res / member_name).resolve()
    if dest != base_res and base_res not in dest.parents:
        raise ValueError(f"Blocked unsafe archive path: {member_name}")
    return dest


def _extract_archive(archive: Path, target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive, "r") as zf:
            for info in zf.infolist():
                _safe_member_path(target_dir, info.filename)
            zf.extractall(target_dir)
    elif name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(archive, "r:gz") as tf:
            for m in tf.getmembers():
                if m.issym() or m.islnk():
                    raise ValueError(f"Blocked symlink in update archive: {m.name}")
                _safe_member_path(target_dir, m.name)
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
            if item.name in _SKIP_UPD_NAMES:
                continue
            _merge_tree(item, app_dir / item.name)

        if verify_fn is not None and not verify_fn(app_dir):
            rollback_from_backup(app_dir, backup_dir)
            return {"status": "rolled_back", "reason": "Post-update health check failed; previous version restored."}

        shutil.rmtree(tmp_dir, ignore_errors=True)
        shutil.rmtree(backup_dir, ignore_errors=True)
        return {"status": "updated", "reason": "Update applied and verified successfully."}
    except Exception as exc:
        rollback_from_backup(app_dir, backup_dir)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return {"status": "rolled_back", "reason": f"Update error ({exc}); previous version restored."}
