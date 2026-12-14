"""SQLite persistence layer for Customer Desk v2:
- Customers with auto-generated sequential IDs (CUST-0001...), profile photo path
- Dashboard aggregate KPIs & Calendar date queries (due tasks + payments by date)
- Instant search by ID, name, phone, task, or document
- Documents + immutable version history (v1, v2, v3...) + metadata editing + availability checklist
- Tasks with status tracking, due dates, fee & discount
- Multi-date Payments (Paise) with per-payment discount & chronological running balance
- Unified chronological history log
"""

from __future__ import annotations

import os
import secrets
import sqlite3
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DOC_CHECKLIST = [
    "Aadhaar Card",
    "PAN Card",
    "Passport Photo",
    "Signature",
    "Bank Passbook",
    "Income Certificate",
    "Caste Certificate",
    "Domicile / Residence",
    "Marksheet / Education",
    "Voter ID / DL",
]

CHECKLIST_PROFILES: dict[str, list[str]] = {
    "General": DEFAULT_DOC_CHECKLIST,
    "Student": [
        "Aadhaar Card",
        "Passport Photo",
        "Signature",
        "Marksheet / Education",
        "Transfer / TC",
        "Income Certificate",
        "Caste Certificate",
        "Domicile / Residence",
        "Bank Passbook",
        "Admission Form",
    ],
    "Job / Exam": [
        "Aadhaar Card",
        "PAN Card",
        "Passport Photo",
        "Signature",
        "Marksheet / Education",
        "Caste Certificate",
        "Domicile / Residence",
        "Resume / CV",
        "Experience Certificate",
        "Voter ID / DL",
    ],
    "Farmer": [
        "Aadhaar Card",
        "Bank Passbook",
        "Passport Photo",
        "Land Record / Khatauni",
        "Ration Card",
        "Income Certificate",
        "Domicile / Residence",
        "Mobile Link Proof",
    ],
    "Business": [
        "Aadhaar Card",
        "PAN Card",
        "Passport Photo",
        "Signature",
        "Bank Passbook",
        "Udyam / MSME",
        "GST Certificate",
        "Shop Act / Gumasta",
        "Electricity Bill",
    ],
}

SERVICE_TEMPLATES: dict[str, dict[str, Any]] = {
    "Custom / General": {"category": "General", "fee": 0.0, "due_days": 2, "portal": "", "docs": []},
    "PAN Card Apply / Correction": {"category": "PAN / Aadhaar Service", "fee": 250.0, "due_days": 3, "portal": "NSDL / UTIITSL", "docs": ["Aadhaar Card", "Passport Photo", "Signature"]},
    "Aadhaar Update / Print": {"category": "PAN / Aadhaar Service", "fee": 100.0, "due_days": 1, "portal": "myAadhaar (UIDAI)", "docs": ["Aadhaar Card"]},
    "Income Certificate": {"category": "Certificate Apply", "fee": 150.0, "due_days": 5, "portal": "RTPS / e-District", "docs": ["Aadhaar Card", "Passport Photo", "Ration Card"]},
    "Caste Certificate": {"category": "Certificate Apply", "fee": 150.0, "due_days": 5, "portal": "RTPS / e-District", "docs": ["Aadhaar Card", "Passport Photo", "Domicile / Residence"]},
    "Domicile / Residence": {"category": "Certificate Apply", "fee": 150.0, "due_days": 5, "portal": "RTPS / e-District", "docs": ["Aadhaar Card", "Passport Photo"]},
    "Passport Application": {"category": "Form Filling", "fee": 500.0, "due_days": 3, "portal": "Passport Seva", "docs": ["Aadhaar Card", "PAN Card", "Marksheet / Education"]},
    "Driving License / Parivahan": {"category": "Form Filling", "fee": 350.0, "due_days": 3, "portal": "Parivahan Sewa", "docs": ["Aadhaar Card", "Passport Photo", "Signature", "Marksheet / Education"]},
    "Scholarship / Exam Form": {"category": "Form Filling", "fee": 200.0, "due_days": 2, "portal": "State Portal / NTA", "docs": ["Aadhaar Card", "Passport Photo", "Signature", "Marksheet / Education", "Bank Passbook"]},
    "Print & Scan Job": {"category": "Print & Scan", "fee": 50.0, "due_days": 0, "portal": "Local Desk", "docs": []},
}

TASK_STATUSES = ["Pending", "In Progress", "Completed", "Delivered", "Cancelled"]
PAYMENT_MODES = ["Cash", "UPI", "Card", "Bank Transfer", "Other"]


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d")


