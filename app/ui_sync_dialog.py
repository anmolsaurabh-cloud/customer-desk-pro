"""Cross-Device Sync Dialog: LAN Wi-Fi Live Sync (PC <-> Mobile/PC) & Syncthing Shared Folder Sync."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PIL import Image
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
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

from db import Database
from qr_wifi_engine import render_qr_image
from sync_engine import LanSyncServer, sync_with_folder, sync_with_remote_server
from ui_theme import AnimatedButton, animate_window_entrance


def _pil_to_qpixmap(im: Image.Image) -> QPixmap:
    rgba = im.convert("RGBA")
    qim = QImage(rgba.tobytes("raw", "RGBA"), rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qim.copy())


class SyncDialog(QDialog):
    """Two-way Cross-Platform Sync across Linux, Windows, and Android Mobile."""

    syncLogEvent = Signal(str)

    def __init__(self, db: Database, on_synced: Callable[[], None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.on_synced = on_synced
        self._server: LanSyncServer | None = None
        self.syncLogEvent.connect(self._append_log)

        self.setWindowTitle("🔄 Cross-Device Sync (Linux ↔ Windows ↔ Android)")
        self.resize(780, 620)
        self._build_ui()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)

        hdr = QLabel("🔄 Sync Same Data Across Linux, Windows & Android Mobile")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800; color: #38BDF8;")
        lay.addWidget(hdr)

        tabs = QTabWidget()

        # ---- Tab 1: LAN Wi-Fi Sync (Phone <-> PC) ----
        t_lan = QWidget()
        llay = QVBoxLayout(t_lan)
        llay.setSpacing(10)

        info1 = QLabel(
            "Option A (Sabse Fast — Bina Internet): PC par 'Start Wi-Fi Sync Server' dabayein aur "
            "Android APK me 'Sync with PC' par jaakar QR scan karein ya URL dalein."
        )
        info1.setWordWrap(True)
        info1.setStyleSheet("color: #CBD5E1; font-size: 12px;")
        llay.addWidget(info1)

        srv_row = QHBoxLayout()
        self.btn_srv = AnimatedButton("📡 Start Wi-Fi Sync Server", glow_color="#10B981")
        self.btn_srv.setProperty("accent", "emerald")
        self.btn_srv.clicked.connect(self._toggle_server)
        self.ed_srv_url = QLineEdit()
        self.ed_srv_url.setReadOnly(True)
        self.ed_srv_url.setPlaceholderText("Server stopped — click Start...")
        btn_copy_url = QPushButton("📋 Copy URL")
        btn_copy_url.setProperty("accent", "cyan")
        btn_copy_url.clicked.connect(self._copy_srv_url)
        srv_row.addWidget(self.btn_srv)
        srv_row.addWidget(self.ed_srv_url, 1)
        srv_row.addWidget(btn_copy_url)
        llay.addLayout(srv_row)

        qr_box = QHBoxLayout()
        self.lbl_qr = QLabel("QR Code will appear when server starts")
        self.lbl_qr.setFixedSize(210, 210)
        self.lbl_qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_qr.setStyleSheet("background-color: #0B1220; border: 1px solid #263B63; border-radius: 12px; color: #94A3B8;")

        self.lst_log = QListWidget()
        qr_box.addWidget(self.lbl_qr)
        qr_box.addWidget(self.lst_log, 1)
        llay.addLayout(qr_box, 1)

        # Client connect (PC -> Another PC)
        peer_row = QHBoxLayout()
        self.ed_peer_url = QLineEdit(self.db.get_setting("last_peer_sync_url", ""))
        self.ed_peer_url.setPlaceholderText("Or paste another PC's Sync URL (http://192.168.x.x:PORT/?t=...) to sync...")
        btn_pull = AnimatedButton("🔄 Connect & Sync Peer", glow_color="#6366F1")
        btn_pull.setProperty("accent", "primary")
        btn_pull.clicked.connect(self._sync_with_peer)
        peer_row.addWidget(self.ed_peer_url, 1)
        peer_row.addWidget(btn_pull)
        llay.addLayout(peer_row)
        tabs.addTab(t_lan, "📡 LAN Wi-Fi Sync (PC ↔ Mobile)")

        # ---- Tab 2: Shared Folder Sync (Syncthing / OneDrive / Google Drive) ----
        t_fld = QWidget()
        flay = QVBoxLayout(t_fld)
        flay.setSpacing(10)

        guide = QFrame()
        guide.setStyleSheet("QFrame { background-color: #111B30; border: 1px solid #263B63; border-radius: 10px; padding: 10px; }")
        glay = QVBoxLayout(guide)
        g_lbl = QLabel(
            "<b>Option B (Automatic 24×7 Sync via Syncthing — Linux + Windows + Android):</b><br>"
            "1. Teeno devices par free <b>Syncthing</b> install karein (Linux par already installed hai!) aur ek folder "
            "(jaise <code>CustomerDeskSync</code>) aapas me share karein.<br>"
            "2. Neeche wahi <b>Sync Folder</b> select karein — har device apni alag JSON snapshot aur immutable vault files likhta hai, "
            "isliye <b>SQLite kabhi corrupt nahi hota</b>!<br>"
            "3. App kholte hi ya <b>Sync Now</b> click karte hi teeno devices par ek hi data milega."
        )
        g_lbl.setWordWrap(True)
        g_lbl.setStyleSheet("background: transparent; border: none; color: #E2E8F0;")
        glay.addWidget(g_lbl)
        flay.addWidget(guide)

        fld_row = QHBoxLayout()
        default_dir = self.db.get_setting("sync_folder_path", "") or str(Path.home() / "CustomerDeskSync")
        self.ed_sync_dir = QLineEdit(default_dir)
        btn_browse = QPushButton("Browse Folder...")
        btn_browse.clicked.connect(self._browse_sync_dir)
        fld_row.addWidget(QLabel("Sync Folder:"))
        fld_row.addWidget(self.ed_sync_dir, 1)
        fld_row.addWidget(btn_browse)
        flay.addLayout(fld_row)

        self.chk_auto_sync = QCheckBox("Auto-Sync with this folder whenever app starts")
        self.chk_auto_sync.setChecked(self.db.get_setting("sync_auto_startup", "0") == "1")
        self.chk_auto_sync.toggled.connect(lambda v: self.db.set_setting("sync_auto_startup", "1" if v else "0"))
        flay.addWidget(self.chk_auto_sync)

        btn_sync_now = AnimatedButton("🔄 Sync Folder Now (Merge & Export)", glow_color="#10B981")
        btn_sync_now.setProperty("accent", "emerald")
        btn_sync_now.clicked.connect(self._run_folder_sync)
        flay.addWidget(btn_sync_now)

        self.lbl_folder_status = QLabel("Last Sync: " + (self.db.get_setting("last_sync_at", "Never")))
        self.lbl_folder_status.setStyleSheet("color: #38BDF8; font-weight: 600;")
        flay.addWidget(self.lbl_folder_status)
        flay.addStretch()
        tabs.addTab(t_fld, "🔄 Syncthing / Folder Sync (All 3 OS)")

        lay.addWidget(tabs, 1)

        bot = QHBoxLayout()
        bot.addStretch()
        btn_close = AnimatedButton("Close", glow_color="#6366F1")
        btn_close.clicked.connect(self.accept)
        bot.addWidget(btn_close)
        lay.addLayout(bot)

    def _append_log(self, msg: str) -> None:
        self.lst_log.insertItem(0, msg)
        if self.on_synced:
            self.on_synced()

    def _toggle_server(self) -> None:
        if self._server is not None:
            self._server.stop()
            self._server = None
            self.btn_srv.setText("📡 Start Wi-Fi Sync Server")
            self.ed_srv_url.clear()
            self.lbl_qr.setPixmap(QPixmap())
            self.lbl_qr.setText("Server stopped")
            return

        self._server = LanSyncServer(self.db, on_sync_event=lambda m: self.syncLogEvent.emit(m))
        self.ed_srv_url.setText(self._server.url)
        self.btn_srv.setText("⏹ Stop Sync Server")
        qr_im = render_qr_image(self._server.url, box_size=6, border=3)
        pix = _pil_to_qpixmap(qr_im).scaled(198, 198, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
        self.lbl_qr.setPixmap(pix)
        self._append_log(f"Started LAN Sync Server: {self._server.url}")

    def _copy_srv_url(self) -> None:
        u = self.ed_srv_url.text().strip()
        if u:
            QApplication.clipboard().setText(u)
            self._append_log("Copied Sync URL to clipboard.")

    def _sync_with_peer(self) -> None:
        url = self.ed_peer_url.text().strip()
        if not url:
            return
        try:
            self.db.set_setting("last_peer_sync_url", url)
            stats = sync_with_remote_server(self.db, url)
            self._append_log(f"Peer sync complete: {stats}")
            if self.on_synced:
                self.on_synced()
            QMessageBox.information(self, "Sync Complete", f"Synced with peer!\n{stats}")
        except Exception as exc:
            QMessageBox.warning(self, "Sync Failed", str(exc))

    def _browse_sync_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Select Shared Sync Folder", self.ed_sync_dir.text().strip() or str(Path.home()))
        if d:
            self.ed_sync_dir.setText(d)
            self.db.set_setting("sync_folder_path", d)

    def _run_folder_sync(self) -> None:
        folder = self.ed_sync_dir.text().strip()
        if not folder:
            return
        try:
            self.db.set_setting("sync_folder_path", folder)
            stats = sync_with_folder(self.db, folder)
            from db import now_iso
            ts = now_iso()
            self.db.set_setting("last_sync_at", ts)
            self.lbl_folder_status.setText(
                f"Synced at {ts} — Merged Customers: {stats['customers']}, Docs: {stats['documents']}, "
                f"Tasks: {stats['tasks']}, Payments: {stats['payments']}, Files: {stats['files']}"
            )
            if self.on_synced:
                self.on_synced()
        except Exception as exc:
            QMessageBox.warning(self, "Folder Sync Failed", str(exc))

    def closeEvent(self, event) -> None:
        if self._server is not None:
            self._server.stop()
            self._server = None
        super().closeEvent(event)

    def reject(self) -> None:
        if self._server is not None:
            self._server.stop()
            self._server = None
        super().reject()

    def accept(self) -> None:
        if self._server is not None:
            self._server.stop()
            self._server = None
        super().accept()
