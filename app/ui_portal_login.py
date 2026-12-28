"""Polished PySide6 Login Dialog for Customer Desk Pro (Customer / ADMIN-1 / ADMIN-2)."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

try:
    from net_client import KeepAliveHttpClient, cache_base_dir, run_bg
    from ui_cloud_settings import CloudAndUpdaterDialog
    from ui_icons import svg_icon, svg_pixmap
    from ui_theme import (
        FROST_THEMES,
        GlowCard,
        apply_app_theme,
        paint_aurora_backdrop,
        try_apply_win_acrylic,
    )
except ImportError:
    from app.net_client import KeepAliveHttpClient, cache_base_dir, run_bg  # type: ignore[no-redef]
    from app.ui_cloud_settings import CloudAndUpdaterDialog  # type: ignore[no-redef]
    from app.ui_icons import svg_icon, svg_pixmap  # type: ignore[no-redef]
    from app.ui_theme import (  # type: ignore[no-redef]
        FROST_THEMES,
        GlowCard,
        apply_app_theme,
        paint_aurora_backdrop,
        try_apply_win_acrylic,
    )


DEFAULT_PORTAL_URL = "https://customer-desk-pro.onrender.com"


def _saved_url_file() -> Path:
    return cache_base_dir().parent / "portal_url.txt"


def load_saved_portal_url() -> str:
    p = _saved_url_file()
    if p.is_file():
        u = p.read_text(encoding="utf-8").strip()
        if u.startswith(("http://", "https://")):
            return u
    return DEFAULT_PORTAL_URL


def save_portal_url(url: str) -> None:
    try:
        _saved_url_file().write_text(url.strip(), encoding="utf-8")
    except OSError:
        pass


class PortalLoginDialog(QDialog):
    """Sleek Zero-Trust Sign In dialog shared across Linux & Windows."""

    def __init__(self, parent=None, default_url: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Customer Desk Pro — Secure Sign In")
        self.setMinimumWidth(460)
        self.session_token: str = ""
        self.user_info: dict = {}
        self.role_mode: str = "customer"
        self._theme_id = "frost-obsidian"
        apply_app_theme(self._theme_id)
        try_apply_win_acrylic(self)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 20)
        root.setSpacing(14)

        card = GlowCard(self)
        clay = QVBoxLayout(card)
        clay.setContentsMargins(22, 22, 22, 20)
        clay.setSpacing(12)

        hdr = QHBoxLayout()
        logo_lbl = QLabel()
        logo_lbl.setPixmap(svg_pixmap("shield", "#38BDF8", 34))
        logo_lbl.setStyleSheet("border:none;background:transparent;")
        hdr.addWidget(logo_lbl)
        title_col = QVBoxLayout()
        title = QLabel("Customer Desk Pro")
        title.setStyleSheet("font-size: 20px; font-weight: 800; border:none; background:transparent;")
        sub = QLabel("AES-256-GCM Vault · v4.0")
        sub.setStyleSheet("font-size: 12px; color: #7DD3FC; border:none; background:transparent;")
        title_col.addWidget(title)
        title_col.addWidget(sub)
        hdr.addLayout(title_col, 1)

        self.theme_btn = QPushButton()
        self.theme_btn.setIcon(svg_icon("palette", "#38BDF8", 16))
        self.theme_btn.setToolTip("Switch Frosted Theme")
        self.theme_btn.clicked.connect(self._cycle_theme)
        hdr.addWidget(self.theme_btn, 0, Qt.AlignTop)
        clay.addLayout(hdr)

        form = QFormLayout()
        form.setSpacing(10)

        self.url_edit = QLineEdit(default_url or load_saved_portal_url())
        self.url_edit.setPlaceholderText("https://customer-desk-pro.onrender.com or http://127.0.0.1:8080")
        self.url_row = QFrame()
        url_lay = QHBoxLayout(self.url_row)
        url_lay.setContentsMargins(0, 0, 0, 0)
        url_lay.addWidget(self.url_edit)
        self.url_row.setVisible(False)
        self.url_lbl = QLabel("Server URL:")
        self.url_lbl.setVisible(False)

        self.uid_edit = QLineEdit()
        self.uid_edit.setPlaceholderText("User ID (Customer, ADMIN-1 or ADMIN-2)")
        self.uid_edit.setMinimumHeight(38)

        pw_row = QHBoxLayout()
        pw_row.setSpacing(6)
        self.pw_edit = QLineEdit()
        self.pw_edit.setEchoMode(QLineEdit.Password)
        self.pw_edit.setPlaceholderText("Enter your password")
        self.pw_edit.setMinimumHeight(38)
        self.pw_edit.returnPressed.connect(self._do_login)
        self.toggle_pw_btn = QPushButton("Show")
        self.toggle_pw_btn.setFixedWidth(64)
        self.toggle_pw_btn.setMinimumHeight(38)
        self.toggle_pw_btn.clicked.connect(self._toggle_pw)
        pw_row.addWidget(self.pw_edit, 1)
        pw_row.addWidget(self.toggle_pw_btn)

        form.addRow(self.url_lbl, self.url_row)
        form.addRow("User ID:", self.uid_edit)
        form.addRow("Password:", pw_row)
        clay.addLayout(form)

        self.login_btn = QPushButton("Sign In Securely")
        self.login_btn.setProperty("accent", "cyan")
        self.login_btn.setMinimumHeight(42)
        self.login_btn.clicked.connect(self._do_login)
        clay.addWidget(self.login_btn)

        util_row = QHBoxLayout()
        util_row.setSpacing(8)
        btn_srv = QPushButton("Server / Updates")
        btn_srv.clicked.connect(self._toggle_server_or_tools)
        btn_fg = QPushButton("Forgot Password?")
        btn_fg.clicked.connect(self._open_forgot_dialog)
        btn_exit = QPushButton("Exit")
        btn_exit.setProperty("accent", "danger")
        btn_exit.clicked.connect(self.reject)
        util_row.addWidget(btn_srv)
        util_row.addWidget(btn_fg)
        util_row.addStretch()
        util_row.addWidget(btn_exit)
        clay.addLayout(util_row)

        root.addWidget(card)
        QApplication.processEvents()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        paint_aurora_backdrop(self, p, self._theme_id)
        p.end()

    def _cycle_theme(self) -> None:
        keys = list(FROST_THEMES.keys())
        idx = (keys.index(self._theme_id) + 1) % len(keys) if self._theme_id in keys else 0
        self._theme_id = apply_app_theme(keys[idx])
        self.update()

    def _toggle_pw(self) -> None:
        is_pw = self.pw_edit.echoMode() == QLineEdit.Password
        self.pw_edit.setEchoMode(QLineEdit.Normal if is_pw else QLineEdit.Password)
        self.toggle_pw_btn.setText("Hide" if is_pw else "Show")

    def _toggle_server_or_tools(self) -> None:
        vis = not self.url_row.isVisible()
        self.url_row.setVisible(vis)
        self.url_lbl.setVisible(vis)
        if not vis:
            dlg = CloudAndUpdaterDialog(self, default_portal_url=self.url_edit.text().strip() or DEFAULT_PORTAL_URL)
            dlg.exec()
            if dlg.url_edit.text().strip():
                self.url_edit.setText(dlg.url_edit.text().strip())

    def _open_forgot_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Forgot Password / Admin Recovery")
        dlg.setMinimumWidth(420)
        lay = QVBoxLayout(dlg)
        form = QFormLayout()
        ed_uid = QLineEdit(self.uid_edit.text().strip())
        ed_phone = QLineEdit()
        ed_phone.setPlaceholderText("Registered mobile (Customer reset request)")
        form.addRow("User ID:", ed_uid)
        form.addRow("Phone:", ed_phone)
        lay.addLayout(form)
        row = QHBoxLayout()
        btn_req = QPushButton("Send Customer Reset Request")
        btn_req.setProperty("accent", "primary")
        btn_adm = QPushButton("Admin Recovery / Updates")
        row.addWidget(btn_req)
        row.addWidget(btn_adm)
        lay.addLayout(row)

        def _send() -> None:
            base = self.url_edit.text().strip().rstrip("/")
            try:
                res = KeepAliveHttpClient(base).request_json(
                    "POST",
                    "/api/auth/forgot",
                    {"user_id": ed_uid.text().strip(), "phone": ed_phone.text().strip()},
                )
                QMessageBox.information(dlg, "Request Sent", str(res.get("message", "Reset request logged.")))
                dlg.accept()
            except Exception as exc:
                QMessageBox.warning(dlg, "Error", str(exc))

        def _open_adm_tools() -> None:
            dlg.accept()
            CloudAndUpdaterDialog(self, default_portal_url=self.url_edit.text().strip() or DEFAULT_PORTAL_URL).exec()

        btn_req.clicked.connect(_send)
        btn_adm.clicked.connect(_open_adm_tools)
        dlg.exec()

    def _do_login(self) -> None:
        base = self.url_edit.text().strip().rstrip("/")
        uid = self.uid_edit.text().strip()
        pw = self.pw_edit.text()
        if not base or not uid or not pw:
            QMessageBox.warning(self, "Missing Info", "Please enter Server URL, User ID, and Password.")
            return
        save_portal_url(base)

        self.login_btn.setEnabled(False)
        self.login_btn.setText("Authenticating...")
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
            self.login_btn.setText("Sign In Securely")
            mode = res.get("mode")
            data = res.get("data") or {}
            if mode == "admin":
                adm_info = data.get("admin", {})
                if data.get("requires_password2") or bool(adm_info.get("is_owner")):
                    p2_dlg = QDialog(self)
                    p2_dlg.setWindowTitle("ADMIN-2 — 2nd Master Password Required")
                    p2_dlg.setMinimumWidth(380)
                    p2_form = QFormLayout(p2_dlg)
                    ed_p2 = QLineEdit()
                    ed_p2.setEchoMode(QLineEdit.Password)
                    ed_p2.setPlaceholderText("Enter 2nd Master Password")
                    p2_form.addRow("Password 2:", ed_p2)
                    p2_btn = QPushButton("Verify & Unlock ADMIN-2")
                    p2_btn.setProperty("accent", "emerald")
                    p2_form.addRow("", p2_btn)
                    p2_btn.clicked.connect(p2_dlg.accept)
                    ed_p2.returnPressed.connect(p2_dlg.accept)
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
            self.login_btn.setText("Sign In Securely")
            QMessageBox.critical(self, "Connection Error", msg)

        run_bg(self, _auth_work, _on_done, _on_err)
