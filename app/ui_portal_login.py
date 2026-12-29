"""Polished PySide6 Login & Sign-Up Dialog for Customer Desk Pro (v4.1.0)."""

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
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

try:
    from net_client import KeepAliveHttpClient, cache_base_dir, run_bg, validate_portal_url
    from ui_cloud_settings import CloudAndUpdaterDialog
    from ui_icons import svg_icon, svg_pixmap
    from ui_theme import (
        FROST_THEMES,
        GlowCard,
        apply_app_theme,
        load_saved_theme_id,
        paint_aurora_backdrop,
        theme_tokens,
        try_apply_win_acrylic,
    )
except ImportError:
    from app.net_client import KeepAliveHttpClient, cache_base_dir, run_bg, validate_portal_url  # type: ignore[no-redef]
    from app.ui_cloud_settings import CloudAndUpdaterDialog  # type: ignore[no-redef]
    from app.ui_icons import svg_icon, svg_pixmap  # type: ignore[no-redef]
    from app.ui_theme import (  # type: ignore[no-redef]
        FROST_THEMES,
        GlowCard,
        apply_app_theme,
        load_saved_theme_id,
        paint_aurora_backdrop,
        theme_tokens,
        try_apply_win_acrylic,
    )


DEFAULT_PORTAL_URL = "https://customer-desk-pro.onrender.com"


def _saved_url_file() -> Path:
    return cache_base_dir().parent / "portal_url.txt"


