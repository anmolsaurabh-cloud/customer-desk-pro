"""Security, Backup/Restore, Bulk Export, Ledger CSV, Receipt PDF, and Hot-Folder
operations for Customer Desk Pro.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

try:
    from .qr_wifi_engine import _load_font, _wrap_text
except ImportError:  # pragma: no cover - direct script execution fallback
    from qr_wifi_engine import _load_font, _wrap_text  # type: ignore

_PIN_ITERATIONS = 200_000
_HOT_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
    ".gif",
    ".pdf",
}
_TEMP_SUFFIXES = {".tmp", ".part", ".crdownload", ".download"}


def _sanitize_name(name: str, fallback: str = "file") -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").strip()).strip("._")
    return clean or fallback


# =============================================================================
# 1. PIN Hashing & Verification (PBKDF2-HMAC-SHA256 + Constant-Time Compare)
# =============================================================================


def hash_pin(pin: str) -> str:
    """Hash a user PIN using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    if not isinstance(pin, str) or not pin:
        raise ValueError("PIN must be a non-empty string.")
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", pin.encode("utf-8"), salt, _PIN_ITERATIONS
    )
    return f"pbkdf2_sha256${_PIN_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_pin(pin: str, stored: str) -> bool:
    """Verify a PIN against a stored PBKDF2-HMAC-SHA256 hash in constant time."""
    if not isinstance(pin, str) or not pin or not isinstance(stored, str):
        return False
    parts = stored.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except ValueError:
        return False
    if iterations <= 0 or not salt or not expected:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


# =============================================================================
# 2. Consistent SQLite + Vault Full Backup & Safe Restore
# =============================================================================


def create_full_backup_zip(
    data_dir: str | Path, out_zip_path: str | Path
) -> tuple[str, int]:
    """Create a full consistent backup ZIP of `customer_desk.db`, `vault/`, and `manifest.json`."""
    base = Path(data_dir)
    db_path = base / "customer_desk.db"
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")

    dest_zip = Path(out_zip_path)
    dest_zip.parent.mkdir(parents=True, exist_ok=True)

    counts: dict[str, int] = {}
    with tempfile.TemporaryDirectory(prefix="cdesk_bak_") as tmp:
        tmp_db = Path(tmp) / "customer_desk.db"
        src_conn = sqlite3.connect(str(db_path))
        dst_conn = sqlite3.connect(str(tmp_db))
        try:
            src_conn.backup(dst_conn)
            for table in (
                "customers",
                "documents",
                "document_versions",
                "tasks",
                "payments",
            ):
                try:
                    row = dst_conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
                    counts[table] = int(row[0]) if row else 0
                except sqlite3.Error:
                    counts[table] = 0
        finally:
            dst_conn.close()
            src_conn.close()

        vault_files: list[tuple[Path, str]] = []
        vault_dir = base / "vault"
        if vault_dir.is_dir():
            for root, _dirs, files in os.walk(vault_dir):
                for fname in sorted(files):
                    fpath = Path(root) / fname
                    rel = fpath.relative_to(base).as_posix()
                    vault_files.append((fpath, rel))

        manifest = {
            "app": "Customer Desk Pro",
            "format_version": 2,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "counts": counts,
            "vault_file_count": len(vault_files),
        }

        with zipfile.ZipFile(
            str(dest_zip), "w", compression=zipfile.ZIP_DEFLATED
        ) as zf:
            zf.write(str(tmp_db), arcname="customer_desk.db")
            for fpath, rel in vault_files:
                zf.write(str(fpath), arcname=rel)
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))
            total_entries = 2 + len(vault_files)

    return str(dest_zip), total_entries


def _validate_zip_member(name: str) -> Path:
    if not name or name.startswith("/") or "\\" in name:
        raise ValueError(f"Unsafe archive member path: {name!r}")
    p = Path(name)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError(f"Unsafe archive traversal path: {name!r}")
    return p


