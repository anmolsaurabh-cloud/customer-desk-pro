"""SQLite storage layer for Customer Desk Pro Cloud Portal."""

from __future__ import annotations

import copy
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from portal.pg_compat import PgConnectionWrapper, has_postgres_url
from portal.security import hash_password, sanitize_filename, verify_password


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class PortalDatabase:
    _READ_TTL_SEC = 20.0

    def __init__(self, db_path: Path, storage_dir: Path) -> None:
        self.db_path = Path(db_path)
        self.storage_dir = Path(storage_dir)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._cache_lock = threading.Lock()
        self._read_cache: dict[str, tuple[float, Any]] = {}
        self._init_schema()

    def _cache_get(self, key: str) -> Any | None:
        now = time.monotonic()
        with self._cache_lock:
            entry = self._read_cache.get(key)
            if not entry:
                return None
            ts, val = entry
            if (now - ts) > self._READ_TTL_SEC:
                self._read_cache.pop(key, None)
                return None
            return copy.deepcopy(val)

    def _cache_set(self, key: str, val: Any) -> Any:
        with self._cache_lock:
            self._read_cache[key] = (time.monotonic(), copy.deepcopy(val))
        return val

    def _cache_invalidate(self, *prefixes: str) -> None:
        with self._cache_lock:
            if not prefixes:
                self._read_cache.clear()
                return
            for k in list(self._read_cache.keys()):
                if any(k.startswith(p) for p in prefixes):
                    self._read_cache.pop(k, None)

    def _connect(self):
        if has_postgres_url():
            return PgConnectionWrapper(os.environ["DATABASE_URL"].strip())
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS customers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    full_name TEXT NOT NULL,
                    phone TEXT DEFAULT '',
                    email TEXT DEFAULT '',
                    address TEXT DEFAULT '',
                    dob TEXT DEFAULT '',
                    blood_group TEXT DEFAULT '',
                    tier TEXT DEFAULT 'VERIFIED MEMBER',
                    password_hash TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    doc_uid TEXT NOT NULL UNIQUE,
                    customer_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'General',
                    original_name TEXT NOT NULL,
                    stored_name TEXT NOT NULL,
                    ext TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    tg_primary_file_id TEXT DEFAULT '',
                    tg_backup_file_id TEXT DEFAULT '',
                    uploaded_by TEXT NOT NULL DEFAULT 'customer',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS admins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    admin_id TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'admin',
                    password_hash TEXT NOT NULL,
                    recovery_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER,
                    user_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    detail TEXT DEFAULT '',
                    ip_addr TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    parent_name TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER,
                    title TEXT NOT NULL,
                    due_date TEXT DEFAULT '',
                    amount REAL NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER,
                    amount REAL NOT NULL,
                    note TEXT DEFAULT '',
                    paid_date TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS portal_settings (
                    k TEXT PRIMARY KEY,
                    v TEXT NOT NULL
                );
                """
            )
            # Safe migrations for existing databases
            for col_sql in (
                "ALTER TABLE customers ADD COLUMN photo_base64 TEXT DEFAULT ''",
                "ALTER TABLE documents ADD COLUMN sub_category TEXT DEFAULT ''",
                "ALTER TABLE documents ADD COLUMN issue_date TEXT DEFAULT ''",
                "ALTER TABLE documents ADD COLUMN expiry_date TEXT DEFAULT ''",
                "ALTER TABLE documents ADD COLUMN version_num INTEGER NOT NULL DEFAULT 1",
                "ALTER TABLE categories ADD COLUMN parent_name TEXT DEFAULT ''",
                "ALTER TABLE tasks ADD COLUMN discount REAL NOT NULL DEFAULT 0",
                "ALTER TABLE tasks ADD COLUMN gst_pct REAL NOT NULL DEFAULT 0",
                "ALTER TABLE tasks ADD COLUMN total_payable REAL NOT NULL DEFAULT 0",
                "ALTER TABLE payments ADD COLUMN receipt_no TEXT DEFAULT ''",
                "ALTER TABLE payments ADD COLUMN mode TEXT DEFAULT 'Cash'",
                "ALTER TABLE customers ADD COLUMN deleted_at TEXT DEFAULT ''",
                "ALTER TABLE admins ADD COLUMN password2_hash TEXT DEFAULT ''",
            ):
                try:
                    conn.execute(col_sql)
                except Exception:
                    pass
            for default_cat in ("ID Proof", "Education", "Finance", "General"):
                conn.execute(
                    "INSERT OR IGNORE INTO categories (name, parent_name, created_at) VALUES (?, '', ?)",
                    (default_cat, utc_now_iso()),
                )
            for idx_sql in (
                "CREATE INDEX IF NOT EXISTS idx_portal_docs_cust ON documents(customer_id, id DESC)",
                "CREATE INDEX IF NOT EXISTS idx_portal_tasks_cust ON tasks(customer_id, id DESC)",
                "CREATE INDEX IF NOT EXISTS idx_portal_pay_cust ON payments(customer_id, id DESC)",
                "CREATE INDEX IF NOT EXISTS idx_portal_audit_cust ON audit_logs(customer_id, id DESC)",
                "CREATE INDEX IF NOT EXISTS idx_portal_cust_active ON customers(is_active, id DESC)",
            ):
                try:
                    conn.execute(idx_sql)
                except Exception:
                    pass

    def get_or_create_setting(self, key: str, generator) -> str:
        """Persist secrets/config in the primary DB (survives Render ephemeral disk wipes)."""
        clean_key = (key or "").strip()
        with self._connect() as conn:
            row = conn.execute("SELECT v FROM portal_settings WHERE k = ?", (clean_key,)).fetchone()
            if row and row["v"]:
                return str(row["v"])
            val = str(generator()).strip()
            conn.execute(
                "INSERT OR IGNORE INTO portal_settings (k, v) VALUES (?, ?)",
                (clean_key, val),
            )
            row2 = conn.execute("SELECT v FROM portal_settings WHERE k = ?", (clean_key,)).fetchone()
            return str(row2["v"]) if row2 and row2["v"] else val

    def create_customer(
        self,
        *,
        user_id: str,
        full_name: str,
        password: str,
        phone: str = "",
        email: str = "",
        address: str = "",
        dob: str = "",
        blood_group: str = "",
        tier: str = "VERIFIED MEMBER",
    ) -> dict[str, Any]:
        uid = user_id.strip().upper()
        if not uid:
            raise ValueError("user_id is required")
        pw_hash = hash_password(password)
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO customers
                (user_id, full_name, phone, email, address, dob, blood_group, tier, password_hash, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (uid, full_name.strip() or uid, phone.strip(), email.strip(), address.strip(), dob.strip(), blood_group.strip(), tier.strip() or "VERIFIED MEMBER", pw_hash, now),
            )
            cid = cur.lastrowid
        self._cache_invalidate("admin_boot", "customers_list")
        return self.get_customer_public(int(cid))  # type: ignore[return-value]

    def authenticate(self, user_id: str, password: str) -> dict[str, Any] | None:
        uid = (user_id or "").strip()
        if not uid or not password:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM customers WHERE LOWER(user_id) = LOWER(?)",
                (uid,),
            ).fetchone()
        if not row or not int(row["is_active"]):
            return None
        if not verify_password(password, row["password_hash"]):
            return None
        return self._public_customer_dict(row)

    def get_customer_public(self, customer_id: int) -> dict[str, Any] | None:
        ckey = f"cust:{int(customer_id)}"
        cached = self._cache_get(ckey)
        if cached is not None:
            return cached
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM customers WHERE id = ?",
                (int(customer_id),),
            ).fetchone()
        out = self._public_customer_dict(row) if row else None
        if out is not None:
            self._cache_set(ckey, out)
        return out

    def get_customer_by_user_id(self, user_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM customers WHERE LOWER(user_id) = LOWER(?)",
                (user_id.strip(),),
            ).fetchone()
        return self._public_customer_dict(row) if row else None

    def list_customers(self) -> list[dict[str, Any]]:
        """Lightweight customer listing (excludes heavy photo_base64 blobs for 10x faster loads)."""
        cached = self._cache_get("customers_list")
        if cached is not None:
            return cached
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.user_id, c.full_name, c.phone, c.email, c.address,
                       c.dob, c.blood_group, c.tier, c.is_active, c.created_at,
                       CASE WHEN COALESCE(c.photo_base64, '') != '' THEN 1 ELSE 0 END AS has_photo,
                       COUNT(d.id) AS doc_count
                FROM customers c
                LEFT JOIN documents d ON d.customer_id = c.id
                WHERE COALESCE(c.is_active, 1) = 1
                GROUP BY c.id
                ORDER BY c.id DESC
                """
            ).fetchall()
        out = []
        for r in rows:
            item = self._public_customer_dict(r)
            item["has_photo"] = bool(r["has_photo"]) if "has_photo" in r.keys() else False
            item["doc_count"] = int(r["doc_count"])
            out.append(item)
        return self._cache_set("customers_list", out)

    def get_admin_bootstrap(self) -> dict[str, Any]:
        """Single-connection bundle for Admin UI (customers + tasks + payments + categories)."""
        cached = self._cache_get("admin_boot")
        if cached is not None:
            return cached
        with self._connect() as conn:
            c_rows = conn.execute(
                """
                SELECT c.id, c.user_id, c.full_name, c.phone, c.email, c.address,
                       c.dob, c.blood_group, c.tier, c.is_active, c.created_at,
                       CASE WHEN COALESCE(c.photo_base64, '') != '' THEN 1 ELSE 0 END AS has_photo,
                       COUNT(d.id) AS doc_count
                FROM customers c
                LEFT JOIN documents d ON d.customer_id = c.id
                WHERE COALESCE(c.is_active, 1) = 1
                GROUP BY c.id
                ORDER BY c.id DESC
                """
            ).fetchall()
            t_rows = conn.execute(
                """
                SELECT t.*, COALESCE(c.full_name, '') AS customer_name, COALESCE(c.user_id, '') AS customer_user_id
                FROM tasks t
                LEFT JOIN customers c ON c.id = t.customer_id
                ORDER BY t.id DESC
                LIMIT 100
                """
            ).fetchall()
            p_rows = conn.execute(
                """
                SELECT p.*, COALESCE(c.full_name, '') AS customer_name, COALESCE(c.user_id, '') AS customer_user_id
                FROM payments p
                LEFT JOIN customers c ON c.id = p.customer_id
                ORDER BY p.id DESC
                LIMIT 100
                """
            ).fetchall()
            cat_rows = conn.execute("SELECT name FROM categories ORDER BY id ASC").fetchall()

        customers = []
        for r in c_rows:
            item = self._public_customer_dict(r)
            item["has_photo"] = bool(r["has_photo"]) if "has_photo" in r.keys() else False
            item["doc_count"] = int(r["doc_count"])
            customers.append(item)
        tasks = [dict(r) for r in t_rows]
        payments = [dict(r) for r in p_rows]
        total_amount = round(sum(float(p["amount"] or 0.0) for p in payments), 2)
        categories = [str(r["name"]) for r in cat_rows]
        return self._cache_set(
            "admin_boot",
            {
                "customers": customers,
                "tasks": tasks,
                "payments": payments,
                "total_amount": total_amount,
                "categories": categories,
            },
        )

    def get_customer_bootstrap(self, customer_id: int) -> dict[str, Any] | None:
        """Single-connection bundle for Customer Vault (profile + docs + audit + ledger + categories)."""
        cid = int(customer_id)
        ckey = f"cust_boot:{cid}"
        cached = self._cache_get(ckey)
        if cached is not None:
            return cached
        with self._connect() as conn:
            c_row = conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone()
            if not c_row:
                return None
            d_rows = conn.execute("SELECT * FROM documents WHERE customer_id = ? ORDER BY id DESC", (cid,)).fetchall()
            a_rows = conn.execute(
                "SELECT action, detail, ip_addr, created_at FROM audit_logs WHERE customer_id = ? ORDER BY id DESC LIMIT 15",
                (cid,),
            ).fetchall()
            t_rows = conn.execute("SELECT * FROM tasks WHERE customer_id = ? ORDER BY id DESC", (cid,)).fetchall()
            p_rows = conn.execute("SELECT * FROM payments WHERE customer_id = ? ORDER BY id DESC", (cid,)).fetchall()
            cat_rows = conn.execute("SELECT name FROM categories ORDER BY id ASC").fetchall()
        cust = self._public_customer_dict(c_row)
        docs = [self._doc_dict(r) for r in d_rows]
        tasks = [dict(r) for r in t_rows]
        pays = [dict(r) for r in p_rows]
        billed = sum(float(t.get("total_payable") or t.get("amount") or 0.0) for t in tasks)
        discount = sum(float(t.get("discount") or 0.0) for t in tasks)
        paid = sum(float(p.get("amount") or 0.0) for p in pays)
        pending = sum(1 for t in tasks if t.get("status") != "completed")
        ledger = {
            "tasks": tasks,
            "payments": pays,
            "total_billed": round(billed, 2),
            "total_discount": round(discount, 2),
            "total_paid": round(paid, 2),
            "total_due": round(max(0.0, billed - paid), 2),
            "pending_tasks": pending,
        }
        res = {
            "customer": cust,
            "documents": docs,
            "doc_count": len(docs),
            "total_bytes": sum(int(d.get("size_bytes") or 0) for d in docs),
            "recent_activity": [dict(r) for r in a_rows],
            "ledger": ledger,
            "categories": [str(r["name"]) for r in cat_rows],
        }
        return self._cache_set(ckey, res)

    def soft_delete_customer(self, customer_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE customers SET is_active = 0, deleted_at = ? WHERE id = ?",
                (utc_now_iso(), int(customer_id)),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust:{int(customer_id)}", f"cust_boot:{int(customer_id)}")
        return cur.rowcount > 0

    def restore_customer(self, customer_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE customers SET is_active = 1, deleted_at = '' WHERE id = ?",
                (int(customer_id),),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust:{int(customer_id)}", f"cust_boot:{int(customer_id)}")
        return cur.rowcount > 0

    def list_deleted_customers(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM customers WHERE is_active = 0 AND deleted_at != '' ORDER BY deleted_at DESC"
            ).fetchall()
        out = []
        for r in rows:
            d = self._public_customer_dict(r)
            d["deleted_at"] = r["deleted_at"]
            out.append(d)
        return out

    def update_password(self, customer_id: int, new_password: str) -> None:
        pw_hash = hash_password(new_password)
        with self._connect() as conn:
            conn.execute(
                "UPDATE customers SET password_hash = ? WHERE id = ?",
                (pw_hash, int(customer_id)),
            )

    def add_document(
        self,
        *,
        customer_id: int,
        title: str,
        category: str,
        original_name: str,
        ext: str,
        data: bytes,
        uploaded_by: str = "customer",
        sub_category: str = "",
        issue_date: str = "",
        expiry_date: str = "",
    ) -> dict[str, Any]:
        doc_uid = f"DOC-{secrets.token_hex(6).upper()}"
        safe_orig = sanitize_filename(original_name)
        stored_name = f"{doc_uid}{ext}"
        cust_dir = self.storage_dir / f"cust_{int(customer_id)}"
        cust_dir.mkdir(parents=True, exist_ok=True)
        dest = (cust_dir / stored_name).resolve()
        if dest.parent != cust_dir.resolve():
            raise ValueError("Unsafe storage path")
        dest.write_bytes(data)

        now = utc_now_iso()
        clean_title = (title or safe_orig).strip()[:120]
        clean_cat = (category or "General").strip()[:40]
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO documents
                (doc_uid, customer_id, title, category, sub_category, issue_date, expiry_date, original_name, stored_name, ext, size_bytes, uploaded_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_uid,
                    int(customer_id),
                    clean_title,
                    clean_cat,
                    (sub_category or "").strip()[:40],
                    (issue_date or "").strip()[:20],
                    (expiry_date or "").strip()[:20],
                    safe_orig,
                    stored_name,
                    ext,
                    len(data),
                    uploaded_by,
                    now,
                ),
            )
            doc_id = cur.lastrowid
        self._cache_invalidate("admin_boot", "customers_list", f"cust_boot:{int(customer_id)}", f"docs:{int(customer_id)}")
        return self.get_document_for_customer(int(customer_id), doc_uid)  # type: ignore[return-value]

    def list_documents_for_customer(self, customer_id: int) -> list[dict[str, Any]]:
        ckey = f"docs:{int(customer_id)}"
        cached = self._cache_get(ckey)
        if cached is not None:
            return cached
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM documents
                WHERE customer_id = ?
                ORDER BY id DESC
                """,
                (int(customer_id),),
            ).fetchall()
        return self._cache_set(ckey, [self._doc_dict(r) for r in rows])

    def get_document_for_customer(self, customer_id: int, doc_uid: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM documents
                WHERE customer_id = ? AND doc_uid = ?
                """,
                (int(customer_id), doc_uid.strip().upper()),
            ).fetchone()
        return self._doc_dict(row) if row else None

    def get_document_path(self, customer_id: int, doc_row: dict[str, Any]) -> Path | None:
        cust_dir = (self.storage_dir / f"cust_{int(customer_id)}").resolve()
        candidate = (cust_dir / doc_row["stored_name"]).resolve()
        if candidate.parent != cust_dir or not candidate.is_file():
            return None
        return candidate

    def delete_document_for_customer(self, customer_id: int, doc_uid: str) -> bool:
        doc = self.get_document_for_customer(customer_id, doc_uid)
        if not doc:
            return False
        path = self.get_document_path(customer_id, doc)
        if path:
            try:
                path.unlink()
            except OSError:
                pass
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM documents WHERE customer_id = ? AND doc_uid = ?",
                (int(customer_id), doc_uid.strip().upper()),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust_boot:{int(customer_id)}", f"docs:{int(customer_id)}")
        return cur.rowcount > 0

    def log_audit(
        self,
        *,
        customer_id: int | None,
        user_id: str,
        action: str,
        detail: str = "",
        ip_addr: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (customer_id, user_id, action, detail, ip_addr, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (customer_id, user_id[:64], action[:48], detail[:240], ip_addr[:64], utc_now_iso()),
            )
        if customer_id is not None:
            self._cache_invalidate(f"cust_boot:{int(customer_id)}")

    def list_audit_for_customer(self, customer_id: int, limit: int = 25) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT action, detail, ip_addr, created_at
                FROM audit_logs
                WHERE customer_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (int(customer_id), int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    def ensure_demo_customer(self) -> dict[str, Any] | None:
        """Seed a demo account on first boot so the portal can be previewed immediately."""
        existing = self.get_customer_by_user_id("CUST-1001")
        if existing:
            return existing
        return self.create_customer(
            user_id="CUST-1001",
            full_name="Aarav Sharma",
            password="demo1234",
            phone="+91 98765 43210",
            email="aarav.sharma@example.com",
            address="Sector 14, Jaipur, Rajasthan",
            dob="1996-08-15",
            blood_group="O+",
            tier="PLATINUM MEMBER",
        )

    # ── Dual Admin Accounts + Recovery Code ──────────────────────────────────

    def create_or_ensure_admin(
        self,
        *,
        admin_id: str,
        display_name: str,
        password: str,
        recovery_code: str,
        role: str = "admin",
        password2: str = "",
    ) -> dict[str, Any]:
        aid = admin_id.strip().upper()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM admins WHERE role = ? OR LOWER(admin_id) = LOWER(?)",
                (role, aid),
            ).fetchone()
            if existing:
                if role == "backup_admin" and password2 and not (existing["password2_hash"] if "password2_hash" in existing.keys() else ""):
                    conn.execute(
                        "UPDATE admins SET password2_hash = ? WHERE id = ?",
                        (hash_password(password2), int(existing["id"])),
                    )
                return self._admin_public_dict(existing)
            pw_hash = hash_password(password)
            rec_hash = hash_password(recovery_code.strip().upper())
            pw2_hash = hash_password(password2) if password2 else ""
            conn.execute(
                """
                INSERT INTO admins (admin_id, display_name, role, password_hash, password2_hash, recovery_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, display_name.strip() or aid, role, pw_hash, pw2_hash, rec_hash, utc_now_iso()),
            )
            created = conn.execute("SELECT * FROM admins WHERE role = ? OR LOWER(admin_id) = LOWER(?)", (role, aid)).fetchone()
        return self._admin_public_dict(created) if created else {"admin_id": aid, "display_name": display_name.strip() or aid, "role": role, "is_owner": role == "backup_admin"}

    def ensure_default_admins(self) -> list[dict[str, Any]]:
        """Ensure 2 separate Admin IDs exist (Support Admin-1 + Owner Admin-2) with recovery codes."""
        seeded = [
            ("ADMIN-1", "Primary Admin", "admin1234", "REC-ALPHA-2026", "owner", ""),
            ("ADMIN-2", "Backup Admin", "admin2345", "REC-BETA-2026", "backup_admin", "master2026"),
        ]
        out: list[dict[str, Any]] = []
        for aid, name, pw, rec, role, pw2 in seeded:
            info = self.create_or_ensure_admin(admin_id=aid, display_name=name, password=pw, recovery_code=rec, role=role, password2=pw2)
            out.append({"admin_id": info["admin_id"], "role": info["role"]})
        return out

    def get_admin_public(self, admin_pk: int) -> dict[str, Any] | None:
        ckey = f"adm:{int(admin_pk)}"
        cached = self._cache_get(ckey)
        if cached is not None:
            return cached
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM admins WHERE id = ?", (int(admin_pk),)).fetchone()
        out = self._admin_public_dict(row) if row else None
        if out is not None:
            self._cache_set(ckey, out)
        return out

    def authenticate_admin(self, admin_id: str, password: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM admins WHERE LOWER(admin_id) = LOWER(?)",
                ((admin_id or "").strip(),),
            ).fetchone()
        if not row:
            return None
        if not verify_password(password or "", row["password_hash"]):
            return None
        return self._admin_public_dict(row)

    def verify_admin_password2(self, admin_pk: int, password2: str) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM admins WHERE id = ?", (int(admin_pk),)).fetchone()
        if not row:
            return False
        pw2_hash = row["password2_hash"] if "password2_hash" in row.keys() and row["password2_hash"] else ""
        if not pw2_hash:
            return False
        return verify_password(password2 or "", str(pw2_hash))

    def update_admin_credentials(
        self,
        target_admin_id: str,
        *,
        new_admin_id: str | None = None,
        new_password: str | None = None,
        new_password2: str | None = None,
    ) -> dict[str, Any] | None:
        target = (target_admin_id or "").strip()
        target_role = "backup_admin" if target.upper() == "ADMIN-2" else ("owner" if target.upper() == "ADMIN-1" else "")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM admins WHERE LOWER(admin_id) = LOWER(?) OR (? != '' AND role = ?)",
                (target, target_role, target_role),
            ).fetchone()
            if not row:
                return None
            aid = (new_admin_id.strip().upper() if new_admin_id and new_admin_id.strip() else row["admin_id"])
            conn.execute("UPDATE admins SET admin_id = ? WHERE id = ?", (aid, int(row["id"])))
            if new_password:
                conn.execute("UPDATE admins SET password_hash = ? WHERE id = ?", (hash_password(new_password), int(row["id"])))
            if new_password2:
                conn.execute("UPDATE admins SET password2_hash = ? WHERE id = ?", (hash_password(new_password2), int(row["id"])))
            updated = conn.execute("SELECT * FROM admins WHERE id = ?", (int(row["id"]),)).fetchone()
        self._cache_invalidate("adm:")
        return self._admin_public_dict(updated) if updated else None

    def recover_admin_password(self, admin_id: str, recovery_code: str, new_password: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM admins WHERE LOWER(admin_id) = LOWER(?)",
                ((admin_id or "").strip(),),
            ).fetchone()
            if not row:
                return False
            if not verify_password((recovery_code or "").strip().upper(), row["recovery_hash"]):
                return False
            conn.execute(
                "UPDATE admins SET password_hash = ? WHERE id = ?",
                (hash_password(new_password), int(row["id"])),
            )
        return True

    @staticmethod
    def _admin_public_dict(row: Any) -> dict[str, Any]:
        aid = str(row["admin_id"])
        role = str(row["role"])
        is_owner = role == "backup_admin" or aid.upper() == "ADMIN-2"
        return {
            "id": int(row["id"]),
            "admin_id": aid,
            "display_name": row["display_name"],
            "role": role,
            "is_owner": is_owner,
        }

    def set_document_cloud_refs(self, doc_uid: str, tg_primary_file_id: str, tg_backup_file_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE documents SET tg_primary_file_id = ?, tg_backup_file_id = ? WHERE doc_uid = ?",
                (tg_primary_file_id or "", tg_backup_file_id or "", doc_uid),
            )
        self._cache_invalidate("docs:", "cust_boot:")

    def update_customer_by_admin(
        self,
        customer_id: int,
        *,
        user_id: str | None = None,
        full_name: str | None = None,
        phone: str | None = None,
        email: str | None = None,
        address: str | None = None,
        dob: str | None = None,
        blood_group: str | None = None,
        tier: str | None = None,
        new_password: str | None = None,
    ) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM customers WHERE id = ?", (int(customer_id),)).fetchone()
            if not row:
                return None
            uid = (user_id.strip().upper() if user_id is not None and user_id.strip() else row["user_id"])
            fname = (full_name.strip() if full_name is not None and full_name.strip() else row["full_name"])
            ph = phone.strip() if phone is not None else row["phone"]
            em = email.strip() if email is not None else row["email"]
            addr = address.strip() if address is not None else row["address"]
            dbv = dob.strip() if dob is not None else row["dob"]
            bg = blood_group.strip() if blood_group is not None else row["blood_group"]
            tr = (tier.strip() if tier is not None and tier.strip() else row["tier"])
            conn.execute(
                """
                UPDATE customers
                SET user_id = ?, full_name = ?, phone = ?, email = ?, address = ?, dob = ?, blood_group = ?, tier = ?
                WHERE id = ?
                """,
                (uid, fname, ph, em, addr, dbv, bg, tr, int(customer_id)),
            )
            if new_password:
                conn.execute(
                    "UPDATE customers SET password_hash = ? WHERE id = ?",
                    (hash_password(new_password), int(customer_id)),
                )
        self._cache_invalidate("admin_boot", "customers_list", f"cust:{int(customer_id)}", f"cust_boot:{int(customer_id)}")
        return self.get_customer_public(int(customer_id))

    def list_categories(self) -> list[str]:
        cached = self._cache_get("categories")
        if cached is not None:
            return cached
        with self._connect() as conn:
            rows = conn.execute("SELECT name FROM categories ORDER BY id ASC").fetchall()
        return self._cache_set("categories", [str(r["name"]) for r in rows])

    def add_category(self, name: str) -> str:
        clean = (name or "").strip()[:40]
        if not clean:
            raise ValueError("Category name is required.")
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO categories (name, parent_name, created_at) VALUES (?, '', ?)",
                (clean, utc_now_iso()),
            )
        self._cache_invalidate("categories", "admin_boot", "cust_boot:")
        return clean

    def update_document_meta(
        self,
        doc_uid: str,
        *,
        title: str | None = None,
        category: str | None = None,
        sub_category: str | None = None,
        issue_date: str | None = None,
        expiry_date: str | None = None,
    ) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM documents WHERE doc_uid = ?", (doc_uid.strip().upper(),)).fetchone()
            if not row:
                return None
            new_title = (title.strip()[:120] if title is not None and title.strip() else row["title"])
            new_cat = (category.strip()[:40] if category is not None and category.strip() else row["category"])
            new_sub = (sub_category.strip()[:40] if sub_category is not None else row["sub_category"])
            new_issue = (issue_date.strip()[:20] if issue_date is not None else row["issue_date"])
            new_exp = (expiry_date.strip()[:20] if expiry_date is not None else row["expiry_date"])
            conn.execute(
                """
                UPDATE documents
                SET title = ?, category = ?, sub_category = ?, issue_date = ?, expiry_date = ?
                WHERE doc_uid = ?
                """,
                (new_title, new_cat, new_sub, new_issue, new_exp, doc_uid.strip().upper()),
            )
            updated = conn.execute("SELECT * FROM documents WHERE doc_uid = ?", (doc_uid.strip().upper(),)).fetchone()
        if updated:
            self._cache_invalidate("docs:", "cust_boot:")
        return self._doc_dict(updated) if updated else None

    def set_customer_photo(self, customer_id: int, photo_base64: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE customers SET photo_base64 = ? WHERE id = ?",
                ((photo_base64 or "").strip(), int(customer_id)),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust:{int(customer_id)}", f"cust_boot:{int(customer_id)}")

    def delete_category(self, name: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM categories WHERE LOWER(name) = LOWER(?)", ((name or "").strip(),))
        self._cache_invalidate("categories", "admin_boot", "cust_boot:")
        return cur.rowcount > 0

    def add_task(
        self,
        *,
        title: str,
        due_date: str = "",
        amount: float = 0.0,
        discount: float = 0.0,
        gst_pct: float = 0.0,
        customer_id: int | None = None,
    ) -> dict[str, Any]:
        clean = (title or "").strip()[:160]
        if not clean:
            raise ValueError("Task title is required.")
        base = max(0.0, float(amount or 0.0))
        disc = max(0.0, min(base, float(discount or 0.0)))
        taxable = base - disc
        gst_amt = round(taxable * (max(0.0, float(gst_pct or 0.0)) / 100.0), 2)
        total_payable = round(taxable + gst_amt, 2)
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks (customer_id, title, due_date, amount, discount, gst_pct, total_payable, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (customer_id, clean, (due_date or "").strip()[:20], base, disc, float(gst_pct or 0.0), total_payable, utc_now_iso()),
            )
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
        self._cache_invalidate("admin_boot", "cust_boot:", "ledger:")
        return dict(row)

    def complete_task(self, task_id: int, status: str = "completed") -> bool:
        with self._connect() as conn:
            cur = conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, int(task_id)))
        self._cache_invalidate("admin_boot", "cust_boot:", "ledger:")
        return cur.rowcount > 0

    def get_customer_ledger(self, customer_id: int) -> dict[str, Any]:
        ckey = f"ledger:{int(customer_id)}"
        cached = self._cache_get(ckey)
        if cached is not None:
            return cached
        with self._connect() as conn:
            tasks = [dict(r) for r in conn.execute("SELECT * FROM tasks WHERE customer_id = ? ORDER BY id DESC", (int(customer_id),)).fetchall()]
            pays = [dict(r) for r in conn.execute("SELECT * FROM payments WHERE customer_id = ? ORDER BY id DESC", (int(customer_id),)).fetchall()]
        billed = sum(float(t.get("total_payable") or t.get("amount") or 0.0) for t in tasks)
        discount = sum(float(t.get("discount") or 0.0) for t in tasks)
        paid = sum(float(p.get("amount") or 0.0) for p in pays)
        pending = sum(1 for t in tasks if t.get("status") != "completed")
        return self._cache_set(
            ckey,
            {
                "tasks": tasks,
                "payments": pays,
                "total_billed": round(billed, 2),
                "total_discount": round(discount, 2),
                "total_paid": round(paid, 2),
                "total_due": round(max(0.0, billed - paid), 2),
                "pending_tasks": pending,
            },
        )

    def list_tasks(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT t.*, COALESCE(c.full_name, '') AS customer_name, COALESCE(c.user_id, '') AS customer_user_id
                FROM tasks t
                LEFT JOIN customers c ON c.id = t.customer_id
                ORDER BY t.id DESC
                LIMIT 100
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def add_payment(self, *, amount: float, note: str = "", paid_date: str = "", customer_id: int | None = None) -> dict[str, Any]:
        if float(amount or 0.0) <= 0:
            raise ValueError("Payment amount must be greater than 0.")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO payments (customer_id, amount, note, paid_date, created_at) VALUES (?, ?, ?, ?, ?)",
                (customer_id, float(amount), (note or "").strip()[:160], (paid_date or "").strip()[:20], utc_now_iso()),
            )
            row = conn.execute("SELECT * FROM payments WHERE id = ?", (cur.lastrowid,)).fetchone()
        self._cache_invalidate("admin_boot", "cust_boot:", "ledger:")
        return dict(row)

    def list_payments(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT p.*, COALESCE(c.full_name, '') AS customer_name, COALESCE(c.user_id, '') AS customer_user_id
                FROM payments p
                LEFT JOIN customers c ON c.id = p.customer_id
                ORDER BY p.id DESC
                LIMIT 100
                """
            ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _public_customer_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "user_id": row["user_id"],
            "full_name": row["full_name"],
            "phone": row["phone"] or "",
            "email": row["email"] or "",
            "address": row["address"] or "",
            "dob": row["dob"] or "",
            "blood_group": row["blood_group"] or "",
            "tier": row["tier"] or "VERIFIED MEMBER",
            "photo_base64": row["photo_base64"] if "photo_base64" in row.keys() and row["photo_base64"] else "",
            "is_active": bool(row["is_active"]),
            "created_at": row["created_at"],
        }

    @staticmethod
    def _doc_dict(row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
        return {
            "doc_uid": row["doc_uid"],
            "title": row["title"],
            "category": row["category"],
            "sub_category": row["sub_category"] if "sub_category" in keys and row["sub_category"] else "",
            "issue_date": row["issue_date"] if "issue_date" in keys and row["issue_date"] else "",
            "expiry_date": row["expiry_date"] if "expiry_date" in keys and row["expiry_date"] else "",
            "version_num": int(row["version_num"]) if "version_num" in keys and row["version_num"] else 1,
            "original_name": row["original_name"],
            "stored_name": row["stored_name"],
            "ext": row["ext"],
            "size_bytes": int(row["size_bytes"]),
            "tg_primary_file_id": row["tg_primary_file_id"] if "tg_primary_file_id" in keys and row["tg_primary_file_id"] else "",
            "tg_backup_file_id": row["tg_backup_file_id"] if "tg_backup_file_id" in keys and row["tg_backup_file_id"] else "",
            "uploaded_by": row["uploaded_by"],
            "created_at": row["created_at"],
        }