def load_saved_portal_url() -> str:
    p = _saved_url_file()
    if p.is_file():
        u = p.read_text(encoding="utf-8").strip()
        try:
            return validate_portal_url(u)
        except Exception:
            pass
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
        self.setMinimumSize(340, 380)
        self.resize(470, 560)
        self.session_token: str = ""
        self.user_info: dict = {}
        self.role_mode: str = "customer"
        self._theme_id = apply_app_theme(load_saved_theme_id())
        try_apply_win_acrylic(self)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        card = GlowCard(scroll)
        clay = QVBoxLayout(card)
        clay.setContentsMargins(22, 22, 22, 20)
        clay.setSpacing(12)

        hdr = QHBoxLayout()
        self._logo_lbl = QLabel()
        self._logo_lbl.setStyleSheet("border:none;background:transparent;")
        hdr.addWidget(self._logo_lbl)
        title_col = QVBoxLayout()
        title = QLabel("Customer Desk Pro")
        title.setStyleSheet("font-size: 20px; font-weight: 800; border:none; background:transparent;")
        self._sub_lbl = QLabel("v4.2.1")
        self._sub_lbl.setStyleSheet("font-size: 12px; border:none; background:transparent;")
        title_col.addWidget(title)
        title_col.addWidget(self._sub_lbl)
        hdr.addLayout(title_col, 1)

        btn_about = QPushButton("About")
        btn_about.clicked.connect(self._show_about)
        hdr.addWidget(btn_about, 0, Qt.AlignTop)

        self.theme_btn = QPushButton()
        self.theme_btn.setToolTip("Switch Frosted Theme")
        self.theme_btn.clicked.connect(self._cycle_theme)
        hdr.addWidget(self.theme_btn, 0, Qt.AlignTop)
        clay.addLayout(hdr)
        self._apply_theme_colors()

        # Side-by-side Sign In | Sign Up switcher
        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        self.tab_signin_btn = QPushButton("Sign In")
        self.tab_signin_btn.setProperty("accent", "cyan")
        self.tab_signup_btn = QPushButton("Sign Up")
        mode_row.addWidget(self.tab_signin_btn, 1)
        mode_row.addWidget(self.tab_signup_btn, 1)
        clay.addLayout(mode_row)

        self.url_edit = QLineEdit(default_url or load_saved_portal_url())
        self.url_edit.setPlaceholderText("https://customer-desk-pro.onrender.com")
        self.url_row = QFrame()
        url_lay = QHBoxLayout(self.url_row)
        url_lay.setContentsMargins(0, 0, 0, 0)
        url_lay.addWidget(self.url_edit)
        self.url_row.setVisible(False)
        self.url_lbl = QLabel("Server URL:")
        self.url_lbl.setVisible(False)

        self.auth_stack = QStackedWidget()

        # Page 0: Sign In
        signin_w = QWidget()
        signin_lay = QVBoxLayout(signin_w)
        signin_lay.setContentsMargins(0, 4, 0, 0)
        form = QFormLayout()
        form.setSpacing(10)

        self.uid_edit = QLineEdit()
        self.uid_edit.setPlaceholderText("User ID")
        self.uid_edit.setMinimumHeight(38)

        pw_row = QHBoxLayout()
        pw_row.setSpacing(6)
        self.pw_edit = QLineEdit()
        self.pw_edit.setEchoMode(QLineEdit.Password)
        self.pw_edit.setPlaceholderText("Password")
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
        signin_lay.addLayout(form)

        self.login_btn = QPushButton("Sign In Securely")
        self.login_btn.setProperty("accent", "cyan")
        self.login_btn.setMinimumHeight(42)
        self.login_btn.clicked.connect(self._do_login)
        signin_lay.addWidget(self.login_btn)
        self.auth_stack.addWidget(signin_w)

        # Page 1: Sign Up
        signup_w = QWidget()
        signup_lay = QVBoxLayout(signup_w)
        signup_lay.setContentsMargins(0, 4, 0, 0)
        su_form = QFormLayout()
        su_form.setSpacing(8)
        self.su_uid = QLineEdit(); self.su_uid.setPlaceholderText("User ID")
        self.su_name = QLineEdit(); self.su_name.setPlaceholderText("Full Name")
        self.su_phone = QLineEdit(); self.su_phone.setPlaceholderText("Mobile Number")
        self.su_email = QLineEdit(); self.su_email.setPlaceholderText("Email (optional)")
        self.su_pw = QLineEdit(); self.su_pw.setEchoMode(QLineEdit.Password); self.su_pw.setPlaceholderText("Min 8 chars (mix letters/numbers)")
        su_form.addRow("User ID:", self.su_uid)
        su_form.addRow("Full Name:", self.su_name)
        su_form.addRow("Mobile:", self.su_phone)
        su_form.addRow("Email:", self.su_email)
        su_form.addRow("Password:", self.su_pw)
        signup_lay.addLayout(su_form)

        self.signup_btn = QPushButton("Sign Up Securely")
        self.signup_btn.setProperty("accent", "primary")
        self.signup_btn.setMinimumHeight(42)
        self.signup_btn.clicked.connect(self._do_signup)
        signup_lay.addWidget(self.signup_btn)
        self.auth_stack.addWidget(signup_w)

        def _set_auth_tab(idx: int) -> None:
            self.auth_stack.setCurrentIndex(idx)
            self.tab_signin_btn.setProperty("accent", "cyan" if idx == 0 else "")
            self.tab_signup_btn.setProperty("accent", "primary" if idx == 1 else "")
            for b in (self.tab_signin_btn, self.tab_signup_btn):
                b.style().unpolish(b)
                b.style().polish(b)

        self.tab_signin_btn.clicked.connect(lambda: _set_auth_tab(0))
        self.tab_signup_btn.clicked.connect(lambda: _set_auth_tab(1))
        clay.addWidget(self.auth_stack)

        util_row = QHBoxLayout()
        util_row.setSpacing(8)
        btn_fg = QPushButton("Forgot Password?")
        btn_fg.clicked.connect(self._open_forgot_dialog)
        btn_srv = QPushButton("Settings / Updates")
        btn_srv.clicked.connect(self._toggle_server_or_tools)
        btn_exit = QPushButton("Exit")
        btn_exit.setProperty("accent", "danger")
        btn_exit.clicked.connect(self.reject)
        util_row.addWidget(btn_fg)
        util_row.addWidget(btn_srv)
        util_row.addStretch()
        util_row.addWidget(btn_exit)
        clay.addLayout(util_row)

        scroll.setWidget(card)
        root.addWidget(scroll)
        QApplication.processEvents()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        paint_aurora_backdrop(self, p, self._theme_id)
        p.end()

    def _apply_theme_colors(self) -> None:
        t = theme_tokens(self._theme_id)
        self._logo_lbl.setPixmap(svg_pixmap("shield", t["accent"], 34))
        self._sub_lbl.setStyleSheet(f"font-size: 12px; color: {t['accent']}; border:none; background:transparent;")
        self.theme_btn.setIcon(svg_icon("palette", t["accent"], 16))
        self.theme_btn.setToolTip(f"Theme: {t['label']} (click to switch)")

    def _cycle_theme(self) -> None:
        keys = list(FROST_THEMES.keys())
        idx = (keys.index(self._theme_id) + 1) % len(keys) if self._theme_id in keys else 0
        self._theme_id = apply_app_theme(keys[idx])
        self._apply_theme_colors()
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

    def _show_about(self) -> None:
        QMessageBox.information(
            self,
            "About Customer Desk Pro — v4.2.1",
            "Customer Desk Pro (v4.2.1)\n\n"
            "• End-to-End AES-256-GCM (CDP2) Encrypted Document Vault & Disk Cache\n"
            "• Frosted Glass UI with 4 Themes (Frost Obsidian, Crystal Mist, Aurora Velvet, Emerald Glass)\n"
            "• Interactive 3D Glass ID Card with Father/Mother Details & Scannable QR Code\n"
            "• Arrangeable Profile Fields & Exact Target-KB Studio Compression (JPG/PNG/PDF)\n"
            "• Live Circular Progress Indicators & Encrypted Notes/Checklist across devices",
        )

    def _open_forgot_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Account Recovery")
        dlg.setMinimumWidth(420)
        lay = QVBoxLayout(dlg)
        info = QLabel("Enter your Account ID and registered Mobile Number or Backup Recovery Key.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#94A3B8;font-size:12px;")
        lay.addWidget(info)
        form = QFormLayout()
        ed_uid = QLineEdit(self.uid_edit.text().strip())
        ed_proof = QLineEdit()
        ed_proof.setPlaceholderText("Registered Mobile or Recovery Key")
        ed_new_pw = QLineEdit()
        ed_new_pw.setEchoMode(QLineEdit.Password)
        ed_new_pw.setPlaceholderText("New Password (optional with Recovery Key)")
        form.addRow("Account ID:", ed_uid)
        form.addRow("Phone / Key:", ed_proof)
        form.addRow("New Password:", ed_new_pw)
        lay.addLayout(form)
        btn_req = QPushButton("Continue")
        btn_req.setProperty("accent", "cyan")
        lay.addWidget(btn_req)

        def _send() -> None:
            base = self.url_edit.text().strip().rstrip("/")
            try:
                res = KeepAliveHttpClient(base).request_json(
                    "POST",
                    "/api/auth/unified-recover",
                    {
                        "account_id": ed_uid.text().strip(),
                        "proof": ed_proof.text().strip(),
                        "new_password": ed_new_pw.text(),
                    },
                )
                QMessageBox.information(dlg, "Account Recovery", str(res.get("message", "Recovery request submitted.")))
                dlg.accept()
            except Exception as exc:
                QMessageBox.warning(dlg, "Error", str(exc))

        btn_req.clicked.connect(_send)
        dlg.exec()

    def _make_client(self, base: str) -> KeepAliveHttpClient | None:
        try:
            clean = validate_portal_url(base)
            return KeepAliveHttpClient(clean)
        except ValueError as exc:
            QMessageBox.warning(self, "Insecure or Invalid URL", str(exc))
            return None

    def _do_signup(self) -> None:
        base = self.url_edit.text().strip().rstrip("/")
        uid = self.su_uid.text().strip()
        fname = self.su_name.text().strip()
        pw = self.su_pw.text()
        if not base or not uid or not fname or len(pw) < 8:
            QMessageBox.warning(self, "Sign Up", "Enter User ID, Full Name, and a Password of at least 8 characters.")
            return
        client = self._make_client(base)
        if client is None:
            return
        save_portal_url(client.base_url)
        self.signup_btn.setEnabled(False)
        self.signup_btn.setText("Creating Account...")

        def _work() -> dict:
            return client.request_json(
                "POST",
                "/api/auth/register",
                {
                    "user_id": uid,
                    "full_name": fname,
                    "phone": self.su_phone.text().strip(),
                    "email": self.su_email.text().strip(),
                    "password": pw,
                },
                timeout=18.0,
            )

        def _ok(res: dict) -> None:
            self.signup_btn.setEnabled(True)
            self.signup_btn.setText("Sign Up Securely")
            self.session_token = str(res.get("token", ""))
            self.user_info = dict(res.get("customer") or {})
            self.role_mode = "customer"
            self.accept()

        def _err(msg: str) -> None:
            self.signup_btn.setEnabled(True)
            self.signup_btn.setText("Sign Up Securely")
            QMessageBox.warning(self, "Sign Up Failed", msg)

        run_bg(self, _work, _ok, _err)

    def _do_login(self) -> None:
        base = self.url_edit.text().strip().rstrip("/")
        uid = self.uid_edit.text().strip()
        pw = self.pw_edit.text()
        if not base or not uid or not pw:
            QMessageBox.warning(self, "Missing Info", "Please enter Server URL, User ID, and Password.")
            return
        client = self._make_client(base)
        if client is None:
            return
        save_portal_url(client.base_url)

        self.login_btn.setEnabled(False)
        self.login_btn.setText("Authenticating...")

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
                    p2_dlg.setWindowTitle("Secondary Verification")
                    p2_dlg.setMinimumWidth(380)
                    p2_form = QFormLayout(p2_dlg)
                    ed_p2 = QLineEdit()
                    ed_p2.setEchoMode(QLineEdit.Password)
                    ed_p2.setPlaceholderText("Security Verification Key")
                    p2_form.addRow("Verification Key:", ed_p2)
                    p2_btn = QPushButton("Unlock")
                    p2_btn.setProperty("accent", "emerald")
                    p2_form.addRow("", p2_btn)
                    p2_btn.clicked.connect(p2_dlg.accept)
                    ed_p2.returnPressed.connect(p2_dlg.accept)
                    if not p2_dlg.exec() or not ed_p2.text().strip():
                        QMessageBox.warning(self, "Cancelled", "Secondary verification is required.")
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