def restore_full_backup_zip(
    zip_path: str | Path, data_dir: str | Path
) -> dict[str, Any]:
    """Validate a backup ZIP, preserve a `.pre_restore_bak` copy, and restore DB + vault."""
    zfile = Path(zip_path)
    if not zfile.is_file():
        raise FileNotFoundError(f"Backup ZIP not found: {zfile}")

    base = Path(data_dir)
    base.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(str(zfile), "r") as zf:
        names = set(zf.namelist())
        if "manifest.json" not in names or "customer_desk.db" not in names:
            raise ValueError(
                "Invalid backup archive: missing manifest.json or customer_desk.db."
            )

        for info in zf.infolist():
            _validate_zip_member(info.filename)

        try:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        except Exception as exc:
            raise ValueError(f"Corrupt manifest.json in backup: {exc}") from exc
        if not isinstance(manifest, dict):
            raise ValueError("Invalid manifest.json structure.")

        # Verify restored SQLite DB integrity in temp staging before touching live data
        with tempfile.TemporaryDirectory(prefix="cdesk_restore_") as tmp:
            tmp_dir = Path(tmp)
            zf.extract("customer_desk.db", path=str(tmp_dir))
            staged_db = tmp_dir / "customer_desk.db"
            conn = sqlite3.connect(str(staged_db))
            try:
                chk = conn.execute("PRAGMA quick_check").fetchone()
                if not chk or chk[0] != "ok":
                    raise ValueError("Backup SQLite database failed integrity check.")
                has_cust = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='customers'"
                ).fetchone()
                if not has_cust:
                    raise ValueError("Backup database missing 'customers' table.")
            finally:
                conn.close()

            # Preserve existing state into .pre_restore_bak
            bak_dir = base / ".pre_restore_bak"
            if bak_dir.exists():
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                bak_dir = base / f".pre_restore_bak_{ts}"
            live_db = base / "customer_desk.db"
            live_vault = base / "vault"
            if live_db.exists() or live_vault.exists():
                bak_dir.mkdir(parents=True, exist_ok=True)
                if live_db.is_file():
                    shutil.copy2(live_db, bak_dir / "customer_desk.db")
                if live_vault.is_dir():
                    shutil.copytree(live_vault, bak_dir / "vault", dirs_exist_ok=True)

            # Remove stale WAL/SHM and old vault before extracting
            for suffix in ("-wal", "-shm", "-journal"):
                stale = base / f"customer_desk.db{suffix}"
                if stale.exists():
                    stale.unlink()
            if live_vault.is_dir():
                shutil.rmtree(live_vault)

            shutil.copy2(staged_db, live_db)
            restored_vault_files = 0
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = _validate_zip_member(info.filename)
                if rel.parts[0] == "vault":
                    target = base / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    restored_vault_files += 1
            live_vault.mkdir(parents=True, exist_ok=True)

    result = dict(manifest)
    result["restored_vault_files"] = restored_vault_files
    return result


# =============================================================================
# 3. Customer Document ZIP Export & Excel-Ready CSV Reports
# =============================================================================


