"""Desktop PySide6 dialog for Cloud Connection, Admin Recovery, Hot-Patch & Progress Updater."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

try:
    from hotpatch import fetch_and_apply_portal_hotpatch
    from net_client import KeepAliveHttpClient, run_bg, wait_bg_workers
    from ui_icons import svg_icon
    from ui_theme import load_saved_theme_id, paint_aurora_backdrop, theme_tokens
    from updater import (
        CURRENT_VERSION,
        DEFAULT_GITHUB_REPO,
        apply_update_with_rollback,
        check_latest_release,
        download_file_with_progress,
        sha256_file,
    )
except ImportError:  # pragma: no cover
    from app.hotpatch import fetch_and_apply_portal_hotpatch  # type: ignore[no-redef]
    from app.net_client import KeepAliveHttpClient, run_bg, wait_bg_workers  # type: ignore[no-redef]
    from app.ui_icons import svg_icon  # type: ignore[no-redef]
    from app.ui_theme import load_saved_theme_id, paint_aurora_backdrop, theme_tokens  # type: ignore[no-redef]
    from app.updater import (  # type: ignore[no-redef]
        CURRENT_VERSION,
        DEFAULT_GITHUB_REPO,
        apply_update_with_rollback,
        check_latest_release,
        download_file_with_progress,
        sha256_file,
    )


class CloudAndUpdaterDialog(QDialog):
    """Connects the native Desktop App to Cloud Portal, Ed25519 Hot-Patches & In-App Progress Updater."""

    _dlProgressSig = Signal(int, str)

    def __init__(self, parent=None, default_portal_url: str = "https://customer-desk-pro.onrender.com") -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Updates & Recovery — v{CURRENT_VERSION}")
        self.setMinimumSize(360, 380)
        self.resize(520, 560)
        self._cancel_dl = False
        self._latest_release = None
        self._dlProgressSig.connect(self._on_dl_progress)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        host = QWidget()
        root = QVBoxLayout(host)
        root.setSpacing(12)

        # ── Cloud Portal Connection ─────────────────────────────────────────
        cloud_box = QGroupBox("Server Connection")
        cloud_form = QFormLayout(cloud_box)
        self.url_edit = QLineEdit(default_portal_url)
        self.url_edit.setPlaceholderText("https://customer-desk-pro.onrender.com")
        self.admin_key_edit = QLineEdit()
        self.admin_key_edit.setEchoMode(QLineEdit.Password)
        self.admin_key_edit.setPlaceholderText("Optional X-Admin-Key")
        cloud_form.addRow("Server URL:", self.url_edit)
        cloud_form.addRow("Admin Key:", self.admin_key_edit)

        self.conn_status = QLabel("Ready")
        t = theme_tokens()
        self.conn_status.setStyleSheet(f"color: {t['muted']};")
        test_btn = QPushButton("Test Connection")
        test_btn.setIcon(svg_icon("cloud", "#38BDF8", 16))
        test_btn.clicked.connect(self._test_portal)
        cloud_form.addRow(test_btn, self.conn_status)
        root.addWidget(cloud_box)

        # ── Account Recovery ────────────────────────────────────────────────
        rec_box = QGroupBox("Account Recovery")
        rec_form = QFormLayout(rec_box)
        self.rec_admin_id = QLineEdit()
        self.rec_admin_id.setPlaceholderText("Account ID")
        self.rec_code = QLineEdit()
        self.rec_code.setPlaceholderText("Recovery key or registered phone")
        self.rec_new_pw = QLineEdit()
        self.rec_new_pw.setEchoMode(QLineEdit.Password)
        self.rec_new_pw.setPlaceholderText("New password (min 8 chars)")
        rec_btn = QPushButton("Reset Password")
        rec_btn.setIcon(svg_icon("key", "#38BDF8", 16))
        rec_btn.clicked.connect(self._recover_admin)
        rec_form.addRow("Account ID:", self.rec_admin_id)
        rec_form.addRow("Recovery Key:", self.rec_code)
        rec_form.addRow("New Password:", self.rec_new_pw)
        rec_form.addRow("", rec_btn)
        root.addWidget(rec_box)

        # ── Hot-Patches & Streaming In-App Updater ──────────────────────────
        upd_box = QGroupBox(f"Updates & Module Patches (v{CURRENT_VERSION})")
        upd_layout = QVBoxLayout(upd_box)
        self.repo_edit = QLineEdit(DEFAULT_GITHUB_REPO)
        self.upd_status = QLabel("Check for lightweight hot-patches or full app releases.")
        self.upd_status.setWordWrap(True)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)

        btn_row = QHBoxLayout()
        self.patch_btn = QPushButton("Check Hot-Patch")
        self.patch_btn.setIcon(svg_icon("shield", "#34D399", 16))
        self.patch_btn.setProperty("accent", "emerald")
        self.patch_btn.clicked.connect(self._check_hotpatch)

        self.chk_btn = QPushButton("Check App Update")
        self.chk_btn.setIcon(svg_icon("refresh", "#FFFFFF", 16))
        self.chk_btn.setProperty("accent", "primary")
        self.chk_btn.clicked.connect(self._check_updates)

        self.dl_btn = QPushButton("Download & Install")
        self.dl_btn.setIcon(svg_icon("download", "#FFFFFF", 16))
        self.dl_btn.setProperty("accent", "cyan")
        self.dl_btn.setVisible(False)
        self.dl_btn.clicked.connect(self._download_and_install)

        btn_row.addWidget(self.patch_btn)
        btn_row.addWidget(self.chk_btn)
        btn_row.addWidget(self.dl_btn)

        upd_layout.addWidget(QLabel("Release Source:"))
        upd_layout.addWidget(self.repo_edit)
        upd_layout.addLayout(btn_row)
        upd_layout.addWidget(self.progress)
        upd_layout.addWidget(self.upd_status)
        root.addWidget(upd_box)

        close_row = QHBoxLayout()
        close_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self._handle_close)
        close_row.addWidget(close_btn)
        root.addLayout(close_row)
        scroll.setWidget(host)
        outer.addWidget(scroll)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        paint_aurora_backdrop(self, p, load_saved_theme_id())
        p.end()

    def _on_dl_progress(self, pct: int, note: str) -> None:
        self.progress.setValue(max(0, min(100, int(pct))))
        if note:
            self.upd_status.setText(note)

    def _handle_close(self) -> None:
        self._cancel_dl = True
        wait_bg_workers(self, 3000)
        self.accept()

    def reject(self) -> None:
        self._cancel_dl = True
        wait_bg_workers(self, 3000)
        super().reject()

    def closeEvent(self, event) -> None:
        self._cancel_dl = True
        wait_bg_workers(self, 3000)
        super().closeEvent(event)

    def _test_portal(self) -> None:
        base = self.url_edit.text().strip().rstrip("/")
        t = theme_tokens()
        if not base:
            self.conn_status.setText("Enter a valid URL.")
            return
        try:
            data = KeepAliveHttpClient(base).request_json("GET", "/api/health", timeout=8.0)
            if data.get("ok"):
                self.conn_status.setText(f"Online · v{data.get('version', '?')}")
                self.conn_status.setStyleSheet("color: #10B981; font-weight: bold;")
            else:
                self.conn_status.setText("Unexpected response.")
                self.conn_status.setStyleSheet("color: #F59E0B;")
        except Exception as exc:
            self.conn_status.setText(f"Offline: {exc}")
            self.conn_status.setStyleSheet(f"color: {t['danger_fg']};")

    def _recover_admin(self) -> None:
        base = self.url_edit.text().strip().rstrip("/")
        try:
            data = KeepAliveHttpClient(base).request_json(
                "POST",
                "/api/auth/unified-recover",
                {
                    "account_id": self.rec_admin_id.text().strip(),
                    "proof": self.rec_code.text().strip(),
                    "new_password": self.rec_new_pw.text(),
                },
                timeout=10.0,
            )
            QMessageBox.information(self, "Recovered", data.get("message", "Password reset!"))
        except Exception as exc:
            QMessageBox.warning(self, "Recovery Failed", str(exc))

    def _check_hotpatch(self) -> None:
        base = self.url_edit.text().strip().rstrip("/")
        if not base:
            return
        self.patch_btn.setEnabled(False)
        self.upd_status.setText("Checking signed module patches...")

        def _ok(res: dict) -> None:
            self.patch_btn.setEnabled(True)
            if res.get("updated"):
                self.upd_status.setText(f"Verified patch {res.get('version')} staged. Restart app to activate.")
                QMessageBox.information(self, "Patch Installed", f"Security patch {res.get('version')} verified & ready.")
            else:
                self.upd_status.setText(str(res.get("message") or "Modules are up to date."))

        def _err(msg: str) -> None:
            self.patch_btn.setEnabled(True)
            self.upd_status.setText(f"Patch check failed: {msg}")

        run_bg(self, lambda: fetch_and_apply_portal_hotpatch(base), _ok, _err)

    def _check_updates(self) -> None:
        repo = self.repo_edit.text().strip() or DEFAULT_GITHUB_REPO
        kw = "Windows" if sys.platform == "win32" else "Linux"
        self.chk_btn.setEnabled(False)
        self.upd_status.setText("Checking latest release...")

        def _ok(rel) -> None:
            self.chk_btn.setEnabled(True)
            self._latest_release = rel
            if not rel:
                self.dl_btn.setVisible(False)
                self.upd_status.setText(f"Already on latest version (v{CURRENT_VERSION}).")
                return
            mb = f" ({rel.size_bytes / (1024 * 1024):.1f} MB)" if getattr(rel, "size_bytes", 0) else ""
            self.upd_status.setText(f"Update available: {rel.tag}{mb}\n{rel.notes}")
            self.dl_btn.setVisible(True)

        def _err(msg: str) -> None:
            self.chk_btn.setEnabled(True)
            self.upd_status.setText(f"Update check failed: {msg}")

        run_bg(
            self,
            lambda: check_latest_release(
                repo=repo,
                asset_keyword=kw,
                current_version=CURRENT_VERSION,
                raise_on_error=True,
            ),
            _ok,
            _err,
        )

    def _download_and_install(self) -> None:
        rel = self._latest_release
        if not rel or not rel.asset_url:
            return
        self._cancel_dl = False
        self.dl_btn.setEnabled(False)
        self.chk_btn.setEnabled(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.upd_status.setText(f"Connecting to download {rel.asset_name}...")

        dest_dir = Path(tempfile.gettempdir()) / "customer_desk_updates"
        dest_file = dest_dir / rel.asset_name

        def _emit_prog(got: int, tot: int) -> None:
            mb_got = got / (1024.0 * 1024.0)
            if tot > 0:
                pct = max(0, min(100, int((got * 100) / tot)))
                mb_tot = tot / (1024.0 * 1024.0)
                txt = f"Downloading {rel.tag} · {pct}% ({mb_got:.1f} / {mb_tot:.1f} MB)"
            else:
                pct = min(95, int(got / 65536))
                txt = f"Downloading {rel.tag} · {mb_got:.1f} MB..."
            self._dlProgressSig.emit(pct, txt)

        def _work() -> dict:
            download_file_with_progress(
                rel.asset_url,
                dest_file,
                progress_cb=_emit_prog,
                cancel_check=lambda: self._cancel_dl,
                timeout=45.0,
            )
            self._dlProgressSig.emit(100, "Verifying SHA-256 package signature...")
            if rel.asset_name.lower().endswith((".tar.gz", ".tgz", ".zip")) and not getattr(sys, "frozen", False):
                app_root = Path(__file__).resolve().parent.parent
                return apply_update_with_rollback(
                    app_dir=app_root,
                    archive_path=dest_file,
                    expected_sha256=rel.sha256,
                )
            if rel.sha256 and sha256_file(dest_file) != rel.sha256.strip().lower():
                dest_file.unlink(missing_ok=True)
                raise ValueError("SHA256 checksum mismatch on downloaded installer; aborted safely.")
            return {"status": "downloaded", "file": str(dest_file)}

        def _ok(res: dict) -> None:
            self.progress.setValue(100)
            self.dl_btn.setEnabled(True)
            self.chk_btn.setEnabled(True)
            st = res.get("status")
            if st == "updated":
                self.upd_status.setText("Update applied cleanly. Restart app to use new version.")
                QMessageBox.information(self, "Update Complete", "App updated & verified! Please restart Customer Desk Pro.")
            elif st == "downloaded":
                fpath = str(res.get("file") or dest_file)
                self.upd_status.setText(f"Downloaded cleanly to {fpath}")
                if sys.platform == "win32" and fpath.lower().endswith(".exe"):
                    ans = QMessageBox.question(
                        self,
                        "Installer Ready",
                        f"Downloaded installer:\n{fpath}\n\nLaunch Customer Desk Pro Setup now?",
                    )
                    if ans == QMessageBox.Yes:
                        flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
                            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
                        )
                        try:
                            subprocess.Popen([fpath], creationflags=flags, close_fds=True)
                        except Exception as launch_exc:
                            QMessageBox.warning(
                                self,
                                "Launch Installer Manually",
                                f"Downloaded successfully, but could not auto-launch:\n{launch_exc}\n\nRun manually:\n{fpath}",
                            )
                else:
                    QMessageBox.information(self, "Update Ready", f"Downloaded cleanly:\n{fpath}")
            else:
                self.upd_status.setText(str(res.get("reason") or "Update rolled back safely."))

        def _err(msg: str) -> None:
            self.dl_btn.setEnabled(True)
            self.chk_btn.setEnabled(True)
            self.progress.setVisible(False)
            self.upd_status.setText(f"Download failed: {msg}")

        run_bg(self, _work, _ok, _err)
