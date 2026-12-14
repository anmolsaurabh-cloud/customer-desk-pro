"""Cross-Device Sync Engine (Linux <-> Windows <-> Android) via Shared Folder (Syncthing) or Direct LAN Wi-Fi."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import shutil
import threading
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

try:
    from doc_engine import sanitize_filename
    from qr_wifi_engine import get_lan_ip
except ImportError:
    from app.doc_engine import sanitize_filename  # type: ignore[no-redef]
    from app.qr_wifi_engine import get_lan_ip  # type: ignore[no-redef]


def get_or_create_device_id(db) -> str:
    dev = db.get_setting("sync_device_id", "")
    if not dev:
        dev = f"dev_{uuid.uuid4().hex[:10]}"
        db.set_setting("sync_device_id", dev)
    return dev


def _safe_rel_path(rel: str) -> Path:
    clean = rel.replace("\\", "/").strip("/")
    p = Path(clean)
    if not clean or p.is_absolute() or ".." in p.parts:
        raise ValueError(f"Unsafe relative sync path: {rel!r}")
    return p


def _rel_vault_path(customer_code: str, doc_uid: str, version_num: int, original_name: str) -> str:
    """Compute a collision-free cross-device relative vault path: `CUST-XXXX/<doc_uid>/v1_name.ext`."""
    safe_orig = sanitize_filename(original_name or f"v{version_num}.bin")
    return f"{sanitize_filename(customer_code)}/{sanitize_filename(doc_uid)}/v{version_num}_{safe_orig}"


def _build_rel_to_local_map(db) -> dict[str, Path]:
    mapping: dict[str, Path] = {}
    with db._connect() as conn:
        rows = conn.execute(
            """
            SELECT c.customer_code, d.sync_uid, v.version_num, v.original_name, v.file_path
            FROM document_versions v
            JOIN documents d ON d.id = v.document_id
            JOIN customers c ON c.id = d.customer_id
            """
        ).fetchall()
    for r in rows:
        rel = _rel_vault_path(r["customer_code"], r["sync_uid"], int(r["version_num"]), r["original_name"])
        p = Path(r["file_path"]) if r["file_path"] else None
        if p and p.is_file():
            mapping[rel] = p
    return mapping


def export_sync_snapshot(db) -> dict[str, Any]:
    """Export all customers, documents, versions, tasks, payments, family links & history into a portable JSON dict."""
    device_id = get_or_create_device_id(db)
    with db._connect() as conn:
        cust_rows = [dict(r) for r in conn.execute("SELECT * FROM customers ORDER BY id ASC").fetchall()]
        cust_by_id = {int(c["id"]): c for c in cust_rows}

        doc_rows = [dict(r) for r in conn.execute("SELECT * FROM documents ORDER BY id ASC").fetchall()]
        doc_by_id = {int(d["id"]): d for d in doc_rows}
        ver_rows = [dict(r) for r in conn.execute("SELECT * FROM document_versions ORDER BY document_id ASC, version_num ASC").fetchall()]

        task_rows = [dict(r) for r in conn.execute("SELECT * FROM tasks ORDER BY id ASC").fetchall()]
        task_by_id = {int(t["id"]): t for t in task_rows}

        pay_rows = [dict(r) for r in conn.execute("SELECT * FROM payments ORDER BY id ASC").fetchall()]
        link_rows = [dict(r) for r in conn.execute("SELECT * FROM customer_links").fetchall()]
        hist_rows = [dict(r) for r in conn.execute("SELECT * FROM history_logs ORDER BY id ASC").fetchall()]

    vers_by_doc: dict[int, list[dict[str, Any]]] = {}
    for v in ver_rows:
        did = int(v["document_id"])
        d = doc_by_id.get(did)
        if not d:
            continue
        c = cust_by_id.get(int(d["customer_id"]))
        if not c:
            continue
        rel = _rel_vault_path(
            c["customer_code"],
            d["sync_uid"],
            int(v["version_num"]),
            v.get("original_name", ""),
        )
        vers_by_doc.setdefault(did, []).append(
            {
                "version_num": int(v["version_num"]),
                "vault_rel": rel,
                "local_path": v.get("file_path", ""),
                "original_name": v.get("original_name", ""),
                "file_format": v.get("file_format", ""),
                "size_bytes": int(v.get("size_bytes", 0)),
                "width": int(v.get("width", 0)),
                "height": int(v.get("height", 0)),
                "action_note": v.get("action_note", ""),
                "created_at": v.get("created_at", ""),
            }
        )

    docs_out = []
    for d in doc_rows:
        c = cust_by_id.get(int(d["customer_id"]))
        if not c:
            continue
        docs_out.append(
            {
                "sync_uid": d["sync_uid"],
                "customer_code": c["customer_code"],
                "title": d["title"],
                "category": d["category"],
                "current_version": int(d["current_version"]),
                "notes": d.get("notes", ""),
                "deleted_at": d.get("deleted_at", ""),
                "expiry_date": d.get("expiry_date", ""),
                "created_at": d["created_at"],
                "updated_at": d["updated_at"],
                "versions": vers_by_doc.get(int(d["id"]), []),
            }
        )

    tasks_out = []
    for t in task_rows:
        c = cust_by_id.get(int(t["customer_id"]))
        if not c:
            continue
        tasks_out.append(
            {
                "sync_uid": t["sync_uid"],
                "customer_code": c["customer_code"],
                "title": t["title"],
                "category": t["category"],
                "status": t["status"],
                "fee_amount": float(t["fee_amount"]),
                "discount_amount": float(t.get("discount_amount", 0.0)),
                "due_date": t.get("due_date", ""),
                "notes": t.get("notes", ""),
                "portal_name": t.get("portal_name", ""),
                "ref_number": t.get("ref_number", ""),
                "created_at": t["created_at"],
                "updated_at": t["updated_at"],
            }
        )

    pays_out = []
    for p in pay_rows:
        c = cust_by_id.get(int(p["customer_id"]))
        if not c:
            continue
        t = task_by_id.get(int(p["task_id"])) if p.get("task_id") else None
        pays_out.append(
            {
                "sync_uid": p["sync_uid"],
                "customer_code": c["customer_code"],
                "task_sync_uid": t["sync_uid"] if t else "",
                "amount": float(p["amount"]),
                "discount": float(p.get("discount", 0.0)),
                "mode": p["mode"],
                "note": p.get("note", ""),
                "paid_at": p["paid_at"],
            }
        )

    links_out = []
    for lk in link_rows:
        c1 = cust_by_id.get(int(lk["customer_id"]))
        c2 = cust_by_id.get(int(lk["related_customer_id"]))
        if c1 and c2:
            links_out.append(
                {
                    "customer_code": c1["customer_code"],
                    "related_code": c2["customer_code"],
                    "relation": lk["relation"],
                    "created_at": lk["created_at"],
                }
            )

    hist_out = []
    for h in hist_rows:
        c = cust_by_id.get(int(h["customer_id"]))
        if c:
            hist_out.append(
                {
                    "customer_code": c["customer_code"],
                    "event_type": h["event_type"],
                    "summary": h["summary"],
                    "details": h.get("details", ""),
                    "created_at": h["created_at"],
                }
            )

    customers_out = [
        {
            "customer_code": c["customer_code"],
            "name": c["name"],
            "phone": c.get("phone", ""),
            "email": c.get("email", ""),
            "address": c.get("address", ""),
            "notes": c.get("notes", ""),
            "checklist_profile": c.get("checklist_profile", "General"),
            "created_at": c["created_at"],
            "updated_at": c["updated_at"],
        }
        for c in cust_rows
    ]

    return {
        "schema_version": 1,
        "device_id": device_id,
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "customers": customers_out,
        "documents": docs_out,
        "tasks": tasks_out,
        "payments": pays_out,
        "family_links": links_out,
        "history_logs": hist_out,
    }


def merge_sync_snapshot(
    db,
    snapshot: dict[str, Any],
    file_fetcher: Callable[[str, Path], bool] | None = None,
) -> dict[str, int]:
    """Idempotently merge a remote snapshot into `db`, updating older rows and copying missing vault files."""
    stats = {"customers": 0, "documents": 0, "versions": 0, "tasks": 0, "payments": 0, "files": 0}
    with db._connect() as conn:
        # 1. Customers
        code_to_cid: dict[str, int] = {}
        for r in conn.execute("SELECT id, customer_code, updated_at FROM customers").fetchall():
            code_to_cid[str(r["customer_code"]).upper()] = int(r["id"])

        for c in snapshot.get("customers", []):
            code = str(c.get("customer_code", "")).strip()
            if not code:
                continue
            key = code.upper()
            existing = conn.execute("SELECT id, updated_at FROM customers WHERE UPPER(customer_code) = ?", (key,)).fetchone()
            if not existing:
                cur = conn.execute(
                    """
                    INSERT INTO customers (customer_code, name, phone, email, address, notes, photo_path, checklist_profile, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?)
                    """,
                    (
                        code,
                        c.get("name", "Customer"),
                        c.get("phone", ""),
                        c.get("email", ""),
                        c.get("address", ""),
                        c.get("notes", ""),
                        c.get("checklist_profile", "General"),
                        c.get("created_at", ""),
                        c.get("updated_at", ""),
                    ),
                )
                code_to_cid[key] = int(cur.lastrowid)
                stats["customers"] += 1
            else:
                code_to_cid[key] = int(existing["id"])
                if str(c.get("updated_at", "")) > str(existing["updated_at"]):
                    conn.execute(
                        """
                        UPDATE customers
                        SET name = ?, phone = ?, email = ?, address = ?, notes = ?, checklist_profile = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            c.get("name", "Customer"),
                            c.get("phone", ""),
                            c.get("email", ""),
                            c.get("address", ""),
                            c.get("notes", ""),
                            c.get("checklist_profile", "General"),
                            c.get("updated_at", ""),
                            int(existing["id"]),
                        ),
                    )
                    stats["customers"] += 1

        # 2. Documents & Versions
        doc_uid_to_id: dict[str, int] = {}
        for d in snapshot.get("documents", []):
            duid = str(d.get("sync_uid", "")).strip()
            ckey = str(d.get("customer_code", "")).strip().upper()
            cid = code_to_cid.get(ckey)
            if not duid or not cid:
                continue
            existing = conn.execute("SELECT id, updated_at, current_version FROM documents WHERE sync_uid = ?", (duid,)).fetchone()
            if not existing:
                cur = conn.execute(
                    """
                    INSERT INTO documents (customer_id, title, category, current_version, notes, deleted_at, expiry_date, sync_uid, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        d.get("title", "Document"),
                        d.get("category", "Other"),
                        int(d.get("current_version", 1)),
                        d.get("notes", ""),
                        d.get("deleted_at", ""),
                        d.get("expiry_date", ""),
                        duid,
                        d.get("created_at", ""),
                        d.get("updated_at", ""),
                    ),
                )
                local_did = int(cur.lastrowid)
                stats["documents"] += 1
            else:
                local_did = int(existing["id"])
                if str(d.get("updated_at", "")) > str(existing["updated_at"]):
                    conn.execute(
                        """
                        UPDATE documents
                        SET title = ?, category = ?, current_version = MAX(current_version, ?), notes = ?, deleted_at = ?, expiry_date = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            d.get("title", "Document"),
                            d.get("category", "Other"),
                            int(d.get("current_version", 1)),
                            d.get("notes", ""),
                            d.get("deleted_at", ""),
                            d.get("expiry_date", ""),
                            d.get("updated_at", ""),
                            local_did,
                        ),
                    )
            doc_uid_to_id[duid] = local_did

            for v in d.get("versions", []):
                vnum = int(v.get("version_num", 1))
                rel = str(v.get("vault_rel", ""))
                dest_file = db.vault_dir / sanitize_filename(ckey) / f"doc_{local_did}" / f"v{vnum}_{sanitize_filename(v.get('original_name', 'doc'))}"
                dest_file.parent.mkdir(parents=True, exist_ok=True)
                if not dest_file.is_file() and file_fetcher and rel:
                    if file_fetcher(rel, dest_file):
                        stats["files"] += 1

                v_exists = conn.execute(
                    "SELECT id, file_path FROM document_versions WHERE document_id = ? AND version_num = ?",
                    (local_did, vnum),
                ).fetchone()
                if not v_exists:
                    conn.execute(
                        """
                        INSERT INTO document_versions (document_id, version_num, file_path, original_name, file_format, size_bytes, width, height, action_note, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            local_did,
                            vnum,
                            str(dest_file),
                            v.get("original_name", dest_file.name),
                            v.get("file_format", ""),
                            int(v.get("size_bytes", 0)),
                            int(v.get("width", 0)),
                            int(v.get("height", 0)),
                            v.get("action_note", ""),
                            v.get("created_at", ""),
                        ),
                    )
                    stats["versions"] += 1
                elif dest_file.is_file() and (not v_exists["file_path"] or not os.path.isfile(v_exists["file_path"])):
                    conn.execute(
                        "UPDATE document_versions SET file_path = ? WHERE id = ?",
                        (str(dest_file), int(v_exists["id"])),
                    )

        # 3. Tasks
        task_uid_to_id: dict[str, int] = {}
        for r in conn.execute("SELECT id, sync_uid FROM tasks WHERE sync_uid != ''").fetchall():
            task_uid_to_id[str(r["sync_uid"])] = int(r["id"])

        for t in snapshot.get("tasks", []):
            tuid = str(t.get("sync_uid", "")).strip()
            cid = code_to_cid.get(str(t.get("customer_code", "")).strip().upper())
            if not tuid or not cid:
                continue
            existing = conn.execute("SELECT id, updated_at FROM tasks WHERE sync_uid = ?", (tuid,)).fetchone()
            if not existing:
                cur = conn.execute(
                    """
                    INSERT INTO tasks (customer_id, title, category, status, fee_amount, discount_amount, due_date, notes, portal_name, ref_number, sync_uid, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        t.get("title", "Task"),
                        t.get("category", "General"),
                        t.get("status", "Pending"),
                        float(t.get("fee_amount", 0.0)),
                        float(t.get("discount_amount", 0.0)),
                        t.get("due_date", ""),
                        t.get("notes", ""),
                        t.get("portal_name", ""),
                        t.get("ref_number", ""),
                        tuid,
                        t.get("created_at", ""),
                        t.get("updated_at", ""),
                    ),
                )
                task_uid_to_id[tuid] = int(cur.lastrowid)
                stats["tasks"] += 1
            elif str(t.get("updated_at", "")) > str(existing["updated_at"]):
                conn.execute(
                    """
                    UPDATE tasks
                    SET title = ?, category = ?, status = ?, fee_amount = ?, discount_amount = ?, due_date = ?, notes = ?, portal_name = ?, ref_number = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        t.get("title", "Task"),
                        t.get("category", "General"),
                        t.get("status", "Pending"),
                        float(t.get("fee_amount", 0.0)),
                        float(t.get("discount_amount", 0.0)),
                        t.get("due_date", ""),
                        t.get("notes", ""),
                        t.get("portal_name", ""),
                        t.get("ref_number", ""),
                        t.get("updated_at", ""),
                        int(existing["id"]),
                    ),
                )
                stats["tasks"] += 1

        # 4. Payments
        for p in snapshot.get("payments", []):
            puid = str(p.get("sync_uid", "")).strip()
            cid = code_to_cid.get(str(p.get("customer_code", "")).strip().upper())
            if not puid or not cid:
                continue
            if conn.execute("SELECT 1 FROM payments WHERE sync_uid = ?", (puid,)).fetchone():
                continue
            tid = task_uid_to_id.get(str(p.get("task_sync_uid", "")))
            conn.execute(
                """
                INSERT INTO payments (customer_id, task_id, amount, discount, mode, note, sync_uid, paid_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid,
                    tid,
                    float(p.get("amount", 0.0)),
                    float(p.get("discount", 0.0)),
                    p.get("mode", "Cash"),
                    p.get("note", ""),
                    puid,
                    p.get("paid_at", ""),
                ),
            )
            stats["payments"] += 1

        # 5. Family links & history logs (deduplicated)
        for lk in snapshot.get("family_links", []):
            c1 = code_to_cid.get(str(lk.get("customer_code", "")).strip().upper())
            c2 = code_to_cid.get(str(lk.get("related_code", "")).strip().upper())
            if c1 and c2 and c1 != c2:
                conn.execute(
                    "INSERT OR IGNORE INTO customer_links (customer_id, related_customer_id, relation, created_at) VALUES (?, ?, ?, ?)",
                    (c1, c2, lk.get("relation", "Family"), lk.get("created_at", "")),
                )

        for h in snapshot.get("history_logs", []):
            cid = code_to_cid.get(str(h.get("customer_code", "")).strip().upper())
            if not cid:
                continue
            exists = conn.execute(
                "SELECT 1 FROM history_logs WHERE customer_id = ? AND created_at = ? AND summary = ?",
                (cid, h.get("created_at", ""), h.get("summary", "")),
            ).fetchone()
            if not exists:
                conn.execute(
                    "INSERT INTO history_logs (customer_id, event_type, summary, details, created_at) VALUES (?, ?, ?, ?, ?)",
                    (cid, h.get("event_type", "sync"), h.get("summary", ""), h.get("details", ""), h.get("created_at", "")),
                )

    return stats


