"""Compact ID Card Popup Profile (Family Links, Quick Copy Chips, QR ID Card) + Dedicated Tasks, History & Payment Popups."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from db import TASK_STATUSES, Database
from qr_wifi_engine import render_qr_id_card, save_qr_id_card_pdf
from ui_documents_dialog import CustomerDocumentsDialog
from ui_theme import (
    AnimatedButton,
    NavSectionButton,
    animate_window_entrance,
    apply_glow_shadow,
    make_circular_avatar_pixmap,
)
from ui_widgets import (
    CustomerDialog,
    PaymentDialog,
    TaskDialog,
    print_file_native,
)
from vault_ops_engine import build_receipt_text, render_receipt_pdf


def resolve_customer_photo(db: Database, cust: dict) -> str:
    p = cust.get("photo_path", "")
    if p and os.path.isfile(p):
        return p
    for d in db.list_customer_documents(cust["id"]):
        if d["category"].lower() in ("passport photo", "photo") and d.get("latest_path") and os.path.isfile(d["latest_path"]):
            return d["latest_path"]
    return ""


def _pil_to_qpixmap(im: Image.Image) -> QPixmap:
    rgba = im.convert("RGBA")
    qim = QImage(rgba.tobytes("raw", "RGBA"), rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qim.copy())


class CustomerListDialog(QDialog):
    """Customer Directory Popup — keeps names off the Dashboard until opened."""

    def __init__(self, db: Database, on_open_profile: Callable[[int], None], parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.on_open_profile = on_open_profile
        self.setWindowTitle("Customer Directory — Click Customer to Open ID Card")
        self.resize(780, 560)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel("👥 Customer Directory — Click any customer below to open their ID Card")
        hdr.setStyleSheet("font-size: 14px; font-weight: 700; color: #38BDF8;")
        lay.addWidget(hdr)

        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText("🔍 Filter by Unique ID, Name, or Mobile...")
        self.ed_filter.setClearButtonEnabled(True)
        self.ed_filter.textChanged.connect(self._reload)
        lay.addWidget(self.ed_filter)

        self.lst = QListWidget()
        self.lst.setSpacing(4)
        self.lst.itemClicked.connect(self._open_selected)
        lay.addWidget(self.lst, 1)

        btns = QHBoxLayout()
        btn_open = AnimatedButton("Open ID Card →", glow_color="#6366F1")
        btn_open.setProperty("accent", "primary")
        btn_close = QPushButton("Close")
        btn_open.clicked.connect(self._open_selected)
        btn_close.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(btn_open)
        btns.addWidget(btn_close)
        lay.addLayout(btns)
        self._reload()
        animate_window_entrance(self, duration=170)

    def _reload(self) -> None:
        rows = self.db.search_customers(self.ed_filter.text())
        self.lst.clear()
        for c in rows:
            net = max(0.0, float(c["total_fee"]) - float(c["task_discount"]) - float(c["pay_discount"]))
            due = max(0.0, net - float(c["total_paid"]))
            txt = (
                f"🆔 {c['customer_code']}  —  {c['name']}  •  📱 {c['phone'] or '-'}\n"
                f"   📁 Docs: {c['doc_count']}  •  ✅ Done: {c['done_tasks']} / ⏳ Open: {c['open_tasks']}  •  💰 Due: ₹{due:.0f}"
            )
            it = QListWidgetItem(txt)
            it.setData(Qt.ItemDataRole.UserRole, c["id"])
            self.lst.addItem(it)
        if self.lst.count() > 0:
            self.lst.setCurrentRow(0)

    def _open_selected(self) -> None:
        items = self.lst.selectedItems()
        if not items:
            return
        cid = int(items[0].data(Qt.ItemDataRole.UserRole))
        self.accept()
        self.on_open_profile(cid)


class QrIdCardDialog(QDialog):
    """Preview, Export PNG/PDF or Print the customer's scannable Digital QR ID Card."""

    def __init__(self, customer: dict, photo_path: str = "", parent=None) -> None:
        super().__init__(parent)
        self.customer = customer
        self.setWindowTitle(f"Printable QR ID Card — {customer['customer_code']}")
        self.resize(780, 520)

        qr_payload = f"{customer['customer_code']}|{customer['name']}|{customer.get('phone', '')}"
        self.card_im = render_qr_id_card(customer, photo_path=photo_path, qr_payload=qr_payload)

        lay = QVBoxLayout(self)
        lbl = QLabel()
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pix = _pil_to_qpixmap(self.card_im).scaled(730, 440, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        lbl.setPixmap(pix)
        lay.addWidget(lbl, 1)

        btns = QHBoxLayout()
        btn_png = AnimatedButton("💾 Save PNG", glow_color="#0EA5E9")
        btn_png.setProperty("accent", "cyan")
        btn_pdf = AnimatedButton("📄 Save PDF", glow_color="#6366F1")
        btn_pdf.setProperty("accent", "primary")
        btn_print = AnimatedButton("🖨 Print Card", glow_color="#10B981")
        btn_print.setProperty("accent", "emerald")
        btn_close = QPushButton("Close")

        btn_png.clicked.connect(self._save_png)
        btn_pdf.clicked.connect(self._save_pdf)
        btn_print.clicked.connect(self._print_card)
        btn_close.clicked.connect(self.accept)

        btns.addStretch()
        btns.addWidget(btn_png)
        btns.addWidget(btn_pdf)
        btns.addWidget(btn_print)
        btns.addWidget(btn_close)
        lay.addLayout(btns)
        animate_window_entrance(self, duration=170)

    def _save_png(self) -> None:
        default = str(Path.home() / f"{self.customer['customer_code']}_ID_Card.png")
        out, _ = QFileDialog.getSaveFileName(self, "Save ID Card PNG", default, "PNG (*.png)")
        if out:
            self.card_im.save(out, format="PNG")
            QMessageBox.information(self, "Saved", f"QR ID Card saved to:\n{out}")

    def _save_pdf(self) -> None:
        default = str(Path.home() / f"{self.customer['customer_code']}_ID_Card.pdf")
        out, _ = QFileDialog.getSaveFileName(self, "Save ID Card PDF", default, "PDF (*.pdf)")
        if out:
            save_qr_id_card_pdf(self.card_im, out)
            QMessageBox.information(self, "Saved", f"QR ID Card PDF saved to:\n{out}")

    def _print_card(self) -> None:
        import tempfile
        fd, tmp = tempfile.mkstemp(prefix="cdesk_idcard_", suffix=".pdf")
        os.close(fd)
        save_qr_id_card_pdf(self.card_im, tmp)
        print_file_native(tmp, self)


# ============================================================================
# Dedicated Popup: Tasks (With Service Presets, Portal & Ref Tracker)
# ============================================================================

class CustomerTasksDialog(QDialog):
    """Dedicated window for managing a customer's tasks, portals & application reference numbers."""

    def __init__(self, db: Database, customer_id: int, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.customer_id = customer_id
        self._current_cust: dict = {}
        cust = self.db.get_customer(customer_id)
        if not cust:
            raise ValueError("Customer not found.")
        self.setWindowTitle(f"Tasks — {cust['customer_code']} • {cust['name']}")
        self.resize(1120, 580)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        hdr = QLabel(f"✅ {cust['name']} ({cust['customer_code']}) — Tasks, Portals & Reference Tracker")
        hdr.setStyleSheet("font-size: 15px; font-weight: 800; color: #10B981;")
        btn_new = AnimatedButton("+ Add Task", glow_color="#10B981")
        btn_new.setProperty("accent", "emerald")
        btn_new.clicked.connect(self.open_add_task_dialog)
        bar.addWidget(hdr, 1)
        bar.addWidget(btn_new)
        lay.addLayout(bar)

        self.tbl_tasks = QTableWidget(0, 10)
        self.tbl_tasks.setAlternatingRowColors(True)
        self.tbl_tasks.setHorizontalHeaderLabels(
            ["Task", "Service", "Status", "Portal", "Ref / ACK No.", "Fee (₹)", "Disc (₹)", "Paid (₹)", "Due Date", "Actions"]
        )
        self.tbl_tasks.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl_tasks.horizontalHeader().setSectionResizeMode(9, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_tasks.verticalHeader().setDefaultSectionSize(42)
        self.tbl_tasks.verticalHeader().setVisible(False)
        self.tbl_tasks.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        lay.addWidget(self.tbl_tasks, 1)

        bot = QHBoxLayout()
        self.lbl_toast = QLabel("Ready.")
        self.lbl_toast.setStyleSheet("color: #10B981; font-weight: 600;")
        btn_close = AnimatedButton("Close", glow_color="#6366F1")
        btn_close.clicked.connect(self.accept)
        bot.addWidget(self.lbl_toast, 1)
        bot.addWidget(btn_close)
        lay.addLayout(bot)

        self.refresh_tasks()
        animate_window_entrance(self, duration=180)

    def refresh_tasks(self) -> None:
        tasks = self.db.list_customer_tasks(self.customer_id)
        self.tbl_tasks.setRowCount(0)
        for r, t in enumerate(tasks):
            self.tbl_tasks.insertRow(r)
            self.tbl_tasks.setItem(r, 0, QTableWidgetItem(t["title"]))
            self.tbl_tasks.setItem(r, 1, QTableWidgetItem(t["category"]))
            cb_st = QComboBox()
            cb_st.addItems(TASK_STATUSES)
            cb_st.setCurrentText(t["status"])
            cb_st.currentTextChanged.connect(lambda st, tid=t["id"]: self._change_task_status(tid, st))
            self.tbl_tasks.setCellWidget(r, 2, cb_st)
            self.tbl_tasks.setItem(r, 3, QTableWidgetItem(t.get("portal_name", "")))
            self.tbl_tasks.setItem(r, 4, QTableWidgetItem(t.get("ref_number", "")))
            self.tbl_tasks.setItem(r, 5, QTableWidgetItem(f"₹{t['fee_amount']:.2f}"))
            self.tbl_tasks.setItem(r, 6, QTableWidgetItem(f"₹{t.get('discount_amount', 0.0):.2f}"))
            self.tbl_tasks.setItem(r, 7, QTableWidgetItem(f"₹{t['paid_for_task']:.2f}"))
            self.tbl_tasks.setItem(r, 8, QTableWidgetItem(t["due_date"]))

            act = QWidget()
            alay = QHBoxLayout(act)
            alay.setContentsMargins(2, 2, 2, 2)
            alay.setSpacing(4)
            ref_no = t.get("ref_number", "")
            b_copy_ref = QPushButton("📋 Ref")
            b_copy_ref.setEnabled(bool(ref_no))
            b_edit = QPushButton("Edit")
            b_pay = QPushButton("Pay ₹")
            b_pay.setProperty("accent", "emerald")
            b_copy_ref.clicked.connect(lambda _=False, rn=ref_no: self._copy_ref(rn))
            b_edit.clicked.connect(lambda _=False, task=t: self.open_edit_task_dialog(task))
            b_pay.clicked.connect(lambda _=False, tid=t["id"]: self.open_pay_for_task(tid))
            alay.addWidget(b_copy_ref)
            alay.addWidget(b_edit)
            alay.addWidget(b_pay)
            self.tbl_tasks.setCellWidget(r, 9, act)

    def _copy_ref(self, ref_no: str) -> None:
        if ref_no:
            QApplication.clipboard().setText(ref_no)
            self.lbl_toast.setText(f"Copied Ref No.: {ref_no}")

    def _change_task_status(self, task_id: int, status: str) -> None:
        self.db.update_task_status(task_id, status)
        self.refresh_tasks()
        self.lbl_toast.setText(f"Task status: {status}")

    def open_add_task_dialog(self) -> None:
        cats = {d["category"] for d in self.db.list_customer_documents(self.customer_id)}
        dlg = TaskDialog(available_doc_cats=cats, parent=self)
        if dlg.exec():
            self.db.create_task(self.customer_id, **dlg.values())
            self.refresh_tasks()
            self.lbl_toast.setText("Task added!")

    def open_edit_task_dialog(self, task: dict) -> None:
        dlg = TaskDialog(initial=task, parent=self)
        if dlg.exec():
            self.db.update_task(task["id"], **dlg.values())
            self.refresh_tasks()
            self.lbl_toast.setText("Task updated!")

    def open_pay_for_task(self, task_id: int) -> None:
        tasks = self.db.list_customer_tasks(self.customer_id)
        dlg = PaymentDialog(tasks=tasks, preselect_task_id=task_id, parent=self)
        if dlg.exec():
            self.db.add_payment(self.customer_id, **dlg.values())
            self.refresh_tasks()
            self.lbl_toast.setText("Payment recorded for task!")


# ============================================================================
# Dedicated Popup: History
# ============================================================================

class CustomerHistoryDialog(QDialog):
    """Dedicated window for a customer's chronological activity history."""

    def __init__(self, db: Database, customer_id: int, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.customer_id = customer_id
        self._current_cust: dict = {}
        cust = self.db.get_customer(customer_id)
        if not cust:
            raise ValueError("Customer not found.")
        self.setWindowTitle(f"History — {cust['customer_code']} • {cust['name']}")
        self.resize(960, 560)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        hdr = QLabel(f"📜 {cust['name']} ({cust['customer_code']}) — Activity History")
        hdr.setStyleSheet("font-size: 15px; font-weight: 800; color: #818CF8;")
        self.cb_hist_filter = QComboBox()
        self.cb_hist_filter.addItems(["all", "document", "task", "payment", "customer"])
        self.cb_hist_filter.currentTextChanged.connect(self.refresh_history)
        bar.addWidget(hdr, 1)
        bar.addWidget(QLabel("Filter:"))
        bar.addWidget(self.cb_hist_filter)
        lay.addLayout(bar)

        self.tbl_history = QTableWidget(0, 4)
        self.tbl_history.setAlternatingRowColors(True)
        self.tbl_history.setHorizontalHeaderLabels(["Timestamp", "Type", "Summary", "Details"])
        self.tbl_history.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl_history.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl_history.verticalHeader().setDefaultSectionSize(36)
        self.tbl_history.verticalHeader().setVisible(False)
        self.tbl_history.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        lay.addWidget(self.tbl_history, 1)

        bot = QHBoxLayout()
        bot.addStretch()
        btn_close = AnimatedButton("Close", glow_color="#6366F1")
        btn_close.clicked.connect(self.accept)
        bot.addWidget(btn_close)
        lay.addLayout(bot)

        self.refresh_history()
        animate_window_entrance(self, duration=180)

    def refresh_history(self) -> None:
        flt = self.cb_hist_filter.currentText()
        logs = self.db.list_customer_history(self.customer_id, flt)
        self.tbl_history.setRowCount(0)
        for r, h in enumerate(logs):
            self.tbl_history.insertRow(r)
            self.tbl_history.setItem(r, 0, QTableWidgetItem(h["created_at"]))
            self.tbl_history.setItem(r, 1, QTableWidgetItem(h["event_type"].upper()))
            self.tbl_history.setItem(r, 2, QTableWidgetItem(h["summary"]))
            self.tbl_history.setItem(r, 3, QTableWidgetItem(h["details"]))


# ============================================================================
# Dedicated Popup: Payment History (+ Receipt PDF & WhatsApp Copy)
# ============================================================================

class CustomerPaymentsDialog(QDialog):
    """Dedicated window for multi-date payments, discounts, running due & 1-click Bill Receipt."""

    def __init__(self, db: Database, customer_id: int, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.customer_id = customer_id
        self._current_cust: dict = {}
        cust = self.db.get_customer(customer_id)
        if not cust:
            raise ValueError("Customer not found.")
        self.setWindowTitle(f"Payment History — {cust['customer_code']} • {cust['name']}")
        self.resize(1100, 600)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        hdr_row = QHBoxLayout()
        hdr = QLabel(f"💰 {cust['name']} ({cust['customer_code']}) — Payment History")
        hdr.setStyleSheet("font-size: 15px; font-weight: 800; color: #F59E0B;")
        btn_wa = AnimatedButton("📋 Copy WhatsApp Bill", glow_color="#38BDF8")
        btn_wa.setProperty("accent", "cyan")
        btn_pdf = AnimatedButton("🧾 Receipt PDF", glow_color="#6366F1")
        btn_pdf.setProperty("accent", "primary")
        btn_wa.clicked.connect(self._copy_whatsapp_receipt)
        btn_pdf.clicked.connect(self._save_receipt_pdf)
        hdr_row.addWidget(hdr, 1)
        hdr_row.addWidget(btn_wa)
        hdr_row.addWidget(btn_pdf)
        lay.addLayout(hdr_row)

        bar = QHBoxLayout()
        self.lbl_pay_summary = QLabel("")
        self.lbl_pay_summary.setStyleSheet(
            "font-weight: 700; color: #E2E8F0; background-color: #111B30; "
            "border: 1px solid #263B63; border-radius: 9px; padding: 8px 12px;"
        )
        btn_pay = AnimatedButton("+ Add Payment (Date & Discount)", glow_color="#10B981")
        btn_pay.setProperty("accent", "emerald")
        btn_pay.clicked.connect(self.open_add_payment_dialog)
        bar.addWidget(self.lbl_pay_summary, 1)
        bar.addWidget(btn_pay)
        lay.addLayout(bar)

        self.tbl_payments = QTableWidget(0, 8)
        self.tbl_payments.setAlternatingRowColors(True)
        self.tbl_payments.setHorizontalHeaderLabels(
            ["Date & Time", "Paid (₹)", "Discount (₹)", "Mode", "Linked Task", "Tab Baaki Reh Gaya (₹)", "Note", "Del"]
        )
        self.tbl_payments.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.tbl_payments.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.tbl_payments.verticalHeader().setDefaultSectionSize(40)
        self.tbl_payments.verticalHeader().setVisible(False)
        self.tbl_payments.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        lay.addWidget(self.tbl_payments, 1)

        bot = QHBoxLayout()
        self.lbl_toast = QLabel("Ready.")
        self.lbl_toast.setStyleSheet("color: #38BDF8; font-weight: 600;")
        btn_close = AnimatedButton("Close", glow_color="#6366F1")
        btn_close.clicked.connect(self.accept)
        bot.addWidget(self.lbl_toast, 1)
        bot.addWidget(btn_close)
        lay.addLayout(bot)

        self.refresh_payments()
        animate_window_entrance(self, duration=180)

    def refresh_payments(self) -> None:
        fin = self.db.get_financial_summary(self.customer_id)
        self.lbl_pay_summary.setText(
            f"Gross Fee: ₹{fin['total_fee']:.2f}   •   Discount: ₹{fin['total_discount']:.2f}   •   "
            f"Net Payable: ₹{fin['net_payable']:.2f}   •   Paid: ₹{fin['total_paid']:.2f}   •   "
            f"Balance Due: ₹{fin['balance_due']:.2f}"
        )
        pays = self.db.list_customer_payments(self.customer_id)
        self.tbl_payments.setRowCount(0)
        for r, p in enumerate(pays):
            self.tbl_payments.insertRow(r)
            self.tbl_payments.setItem(r, 0, QTableWidgetItem(p["paid_at"]))
            it_amt = QTableWidgetItem(f"₹{p['amount']:.2f}")
            it_amt.setForeground(QColor("#10B981"))
            self.tbl_payments.setItem(r, 1, it_amt)
            self.tbl_payments.setItem(r, 2, QTableWidgetItem(f"₹{p.get('discount', 0.0):.2f}"))
            self.tbl_payments.setItem(r, 3, QTableWidgetItem(p["mode"]))
            self.tbl_payments.setItem(r, 4, QTableWidgetItem(p["task_title"] or "General"))
            it_run = QTableWidgetItem(f"₹{p.get('running_due', 0.0):.2f}")
            it_run.setForeground(QColor("#FB7185" if p.get("running_due", 0.0) > 0 else "#10B981"))
            self.tbl_payments.setItem(r, 5, it_run)
            self.tbl_payments.setItem(r, 6, QTableWidgetItem(p["note"]))
            b_del = QPushButton("Del")
            b_del.setProperty("accent", "danger")
            b_del.clicked.connect(lambda _=False, pid=p["id"]: self._delete_payment(pid))
            self.tbl_payments.setCellWidget(r, 7, b_del)

    def _delete_payment(self, payment_id: int) -> None:
        if QMessageBox.question(self, "Delete Payment", "Delete this payment entry?") == QMessageBox.StandardButton.Yes:
            self.db.delete_payment(payment_id)
            self.refresh_payments()

    def open_add_payment_dialog(self) -> None:
        tasks = self.db.list_customer_tasks(self.customer_id)
        dlg = PaymentDialog(tasks=tasks, parent=self)
        if dlg.exec():
            self.db.add_payment(self.customer_id, **dlg.values())
            self.refresh_payments()

    def _copy_whatsapp_receipt(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        tasks = self.db.list_customer_tasks(self.customer_id)
        pays = self.db.list_customer_payments(self.customer_id)
        fin = self.db.get_financial_summary(self.customer_id)
        txt = build_receipt_text(cust, tasks, pays, fin)
        QApplication.clipboard().setText(txt)
        self.lbl_toast.setText("WhatsApp / SMS receipt summary copied to clipboard!")

    def _save_receipt_pdf(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        tasks = self.db.list_customer_tasks(self.customer_id)
        pays = self.db.list_customer_payments(self.customer_id)
        fin = self.db.get_financial_summary(self.customer_id)
        default = str(Path.home() / f"{cust['customer_code']}_Receipt.pdf")
        out, _ = QFileDialog.getSaveFileName(self, "Save Receipt PDF", default, "PDF (*.pdf)")
        if out:
            render_receipt_pdf(cust, tasks, pays, fin, out)
            self.lbl_toast.setText(f"Receipt PDF saved: {out}")


# ============================================================================
# Compact ID Card Popup Profile (Circle Photo, ID, Contact, Family Links, Copy Chips & 4 Buttons)
# ============================================================================

class CustomerProfileDialog(QDialog):
    """Compact High-Graphics ID Card Popup: Circle Photo -> Randomized ID -> Contact -> Family Links -> Copy Chips -> 4 Action Buttons."""

    def __init__(self, db: Database, customer_id: int, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.customer_id = customer_id
        self._current_cust: dict = {}

        cust = self.db.get_customer(customer_id)
        if not cust:
            raise ValueError("Customer not found.")

        self.setWindowTitle(f"ID Card — {cust['customer_code']} • {cust['name']}")
        self.resize(520, 680)
        self._build_ui()
        self.refresh_summary()
        animate_window_entrance(self, duration=190)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        card = QFrame()
        card.setStyleSheet(
            "QFrame { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
            "stop:0 #0F1C3F, stop:0.5 #141E38, stop:1 #0B1222); "
            "border: 1.5px solid #2E4B7D; border-radius: 18px; }"
        )
        apply_glow_shadow(card, "#38BDF8", blur=28, alpha=75)
        clay = QVBoxLayout(card)
        clay.setContentsMargins(18, 14, 18, 14)
        clay.setSpacing(7)
        clay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Top utility row inside card
        top_util = QHBoxLayout()
        btn_edit = AnimatedButton("✏ Edit", glow_color="#6366F1")
        btn_edit.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        btn_edit.clicked.connect(self.open_edit_customer_dialog)

        btn_qr = AnimatedButton("🪪 QR ID Card", glow_color="#0EA5E9")
        btn_qr.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        btn_qr.clicked.connect(self.open_qr_id_card)

        btn_3d = AnimatedButton("✨ 3D ID Card", glow_color="#a78bfa")
        btn_3d.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        btn_3d.clicked.connect(self.open_3d_id_card)

        btn_photo = AnimatedButton("📷 Photo", glow_color="#38BDF8")
        btn_photo.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        btn_photo.clicked.connect(self._change_photo)

        top_util.addWidget(btn_edit)
        top_util.addWidget(btn_qr)
        top_util.addWidget(btn_3d)
        top_util.addStretch()
        top_util.addWidget(btn_photo)
        clay.addLayout(top_util)

        # Circle Profile Photo
        self.p_photo = QLabel()
        self.p_photo.setFixedSize(114, 114)
        self.p_photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.p_photo.setStyleSheet("background: transparent; border: none;")
        apply_glow_shadow(self.p_photo, "#38BDF8", blur=26, alpha=140)
        clay.addWidget(self.p_photo, alignment=Qt.AlignmentFlag.AlignCenter)

        # Randomized Unique ID
        self.p_code = QLabel("ID: CUST-XXXXXX")
        self.p_code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.p_code.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #6366F1); "
            "color: #FFFFFF; border-radius: 12px; padding: 4px 16px; "
            "font-weight: 800; font-size: 13px; letter-spacing: 1px; border: 1px solid #7DD3FC;"
        )
        clay.addWidget(self.p_code, alignment=Qt.AlignmentFlag.AlignCenter)

        self.p_name = QLabel("Customer Name")
        self.p_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.p_name.setStyleSheet("font-size: 20px; font-weight: 800; color: #F8FAFC; background: transparent; border: none;")
        clay.addWidget(self.p_name)

        self.p_contact = QLabel("")
        self.p_contact.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.p_contact.setWordWrap(True)
        self.p_contact.setStyleSheet(
            "color: #E2E8F0; font-size: 12px; font-weight: 600; "
            "background-color: rgba(15, 23, 42, 0.72); border: 1px solid #263B63; "
            "border-radius: 10px; padding: 5px 12px;"
        )
        clay.addWidget(self.p_contact)

        self.p_addr = QLabel("")
        self.p_addr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.p_addr.setWordWrap(True)
        self.p_addr.setStyleSheet("color: #93C5FD; font-size: 12px; background: transparent; border: none;")
        clay.addWidget(self.p_addr)

        self.p_stats_line = QLabel("")
        self.p_stats_line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.p_stats_line.setStyleSheet(
            "color: #CBD5E1; font-size: 12px; font-weight: 700; "
            "background-color: rgba(11, 18, 32, 0.80); border: 1px solid #1E2D4A; "
            "border-radius: 8px; padding: 5px 10px;"
        )
        clay.addWidget(self.p_stats_line)

        # Family Links + Quick Copy Chips Toggle Row
        extras_row = QHBoxLayout()
        extras_row.setSpacing(6)
        self.btn_copy_toggle = QPushButton("📋 Quick Copy Chips")
        self.btn_copy_toggle.setCheckable(True)
        self.btn_copy_toggle.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        self.btn_copy_toggle.toggled.connect(self._toggle_copy_chips)

        btn_add_family = QPushButton("👨‍👩‍👧 + Link Family")
        btn_add_family.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        btn_add_family.clicked.connect(self._link_family_member)

        extras_row.addWidget(self.btn_copy_toggle)
        extras_row.addWidget(btn_add_family)
        extras_row.addStretch()
        clay.addLayout(extras_row)

        # Collapsible Quick-Copy Chips Panel
        self.copy_chips_box = QWidget()
        self.copy_chips_box.setVisible(False)
        cchip_lay = QHBoxLayout(self.copy_chips_box)
        cchip_lay.setContentsMargins(0, 2, 0, 2)
        cchip_lay.setSpacing(5)
        self._chip_id = QPushButton("Copy ID")
        self._chip_phone = QPushButton("Copy Mobile")
        self._chip_email = QPushButton("Copy Email")
        self._chip_addr = QPushButton("Copy Addr")
        self._chip_id.clicked.connect(lambda: self._copy_field("ID", self._current_cust.get("customer_code", "")))
        self._chip_phone.clicked.connect(lambda: self._copy_field("Mobile", self._current_cust.get("phone", "")))
        self._chip_email.clicked.connect(lambda: self._copy_field("Email", self._current_cust.get("email", "")))
        self._chip_addr.clicked.connect(lambda: self._copy_field("Address", self._current_cust.get("address", "")))
        for b in (self._chip_id, self._chip_phone, self._chip_email, self._chip_addr):
            b.setStyleSheet("padding: 3px 8px; font-size: 11px; border-color: #38BDF8;")
            cchip_lay.addWidget(b)
        clay.addWidget(self.copy_chips_box)

        # Family Links Pills Row
        self.family_box = QWidget()
        self.family_lay = QHBoxLayout(self.family_box)
        self.family_lay.setContentsMargins(0, 0, 0, 0)
        self.family_lay.setSpacing(5)
        clay.addWidget(self.family_box)

        outer.addWidget(card)

        # ---- 4 Animated Action Buttons (Dedicated Popups!) ----
        grid = QGridLayout()
        grid.setSpacing(10)

        self.btn_open_docs = NavSectionButton("📁 Documents", accent_hex="#38BDF8")
        self.btn_open_tasks = NavSectionButton("✅ Tasks", accent_hex="#10B981")
        self.btn_open_history = NavSectionButton("📜 History", accent_hex="#818CF8")
        self.btn_open_payments = NavSectionButton("💰 Payment History", accent_hex="#F59E0B")

        for b in (self.btn_open_docs, self.btn_open_tasks, self.btn_open_history, self.btn_open_payments):
            b.setMinimumHeight(50)

        self.btn_open_docs.clicked.connect(self.open_documents_popup)
        self.btn_open_tasks.clicked.connect(self.open_tasks_popup)
        self.btn_open_history.clicked.connect(self.open_history_popup)
        self.btn_open_payments.clicked.connect(self.open_payments_popup)

        grid.addWidget(self.btn_open_docs, 0, 0)
        grid.addWidget(self.btn_open_tasks, 0, 1)
        grid.addWidget(self.btn_open_history, 1, 0)
        grid.addWidget(self.btn_open_payments, 1, 1)
        outer.addLayout(grid)

        bot = QHBoxLayout()
        self.lbl_toast = QLabel("")
        self.lbl_toast.setStyleSheet("color: #38BDF8; font-size: 11px; font-weight: 600;")
        btn_close = AnimatedButton("← Back to Dashboard", glow_color="#6366F1")
        btn_close.clicked.connect(self.accept)
        bot.addWidget(self.lbl_toast, 1)
        bot.addWidget(btn_close)
        outer.addLayout(bot)

    def _toggle_copy_chips(self, checked: bool) -> None:
        self.copy_chips_box.setVisible(checked)

    def _copy_field(self, label: str, val: str) -> None:
        if val:
            QApplication.clipboard().setText(val)
            self.lbl_toast.setText(f"Copied {label}: {val}")

    def _refresh_family_links(self) -> None:
        while self.family_lay.count():
            ch = self.family_lay.takeAt(0)
            if ch.widget():
                ch.widget().deleteLater()
        links = self.db.list_family_links(self.customer_id)
        if not links:
            self.family_box.setVisible(False)
            return
        self.family_box.setVisible(True)
        lbl = QLabel("👨‍👩‍👧 Family:")
        lbl.setStyleSheet("color: #94A3B8; font-size: 11px; background: transparent; border: none;")
        self.family_lay.addWidget(lbl)
        for lk in links:
            b = QPushButton(f"{lk['name']} ({lk['relation']})")
            b.setStyleSheet("padding: 3px 8px; font-size: 11px; border-color: #818CF8;")
            b.setToolTip(f"Open {lk['customer_code']} — {lk['name']}")
            b.clicked.connect(lambda _=False, rcid=int(lk["id"]): self._open_linked_member(rcid))
            self.family_lay.addWidget(b)
        self.family_lay.addStretch()

    def _open_linked_member(self, related_id: int) -> None:
        self.customer_id = related_id
        self.refresh_summary()

    def _link_family_member(self) -> None:
        others = [c for c in self.db.search_customers("") if int(c["id"]) != self.customer_id]
        if not others:
            QMessageBox.information(self, "Family Link", "No other customers found to link.")
            return
        items = [f"{c['customer_code']} — {c['name']} ({c['phone'] or '-'})" for c in others]
        choice, ok = QInputDialog.getItem(self, "Link Family Member", "Select Customer:", items, 0, False)
        if not ok or not choice:
            return
        idx = items.index(choice)
        rel, ok2 = QInputDialog.getText(self, "Relation", "Relation (Father / Mother / Spouse / Child / Sibling):", text="Family")
        if not ok2:
            return
        self.db.link_family_member(self.customer_id, int(others[idx]["id"]), rel.strip() or "Family")
        self._refresh_family_links()

    def refresh_summary(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        self._current_cust = cust
        self.setWindowTitle(f"ID Card — {cust['customer_code']} • {cust['name']}")
        self.p_photo.setPixmap(make_circular_avatar_pixmap(cust["name"], resolve_customer_photo(self.db, cust), size=114, ring_width=4))
        self.p_code.setText(f"ID: {cust['customer_code']}")
        self.p_name.setText(cust["name"])
        self.p_contact.setText(f"📱 {cust['phone'] or 'No Mobile'}   •   ✉ {cust['email'] or 'No Email'}")
        self.p_addr.setText(f"📍 {cust['address'] or 'No Address saved'}")

        docs = self.db.list_customer_documents(self.customer_id)
        tasks = self.db.list_customer_tasks(self.customer_id)
        open_t = sum(1 for t in tasks if t["status"] in ("Pending", "In Progress"))
        fin = self.db.get_financial_summary(self.customer_id)
        hist = self.db.list_customer_history(self.customer_id, "all")

        self.p_stats_line.setText(
            f"Billed: ₹{fin['total_fee']:.0f}   •   Paid: ₹{fin['total_paid']:.0f}   •   Due: ₹{fin['balance_due']:.0f}"
        )
        self.btn_open_docs.setText(f"📁 Documents ({len(docs)})")
        self.btn_open_tasks.setText(f"✅ Tasks ({open_t} Open / {len(tasks)})")
        self.btn_open_history.setText(f"📜 History ({len(hist)})")
        self.btn_open_payments.setText(f"💰 Payment History (Due ₹{fin['balance_due']:.0f})")
        self._refresh_family_links()

    def _change_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Customer Photo", str(Path.home()), "Images (*.jpg *.jpeg *.png *.webp *.bmp)"
        )
        if path:
            self.db.set_customer_photo(self.customer_id, path)
            self.refresh_summary()

    def open_3d_id_card(self) -> None:
        try:
            from ui_3d_card import CR80CardWidget
        except ImportError:
            from app.ui_3d_card import CR80CardWidget  # type: ignore[no-redef]
        cust = self.db.get_customer(self.customer_id) or {}
        dlg = QDialog(self)
        dlg.setWindowTitle(f"3D ID Card — {cust.get('customer_code', '')} • {cust.get('name', '')}")
        dlg.resize(540, 380)
        lay = QVBoxLayout(dlg)
        card = CR80CardWidget(
            {
                "user_id": cust.get("customer_code", ""),
                "full_name": cust.get("name", ""),
                "phone": cust.get("phone", ""),
                "email": cust.get("email", ""),
                "address": cust.get("address", ""),
                "blood_group": cust.get("blood_group", "—") or "—",
                "tier": "VERIFIED MEMBER",
                "since": str(cust.get("created_at", "2026"))[:4],
            },
            dlg,
        )
        photo_path = cust.get("photo_path")
        if photo_path:
            card.canvas.set_customer(card.canvas.customer, photo_path=photo_path)
        lay.addWidget(card)
        dlg.exec()

    def open_qr_id_card(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        dlg = QrIdCardDialog(cust, photo_path=resolve_customer_photo(self.db, cust), parent=self)
        dlg.exec()

    def open_edit_customer_dialog(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        dlg = CustomerDialog(initial=cust, parent=self)
        if dlg.exec():
            self.db.update_customer(self.customer_id, **dlg.values())
            self.refresh_summary()

    def open_documents_popup(self) -> None:
        dlg = CustomerDocumentsDialog(self.db, self.customer_id, parent=self)
        dlg.exec()
        self.refresh_summary()

    def open_tasks_popup(self) -> None:
        dlg = CustomerTasksDialog(self.db, self.customer_id, parent=self)
        dlg.exec()
        self.refresh_summary()

    def open_history_popup(self) -> None:
        dlg = CustomerHistoryDialog(self.db, self.customer_id, parent=self)
        dlg.exec()
        self.refresh_summary()

    def open_payments_popup(self) -> None:
        dlg = CustomerPaymentsDialog(self.db, self.customer_id, parent=self)
        dlg.exec()
        self.refresh_summary()
