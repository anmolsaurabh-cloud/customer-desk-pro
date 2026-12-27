"""Native PySide6 Login Dialog for Customer Desk Pro Unified Portal (Customer / ADMIN-1 / ADMIN-2)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)


DEFAULT_PORTAL_URL = "https://customer-desk-pro.onrender.com"


class PortalLoginDialog(QDialog):
    """Authenticates Desktop users against the shared `portal/` backend."""

    def __init__(self, parent=None, default_url: str = DEFAULT_PORTAL_URL) -> None:
        super().__init__(parent)
        self.setWindowTitle("Customer Desk Pro — Sign In")
        self.setMinimumWidth(400)
        self.session_token: str = ""
        self.user_info: dict = {}
        self.role_mode: str = "customer"

        layout = QVBoxLayout(self)
        title = QLabel("Customer Desk Pro")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(title)

        form = QFormLayout()
        self.url_edit = QLineEdit(default_url)
        self.url_edit.setVisible(False)
        self.uid_edit = QLineEdit()
        self.uid_edit.setPlaceholderText("Enter your User ID")
        self.pw_edit = QLineEdit()
        self.pw_edit.setEchoMode(QLineEdit.Password)
        self.pw_edit.setPlaceholderText("Enter your Password")

        form.addRow("User ID:", self.uid_edit)
        form.addRow("Password:", self.pw_edit)
        layout.addLayout(form)

        btns = QHBoxLayout()
        self.login_btn = QPushButton("Sign In")
        self.login_btn.clicked.connect(self._do_login)
        cancel_btn = QPushButton("Exit")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)
        btns.addWidget(self.login_btn)
        layout.addLayout(btns)

    def _do_login(self) -> None:
        base = self.url_edit.text().strip().rstrip("/")
        uid = self.uid_edit.text().strip()
        pw = self.pw_edit.text()
        if not base or not uid or not pw:
            QMessageBox.warning(self, "Missing Info", "Please enter Server URL, User ID, and Password.")
            return
        def _try_post(endpoint: str, payload: dict, *, raise_on_401: bool = False) -> dict | None:
            req = urllib.request.Request(
                f"{base}{endpoint}",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "CustomerDeskPro-Desktop/2.5",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return data if data.get("ok") else None
            except urllib.error.HTTPError as exc:
                err_txt = ""
                try:
                    err_obj = json.loads(exc.read().decode("utf-8", errors="ignore"))
                    err_txt = str(err_obj.get("error", ""))
                except Exception:
                    pass
                if exc.code in (401, 403, 404) and not raise_on_401:
                    return None
                raise RuntimeError(err_txt or f"HTTP {exc.code}") from exc

        try:
            # Auto-detect Admin (ADMIN-1 / ADMIN-2) vs Customer from the single User ID + Password
            adm = _try_post("/api/admin/login", {"admin_id": uid, "password": pw})
            if adm:
                adm_info = adm.get("admin", {})
                if adm.get("requires_password2") or bool(adm_info.get("is_owner")):
                    # Step 2: Real backend 2nd Master Password verification for ADMIN-2
                    p2_dlg = QDialog(self)
                    p2_dlg.setWindowTitle("ADMIN-2 — 2nd Master Password Required")
                    p2_dlg.setMinimumWidth(360)
                    p2_form = QFormLayout(p2_dlg)
                    ed_p2 = QLineEdit()
                    ed_p2.setEchoMode(QLineEdit.Password)
                    ed_p2.setPlaceholderText("Enter 2nd Master Password")
                    p2_form.addRow("Password 2:", ed_p2)
                    p2_btn = QPushButton("Verify & Unlock ADMIN-2")
                    p2_form.addRow("", p2_btn)
                    p2_btn.clicked.connect(p2_dlg.accept)
                    if not p2_dlg.exec() or not ed_p2.text().strip():
                        QMessageBox.warning(self, "Cancelled", "2nd Master Password is required for ADMIN-2.")
                        return
                    verified = _try_post(
                        "/api/admin/verify-p2",
                        {"preauth_token": adm.get("preauth_token", ""), "password2": ed_p2.text()},
                        raise_on_401=True,
                    )
                    if not verified:
                        QMessageBox.warning(self, "Verification Failed", "Invalid 2nd Master Password.")
                        return
                    adm = verified
                    adm_info = adm.get("admin", adm_info)
                self.session_token = str(adm.get("token", ""))
                self.user_info = adm_info
                self.role_mode = "admin"
                self.accept()
                return
            cust = _try_post("/api/auth/login", {"user_id": uid, "password": pw})
            if cust:
                self.session_token = str(cust.get("token", ""))
                self.user_info = cust.get("customer", {})
                self.role_mode = "customer"
                self.accept()
                return
            QMessageBox.warning(self, "Login Failed", "Invalid User ID or Password.")
        except Exception as exc:
            QMessageBox.critical(self, "Connection Error", str(exc))