def sync_with_folder(db, sync_dir: str | Path) -> dict[str, int]:
    """Two-way conflict-free sync with a Syncthing/OneDrive/Google-Drive folder (`records/*.json` + `vault/`)."""
    base = Path(sync_dir)
    rec_dir = base / "records"
    vault_shared = base / "vault"
    rec_dir.mkdir(parents=True, exist_ok=True)
    vault_shared.mkdir(parents=True, exist_ok=True)

    device_id = get_or_create_device_id(db)
    total = {"customers": 0, "documents": 0, "versions": 0, "tasks": 0, "payments": 0, "files": 0}

    def _copy_from_shared(rel: str, dest: Path) -> bool:
        src = vault_shared / _safe_rel_path(rel)
        if src.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            return True
        return False

    # 1. Pull & merge all other devices' JSON snapshots
    for jfile in sorted(rec_dir.glob("*.json")):
        if jfile.stem == device_id:
            continue
        try:
            snap = json.loads(jfile.read_text(encoding="utf-8"))
        except Exception:
            continue
        m = merge_sync_snapshot(db, snap, file_fetcher=_copy_from_shared)
        for k, v in m.items():
            total[k] = total.get(k, 0) + v

    # 2. Export our snapshot + copy any missing local vault files to shared vault
    mine = export_sync_snapshot(db)
    for d in mine.get("documents", []):
        for v in d.get("versions", []):
            lpath = Path(v.get("local_path", ""))
            rel = v.get("vault_rel", "")
            if lpath.is_file() and rel:
                target = vault_shared / _safe_rel_path(rel)
                if not target.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(lpath, target)
                    total["files"] += 1

    tmp_out = rec_dir / f".{device_id}.json.tmp"
    final_out = rec_dir / f"{device_id}.json"
    tmp_out.write_text(json.dumps(mine, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp_out.replace(final_out)
    return total


def sync_with_remote_server(db, server_url: str) -> dict[str, int]:
    """Client sync: pull snapshot + missing files from a running LanSyncServer, then push local snapshot & files."""
    parsed = urllib.parse.urlparse(server_url.strip())
    qs = urllib.parse.parse_qs(parsed.query)
    token = qs.get("t", [""])[0]
    base_url = f"{parsed.scheme}://{parsed.netloc}"

    # 1. Pull remote snapshot
    with urllib.request.urlopen(f"{base_url}/api/sync/snapshot?t={urllib.parse.quote(token)}", timeout=10) as resp:
        remote_snap = json.loads(resp.read().decode("utf-8"))

    def _fetch_remote_file(rel: str, dest: Path) -> bool:
        url = f"{base_url}/api/sync/file?t={urllib.parse.quote(token)}&rel={urllib.parse.quote(rel)}"
        try:
            with urllib.request.urlopen(url, timeout=15) as fresp:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(fresp.read())
                return True
        except Exception:
            return False

    stats = merge_sync_snapshot(db, remote_snap, file_fetcher=_fetch_remote_file)

    # 2. Push local snapshot & files back to remote server
    local_snap = export_sync_snapshot(db)
    for d in local_snap.get("documents", []):
        for v in d.get("versions", []):
            lpath = Path(v.get("local_path", ""))
            rel = v.get("vault_rel", "")
            if lpath.is_file() and rel:
                up_url = f"{base_url}/api/sync/upload_file?t={urllib.parse.quote(token)}&rel={urllib.parse.quote(rel)}"
                req = urllib.request.Request(up_url, data=lpath.read_bytes(), method="POST")
                try:
                    urllib.request.urlopen(req, timeout=15).close()
                except Exception:
                    pass

    push_req = urllib.request.Request(
        f"{base_url}/api/sync/push?t={urllib.parse.quote(token)}",
        data=json.dumps(local_snap, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(push_req, timeout=15) as presp:
        _ = presp.read()
    return stats


class LanSyncServer:
    """LAN HTTP server allowing Android APK or another PC to two-way sync DB + Vault files over Wi-Fi."""

    def __init__(self, db, on_sync_event: Callable[[str], None] | None = None, host: str | None = None, port: int = 0) -> None:
        self.db = db
        self.on_sync_event = on_sync_event
        self.token = secrets.token_urlsafe(12)
        self.host = host or get_lan_ip()
        self._lock = threading.Lock()
        parent = self

        class _SyncHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                return

            def _auth(self) -> tuple[str, urllib.parse.ParseResult, bool]:
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                tok = qs.get("t", [""])[0]
                return parsed.path, parsed, bool(tok) and hmac.compare_digest(tok, parent.token)

            def _send(self, code: int, ctype: str, data: bytes) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                path, parsed, ok = self._auth()
                if not ok:
                    self._send(403, "application/json", b'{"error":"Forbidden"}')
                    return
                if path == "/":
                    self._send(200, "application/json", b'{"status":"CustomerDeskPro LAN Sync Ready"}')
                    return
                if path == "/api/sync/snapshot":
                    with parent._lock:
                        snap = export_sync_snapshot(parent.db)
                    if parent.on_sync_event:
                        parent.on_sync_event("Sent snapshot to peer device")
                    self._send(200, "application/json; charset=utf-8", json.dumps(snap, ensure_ascii=False).encode("utf-8"))
                    return
                if path == "/api/sync/file":
                    qs = urllib.parse.parse_qs(parsed.query)
                    rel = qs.get("rel", [""])[0]
                    try:
                        clean_rel = _safe_rel_path(rel).as_posix()
                    except ValueError:
                        self._send(400, "text/plain", b"Bad path")
                        return
                    rel_map = _build_rel_to_local_map(parent.db)
                    fpath = rel_map.get(clean_rel) or (parent.db.vault_dir / _safe_rel_path(clean_rel))
                    if not fpath.is_file():
                        self._send(404, "text/plain", b"Not found")
                        return
                    self._send(200, "application/octet-stream", fpath.read_bytes())
                    return
                self._send(404, "text/plain", b"Not found")

            def do_POST(self) -> None:
                path, parsed, ok = self._auth()
                if not ok:
                    self._send(403, "application/json", b'{"error":"Forbidden"}')
                    return
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length <= 0 or length > 150 * 1024 * 1024:
                    self._send(413, "application/json", b'{"error":"Invalid payload size"}')
                    return
                raw = self.rfile.read(length)
                if path == "/api/sync/upload_file":
                    qs = urllib.parse.parse_qs(parsed.query)
                    rel = qs.get("rel", [""])[0]
                    try:
                        clean_rel = _safe_rel_path(rel)
                        dest = parent.db.vault_dir / "_incoming_sync" / clean_rel
                    except ValueError:
                        self._send(400, "text/plain", b"Bad path")
                        return
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if not dest.is_file():
                        dest.write_bytes(raw)
                    self._send(200, "application/json", b'{"ok":true}')
                    return
                if path == "/api/sync/push":
                    snap = json.loads(raw.decode("utf-8"))
                    def _from_incoming(rel: str, dest: Path) -> bool:
                        src = parent.db.vault_dir / "_incoming_sync" / _safe_rel_path(rel)
                        if src.is_file():
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(src, dest)
                            return True
                        return False
                    with parent._lock:
                        stats = merge_sync_snapshot(parent.db, snap, file_fetcher=_from_incoming)
                    if parent.on_sync_event:
                        parent.on_sync_event(f"Merged peer sync: {stats}")
                    self._send(200, "application/json", json.dumps({"ok": True, "stats": stats}).encode("utf-8"))
                    return
                self._send(404, "text/plain", b"Not found")

        self._server = ThreadingHTTPServer(("0.0.0.0", port), _SyncHandler)
        self.port = int(self._server.server_address[1])
        self._running = True
        self._thread = threading.Thread(target=self._server.serve_forever, name="cdesk-lan-sync", daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/?t={self.token}"

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        try:
            self._server.shutdown()
        finally:
            self._server.server_close()
            self._thread.join(timeout=2.0)
