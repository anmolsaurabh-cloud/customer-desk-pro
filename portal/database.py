"""Hardened SQLite/PostgreSQL storage layer for Customer Desk Pro Cloud Portal.

Features:
- AES-256-GCM (CDP2) encryption at rest for sensitive customer PII columns
  (phone, email, address, dob, blood_group, custom_fields_json, photo_base64)
- Zero plaintext file writes on disk (documents stored exclusively via HybridVaultStorage)
- Per-customer document categories (add/delete with safe move to General)
- Protected constant profile fields (Name, DOB, Address, Mobile Number, Photo) + Custom Fields
- Per-user & per-admin `token_version` for instant session revocation
- Recovery code rotation & default-credential health check
"""

from __future__ import annotations

import copy
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from portal.crypto_vault import decrypt_text, encrypt_text, get_vault_master_key
from portal.pg_compat import PgConnectionWrapper, has_postgres_url
from portal.security import (
    hash_password,
    sanitize_filename,
    sanitize_plain_text,
    validate_category_name,
    validate_custom_fields,
    validate_username,
    verify_password,
)

DEFAULT_CATEGORIES = ("ID Proof", "Education", "Finance", "General")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class PortalDatabase:
    _READ_TTL_SEC = 20.0

    def __init__(self, db_path: Path, storage_dir: Path, *, pii_key: str = "") -> None:
        self.db_path = Path(db_path)
        self.storage_dir = Path(storage_dir)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._pii_key = (pii_key or "").strip() or get_vault_master_key(self.db_path.parent)
        self._cache_lock = threading.Lock()
        self._read_cache: dict[str, tuple[float, Any]] = {}
        self._init_schema()

    def _enc_pii(self, value: str, context: str) -> str:
        return encrypt_text(value, self._pii_key, context=context) if value else ""

    def _dec_pii(self, value: str, context: str) -> str:
        if not value:
            return ""
        try:
            return decrypt_text(value, self._pii_key, context=context)
        except Exception:
            return ""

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

    @contextmanager
    def _connect(self) -> Iterator[Any]:
        if has_postgres_url():
            with PgConnectionWrapper(os.environ["DATABASE_URL"].strip()) as pg_conn:
                yield pg_conn
            return
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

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

                CREATE TABLE IF NOT EXISTS customer_categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(customer_id, name),
                    FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS sub_categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category_name TEXT NOT NULL,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(category_name, name)
                );

                CREATE TABLE IF NOT EXISTS customer_sub_categories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL,
                    category_name TEXT NOT NULL,
                    name TEXT NOT NULL,
                    hidden INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    UNIQUE(customer_id, category_name, name),
                    FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS customer_folder_locks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL,
                    category_name TEXT NOT NULL,
                    sub_category_name TEXT NOT NULL DEFAULT '',
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(customer_id, category_name, sub_category_name),
                    FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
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

                CREATE TABLE IF NOT EXISTS customer_workspace_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL,
                    item_uid TEXT NOT NULL UNIQUE,
                    kind TEXT NOT NULL DEFAULT 'note',
                    title_enc TEXT NOT NULL,
                    body_enc TEXT DEFAULT '',
                    is_done INTEGER NOT NULL DEFAULT 0,
                    due_date TEXT DEFAULT '',
                    updated_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(customer_id) REFERENCES customers(id) ON DELETE CASCADE
                );
                """
            )
            for col_sql in (
                "ALTER TABLE customers ADD COLUMN photo_base64 TEXT DEFAULT ''",
                "ALTER TABLE customers ADD COLUMN custom_fields_json TEXT DEFAULT ''",
                "ALTER TABLE customers ADD COLUMN father_name_enc TEXT DEFAULT ''",
                "ALTER TABLE customers ADD COLUMN mother_name_enc TEXT DEFAULT ''",
                "ALTER TABLE customers ADD COLUMN profile_order_json TEXT DEFAULT ''",
                "ALTER TABLE customers ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1",
                "ALTER TABLE customers ADD COLUMN deleted_at TEXT DEFAULT ''",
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
                "ALTER TABLE admins ADD COLUMN password2_hash TEXT DEFAULT ''",
                "ALTER TABLE admins ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1",
            ):
                try:
                    conn.execute(col_sql)
                except Exception:
                    pass
            for default_cat in DEFAULT_CATEGORIES:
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
                "CREATE INDEX IF NOT EXISTS idx_cust_cats_cust ON customer_categories(customer_id, id ASC)",
                "CREATE INDEX IF NOT EXISTS idx_sub_cats_parent ON sub_categories(category_name, id ASC)",
                "CREATE INDEX IF NOT EXISTS idx_cust_folder_locks ON customer_folder_locks(customer_id, id ASC)",
            ):
                try:
                    conn.execute(idx_sql)
                except Exception:
                    pass

    def get_or_create_setting(self, key: str, generator) -> str:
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

    # ── Customer CRUD & Protected Profile / Custom Fields ───────────────────

    def _seed_customer_categories_conn(self, conn: Any, customer_id: int) -> None:
        existing = conn.execute(
            "SELECT name FROM customer_categories WHERE customer_id = ?",
            (int(customer_id),),
        ).fetchall()
        if existing:
            return
        now = utc_now_iso()
        cats = list(DEFAULT_CATEGORIES)
        for row in conn.execute("SELECT name FROM categories ORDER BY id ASC").fetchall():
            n = str(row["name"] or "").strip()
            if n and n.lower() not in {c.lower() for c in cats}:
                cats.append(n)
        for row in conn.execute("SELECT DISTINCT category FROM documents WHERE customer_id = ?", (int(customer_id),)).fetchall():
            n = str(row["category"] or "").strip()
            if n and n.lower() not in {c.lower() for c in cats}:
                cats.append(n)
        for c in cats:
            conn.execute(
                "INSERT OR IGNORE INTO customer_categories (customer_id, name, created_at) VALUES (?, ?, ?)",
                (int(customer_id), c, now),
            )

    @staticmethod
    def _clean_profile_order(raw_order: Any) -> list[str]:
        if not isinstance(raw_order, list):
            return []
        seen: set[str] = set()
        out: list[str] = []
        for item in raw_order[:40]:
            k = sanitize_plain_text(str(item or ""), max_len=64)
            kl = k.lower()
            if k and kl not in seen:
                seen.add(kl)
                out.append(k)
        return out

    @staticmethod
    def _fallback_relation_from_cf(custom_fields: list[dict[str, str]], aliases: tuple[str, ...]) -> str:
        for cf in custom_fields or []:
            if not isinstance(cf, dict):
                continue
            k = re.sub(r"[^a-z]+", " ", str(cf.get("key") or "").lower()).strip()
            v = str(cf.get("value") or "").strip()
            if v and k in aliases:
                return v
        return ""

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
        father_name: str = "",
        mother_name: str = "",
        tier: str = "VERIFIED MEMBER",
        custom_fields: list[dict[str, str]] | None = None,
        profile_order: list[str] | None = None,
    ) -> dict[str, Any]:
        uid = validate_username(user_id)
        fname = sanitize_plain_text(full_name, max_len=120) or uid
        pw_hash = hash_password(password)
        cfields = validate_custom_fields(custom_fields or [])
        porder = self._clean_profile_order(profile_order)
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO customers
                (user_id, full_name, phone, email, address, dob, blood_group, tier, password_hash, is_active, created_at)
                VALUES (?, ?, '', '', '', '', '', ?, ?, 1, ?)
                """,
                (uid, fname, sanitize_plain_text(tier or "VERIFIED MEMBER", max_len=40) or "VERIFIED MEMBER", pw_hash, now),
            )
            cid = int(cur.lastrowid)
            ctx = f"cust:{cid}"
            conn.execute(
                """
                UPDATE customers
                SET phone = ?, email = ?, address = ?, dob = ?, blood_group = ?,
                    father_name_enc = ?, mother_name_enc = ?, profile_order_json = ?, custom_fields_json = ?
                WHERE id = ?
                """,
                (
                    self._enc_pii(sanitize_plain_text(phone, max_len=40), ctx),
                    self._enc_pii(sanitize_plain_text(email, max_len=120), ctx),
                    self._enc_pii(sanitize_plain_text(address, max_len=240), ctx),
                    self._enc_pii(sanitize_plain_text(dob, max_len=24), ctx),
                    self._enc_pii(sanitize_plain_text(blood_group, max_len=16), ctx),
                    self._enc_pii(sanitize_plain_text(father_name, max_len=120), ctx),
                    self._enc_pii(sanitize_plain_text(mother_name, max_len=120), ctx),
                    json.dumps(porder, ensure_ascii=False) if porder else "",
                    self._enc_pii(json.dumps(cfields, ensure_ascii=False), ctx) if cfields else "",
                    cid,
                ),
            )
            self._seed_customer_categories_conn(conn, cid)
        self._cache_invalidate("admin_boot", "customers_list")
        return self.get_customer_public(cid)  # type: ignore[return-value]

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
        """Lightweight customer listing (excludes heavy photo_base64 blobs for fast loads)."""
        cached = self._cache_get("customers_list")
        if cached is not None:
            return cached
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.user_id, c.full_name, c.phone, c.email, c.address,
                       c.dob, c.blood_group, c.tier, c.father_name_enc, c.mother_name_enc,
                       c.profile_order_json, c.custom_fields_json, c.token_version,
                       c.is_active, c.created_at,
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
            item = self._public_customer_dict(r, include_photo=False)
            item["has_photo"] = bool(r["has_photo"]) if "has_photo" in r.keys() else False
            item["doc_count"] = int(r["doc_count"])
            out.append(item)
        return self._cache_set("customers_list", out)

    def get_admin_bootstrap(self) -> dict[str, Any]:
        cached = self._cache_get("admin_boot")
        if cached is not None:
            return cached
        with self._connect() as conn:
            c_rows = conn.execute(
                """
                SELECT c.id, c.user_id, c.full_name, c.phone, c.email, c.address,
                       c.dob, c.blood_group, c.tier, c.father_name_enc, c.mother_name_enc,
                       c.profile_order_json, c.custom_fields_json, c.token_version,
                       c.is_active, c.created_at,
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
            item = self._public_customer_dict(r, include_photo=False)
            item["has_photo"] = bool(r["has_photo"]) if "has_photo" in r.keys() else False
            item["doc_count"] = int(r["doc_count"])
            customers.append(item)
        tasks = [dict(r) for r in t_rows]
        payments = [dict(r) for r in p_rows]
        total_amount = round(sum(float(p["amount"] or 0.0) for p in payments), 2)
        categories = self.list_all_categories_union()
        sub_categories = self.list_sub_categories_map()
        return self._cache_set(
            "admin_boot",
            {
                "customers": customers,
                "tasks": tasks,
                "payments": payments,
                "total_amount": total_amount,
                "categories": categories,
                "sub_categories": sub_categories,
            },
        )

    def get_customer_bootstrap(self, customer_id: int) -> dict[str, Any] | None:
        cid = int(customer_id)
        ckey = f"cust_boot:{cid}"
        cached = self._cache_get(ckey)
        if cached is not None:
            return cached
        with self._connect() as conn:
            c_row = conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone()
            if not c_row:
                return None
            self._seed_customer_categories_conn(conn, cid)
            d_rows = conn.execute("SELECT * FROM documents WHERE customer_id = ? ORDER BY id DESC", (cid,)).fetchall()
            a_rows = conn.execute(
                "SELECT action, detail, ip_addr, created_at FROM audit_logs WHERE customer_id = ? ORDER BY id DESC LIMIT 20",
                (cid,),
            ).fetchall()
            t_rows = conn.execute("SELECT * FROM tasks WHERE customer_id = ? ORDER BY id DESC", (cid,)).fetchall()
            p_rows = conn.execute("SELECT * FROM payments WHERE customer_id = ? ORDER BY id DESC", (cid,)).fetchall()
            cat_rows = conn.execute(
                "SELECT name FROM customer_categories WHERE customer_id = ? ORDER BY id ASC",
                (cid,),
            ).fetchall()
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
            "sub_categories": self.list_customer_sub_categories_map(cid),
            "folder_locks": self.get_customer_folder_locks(cid),
            "workspace_items": self.list_workspace_items(cid),
        }
        return self._cache_set(ckey, res)

    def update_customer_profile_self(
        self,
        customer_id: int,
        *,
        full_name: str | None = None,
        phone: str | None = None,
        email: str | None = None,
        address: str | None = None,
        dob: str | None = None,
        blood_group: str | None = None,
        father_name: str | None = None,
        mother_name: str | None = None,
        custom_fields: list[dict[str, str]] | None = None,
        profile_order: list[str] | None = None,
    ) -> dict[str, Any] | None:
        """Allow customer to edit profile, parent names, field display order & custom fields."""
        cid = int(customer_id)
        current = self.get_customer_public(cid)
        if not current:
            return None
        new_name = sanitize_plain_text(full_name, max_len=120) if full_name is not None else current["full_name"]
        if not new_name:
            raise ValueError("Full Name cannot be empty (core constant field).")
        new_phone = sanitize_plain_text(phone, max_len=40) if phone is not None else current["phone"]
        new_email = sanitize_plain_text(email, max_len=120) if email is not None else current["email"]
        new_addr = sanitize_plain_text(address, max_len=240) if address is not None else current["address"]
        new_dob = sanitize_plain_text(dob, max_len=24) if dob is not None else current["dob"]
        new_bg = sanitize_plain_text(blood_group, max_len=16) if blood_group is not None else current["blood_group"]
        new_father = sanitize_plain_text(father_name, max_len=120) if father_name is not None else current.get("father_name", "")
        new_mother = sanitize_plain_text(mother_name, max_len=120) if mother_name is not None else current.get("mother_name", "")
        new_cf = validate_custom_fields(custom_fields) if custom_fields is not None else current.get("custom_fields", [])
        new_order = self._clean_profile_order(profile_order) if profile_order is not None else current.get("profile_order", [])

        ctx = f"cust:{cid}"
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE customers
                SET full_name = ?, phone = ?, email = ?, address = ?, dob = ?, blood_group = ?,
                    father_name_enc = ?, mother_name_enc = ?, profile_order_json = ?, custom_fields_json = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    self._enc_pii(new_phone, ctx),
                    self._enc_pii(new_email, ctx),
                    self._enc_pii(new_addr, ctx),
                    self._enc_pii(new_dob, ctx),
                    self._enc_pii(new_bg, ctx),
                    self._enc_pii(new_father, ctx),
                    self._enc_pii(new_mother, ctx),
                    json.dumps(new_order, ensure_ascii=False) if new_order else "",
                    self._enc_pii(json.dumps(new_cf, ensure_ascii=False), ctx) if new_cf else "",
                    cid,
                ),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust:{cid}", f"cust_boot:{cid}")
        return self.get_customer_public(cid)

    # ── Per-Customer Category Management ────────────────────────────────────

    def list_customer_categories(self, customer_id: int) -> list[str]:
        cid = int(customer_id)
        ckey = f"cust_cats:{cid}"
        cached = self._cache_get(ckey)
        if cached is not None:
            return cached
        with self._connect() as conn:
            self._seed_customer_categories_conn(conn, cid)
            rows = conn.execute(
                "SELECT name FROM customer_categories WHERE customer_id = ? ORDER BY id ASC",
                (cid,),
            ).fetchall()
        return self._cache_set(ckey, [str(r["name"]) for r in rows])

    def add_customer_category(self, customer_id: int, name: str) -> list[str]:
        cid = int(customer_id)
        clean = validate_category_name(name)
        with self._connect() as conn:
            self._seed_customer_categories_conn(conn, cid)
            existing = conn.execute(
                "SELECT name FROM customer_categories WHERE customer_id = ? AND LOWER(name) = LOWER(?)",
                (cid, clean),
            ).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO customer_categories (customer_id, name, created_at) VALUES (?, ?, ?)",
                    (cid, clean, utc_now_iso()),
                )
        self._cache_invalidate(f"cust_cats:{cid}", f"cust_boot:{cid}", "admin_boot")
        return self.list_customer_categories(cid)

    # ── Per-Customer Folder Password Protection (Categories & Sub-Categories) ─

    def get_customer_folder_locks(self, customer_id: int) -> dict[str, Any]:
        """Return locked category names and locked sub-category names (never password hashes)."""
        cid = int(customer_id)
        ckey = f"cust_locks:{cid}"
        cached = self._cache_get(ckey)
        if cached is not None:
            return cached
        cats: list[str] = []
        subs: dict[str, list[str]] = {}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT category_name, sub_category_name FROM customer_folder_locks WHERE customer_id = ? ORDER BY id ASC",
                (cid,),
            ).fetchall()
        for r in rows:
            cat = str(r["category_name"] or "").strip()
            sub = str(r["sub_category_name"] or "").strip()
            if not cat:
                continue
            if not sub:
                if cat.lower() not in {c.lower() for c in cats}:
                    cats.append(cat)
            else:
                target_k = next((k for k in subs.keys() if k.lower() == cat.lower()), cat)
                lst = subs.setdefault(target_k, [])
                if sub.lower() not in {s.lower() for s in lst}:
                    lst.append(sub)
        return self._cache_set(ckey, {"categories": cats, "sub_categories": subs})

    def is_folder_locked(self, customer_id: int, category_name: str, sub_category_name: str = "") -> bool:
        cid = int(customer_id)
        cat = sanitize_plain_text(category_name, max_len=40)
        sub = sanitize_plain_text(sub_category_name, max_len=40)
        if not cat:
            return False
        locks = self.get_customer_folder_locks(cid)
        if any(c.lower() == cat.lower() for c in locks.get("categories", [])):
            return True
        if sub:
            for k, vals in (locks.get("sub_categories") or {}).items():
                if k.lower() == cat.lower() and any(s.lower() == sub.lower() for s in vals):
                    return True
        return False

    def verify_folder_password(
        self,
        customer_id: int,
        category_name: str,
        password: str,
        sub_category_name: str = "",
    ) -> bool:
        cid = int(customer_id)
        cat = sanitize_plain_text(category_name, max_len=40)
        sub = sanitize_plain_text(sub_category_name, max_len=40)
        if not cat:
            return False
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT password_hash FROM customer_folder_locks
                WHERE customer_id = ? AND LOWER(category_name) = LOWER(?) AND LOWER(COALESCE(sub_category_name, '')) = LOWER(?)
                """,
                (cid, cat, sub),
            ).fetchone()
            if not row and sub:
                # If sub-category has no separate lock, fall back to parent category lock if present
                row = conn.execute(
                    """
                    SELECT password_hash FROM customer_folder_locks
                    WHERE customer_id = ? AND LOWER(category_name) = LOWER(?) AND COALESCE(sub_category_name, '') = ''
                    """,
                    (cid, cat),
                ).fetchone()
        if not row:
            return True
        return verify_password(str(password or ""), str(row["password_hash"] or ""))

    def set_folder_lock(
        self,
        customer_id: int,
        category_name: str,
        *,
        sub_category_name: str = "",
        action: str = "set",
        current_password: str = "",
        new_password: str = "",
        bypass_current: bool = False,
    ) -> dict[str, Any]:
        """Set, change, or remove a PBKDF2-HMAC-SHA256 folder password lock."""
        cid = int(customer_id)
        cat_clean = validate_category_name(category_name)
        sub_clean = validate_category_name(sub_category_name) if str(sub_category_name or "").strip() else ""
        act = (action or "set").strip().lower()
        if act not in ("set", "change", "remove"):
            raise ValueError("Action must be 'set', 'change', or 'remove'.")

        def _validate_folder_pw(pw: str) -> str:
            p = str(pw or "")
            if len(p) < 4:
                raise ValueError("Folder password must be at least 4 characters long.")
            if len(p) > 128:
                raise ValueError("Folder password must not exceed 128 characters.")
            return p

        now = utc_now_iso()
        with self._connect() as conn:
            self._seed_customer_categories_conn(conn, cid)
            cat_row = conn.execute(
                "SELECT name FROM customer_categories WHERE customer_id = ? AND LOWER(name) = LOWER(?)",
                (cid, cat_clean),
            ).fetchone()
            canonical_cat = str(cat_row["name"]) if cat_row else cat_clean

            existing = conn.execute(
                """
                SELECT id, password_hash FROM customer_folder_locks
                WHERE customer_id = ? AND LOWER(category_name) = LOWER(?) AND LOWER(COALESCE(sub_category_name, '')) = LOWER(?)
                """,
                (cid, canonical_cat, sub_clean),
            ).fetchone()

            if act == "remove":
                if not existing:
                    raise ValueError("This folder is not password-protected.")
                if not bypass_current and not verify_password(str(current_password or ""), str(existing["password_hash"] or "")):
                    raise PermissionError("Current folder password is incorrect.")
                conn.execute("DELETE FROM customer_folder_locks WHERE id = ?", (int(existing["id"]),))
            elif act == "change":
                if not existing:
                    raise ValueError("This folder does not have a password yet. Set a password first.")
                if not bypass_current and not verify_password(str(current_password or ""), str(existing["password_hash"] or "")):
                    raise PermissionError("Current folder password is incorrect.")
                pw_clean = _validate_folder_pw(new_password)
                conn.execute(
                    "UPDATE customer_folder_locks SET password_hash = ?, updated_at = ? WHERE id = ?",
                    (hash_password(pw_clean), now, int(existing["id"])),
                )
            else:  # set
                pw_clean = _validate_folder_pw(new_password)
                if existing:
                    if not bypass_current and not verify_password(str(current_password or ""), str(existing["password_hash"] or "")):
                        raise ValueError("Folder is already locked. Provide current password to change it.")
                    conn.execute(
                        "UPDATE customer_folder_locks SET password_hash = ?, updated_at = ? WHERE id = ?",
                        (hash_password(pw_clean), now, int(existing["id"])),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO customer_folder_locks
                        (customer_id, category_name, sub_category_name, password_hash, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (cid, canonical_cat, sub_clean, hash_password(pw_clean), now, now),
                    )

        self._cache_invalidate(f"cust_locks:{cid}", f"cust_boot:{cid}")
        return self.get_customer_folder_locks(cid)

    def delete_customer_category(
        self,
        customer_id: int,
        name: str,
        *,
        folder_password: str = "",
        bypass_lock: bool = False,
    ) -> dict[str, Any]:
        cid = int(customer_id)
        clean = sanitize_plain_text(name, max_len=40)
        if not clean:
            raise ValueError("Category name is required.")
        if clean.lower() == "general":
            raise ValueError("The default 'General' category cannot be deleted.")
        with self._connect() as conn:
            self._seed_customer_categories_conn(conn, cid)
            if not bypass_lock:
                lock_rows = conn.execute(
                    """
                    SELECT sub_category_name, password_hash FROM customer_folder_locks
                    WHERE customer_id = ? AND LOWER(category_name) = LOWER(?)
                    """,
                    (cid, clean),
                ).fetchall()
                if lock_rows:
                    cat_lock = next((r for r in lock_rows if not str(r["sub_category_name"] or "").strip()), None)
                    if cat_lock is not None:
                        if not folder_password or not verify_password(folder_password, str(cat_lock["password_hash"] or "")):
                            raise PermissionError(f"Protected folder '{clean}' requires its folder password to delete.")
                    elif len(lock_rows) == 1:
                        if not folder_password or not verify_password(folder_password, str(lock_rows[0]["password_hash"] or "")):
                            sub_nm = str(lock_rows[0]["sub_category_name"])
                            raise PermissionError(f"Folder '{clean}' contains protected sub-folder '{sub_nm}'. Enter its password to delete.")
                    else:
                        if not folder_password or not any(verify_password(folder_password, str(r["password_hash"] or "")) for r in lock_rows):
                            raise PermissionError(f"Folder '{clean}' contains multiple protected sub-folders. Unlock/delete them first.")
            moved = conn.execute(
                "UPDATE documents SET category = 'General', sub_category = '' WHERE customer_id = ? AND LOWER(category) = LOWER(?)",
                (cid, clean),
            ).rowcount
            cur = conn.execute(
                "DELETE FROM customer_categories WHERE customer_id = ? AND LOWER(name) = LOWER(?)",
                (cid, clean),
            )
            conn.execute(
                "DELETE FROM customer_sub_categories WHERE customer_id = ? AND LOWER(category_name) = LOWER(?)",
                (cid, clean),
            )
            conn.execute(
                "DELETE FROM customer_folder_locks WHERE customer_id = ? AND LOWER(category_name) = LOWER(?)",
                (cid, clean),
            )
            if cur.rowcount == 0 and moved == 0:
                raise ValueError(f"Category '{clean}' not found.")
        self._cache_invalidate(f"cust_cats:{cid}", f"cust_sub:{cid}", f"cust_locks:{cid}", f"cust_boot:{cid}", f"docs:{cid}", "admin_boot")
        return {
            "categories": self.list_customer_categories(cid),
            "folder_locks": self.get_customer_folder_locks(cid),
            "moved_docs": int(moved),
        }

    def list_customer_sub_categories_map(self, customer_id: int) -> dict[str, list[str]]:
        cid = int(customer_id)
        ckey = f"cust_sub:{cid}"
        cached = self._cache_get(ckey)
        if cached is not None:
            return cached
        base = self.list_sub_categories_map()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT category_name, name, hidden FROM customer_sub_categories WHERE customer_id = ? ORDER BY id ASC",
                (cid,),
            ).fetchall()
        hidden_pairs: set[tuple[str, str]] = set()
        for r in rows:
            if int(r["hidden"] or 0) == 1:
                hidden_pairs.add((str(r["category_name"]).strip().lower(), str(r["name"]).strip().lower()))

        out: dict[str, list[str]] = {}
        seen_by_cat: dict[str, set[str]] = {}
        for cat, subs in base.items():
            ck = cat.strip().lower()
            for sub in subs:
                sk = sub.strip().lower()
                if (ck, sk) in hidden_pairs:
                    continue
                out.setdefault(cat, []).append(sub)
                seen_by_cat.setdefault(ck, set()).add(sk)

        for r in rows:
            if int(r["hidden"] or 0) == 1:
                continue
            cat = str(r["category_name"] or "").strip()
            sub = str(r["name"] or "").strip()
            if not cat or not sub:
                continue
            ck, sk = cat.lower(), sub.lower()
            target_cat = next((k for k in out.keys() if k.lower() == ck), cat)
            if sk not in seen_by_cat.get(ck, set()):
                out.setdefault(target_cat, []).append(sub)
                seen_by_cat.setdefault(ck, set()).add(sk)
        return self._cache_set(ckey, out)

    def add_customer_sub_category(self, customer_id: int, category_name: str, sub_name: str) -> dict[str, list[str]]:
        cid = int(customer_id)
        cat_clean = validate_category_name(category_name)
        sub_clean = validate_category_name(sub_name)
        with self._connect() as conn:
            self._seed_customer_categories_conn(conn, cid)
            cat_row = conn.execute(
                "SELECT name FROM customer_categories WHERE customer_id = ? AND LOWER(name) = LOWER(?)",
                (cid, cat_clean),
            ).fetchone()
            if not cat_row:
                conn.execute(
                    "INSERT INTO customer_categories (customer_id, name, created_at) VALUES (?, ?, ?)",
                    (cid, cat_clean, utc_now_iso()),
                )
                canonical_cat = cat_clean
            else:
                canonical_cat = str(cat_row["name"])
            existing = conn.execute(
                "SELECT id FROM customer_sub_categories WHERE customer_id = ? AND LOWER(category_name) = LOWER(?) AND LOWER(name) = LOWER(?)",
                (cid, canonical_cat, sub_clean),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE customer_sub_categories SET hidden = 0, name = ? WHERE id = ?",
                    (sub_clean, int(existing["id"])),
                )
            else:
                conn.execute(
                    "INSERT INTO customer_sub_categories (customer_id, category_name, name, hidden, created_at) VALUES (?, ?, ?, 0, ?)",
                    (cid, canonical_cat, sub_clean, utc_now_iso()),
                )
        self._cache_invalidate(f"cust_sub:{cid}", f"cust_cats:{cid}", f"cust_boot:{cid}")
        return self.list_customer_sub_categories_map(cid)

    def delete_customer_sub_category(
        self,
        customer_id: int,
        category_name: str,
        sub_name: str,
        *,
        folder_password: str = "",
        bypass_lock: bool = False,
    ) -> dict[str, Any]:
        cid = int(customer_id)
        cat_clean = sanitize_plain_text(category_name, max_len=40)
        sub_clean = sanitize_plain_text(sub_name, max_len=40)
        if not cat_clean or not sub_clean:
            raise ValueError("Category and Sub-Category name are required.")
        current_map = self.list_customer_sub_categories_map(cid)
        matched_cat = next((k for k in current_map.keys() if k.lower() == cat_clean.lower()), None)
        if not matched_cat or all(s.lower() != sub_clean.lower() for s in current_map.get(matched_cat, [])):
            raise ValueError(f"Sub-category '{sub_clean}' not found in '{cat_clean}'.")
        with self._connect() as conn:
            if not bypass_lock:
                sub_lock = conn.execute(
                    """
                    SELECT password_hash FROM customer_folder_locks
                    WHERE customer_id = ? AND LOWER(category_name) = LOWER(?) AND LOWER(COALESCE(sub_category_name, '')) = LOWER(?)
                    """,
                    (cid, matched_cat, sub_clean),
                ).fetchone()
                cat_lock = conn.execute(
                    """
                    SELECT password_hash FROM customer_folder_locks
                    WHERE customer_id = ? AND LOWER(category_name) = LOWER(?) AND COALESCE(sub_category_name, '') = ''
                    """,
                    (cid, matched_cat),
                ).fetchone()
                target_lock = sub_lock or cat_lock
                if target_lock is not None:
                    if not folder_password or not verify_password(folder_password, str(target_lock["password_hash"] or "")):
                        raise PermissionError(f"Protected sub-folder '{sub_clean}' requires folder password to delete.")
            cleared = conn.execute(
                "UPDATE documents SET sub_category = '' WHERE customer_id = ? AND LOWER(category) = LOWER(?) AND LOWER(sub_category) = LOWER(?)",
                (cid, matched_cat, sub_clean),
            ).rowcount
            existing = conn.execute(
                "SELECT id FROM customer_sub_categories WHERE customer_id = ? AND LOWER(category_name) = LOWER(?) AND LOWER(name) = LOWER(?)",
                (cid, matched_cat, sub_clean),
            ).fetchone()
            global_exists = conn.execute(
                "SELECT id FROM sub_categories WHERE LOWER(category_name) = LOWER(?) AND LOWER(name) = LOWER(?)",
                (matched_cat, sub_clean),
            ).fetchone()
            if global_exists:
                if existing:
                    conn.execute("UPDATE customer_sub_categories SET hidden = 1 WHERE id = ?", (int(existing["id"]),))
                else:
                    conn.execute(
                        "INSERT INTO customer_sub_categories (customer_id, category_name, name, hidden, created_at) VALUES (?, ?, ?, 1, ?)",
                        (cid, matched_cat, sub_clean, utc_now_iso()),
                    )
            elif existing:
                conn.execute("DELETE FROM customer_sub_categories WHERE id = ?", (int(existing["id"]),))
            conn.execute(
                "DELETE FROM customer_folder_locks WHERE customer_id = ? AND LOWER(category_name) = LOWER(?) AND LOWER(COALESCE(sub_category_name, '')) = LOWER(?)",
                (cid, matched_cat, sub_clean),
            )
        self._cache_invalidate(f"cust_sub:{cid}", f"cust_locks:{cid}", f"cust_boot:{cid}", f"docs:{cid}")
        return {
            "sub_categories": self.list_customer_sub_categories_map(cid),
            "folder_locks": self.get_customer_folder_locks(cid),
            "cleared_docs": int(cleared),
        }

    def soft_delete_customer(self, customer_id: int) -> bool:
        cid = int(customer_id)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE customers SET is_active = 0, deleted_at = ?, token_version = COALESCE(token_version, 1) + 1 WHERE id = ?",
                (utc_now_iso(), cid),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust:{cid}", f"cust_boot:{cid}")
        return cur.rowcount > 0

    def restore_customer(self, customer_id: int) -> bool:
        cid = int(customer_id)
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE customers SET is_active = 1, deleted_at = '' WHERE id = ?",
                (cid,),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust:{cid}", f"cust_boot:{cid}")
        return cur.rowcount > 0

    def list_deleted_customers(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM customers WHERE is_active = 0 AND deleted_at != '' ORDER BY deleted_at DESC"
            ).fetchall()
        out = []
        for r in rows:
            d = self._public_customer_dict(r, include_photo=False)
            d["deleted_at"] = r["deleted_at"]
            out.append(d)
        return out

    def update_password(self, customer_id: int, new_password: str) -> int:
        cid = int(customer_id)
        pw_hash = hash_password(new_password)
        with self._connect() as conn:
            conn.execute(
                "UPDATE customers SET password_hash = ?, token_version = COALESCE(token_version, 1) + 1 WHERE id = ?",
                (pw_hash, cid),
            )
            row = conn.execute("SELECT token_version FROM customers WHERE id = ?", (cid,)).fetchone()
        self._cache_invalidate(f"cust:{cid}", f"cust_boot:{cid}")
        return int(row["token_version"]) if row else 1

    def bump_customer_token_version(self, customer_id: int) -> None:
        cid = int(customer_id)
        with self._connect() as conn:
            conn.execute(
                "UPDATE customers SET token_version = COALESCE(token_version, 1) + 1 WHERE id = ?",
                (cid,),
            )
        self._cache_invalidate(f"cust:{cid}", f"cust_boot:{cid}")

    # ── Document Metadata (NO plaintext file writes on disk!) ──────────────────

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
        cid = int(customer_id)
        doc_uid = f"DOC-{secrets.token_hex(6).upper()}"
        safe_orig = sanitize_filename(original_name)
        stored_name = f"{doc_uid}{ext}"
        now = utc_now_iso()
        clean_title = sanitize_plain_text(title or safe_orig, max_len=120) or safe_orig
        clean_cat = sanitize_plain_text(category or "General", max_len=40) or "General"
        with self._connect() as conn:
            self._seed_customer_categories_conn(conn, cid)
            existing_cat = conn.execute(
                "SELECT name FROM customer_categories WHERE customer_id = ? AND LOWER(name) = LOWER(?)",
                (cid, clean_cat),
            ).fetchone()
            if existing_cat:
                clean_cat = str(existing_cat["name"])
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO customer_categories (customer_id, name, created_at) VALUES (?, ?, ?)",
                    (cid, clean_cat, now),
                )
            conn.execute(
                """
                INSERT INTO documents
                (doc_uid, customer_id, title, category, sub_category, issue_date, expiry_date, original_name, stored_name, ext, size_bytes, uploaded_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_uid,
                    cid,
                    clean_title,
                    clean_cat,
                    sanitize_plain_text(sub_category, max_len=40),
                    sanitize_plain_text(issue_date, max_len=20),
                    sanitize_plain_text(expiry_date, max_len=20),
                    safe_orig,
                    stored_name,
                    ext,
                    len(data),
                    uploaded_by,
                    now,
                ),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust_boot:{cid}", f"docs:{cid}", f"cust_cats:{cid}")
        return self.get_document_for_customer(cid, doc_uid)  # type: ignore[return-value]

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
        cid = int(customer_id)
        doc = self.get_document_for_customer(cid, doc_uid)
        if not doc:
            return False
        path = self.get_document_path(cid, doc)
        if path:
            try:
                path.unlink()
            except OSError:
                pass
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM documents WHERE customer_id = ? AND doc_uid = ?",
                (cid, doc_uid.strip().upper()),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust_boot:{cid}", f"docs:{cid}")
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
                (
                    customer_id,
                    sanitize_plain_text(user_id, max_len=64),
                    sanitize_plain_text(action, max_len=48),
                    sanitize_plain_text(detail, max_len=240),
                    sanitize_plain_text(ip_addr, max_len=64),
                    utc_now_iso(),
                ),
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

    # ── Dual Admin Accounts + Recovery Code Rotation ─────────────────────────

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
                INSERT INTO admins (admin_id, display_name, role, password_hash, password2_hash, recovery_hash, token_version, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (aid, display_name.strip() or aid, role, pw_hash, pw2_hash, rec_hash, utc_now_iso()),
            )
            created = conn.execute("SELECT * FROM admins WHERE role = ? OR LOWER(admin_id) = LOWER(?)", (role, aid)).fetchone()
        return self._admin_public_dict(created) if created else {"admin_id": aid, "display_name": display_name.strip() or aid, "role": role, "is_owner": role == "backup_admin", "token_version": 1}

    def ensure_default_admins(self) -> list[dict[str, Any]]:
        """Seed 2 Admin accounts (env overrides supported)."""
        a1_pw = os.environ.get("PORTAL_ADMIN1_PASSWORD", "").strip() or "admin1234"
        a1_rec = os.environ.get("PORTAL_ADMIN1_RECOVERY", "").strip() or "REC-ALPHA-2026"
        a2_pw = os.environ.get("PORTAL_ADMIN2_PASSWORD", "").strip() or "admin2345"
        a2_pw2 = os.environ.get("PORTAL_ADMIN2_PASSWORD2", "").strip() or "master2026"
        a2_rec = os.environ.get("PORTAL_ADMIN2_RECOVERY", "").strip() or "REC-BETA-2026"
        seeded = [
            ("ADMIN-1", "Primary Admin", a1_pw, a1_rec, "owner", ""),
            ("ADMIN-2", "Backup Admin", a2_pw, a2_rec, "backup_admin", a2_pw2),
        ]
        out: list[dict[str, Any]] = []
        for aid, name, pw, rec, role, pw2 in seeded:
            info = self.create_or_ensure_admin(admin_id=aid, display_name=name, password=pw, recovery_code=rec, role=role, password2=pw2)
            out.append({"admin_id": info["admin_id"], "role": info["role"]})
        return out

    def get_admin_security_warnings(self) -> list[str]:
        warnings: list[str] = []
        with self._connect() as conn:
            rows = conn.execute("SELECT admin_id, role, password_hash, password2_hash, recovery_hash FROM admins").fetchall()
        for r in rows:
            aid = str(r["admin_id"])
            if verify_password("admin1234", r["password_hash"]) or verify_password("admin2345", r["password_hash"]):
                warnings.append(f"{aid} is still using the default login password — change it in Manage Admins.")
            if r["role"] == "backup_admin" and verify_password("master2026", str(r["password2_hash"] or "")):
                warnings.append(f"{aid} is still using the default 2nd Master Password — rotate it in Manage Admins.")
            if verify_password("REC-ALPHA-2026", r["recovery_hash"]) or verify_password("REC-BETA-2026", r["recovery_hash"]):
                warnings.append(f"{aid} is still using a public default Recovery Code — set a private recovery code in Manage Admins.")
        return warnings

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

    def bump_admin_token_version(self, admin_pk: int) -> None:
        aid = int(admin_pk)
        with self._connect() as conn:
            conn.execute("UPDATE admins SET token_version = COALESCE(token_version, 1) + 1 WHERE id = ?", (aid,))
        self._cache_invalidate(f"adm:{aid}")

    def update_admin_credentials(
        self,
        target_admin_id: str,
        *,
        new_admin_id: str | None = None,
        new_password: str | None = None,
        new_password2: str | None = None,
        new_recovery_code: str | None = None,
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
            pk = int(row["id"])
            aid = validate_username(new_admin_id) if (new_admin_id and new_admin_id.strip()) else row["admin_id"]
            conn.execute("UPDATE admins SET admin_id = ? WHERE id = ?", (aid, pk))
            changed_secret = False
            if new_password:
                conn.execute("UPDATE admins SET password_hash = ? WHERE id = ?", (hash_password(new_password), pk))
                changed_secret = True
            if new_password2:
                conn.execute("UPDATE admins SET password2_hash = ? WHERE id = ?", (hash_password(new_password2), pk))
                changed_secret = True
            if new_recovery_code and new_recovery_code.strip():
                clean_rec = sanitize_plain_text(new_recovery_code, max_len=64).upper()
                if len(clean_rec) < 8:
                    raise ValueError("Recovery code must be at least 8 characters long.")
                conn.execute("UPDATE admins SET recovery_hash = ? WHERE id = ?", (hash_password(clean_rec), pk))
                changed_secret = True
            if changed_secret:
                conn.execute("UPDATE admins SET token_version = COALESCE(token_version, 1) + 1 WHERE id = ?", (pk,))
            updated = conn.execute("SELECT * FROM admins WHERE id = ?", (pk,)).fetchone()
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
            pk = int(row["id"])
            conn.execute(
                "UPDATE admins SET password_hash = ?, token_version = COALESCE(token_version, 1) + 1 WHERE id = ?",
                (hash_password(new_password), pk),
            )
        self._cache_invalidate(f"adm:{pk}")
        return True

    @staticmethod
    def _admin_public_dict(row: Any) -> dict[str, Any]:
        aid = str(row["admin_id"])
        role = str(row["role"])
        is_owner = role == "backup_admin" or aid.upper() == "ADMIN-2"
        keys = row.keys()
        return {
            "id": int(row["id"]),
            "admin_id": aid,
            "display_name": row["display_name"],
            "role": role,
            "is_owner": is_owner,
            "token_version": int(row["token_version"]) if "token_version" in keys and row["token_version"] else 1,
        }

    def set_document_cloud_refs(self, doc_uid: str, tg_primary_file_id: str, tg_backup_file_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE documents SET tg_primary_file_id = ?, tg_backup_file_id = ? WHERE doc_uid = ?",
                (tg_primary_file_id or "", tg_backup_file_id or "", doc_uid),
            )
        self._cache_invalidate("docs:", "cust_boot:")

    def replace_document_content(
        self,
        customer_id: int,
        doc_uid: str,
        *,
        ext: str,
        original_name: str,
        size_bytes: int,
        title: str | None = None,
        category: str | None = None,
        sub_category: str | None = None,
    ) -> dict[str, Any] | None:
        """Overwrite stored file metadata in-place and bump version cleanly."""
        cid = int(customer_id)
        doc = self.get_document_for_customer(cid, doc_uid)
        if not doc:
            return None
        safe_orig = sanitize_filename(original_name or doc["original_name"])
        stored_name = f"{doc['doc_uid']}{ext}"
        new_title = sanitize_plain_text(title, max_len=120) if (title and title.strip()) else doc["title"]
        new_cat = sanitize_plain_text(category, max_len=40) if (category and category.strip()) else doc["category"]
        new_sub = sanitize_plain_text(sub_category, max_len=40) if sub_category is not None else doc.get("sub_category", "")
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE documents
                SET title = ?, category = ?, sub_category = ?, original_name = ?, stored_name = ?, ext = ?,
                    size_bytes = ?, version_num = COALESCE(version_num, 1) + 1
                WHERE customer_id = ? AND doc_uid = ?
                """,
                (new_title, new_cat, new_sub, safe_orig, stored_name, ext, int(size_bytes), cid, doc["doc_uid"]),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust_boot:{cid}", f"docs:{cid}")
        return self.get_document_for_customer(cid, doc["doc_uid"])

    # ── Encrypted Personal Notes & To-Do Tasks ─────────────────────────────

    def list_workspace_items(self, customer_id: int) -> list[dict[str, Any]]:
        cid = int(customer_id)
        ctx = f"ws:{cid}"
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM customer_workspace_items WHERE customer_id = ? ORDER BY updated_at DESC, id DESC",
                (cid,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append(
                {
                    "item_uid": str(r["item_uid"]),
                    "kind": str(r["kind"]),
                    "title": self._dec_pii(str(r["title_enc"] or ""), ctx),
                    "body": self._dec_pii(str(r["body_enc"] or ""), ctx),
                    "is_done": bool(r["is_done"]),
                    "due_date": str(r["due_date"] or ""),
                    "updated_at": str(r["updated_at"]),
                    "created_at": str(r["created_at"]),
                }
            )
        return out

    def upsert_workspace_item(
        self,
        customer_id: int,
        *,
        item_uid: str = "",
        kind: str = "note",
        title: str = "",
        body: str = "",
        is_done: bool = False,
        due_date: str = "",
    ) -> dict[str, Any]:
        cid = int(customer_id)
        clean_kind = "todo" if str(kind).strip().lower() == "todo" else "note"
        clean_title = sanitize_plain_text(title, max_len=160)
        if not clean_title:
            raise ValueError("Title cannot be empty.")
        clean_body = sanitize_plain_text(body, max_len=4000)
        clean_due = sanitize_plain_text(due_date, max_len=24)
        now = utc_now_iso()
        ctx = f"ws:{cid}"
        uid = sanitize_plain_text(item_uid, max_len=40).upper() or f"WS-{secrets.token_hex(5).upper()}"
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM customer_workspace_items WHERE customer_id = ? AND item_uid = ?",
                (cid, uid),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE customer_workspace_items
                    SET kind = ?, title_enc = ?, body_enc = ?, is_done = ?, due_date = ?, updated_at = ?
                    WHERE customer_id = ? AND item_uid = ?
                    """,
                    (clean_kind, self._enc_pii(clean_title, ctx), self._enc_pii(clean_body, ctx), 1 if is_done else 0, clean_due, now, cid, uid),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO customer_workspace_items
                    (customer_id, item_uid, kind, title_enc, body_enc, is_done, due_date, updated_at, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (cid, uid, clean_kind, self._enc_pii(clean_title, ctx), self._enc_pii(clean_body, ctx), 1 if is_done else 0, clean_due, now, now),
                )
        self._cache_invalidate(f"cust_boot:{cid}")
        return {
            "item_uid": uid,
            "kind": clean_kind,
            "title": clean_title,
            "body": clean_body,
            "is_done": bool(is_done),
            "due_date": clean_due,
            "updated_at": now,
        }

    def delete_workspace_item(self, customer_id: int, item_uid: str) -> bool:
        cid = int(customer_id)
        uid = sanitize_plain_text(item_uid, max_len=40).upper()
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM customer_workspace_items WHERE customer_id = ? AND item_uid = ?",
                (cid, uid),
            )
        self._cache_invalidate(f"cust_boot:{cid}")
        return cur.rowcount > 0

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
        father_name: str | None = None,
        mother_name: str | None = None,
        tier: str | None = None,
        custom_fields: list[dict[str, str]] | None = None,
        profile_order: list[str] | None = None,
        new_password: str | None = None,
    ) -> dict[str, Any] | None:
        cid = int(customer_id)
        current = self.get_customer_public(cid)
        if not current:
            return None
        uid = validate_username(user_id) if (user_id is not None and user_id.strip()) else current["user_id"]
        fname = sanitize_plain_text(full_name, max_len=120) if (full_name is not None and full_name.strip()) else current["full_name"]
        ph = sanitize_plain_text(phone, max_len=40) if phone is not None else current["phone"]
        em = sanitize_plain_text(email, max_len=120) if email is not None else current["email"]
        addr = sanitize_plain_text(address, max_len=240) if address is not None else current["address"]
        dbv = sanitize_plain_text(dob, max_len=24) if dob is not None else current["dob"]
        bg = sanitize_plain_text(blood_group, max_len=16) if blood_group is not None else current["blood_group"]
        fn_p = sanitize_plain_text(father_name, max_len=120) if father_name is not None else current.get("father_name", "")
        mn_p = sanitize_plain_text(mother_name, max_len=120) if mother_name is not None else current.get("mother_name", "")
        tr = sanitize_plain_text(tier, max_len=40) if (tier is not None and tier.strip()) else current["tier"]
        cf = validate_custom_fields(custom_fields) if custom_fields is not None else current.get("custom_fields", [])
        po = self._clean_profile_order(profile_order) if profile_order is not None else current.get("profile_order", [])

        ctx = f"cust:{cid}"
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE customers
                SET user_id = ?, full_name = ?, phone = ?, email = ?, address = ?, dob = ?, blood_group = ?,
                    father_name_enc = ?, mother_name_enc = ?, profile_order_json = ?, tier = ?, custom_fields_json = ?
                WHERE id = ?
                """,
                (
                    uid,
                    fname,
                    self._enc_pii(ph, ctx),
                    self._enc_pii(em, ctx),
                    self._enc_pii(addr, ctx),
                    self._enc_pii(dbv, ctx),
                    self._enc_pii(bg, ctx),
                    self._enc_pii(fn_p, ctx),
                    self._enc_pii(mn_p, ctx),
                    json.dumps(po, ensure_ascii=False) if po else "[]",
                    tr,
                    self._enc_pii(json.dumps(cf, ensure_ascii=False), ctx) if cf else "",
                    cid,
                ),
            )
            if new_password:
                conn.execute(
                    "UPDATE customers SET password_hash = ?, token_version = COALESCE(token_version, 1) + 1 WHERE id = ?",
                    (hash_password(new_password), cid),
                )
        self._cache_invalidate("admin_boot", "customers_list", f"cust:{cid}", f"cust_boot:{cid}")
        return self.get_customer_public(cid)

    def list_categories(self) -> list[str]:
        cached = self._cache_get("categories")
        if cached is not None:
            return cached
        with self._connect() as conn:
            rows = conn.execute("SELECT name FROM categories ORDER BY id ASC").fetchall()
        return self._cache_set("categories", [str(r["name"]) for r in rows])

    def add_category(self, name: str) -> str:
        clean = validate_category_name(name)
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO categories (name, parent_name, created_at) VALUES (?, '', ?)",
                (clean, utc_now_iso()),
            )
        self._cache_invalidate("categories", "admin_boot", "cust_boot:")
        return clean

    def delete_category(self, name: str) -> bool:
        clean = sanitize_plain_text(name, max_len=40)
        if clean.lower() == "general":
            raise ValueError("Default 'General' category cannot be deleted.")
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM categories WHERE LOWER(name) = LOWER(?)", (clean,))
        self._cache_invalidate("categories", "admin_boot", "cust_boot:")
        return cur.rowcount > 0

    def list_all_categories_union(self) -> list[str]:
        """Collect global + all customer categories so ADMIN-2 can add sub-categories inside any of them."""
        seen: dict[str, str] = {}
        with self._connect() as conn:
            for sql in (
                "SELECT name FROM categories ORDER BY id ASC",
                "SELECT name FROM customer_categories ORDER BY id ASC",
                "SELECT category_name AS name FROM sub_categories ORDER BY id ASC",
            ):
                for r in conn.execute(sql).fetchall():
                    n = str(r["name"] or "").strip()
                    if n and n.lower() not in seen:
                        seen[n.lower()] = n
        return list(seen.values())

    def list_sub_categories_map(self) -> dict[str, list[str]]:
        cached = self._cache_get("sub_cats_map")
        if cached is not None:
            return cached
        out: dict[str, list[str]] = {}
        with self._connect() as conn:
            rows = conn.execute("SELECT category_name, name FROM sub_categories ORDER BY id ASC").fetchall()
        for r in rows:
            cat = str(r["category_name"] or "").strip()
            sub = str(r["name"] or "").strip()
            if cat and sub:
                out.setdefault(cat, []).append(sub)
        return self._cache_set("sub_cats_map", out)

    def add_sub_category(self, category_name: str, sub_name: str) -> dict[str, list[str]]:
        cat_clean = validate_category_name(category_name)
        sub_clean = validate_category_name(sub_name)
        with self._connect() as conn:
            # Reuse canonical casing of parent category if already present
            row = conn.execute(
                "SELECT name FROM categories WHERE LOWER(name) = LOWER(?)",
                (cat_clean,),
            ).fetchone()
            if not row:
                row = conn.execute(
                    "SELECT name FROM customer_categories WHERE LOWER(name) = LOWER(?) LIMIT 1",
                    (cat_clean,),
                ).fetchone()
            canonical_cat = str(row["name"]) if row else cat_clean
            existing = conn.execute(
                "SELECT id FROM sub_categories WHERE LOWER(category_name) = LOWER(?) AND LOWER(name) = LOWER(?)",
                (canonical_cat, sub_clean),
            ).fetchone()
            if not existing:
                conn.execute(
                    "INSERT INTO sub_categories (category_name, name, created_at) VALUES (?, ?, ?)",
                    (canonical_cat, sub_clean, utc_now_iso()),
                )
        self._cache_invalidate("sub_cats_map", "admin_boot", "cust_boot:", "cust_cats:")
        return self.list_sub_categories_map()

    def delete_sub_category(self, category_name: str, sub_name: str) -> dict[str, list[str]]:
        cat_clean = sanitize_plain_text(category_name, max_len=40)
        sub_clean = sanitize_plain_text(sub_name, max_len=40)
        if not cat_clean or not sub_clean:
            raise ValueError("Category and Sub-Category name are required.")
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM sub_categories WHERE LOWER(category_name) = LOWER(?) AND LOWER(name) = LOWER(?)",
                (cat_clean, sub_clean),
            )
            if cur.rowcount == 0:
                raise ValueError(f"Sub-category '{sub_clean}' not found in '{cat_clean}'.")
        self._cache_invalidate("sub_cats_map", "admin_boot", "cust_boot:", "cust_cats:")
        return self.list_sub_categories_map()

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
            cid = int(row["customer_id"])
            new_title = sanitize_plain_text(title, max_len=120) if (title is not None and title.strip()) else row["title"]
            new_cat = sanitize_plain_text(category, max_len=40) if (category is not None and category.strip()) else row["category"]
            if new_cat:
                self._seed_customer_categories_conn(conn, cid)
                existing_cat = conn.execute(
                    "SELECT name FROM customer_categories WHERE customer_id = ? AND LOWER(name) = LOWER(?)",
                    (cid, new_cat),
                ).fetchone()
                if existing_cat:
                    new_cat = str(existing_cat["name"])
                else:
                    conn.execute(
                        "INSERT OR IGNORE INTO customer_categories (customer_id, name, created_at) VALUES (?, ?, ?)",
                        (cid, new_cat, utc_now_iso()),
                    )
            new_sub = sanitize_plain_text(sub_category, max_len=40) if sub_category is not None else row["sub_category"]
            new_issue = sanitize_plain_text(issue_date, max_len=20) if issue_date is not None else row["issue_date"]
            new_exp = sanitize_plain_text(expiry_date, max_len=20) if expiry_date is not None else row["expiry_date"]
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
            self._cache_invalidate("docs:", "cust_boot:", f"cust_cats:{int(updated['customer_id'])}")
        return self._doc_dict(updated) if updated else None

    def set_customer_photo(self, customer_id: int, photo_base64: str) -> None:
        cid = int(customer_id)
        ctx = f"cust:{cid}"
        enc_photo = self._enc_pii((photo_base64 or "").strip(), ctx) if (photo_base64 or "").strip() else ""
        with self._connect() as conn:
            conn.execute(
                "UPDATE customers SET photo_base64 = ? WHERE id = ?",
                (enc_photo, cid),
            )
        self._cache_invalidate("admin_boot", "customers_list", f"cust:{cid}", f"cust_boot:{cid}")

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
        clean = sanitize_plain_text(title, max_len=160)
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
                (customer_id, clean, sanitize_plain_text(due_date, max_len=20), base, disc, float(gst_pct or 0.0), total_payable, utc_now_iso()),
            )
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
        self._cache_invalidate("admin_boot", "cust_boot:", "ledger:")
        return dict(row)

    def complete_task(self, task_id: int, status: str = "completed") -> bool:
        with self._connect() as conn:
            cur = conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (sanitize_plain_text(status, max_len=24), int(task_id)))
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
                (customer_id, float(amount), sanitize_plain_text(note, max_len=160), sanitize_plain_text(paid_date, max_len=20), utc_now_iso()),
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

    def _public_customer_dict(self, row: sqlite3.Row, *, include_photo: bool = True) -> dict[str, Any]:
        cid = int(row["id"])
        ctx = f"cust:{cid}"
        keys = row.keys()
        raw_cf = self._dec_pii(str(row["custom_fields_json"] or ""), ctx) if "custom_fields_json" in keys else ""
        try:
            custom_fields = json.loads(raw_cf) if raw_cf else []
            if not isinstance(custom_fields, list):
                custom_fields = []
        except Exception:
            custom_fields = []
        father_val = self._dec_pii(str(row["father_name_enc"] or ""), ctx) if "father_name_enc" in keys else ""
        if not father_val:
            father_val = self._fallback_relation_from_cf(custom_fields, ("father", "father name", "fathers name", "father s name", "s o"))
        mother_val = self._dec_pii(str(row["mother_name_enc"] or ""), ctx) if "mother_name_enc" in keys else ""
        if not mother_val:
            mother_val = self._fallback_relation_from_cf(custom_fields, ("mother", "mother name", "mothers name", "mother s name", "m o"))
        raw_order = str(row["profile_order_json"] or "") if "profile_order_json" in keys else ""
        try:
            profile_order = self._clean_profile_order(json.loads(raw_order)) if raw_order else []
        except Exception:
            profile_order = []
        photo_val = ""
        if include_photo and "photo_base64" in keys and row["photo_base64"]:
            photo_val = self._dec_pii(str(row["photo_base64"]), ctx)
        return {
            "id": cid,
            "user_id": row["user_id"],
            "full_name": row["full_name"],
            "father_name": father_val,
            "mother_name": mother_val,
            "phone": self._dec_pii(str(row["phone"] or ""), ctx),
            "email": self._dec_pii(str(row["email"] or ""), ctx),
            "address": self._dec_pii(str(row["address"] or ""), ctx),
            "dob": self._dec_pii(str(row["dob"] or ""), ctx),
            "blood_group": self._dec_pii(str(row["blood_group"] or ""), ctx),
            "tier": row["tier"] or "VERIFIED MEMBER",
            "profile_order": profile_order,
            "custom_fields": custom_fields,
            "photo_base64": photo_val,
            "token_version": int(row["token_version"]) if "token_version" in keys and row["token_version"] else 1,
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