class Database:
    """Thread-safe SQLite store for Customer Desk."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        if data_dir is None:
            env_dir = os.environ.get("CUSTOMER_DESK_DATA")
            if env_dir:
                base = Path(env_dir)
            elif sys.platform == "win32":
                local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
                base = Path(local_app) / "CustomerDesk"
            else:
                base = Path.home() / ".local" / "share" / "customer-desk"
        else:
            base = Path(data_dir)
        self.data_dir = base
        self.vault_dir = self.data_dir / "vault"
        self.db_path = self.data_dir / "customer_desk.db"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _ensure_column(self, conn: sqlite3.Connection, table: str, column: str, col_def: str) -> None:
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS customers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_code TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL DEFAULT '',
                    email TEXT NOT NULL DEFAULT '',
                    address TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    photo_path TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'Other',
                    current_version INTEGER NOT NULL DEFAULT 1,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS document_versions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                    version_num INTEGER NOT NULL,
                    file_path TEXT NOT NULL,
                    original_name TEXT NOT NULL,
                    file_format TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    action_note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    UNIQUE(document_id, version_num)
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'General',
                    status TEXT NOT NULL DEFAULT 'Pending',
                    fee_amount REAL NOT NULL DEFAULT 0.0,
                    discount_amount REAL NOT NULL DEFAULT 0.0,
                    due_date TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
                    amount REAL NOT NULL,
                    discount REAL NOT NULL DEFAULT 0.0,
                    mode TEXT NOT NULL DEFAULT 'Cash',
                    note TEXT NOT NULL DEFAULT '',
                    paid_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS history_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS customer_links (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    related_customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    relation TEXT NOT NULL DEFAULT 'Family',
                    created_at TEXT NOT NULL,
                    UNIQUE(customer_id, related_customer_id)
                );

                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS print_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                    doc_title TEXT NOT NULL,
                    color_mode TEXT NOT NULL DEFAULT 'Color',
                    pages INTEGER NOT NULL DEFAULT 1,
                    cost REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_customers_code ON customers(customer_code);
                CREATE INDEX IF NOT EXISTS idx_customers_name ON customers(name);
                CREATE INDEX IF NOT EXISTS idx_docs_cust ON documents(customer_id);
                CREATE INDEX IF NOT EXISTS idx_tasks_cust ON tasks(customer_id);
                CREATE INDEX IF NOT EXISTS idx_pay_cust ON payments(customer_id);
                CREATE INDEX IF NOT EXISTS idx_hist_cust ON history_logs(customer_id);
                """
            )
            # Safe migrations for existing databases
            self._ensure_column(conn, "customers", "photo_path", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "customers", "checklist_profile", "TEXT NOT NULL DEFAULT 'General'")
            self._ensure_column(conn, "documents", "deleted_at", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "documents", "expiry_date", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "documents", "sync_uid", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "tasks", "discount_amount", "REAL NOT NULL DEFAULT 0.0")
            self._ensure_column(conn, "tasks", "portal_name", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "tasks", "ref_number", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "tasks", "sync_uid", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "payments", "discount", "REAL NOT NULL DEFAULT 0.0")
            self._ensure_column(conn, "payments", "sync_uid", "TEXT NOT NULL DEFAULT ''")

            for tbl in ("documents", "tasks", "payments"):
                rows = conn.execute(f"SELECT id FROM {tbl} WHERE COALESCE(sync_uid, '') = ''").fetchall()
                for r in rows:
                    conn.execute(f"UPDATE {tbl} SET sync_uid = ? WHERE id = ?", (uuid.uuid4().hex, r["id"]))

    def _log(self, conn: sqlite3.Connection, customer_id: int, event_type: str, summary: str, details: str = "") -> None:
        conn.execute(
            "INSERT INTO history_logs (customer_id, event_type, summary, details, created_at) VALUES (?, ?, ?, ?, ?)",
            (customer_id, event_type, summary, details, now_iso()),
        )

    def _next_customer_code(self, conn: sqlite3.Connection) -> str:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        while True:
            token = "".join(secrets.choice(alphabet) for _ in range(6))
            code = f"CUST-{token}"
            exists = conn.execute("SELECT 1 FROM customers WHERE customer_code = ?", (code,)).fetchone()
            if not exists:
                return code

    # ---------------- Dashboard & Calendar ----------------

    def get_dashboard_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            cust_cnt = int(conn.execute("SELECT COUNT(*) AS c FROM customers").fetchone()["c"])
            doc_cnt = int(conn.execute("SELECT COUNT(*) AS c FROM documents WHERE COALESCE(deleted_at, '') = ''").fetchone()["c"])
            task_row = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status IN ('Pending','In Progress') THEN 1 ELSE 0 END), 0) AS due_tasks,
                    COALESCE(SUM(CASE WHEN status IN ('Completed','Delivered') THEN 1 ELSE 0 END), 0) AS done_tasks,
                    COALESCE(SUM(CASE WHEN status != 'Cancelled' THEN fee_amount ELSE 0 END), 0.0) AS gross_fee,
                    COALESCE(SUM(CASE WHEN status != 'Cancelled' THEN discount_amount ELSE 0 END), 0.0) AS task_disc
                FROM tasks
                """
            ).fetchone()
            pay_row = conn.execute(
                "SELECT COALESCE(SUM(amount), 0.0) AS paid, COALESCE(SUM(discount), 0.0) AS pay_disc FROM payments"
            ).fetchone()
            total_billed = float(task_row["gross_fee"])
            total_discount = float(task_row["task_disc"]) + float(pay_row["pay_disc"])
            total_paid = float(pay_row["paid"])
            total_due = max(0.0, total_billed - total_discount - total_paid)
            return {
                "customers": cust_cnt,
                "documents": doc_cnt,
                "due_tasks": int(task_row["due_tasks"]),
                "done_tasks": int(task_row["done_tasks"]),
                "total_billed": total_billed,
                "total_discount": total_discount,
                "total_paid": total_paid,
                "total_due": total_due,
            }

    def get_calendar_events_map(self) -> dict[str, dict[str, int]]:
        """Return { 'YYYY-MM-DD': {'due_tasks': N, 'done_tasks': N, 'payments': N} } for calendar markers."""
        events: dict[str, dict[str, int]] = {}
        with self._connect() as conn:
            for r in conn.execute("SELECT due_date, status FROM tasks WHERE due_date != ''").fetchall():
                d = str(r["due_date"])[:10]
                if len(d) != 10:
                    continue
                bucket = events.setdefault(d, {"due_tasks": 0, "done_tasks": 0, "payments": 0})
                if r["status"] in ("Pending", "In Progress"):
                    bucket["due_tasks"] += 1
                elif r["status"] in ("Completed", "Delivered"):
                    bucket["done_tasks"] += 1
            for r in conn.execute("SELECT substr(paid_at, 1, 10) AS pdate FROM payments").fetchall():
                d = str(r["pdate"])
                if len(d) != 10:
                    continue
                bucket = events.setdefault(d, {"due_tasks": 0, "done_tasks": 0, "payments": 0})
                bucket["payments"] += 1
        return events

    def get_day_activity(self, date_str: str) -> dict[str, list[dict[str, Any]]]:
        """Return tasks due on `date_str` and payments received on `date_str`."""
        d = date_str[:10]
        with self._connect() as conn:
            tasks = conn.execute(
                """
                SELECT t.*, c.customer_code, c.name AS customer_name
                FROM tasks t
                JOIN customers c ON c.id = t.customer_id
                WHERE substr(t.due_date, 1, 10) = ?
                ORDER BY CASE t.status WHEN 'Pending' THEN 0 WHEN 'In Progress' THEN 1 ELSE 2 END, t.id DESC
                """,
                (d,),
            ).fetchall()
            payments = conn.execute(
                """
                SELECT p.*, c.customer_code, c.name AS customer_name
                FROM payments p
                JOIN customers c ON c.id = p.customer_id
                WHERE substr(p.paid_at, 1, 10) = ?
                ORDER BY p.paid_at DESC, p.id DESC
                """,
                (d,),
            ).fetchall()
            return {"tasks": [dict(r) for r in tasks], "payments": [dict(r) for r in payments]}

    def get_upcoming_pending_task_counts(self) -> list[dict[str, Any]]:
        """Return anonymous date-wise pending task counts ordered by date (no customer names)."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    CASE WHEN due_date = '' THEN 'No Due Date' ELSE substr(due_date, 1, 10) END AS ddate,
                    SUM(CASE WHEN status = 'Pending' THEN 1 ELSE 0 END) AS pending_cnt,
                    SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END) AS in_progress_cnt,
                    COUNT(*) AS total_open
                FROM tasks
                WHERE status IN ('Pending', 'In Progress')
                GROUP BY ddate
                ORDER BY CASE WHEN ddate = 'No Due Date' THEN '9999-99-99' ELSE ddate END ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_expiring_tasks(self, days_ahead: int = 3, ref_date: str | None = None) -> list[dict[str, Any]]:
        """Return open tasks expiring within `days_ahead` days (plus overdue), ordered soonest first."""
        base_str = (ref_date or today_iso())[:10]
        base_dt = datetime.strptime(base_str, "%Y-%m-%d").date()
        cutoff_str = (base_dt + timedelta(days=days_ahead)).strftime("%Y-%m-%d")
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT t.*, c.customer_code, c.name AS customer_name
                FROM tasks t
                JOIN customers c ON c.id = t.customer_id
                WHERE t.status IN ('Pending', 'In Progress')
                  AND t.due_date != ''
                  AND substr(t.due_date, 1, 10) <= ?
                ORDER BY substr(t.due_date, 1, 10) ASC, t.id ASC
                """,
                (cutoff_str,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                due_dt = datetime.strptime(str(d["due_date"])[:10], "%Y-%m-%d").date()
                d["days_left"] = (due_dt - base_dt).days
            except ValueError:
                d["days_left"] = 999
            out.append(d)
        return out

    def get_day_anonymous_summary(self, date_str: str) -> dict[str, Any]:
        """Return privacy-safe counts and totals for a specific date (no customer names)."""
        d = date_str[:10]
        with self._connect() as conn:
            trow = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status IN ('Pending','In Progress') THEN 1 ELSE 0 END), 0) AS due_tasks,
                    COALESCE(SUM(CASE WHEN status IN ('Completed','Delivered') THEN 1 ELSE 0 END), 0) AS done_tasks
                FROM tasks
                WHERE substr(due_date, 1, 10) = ?
                """,
                (d,),
            ).fetchone()
            prow = conn.execute(
                """
                SELECT
                    COUNT(*) AS pay_count,
                    COALESCE(SUM(amount), 0.0) AS pay_total
                FROM payments
                WHERE substr(paid_at, 1, 10) = ?
                """,
                (d,),
            ).fetchone()
            return {
                "date": d,
                "due_tasks": int(trow["due_tasks"]),
                "done_tasks": int(trow["done_tasks"]),
                "pay_count": int(prow["pay_count"]),
                "pay_total": float(prow["pay_total"]),
            }

    def list_pending_tasks_global(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT t.*, c.customer_code, c.name AS customer_name, c.phone AS customer_phone
                FROM tasks t
                JOIN customers c ON c.id = t.customer_id
                WHERE t.status IN ('Pending', 'In Progress')
                ORDER BY CASE WHEN t.due_date = '' THEN '9999-99-99' ELSE t.due_date END ASC, t.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ---------------- Customers ----------------

    def create_customer(
        self,
        name: str,
        phone: str = "",
        email: str = "",
        address: str = "",
        notes: str = "",
        photo_path: str = "",
    ) -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Customer name cannot be empty.")
        ts = now_iso()
        with self._connect() as conn:
            code = self._next_customer_code(conn)
            cur = conn.execute(
                """
                INSERT INTO customers (customer_code, name, phone, email, address, notes, photo_path, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (code, clean_name, phone.strip(), email.strip(), address.strip(), notes.strip(), photo_path.strip(), ts, ts),
            )
            cid = int(cur.lastrowid)
            self._log(conn, cid, "customer", f"Customer registered: {clean_name} ({code})", phone.strip())
        return self.get_customer(cid)  # type: ignore[return-value]

    def update_customer(
        self,
        customer_id: int,
        name: str,
        phone: str = "",
        email: str = "",
        address: str = "",
        notes: str = "",
        photo_path: str | None = None,
    ) -> None:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Customer name cannot be empty.")
        with self._connect() as conn:
            if photo_path is None:
                conn.execute(
                    """
                    UPDATE customers
                    SET name = ?, phone = ?, email = ?, address = ?, notes = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (clean_name, phone.strip(), email.strip(), address.strip(), notes.strip(), now_iso(), customer_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE customers
                    SET name = ?, phone = ?, email = ?, address = ?, notes = ?, photo_path = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        clean_name,
                        phone.strip(),
                        email.strip(),
                        address.strip(),
                        notes.strip(),
                        photo_path.strip(),
                        now_iso(),
                        customer_id,
                    ),
                )
            self._log(conn, customer_id, "customer", f"Profile updated: {clean_name}", "")

    def set_customer_photo(self, customer_id: int, photo_path: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE customers SET photo_path = ?, updated_at = ? WHERE id = ?",
                (photo_path.strip(), now_iso(), customer_id),
            )
            self._log(conn, customer_id, "customer", "Profile photo updated", Path(photo_path).name)

    def get_customer(self, customer_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
            return dict(row) if row else None

    def get_customer_by_code(self, code: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM customers WHERE UPPER(customer_code) = UPPER(?)",
                (code.strip(),),
            ).fetchone()
            return dict(row) if row else None

    def search_customers(self, query: str = "") -> list[dict[str, Any]]:
        q = query.strip()
        with self._connect() as conn:
            base_select = """
                SELECT DISTINCT c.*,
                    (SELECT COUNT(*) FROM documents d WHERE d.customer_id = c.id AND COALESCE(d.deleted_at, '') = '') AS doc_count,
                    (SELECT COUNT(*) FROM tasks t WHERE t.customer_id = c.id AND t.status IN ('Pending','In Progress')) AS open_tasks,
                    (SELECT COUNT(*) FROM tasks t WHERE t.customer_id = c.id AND t.status IN ('Completed','Delivered')) AS done_tasks,
                    (SELECT COALESCE(SUM(t.fee_amount), 0) FROM tasks t WHERE t.customer_id = c.id AND t.status != 'Cancelled') AS total_fee,
                    (SELECT COALESCE(SUM(t.discount_amount), 0) FROM tasks t WHERE t.customer_id = c.id AND t.status != 'Cancelled') AS task_discount,
                    (SELECT COALESCE(SUM(p.amount), 0) FROM payments p WHERE p.customer_id = c.id) AS total_paid,
                    (SELECT COALESCE(SUM(p.discount), 0) FROM payments p WHERE p.customer_id = c.id) AS pay_discount
                FROM customers c
            """
            if not q:
                rows = conn.execute(base_select + " ORDER BY c.updated_at DESC, c.id DESC").fetchall()
            else:
                like = f"%{q}%"
                rows = conn.execute(
                    base_select
                    + """
                    LEFT JOIN documents d ON d.customer_id = c.id
                    LEFT JOIN tasks t ON t.customer_id = c.id
                    WHERE UPPER(c.customer_code) LIKE UPPER(?)
                       OR LOWER(c.name) LIKE LOWER(?)
                       OR c.phone LIKE ?
                       OR LOWER(c.email) LIKE LOWER(?)
                       OR LOWER(d.title) LIKE LOWER(?)
                       OR LOWER(d.category) LIKE LOWER(?)
                       OR LOWER(t.title) LIKE LOWER(?)
                    ORDER BY
                        CASE WHEN UPPER(c.customer_code) = UPPER(?) THEN 0
                             WHEN LOWER(c.name) = LOWER(?) THEN 1
                             WHEN LOWER(c.name) LIKE LOWER(?) THEN 2
                             ELSE 3 END,
                        c.updated_at DESC, c.id DESC
                    """,
                    (like, like, like, like, like, like, like, q, q, f"{q}%"),
                ).fetchall()
            return [dict(r) for r in rows]

    # ---------------- Documents & Versions ----------------

    def create_document(
        self,
        customer_id: int,
        title: str,
        category: str,
        file_path: str,
        original_name: str,
        file_format: str,
        size_bytes: int,
        width: int = 0,
        height: int = 0,
        notes: str = "",
    ) -> dict[str, Any]:
        ts = now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO documents (customer_id, title, category, current_version, notes, sync_uid, created_at, updated_at)
                VALUES (?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (customer_id, title.strip(), category.strip() or "Other", notes.strip(), uuid.uuid4().hex, ts, ts),
            )
            doc_id = int(cur.lastrowid)
            conn.execute(
                """
                INSERT INTO document_versions
                (document_id, version_num, file_path, original_name, file_format, size_bytes, width, height, action_note, created_at)
                VALUES (?, 1, ?, ?, ?, ?, ?, ?, 'Initial upload (v1)', ?)
                """,
                (doc_id, file_path, original_name, file_format.upper(), int(size_bytes), int(width), int(height), ts),
            )
            conn.execute("UPDATE customers SET updated_at = ? WHERE id = ?", (ts, customer_id))
            kb = max(1, round(size_bytes / 1024.0))
            self._log(
                conn,
                customer_id,
                "document",
                f"Document added: {title.strip()} [{category.strip()}] (v1)",
                f"{file_format.upper()} • {kb} KB",
            )
        return self.get_document(doc_id)  # type: ignore[return-value]

    def update_document_metadata(self, document_id: int, title: str, category: str, notes: str = "") -> None:
        ts = now_iso()
        with self._connect() as conn:
            doc = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
            if not doc:
                return
            conn.execute(
                "UPDATE documents SET title = ?, category = ?, notes = ?, updated_at = ? WHERE id = ?",
                (title.strip(), category.strip() or "Other", notes.strip(), ts, document_id),
            )
            self._log(
                conn,
                int(doc["customer_id"]),
                "document",
                f"Document info edited: {title.strip()} [{category.strip()}]",
                notes.strip(),
            )

    def add_document_version(
        self,
        document_id: int,
        file_path: str,
        original_name: str,
        file_format: str,
        size_bytes: int,
        width: int,
        height: int,
        action_note: str,
    ) -> dict[str, Any]:
        ts = now_iso()
        with self._connect() as conn:
            doc = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
            if not doc:
                raise ValueError(f"Document {document_id} not found")
            next_ver = int(doc["current_version"]) + 1
            conn.execute(
                """
                INSERT INTO document_versions
                (document_id, version_num, file_path, original_name, file_format, size_bytes, width, height, action_note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document_id,
                    next_ver,
                    file_path,
                    original_name,
                    file_format.upper(),
                    int(size_bytes),
                    int(width),
                    int(height),
                    action_note.strip() or f"Saved v{next_ver}",
                    ts,
                ),
            )
            conn.execute(
                "UPDATE documents SET current_version = ?, updated_at = ? WHERE id = ?",
                (next_ver, ts, document_id),
            )
            conn.execute("UPDATE customers SET updated_at = ? WHERE id = ?", (ts, doc["customer_id"]))
            kb = round(size_bytes / 1024.0, 1)
            self._log(
                conn,
                int(doc["customer_id"]),
                "document",
                f"Document v{next_ver} saved: {doc['title']} ({file_format.upper()}, {kb} KB)",
                action_note,
            )
            row = conn.execute(
                "SELECT * FROM document_versions WHERE document_id = ? AND version_num = ?",
                (document_id, next_ver),
            ).fetchone()
            return dict(row)

    def get_document(self, document_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            doc = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
            if not doc:
                return None
            d = dict(doc)
            vers = conn.execute(
                "SELECT * FROM document_versions WHERE document_id = ? ORDER BY version_num DESC",
                (document_id,),
            ).fetchall()
            d["versions"] = [dict(v) for v in vers]
            return d

    def list_customer_documents(self, customer_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            docs = conn.execute(
                """
                SELECT d.*,
                       v.file_path AS latest_path,
                       v.file_format AS latest_format,
                       v.size_bytes AS latest_size,
                       v.width AS latest_width,
                       v.height AS latest_height
                FROM documents d
                LEFT JOIN document_versions v
                  ON v.document_id = d.id AND v.version_num = d.current_version
                WHERE d.customer_id = ? AND COALESCE(d.deleted_at, '') = ''
                ORDER BY d.updated_at DESC, d.id DESC
                """,
                (customer_id,),
            ).fetchall()
            return [dict(r) for r in docs]

    def get_document_availability(self, customer_id: int) -> list[dict[str, Any]]:
        cust = self.get_customer(customer_id)
        prof_name = (cust or {}).get("checklist_profile", "General") or "General"
        base_cats = CHECKLIST_PROFILES.get(prof_name, DEFAULT_DOC_CHECKLIST)
        docs = self.list_customer_documents(customer_id)
        by_cat: dict[str, list[dict[str, Any]]] = {}
        for d in docs:
            by_cat.setdefault(d["category"].strip().lower(), []).append(d)

        checklist: list[dict[str, Any]] = []
        seen_keys = set()
        for cat in base_cats:
            key = cat.lower()
            seen_keys.add(key)
            matched = by_cat.get(key, [])
            checklist.append(
                {
                    "category": cat,
                    "available": len(matched) > 0,
                    "count": len(matched),
                    "docs": matched,
                }
            )
        for d in docs:
            key = d["category"].strip().lower()
            if key not in seen_keys:
                seen_keys.add(key)
                matched = by_cat[key]
                checklist.append(
                    {
                        "category": d["category"],
                        "available": True,
                        "count": len(matched),
                        "docs": matched,
                    }
                )
        return checklist

    def set_customer_checklist_profile(self, customer_id: int, profile_name: str) -> None:
        prof = profile_name if profile_name in CHECKLIST_PROFILES else "General"
        with self._connect() as conn:
            conn.execute("UPDATE customers SET checklist_profile = ?, updated_at = ? WHERE id = ?", (prof, now_iso(), customer_id))

    def set_document_expiry(self, document_id: int, expiry_date: str) -> None:
        with self._connect() as conn:
            doc = conn.execute("SELECT customer_id, title FROM documents WHERE id = ?", (document_id,)).fetchone()
            if not doc:
                return
            conn.execute("UPDATE documents SET expiry_date = ?, updated_at = ? WHERE id = ?", (expiry_date.strip()[:10], now_iso(), document_id))
            self._log(conn, int(doc["customer_id"]), "document", f"Document expiry set: {doc['title']} -> {expiry_date.strip()[:10] or 'Cleared'}", "")

    def get_expiring_documents(self, days_ahead: int = 15, ref_date: str | None = None) -> list[dict[str, Any]]:
        base_str = (ref_date or today_iso())[:10]
        base_dt = datetime.strptime(base_str, "%Y-%m-%d").date()
        cutoff_str = (base_dt + timedelta(days=days_ahead)).strftime("%Y-%m-%d")
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT d.*, c.customer_code, c.name AS customer_name
                FROM documents d
                JOIN customers c ON c.id = d.customer_id
                WHERE COALESCE(d.deleted_at, '') = ''
                  AND COALESCE(d.expiry_date, '') != ''
                  AND substr(d.expiry_date, 1, 10) <= ?
                ORDER BY substr(d.expiry_date, 1, 10) ASC
                """,
                (cutoff_str,),
            ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            try:
                exp_dt = datetime.strptime(str(item["expiry_date"])[:10], "%Y-%m-%d").date()
                item["days_left"] = (exp_dt - base_dt).days
            except ValueError:
                item["days_left"] = 999
            out.append(item)
        return out

    def soft_delete_document(self, document_id: int) -> None:
        ts = now_iso()
        with self._connect() as conn:
            doc = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
            if not doc:
                return
            conn.execute("UPDATE documents SET deleted_at = ?, updated_at = ? WHERE id = ?", (ts, ts, document_id))
            self._log(conn, int(doc["customer_id"]), "document", f"Moved to Trash: {doc['title']}", "")

    def list_trashed_documents(self, customer_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT d.*, v.file_path AS latest_path, v.file_format AS latest_format, v.size_bytes AS latest_size
                FROM documents d
                LEFT JOIN document_versions v ON v.document_id = d.id AND v.version_num = d.current_version
                WHERE d.customer_id = ? AND COALESCE(d.deleted_at, '') != ''
                ORDER BY d.deleted_at DESC
                """,
                (customer_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def restore_document(self, document_id: int) -> None:
        ts = now_iso()
        with self._connect() as conn:
            doc = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
            if not doc:
                return
            conn.execute("UPDATE documents SET deleted_at = '', updated_at = ? WHERE id = ?", (ts, document_id))
            self._log(conn, int(doc["customer_id"]), "document", f"Restored from Trash: {doc['title']}", "")

    def delete_document(self, document_id: int) -> list[str]:
        with self._connect() as conn:
            doc = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
            if not doc:
                return []
            vers = conn.execute("SELECT file_path FROM document_versions WHERE document_id = ?", (document_id,)).fetchall()
            paths = [r["file_path"] for r in vers]
            conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            self._log(conn, int(doc["customer_id"]), "document", f"Document permanently purged: {doc['title']}", "")
            return paths

    # ---------------- Tasks ----------------

    def create_task(
        self,
        customer_id: int,
        title: str,
        category: str = "General",
        status: str = "Pending",
        fee_amount: float = 0.0,
        discount_amount: float = 0.0,
        due_date: str = "",
        notes: str = "",
        portal_name: str = "",
        ref_number: str = "",
    ) -> dict[str, Any]:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Task title cannot be empty.")
        ts = now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks (customer_id, title, category, status, fee_amount, discount_amount, due_date, notes, portal_name, ref_number, sync_uid, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    customer_id,
                    clean_title,
                    category.strip() or "General",
                    status if status in TASK_STATUSES else "Pending",
                    float(fee_amount),
                    float(discount_amount),
                    due_date.strip(),
                    notes.strip(),
                    portal_name.strip(),
                    ref_number.strip(),
                    uuid.uuid4().hex,
                    ts,
                    ts,
                ),
            )
            tid = int(cur.lastrowid)
            conn.execute("UPDATE customers SET updated_at = ? WHERE id = ?", (ts, customer_id))
            net_fee = max(0.0, float(fee_amount) - float(discount_amount))
            fee_txt = f" • Net Fee: ₹{net_fee:.2f}" if fee_amount > 0 else ""
            ref_txt = f" • Ref: {ref_number.strip()}" if ref_number.strip() else ""
            self._log(
                conn,
                customer_id,
                "task",
                f"Task added: {clean_title} [{status}]{fee_txt}{ref_txt}",
                notes.strip(),
            )
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
            return dict(row)

    def update_task_status(self, task_id: int, new_status: str) -> None:
        if new_status not in TASK_STATUSES:
            raise ValueError(f"Unsupported task status: {new_status}")
        ts = now_iso()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return
            old_status = row["status"]
            if old_status == new_status:
                return
            conn.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?", (new_status, ts, task_id))
            conn.execute("UPDATE customers SET updated_at = ? WHERE id = ?", (ts, row["customer_id"]))
            self._log(
                conn,
                int(row["customer_id"]),
                "task",
                f"Task status changed: {row['title']} ({old_status} → {new_status})",
                "",
            )

    def update_task(
        self,
        task_id: int,
        title: str,
        category: str,
        status: str,
        fee_amount: float,
        discount_amount: float,
        due_date: str,
        notes: str,
        portal_name: str = "",
        ref_number: str = "",
    ) -> None:
        ts = now_iso()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return
            conn.execute(
                """
                UPDATE tasks
                SET title = ?, category = ?, status = ?, fee_amount = ?, discount_amount = ?, due_date = ?, notes = ?, portal_name = ?, ref_number = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    title.strip(),
                    category.strip(),
                    status,
                    float(fee_amount),
                    float(discount_amount),
                    due_date.strip(),
                    notes.strip(),
                    portal_name.strip(),
                    ref_number.strip(),
                    ts,
                    task_id,
                ),
            )
            conn.execute("UPDATE customers SET updated_at = ? WHERE id = ?", (ts, row["customer_id"]))
            self._log(
                conn,
                int(row["customer_id"]),
                "task",
                f"Task updated: {title.strip()} [{status}] • Fee ₹{fee_amount:.2f} (Disc ₹{discount_amount:.2f})",
                notes.strip(),
            )

    def list_customer_tasks(self, customer_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT t.*,
                       COALESCE((SELECT SUM(p.amount + p.discount) FROM payments p WHERE p.task_id = t.id), 0) AS paid_for_task
                FROM tasks t
                WHERE t.customer_id = ?
                ORDER BY
                    CASE t.status WHEN 'Pending' THEN 0 WHEN 'In Progress' THEN 1 WHEN 'Completed' THEN 2 WHEN 'Delivered' THEN 3 ELSE 4 END,
                    t.updated_at DESC, t.id DESC
                """,
                (customer_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ---------------- Payments (Paise) with Custom Dates, Discount & Running Balance ----------------

    def add_payment(
        self,
        customer_id: int,
        amount: float,
        discount: float = 0.0,
        mode: str = "Cash",
        task_id: int | None = None,
        note: str = "",
        paid_date: str | None = None,
    ) -> dict[str, Any]:
        if amount <= 0 and discount <= 0:
            raise ValueError("Payment amount or discount must be greater than 0.")
        now_time = datetime.now().strftime("%H:%M:%S")
        if paid_date and len(paid_date.strip()) == 10:
            paid_ts = f"{paid_date.strip()} {now_time}"
        elif paid_date and len(paid_date.strip()) > 10:
            paid_ts = paid_date.strip()
        else:
            paid_ts = now_iso()

        ts = now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO payments (customer_id, task_id, amount, discount, mode, note, sync_uid, paid_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    customer_id,
                    task_id,
                    float(amount),
                    float(discount),
                    mode if mode in PAYMENT_MODES else "Cash",
                    note.strip(),
                    uuid.uuid4().hex,
                    paid_ts,
                ),
            )
            pid = int(cur.lastrowid)
            conn.execute("UPDATE customers SET updated_at = ? WHERE id = ?", (ts, customer_id))
            task_ref = ""
            if task_id is not None:
                trow = conn.execute("SELECT title FROM tasks WHERE id = ?", (task_id,)).fetchone()
                if trow:
                    task_ref = f" for '{trow['title']}'"
            disc_txt = f" + Disc ₹{discount:.2f}" if discount > 0 else ""
            self._log(
                conn,
                customer_id,
                "payment",
                f"Payment ({paid_ts[:10]}): ₹{amount:.2f}{disc_txt} via {mode}{task_ref}",
                note.strip(),
            )
            row = conn.execute("SELECT * FROM payments WHERE id = ?", (pid,)).fetchone()
            return dict(row)

    def delete_payment(self, payment_id: int) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM payments WHERE id = ?", (payment_id,)).fetchone()
            if not row:
                return
            conn.execute("DELETE FROM payments WHERE id = ?", (payment_id,))
            self._log(
                conn,
                int(row["customer_id"]),
                "payment",
                f"Payment entry removed (₹{row['amount']:.2f} on {row['paid_at'][:10]})",
                row["note"],
            )

    def list_customer_payments(self, customer_id: int) -> list[dict[str, Any]]:
        """Return payments ordered newest-first, annotated with `running_due` after each date."""
        with self._connect() as conn:
            trow = conn.execute(
                """
                SELECT
                    COALESCE(SUM(fee_amount), 0.0) AS total_fee,
                    COALESCE(SUM(discount_amount), 0.0) AS task_discount
                FROM tasks
                WHERE customer_id = ? AND status != 'Cancelled'
                """,
                (customer_id,),
            ).fetchone()
            base_owed = max(0.0, float(trow["total_fee"]) - float(trow["task_discount"]))
            asc_rows = conn.execute(
                """
                SELECT p.*, COALESCE(t.title, '') AS task_title
                FROM payments p
                LEFT JOIN tasks t ON t.id = p.task_id
                WHERE p.customer_id = ?
                ORDER BY p.paid_at ASC, p.id ASC
                """,
                (customer_id,),
            ).fetchall()
        cum_settled = 0.0
        enriched: list[dict[str, Any]] = []
        for r in asc_rows:
            d = dict(r)
            cum_settled += float(d["amount"]) + float(d["discount"])
            d["running_due"] = max(0.0, base_owed - cum_settled)
            enriched.append(d)
        enriched.reverse()
        return enriched

    def get_financial_summary(self, customer_id: int) -> dict[str, float]:
        with self._connect() as conn:
            trow = conn.execute(
                """
                SELECT
                    COALESCE(SUM(fee_amount), 0.0) AS total_fee,
                    COALESCE(SUM(discount_amount), 0.0) AS task_discount
                FROM tasks
                WHERE customer_id = ? AND status != 'Cancelled'
                """,
                (customer_id,),
            ).fetchone()
            prow = conn.execute(
                """
                SELECT
                    COALESCE(SUM(amount), 0.0) AS total_paid,
                    COALESCE(SUM(discount), 0.0) AS pay_discount
                FROM payments
                WHERE customer_id = ?
                """,
                (customer_id,),
            ).fetchone()
            total_fee = float(trow["total_fee"])
            total_discount = float(trow["task_discount"]) + float(prow["pay_discount"])
            net_payable = max(0.0, total_fee - total_discount)
            total_paid = float(prow["total_paid"])
            return {
                "total_fee": total_fee,
                "total_discount": total_discount,
                "net_payable": net_payable,
                "total_paid": total_paid,
                "balance_due": max(0.0, net_payable - total_paid),
            }

    # ---------------- History ----------------

    def list_customer_history(self, customer_id: int, event_filter: str = "all") -> list[dict[str, Any]]:
        with self._connect() as conn:
            if event_filter == "all":
                rows = conn.execute(
                    "SELECT * FROM history_logs WHERE customer_id = ? ORDER BY created_at DESC, id DESC",
                    (customer_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM history_logs WHERE customer_id = ? AND event_type = ? ORDER BY created_at DESC, id DESC",
                    (customer_id, event_filter),
                ).fetchall()
            return [dict(r) for r in rows]

    # ---------------- App Settings, Udhaar, Analytics, Family Links & Print Logs ----------------

    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        ts = now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, ts),
            )

    def get_today_collection(self, date_str: str | None = None) -> dict[str, Any]:
        d = (date_str or today_iso())[:10]
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(amount), 0.0) AS total FROM payments WHERE substr(paid_at, 1, 10) = ?",
                (d,),
            ).fetchone()
            return {"date": d, "count": int(row["cnt"]), "total": float(row["total"])}

    def list_udhaar_customers(self) -> list[dict[str, Any]]:
        rows = self.search_customers("")
        out = []
        for c in rows:
            net = max(0.0, float(c["total_fee"]) - float(c["task_discount"]) - float(c["pay_discount"]))
            due = max(0.0, net - float(c["total_paid"]))
            if due > 0.01:
                c["net_payable"] = net
                c["balance_due"] = due
                out.append(c)
        out.sort(key=lambda x: x["balance_due"], reverse=True)
        return out

    def get_analytics_summary(self) -> dict[str, Any]:
        with self._connect() as conn:
            monthly = conn.execute(
                """
                SELECT substr(paid_at, 1, 7) AS ym, COALESCE(SUM(amount), 0.0) AS total, COUNT(*) AS cnt
                FROM payments
                GROUP BY ym
                ORDER BY ym ASC
                """
            ).fetchall()
            cats = conn.execute(
                """
                SELECT category, COUNT(*) AS cnt, COALESCE(SUM(fee_amount - discount_amount), 0.0) AS net_fee
                FROM tasks
                WHERE status != 'Cancelled'
                GROUP BY category
                ORDER BY net_fee DESC, cnt DESC
                """
            ).fetchall()
            prints = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(pages), 0) AS pages, COALESCE(SUM(cost), 0.0) AS cost FROM print_logs"
            ).fetchone()
        return {
            "stats": self.get_dashboard_stats(),
            "monthly_payments": [dict(r) for r in monthly],
            "task_categories": [dict(r) for r in cats],
            "prints": dict(prints),
        }

    def link_family_member(self, customer_id: int, related_customer_id: int, relation: str = "Family") -> None:
        if customer_id == related_customer_id:
            raise ValueError("Cannot link a customer to themselves.")
        ts = now_iso()
        rel = relation.strip() or "Family"
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO customer_links (customer_id, related_customer_id, relation, created_at) VALUES (?, ?, ?, ?)",
                (customer_id, related_customer_id, rel, ts),
            )
            conn.execute(
                "INSERT OR REPLACE INTO customer_links (customer_id, related_customer_id, relation, created_at) VALUES (?, ?, ?, ?)",
                (related_customer_id, customer_id, rel, ts),
            )

    def unlink_family_member(self, customer_id: int, related_customer_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM customer_links WHERE (customer_id = ? AND related_customer_id = ?) OR (customer_id = ? AND related_customer_id = ?)",
                (customer_id, related_customer_id, related_customer_id, customer_id),
            )

    def list_family_links(self, customer_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT l.relation, c.id, c.customer_code, c.name, c.phone
                FROM customer_links l
                JOIN customers c ON c.id = l.related_customer_id
                WHERE l.customer_id = ?
                ORDER BY c.name ASC
                """,
                (customer_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def record_print_job(
        self,
        customer_id: int,
        doc_title: str,
        color_mode: str = "Color",
        pages: int = 1,
        cost: float = 0.0,
        add_to_bill: bool = False,
    ) -> None:
        ts = now_iso()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO print_logs (customer_id, doc_title, color_mode, pages, cost, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (customer_id, doc_title.strip() or "Document", color_mode, max(1, int(pages)), float(cost), ts),
            )
            self._log(
                conn,
                customer_id,
                "document",
                f"Printed: {doc_title} ({pages}p {color_mode})",
                f"Cost ₹{cost:.2f}" if cost > 0 else "",
            )
        if add_to_bill and cost > 0:
            self.create_task(
                customer_id=customer_id,
                title=f"Print: {doc_title} ({pages}p {color_mode})",
                category="Print & Scan",
                status="Completed",
                fee_amount=float(cost),
                due_date=today_iso(),
            )

    def list_customer_prints(self, customer_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM print_logs WHERE customer_id = ? ORDER BY created_at DESC, id DESC",
                (customer_id,),
            ).fetchall()
            return [dict(r) for r in rows]