def export_customer_zip(
    customer: dict[str, Any], docs: list[dict[str, Any]], out_zip_path: str | Path
) -> tuple[str, int]:
    """Export all active latest document versions for a customer into a readable ZIP."""
    dest_zip = Path(out_zip_path)
    dest_zip.parent.mkdir(parents=True, exist_ok=True)

    code = _sanitize_name(str(customer.get("customer_code") or "CUST"), "CUST")
    used_names: set[str] = set()
    exported = 0

    with zipfile.ZipFile(str(dest_zip), "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, doc in enumerate(docs, start=1):
            src_str = str(doc.get("latest_path") or doc.get("file_path") or "")
            if not src_str:
                continue
            src = Path(src_str)
            if not src.is_file():
                continue

            title = _sanitize_name(str(doc.get("title") or src.stem), "document")
            ver = doc.get("current_version") or doc.get("version_num") or 1
            ext = src.suffix or f".{str(doc.get('latest_format') or 'bin').lower()}"
            candidate = f"{code}_{idx:02d}_{title}_v{ver}{ext}"
            if candidate in used_names:
                n = 2
                while f"{code}_{idx:02d}_{title}_v{ver}_{n}{ext}" in used_names:
                    n += 1
                candidate = f"{code}_{idx:02d}_{title}_v{ver}_{n}{ext}"
            used_names.add(candidate)
            zf.write(str(src), arcname=candidate)
            exported += 1

    return str(dest_zip), exported


def _safe_csv_cell(val: Any) -> str:
    s = str(val if val is not None else "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def export_csv_report(db: Any, out_dir: str | Path) -> list[str]:
    """Export customers, tasks, and payments ledgers as UTF-8-SIG CSVs for Excel (formula-safe)."""
    dest_dir = Path(out_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    cust_csv = dest_dir / "customers_ledger.csv"
    tasks_csv = dest_dir / "tasks_ledger.csv"
    pay_csv = dest_dir / "payments_ledger.csv"

    customers = db.search_customers("")

    with open(cust_csv, "w", newline="", encoding="utf-8-sig") as fc:
        wc = csv.writer(fc)
        wc.writerow(
            [
                "customer_code",
                "name",
                "phone",
                "email",
                "address",
                "total_fee",
                "total_discount",
                "net_payable",
                "total_paid",
                "balance_due",
                "created_at",
                "updated_at",
            ]
        )
        for c in customers:
            fin = db.get_financial_summary(c["id"])
            wc.writerow(
                [
                    _safe_csv_cell(c.get("customer_code", "")),
                    _safe_csv_cell(c.get("name", "")),
                    _safe_csv_cell(c.get("phone", "")),
                    _safe_csv_cell(c.get("email", "")),
                    _safe_csv_cell(c.get("address", "")),
                    f"{fin['total_fee']:.2f}",
                    f"{fin['total_discount']:.2f}",
                    f"{fin['net_payable']:.2f}",
                    f"{fin['total_paid']:.2f}",
                    f"{fin['balance_due']:.2f}",
                    c.get("created_at", ""),
                    c.get("updated_at", ""),
                ]
            )

    with open(tasks_csv, "w", newline="", encoding="utf-8-sig") as ft:
        wt = csv.writer(ft)
        wt.writerow(
            [
                "customer_code",
                "customer_name",
                "task_id",
                "title",
                "category",
                "status",
                "fee_amount",
                "discount_amount",
                "paid_for_task",
                "due_date",
                "notes",
                "created_at",
                "updated_at",
            ]
        )
        for c in customers:
            for t in db.list_customer_tasks(c["id"]):
                wt.writerow(
                    [
                        _safe_csv_cell(c.get("customer_code", "")),
                        _safe_csv_cell(c.get("name", "")),
                        t.get("id", ""),
                        _safe_csv_cell(t.get("title", "")),
                        _safe_csv_cell(t.get("category", "")),
                        _safe_csv_cell(t.get("status", "")),
                        f"{float(t.get('fee_amount', 0.0)):.2f}",
                        f"{float(t.get('discount_amount', 0.0)):.2f}",
                        f"{float(t.get('paid_for_task', 0.0)):.2f}",
                        _safe_csv_cell(t.get("due_date", "")),
                        _safe_csv_cell(t.get("notes", "")),
                        t.get("created_at", ""),
                        t.get("updated_at", ""),
                    ]
                )

    with open(pay_csv, "w", newline="", encoding="utf-8-sig") as fp:
        wp = csv.writer(fp)
        wp.writerow(
            [
                "customer_code",
                "customer_name",
                "payment_id",
                "paid_at",
                "amount",
                "discount",
                "mode",
                "task_title",
                "running_due",
                "note",
            ]
        )
        for c in customers:
            for p in db.list_customer_payments(c["id"]):
                wp.writerow(
                    [
                        _safe_csv_cell(c.get("customer_code", "")),
                        _safe_csv_cell(c.get("name", "")),
                        p.get("id", ""),
                        p.get("paid_at", ""),
                        f"{float(p.get('amount', 0.0)):.2f}",
                        f"{float(p.get('discount', 0.0)):.2f}",
                        _safe_csv_cell(p.get("mode", "")),
                        _safe_csv_cell(p.get("task_title", "")),
                        f"{float(p.get('running_due', 0.0)):.2f}",
                        _safe_csv_cell(p.get("note", "")),
                    ]
                )

    return [str(cust_csv), str(tasks_csv), str(pay_csv)]


# =============================================================================
# 4. WhatsApp Receipt Builder & A4 Pillow -> PDF Receipt Generator
# =============================================================================


def build_receipt_text(
    customer: dict[str, Any],
    tasks: list[dict[str, Any]],
    payments: list[dict[str, Any]],
    fin: dict[str, Any],
) -> str:
    """Build a clean WhatsApp-ready itemized receipt summary."""
    name = str(customer.get("name") or "Customer")
    code = str(customer.get("customer_code") or "")
    phone = str(customer.get("phone") or "-")
    date_str = datetime.now().strftime("%d %b %Y, %I:%M %p")

    lines = [
        "*CUSTOMER DESK PRO — PAYMENT RECEIPT*",
        f"Date: {date_str}",
        f"Customer: *{name}* (`{code}`)",
        f"Mobile: {phone}",
        "",
        "*Services / Tasks:*",
    ]
    active_tasks = [t for t in tasks if t.get("status") != "Cancelled"]
    if not active_tasks:
        lines.append("• No active tasks recorded.")
    else:
        for t in active_tasks:
            fee = float(t.get("fee_amount", 0.0))
            disc = float(t.get("discount_amount", 0.0))
            net = max(0.0, fee - disc)
            disc_part = f" (Disc ₹{disc:.2f})" if disc > 0 else ""
            lines.append(
                f"• {t.get('title', 'Task')} [{t.get('status', 'Pending')}]: ₹{net:.2f}{disc_part}"
            )

    lines.append("")
    lines.append("*Payments Received:*")
    if not payments:
        lines.append("• No payments recorded yet.")
    else:
        for p in payments:
            paid_date = str(p.get("paid_at") or "")[:10]
            amt = float(p.get("amount", 0.0))
            disc = float(p.get("discount", 0.0))
            mode = str(p.get("mode") or "Cash")
            disc_part = f" + Disc ₹{disc:.2f}" if disc > 0 else ""
            lines.append(f"• {paid_date}: ₹{amt:.2f}{disc_part} ({mode})")

    lines.extend(
        [
            "",
            "*Financial Summary:*",
            f"Total Fee: ₹{float(fin.get('total_fee', 0.0)):.2f}",
            f"Total Discount: ₹{float(fin.get('total_discount', 0.0)):.2f}",
            f"Net Payable: ₹{float(fin.get('net_payable', 0.0)):.2f}",
            f"Total Paid: ₹{float(fin.get('total_paid', 0.0)):.2f}",
            f"*Balance Due: ₹{float(fin.get('balance_due', 0.0)):.2f}*",
            "",
            "Thank you for your business!",
        ]
    )
    return "\n".join(lines)


def render_receipt_pdf(
    customer: dict[str, Any],
    tasks: list[dict[str, Any]],
    payments: list[dict[str, Any]],
    fin: dict[str, Any],
    out_path: str | Path,
) -> str:
    """Render a clean A4 receipt PDF via Pillow."""
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    w, h = 1240, 1754  # A4 @ 150 DPI
    page = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(page)

    f_h1 = _load_font(34, bold=True)
    f_h2 = _load_font(22, bold=True)
    f_sub = _load_font(18, bold=False)
    f_lbl = _load_font(16, bold=True)
    f_body = _load_font(18, bold=False)
    f_mono = _load_font(18, bold=True, mono=True)
    f_sm = _load_font(15, bold=False)

    # Top header banner
    draw.rectangle((0, 0, w, 175), fill=(15, 23, 42))
    draw.rectangle((0, 170, w, 178), fill=(79, 70, 229))
    draw.text((64, 42), "CUSTOMER DESK PRO", fill=(255, 255, 255), font=f_h1)
    draw.text(
        (64, 92),
        "OFFICIAL SERVICE STATEMENT & PAYMENT RECEIPT",
        fill=(148, 163, 184),
        font=f_sub,
    )

    date_str = datetime.now().strftime("%d %b %Y  %I:%M %p")
    code = str(customer.get("customer_code") or "CUST-0000")
    draw.rounded_rectangle((w - 340, 38, w - 64, 90), radius=12, fill=(30, 58, 138))
    draw.text((w - 318, 52), f"ID: {code}", fill=(224, 242, 254), font=f_mono)
    draw.text((w - 340, 108), f"Issued: {date_str}", fill=(203, 213, 225), font=f_sm)

    # Customer info box
    y = 212
    draw.rounded_rectangle(
        (64, y, w - 64, y + 148),
        radius=14,
        fill=(248, 250, 252),
        outline=(226, 232, 240),
        width=2,
    )
    draw.text((88, y + 18), "BILLED TO", fill=(79, 70, 229), font=f_lbl)
    draw.text(
        (88, y + 44),
        str(customer.get("name") or "Customer"),
        fill=(15, 23, 42),
        font=f_h2,
    )
    contact = f"Mobile: {customer.get('phone') or '-'}    •    Email: {customer.get('email') or '-'}"
    draw.text((88, y + 78), contact, fill=(51, 65, 85), font=f_body)
    addr_lines = _wrap_text(
        draw, f"Address: {customer.get('address') or '-'}", f_body, w - 180, max_lines=1
    )
    if addr_lines:
        draw.text((88, y + 108), addr_lines[0], fill=(71, 85, 105), font=f_body)

    # Tasks section
    y = 396
    draw.text((64, y), "SERVICES & TASKS", fill=(15, 23, 42), font=f_h2)
    y += 38
    draw.rectangle((64, y, w - 64, y + 40), fill=(241, 245, 249))
    draw.text((80, y + 10), "Task / Service", fill=(51, 65, 85), font=f_lbl)
    draw.text((540, y + 10), "Status", fill=(51, 65, 85), font=f_lbl)
    draw.text((730, y + 10), "Fee", fill=(51, 65, 85), font=f_lbl)
    draw.text((880, y + 10), "Discount", fill=(51, 65, 85), font=f_lbl)
    draw.text((1045, y + 10), "Net", fill=(51, 65, 85), font=f_lbl)
    y += 44

    visible_tasks = tasks[:10]
    if not visible_tasks:
        draw.text((80, y + 12), "No tasks recorded.", fill=(100, 116, 139), font=f_body)
        y += 44
    else:
        for t in visible_tasks:
            fee = float(t.get("fee_amount", 0.0))
            disc = float(t.get("discount_amount", 0.0))
            net = max(0.0, fee - disc)
            title_wrapped = _wrap_text(
                draw, str(t.get("title") or "Task"), f_body, 440, max_lines=1
            )
            draw.text(
                (80, y + 8),
                title_wrapped[0] if title_wrapped else "Task",
                fill=(15, 23, 42),
                font=f_body,
            )
            draw.text((540, y + 8), str(t.get("status") or ""), fill=(71, 85, 105), font=f_body)
            draw.text((730, y + 8), f"₹{fee:.2f}", fill=(15, 23, 42), font=f_body)
            draw.text((880, y + 8), f"₹{disc:.2f}", fill=(100, 116, 139), font=f_body)
            draw.text((1045, y + 8), f"₹{net:.2f}", fill=(15, 23, 42), font=f_lbl)
            y += 38
            draw.line((64, y, w - 64, y), fill=(226, 232, 240), width=1)
        if len(tasks) > len(visible_tasks):
            draw.text(
                (80, y + 8),
                f"... and {len(tasks) - len(visible_tasks)} more task(s)",
                fill=(100, 116, 139),
                font=f_sm,
            )
            y += 32

    # Payments section
    y += 30
    draw.text((64, y), "PAYMENTS HISTORY", fill=(15, 23, 42), font=f_h2)
    y += 38
    draw.rectangle((64, y, w - 64, y + 40), fill=(241, 245, 249))
    draw.text((80, y + 10), "Date", fill=(51, 65, 85), font=f_lbl)
    draw.text((260, y + 10), "Mode", fill=(51, 65, 85), font=f_lbl)
    draw.text((430, y + 10), "Reference / Note", fill=(51, 65, 85), font=f_lbl)
    draw.text((880, y + 10), "Discount", fill=(51, 65, 85), font=f_lbl)
    draw.text((1045, y + 10), "Paid", fill=(51, 65, 85), font=f_lbl)
    y += 44

    visible_pays = payments[:10]
    if not visible_pays:
        draw.text((80, y + 12), "No payments recorded.", fill=(100, 116, 139), font=f_body)
        y += 44
    else:
        for p in visible_pays:
            pdate = str(p.get("paid_at") or "")[:10]
            mode = str(p.get("mode") or "Cash")
            note = str(p.get("note") or p.get("task_title") or "-")
            note_w = _wrap_text(draw, note, f_body, 420, max_lines=1)
            amt = float(p.get("amount", 0.0))
            disc = float(p.get("discount", 0.0))
            draw.text((80, y + 8), pdate, fill=(15, 23, 42), font=f_body)
            draw.text((260, y + 8), mode, fill=(71, 85, 105), font=f_body)
            draw.text(
                (430, y + 8),
                note_w[0] if note_w else "-",
                fill=(71, 85, 105),
                font=f_body,
            )
            draw.text((880, y + 8), f"₹{disc:.2f}", fill=(100, 116, 139), font=f_body)
            draw.text((1045, y + 8), f"₹{amt:.2f}", fill=(22, 163, 74), font=f_lbl)
            y += 38
            draw.line((64, y, w - 64, y), fill=(226, 232, 240), width=1)

    # Financial summary box near bottom
    box_y = max(y + 40, h - 350)
    box_x0, box_x1 = w - 520, w - 64
    draw.rounded_rectangle(
        (box_x0, box_y, box_x1, box_y + 226),
        radius=16,
        fill=(248, 250, 252),
        outline=(203, 213, 225),
        width=2,
    )
    rows = [
        ("Total Fee", f"₹{float(fin.get('total_fee', 0.0)):.2f}", (51, 65, 85)),
        ("Total Discount", f"₹{float(fin.get('total_discount', 0.0)):.2f}", (51, 65, 85)),
        ("Net Payable", f"₹{float(fin.get('net_payable', 0.0)):.2f}", (15, 23, 42)),
        ("Total Paid", f"₹{float(fin.get('total_paid', 0.0)):.2f}", (22, 163, 74)),
    ]
    ry = box_y + 20
    for lbl, val, col in rows:
        draw.text((box_x0 + 24, ry), lbl, fill=(71, 85, 105), font=f_body)
        vb = draw.textbbox((0, 0), val, font=f_lbl)
        draw.text((box_x1 - 24 - (vb[2] - vb[0]), ry), val, fill=col, font=f_lbl)
        ry += 36

    draw.line((box_x0 + 20, ry + 2, box_x1 - 20, ry + 2), fill=(203, 213, 225), width=2)
    bal = float(fin.get("balance_due", 0.0))
    bal_col = (220, 38, 38) if bal > 0.005 else (22, 163, 74)
    bal_lbl = "BALANCE DUE" if bal > 0.005 else "SETTLED / PAID"
    bal_val = f"₹{bal:.2f}"
    draw.text((box_x0 + 24, ry + 16), bal_lbl, fill=bal_col, font=f_h2)
    bvb = draw.textbbox((0, 0), bal_val, font=f_h2)
    draw.text((box_x1 - 24 - (bvb[2] - bvb[0]), ry + 16), bal_val, fill=bal_col, font=f_h2)

    # Footer
    draw.line((64, h - 84, w - 64, h - 84), fill=(226, 232, 240), width=1)
    draw.text(
        (64, h - 62),
        "Generated by Customer Desk Pro  •  Thank you for choosing our service.",
        fill=(100, 116, 139),
        font=f_sm,
    )

    page.save(str(dest), "PDF", resolution=150.0)
    return str(dest)


# =============================================================================
# 5. Hot-Folder Scanner
# =============================================================================


def scan_new_hot_files(folder: str | Path, known_mtimes: dict[str, float]) -> list[str]:
    """Return newly added or modified image/PDF file paths in `folder` and update `known_mtimes`."""
    root = Path(folder)
    if not root.is_dir():
        return []

    discovered: list[str] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_file():
            continue
        name = entry.name
        if name.startswith(".") or entry.suffix.lower() in _TEMP_SUFFIXES:
            continue
        if entry.suffix.lower() not in _HOT_EXTENSIONS:
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        key = str(entry)
        prev = known_mtimes.get(key)
        if prev is None or mtime > prev + 1e-6:
            known_mtimes[key] = mtime
            discovered.append(key)
    return discovered
