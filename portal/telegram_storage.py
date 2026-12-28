"""Dual Telegram Bot API + Offline Local Backup Storage Engine.

Zero external dependencies (uses Python stdlib urllib.request).
100% hidden from customers: the portal backend proxies all uploads and downloads
so customers never see Telegram tokens, channel IDs, or Telegram URLs.

Environment variables (all optional; offline local storage always works):
- TG_PRIMARY_BOT_TOKEN
- TG_PRIMARY_CHAT_ID
- TG_BACKUP_BOT_TOKEN
- TG_BACKUP_CHAT_ID
"""

from __future__ import annotations

import json
import os
import secrets
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from portal.crypto_vault import (
    decrypt_bytes,
    encrypt_bytes,
    encryption_backend_info,
    get_vault_master_key,
)


def _multipart_body(fields: dict[str, str], file_field: str, filename: str, data: bytes) -> tuple[bytes, str]:
    boundary = f"----CDPVault{secrets.token_hex(12)}"
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
            f"{v}\r\n".encode("utf-8")
        )
    safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "")
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_name}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
    )
    parts.append(data)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class TelegramBotBackend:
    """Thin Telegram Bot API client for storing/fetching private vault documents."""

    def __init__(self, bot_token: str, chat_id: str, label: str = "primary") -> None:
        self.bot_token = (bot_token or "").strip()
        self.chat_id = (chat_id or "").strip()
        self.label = label

    @property
    def configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    def _api_url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}/{method}"

    def _file_url(self, file_path: str) -> str:
        return f"https://api.telegram.org/file/bot{self.bot_token}/{file_path}"

    def upload_document(self, filename: str, data: bytes, caption: str = "") -> str | None:
        if not self.configured:
            return None
        fields = {"chat_id": self.chat_id}
        if caption:
            fields["caption"] = caption[:1000]
        body, ctype = _multipart_body(fields, "document", filename, data)
        req = urllib.request.Request(
            self._api_url("sendDocument"),
            data=body,
            headers={"Content-Type": ctype},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if not payload.get("ok"):
                print(f"[tg:{self.label}] upload rejected: {payload}", flush=True)
                return None
            doc = payload.get("result", {}).get("document", {})
            fid = str(doc.get("file_id") or "") or None
            print(f"[tg:{self.label}] upload OK file_id={fid}", flush=True)
            return fid
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            print(f"[tg:{self.label}] HTTP {exc.code}: {err_body}", flush=True)
            return None
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            print(f"[tg:{self.label}] upload error: {exc}", flush=True)
            return None

    def download_document(self, file_id: str) -> bytes | None:
        if not self.configured or not file_id:
            return None
        req = urllib.request.Request(
            self._api_url("getFile") + f"?file_id={urllib.parse.quote(file_id)}",
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                meta = json.loads(resp.read().decode("utf-8"))
            if not meta.get("ok"):
                return None
            file_path = meta.get("result", {}).get("file_path", "")
            if not file_path:
                return None
            with urllib.request.urlopen(self._file_url(file_path), timeout=45) as fresp:
                return fresp.read()
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            return None


# Import urllib.parse cleanly for download_document
import urllib.parse  # noqa: E402


class HybridVaultStorage:
    """Stores every file in:
    1) Offline Local Vault (optional mirror, always on by default)
    2) Primary Telegram Private Channel
    3) 2nd Backup Telegram Private Channel
    """

    def __init__(self, offline_dir: Path, vault_key: str | None = None) -> None:
        self.offline_dir = Path(offline_dir)
        self.offline_dir.mkdir(parents=True, exist_ok=True)
        self.vault_key = (vault_key or "").strip() or get_vault_master_key(self.offline_dir.parent)
        self.primary = TelegramBotBackend(
            os.environ.get("TG_PRIMARY_BOT_TOKEN", ""),
            os.environ.get("TG_PRIMARY_CHAT_ID", ""),
            label="primary",
        )
        self.backup = TelegramBotBackend(
            os.environ.get("TG_BACKUP_BOT_TOKEN", ""),
            os.environ.get("TG_BACKUP_CHAT_ID", ""),
            label="backup",
        )
        self.save_offline = os.environ.get("PORTAL_OFFLINE_BACKUP", "1").strip() != "0"
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="cdp-tg")

    def status(self) -> dict[str, Any]:
        enc = encryption_backend_info()
        return {
            "offline_backup": self.save_offline,
            "cloud_primary_configured": self.primary.configured,
            "cloud_backup_configured": self.backup.configured,
            "cipher": enc["cipher"],
            "key_bits": enc["key_bits"],
            "vault_format": enc["format"],
        }

    def _upload_dual_parallel(self, doc_uid: str, ext: str, filename: str, customer_id: int, payload: bytes) -> tuple[str, str]:
        caption = f"{doc_uid} | CUST-{int(customer_id)} | {filename}"
        fut1 = (
            self._executor.submit(self.primary.upload_document, f"{doc_uid}{ext}.enc", payload, caption)
            if self.primary.configured
            else None
        )
        fut2 = (
            self._executor.submit(self.backup.upload_document, f"{doc_uid}{ext}.enc", payload, f"[BACKUP] {caption}")
            if self.backup.configured
            else None
        )
        fid1 = (fut1.result() or "") if fut1 is not None else ""
        fid2 = (fut2.result() or "") if fut2 is not None else ""
        return fid1, fid2

    def store(self, *, customer_id: int, doc_uid: str, ext: str, filename: str, data: bytes) -> dict[str, str]:
        """Store encrypted bytes in offline + parallel primary/backup TG."""
        payload = encrypt_bytes(data, self.vault_key)
        result = {"tg_primary_file_id": "", "tg_backup_file_id": "", "stored_name": f"{doc_uid}{ext}"}
        must_save_local = self.save_offline or (not self.primary.configured and not self.backup.configured)
        if must_save_local:
            cust_dir = self.offline_dir / f"cust_{int(customer_id)}"
            cust_dir.mkdir(parents=True, exist_ok=True)
            dest = (cust_dir / result["stored_name"]).resolve()
            if dest.parent != cust_dir.resolve():
                raise ValueError("Unsafe storage path")
            dest.write_bytes(payload)

        fid1, fid2 = self._upload_dual_parallel(doc_uid, ext, filename, customer_id, payload)
        result["tg_primary_file_id"] = fid1
        result["tg_backup_file_id"] = fid2
        return result

    def store_async(
        self,
        *,
        customer_id: int,
        doc_uid: str,
        ext: str,
        filename: str,
        data: bytes,
        on_synced: Callable[[str, str], None] | None = None,
    ) -> dict[str, str]:
        """Encrypt & save locally immediately (<10ms), then upload to both Telegram channels concurrently in background."""
        payload = encrypt_bytes(data, self.vault_key)
        stored_name = f"{doc_uid}{ext}"
        must_save_local = self.save_offline or (not self.primary.configured and not self.backup.configured)
        if must_save_local:
            cust_dir = self.offline_dir / f"cust_{int(customer_id)}"
            cust_dir.mkdir(parents=True, exist_ok=True)
            dest = (cust_dir / stored_name).resolve()
            if dest.parent != cust_dir.resolve():
                raise ValueError("Unsafe storage path")
            dest.write_bytes(payload)

        if self.primary.configured or self.backup.configured:
            def _bg() -> None:
                fid1, fid2 = self._upload_dual_parallel(doc_uid, ext, filename, customer_id, payload)
                if (fid1 or fid2) and on_synced is not None:
                    on_synced(fid1, fid2)

            self._executor.submit(_bg)
        return {"tg_primary_file_id": "", "tg_backup_file_id": "", "stored_name": stored_name}

    def retrieve(
        self,
        *,
        customer_id: int,
        stored_name: str,
        tg_primary_file_id: str = "",
        tg_backup_file_id: str = "",
    ) -> bytes | None:
        """Fetch file bytes with automatic fallback: Offline -> Primary TG -> Backup TG."""
        cust_dir = (self.offline_dir / f"cust_{int(customer_id)}").resolve()
        candidate = (cust_dir / stored_name).resolve()
        if candidate.parent == cust_dir and candidate.is_file():
            return decrypt_bytes(candidate.read_bytes(), self.vault_key)

        if tg_primary_file_id and self.primary.configured:
            raw = self.primary.download_document(tg_primary_file_id)
            if raw is not None:
                return decrypt_bytes(raw, self.vault_key)

        if tg_backup_file_id and self.backup.configured:
            raw = self.backup.download_document(tg_backup_file_id)
            if raw is not None:
                return decrypt_bytes(raw, self.vault_key)

        return None

    def backup_database_file(self, db_path: Path) -> dict[str, str]:
        """Encrypt and upload a snapshot of portal.db to Primary & Backup Telegram channels."""
        if not db_path.is_file():
            return {"primary_file_id": "", "backup_file_id": ""}
        payload = encrypt_bytes(db_path.read_bytes(), self.vault_key)
        out = {"primary_file_id": "", "backup_file_id": ""}
        if self.primary.configured:
            fid = self.primary.upload_document("portal_db_backup.enc", payload, caption="CDP_DB_BACKUP")
            if fid:
                out["primary_file_id"] = fid
        if self.backup.configured:
            bfid = self.backup.upload_document("portal_db_backup.enc", payload, caption="[BACKUP] CDP_DB_BACKUP")
            if bfid:
                out["backup_file_id"] = bfid
        return out
