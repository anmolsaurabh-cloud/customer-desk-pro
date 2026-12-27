"""Legacy Local Customer Migrator & Cloud Sync for Customer Desk Pro.

Scans old local desktop SQLite databases (`customer_desk.db` / old `portal.db`)
on Linux & Windows without modifying them, lists every old customer alongside
their local document/task/payment counts, lets the Admin assign a Cloud User ID
& Password, and encrypts/uploads the customer, photo, documents, tasks, payments,
and DB backup directly to the live Cloud Portal + Dual Telegram storage.
"""

from __future__ import annotations

import base64
import io
import json
import os
import sqlite3
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

_REGISTRY_LOCK = threading.Lock()


def default_data_dir() -> Path:
    env_dir = os.environ.get("CUSTOMER_DESK_DATA")
    if env_dir:
        return Path(env_dir)
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app) / "CustomerDesk"
    return Path.home() / ".local" / "share" / "customer-desk"


def find_default_legacy_db() -> Path | None:
    """Locate the primary existing legacy SQLite database if present."""
    candidates: list[Path] = [
        default_data_dir() / "customer_desk.db",
        Path.home() / ".local" / "share" / "customer-desk" / "customer_desk.db",
        Path.home() / "AppData" / "Local" / "CustomerDesk" / "customer_desk.db",
        Path(__file__).resolve().parent.parent / "portal" / "data" / "portal.db",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return candidates[0]


def _registry_path() -> Path:
    base = default_data_dir()
    base.mkdir(parents=True, exist_ok=True)
    return base / "migrated_to_cloud.json"


def load_migrated_registry() -> dict[str, dict[str, Any]]:
    with _REGISTRY_LOCK:
        rp = _registry_path()
        if not rp.is_file():
            return {}
        try:
            data = json.loads(rp.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def save_migrated_record(source_key: str, info: dict[str, Any]) -> None:
    with _REGISTRY_LOCK:
        rp = _registry_path()
        reg: dict[str, dict[str, Any]] = {}
        if rp.is_file():
            try:
                loaded = json.loads(rp.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    reg = loaded
            except Exception:
                reg = {}
        reg[source_key] = info
        rp.write_text(json.dumps(reg, indent=2, ensure_ascii=False), encoding="utf-8")


def _resolve_legacy_file(raw_path: str, db_path: Path, customer_code: str, doc_id: Any) -> Path | None:
    if not raw_path:
        return None
    cand = Path(raw_path)
    if cand.is_file():
        return cand
    # Fallback relative to db_path.parent / vault
    vault_rel = db_path.parent / "vault" / customer_code / f"doc_{doc_id}" / cand.name
    if vault_rel.is_file():
        return vault_rel
    vault_flat = db_path.parent / "vault" / cand.name
    if vault_flat.is_file():
        return vault_flat
    return None


def scan_legacy_customers(db_path: Path | str) -> list[dict[str, Any]]:
    """Read old customers + documents/tasks/payments from `customer_desk.db` or old `portal.db`."""
    p = Path(db_path)
    if not p.is_file():
        return []
    conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "customers" not in tables:
            return []
        cols = {r[1] for r in conn.execute("PRAGMA table_info(customers)").fetchall()}
        is_desktop_schema = "customer_code" in cols
        rows = conn.execute("SELECT * FROM customers ORDER BY id ASC").fetchall()
        out: list[dict[str, Any]] = []

        for r in rows:
            rd = dict(r)
            cid = int(rd["id"])
            if is_desktop_schema:
                old_uid = str(rd.get("customer_code") or f"CUST-{cid:04d}").strip()
                full_name = str(rd.get("name") or old_uid).strip()
            else:
                old_uid = str(rd.get("user_id") or f"CUST-{cid:04d}").strip()
                full_name = str(rd.get("full_name") or old_uid).strip()

            docs_payload: list[dict[str, Any]] = []
            if "documents" in tables:
                doc_cols = {c[1] for c in conn.execute("PRAGMA table_info(documents)").fetchall()}
                where_del = "AND COALESCE(deleted_at, '') = ''" if "deleted_at" in doc_cols else ""
                d_rows = conn.execute(
                    f"SELECT * FROM documents WHERE customer_id = ? {where_del} ORDER BY id ASC",
                    (cid,),
                ).fetchall()
                for dr in d_rows:
                    dd = dict(dr)
                    if is_desktop_schema and "document_versions" in tables:
                        v_rows = conn.execute(
                            "SELECT * FROM document_versions WHERE document_id = ? ORDER BY version_num DESC LIMIT 1",
                            (int(dd["id"]),),
                        ).fetchall()
                        for vr in v_rows:
                            vd = dict(vr)
                            fpath = _resolve_legacy_file(str(vd.get("file_path") or ""), p, old_uid, dd["id"])
                            docs_payload.append({
                                "title": str(dd.get("title") or vd.get("original_name") or "Document"),
                                "category": str(dd.get("category") or "General"),
                                "sub_category": f"v{vd.get('version_num', 1)}",
                                "expiry_date": str(dd.get("expiry_date") or ""),
                                "filename": str(vd.get("original_name") or (fpath.name if fpath else "doc.jpg")),
                                "file_path": str(fpath) if fpath else "",
                            })
                    elif "stored_name" in doc_cols:
                        cust_vault = p.parent / "vault" / f"cust_{cid}" / str(dd.get("stored_name") or "")
                        docs_payload.append({
                            "title": str(dd.get("title") or dd.get("original_name") or "Document"),
                            "category": str(dd.get("category") or "General"),
                            "sub_category": str(dd.get("sub_category") or ""),
                            "expiry_date": str(dd.get("expiry_date") or ""),
                            "filename": str(dd.get("original_name") or "document.pdf"),
                            "file_path": str(cust_vault) if cust_vault.is_file() else "",
                        })

            tasks_payload: list[dict[str, Any]] = []
            if "tasks" in tables:
                t_rows = conn.execute("SELECT * FROM tasks WHERE customer_id = ? ORDER BY id ASC", (cid,)).fetchall()
                for tr in t_rows:
                    td = dict(tr)
                    tasks_payload.append({
                        "title": str(td.get("title") or "Task"),
                        "due_date": str(td.get("due_date") or ""),
                        "amount": float(td.get("fee_amount") if "fee_amount" in td else td.get("amount") or 0.0),
                        "discount": float(td.get("discount_amount") if "discount_amount" in td else td.get("discount") or 0.0),
                        "gst_pct": float(td.get("gst_pct") or 0.0),
                        "status": str(td.get("status") or "pending"),
                    })

            pays_payload: list[dict[str, Any]] = []
            if "payments" in tables:
                p_rows = conn.execute("SELECT * FROM payments WHERE customer_id = ? ORDER BY id ASC", (cid,)).fetchall()
                for pr in p_rows:
                    pd = dict(pr)
                    amt = float(pd.get("amount") or 0.0)
                    if amt > 0:
                        pays_payload.append({
                            "amount": amt,
                            "paid_date": str(pd.get("paid_at") or pd.get("paid_date") or "")[:10],
                            "note": str(pd.get("note") or pd.get("mode") or "Legacy Payment"),
                        })

            out.append({
                "source_key": f"{p.name}:{cid}:{old_uid.upper()}",
                "legacy_db_id": cid,
                "old_user_id": old_uid,
                "full_name": full_name,
                "phone": str(rd.get("phone") or ""),
                "email": str(rd.get("email") or ""),
                "address": str(rd.get("address") or ""),
                "photo_path": str(rd.get("photo_path") or ""),
                "photo_base64": str(rd.get("photo_base64") or ""),
                "created_at": str(rd.get("created_at") or ""),
                "documents": docs_payload,
                "tasks": tasks_payload,
                "payments": pays_payload,
            })
        return out
    finally:
        conn.close()


def _http_json(base_url: str, token: str, method: str, path: str, body: dict | None = None, timeout: int = 45) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "CustomerDeskPro-Desktop/2.5",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_msg = f"HTTP {exc.code}"
        try:
            err_obj = json.loads(exc.read().decode("utf-8", errors="ignore"))
            if err_obj.get("error"):
                err_msg = str(err_obj["error"])
        except Exception:
            pass
        raise RuntimeError(err_msg) from exc


def _photo_data_url(legacy_cust: dict[str, Any]) -> str:
    b64 = str(legacy_cust.get("photo_base64") or "").strip()
    if b64.startswith("data:image/"):
        return b64
    p_str = str(legacy_cust.get("photo_path") or "").strip()
    if not p_str:
        return ""
    p = Path(p_str)
    if not p.is_file():
        return ""
    try:
        from PIL import Image
        img = Image.open(p).convert("RGB")
        img.thumbnail((420, 420))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return ""


def sync_legacy_customer_to_cloud(
    *,
    base_url: str,
    token: str,
    legacy_cust: dict[str, Any],
    assigned_user_id: str,
    assigned_password: str,
    full_name: str,
    phone: str,
    email: str,
    address: str,
    existing_cloud_customers: list[dict[str, Any]],
    is_owner: bool = False,
    sync_photo: bool = True,
    sync_docs: bool = True,
    sync_ledger: bool = True,
    trigger_backup: bool = True,
    progress_cb: Callable[[str], None] | None = None,
    status_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Create or link the customer on Cloud, assign ID/password, and upload encrypted backup."""

    total_docs = (
        len([d for d in legacy_cust.get("documents", []) if Path(str(d.get("file_path") or "")).is_file()])
        if sync_docs
        else 0
    )

    def emit(stage: str, msg: str, done_docs: int = 0) -> None:
        if progress_cb:
            progress_cb(msg)
        if status_cb:
            status_cb({
                "stage": stage,
                "message": msg,
                "docs_done": done_docs,
                "docs_total": total_docs,
            })

    target_uid = assigned_user_id.strip().upper()
    existing = next((c for c in existing_cloud_customers if str(c.get("user_id", "")).upper() == target_uid), None)

    if existing:
        cloud_cid = int(existing["id"])
        emit("assigning", f"Linking existing cloud ID [{target_uid}]...", 0)
        if is_owner and assigned_password:
            _http_json(
                base_url,
                token,
                "PUT",
                f"/api/admin/customers/{cloud_cid}",
                {
                    "user_id": target_uid,
                    "full_name": full_name.strip(),
                    "phone": phone.strip(),
                    "email": email.strip(),
                    "address": address.strip(),
                    "new_password": assigned_password,
                },
            )
            emit("assigned", f"Assigned [{target_uid}] • Updating photo & files (0/{total_docs})...", 0)
    else:
        emit("assigning", f"Assigning ID [{target_uid}] on Cloud...", 0)
        cres = _http_json(
            base_url,
            token,
            "POST",
            "/api/admin/customers",
            {
                "user_id": target_uid,
                "full_name": full_name.strip() or target_uid,
                "phone": phone.strip(),
                "email": email.strip(),
                "address": address.strip(),
                "password": assigned_password,
            },
        )
        cloud_cid = int(cres["customer"]["id"])
        emit("assigned", f"Assigned [{target_uid}] • Backing up files (0/{total_docs})...", 0)

    if sync_photo:
        data_url = _photo_data_url(legacy_cust)
        if data_url:
            emit("photo", f"Assigned [{target_uid}] • Backing up ID photo (0/{total_docs} docs)...", 0)
            _http_json(base_url, token, "POST", f"/api/admin/customers/{cloud_cid}/photo", {"photo_base64": data_url})

    docs_uploaded = 0
    docs_skipped = 0
    if sync_docs:
        docs = legacy_cust.get("documents", [])
        for doc in docs:
            fp = Path(str(doc.get("file_path") or ""))
            if not fp.is_file():
                docs_skipped += 1
                continue
            emit(
                "uploading",
                f"Backing up file {docs_uploaded + 1}/{total_docs}: {doc.get('title', fp.name)}...",
                docs_uploaded,
            )
            raw = fp.read_bytes()
            _http_json(
                base_url,
                token,
                "POST",
                f"/api/admin/customers/{cloud_cid}/upload",
                {
                    "filename": doc.get("filename") or fp.name,
                    "title": doc.get("title") or fp.name,
                    "category": doc.get("category") or "General",
                    "sub_category": doc.get("sub_category") or "",
                    "expiry_date": doc.get("expiry_date") or "",
                    "content_base64": base64.b64encode(raw).decode("ascii"),
                },
                timeout=60,
            )
            docs_uploaded += 1
            emit("uploading", f"Backed up {docs_uploaded}/{total_docs} files...", docs_uploaded)

    tasks_synced = 0
    pays_synced = 0
    if sync_ledger:
        for t in legacy_cust.get("tasks", []):
            emit("ledger", f"Backed up {docs_uploaded}/{total_docs} files • Syncing task: {t.get('title', 'Task')}...", docs_uploaded)
            tres = _http_json(
                base_url,
                token,
                "POST",
                "/api/admin/tasks",
                {
                    "customer_id": cloud_cid,
                    "title": t.get("title") or "Task",
                    "due_date": t.get("due_date") or "",
                    "amount": float(t.get("amount") or 0),
                    "discount": float(t.get("discount") or 0),
                    "gst_pct": float(t.get("gst_pct") or 0),
                },
            )
            if str(t.get("status", "")).lower() == "completed" and tres.get("task", {}).get("id"):
                _http_json(base_url, token, "POST", f"/api/admin/tasks/{tres['task']['id']}/complete", {})
            tasks_synced += 1

        for p_item in legacy_cust.get("payments", []):
            amt = float(p_item.get("amount") or 0)
            if amt > 0:
                emit("ledger", f"Backed up {docs_uploaded}/{total_docs} files • Syncing payment ₹{amt}...", docs_uploaded)
                _http_json(
                    base_url,
                    token,
                    "POST",
                    "/api/admin/payments",
                    {
                        "customer_id": cloud_cid,
                        "amount": amt,
                        "paid_date": p_item.get("paid_date") or "",
                        "note": p_item.get("note") or "Migrated Payment",
                    },
                )
                pays_synced += 1

    if trigger_backup:
        emit("backup_db", f"Backed up {docs_uploaded}/{total_docs} files • Saving DB snapshot...", docs_uploaded)
        try:
            _http_json(base_url, token, "POST", "/api/admin/backup-db", {}, timeout=60)
        except Exception:
            pass

    rec = {
        "cloud_customer_id": cloud_cid,
        "cloud_user_id": target_uid,
        "full_name": full_name.strip(),
        "docs_uploaded": docs_uploaded,
        "docs_total": total_docs,
        "docs_skipped": docs_skipped,
        "tasks_synced": tasks_synced,
        "pays_synced": pays_synced,
        "synced_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
    }
    save_migrated_record(str(legacy_cust.get("source_key") or target_uid), rec)
    emit("done", f"Assigned & Backed up {docs_uploaded}/{total_docs} files", docs_uploaded)
    return rec
