"""Native PySide6 Admin Console Window (ADMIN-1 Support & ADMIN-2 Full Owner).

Synced live with the shared `portal/` backend (zero webview).
- ADMIN-1: Customer list + password-gated Unlock -> opens full CustomerPortalWindow, Tasks/Calendar, Payments & History.
- ADMIN-2: All of the above PLUS +New Customer, Edit / Reset Password, direct Open Vault (no password), and Categories.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

try:
    from ui_customer_window import CustomerPortalWindow
    from ui_theme import STUDIO_QSS
except ImportError:
    from app.ui_customer_window import CustomerPortalWindow  # type: ignore[no-redef]
    from app.ui_theme import STUDIO_QSS  # type: ignore[no-redef]


class AdminPortalWindow(QDialog):
    def __init__(self, base_url: str, token: str, admin_info: dict, parent=None) -> None:
        super().__init__(parent)
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.admin_info = dict(admin_info or {})
        self.admin_id = str(self.admin_info.get("admin_id", "")).upper()
        self.is_owner = bool(
            self.admin_info.get("is_owner")
            or self.admin_info.get("role") == "backup_admin"
            or self.admin_id == "ADMIN-2"
        )
        self.customers: list[dict] = []
        self.tasks: list[dict] = []

        role_lbl = "Full Owner Access" if self.is_owner else "Support Mode"
        self.setWindowTitle(f"Customer Desk Pro — {self.admin_id} ({role_lbl})")
        self.resize(1120, 680)
        self.setStyleSheet(STUDIO_QSS)

        root = QVBoxLayout(self)
        hdr = QHBoxLayout()
        title = QLabel(f"<b>{self.admin_info.get('display_name', self.admin_id)}</b> &nbsp; [{role_lbl}]")
        title.setStyleSheet("font-size:15px;")
        hdr.addWidget(title)
        hdr.addStretch()
        btn_ref = QPushButton("Refresh All")
        btn_ref.clicked.connect(self.refresh_all)
        hdr.addWidget(btn_ref)
        root.addLayout(hdr)

        tabs = QTabWidget()

        # ── Tab 1: Customers ────────────────────────────────────────────────
        cust_tab = QWidget()
        cl = QVBoxLayout(cust_tab)
        self.cust_search = QLineEdit()
        self.cust_search.setPlaceholderText("Search customers by name, ID, or phone...")
        self.cust_search.textChanged.connect(self._render_customers)
        cl.addWidget(self.cust_search)
        self.cust_list = QListWidget()
        self.cust_list.setStyleSheet(
            "QListWidget { background:#0e1628; border:1px solid #1e2d4a; border-radius:12px; padding:6px; }"
            "QListWidget::item { padding:4px; border-radius:10px; margin-bottom:4px; }"
            "QListWidget::item:selected { background:#1d4ed8; }"
        )
        self.cust_list.itemDoubleClicked.connect(
            lambda _it: self.open_vault_direct() if self.is_owner else self.unlock_customer()
        )
        cl.addWidget(self.cust_list, 1)
        c_btns = QHBoxLayout()
        if self.is_owner:
            b_new = QPushButton("+ New Customer")
            b_new.clicked.connect(self.new_customer)
            b_edit = QPushButton("Edit / Reset PW")
            b_edit.clicked.connect(self.edit_customer)
            b_open = QPushButton("Open Vault (Direct)")
            b_open.clicked.connect(self.open_vault_direct)
            b_adm = QPushButton("Manage Admins (ADMIN-1 / ADMIN-2)")
            b_adm.clicked.connect(self.open_manage_admins)
            c_btns.addWidget(b_new)
            c_btns.addWidget(b_edit)
            c_btns.addWidget(b_open)
            c_btns.addWidget(b_adm)
        else:
            b_new1 = QPushButton("+ New Customer")
            b_new1.clicked.connect(self.new_customer)
            b_unlock = QPushButton("Unlock Customer Vault (Password)")
            b_unlock.clicked.connect(self.unlock_customer)
            b_del = QPushButton("Delete (Move to Trash)")
            b_del.clicked.connect(self.delete_customer)
            b_trash = QPushButton("Trash / Recover (30 Days)")
            b_trash.clicked.connect(self.open_trash_dialog)
            c_btns.addWidget(b_new1)
            c_btns.addWidget(b_unlock)
            c_btns.addWidget(b_del)
            c_btns.addWidget(b_trash)
        c_btns.addStretch()
        cl.addLayout(c_btns)
        tabs.addTab(cust_tab, "Customers")

        # ── Tab 2: Tasks & Calendar ─────────────────────────────────────────
        task_tab = QWidget()
        tl = QVBoxLayout(task_tab)
        self.task_list = QListWidget()
        tl.addWidget(self.task_list, 1)
        t_btns = QHBoxLayout()
        b_add_t = QPushButton("+ Add Task (Calendar / GST / Discount)")
        b_add_t.clicked.connect(self.add_task)
        b_done_t = QPushButton("Mark Selected Completed")
        b_done_t.clicked.connect(self.complete_selected_task)
        t_btns.addWidget(b_add_t)
        t_btns.addWidget(b_done_t)
        t_btns.addStretch()
        tl.addLayout(t_btns)
        tabs.addTab(task_tab, "Tasks & Calendar")

        # ── Tab 3: Payments & History ───────────────────────────────────────
        pay_tab = QWidget()
        pl = QVBoxLayout(pay_tab)
        self.pay_total_lbl = QLabel("Total Collection: ₹0.00")
        self.pay_total_lbl.setStyleSheet("font-size:15px;font-weight:bold;color:#34d399;")
        pl.addWidget(self.pay_total_lbl)
        self.pay_list = QListWidget()
        pl.addWidget(self.pay_list, 1)
        b_add_p = QPushButton("+ Record Payment")
        b_add_p.clicked.connect(self.add_payment)
        pl.addWidget(b_add_p)
        tabs.addTab(pay_tab, "Payments & History")

        root.addWidget(tabs, 1)
        self.refresh_all()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "User-Agent": "CustomerDeskPro-Desktop/2.5",
        }

    def _api(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=self._headers(), method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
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

    def refresh_all(self) -> None:
        try:
            cres = self._api("GET", "/api/admin/customers")
            self.customers = cres.get("customers", [])
            self._render_customers()
        except Exception as exc:
            QMessageBox.warning(self, "Customers Error", str(exc))

        try:
            tres = self._api("GET", "/api/admin/tasks")
            self.tasks = tres.get("tasks", [])
            self.task_list.clear()
            for t in self.tasks:
                self.task_list.addItem(
                    f"[{t.get('status', 'pending').upper()}]  {t.get('title', '')}  —  Due: {t.get('due_date', '—') or '—'}  |  ₹{t.get('total_payable') or t.get('amount') or 0}"
                )
        except Exception:
            pass

        try:
            pres = self._api("GET", "/api/admin/payments")
            self.pay_total_lbl.setText(f"Total Collection: ₹{float(pres.get('total_amount', 0)):.2f}")
            self.pay_list.clear()
            for p in pres.get("payments", []):
                self.pay_list.addItem(
                    f"₹{p.get('amount', 0)}  •  {p.get('note', 'Payment') or 'Payment'}  —  {p.get('paid_date', '') or p.get('created_at', '')[:10]}"
                )
        except Exception:
            pass

    def _render_customers(self) -> None:
        from PySide6.QtWidgets import QListWidgetItem
        q = self.cust_search.text().strip().lower() if hasattr(self, "cust_search") else ""
        self.filtered_customers = [
            c for c in self.customers
            if not q
            or q in str(c.get("full_name", "")).lower()
            or q in str(c.get("user_id", "")).lower()
            or q in str(c.get("phone", "")).lower()
        ]
        self.cust_list.clear()
        for c in self.filtered_customers:
            it = QListWidgetItem(self.cust_list)
            card = QLabel(
                f"<div style='line-height:1.45'>"
                f"<b style='color:#f8fafc;font-size:13px'>{c.get('full_name', '')}</b>"
                f" &nbsp; <span style='color:#7dd3fc;font-size:11px'>[{c.get('user_id', '')}]</span><br>"
                f"<span style='color:#94a3b8;font-size:11px'>{c.get('phone', 'No phone') or 'No phone'}  •  {c.get('doc_count', 0)} docs</span>"
                f"</div>"
            )
            card.setStyleSheet("background:#111c33; border:1px solid #24365a; border-radius:10px; padding:10px 14px;")
            card.setMinimumHeight(62)
            sh = card.sizeHint()
            sh.setHeight(max(66, sh.height() + 12))
            it.setSizeHint(sh)
            self.cust_list.addItem(it)
            self.cust_list.setItemWidget(it, card)

    def _selected_customer(self) -> dict | None:
        items = getattr(self, "filtered_customers", self.customers)
        idx = self.cust_list.currentRow()
        if idx < 0 or idx >= len(items):
            QMessageBox.information(self, "Select Customer", "Please select a customer first.")
            return None
        return items[idx]

    def unlock_customer(self) -> None:
        cust = self._selected_customer()
        if not cust:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Unlock {cust.get('full_name', '')} ({cust.get('user_id', '')})")
        form = QFormLayout(dlg)
        ed_pw = QLineEdit()
        ed_pw.setEchoMode(QLineEdit.Password)
        form.addRow("Customer Password:", ed_pw)
        btn = QPushButton("Verify & Open Vault")
        form.addRow("", btn)

        def _go() -> None:
            try:
                res = self._api("POST", "/api/auth/login", {"user_id": cust["user_id"], "password": ed_pw.text()})
                dlg.accept()
                CustomerPortalWindow(self.base_url, res["token"], res["customer"], self).exec()
            except Exception as exc:
                QMessageBox.warning(dlg, "Unlock Failed", str(exc))

        btn.clicked.connect(_go)
        dlg.exec()

    def open_vault_direct(self) -> None:
        cust = self._selected_customer()
        if not cust:
            return
        try:
            res = self._api("POST", "/api/admin/impersonate", {"customer_id": cust["id"]})
            CustomerPortalWindow(self.base_url, res["token"], res["customer"], self).exec()
        except Exception as exc:
            QMessageBox.warning(self, "Error", str(exc))

    def open_manage_admins(self) -> None:
        from PySide6.QtWidgets import QCheckBox, QComboBox
        dlg = QDialog(self)
        dlg.setWindowTitle("Master Admin — Manage ADMIN-1 / ADMIN-2")
        dlg.setMinimumWidth(440)
        dlg.setStyleSheet(STUDIO_QSS)
        form = QFormLayout(dlg)
        cb_target = QComboBox()
        cb_target.addItems(["ADMIN-1", "ADMIN-2"])

        chk_u = QCheckBox("Change Username")
        ed_uid = QLineEdit()
        ed_uid.setPlaceholderText("New Admin Username")
        ed_uid.setEnabled(False)
        chk_u.toggled.connect(ed_uid.setEnabled)

        chk_p1 = QCheckBox("Change Password 1")
        ed_p1 = QLineEdit()
        ed_p1.setEchoMode(QLineEdit.Password)
        ed_p1.setPlaceholderText("New Password 1")
        ed_p1.setEnabled(False)
        chk_p1.toggled.connect(ed_p1.setEnabled)

        chk_p2 = QCheckBox("Change Password 2 (Master Key)")
        ed_p2 = QLineEdit()
        ed_p2.setEchoMode(QLineEdit.Password)
        ed_p2.setPlaceholderText("New Password 2")
        ed_p2.setEnabled(False)
        chk_p2.toggled.connect(ed_p2.setEnabled)

        def _sync_target(t: str) -> None:
            is_a2 = t == "ADMIN-2"
            chk_p2.setVisible(is_a2)
            ed_p2.setVisible(is_a2)
            if not is_a2:
                chk_p2.setChecked(False)

        cb_target.currentTextChanged.connect(_sync_target)
        _sync_target(cb_target.currentText())

        form.addRow("Target Admin:", cb_target)
        form.addRow(chk_u, ed_uid)
        form.addRow(chk_p1, ed_p1)
        form.addRow(chk_p2, ed_p2)
        btn = QPushButton("Save Selected Changes")
        form.addRow("", btn)

        def _save() -> None:
            payload = {
                "target_admin_id": cb_target.currentText(),
                "new_admin_id": ed_uid.text().strip() if chk_u.isChecked() and ed_uid.text().strip() else None,
                "new_password": ed_p1.text() if chk_p1.isChecked() and ed_p1.text() else None,
                "new_password2": ed_p2.text() if chk_p2.isChecked() and ed_p2.text() else None,
            }
            if not any((payload["new_admin_id"], payload["new_password"], payload["new_password2"])):
                QMessageBox.information(dlg, "Nothing Selected", "Check at least one field to update.")
                return
            try:
                self._api("POST", "/api/admin/manage-admins", payload)
                QMessageBox.information(dlg, "Updated", f"{cb_target.currentText()} updated successfully!")
                dlg.accept()
            except Exception as exc:
                QMessageBox.warning(dlg, "Error", str(exc))

        btn.clicked.connect(_save)
        dlg.exec()

    def delete_customer(self) -> None:
        cust = self._selected_customer()
        if not cust:
            return
        if QMessageBox.question(self, "Move to Trash", f"Move '{cust.get('full_name', '')}' to Trash? Recoverable for 30 days.") != QMessageBox.Yes:
            return
        try:
            self._api("POST", f"/api/admin/customers/{cust['id']}/delete", {})
            self.refresh_all()
        except Exception as exc:
            QMessageBox.warning(self, "Error", str(exc))

    def open_trash_dialog(self) -> None:
        try:
            deleted = self._api("GET", "/api/admin/customers/trash").get("customers", [])
        except Exception as exc:
            QMessageBox.warning(self, "Error", str(exc))
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Trash — Recover Deleted Customers (30 Days)")
        dlg.resize(620, 420)
        dlg.setStyleSheet(STUDIO_QSS)
        lay = QVBoxLayout(dlg)
        lst = QListWidget()
        for c in deleted:
            lst.addItem(f"{c.get('full_name', '')}  [{c.get('user_id', '')}]  —  Deleted: {c.get('deleted_at', '')}")
        lay.addWidget(lst, 1)
        btn = QPushButton("Restore Selected Customer")
        lay.addWidget(btn)

        def _restore() -> None:
            idx = lst.currentRow()
            if idx < 0 or idx >= len(deleted):
                return
            try:
                self._api("POST", f"/api/admin/customers/{deleted[idx]['id']}/restore", {})
                QMessageBox.information(dlg, "Restored", "Customer restored successfully!")
                dlg.accept()
                self.refresh_all()
            except Exception as exc:
                QMessageBox.warning(dlg, "Error", str(exc))

        btn.clicked.connect(_restore)
        dlg.exec()

    def new_customer(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Create New Customer")
        dlg.setStyleSheet(STUDIO_QSS)
        form = QFormLayout(dlg)
        u, n, ph, em, addr, pw = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        pw.setEchoMode(QLineEdit.Password)
        form.addRow("User ID:", u)
        form.addRow("Full Name:", n)
        form.addRow("Phone:", ph)
        form.addRow("Email:", em)
        form.addRow("Address:", addr)
        form.addRow("Password:", pw)
        btn = QPushButton("Create")
        form.addRow("", btn)

        def _save() -> None:
            try:
                self._api(
                    "POST",
                    "/api/admin/customers",
                    {
                        "user_id": u.text().strip(),
                        "full_name": n.text().strip(),
                        "phone": ph.text().strip(),
                        "email": em.text().strip(),
                        "address": addr.text().strip(),
                        "password": pw.text(),
                    },
                )
                dlg.accept()
                self.refresh_all()
            except Exception as exc:
                QMessageBox.warning(dlg, "Error", str(exc))

        btn.clicked.connect(_save)
        dlg.exec()

    def edit_customer(self) -> None:
        cust = self._selected_customer()
        if not cust:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Edit {cust.get('user_id', '')}")
        dlg.setStyleSheet(STUDIO_QSS)
        form = QFormLayout(dlg)
        u = QLineEdit(str(cust.get("user_id", "")))
        n = QLineEdit(str(cust.get("full_name", "")))
        ph = QLineEdit(str(cust.get("phone", "")))
        em = QLineEdit(str(cust.get("email", "")))
        addr = QLineEdit(str(cust.get("address", "")))
        pw = QLineEdit()
        pw.setEchoMode(QLineEdit.Password)
        pw.setPlaceholderText("Leave blank to keep current")
        form.addRow("User ID:", u)
        form.addRow("Full Name:", n)
        form.addRow("Phone:", ph)
        form.addRow("Email:", em)
        form.addRow("Address:", addr)
        form.addRow("New Password:", pw)
        btn = QPushButton("Save Changes")
        form.addRow("", btn)

        def _save() -> None:
            try:
                self._api(
                    "PUT",
                    f"/api/admin/customers/{cust['id']}",
                    {
                        "user_id": u.text().strip(),
                        "full_name": n.text().strip(),
                        "phone": ph.text().strip(),
                        "email": em.text().strip(),
                        "address": addr.text().strip(),
                        "new_password": pw.text(),
                    },
                )
                dlg.accept()
                self.refresh_all()
            except Exception as exc:
                QMessageBox.warning(dlg, "Error", str(exc))

        btn.clicked.connect(_save)
        dlg.exec()

    def add_task(self) -> None:
        from PySide6.QtWidgets import QComboBox
        dlg = QDialog(self)
        dlg.setWindowTitle("Add Task (Linked to Customer)")
        dlg.setStyleSheet(STUDIO_QSS)
        form = QFormLayout(dlg)
        cb_cust = QComboBox()
        for c in self.customers:
            cb_cust.addItem(f"{c.get('full_name', '')} [{c.get('user_id', '')}]", c.get("id"))
        t = QLineEdit()
        d = QLineEdit()
        d.setPlaceholderText("YYYY-MM-DD")
        amt = QDoubleSpinBox(); amt.setMaximum(999999)
        disc = QDoubleSpinBox(); disc.setMaximum(999999)
        gst = QDoubleSpinBox(); gst.setMaximum(100)
        form.addRow("Customer:", cb_cust)
        form.addRow("Title:", t)
        form.addRow("Due Date:", d)
        form.addRow("Base Charge ₹:", amt)
        form.addRow("Discount ₹:", disc)
        form.addRow("GST %:", gst)
        btn = QPushButton("Save Task")
        form.addRow("", btn)

        def _save() -> None:
            try:
                self._api(
                    "POST",
                    "/api/admin/tasks",
                    {
                        "customer_id": cb_cust.currentData(),
                        "title": t.text().strip(),
                        "due_date": d.text().strip(),
                        "amount": amt.value(),
                        "discount": disc.value(),
                        "gst_pct": gst.value(),
                    },
                )
                dlg.accept()
                self.refresh_all()
            except Exception as exc:
                QMessageBox.warning(dlg, "Error", str(exc))

        btn.clicked.connect(_save)
        dlg.exec()

    def complete_selected_task(self) -> None:
        idx = self.task_list.currentRow()
        if idx < 0 or idx >= len(self.tasks):
            return
        tid = self.tasks[idx]["id"]
        try:
            self._api("POST", f"/api/admin/tasks/{tid}/complete", {})
            self.refresh_all()
        except Exception as exc:
            QMessageBox.warning(self, "Error", str(exc))

    def add_payment(self) -> None:
        from PySide6.QtWidgets import QComboBox
        dlg = QDialog(self)
        dlg.setWindowTitle("Record Payment (Linked to Customer)")
        dlg.setStyleSheet(STUDIO_QSS)
        form = QFormLayout(dlg)
        cb_cust = QComboBox()
        for c in self.customers:
            cb_cust.addItem(f"{c.get('full_name', '')} [{c.get('user_id', '')}]", c.get("id"))
        cb_task = QComboBox()

        def _sync_tasks() -> None:
            cb_task.clear()
            cb_task.addItem("General / Account Payment", None)
            cid = cb_cust.currentData()
            for t in self.tasks:
                if t.get("customer_id") == cid:
                    cb_task.addItem(
                        f"{t.get('title', '')}  (₹{t.get('total_payable') or t.get('amount') or 0} | {t.get('status', 'pending')})",
                        t.get("title", ""),
                    )

        cb_cust.currentIndexChanged.connect(_sync_tasks)
        _sync_tasks()
        amt = QDoubleSpinBox(); amt.setMaximum(999999)
        d = QLineEdit(); d.setPlaceholderText("YYYY-MM-DD")
        note = QLineEdit()
        form.addRow("Customer:", cb_cust)
        form.addRow("For Task:", cb_task)
        form.addRow("Amount ₹:", amt)
        form.addRow("Paid Date:", d)
        form.addRow("Note:", note)
        btn = QPushButton("Save Payment")
        form.addRow("", btn)

        def _save() -> None:
            t_label = cb_task.currentData()
            final_note = f"[{t_label}] {note.text().strip()}".strip() if t_label else note.text().strip()
            try:
                self._api(
                    "POST",
                    "/api/admin/payments",
                    {
                        "customer_id": cb_cust.currentData(),
                        "amount": amt.value(),
                        "paid_date": d.text().strip(),
                        "note": final_note,
                    },
                )
                dlg.accept()
                self.refresh_all()
            except Exception as exc:
                QMessageBox.warning(dlg, "Error", str(exc))

        btn.clicked.connect(_save)
        dlg.exec()
