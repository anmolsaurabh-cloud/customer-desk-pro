"""Native PySide6 Login Dialog for Customer Desk Pro Unified Portal (Customer / ADMIN-1 / ADMIN-2)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

try:
    from net_client import KeepAliveHttpClient, run_bg
except ImportError:
    from app.net_client import KeepAliveHttpClient, run_bg  # type: ignore[no-redef]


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

        self.login_btn.setEnabled(False)
        self.login_btn.setText("Signing in...")
        client = KeepAliveHttpClient(base)

        def _auth_work() -> dict:
            for endpoint, body, mode in (
                ("/api/admin/login", {"admin_id": uid, "password": pw}, "admin"),
                ("/api/auth/login", {"user_id": uid, "password": pw}, "customer"),
            ):
                status, raw = client.request_raw(
                    "POST",
                    endpoint,
                    body=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    timeout=18.0,
                )
                obj = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
                if 200 <= status < 300 and obj.get("ok"):
                    return {"mode": mode, "data": obj}
                if status not in (401, 403, 404):
                    raise RuntimeError(str(obj.get("error") or f"HTTP {status}"))
            return {"mode": "none"}

        def _on_done(res: dict) -> None:
            self.login_btn.setEnabled(True)
            self.login_btn.setText("Sign In")
            mode = res.get("mode")
            data = res.get("data") or {}
            if mode == "admin":
                adm_info = data.get("admin", {})
                if data.get("requires_password2") or bool(adm_info.get("is_owner")):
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
                    try:
                        verified = client.request_json(
                            "POST",
                            "/api/admin/verify-p2",
                            {"preauth_token": data.get("preauth_token", ""), "password2": ed_p2.text()},
                            timeout=18.0,
                        )
                        data = verified
                        adm_info = data.get("admin", adm_info)
                    except Exception as exc:
                        QMessageBox.warning(self, "Verification Failed", str(exc))
                        return
                self.session_token = str(data.get("token", ""))
                self.user_info = adm_info
                self.role_mode = "admin"
                self.accept()
                return
            if mode == "customer":
                self.session_token = str(data.get("token", ""))
                self.user_info = data.get("customer", {})
                self.role_mode = "customer"
                self.accept()
                return
            QMessageBox.warning(self, "Login Failed", "Invalid User ID or Password.")

        def _on_err(msg: str) -> None:
            self.login_btn.setEnabled(True)
            self.login_btn.setText("Sign In")
            QMessageBox.critical(self, "Connection Error", msg)

        run_bg(self, _auth_work, _on_done, _on_err)
