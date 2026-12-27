"""Desktop PySide6 dialog for Cloud Portal Sync, Dual Admin Recovery, and Auto-Updater."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from app.updater import CURRENT_VERSION, DEFAULT_GITHUB_REPO, check_latest_release


class CloudAndUpdaterDialog(QDialog):
    """Connects the native Desktop App to the Cloud Portal API & GitHub Auto-Updater."""

    def __init__(self, parent=None, default_portal_url: str = "https://customer-desk-pro.onrender.com") -> None:
        super().__init__(parent)
        self.setWindowTitle("Customer Desk Pro — Cloud Portal & Auto-Updater")
        self.setMinimumWidth(520)

        root = QVBoxLayout(self)
        root.setSpacing(14)

        # ── Cloud Portal Connection ─────────────────────────────────────────
        cloud_box = QGroupBox("Secure Cloud Portal (Dual Telegram + Offline Vault)")
        cloud_form = QFormLayout(cloud_box)
        self.url_edit = QLineEdit(default_portal_url)
        self.url_edit.setPlaceholderText("https://your-portal.onrender.com")
        self.admin_key_edit = QLineEdit()
        self.admin_key_edit.setEchoMode(QLineEdit.Password)
        self.admin_key_edit.setPlaceholderText("Optional X-Admin-Key for provisioning")
        cloud_form.addRow("Portal URL:", self.url_edit)
        cloud_form.addRow("Admin API Key:", self.admin_key_edit)

        self.conn_status = QLabel("Not checked yet.")
        self.conn_status.setStyleSheet("color: #94a3b8;")
        test_btn = QPushButton("Test Portal Connection")
        test_btn.clicked.connect(self._test_portal)
        cloud_form.addRow(test_btn, self.conn_status)
        root.addWidget(cloud_box)

        # ── Dual Admin Recovery ─────────────────────────────────────────────
        rec_box = QGroupBox("Admin Password Recovery (ADMIN-1 / ADMIN-2)")
        rec_form = QFormLayout(rec_box)
        self.rec_admin_id = QLineEdit("ADMIN-1")
        self.rec_code = QLineEdit()
        self.rec_code.setPlaceholderText("Recovery code (e.g. REC-ALPHA-2026)")
        self.rec_new_pw = QLineEdit()
        self.rec_new_pw.setEchoMode(QLineEdit.Password)
        self.rec_new_pw.setPlaceholderText("New password (min 6 chars)")
        rec_btn = QPushButton("Reset Admin Password")
        rec_btn.clicked.connect(self._recover_admin)
        rec_form.addRow("Admin ID:", self.rec_admin_id)
        rec_form.addRow("Recovery Code:", self.rec_code)
        rec_form.addRow("New Password:", self.rec_new_pw)
        rec_form.addRow("", rec_btn)
        root.addWidget(rec_box)

        # ── GitHub Releases Auto-Updater ────────────────────────────────────
        upd_box = QGroupBox(f"Software Updates & Auto-Rollback (Current: v{CURRENT_VERSION})")
        upd_layout = QVBoxLayout(upd_box)
        self.repo_edit = QLineEdit(DEFAULT_GITHUB_REPO)
        self.upd_status = QLabel("Auto-rollback protects your app if any update fails.")
        self.upd_status.setWordWrap(True)
        chk_btn = QPushButton("Check GitHub Releases for Updates")
        chk_btn.clicked.connect(self._check_updates)
        upd_layout.addWidget(QLabel("GitHub Repository (owner/repo):"))
        upd_layout.addWidget(self.repo_edit)
        upd_layout.addWidget(chk_btn)
        upd_layout.addWidget(self.upd_status)
        root.addWidget(upd_box)

        close_row = QHBoxLayout()
        close_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        root.addLayout(close_row)

    def _test_portal(self) -> None:
        base = self.url_edit.text().strip().rstrip("/")
        if not base:
            self.conn_status.setText("Enter a valid URL.")
            return
        try:
            with urllib.request.urlopen(f"{base}/api/health", timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if data.get("ok"):
                self.conn_status.setText(f"Online (v{data.get('version', '?')})")
                self.conn_status.setStyleSheet("color: #22c55e; font-weight: bold;")
            else:
                self.conn_status.setText("Unexpected response.")
                self.conn_status.setStyleSheet("color: #f97316;")
        except Exception as exc:
            self.conn_status.setText(f"Offline: {exc}")
            self.conn_status.setStyleSheet("color: #ef4444;")

    def _recover_admin(self) -> None:
        base = self.url_edit.text().strip().rstrip("/")
        payload = json.dumps({
            "admin_id": self.rec_admin_id.text().strip(),
            "recovery_code": self.rec_code.text().strip(),
            "new_password": self.rec_new_pw.text(),
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{base}/api/admin/recover",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            QMessageBox.information(self, "Recovered", data.get("message", "Password reset!"))
        except urllib.error.HTTPError as exc:
            QMessageBox.warning(self, "Recovery Failed", exc.read().decode("utf-8", errors="ignore"))
        except Exception as exc:
            QMessageBox.critical(self, "Error", str(exc))

    def _check_updates(self) -> None:
        repo = self.repo_edit.text().strip() or DEFAULT_GITHUB_REPO
        kw = "Windows" if sys.platform == "win32" else "Linux"
        rel = check_latest_release(repo=repo, asset_keyword=kw, current_version=CURRENT_VERSION)
        if not rel:
            self.upd_status.setText(f"You are on the latest version (v{CURRENT_VERSION}) or offline.")
            return
        self.upd_status.setText(
            f"New version available: {rel.tag} ({rel.asset_name}). Ready for safe verified update with auto-rollback."
        )
