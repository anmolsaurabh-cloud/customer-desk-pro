"""Native PySide6 Customer Self-Service Workspace (Linux & Windows, v3.0).

Features:
- Full resizable desktop window with Dark/Light theme toggle & Sign Out
- 3D CR80 ID Card + Profile Summary + Edit Profile & Custom Fields (Name/DOB/Address/Mobile/Photo locked constant; User ID locked to ADMIN-2)
- Per-Customer Categories (Add & Delete) + ADMIN-2 Sub-Category filter & picker
- AES-256-GCM encrypted disk cache + Security/Audit & Password strength dialog
- Full Document Studio (crop, rotate, 4-corner straighten, enhance, target KB, PDF/JPG/PNG)
"""

from __future__ import annotations

import base64
import html
import io
import json
import re
import secrets
import threading
import zipfile
from pathlib import Path

try:
    from local_sync_queue import create_scoped_sync_queue
    from net_client import DesktopDiskCache, KeepAliveHttpClient, run_bg
    from ui_3d_card import CR80CardWidget
    from ui_cloud_settings import CloudAndUpdaterDialog
    from ui_doc_views import VaultDocGallery
    from ui_icons import svg_icon
    from ui_theme import (
        CircularProgressBadge,
        FROST_THEMES,
        FlowLayout,
        GlowCard,
        STUDIO_QSS,
        apply_app_theme,
        load_saved_theme_id,
        paint_aurora_backdrop,
        show_frosted_toast,
        theme_tokens,
        try_apply_win_acrylic,
    )
except ImportError:
    from app.local_sync_queue import create_scoped_sync_queue  # type: ignore[no-redef]
    from app.net_client import DesktopDiskCache, KeepAliveHttpClient, run_bg  # type: ignore[no-redef]
    from app.ui_3d_card import CR80CardWidget  # type: ignore[no-redef]
    from app.ui_cloud_settings import CloudAndUpdaterDialog  # type: ignore[no-redef]
    from app.ui_doc_views import VaultDocGallery  # type: ignore[no-redef]
    from app.ui_icons import svg_icon  # type: ignore[no-redef]
    from app.ui_theme import (  # type: ignore[no-redef]
        CircularProgressBadge,
        FROST_THEMES,
        FlowLayout,
        GlowCard,
        STUDIO_QSS,
        apply_app_theme,
        load_saved_theme_id,
        paint_aurora_backdrop,
        show_frosted_toast,
        theme_tokens,
        try_apply_win_acrylic,
    )

from PySide6.QtCore import QBuffer, QIODevice, Qt, QTimer
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QImageReader, QKeySequence, QPainter, QPixmap, QShortcut, QTransform
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)


_WIN_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _sanitize_download_name(name: str, fallback_uid: str, ext: str, used: set[str]) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(name or "").strip()).strip(". ")
    p = Path(clean) if clean else Path(str(fallback_uid or "document"))
    stem = (p.stem or str(fallback_uid or "document")).strip(". ") or "document"
    suf = p.suffix or (ext if str(ext or "").startswith(".") else (f".{ext}" if ext else ""))
    if stem.upper() in _WIN_RESERVED_NAMES:
        stem = f"_{stem}"
    stem = stem[:120]
    cand = f"{stem}{suf}"
    idx = 2
    while cand.lower() in used:
        cand = f"{stem} ({idx}){suf}"
        idx += 1
    used.add(cand.lower())
    return cand


class CustomerPortalWindow(QDialog):
    def __init__(self, base_url: str, token: str, customer: dict, parent=None, *, embedded_admin: bool = False) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.embedded_admin = embedded_admin
        self.sign_out_requested = False
        self.customer = dict(customer or {})
        self.docs: list[dict] = []
        self.filtered_docs: list[dict] = []
        self.categories: list[str] = ["ID Proof", "Education", "Finance", "General"]
        self.sub_categories: dict[str, list[str]] = {}
        self.recent_activity: list[dict] = []
        self.workspace_items: list[dict] = []
        self.folder_locks: list[dict] = []
        self.locked_doc_counts: dict[str, int] = {}
        self.owner_unlocked_all: bool = False
        self._unlocked_tokens: dict[tuple[str, str], str] = {}
        self._current_open_cat = "ALL"
        self.selected_sub_cat = "ALL"
        self._preview_cache: dict[str, bytes] = {}
        self._preview_lock = threading.Lock()
        self._inline_pm: QPixmap | None = None
        self._http = KeepAliveHttpClient(self.base_url)
        self._cache = DesktopDiskCache()
        self._sync_queue = create_scoped_sync_queue(self._cache, self.base_url, f"cust:{self._uid_key()}")
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(15_000)
        self._sync_timer.timeout.connect(self._auto_flush_offline_queue)
        self._sync_timer.start()
        self._preview_gen = 0
        self._refresh_gen = 0
        self._ledger_data: dict = {}
        self._active_doc: dict | None = None
        self._theme_mode = apply_app_theme(load_saved_theme_id())
        self.setAcceptDrops(True)
        try_apply_win_acrylic(self)

        self.setWindowTitle(
            f"Customer Desk Pro — {self.customer.get('full_name', '')} ({self.customer.get('user_id', '')})"
        )
        self.setMinimumSize(560, 440)
        self.resize(1340, 820)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        # ── Top Frosted Glass Header Bar (Responsive Flow) ──────────────────
        hdr_frame = GlowCard(self)
        hdr_col = QVBoxLayout(hdr_frame)
        hdr_col.setContentsMargins(14, 9, 14, 9)
        hdr_col.setSpacing(6)

        hdr_top = QHBoxLayout()
        hdr_top.setContentsMargins(0, 0, 0, 0)
        hdr_top.setSpacing(8)
        self.hdr_title = QLabel(
            f"<b style='font-size:15px'>{html.escape(str(self.customer.get('full_name', '')))}</b>"
            f" &nbsp; <span style='color:#7DD3FC;font-family:JetBrains Mono, monospace'>{html.escape(str(self.customer.get('user_id', '')))}</span>"
        )
        self.hdr_title.setStyleSheet("border:none;background:transparent;")
        hdr_top.addWidget(self.hdr_title)

        self.sync_status_lbl = QLabel("Ready")
        self.sync_status_lbl.setStyleSheet("color:#7dd3fc;font-size:12px;padding:0 8px;border:none;background:transparent;")
        hdr_top.addWidget(self.sync_status_lbl, 1)

        self._ring_gen = 0
        self.transfer_ring = CircularProgressBadge(34, self)
        self.transfer_ring.setVisible(False)
        hdr_top.addWidget(self.transfer_ring)
        hdr_col.addLayout(hdr_top)

        hdr = FlowLayout(margin=0, h_spacing=6, v_spacing=6)

        btn_edit_prof = QPushButton("Profile")
        btn_edit_prof.setIcon(svg_icon("edit", "#FFFFFF", 15))
        btn_edit_prof.setProperty("accent", "primary")
        btn_edit_prof.clicked.connect(self.open_edit_profile)

        btn_sec = QPushButton("Security")
        btn_sec.setIcon(svg_icon("shield", "#38BDF8", 15))
        btn_sec.clicked.connect(self.open_security_dialog)

        self.btn_theme = QPushButton(FROST_THEMES[self._theme_mode]["label"])
        self.btn_theme.setIcon(svg_icon("palette", theme_tokens(self._theme_mode)["accent"], 15))
        self.btn_theme.clicked.connect(self._toggle_theme)

        btn_upd = QPushButton("Updates")
        btn_upd.setIcon(svg_icon("download", "#38BDF8", 15))
        btn_upd.clicked.connect(lambda: CloudAndUpdaterDialog(self, default_portal_url=self.base_url).exec())

        btn_about = QPushButton("About")
        btn_about.clicked.connect(self.open_about_dialog)

        btn_ref = QPushButton("Sync")
        btn_ref.setIcon(svg_icon("refresh", "#FFFFFF", 15))
        btn_ref.setProperty("accent", "cyan")
        btn_ref.clicked.connect(lambda: self.refresh_all(silent=False))

        btn_signout = QPushButton("Close" if self.embedded_admin else "Sign Out")
        btn_signout.setIcon(svg_icon("logout", "#FB7185", 15))
        btn_signout.setProperty("accent", "danger")
        btn_signout.clicked.connect(self._handle_sign_out)

        for b in (btn_edit_prof, btn_sec, self.btn_theme, btn_upd, btn_about, btn_ref, btn_signout):
            hdr.addWidget(b)
        hdr_col.addLayout(hdr)
        outer.addWidget(hdr_frame)

        # ── Main Body Splitter (Auto-Stacks Vertically on Narrow Windows) ────
        self.main_split = QSplitter(Qt.Horizontal)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setMinimumWidth(250)
        left_host = QWidget()
        left = QVBoxLayout(left_host)
        left.setContentsMargins(0, 0, 6, 0)
        left.setSpacing(10)

        self.card_widget = CR80CardWidget(self.customer, self)
        self._apply_card_photo()
        left.addWidget(self.card_widget)

        btn_photo = QPushButton("Change Photo")
        btn_photo.setProperty("accent", "cyan")
        btn_photo.clicked.connect(self.change_photo_dialog)
        left.addWidget(btn_photo)

        # Profile Details Card
        prof_box = GlowCard(self)
        play = QVBoxLayout(prof_box)
        play.setContentsMargins(12, 10, 12, 10)
        play.setSpacing(6)
        phdr = QHBoxLayout()
        plbl = QLabel("<b>Profile Details</b>")
        plbl.setStyleSheet("border:none;background:transparent;")
        phdr.addWidget(plbl, 1)
        b_ep = QPushButton("Edit")
        b_ep.setIcon(svg_icon("edit", "#FFFFFF", 14))
        b_ep.setProperty("accent", "primary")
        b_ep.clicked.connect(self.open_edit_profile)
        phdr.addWidget(b_ep)
        play.addLayout(phdr)

        self.prof_lbl = QLabel(self._profile_html())
        self.prof_lbl.setWordWrap(True)
        self.prof_lbl.setStyleSheet("border:none;background:transparent;line-height:1.45;")
        play.addWidget(self.prof_lbl)
        left.addWidget(prof_box)

        self.ledger_lbl = QLabel("Billing: loading...")
        self.ledger_lbl.setProperty("glass", True)
        self.ledger_lbl.setStyleSheet("padding:10px;border-radius:12px;color:#7dd3fc;font-weight:bold;")
        left.addWidget(self.ledger_lbl)

        btn_ledger = QPushButton("Tasks && Billing")
        btn_ledger.setIcon(svg_icon("wallet", "#FFFFFF", 15))
        btn_ledger.setProperty("accent", "emerald")
        btn_ledger.clicked.connect(self.open_ledger_dialog)
        left.addWidget(btn_ledger)
        left.addStretch()

        left_scroll.setWidget(left_host)
        self.main_split.addWidget(left_scroll)

        # ── Right Panel: Responsive Search / Categories & Sub-Categories / Gallery
        right_w = QWidget()
        right = QVBoxLayout(right_w)
        right.setContentsMargins(6, 0, 0, 0)
        right.setSpacing(8)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setMinimumWidth(140)
        self.search_edit.setPlaceholderText("Search documents (Ctrl+F)...")
        self.search_edit.textChanged.connect(self._render_docs)

        self.cat_combo = QComboBox()
        self.cat_combo.setMinimumWidth(110)
        self.cat_combo.currentTextChanged.connect(self._on_category_filter_changed)

        self.sort_combo = QComboBox()
        self.sort_combo.setMinimumWidth(100)
        self.sort_combo.addItems(["Newest", "Name A-Z", "Category", "Largest"])
        self.sort_combo.currentTextChanged.connect(self._render_docs)
        search_row.addWidget(self.search_edit, 2)
        search_row.addWidget(self.cat_combo, 1)
        search_row.addWidget(self.sort_combo, 1)
        right.addLayout(search_row)

        bar = FlowLayout(margin=0, h_spacing=6, v_spacing=6)
        self._view_btns = {}
        for vmode, vicon, vtip in (
            ("grid", "grid", "Grid View"),
            ("tile", "tile", "Tile View"),
            ("list", "list", "List View"),
        ):
            vb = QPushButton()
            vb.setIcon(svg_icon(vicon, theme_tokens(self._theme_mode)["accent"], 15))
            vb.setToolTip(vtip)
            vb.setFixedWidth(36)
            vb.clicked.connect(lambda _c=False, m=vmode: self._switch_view_mode(m))
            self._view_btns[vmode] = vb

        btn_add_cat = QPushButton("Category")
        btn_add_cat.setIcon(svg_icon("plus", "#FFFFFF", 14))
        btn_add_cat.setProperty("accent", "emerald")
        btn_add_cat.clicked.connect(self.add_category_dialog)

        btn_del_cat = QPushButton("Del Category")
        btn_del_cat.setIcon(svg_icon("trash", theme_tokens(self._theme_mode)["danger_fg"], 14))
        btn_del_cat.setProperty("accent", "danger")
        btn_del_cat.clicked.connect(self.delete_selected_category)

        btn_lock_folder = QPushButton("Folder Lock")
        btn_lock_folder.setIcon(svg_icon("lock", theme_tokens(self._theme_mode)["accent"], 14))
        btn_lock_folder.setToolTip("Set, change, or remove a folder password")
        btn_lock_folder.clicked.connect(lambda: self.open_folder_lock_manager_dialog())

        self.btn_relock_now = QPushButton("Lock Open Folders")
        self.btn_relock_now.setIcon(svg_icon("lock", theme_tokens(self._theme_mode)["danger_fg"], 14))
        self.btn_relock_now.setProperty("accent", "danger")
        self.btn_relock_now.setVisible(False)
        self.btn_relock_now.clicked.connect(self._relock_all_folders_now)

        for vb in self._view_btns.values():
            bar.addWidget(vb)
        bar.addWidget(btn_add_cat)
        bar.addWidget(btn_del_cat)
        bar.addWidget(btn_lock_folder)
        bar.addWidget(self.btn_relock_now)
        right.addLayout(bar)

        # Sub-category filter bar (Wraps automatically on resize)
        self.subcat_bar = QFrame()
        self.subcat_bar.setProperty("glass", True)
        self.subcat_lay = FlowLayout(self.subcat_bar, margin=8, h_spacing=6, v_spacing=6)
        self.subcat_bar.setVisible(False)
        right.addWidget(self.subcat_bar)

        # Protected Folder Password Banner
        self.lock_banner = QFrame()
        self.lock_banner.setProperty("glass", True)
        lb_lay = QHBoxLayout(self.lock_banner)
        lb_lay.setContentsMargins(14, 12, 14, 12)
        lb_lay.setSpacing(10)
        self.lock_banner_lbl = QLabel("🔒 Protected folder — enter password to unlock.")
        self.lock_banner_lbl.setWordWrap(True)
        self.lock_banner_lbl.setStyleSheet("border:none;background:transparent;font-weight:700;")
        lb_lay.addWidget(self.lock_banner_lbl, 1)
        self.btn_unlock_banner = QPushButton("Unlock Folder")
        self.btn_unlock_banner.setIcon(svg_icon("key", "#FFFFFF", 14))
        self.btn_unlock_banner.setProperty("accent", "cyan")
        self.btn_unlock_banner.clicked.connect(self._unlock_active_banner_folder)
        lb_lay.addWidget(self.btn_unlock_banner)
        self.lock_banner.setVisible(False)
        right.addWidget(self.lock_banner)

        self.vault_split = QSplitter(Qt.Horizontal)
        self.doc_gallery = VaultDocGallery(self._on_gallery_menu_action)
        self.doc_gallery.setMinimumWidth(340)
        self.doc_gallery.set_thumbnail_fetcher(self._fetch_doc_thumbnail)
        self.doc_gallery.docSelected.connect(self._update_inline_preview)
        self.doc_gallery.docActivated.connect(lambda d: (setattr(self, "_active_doc", d), self.view_selected()))
        self.doc_gallery.batchAction.connect(self._on_batch_action)
        self.vault_split.addWidget(self.doc_gallery)

        self.inline_preview = QLabel("Select a document to preview\n(Double-click to zoom • Drop files anywhere to upload)")
        self.inline_preview.setProperty("glass", True)
        self.inline_preview.setWordWrap(True)
        self.inline_preview.setAlignment(Qt.AlignCenter)
        self.inline_preview.setMinimumSize(180, 140)
        self.vault_split.addWidget(self.inline_preview)
        self.vault_split.setStretchFactor(0, 7)
        self.vault_split.setStretchFactor(1, 3)
        self.vault_split.setSizes([660, 260])
        right.addWidget(self.vault_split, 1)

        acts = FlowLayout(margin=0, h_spacing=6, v_spacing=6)
        for label, icon_name, accent, fn in (
            ("Upload", "upload", "cyan", self.upload_doc),
            ("View", "eye", "primary", self.view_selected),
            ("Studio", "sliders", "primary", self.studio_selected),
            ("Details", "edit", "", self.edit_selected),
            ("Download", "download", "emerald", self.download_selected),
            ("Delete", "trash", "danger", self.delete_selected),
        ):
            b = QPushButton(label)
            b.setIcon(svg_icon(icon_name, "#FFFFFF" if accent and accent != "danger" else theme_tokens(self._theme_mode)["muted"], 15))
            if accent:
                b.setProperty("accent", accent)
            b.clicked.connect(fn)
            acts.addWidget(b)
        right.addLayout(acts)

        self.main_split.addWidget(right_w)
        self.main_split.setStretchFactor(0, 1)
        self.main_split.setStretchFactor(1, 2)
        outer.addWidget(self.main_split, 1)

        self._setup_shortcuts()
        self._apply_theme_colors()
        self._switch_view_mode("grid")
        self._sync_category_combo()
        self._load_cached_first()
        self.refresh_all(silent=True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "main_split"):
            target_main = Qt.Vertical if self.width() < 860 else Qt.Horizontal
            if self.main_split.orientation() != target_main:
                self.main_split.setOrientation(target_main)
        if hasattr(self, "vault_split"):
            target_vault = Qt.Vertical if self.vault_split.width() < 560 else Qt.Horizontal
            if self.vault_split.orientation() != target_vault:
                self.vault_split.setOrientation(target_vault)
        self._rescale_inline_preview()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        paint_aurora_backdrop(self, p, self._theme_mode)
        p.end()

    def _switch_view_mode(self, mode: str) -> None:
        self.doc_gallery.set_view_mode(mode)
        for m, btn in getattr(self, "_view_btns", {}).items():
            btn.setProperty("accent", "primary" if m == mode else "")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _on_gallery_menu_action(self, action: str, doc: dict) -> None:
        self._active_doc = doc
        if action == "view":
            self.view_selected()
        elif action == "studio":
            self.studio_selected()
        elif action == "edit":
            self.edit_selected()
        elif action == "download":
            self.download_selected()
        elif action == "delete":
            self.delete_selected()

    def _on_batch_action(self, action: str, docs: list) -> None:
        if not docs:
            return
        if action == "delete":
            if QMessageBox.question(self, "Delete Selected", f"Delete {len(docs)} documents?") != QMessageBox.Yes:
                return
            def _work():
                queued_any = False
                for d in docs:
                    if str(d.get("doc_uid", "")).startswith("LOCAL-"):
                        continue
                    res = self._api_mutate("DELETE", f"/api/documents/{d['doc_uid']}", op_tag="doc_del")
                    if res.get("queued_offline"):
                        queued_any = True
                return queued_any

            def _after_del(queued_any: bool) -> None:
                gone = {d["doc_uid"] for d in docs if not str(d.get("doc_uid", "")).startswith("LOCAL-")}
                self.doc_gallery.selected_uids.clear()
                if queued_any:
                    self.docs = [d for d in self.docs if d.get("doc_uid") not in gone]
                    self._save_cached_state()
                    self._render_docs()
                    self._update_sync_badge(online=False)
                    show_frosted_toast(self, "Delete queued securely offline", "info")
                else:
                    self.refresh_all(silent=True)

            run_bg(self, _work, _after_del,
                   lambda msg: QMessageBox.warning(self, "Error", msg))
        elif action == "move":
            cats = self.categories or ["General"]
            cat_name, ok = QInputDialog.getItem(self, "Move Selected", "Target category:", cats, 0, False)
            if not ok or not cat_name:
                return
            def _work_move():
                queued_any = False
                for d in docs:
                    if str(d.get("doc_uid", "")).startswith("LOCAL-"):
                        continue
                    res = self._api_mutate("PUT", f"/api/documents/{d['doc_uid']}", {"category": cat_name}, op_tag="doc_move")
                    if res.get("queued_offline"):
                        queued_any = True
                return queued_any

            def _after_move(queued_any: bool) -> None:
                moved = {d["doc_uid"] for d in docs}
                self.doc_gallery.selected_uids.clear()
                if queued_any:
                    for d in self.docs:
                        if d.get("doc_uid") in moved:
                            d["category"] = cat_name
                    self._save_cached_state()
                    self._render_docs()
                    self._update_sync_badge(online=False)
                    show_frosted_toast(self, "Move queued securely offline", "info")
                else:
                    self.refresh_all(silent=True)

            run_bg(self, _work_move, _after_move,
                   lambda msg: QMessageBox.warning(self, "Error", msg))
        elif action == "download":
            self._download_multiple_docs(docs)

    def _toggle_theme(self) -> None:
        keys = list(FROST_THEMES.keys())
        idx = (keys.index(self._theme_mode) + 1) % len(keys) if self._theme_mode in keys else 0
        self._theme_mode = apply_app_theme(keys[idx])
        self._apply_theme_colors()
        self.update()
        show_frosted_toast(self, f"Theme: {FROST_THEMES[self._theme_mode]['label']}", "info")

    def _apply_theme_colors(self) -> None:
        t = theme_tokens(self._theme_mode)
        self.btn_theme.setText(t["label"])
        self.btn_theme.setIcon(svg_icon("palette", t["accent"], 15))
        self.hdr_title.setText(
            f"<b style='font-size:15px;color:{t['text']}'>{html.escape(str(self.customer.get('full_name', '')))}</b>"
            f" &nbsp; <span style='color:{t['accent']};font-family:JetBrains Mono, monospace'>{html.escape(str(self.customer.get('user_id', '')))}</span>"
        )
        self.ledger_lbl.setStyleSheet(f"padding:10px;border-radius:12px;color:{t['accent']};font-weight:bold;")
        self.inline_preview.setStyleSheet(f"color:{t['muted']};padding:10px;border-radius:14px;")
        self.prof_lbl.setText(self._profile_html())
        self._rebuild_subcat_bar()
        self._render_docs()

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: (self.search_edit.setFocus(), self.search_edit.selectAll()))
        QShortcut(QKeySequence("Ctrl+U"), self, activated=self.upload_doc)
        QShortcut(QKeySequence("F5"), self, activated=lambda: self.refresh_all(silent=False))
        def _sel_all() -> None:
            fw = self.focusWidget()
            if isinstance(fw, QLineEdit):
                fw.selectAll()
                return
            self.doc_gallery._handle_batch("select_all")
        QShortcut(QKeySequence("Ctrl+A"), self, activated=_sel_all)
        def _del_shortcut() -> None:
            fw = self.focusWidget()
            if isinstance(fw, QLineEdit):
                return
            picked = [d for d in self.docs if str(d.get("doc_uid") or "") in self.doc_gallery.selected_uids]
            if len(picked) > 1:
                self._on_batch_action("delete", picked)
            else:
                self.delete_selected()
        QShortcut(QKeySequence("Delete"), self, activated=_del_shortcut)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".txt"):
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            allowed = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".txt"}
            paths = [
                url.toLocalFile()
                for url in event.mimeData().urls()
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in allowed
            ]
            if paths:
                event.acceptProposedAction()
                QTimer.singleShot(0, lambda p=paths: self.upload_doc(preselected_paths=p))
                return
        super().dropEvent(event)

    def _handle_sign_out(self) -> None:
        self._relock_scopes_sync(clear_all=True)
        if not self.embedded_admin:
            try:
                self._api_json("POST", "/api/auth/logout", {}, timeout=6.0)
            except Exception:
                pass
            self.sign_out_requested = True
        self.accept()

    def _apply_card_photo(self) -> None:
        photo_b64 = str(self.customer.get("photo_base64") or "")
        if photo_b64:
            if "," in photo_b64 and photo_b64.startswith("data:"):
                photo_b64 = photo_b64.split(",", 1)[1]
            pm = QPixmap()
            try:
                if pm.loadFromData(base64.b64decode(photo_b64)):
                    self.card_widget.canvas.photo_pixmap = pm
                    self.card_widget.canvas.update()
            except Exception:
                pass

    def _profile_html(self) -> str:
        c = self.customer
        esc = html.escape
        father = str(c.get("father_name") or "").strip()
        mother = str(c.get("mother_name") or "").strip()
        cf_list = c.get("custom_fields") or []
        if isinstance(cf_list, list) and (not father or not mother):
            for cf in cf_list:
                if not isinstance(cf, dict):
                    continue
                ck = str(cf.get("key") or "").strip().lower()
                cv = str(cf.get("value") or "").strip()
                if not cv:
                    continue
                if not father and any(tok in ck for tok in ("father", "s/o", "d/o")):
                    father = cv
                elif not mother and "mother" in ck:
                    mother = cv

        core_meta = {
            "user_id": ("User ID", str(c.get("user_id") or "").strip()),
            "full_name": ("Full Name", str(c.get("full_name") or "").strip()),
            "father_name": ("Father's Name", father),
            "mother_name": ("Mother's Name", mother),
            "phone": ("Mobile", str(c.get("phone") or "").strip()),
            "dob": ("Date of Birth", str(c.get("dob") or "").strip()),
            "email": ("Email", str(c.get("email") or "").strip()),
            "address": ("Address", str(c.get("address") or "").strip()),
            "blood_group": ("Blood Group", str(c.get("blood_group") or "").strip()),
        }
        default_keys = [
            "user_id",
            "full_name",
            "father_name",
            "mother_name",
            "phone",
            "dob",
            "email",
            "address",
            "blood_group",
        ]
        raw_order = c.get("profile_order") if isinstance(c.get("profile_order"), list) else []
        ordered = [k for k in raw_order if k in core_meta]
        for dk in default_keys:
            if dk not in ordered:
                ordered.append(dk)

        lines = []
        for k_row in ordered:
            label, val = core_meta[k_row]
            if val:
                lines.append(f"<b>{label}:</b> {esc(val)}")
        for cf in cf_list:
            if isinstance(cf, dict) and str(cf.get("key") or "").strip() and str(cf.get("value") or "").strip():
                lines.append(f"<b>{esc(str(cf['key']))}:</b> {esc(str(cf['value']))}")
        return "<br>".join(lines) if lines else "<span style='color:#94A3B8'>No details added yet.</span>"

    def _sub_cats_for(self, cat_name: str) -> list[str]:
        for k, vals in (self.sub_categories or {}).items():
            if k.lower() == (cat_name or "").lower():
                return list(vals)
        return []

    def _scope_pair(self, scope_type: str, scope_key: str) -> tuple[str, str]:
        return str(scope_type or "").strip().lower(), str(scope_key or "").strip().lower()

    def _sub_scope_key(self, cat: str, sub: str) -> str:
        return f"{str(cat or '').strip()}|{str(sub or '').strip()}"

    def _normalize_folder_locks(self, raw_locks) -> list[dict]:
        if isinstance(raw_locks, list):
            return [r for r in raw_locks if isinstance(r, dict)]
        out: list[dict] = []
        if isinstance(raw_locks, dict):
            for c in raw_locks.get("categories") or []:
                if str(c).strip():
                    out.append({"scope_type": "category", "scope_key": str(c).strip()})
            sub_map = raw_locks.get("sub_categories") or {}
            if isinstance(sub_map, dict):
                for c, s_list in sub_map.items():
                    for s in (s_list or []):
                        if str(c).strip() and str(s).strip():
                            out.append({"scope_type": "subcategory", "scope_key": f"{str(c).strip()}|{str(s).strip()}"})
        return out

    def _is_scope_locked(self, scope_type: str, scope_key: str) -> bool:
        target = self._scope_pair(scope_type, scope_key)
        for row in (self.folder_locks or []):
            if self._scope_pair(row.get("scope_type", ""), row.get("scope_key", "")) == target:
                return True
        return False

    def _is_folder_accessible(self, cat: str, sub: str = "") -> bool:
        if self.owner_unlocked_all:
            return True
        c = str(cat or "").strip()
        s = str(sub or "").strip()
        if c and c != "ALL" and self._is_scope_locked("category", c):
            if ("category", c.lower()) not in self._unlocked_tokens:
                return False
        if c and c != "ALL" and s and s != "ALL":
            sk = self._sub_scope_key(c, s)
            if self._is_scope_locked("subcategory", sk) and ("subcategory", sk.lower()) not in self._unlocked_tokens:
                return False
        return True

    def _folder_tokens_header(self) -> dict[str, str]:
        toks = [v for v in self._unlocked_tokens.values() if v]
        return {"X-Folder-Tokens": ",".join(toks)} if toks else {}

    def _update_relock_button(self) -> None:
        if hasattr(self, "btn_relock_now"):
            self.btn_relock_now.setVisible(bool(self._unlocked_tokens) and not self.owner_unlocked_all)

    def _purge_locked_doc_caches(self, scopes: list[tuple[str, str]]) -> None:
        if not scopes:
            return
        cat_set = {k for st, k in scopes if st == "category"}
        sub_set = {k for st, k in scopes if st == "subcategory"}
        for d in list(self.docs):
            dc = str(d.get("category") or "General").strip().lower()
            ds = str(d.get("sub_category") or "").strip().lower()
            full_sub = f"{dc}|{ds}" if ds else ""
            if dc in cat_set or (full_sub and full_sub in sub_set):
                uid = str(d.get("doc_uid") or "")
                if uid:
                    self._invalidate_doc_cache(uid)
                    self.doc_gallery.invalidate_thumb(uid)
        self._update_inline_preview(None)

    def _relock_scopes_sync(self, *, clear_all: bool = False, keep_cat: str = "ALL", keep_sub: str = "ALL") -> list[tuple[str, str]]:
        keep_c = str(keep_cat or "ALL").strip().lower()
        keep_s = str(keep_sub or "ALL").strip().lower()
        removed_pairs: list[tuple[str, str]] = []
        removed_toks: list[str] = []
        for k in list(self._unlocked_tokens.keys()):
            st, sk = k
            keep = False
            if not clear_all:
                if st == "category" and keep_c != "all" and sk == keep_c:
                    keep = True
                elif st == "subcategory" and keep_c != "all" and keep_s != "all" and sk == f"{keep_c}|{keep_s}":
                    keep = True
            if not keep:
                removed_toks.append(self._unlocked_tokens.pop(k))
                removed_pairs.append(k)
        self._update_relock_button()
        if removed_pairs:
            self._purge_locked_doc_caches(removed_pairs)
            self.docs = [
                d for d in self.docs
                if self._is_folder_accessible(str(d.get("category") or "General"), str(d.get("sub_category") or ""))
            ]
            if self.token and removed_toks:
                try:
                    self._http.request_json(
                        "POST",
                        "/api/me/folders/relock",
                        {"tokens": removed_toks},
                        token=self.token,
                        timeout=3.0,
                    )
                except Exception:
                    pass
        return removed_pairs

    def _relock_all_folders_now(self) -> None:
        self._relock_scopes_sync(clear_all=True)
        self.cat_combo.blockSignals(True)
        self.cat_combo.setCurrentText("ALL")
        self.cat_combo.blockSignals(False)
        self._current_open_cat = "ALL"
        self.selected_sub_cat = "ALL"
        self._rebuild_subcat_bar()
        self._sync_category_combo()
        self._render_docs()
        self.refresh_all(silent=True)
        show_frosted_toast(self, "All protected folders locked.", "info")

    def _prompt_unlock_folder(self, scope_type: str, scope_key: str, label: str) -> bool:
        if self.owner_unlocked_all or not self._is_scope_locked(scope_type, scope_key):
            return True
        pair = self._scope_pair(scope_type, scope_key)
        if pair in self._unlocked_tokens:
            return True
        pw, ok = QInputDialog.getText(
            self,
            "Protected Folder",
            f"Enter folder password to unlock '{label}':",
            QLineEdit.Password,
        )
        if not ok or not pw:
            return False
        try:
            res = self._api_json(
                "POST",
                "/api/me/folders/unlock",
                {"scope_type": scope_type, "scope_key": scope_key, "password": pw},
                timeout=20.0,
            )
            tok = str(res.get("folder_token") or "")
            if not tok:
                QMessageBox.warning(self, "Unlock Failed", "Server did not return unlock token.")
                return False
            self._unlocked_tokens[pair] = tok
            self._update_relock_button()
            return True
        except Exception as exc:
            QMessageBox.warning(self, "Incorrect Folder Password", str(exc))
            return False

    def _unlock_active_banner_folder(self) -> None:
        cat = self.cat_combo.currentText() or "ALL"
        sub = self.selected_sub_cat or "ALL"
        changed = False
        if cat != "ALL" and self._is_scope_locked("category", cat) and ("category", cat.lower()) not in self._unlocked_tokens:
            if not self._prompt_unlock_folder("category", cat, cat):
                return
            changed = True
        if cat != "ALL" and sub != "ALL":
            sk = self._sub_scope_key(cat, sub)
            if self._is_scope_locked("subcategory", sk) and ("subcategory", sk.lower()) not in self._unlocked_tokens:
                if not self._prompt_unlock_folder("subcategory", sk, f"{cat} / {sub}"):
                    return
                changed = True
        if changed:
            self.refresh_all(silent=True)

    def _category_from_combo_index(self, idx: int | None = None) -> str:
        i = self.cat_combo.currentIndex() if idx is None else idx
        d = self.cat_combo.itemData(i)
        if isinstance(d, str) and d:
            return d
        txt = self.cat_combo.itemText(i) if i >= 0 else "ALL"
        return "ALL" if txt == "ALL" else txt.removeprefix("🔒 ").removeprefix("🔓 ").strip()

    def _sync_category_combo(self) -> None:
        cur = self._current_open_cat or self._category_from_combo_index() or "ALL"
        self.cat_combo.blockSignals(True)
        self.cat_combo.clear()
        self.cat_combo.addItem("ALL", "ALL")
        for c in self.categories:
            locked = self._is_scope_locked("category", c)
            is_open = self.owner_unlocked_all or (("category", c.lower()) in self._unlocked_tokens)
            label = f"{'🔓 ' if (locked and is_open) else ('🔒 ' if locked else '')}{c}"
            self.cat_combo.addItem(label, c)
        matched = -1
        for i in range(self.cat_combo.count()):
            if str(self.cat_combo.itemData(i) or "").lower() == cur.lower():
                matched = i
                break
        self.cat_combo.setCurrentIndex(matched if matched >= 0 else 0)
        self.cat_combo.blockSignals(False)
        self._rebuild_subcat_bar()

    def _on_category_filter_changed(self, _txt: str) -> None:
        new_cat = self._category_from_combo_index()
        removed = self._relock_scopes_sync(keep_cat=new_cat, keep_sub="ALL")
        self._current_open_cat = new_cat
        self.selected_sub_cat = "ALL"
        unlocked_now = False
        if new_cat != "ALL" and self._is_scope_locked("category", new_cat) and not self._is_folder_accessible(new_cat, ""):
            unlocked_now = self._prompt_unlock_folder("category", new_cat, new_cat)
        self._sync_category_combo()
        self._render_docs()
        if removed or unlocked_now:
            self.refresh_all(silent=True)

    def _rebuild_subcat_bar(self) -> None:
        while self.subcat_lay.count():
            item = self.subcat_lay.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        cat = self._category_from_combo_index()
        if not cat or cat == "ALL":
            self.subcat_bar.setVisible(False)
            return
        t = theme_tokens(self._theme_mode)
        subs = self._sub_cats_for(cat)
        self.subcat_bar.setVisible(True)
        cat_lock_badge = " 🔒" if self._is_scope_locked("category", cat) else ""
        lbl = QLabel(f"<b>{html.escape(cat)}{cat_lock_badge}:</b>")
        lbl.setStyleSheet(f"border:none;background:transparent;color:{t['accent']};font-size:12px;")
        self.subcat_lay.addWidget(lbl)
        for s in ["ALL", *subs]:
            if s == "ALL":
                btn_lbl = "All"
            else:
                sk = self._sub_scope_key(cat, s)
                slocked = self._is_scope_locked("subcategory", sk)
                sopen = self.owner_unlocked_all or (("subcategory", sk.lower()) in self._unlocked_tokens)
                btn_lbl = f"{'🔓 ' if (slocked and sopen) else ('🔒 ' if slocked else '')}{s}"
            btn = QPushButton(btn_lbl)
            if self.selected_sub_cat == s:
                btn.setProperty("accent", "cyan")
            btn.clicked.connect(lambda _c=False, sub=s: self._select_sub_cat(sub))
            self.subcat_lay.addWidget(btn)

        b_add_sub = QPushButton("+ Sub-Cat")
        b_add_sub.setIcon(svg_icon("plus", "#10B981", 13))
        b_add_sub.clicked.connect(lambda _c=False, c=cat: self.add_subcategory_dialog(c))
        self.subcat_lay.addWidget(b_add_sub)
        b_lock_cat = QPushButton("Lock / PW")
        b_lock_cat.setIcon(svg_icon("lock", t["accent"], 13))
        b_lock_cat.clicked.connect(lambda _c=False, c=cat, sc=(self.selected_sub_cat if self.selected_sub_cat != "ALL" else ""): self.open_folder_lock_manager_dialog(pre_cat=c, pre_sub=sc))
        self.subcat_lay.addWidget(b_lock_cat)
        if subs:
            b_del_sub = QPushButton("Del Sub-Cat")
            b_del_sub.setIcon(svg_icon("trash", t["danger_fg"], 13))
            b_del_sub.setProperty("accent", "danger")
            b_del_sub.clicked.connect(lambda _c=False, c=cat: self.delete_subcategory_dialog(c))
            self.subcat_lay.addWidget(b_del_sub)

    def add_subcategory_dialog(self, cat: str) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Add Sub-Category in '{cat}'")
        dlg.setMinimumWidth(400)
        form = QFormLayout(dlg)
        ed_names = QLineEdit()
        ed_names.setPlaceholderText("Comma-separated names (e.g. Aadhaar, PAN)")
        chk_lock = QCheckBox("Protect folder(s) with password")
        ed_pw = QLineEdit(); ed_pw.setEchoMode(QLineEdit.Password); ed_pw.setPlaceholderText("Min 4 chars"); ed_pw.setEnabled(False)
        ed_pw2 = QLineEdit(); ed_pw2.setEchoMode(QLineEdit.Password); ed_pw2.setPlaceholderText("Confirm password"); ed_pw2.setEnabled(False)
        chk_lock.toggled.connect(lambda on: (ed_pw.setEnabled(on), ed_pw2.setEnabled(on)))
        form.addRow("Names:", ed_names)
        form.addRow("", chk_lock)
        form.addRow("Folder Password:", ed_pw)
        form.addRow("Confirm Password:", ed_pw2)
        btn = QPushButton("Create Sub-Category")
        btn.setProperty("accent", "emerald")
        form.addRow("", btn)

        def _submit() -> None:
            names = [x.strip() for x in ed_names.text().split(",") if x.strip()]
            if not names:
                QMessageBox.warning(dlg, "Invalid Name", "Enter at least one sub-category name.")
                return
            fpw = ""
            if chk_lock.isChecked():
                fpw = ed_pw.text()
                if len(fpw) < 4:
                    QMessageBox.warning(dlg, "Weak Password", "Folder password must be at least 4 characters.")
                    return
                if fpw != ed_pw2.text():
                    QMessageBox.warning(dlg, "Mismatch", "Folder passwords do not match.")
                    return
            btn.setEnabled(False)
            payload: dict = {"category": cat, "names": names}
            if fpw:
                payload["folder_password"] = fpw

            def _ok(res: dict) -> None:
                if isinstance(res.get("sub_categories"), dict):
                    self.sub_categories = dict(res["sub_categories"])
                if res.get("folder_locks") is not None:
                    self.folder_locks = self._normalize_folder_locks(res.get("folder_locks"))
                self._save_cached_state()
                self._rebuild_subcat_bar()
                dlg.accept()
                show_frosted_toast(self, "Sub-category added", "ok")

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                QMessageBox.warning(dlg, "Error", msg)

            if fpw:
                run_bg(self, lambda: self._api_json("POST", "/api/me/subcategories", payload), _ok, _err)
            else:
                def _ok_mut(res: dict) -> None:
                    if res.get("queued_offline"):
                        cur_subs = list(self.sub_categories.get(cat) or [])
                        for nm in names:
                            if nm not in cur_subs:
                                cur_subs.append(nm)
                        self.sub_categories[cat] = cur_subs
                        self._save_cached_state()
                        self._rebuild_subcat_bar()
                        self._update_sync_badge(online=False)
                        dlg.accept()
                        show_frosted_toast(self, "Sub-category encrypted & queued offline", "info")
                        return
                    _ok(res)
                run_bg(self, lambda: self._api_mutate("POST", "/api/me/subcategories", payload, op_tag="subcat"), _ok_mut, _err)

        btn.clicked.connect(_submit)
        dlg.exec()

    def delete_subcategory_dialog(self, cat: str) -> None:
        subs = self._sub_cats_for(cat)
        if not subs:
            return
        sub, ok = QInputDialog.getItem(self, "Delete Sub-Category", f"Select sub-category to remove from '{cat}':", subs, 0, False)
        if not ok or not sub:
            return
        fpw = ""
        sk = self._sub_scope_key(cat, sub)
        is_locked = self._is_scope_locked("subcategory", sk)
        if is_locked and not self.owner_unlocked_all:
            fpw, ok_pw = QInputDialog.getText(
                self,
                "Protected Folder Password",
                f"'{cat} / {sub}' is password-protected.\nEnter folder password to delete it:",
                QLineEdit.Password,
            )
            if not ok_pw or not fpw:
                return

        def _ok(res: dict) -> None:
            if res.get("queued_offline"):
                self.sub_categories[cat] = [s for s in (self.sub_categories.get(cat) or []) if s != sub]
                if self.selected_sub_cat == sub:
                    self.selected_sub_cat = "ALL"
                self._save_cached_state()
                self._rebuild_subcat_bar()
                self._render_docs()
                self._update_sync_badge(online=False)
                show_frosted_toast(self, "Sub-category delete queued offline", "info")
                return
            if isinstance(res.get("sub_categories"), dict):
                self.sub_categories = dict(res["sub_categories"])
            if isinstance(res.get("folder_locks"), list):
                self.folder_locks = list(res["folder_locks"])
            self._unlocked_tokens.pop(self._scope_pair("subcategory", sk), None)
            self._update_relock_button()
            if self.selected_sub_cat == sub:
                self.selected_sub_cat = "ALL"
            self._rebuild_subcat_bar()
            self.refresh_all(silent=True)
            show_frosted_toast(self, "Sub-category deleted", "ok")

        payload = {"category": cat, "name": sub}
        if fpw:
            payload["folder_password"] = fpw
            run_bg(self, lambda: self._api_json("POST", "/api/me/subcategories/delete", payload), _ok, lambda msg: QMessageBox.warning(self, "Error", msg))
        else:
            run_bg(self, lambda: self._api_mutate("POST", "/api/me/subcategories/delete", payload, op_tag="subcat"), _ok, lambda msg: QMessageBox.warning(self, "Error", msg))

    def _select_sub_cat(self, sub: str) -> None:
        cat = self._category_from_combo_index()
        removed = self._relock_scopes_sync(keep_cat=cat, keep_sub=sub)
        self.selected_sub_cat = sub
        unlocked_now = False
        if cat != "ALL" and sub != "ALL":
            sk = self._sub_scope_key(cat, sub)
            if self._is_scope_locked("subcategory", sk) and not self._is_folder_accessible(cat, sub):
                unlocked_now = self._prompt_unlock_folder("subcategory", sk, f"{cat} / {sub}")
        self._rebuild_subcat_bar()
        self._render_docs()
        if removed or unlocked_now:
            self.refresh_all(silent=True)

    def open_folder_lock_manager_dialog(self, pre_cat: str = "", pre_sub: str = "") -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Folder Password Encryption Manager")
        dlg.setMinimumWidth(460)
        lay = QFormLayout(dlg)

        cb_type = QComboBox()
        cb_type.addItem("Category Folder", "category")
        cb_type.addItem("Sub-Category Folder", "subcategory")
        if pre_sub:
            cb_type.setCurrentIndex(1)

        cb_cat = QComboBox()
        cb_cat.addItems(self.categories or ["General"])
        if pre_cat and pre_cat in self.categories:
            cb_cat.setCurrentText(pre_cat)
        else:
            cur_c = self._category_from_combo_index()
            if cur_c in self.categories:
                cb_cat.setCurrentText(cur_c)

        cb_sub = QComboBox()
        lbl_status = QLabel("")
        lbl_status.setWordWrap(True)
        cb_action = QComboBox()
        ed_cur = QLineEdit(); ed_cur.setEchoMode(QLineEdit.Password); ed_cur.setPlaceholderText("Current folder password")
        ed_new = QLineEdit(); ed_new.setEchoMode(QLineEdit.Password); ed_new.setPlaceholderText("New folder password (min 4 chars)")
        ed_cfm = QLineEdit(); ed_cfm.setEchoMode(QLineEdit.Password); ed_cfm.setPlaceholderText("Confirm new password")

        def _refresh_subs() -> None:
            cb_sub.clear()
            for s in self._sub_cats_for(cb_cat.currentText()):
                cb_sub.addItem(s, s)
            if pre_sub:
                i = cb_sub.findData(pre_sub)
                if i >= 0:
                    cb_sub.setCurrentIndex(i)

        def _sync_fields() -> None:
            is_sub = cb_type.currentData() == "subcategory"
            cb_sub.setEnabled(is_sub and cb_sub.count() > 0)
            cat_n = cb_cat.currentText()
            sub_n = str(cb_sub.currentData() or "")
            if is_sub and not sub_n:
                lbl_status.setText("No sub-categories under this category yet.")
                cb_action.setEnabled(False)
                ed_cur.setEnabled(False); ed_new.setEnabled(False); ed_cfm.setEnabled(False)
                return
            cb_action.setEnabled(True)
            stype = "subcategory" if is_sub else "category"
            skey = self._sub_scope_key(cat_n, sub_n) if is_sub else cat_n
            locked = self._is_scope_locked(stype, skey)
            cb_action.blockSignals(True)
            cb_action.clear()
            if locked:
                lbl_status.setText("🔒 Status: Password-Protected Folder")
                cb_action.addItem("Change Folder Password", "change")
                cb_action.addItem("Remove Folder Password", "remove")
            else:
                lbl_status.setText("🔓 Status: Unprotected Folder")
                cb_action.addItem("Set Folder Password", "set")
            cb_action.blockSignals(False)
            act = str(cb_action.currentData() or "set")
            _sync_pw_inputs(act)

        def _sync_pw_inputs(act: str | None = None) -> None:
            a = act or str(cb_action.currentData() or "set")
            needs_cur = a in ("change", "remove") and not self.owner_unlocked_all
            needs_new = a in ("set", "change")
            ed_cur.setEnabled(needs_cur)
            ed_new.setEnabled(needs_new)
            ed_cfm.setEnabled(needs_new)

        cb_type.currentIndexChanged.connect(_sync_fields)
        cb_cat.currentIndexChanged.connect(lambda: (_refresh_subs(), _sync_fields()))
        cb_sub.currentIndexChanged.connect(_sync_fields)
        cb_action.currentIndexChanged.connect(lambda: _sync_pw_inputs())
        _refresh_subs()
        _sync_fields()

        lay.addRow("Folder Scope:", cb_type)
        lay.addRow("Category:", cb_cat)
        lay.addRow("Sub-Category:", cb_sub)
        lay.addRow("Current State:", lbl_status)
        lay.addRow("Action:", cb_action)
        lay.addRow("Current Password:", ed_cur)
        lay.addRow("New Password:", ed_new)
        lay.addRow("Confirm Password:", ed_cfm)

        btn_save = QPushButton("Apply Folder Lock Change")
        btn_save.setProperty("accent", "cyan")
        lay.addRow("", btn_save)

        def _apply() -> None:
            is_sub = cb_type.currentData() == "subcategory"
            cat_n = cb_cat.currentText()
            sub_n = str(cb_sub.currentData() or "")
            if is_sub and not sub_n:
                return
            stype = "subcategory" if is_sub else "category"
            skey = self._sub_scope_key(cat_n, sub_n) if is_sub else cat_n
            act = str(cb_action.currentData() or "set")
            if act in ("set", "change"):
                if len(ed_new.text()) < 4:
                    QMessageBox.warning(dlg, "Weak Password", "Folder password must be at least 4 characters.")
                    return
                if ed_new.text() != ed_cfm.text():
                    QMessageBox.warning(dlg, "Mismatch", "New passwords do not match.")
                    return
            payload = {
                "scope_type": stype,
                "scope_key": skey,
                "action": act,
                "current_password": ed_cur.text(),
                "new_password": ed_new.text(),
            }
            btn_save.setEnabled(False)

            def _ok(res: dict) -> None:
                if res.get("folder_locks") is not None:
                    self.folder_locks = self._normalize_folder_locks(res.get("folder_locks"))
                self._unlocked_tokens.pop(self._scope_pair(stype, skey), None)
                self._update_relock_button()
                self._sync_category_combo()
                self._render_docs()
                self.refresh_all(silent=True)
                dlg.accept()
                show_frosted_toast(self, str(res.get("message") or "Folder lock updated"), "ok")

            def _err(msg: str) -> None:
                btn_save.setEnabled(True)
                QMessageBox.warning(dlg, "Folder Lock Error", msg)

            run_bg(self, lambda: self._api_json("POST", "/api/me/folders/lock", payload), _ok, _err)

        btn_save.clicked.connect(_apply)
        dlg.exec()

    def _api_json(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        timeout: float = 45.0,
        headers: dict[str, str] | None = None,
    ) -> dict:
        merged = self._folder_tokens_header()
        if headers:
            merged.update(headers)
        return self._http.request_json(method, path, body=body, token=self.token, headers=merged, timeout=timeout)

    def _begin_transfer_ring(self, caption: str = "Transferring...") -> int:
        self._ring_gen += 1
        self.transfer_ring.set_progress(0, caption)
        self.transfer_ring.setVisible(True)
        return self._ring_gen

    def _finish_transfer_ring(self, gen: int, *, ok: bool = True) -> None:
        if gen != self._ring_gen:
            return
        if ok:
            self.transfer_ring.set_progress(100, "Complete")
            QTimer.singleShot(2000, lambda g=gen: self.transfer_ring.setVisible(False) if g == self._ring_gen else None)
        else:
            self.transfer_ring.setVisible(False)

    def _api_mutate(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        op_tag: str = "sync",
        timeout: float = 45.0,
        upload_progress=None,
    ) -> dict:
        return self._sync_queue.send_or_enqueue(
            method,
            path,
            body,
            token=self.token,
            op_tag=op_tag,
            headers=self._folder_tokens_header(),
            timeout=timeout,
            upload_progress=upload_progress,
        )

    def _bytes_cache_key(self, path: str) -> str:
        uid = str(self.customer.get("user_id") or "CUST").upper()
        return f"cust_{uid}_{path}"

    def _invalidate_doc_cache(self, uid: str) -> None:
        paths = (
            f"/api/documents/{uid}/preview-image",
            f"/api/documents/{uid}/preview-image?page=1",
            f"/api/documents/{uid}/download",
            f"/api/documents/{uid}/file",
        )
        with self._preview_lock:
            for k in list(self._preview_cache.keys()):
                if f"/documents/{uid}/" in k:
                    self._preview_cache.pop(k, None)
        for p in paths:
            self._cache.delete_bytes(self._bytes_cache_key(p))
        self._cache.clear_prefix(self._bytes_cache_key(f"/api/documents/{uid}/"))

    def _cached_bytes_or_none(self, path: str) -> bytes | None:
        with self._preview_lock:
            hit = self._preview_cache.get(path)
        if hit:
            return hit
        disk = self._cache.get_bytes(self._bytes_cache_key(path))
        if disk:
            with self._preview_lock:
                self._preview_cache[path] = disk
            return disk
        return None

    def _api_bytes(self, path: str, *, allow_cache: bool = True, download_progress=None) -> bytes:
        if allow_cache:
            cached = self._cached_bytes_or_none(path)
            if cached is not None:
                if download_progress is not None:
                    try:
                        download_progress(len(cached), max(1, len(cached)))
                    except Exception:
                        pass
                return cached
        hdrs = {"Authorization": f"Bearer {self.token}", **self._folder_tokens_header()}
        status, raw = self._http.request_raw(
            "GET",
            path,
            headers=hdrs,
            timeout=25.0,
            download_progress=download_progress,
        )
        if status < 200 or status >= 300:
            err_msg = f"HTTP {status}"
            try:
                err_obj = json.loads(raw.decode("utf-8", errors="ignore"))
                if err_obj.get("error"):
                    err_msg = str(err_obj["error"])
            except Exception:
                pass
            raise RuntimeError(err_msg)
        if "/preview-image" in path or "/download" in path or "/file" in path:
            with self._preview_lock:
                self._preview_cache[path] = raw
            self._cache.put_bytes(self._bytes_cache_key(path), raw)
        return raw

    def _fetch_doc_thumbnail(self, doc: dict) -> bytes | None:
        uid = str(doc.get("doc_uid") or "")
        if not uid:
            return None
        cat = str(doc.get("category") or "General")
        sub = str(doc.get("sub_category") or "")
        if not self._is_folder_accessible(cat, sub):
            return None
        if uid.startswith("LOCAL-"):
            ext = str(doc.get("ext") or "").lower()
            if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
                return self._cached_bytes_or_none(f"/api/documents/{uid}/download")
            return None
        return self._api_bytes(f"/api/documents/{uid}/preview-image")

    def _selected_doc(self) -> dict | None:
        doc = self._active_doc or getattr(self.doc_gallery, "current_doc", None)
        if not isinstance(doc, dict):
            QMessageBox.information(self, "Select Document", "Please select a document first.")
            return None
        return doc

    def _uid_key(self) -> str:
        return str(self.customer.get("user_id") or "CUST").upper()

    def _apply_ledger(self, lg: dict) -> None:
        self._ledger_data = dict(lg or {})
        self.ledger_lbl.setText(
            f"Billed: ₹{self._ledger_data.get('total_billed', 0)}  |  "
            f"Paid: ₹{self._ledger_data.get('total_paid', 0)}  |  "
            f"Due: ₹{self._ledger_data.get('total_due', 0)}"
        )

    def _save_cached_state(self) -> None:
        uid = self._uid_key()
        self._cache.save_json(f"cust_docs_{uid}", self.docs)
        self._cache.save_json(f"cust_ws_{uid}", self.workspace_items)
        self._cache.save_json(
            f"cust_meta_{uid}",
            {
                "customer": self.customer,
                "categories": self.categories,
                "sub_categories": self.sub_categories,
            },
        )
        if self._ledger_data:
            self._cache.save_json(f"cust_ledger_{uid}", self._ledger_data)

    def _update_sync_badge(self, *, online: bool = True) -> None:
        pending = self._sync_queue.pending_count()
        if pending > 0:
            self.sync_status_lbl.setText(f"🔒 Encrypted Queue ({pending} pending) • Auto-syncs")
            self.sync_status_lbl.setStyleSheet("color:#fbbf24;font-size:12px;padding:0 8px;")
        elif online:
            self.sync_status_lbl.setText(f"⚡ Encrypted & Synced ({len(self.docs)} docs)")
            self.sync_status_lbl.setStyleSheet("color:#34d399;font-size:12px;padding:0 8px;")
        else:
            self.sync_status_lbl.setText(f"⚠ Encrypted Cache ({len(self.docs)} docs)")
            self.sync_status_lbl.setStyleSheet("color:#fbbf24;font-size:12px;padding:0 8px;")

    def _auto_flush_offline_queue(self) -> None:
        if not self.token or self._sync_queue.pending_count() <= 0:
            return

        def _work() -> dict:
            return self._sync_queue.flush_once(self.token)

        def _done(res: dict) -> None:
            if int(res.get("synced", 0)) > 0:
                self.refresh_all(silent=True)
            else:
                self._update_sync_badge(online=not bool(res.get("pending")))

        run_bg(self, _work, _done, lambda _m: None)

    def _load_cached_first(self) -> None:
        uid = self._uid_key()
        cmeta = self._cache.load_json(f"cust_meta_{uid}")
        if isinstance(cmeta, dict):
            if isinstance(cmeta.get("customer"), dict):
                self.customer.update(cmeta["customer"])
                self.card_widget.canvas.set_customer(self.customer)
                self._apply_card_photo()
                self.prof_lbl.setText(self._profile_html())
            if isinstance(cmeta.get("categories"), list) and cmeta["categories"]:
                self.categories = list(cmeta["categories"])
            if isinstance(cmeta.get("sub_categories"), dict):
                self.sub_categories = dict(cmeta["sub_categories"])
            self._sync_category_combo()
        cws = self._cache.load_json(f"cust_ws_{uid}")
        if isinstance(cws, list):
            self.workspace_items = cws
        cdocs = self._cache.load_json(f"cust_docs_{uid}")
        if isinstance(cdocs, list):
            self.docs = cdocs
            self._render_docs()
        clg = self._cache.load_json(f"cust_ledger_{uid}")
        if isinstance(clg, dict):
            self._apply_ledger(clg)
        pending = self._sync_queue.pending_count()
        if pending > 0:
            self._update_sync_badge(online=False)
        elif isinstance(cdocs, list) or isinstance(clg, dict):
            self.sync_status_lbl.setText(f"Encrypted Cache ({len(self.docs)} docs) • Syncing...")
            self.sync_status_lbl.setStyleSheet("color:#fbbf24;font-size:12px;padding:0 8px;")

    def refresh_all(self, _checked: bool = False, *, silent: bool = False) -> None:
        self._refresh_gen += 1
        gen = self._refresh_gen
        self.sync_status_lbl.setText("⏳ Syncing Cloud Vault...")
        self.sync_status_lbl.setStyleSheet("color:#7dd3fc;font-size:12px;padding:0 8px;")

        def _fetch() -> dict:
            if self.token and self._sync_queue.pending_count() > 0:
                self._sync_queue.flush_once(self.token)
            try:
                boot = self._api_json("GET", "/api/customer/bootstrap")
                if isinstance(boot, dict) and "documents" in boot:
                    return boot
            except Exception as exc:
                msg = str(exc).lower()
                if "404" not in msg and "not found" not in msg and "mock" not in msg:
                    raise
            dres = self._api_json("GET", "/api/documents")
            return {"documents": list(dres.get("documents", []) or []), "ledger": None}

        def _ok(boot: dict) -> None:
            if gen != self._refresh_gen:
                return
            if isinstance(boot.get("customer"), dict):
                self.customer.update(boot["customer"])
                self.card_widget.canvas.set_customer(self.customer)
                self._apply_card_photo()
                self.prof_lbl.setText(self._profile_html())
                t = theme_tokens(self._theme_mode)
                self.hdr_title.setText(
                    f"<b style='font-size:15px;color:{t['text']}'>{html.escape(str(self.customer.get('full_name', '')))}</b>"
                    f" &nbsp; <span style='color:{t['accent']};font-family:monospace'>[{html.escape(str(self.customer.get('user_id', '')))}]</span>"
                )
            if isinstance(boot.get("categories"), list) and boot["categories"]:
                self.categories = list(boot["categories"])
            if isinstance(boot.get("sub_categories"), dict):
                self.sub_categories = dict(boot["sub_categories"])
            if boot.get("folder_locks") is not None:
                self.folder_locks = self._normalize_folder_locks(boot.get("folder_locks"))
            if isinstance(boot.get("locked_doc_counts"), dict):
                self.locked_doc_counts = dict(boot["locked_doc_counts"])
            self.owner_unlocked_all = bool(boot.get("owner_unlocked_all", False))
            self._update_relock_button()
            if isinstance(boot.get("recent_activity"), list):
                self.recent_activity = list(boot["recent_activity"])
            if isinstance(boot.get("workspace_items"), list):
                self.workspace_items = list(boot["workspace_items"])
            self._sync_category_combo()

            self.docs = list(boot.get("documents", []) or [])
            self._render_docs()
            lg = boot.get("ledger")
            if lg is not None:
                self._apply_ledger(lg)
            elif not self._ledger_data:
                self._apply_ledger({})
            self._save_cached_state()
            self._update_sync_badge(online=True)

        def _err(msg: str) -> None:
            if gen != self._refresh_gen:
                return
            self._update_sync_badge(online=False)
            if not silent and not self.docs:
                QMessageBox.warning(self, "Error", f"Could not load documents: {msg}")

        run_bg(self, _fetch, _ok, _err)

    def _render_docs(self) -> None:
        q = self.search_edit.text().strip().lower()
        cat = self._category_from_combo_index() or "ALL"
        sub_cat = self.selected_sub_cat or "ALL"
        sort_by = self.sort_combo.currentText()
        blocked = cat != "ALL" and not self._is_folder_accessible(cat, sub_cat)
        if hasattr(self, "lock_banner"):
            if blocked:
                scope_lbl = f"{cat} / {sub_cat}" if sub_cat != "ALL" else cat
                self.lock_banner_lbl.setText(f"🔒 Folder '{scope_lbl}' is password-protected. Unlock to view its files.")
                self.lock_banner.setVisible(True)
                self.vault_split.setVisible(False)
                self.filtered_docs = []
                self.doc_gallery.set_docs([])
                return
            else:
                self.lock_banner.setVisible(False)
                self.vault_split.setVisible(True)

        items = [
            d for d in self.docs
            if self._is_folder_accessible(str(d.get("category", "General")), str(d.get("sub_category", "")))
            and (cat == "ALL" or str(d.get("category", "General")).lower() == cat.lower())
            and (sub_cat == "ALL" or str(d.get("sub_category", "")).lower() == sub_cat.lower())
            and (
                not q
                or q in str(d.get("title", "")).lower()
                or q in str(d.get("sub_category", "")).lower()
                or q in str(d.get("doc_uid", "")).lower()
            )
        ]
        if sort_by == "Name A-Z":
            items.sort(key=lambda x: str(x.get("title", "")).lower())
        elif sort_by == "Category":
            items.sort(key=lambda x: str(x.get("category", "")).lower())
        elif sort_by == "Largest":
            items.sort(key=lambda x: int(x.get("size_bytes", 0)), reverse=True)
        self.filtered_docs = items
        self.doc_gallery.set_docs(items)

    # ── Per-Customer Category Management ────────────────────────────────────

    def add_category_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("New Category Folder")
        dlg.setMinimumWidth(400)
        form = QFormLayout(dlg)
        ed_name = QLineEdit(); ed_name.setPlaceholderText("e.g. Property, Medical, Tax")
        chk_lock = QCheckBox("Protect this folder with password")
        ed_pw = QLineEdit(); ed_pw.setEchoMode(QLineEdit.Password); ed_pw.setPlaceholderText("Min 4 chars"); ed_pw.setEnabled(False)
        ed_pw2 = QLineEdit(); ed_pw2.setEchoMode(QLineEdit.Password); ed_pw2.setPlaceholderText("Confirm password"); ed_pw2.setEnabled(False)
        chk_lock.toggled.connect(lambda on: (ed_pw.setEnabled(on), ed_pw2.setEnabled(on)))
        form.addRow("Category Name:", ed_name)
        form.addRow("", chk_lock)
        form.addRow("Folder Password:", ed_pw)
        form.addRow("Confirm Password:", ed_pw2)
        btn = QPushButton("Create Folder")
        btn.setProperty("accent", "emerald")
        form.addRow("", btn)

        def _create() -> None:
            clean_cat = ed_name.text().strip()
            if not clean_cat:
                QMessageBox.warning(dlg, "Invalid Name", "Enter a category name.")
                return
            fpw = ""
            if chk_lock.isChecked():
                fpw = ed_pw.text()
                if len(fpw) < 4:
                    QMessageBox.warning(dlg, "Weak Password", "Folder password must be at least 4 characters.")
                    return
                if fpw != ed_pw2.text():
                    QMessageBox.warning(dlg, "Mismatch", "Folder passwords do not match.")
                    return
            btn.setEnabled(False)
            self.sync_status_lbl.setText("⏳ Adding category...")
            payload: dict = {"name": clean_cat}
            if fpw:
                payload["folder_password"] = fpw

            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    if clean_cat not in self.categories:
                        self.categories.append(clean_cat)
                    self._save_cached_state()
                    self._sync_category_combo()
                    self._render_docs()
                    self._update_sync_badge(online=False)
                    dlg.accept()
                    show_frosted_toast(self, f"Category '{clean_cat}' encrypted & queued offline", "info")
                    return
                self.categories = list(res.get("categories", self.categories))
                if isinstance(res.get("sub_categories"), dict):
                    self.sub_categories = dict(res["sub_categories"])
                if res.get("folder_locks") is not None:
                    self.folder_locks = self._normalize_folder_locks(res.get("folder_locks"))
                self._save_cached_state()
                self._sync_category_combo()
                self._render_docs()
                self._update_sync_badge(online=True)
                dlg.accept()
                show_frosted_toast(self, f"Created '{clean_cat}'", "ok")

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                self.sync_status_lbl.setText("Category error")
                QMessageBox.warning(dlg, "Error", msg)

            if fpw:
                run_bg(self, lambda: self._api_json("POST", "/api/me/categories", payload), _ok, _err)
            else:
                run_bg(self, lambda: self._api_mutate("POST", "/api/me/categories", payload, op_tag="category"), _ok, _err)

        btn.clicked.connect(_create)
        dlg.exec()

    def delete_selected_category(self) -> None:
        choices = [c for c in self.categories if c.lower() != "general"]
        if not choices:
            QMessageBox.information(self, "No Deletable Category", "Only custom categories can be deleted ('General' is constant).")
            return
        pre = self._category_from_combo_index()
        idx = choices.index(pre) if pre in choices else 0
        cat_name, ok = QInputDialog.getItem(
            self,
            "Delete Category",
            "Select category to delete (documents will safely move to 'General'):",
            choices,
            idx,
            False,
        )
        if not ok or not cat_name:
            return
        fpw = ""
        is_locked = self._is_scope_locked("category", cat_name)
        if is_locked and not self.owner_unlocked_all:
            fpw, ok_pw = QInputDialog.getText(
                self,
                "Protected Folder Password",
                f"Category '{cat_name}' is password-protected.\nEnter folder password to delete it:",
                QLineEdit.Password,
            )
            if not ok_pw or not fpw:
                return
        if QMessageBox.question(
            self,
            "Confirm Delete",
            f"Delete category '{cat_name}'? Any documents inside it will move to 'General'.",
        ) != QMessageBox.Yes:
            return

        def _ok(res: dict) -> None:
            if res.get("queued_offline"):
                self.categories = [c for c in self.categories if c != cat_name]
                self.sub_categories.pop(cat_name, None)
                for d in self.docs:
                    if str(d.get("category", "")).lower() == cat_name.lower():
                        d["category"] = "General"
                if self._category_from_combo_index() == cat_name:
                    self.cat_combo.setCurrentIndex(0)
                self._save_cached_state()
                self._sync_category_combo()
                self._render_docs()
                self._update_sync_badge(online=False)
                show_frosted_toast(self, "Category delete queued offline", "info")
                return
            self.categories = list(res.get("categories", self.categories))
            if isinstance(res.get("sub_categories"), dict):
                self.sub_categories = dict(res["sub_categories"])
            if isinstance(res.get("folder_locks"), list):
                self.folder_locks = list(res["folder_locks"])
            self._unlocked_tokens.pop(self._scope_pair("category", cat_name), None)
            self._update_relock_button()
            if self._category_from_combo_index() == cat_name:
                self.cat_combo.setCurrentIndex(0)
            self.refresh_all(silent=True)
            show_frosted_toast(self, f"Deleted '{cat_name}'", "ok")

        def _err(msg: str) -> None:
            QMessageBox.warning(self, "Delete Category Error", msg)

        payload = {"name": cat_name}
        if fpw:
            payload["folder_password"] = fpw
            run_bg(self, lambda: self._api_json("POST", "/api/me/categories/delete", payload), _ok, _err)
        else:
            run_bg(self, lambda: self._api_mutate("POST", "/api/me/categories/delete", payload, op_tag="category"), _ok, _err)

    # ── Profile Edit & Custom Fields ────────────────────────────────────────

    def open_edit_profile(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Edit Profile, Parent Names & Field Order")
        dlg.setMinimumWidth(600)
        dlg.resize(640, 620)
        lay = QVBoxLayout(dlg)

        scroll = QScrollArea(dlg)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body_w = QWidget()
        body_lay = QVBoxLayout(body_w)
        body_lay.setSpacing(10)

        hint_ord = QLabel("<b>Core Profile Fields</b> &nbsp;<span style='color:#94A3B8'>(Use ▲ / ▼ to arrange display order)</span>")
        body_lay.addWidget(hint_ord)

        core_container = QVBoxLayout()
        core_container.setSpacing(6)
        body_lay.addLayout(core_container)

        c = self.customer
        father_val = str(c.get("father_name") or "").strip()
        mother_val = str(c.get("mother_name") or "").strip()
        if not father_val or not mother_val:
            for cf_it in c.get("custom_fields") or []:
                if not isinstance(cf_it, dict):
                    continue
                ck = str(cf_it.get("key") or "").strip().lower()
                cv = str(cf_it.get("value") or "").strip()
                if cv and not father_val and any(tok in ck for tok in ("father", "s/o", "d/o")):
                    father_val = cv
                elif cv and not mother_val and "mother" in ck:
                    mother_val = cv

        core_specs = {
            "user_id": ("User ID (Locked)", str(c.get("user_id", "")), True, ""),
            "full_name": ("Full Name *", str(c.get("full_name", "")), False, "Full legal name"),
            "father_name": ("Father's Name", father_val, False, "Father / guardian name"),
            "mother_name": ("Mother's Name", mother_val, False, "Mother name"),
            "phone": ("Mobile Number", str(c.get("phone", "")), False, "Mobile number"),
            "dob": ("Date of Birth", str(c.get("dob", "")), False, "YYYY-MM-DD"),
            "email": ("Email", str(c.get("email", "")), False, "Email address"),
            "address": ("Address", str(c.get("address", "")), False, "Residential address"),
            "blood_group": ("Blood Group", str(c.get("blood_group", "")), False, "e.g. O+, B+"),
        }
        default_keys = [
            "user_id",
            "full_name",
            "father_name",
            "mother_name",
            "phone",
            "dob",
            "email",
            "address",
            "blood_group",
        ]
        raw_order = c.get("profile_order") if isinstance(c.get("profile_order"), list) else []
        ordered_keys = [k for k in raw_order if k in core_specs]
        for dk in default_keys:
            if dk not in ordered_keys:
                ordered_keys.append(dk)

        core_rows: list[tuple[str, QWidget, QLineEdit]] = []
        core_editors: dict[str, QLineEdit] = {}

        def _rebuild_core_layout() -> None:
            while core_container.count():
                core_container.takeAt(0)
            for _, rw, _ in core_rows:
                core_container.addWidget(rw)

        def _move_core(key_name: str, delta: int) -> None:
            idx = next((i for i, item in enumerate(core_rows) if item[0] == key_name), -1)
            nxt = idx + delta
            if idx < 0 or nxt < 0 or nxt >= len(core_rows):
                return
            core_rows[idx], core_rows[nxt] = core_rows[nxt], core_rows[idx]
            _rebuild_core_layout()

        for k_item in ordered_keys:
            lbl_txt, init_val, is_ro, ph_txt = core_specs[k_item]
            row_w = QWidget()
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(6)
            lbl_w = QLabel(lbl_txt)
            lbl_w.setFixedWidth(132)
            ed_w = QLineEdit(init_val)
            ed_w.setReadOnly(is_ro)
            if ph_txt:
                ed_w.setPlaceholderText(ph_txt)
            b_up = QPushButton("▲")
            b_up.setFixedWidth(30)
            b_up.setToolTip("Move field up")
            b_dn = QPushButton("▼")
            b_dn.setFixedWidth(30)
            b_dn.setToolTip("Move field down")
            b_up.clicked.connect(lambda _c=False, k=k_item: _move_core(k, -1))
            b_dn.clicked.connect(lambda _c=False, k=k_item: _move_core(k, 1))
            rl.addWidget(lbl_w)
            rl.addWidget(ed_w, 1)
            rl.addWidget(b_up)
            rl.addWidget(b_dn)
            core_rows.append((k_item, row_w, ed_w))
            core_editors[k_item] = ed_w

        _rebuild_core_layout()

        cf_hdr = QHBoxLayout()
        cf_hdr.addWidget(QLabel("<b>Custom Profile Fields</b> &nbsp;<span style='color:#94A3B8'>(Arrange with ▲ / ▼)</span>"))
        cf_hdr.addStretch()
        btn_add_cf = QPushButton("+ Add Field")
        btn_add_cf.setProperty("accent", "emerald")
        cf_hdr.addWidget(btn_add_cf)
        body_lay.addLayout(cf_hdr)

        cf_container = QVBoxLayout()
        cf_container.setSpacing(6)
        cf_rows: list[tuple[QWidget, QLineEdit, QLineEdit]] = []

        def _rebuild_cf_layout() -> None:
            while cf_container.count():
                cf_container.takeAt(0)
            for rw, _, _ in cf_rows:
                cf_container.addWidget(rw)

        def _move_cf(row_w: QWidget, delta: int) -> None:
            idx = next((i for i, item in enumerate(cf_rows) if item[0] is row_w), -1)
            nxt = idx + delta
            if idx < 0 or nxt < 0 or nxt >= len(cf_rows):
                return
            cf_rows[idx], cf_rows[nxt] = cf_rows[nxt], cf_rows[idx]
            _rebuild_cf_layout()

        def _add_cf_row(k: str = "", v: str = "") -> None:
            row_w = QWidget()
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(6)
            ek = QLineEdit(k); ek.setPlaceholderText("Field Name (e.g. PAN / Aadhaar)")
            ev = QLineEdit(v); ev.setPlaceholderText("Value")
            b_up = QPushButton("▲"); b_up.setFixedWidth(30)
            b_dn = QPushButton("▼"); b_dn.setFixedWidth(30)
            bdel = QPushButton("Delete")
            bdel.setProperty("accent", "danger")

            b_up.clicked.connect(lambda _c=False, rw=row_w: _move_cf(rw, -1))
            b_dn.clicked.connect(lambda _c=False, rw=row_w: _move_cf(rw, 1))

            def _remove() -> None:
                cf_rows[:] = [x for x in cf_rows if x[0] is not row_w]
                row_w.setParent(None)
                row_w.deleteLater()

            bdel.clicked.connect(_remove)
            rl.addWidget(ek, 1)
            rl.addWidget(ev, 2)
            rl.addWidget(b_up)
            rl.addWidget(b_dn)
            rl.addWidget(bdel)
            cf_rows.append((row_w, ek, ev))
            cf_container.addWidget(row_w)

        for item in self.customer.get("custom_fields") or []:
            if isinstance(item, dict) and item.get("key"):
                _add_cf_row(str(item["key"]), str(item.get("value", "")))

        btn_add_cf.clicked.connect(lambda: _add_cf_row())
        body_lay.addLayout(cf_container)
        body_lay.addStretch()

        scroll.setWidget(body_w)
        lay.addWidget(scroll, 1)

        save_btn = QPushButton("Save Profile Changes")
        save_btn.setProperty("accent", "cyan")
        lay.addWidget(save_btn)

        def _save() -> None:
            custom_fields = []
            for _rw, ek, ev in cf_rows:
                k_txt = ek.text().strip()
                if k_txt:
                    custom_fields.append({"key": k_txt, "value": ev.text().strip()})
            payload = {
                "full_name": core_editors["full_name"].text().strip(),
                "father_name": core_editors["father_name"].text().strip(),
                "mother_name": core_editors["mother_name"].text().strip(),
                "phone": core_editors["phone"].text().strip(),
                "dob": core_editors["dob"].text().strip(),
                "address": core_editors["address"].text().strip(),
                "email": core_editors["email"].text().strip(),
                "blood_group": core_editors["blood_group"].text().strip(),
                "profile_order": [k for k, _, _ in core_rows],
                "custom_fields": custom_fields,
            }
            save_btn.setEnabled(False)
            save_btn.setText("Saving & Encrypting...")

            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    self.customer.update({k: v for k, v in payload.items() if v != "" or k in ("custom_fields", "email", "blood_group", "father_name", "mother_name", "profile_order")})
                    self.card_widget.canvas.set_customer(self.customer)
                    self.prof_lbl.setText(self._profile_html())
                    self._save_cached_state()
                    self._update_sync_badge(online=False)
                    QMessageBox.information(
                        dlg,
                        "Saved Offline (Encrypted)",
                        "Profile changes encrypted locally with AES-256-GCM and queued to sync automatically when online.",
                    )
                    dlg.accept()
                    return
                if isinstance(res.get("customer"), dict):
                    self.customer.update(res["customer"])
                self.card_widget.canvas.set_customer(self.customer)
                self.prof_lbl.setText(self._profile_html())
                self._save_cached_state()
                QMessageBox.information(dlg, "Saved", "Profile details & display order updated!")
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                save_btn.setEnabled(True)
                save_btn.setText("Save Profile Changes")
                QMessageBox.warning(dlg, "Profile Error", msg)

            run_bg(self, lambda: self._api_mutate("PUT", "/api/me/profile", payload, op_tag="profile"), _ok, _err)

        save_btn.clicked.connect(_save)
        dlg.exec()

    def open_about_dialog(self) -> None:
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

    def change_photo_dialog(self) -> None:
        choice, ok = QInputDialog.getItem(
            self,
            "Change Profile Photo",
            "Choose photo source:",
            ["Upload New Photo", "Choose from Vault Photos"],
            0,
            False,
        )
        if not ok:
            return
        if choice == "Upload New Photo":
            self.upload_photo()
            return
        imgs = [d for d in self.docs if str(d.get("ext") or "").lower() in (".png", ".jpg", ".jpeg", ".webp")]
        if not imgs:
            QMessageBox.information(self, "Vault Photos", "No image files available in your Vault yet.")
            return
        titles = [f"{d.get('title', d['doc_uid'])} ({d['doc_uid']})" for d in imgs]
        picked, ok2 = QInputDialog.getItem(self, "Select Vault Photo", "Pick an uploaded image:", titles, 0, False)
        if not ok2:
            return
        doc = imgs[titles.index(picked)]
        self._set_photo_from_vault_doc(doc)

    def _set_photo_from_vault_doc(self, doc: dict) -> None:
        def _work() -> dict:
            import io
            from PIL import Image
            raw = self._api_bytes(f"/api/documents/{doc['doc_uid']}/download")
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            im.thumbnail((420, 420))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=86)
            b64_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            res = self._api_mutate("POST", "/api/me/photo", {"photo_base64": b64_url}, op_tag="photo")
            if res.get("queued_offline"):
                res["photo_base64"] = b64_url
            return res

        def _ok(res: dict) -> None:
            if res.get("photo_base64"):
                self.customer["photo_base64"] = res["photo_base64"]
            self._apply_card_photo()
            self.card_widget.canvas.set_customer(self.customer)
            self._save_cached_state()
            if res.get("queued_offline"):
                self._update_sync_badge(online=False)
                show_frosted_toast(self, "Photo encrypted & queued offline", "info")
            else:
                show_frosted_toast(self, "Profile photo updated", "ok")

        run_bg(self, _work, _ok, lambda msg: QMessageBox.warning(self, "Photo Error", msg))

    # ── Photo & Upload (with Category + Sub-Category Picker) ────────────────

    def upload_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select ID Card Photo", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if not path:
            return
        fp = Path(path)
        self.sync_status_lbl.setText("⏳ Encrypting & uploading ID photo...")

        def _work() -> dict:
            try:
                import io
                from PIL import Image
                im = Image.open(fp).convert("RGB")
                im.thumbnail((420, 420))
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=86)
                b64_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            except Exception:
                mime = "image/png" if fp.suffix.lower() == ".png" else "image/jpeg"
                b64_url = f"data:{mime};base64," + base64.b64encode(fp.read_bytes()).decode("ascii")
            res = self._api_mutate("POST", "/api/me/photo", {"photo_base64": b64_url}, op_tag="photo")
            if res.get("queued_offline"):
                res["photo_base64"] = b64_url
            return res

        def _ok(res: dict) -> None:
            if res.get("photo_base64"):
                self.customer["photo_base64"] = res["photo_base64"]
            self.card_widget.canvas.set_customer(self.customer, photo_path=fp)
            self._save_cached_state()
            if res.get("queued_offline"):
                self._update_sync_badge(online=False)
                QMessageBox.information(self, "Saved Offline (Encrypted)", "ID Card photo encrypted locally and queued to sync automatically!")
            else:
                self._update_sync_badge(online=True)
                QMessageBox.information(self, "Updated", "ID Card photo saved securely!")

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Photo error")
            QMessageBox.critical(self, "Photo Error", msg)

        run_bg(self, _work, _ok, _err)

    def upload_doc(self, _checked: bool = False, preselected_paths: list[str] | None = None) -> None:
        if preselected_paths:
            paths = [str(p) for p in preselected_paths if Path(p).is_file()]
        else:
            paths, _ = QFileDialog.getOpenFileNames(
                self,
                "Select One or Multiple Documents to Upload",
                "",
                "Documents (*.pdf *.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.txt)",
            )
        if not paths:
            return
        files_list: list[Path] = [Path(p) for p in paths]
        dlg = QDialog(self)
        dlg.setWindowTitle(
            f"Upload Document — {files_list[0].name}" if len(files_list) == 1 else f"Upload {len(files_list)} Documents"
        )
        dlg.setMinimumWidth(460)
        form = QFormLayout(dlg)

        lbl_files = QLabel()
        lbl_files.setWordWrap(True)

        def _refresh_files_label() -> None:
            preview_names = ", ".join(p.name for p in files_list[:4])
            extra = f" (+{len(files_list) - 4} more)" if len(files_list) > 4 else ""
            lbl_files.setText(f"{len(files_list)} file(s): {preview_names}{extra}")

        _refresh_files_label()
        btn_more = QPushButton("+ Add More Files")

        def _add_more() -> None:
            more, _ = QFileDialog.getOpenFileNames(
                dlg, "Add Documents", "", "Documents (*.pdf *.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.txt)"
            )
            seen = {str(p.resolve()) for p in files_list}
            for m in more:
                pm = Path(m)
                if pm.is_file() and str(pm.resolve()) not in seen:
                    files_list.append(pm)
                    seen.add(str(pm.resolve()))
            _refresh_files_label()

        btn_more.clicked.connect(_add_more)
        file_row = QHBoxLayout()
        file_row.addWidget(lbl_files, 1)
        file_row.addWidget(btn_more)

        ed_title = QLineEdit(files_list[0].stem if len(files_list) == 1 else "")
        if len(files_list) > 1:
            ed_title.setPlaceholderText("Optional title prefix (blank = use each filename)")
        ed_cat = QComboBox()
        ed_cat.addItems(self.categories or ["General"])
        cur_cat = self._category_from_combo_index()
        if cur_cat in self.categories:
            ed_cat.setCurrentText(cur_cat)
        elif "General" in self.categories:
            ed_cat.setCurrentText("General")

        ed_sub = QComboBox()

        def _sync_subs(c_name: str) -> None:
            ed_sub.clear()
            subs = self._sub_cats_for(c_name)
            ed_sub.addItem("— Optional —", "")
            for s in subs:
                ed_sub.addItem(s, s)
            if self.selected_sub_cat in subs:
                si = ed_sub.findData(self.selected_sub_cat)
                if si >= 0:
                    ed_sub.setCurrentIndex(si)

        ed_cat.currentTextChanged.connect(_sync_subs)
        _sync_subs(ed_cat.currentText())

        ed_issue = QLineEdit(); ed_issue.setPlaceholderText("YYYY-MM-DD (optional)")
        ed_exp = QLineEdit(); ed_exp.setPlaceholderText("YYYY-MM-DD (optional)")
        pbar = QProgressBar(); pbar.setVisible(False)
        ring_up = CircularProgressBadge(40, dlg)
        ring_up.setVisible(False)
        lbl_up_pct = QLabel("")
        lbl_up_pct.setStyleSheet("color:#7DD3FC;font-size:12px;")
        lbl_up_pct.setVisible(False)
        prog_row = QHBoxLayout()
        prog_row.addWidget(ring_up)
        prog_row.addWidget(pbar, 1)
        prog_row.addWidget(lbl_up_pct)

        form.addRow("Files:", file_row)
        form.addRow("Title:" if len(files_list) == 1 else "Title Prefix:", ed_title)
        form.addRow("Category:", ed_cat)
        form.addRow("Sub-Category:", ed_sub)
        form.addRow("Issue Date:", ed_issue)
        form.addRow("Expiry Date:", ed_exp)
        form.addRow("", prog_row)
        up_btn = QPushButton("Encrypt & Upload")
        up_btn.setProperty("accent", "cyan")
        form.addRow("", up_btn)

        def _go() -> None:
            target_cat = ed_cat.currentText() or "General"
            target_sub = str(ed_sub.currentData() or "")
            if not self._is_folder_accessible(target_cat, ""):
                if not self._prompt_unlock_folder("category", target_cat, target_cat):
                    return
            if target_sub:
                sk = self._sub_scope_key(target_cat, target_sub)
                if self._is_scope_locked("subcategory", sk) and not self._is_folder_accessible(target_cat, target_sub):
                    if not self._prompt_unlock_folder("subcategory", sk, f"{target_cat} / {target_sub}"):
                        return

            prefix = ed_title.text().strip()
            total = len(files_list)
            oversized = [fp.name for fp in files_list if fp.stat().st_size > 25 * 1024 * 1024]
            if oversized:
                QMessageBox.warning(dlg, "File Too Large", f"Must be under 25 MB:\n" + "\n".join(oversized[:6]))
                return

            up_btn.setEnabled(False)
            btn_more.setEnabled(False)
            up_btn.setText(f"Encrypting & Uploading ({total})...")
            pbar.setRange(0, 100)
            pbar.setValue(0)
            pbar.setVisible(True)
            ring_up.set_progress(0, "0% · Starting...")
            ring_up.setVisible(True)
            lbl_up_pct.setText("0%")
            lbl_up_pct.setVisible(True)
            ring_up.progressPosted.connect(lambda p, note: (pbar.setValue(p), lbl_up_pct.setText(note)))
            ring_gen = self._begin_transfer_ring(f"Uploading {total} file(s)")

            def _work_multi() -> dict:
                uploaded = 0
                queued = 0
                errs: list[str] = []
                queued_docs: list[dict] = []
                for idx_f, fp in enumerate(files_list, start=1):
                    try:
                        raw_bytes = fp.read_bytes()
                        if total == 1:
                            title = prefix or fp.stem
                        elif prefix:
                            title = f"{prefix} — {fp.stem}"
                        else:
                            title = fp.stem
                        payload = {
                            "filename": fp.name,
                            "title": title,
                            "category": target_cat,
                            "sub_category": target_sub,
                            "issue_date": ed_issue.text().strip(),
                            "expiry_date": ed_exp.text().strip(),
                            "content_base64": base64.b64encode(raw_bytes).decode("ascii"),
                        }

                        def _on_up_chunk(sent_b: int, tot_b: int, i_f: int = idx_f, fn: str = fp.name) -> None:
                            frac = sent_b / max(1, tot_b)
                            overall = int(((i_f - 1) + frac) * 100.0 / max(1, total))
                            note = f"{overall}% · {fn} ({i_f}/{total})"
                            ring_up.post_progress(overall, note)
                            self.transfer_ring.post_progress(overall, note)

                        res = self._api_mutate(
                            "POST",
                            "/api/documents/upload",
                            payload,
                            op_tag="upload",
                            timeout=90.0,
                            upload_progress=_on_up_chunk,
                        )
                        if res.get("queued_offline"):
                            temp_uid = f"LOCAL-{secrets.token_hex(4).upper()}"
                            self._cache.put_bytes(self._bytes_cache_key(f"/api/documents/{temp_uid}/download"), raw_bytes)
                            queued_docs.append(
                                {
                                    "doc_uid": temp_uid,
                                    "title": f"{payload['title']} [Pending Sync]",
                                    "original_name": fp.name,
                                    "category": target_cat,
                                    "sub_category": target_sub,
                                    "issue_date": payload["issue_date"],
                                    "expiry_date": payload["expiry_date"],
                                    "ext": fp.suffix.lower(),
                                    "size_bytes": len(raw_bytes),
                                    "pending_sync": True,
                                }
                            )
                            queued += 1
                        else:
                            uploaded += 1
                    except Exception as exc:
                        errs.append(f"{fp.name}: {exc}")
                return {"uploaded": uploaded, "queued": queued, "queued_docs": queued_docs, "errors": errs}

            def _ok(summary: dict) -> None:
                ring_up.set_progress(100, "Done")
                pbar.setValue(100)
                lbl_up_pct.setText("100%")
                self._finish_transfer_ring(ring_gen, ok=True)
                for qd in summary.get("queued_docs") or []:
                    self.docs.insert(0, qd)
                if summary.get("queued"):
                    self._save_cached_state()
                    self._render_docs()
                    self._update_sync_badge(online=False)
                errs = list(summary.get("errors") or [])
                if errs:
                    up_btn.setEnabled(True)
                    btn_more.setEnabled(True)
                    up_btn.setText("Retry / Upload")
                    QMessageBox.warning(
                        dlg,
                        "Partial Upload",
                        f"Uploaded {summary.get('uploaded', 0)}, queued {summary.get('queued', 0)}, failed {len(errs)}:\n" + "\n".join(errs[:5]),
                    )
                    if summary.get("uploaded", 0) > 0:
                        self.refresh_all(silent=True)
                    return
                dlg.accept()
                if summary.get("queued"):
                    show_frosted_toast(self, f"{summary['queued']} file(s) encrypted & queued offline", "info")
                else:
                    show_frosted_toast(self, f"Uploaded {summary.get('uploaded', total)} file(s)", "ok")
                    self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                up_btn.setEnabled(True)
                btn_more.setEnabled(True)
                up_btn.setText("Encrypt & Upload")
                QMessageBox.critical(dlg, "Upload Failed", msg)

            run_bg(self, _work_multi, _ok, _err)

        up_btn.clicked.connect(_go)
        dlg.exec()

    def _rescale_inline_preview(self) -> None:
        if self._inline_pm is None or self._inline_pm.isNull() or not hasattr(self, "inline_preview"):
            return
        w = max(140, self.inline_preview.width() - 18)
        h = max(120, self.inline_preview.height() - 18)
        self.inline_preview.setPixmap(self._inline_pm.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _set_inline_pixmap(self, raw: bytes) -> None:
        pm = QPixmap()
        if pm.loadFromData(raw):
            self._inline_pm = pm
            self._rescale_inline_preview()
            self.inline_preview.setText("")
        else:
            self._inline_pm = None
            self.inline_preview.setPixmap(QPixmap())
            self.inline_preview.setText("Preview unavailable")

    def _update_inline_preview(self, item) -> None:
        doc = item if isinstance(item, dict) else (item.data(0, Qt.UserRole) if item is not None else None)
        if isinstance(doc, dict):
            self._active_doc = doc
        self._preview_gen += 1
        gen = self._preview_gen
        if not isinstance(doc, dict):
            self._inline_pm = None
            self.inline_preview.setPixmap(QPixmap())
            self.inline_preview.setText("Select a document to preview")
            return
        path = f"/api/documents/{doc['doc_uid']}/preview-image"
        cached = self._cached_bytes_or_none(path)
        if cached is not None:
            self._set_inline_pixmap(cached)
            return
        self._inline_pm = None
        self.inline_preview.setPixmap(QPixmap())
        self.inline_preview.setText("⏳ Loading preview...")

        def _ok(raw: bytes) -> None:
            if gen == self._preview_gen:
                self._set_inline_pixmap(raw)

        def _err(_msg: str) -> None:
            if gen == self._preview_gen:
                self.inline_preview.setPixmap(QPixmap())
                self.inline_preview.setText("Preview unavailable")

        run_bg(self, lambda: self._api_bytes(path), _ok, _err)

    def view_selected(self) -> None:
        doc = self._selected_doc()
        if not doc:
            return
        path = f"/api/documents/{doc['doc_uid']}/preview-image"
        cached = self._cached_bytes_or_none(path)
        if cached is not None:
            self._open_preview_dialog(doc, cached)
            return
        self.sync_status_lbl.setText(f"⏳ Loading {doc.get('title', 'document')}...")

        def _ok(raw: bytes) -> None:
            self.sync_status_lbl.setText(f"⚡ Encrypted & Synced ({len(self.docs)} docs)")
            self._open_preview_dialog(doc, raw)

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Preview error")
            QMessageBox.warning(self, "Preview Error", msg)

        run_bg(self, lambda: self._api_bytes(path), _ok, _err)

    def _open_preview_dialog(self, doc: dict, raw: bytes) -> None:
        try:
            t = theme_tokens(self._theme_mode)
            dlg = QDialog(self)
            dlg.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
            dlg.resize(960, 760)
            lay = QVBoxLayout(dlg)

            pm_box = QPixmap()
            pm_box.loadFromData(raw)
            state = {"scale": 1.0, "rot": 0, "page": 1, "doc": doc, "base_pm": pm_box}
            lbl = QLabel()
            lbl.setAlignment(Qt.AlignCenter)

            scroll = QScrollArea()
            scroll.setWidget(lbl)
            scroll.setWidgetResizable(True)
            scroll.setStyleSheet(f"background:{t['bg']}; border:1px solid {t['border']}; border-radius:10px;")

            bar = QHBoxLayout()
            btn_prev_doc = QPushButton("◀ Prev Doc")
            btn_next_doc = QPushButton("Next Doc ▶")
            btn_prev_pg = QPushButton("Prev Page")
            lbl_page = QLabel("Page 1")
            btn_next_pg = QPushButton("Next Page")
            btn_rot = QPushButton("Rotate 90°")
            btn_out = QPushButton("Zoom -")
            btn_fit = QPushButton("100%")
            btn_in = QPushButton("Zoom +")

            def _sync_controls() -> None:
                cur_d = state["doc"]
                is_pdf = str(cur_d.get("ext") or "").lower() == ".pdf" and not str(cur_d.get("doc_uid") or "").startswith("LOCAL-")
                btn_prev_pg.setVisible(is_pdf)
                lbl_page.setVisible(is_pdf)
                btn_next_pg.setVisible(is_pdf)
                btn_prev_pg.setEnabled(state["page"] > 1)
                lbl_page.setText(f"Page {state['page']}")
                dlg.setWindowTitle(f"Preview — {cur_d.get('title', '')}")

            def _apply_zoom() -> None:
                s = max(0.25, min(5.0, state["scale"]))
                state["scale"] = s
                pm = state["base_pm"]
                if pm.isNull():
                    return
                if state["rot"] % 360:
                    pm = pm.transformed(QTransform().rotate(state["rot"] % 360), Qt.SmoothTransformation)
                tw = max(100, int(pm.width() * s))
                th = max(100, int(pm.height() * s))
                lbl.setPixmap(pm.scaled(tw, th, Qt.KeepAspectRatio, Qt.SmoothTransformation))

            def _load_doc_page(d: dict, page_num: int) -> None:
                q_p = f"/api/documents/{d['doc_uid']}/preview-image" + (f"?page={page_num}" if page_num > 1 else "")
                def _ok(raw_bytes: bytes) -> None:
                    np = QPixmap()
                    if np.loadFromData(raw_bytes):
                        state["doc"] = d
                        state["page"] = page_num
                        state["rot"] = 0
                        state["scale"] = 1.0
                        state["base_pm"] = np
                        _sync_controls()
                        _apply_zoom()
                run_bg(self, lambda: self._api_bytes(q_p), _ok, lambda m: QMessageBox.warning(dlg, "Preview Error", m))

            def _step_doc(delta: int) -> None:
                docs_list = self.filtered_docs or self.docs
                if not docs_list:
                    return
                cur_uid = state["doc"].get("doc_uid")
                idx = next((i for i, d in enumerate(docs_list) if d.get("doc_uid") == cur_uid), 0)
                nxt = docs_list[(idx + delta) % len(docs_list)]
                if nxt.get("doc_uid") == cur_uid:
                    return
                self._active_doc = nxt
                _load_doc_page(nxt, 1)

            btn_prev_doc.clicked.connect(lambda: _step_doc(-1))
            btn_next_doc.clicked.connect(lambda: _step_doc(1))
            btn_prev_pg.clicked.connect(lambda: _load_doc_page(state["doc"], max(1, state["page"] - 1)))
            btn_next_pg.clicked.connect(lambda: _load_doc_page(state["doc"], state["page"] + 1))
            btn_rot.clicked.connect(lambda: (state.update(rot=(state["rot"] + 90) % 360), _apply_zoom()))
            btn_out.clicked.connect(lambda: (state.update(scale=state["scale"] * 0.8), _apply_zoom()))
            btn_fit.clicked.connect(lambda: (state.update(scale=1.0), _apply_zoom()))
            btn_in.clicked.connect(lambda: (state.update(scale=state["scale"] * 1.25), _apply_zoom()))
            for w in (btn_prev_doc, btn_next_doc, btn_prev_pg, lbl_page, btn_next_pg, btn_rot, btn_out, btn_fit, btn_in):
                bar.addWidget(w)
            bar.addStretch()
            lay.addLayout(bar)
            lay.addWidget(scroll, 1)
            _sync_controls()
            _apply_zoom()
            dlg.exec()
        except Exception as exc:
            QMessageBox.warning(self, "Preview Error", str(exc))

    def edit_selected(self) -> None:
        doc = self._selected_doc()
        if not doc:
            return
        if str(doc.get("doc_uid", "")).startswith("LOCAL-"):
            QMessageBox.information(self, "Pending Sync", "This document is encrypted in your offline queue. Wait until it syncs online to edit details.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Edit — {doc.get('title', '')}")
        dlg.setMinimumWidth(400)
        form = QFormLayout(dlg)
        ed_title = QLineEdit(str(doc.get("title", "")))
        ed_cat = QComboBox()
        ed_cat.addItems(self.categories or ["General"])
        ed_cat.setCurrentText(str(doc.get("category", "General")))

        ed_sub = QComboBox()

        def _sync_subs(c_name: str, init_val: str = "") -> None:
            ed_sub.clear()
            subs = self._sub_cats_for(c_name)
            ed_sub.addItem("— Optional —", "")
            for s in subs:
                ed_sub.addItem(s, s)
            if init_val and init_val not in subs:
                ed_sub.addItem(init_val, init_val)
            idx = ed_sub.findData(init_val)
            ed_sub.setCurrentIndex(idx if idx >= 0 else 0)

        ed_cat.currentTextChanged.connect(lambda txt: _sync_subs(txt, ""))
        _sync_subs(ed_cat.currentText(), str(doc.get("sub_category", "")))

        ed_issue = QLineEdit(str(doc.get("issue_date", "")))
        ed_issue.setPlaceholderText("YYYY-MM-DD")
        ed_exp = QLineEdit(str(doc.get("expiry_date", "")))
        ed_exp.setPlaceholderText("YYYY-MM-DD")
        form.addRow("Name:", ed_title)
        form.addRow("Category:", ed_cat)
        form.addRow("Sub-Category:", ed_sub)
        form.addRow("Issue Date:", ed_issue)
        form.addRow("Expiry Date:", ed_exp)
        save_btn = QPushButton("Save Changes")
        save_btn.setProperty("accent", "cyan")
        form.addRow("", save_btn)

        def _save() -> None:
            payload = {
                "title": ed_title.text().strip(),
                "category": ed_cat.currentText(),
                "sub_category": str(ed_sub.currentData() or ""),
                "issue_date": ed_issue.text().strip(),
                "expiry_date": ed_exp.text().strip(),
            }
            save_btn.setEnabled(False)
            save_btn.setText("Saving...")

            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    doc.update(payload)
                    self._save_cached_state()
                    self._render_docs()
                    self._update_sync_badge(online=False)
                    dlg.accept()
                    show_frosted_toast(self, "Details encrypted & queued offline", "info")
                    return
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                save_btn.setEnabled(True)
                save_btn.setText("Save Changes")
                QMessageBox.warning(dlg, "Error", msg)

            run_bg(self, lambda: self._api_mutate("PUT", f"/api/documents/{doc['doc_uid']}", payload, op_tag="doc_edit"), _ok, _err)

        save_btn.clicked.connect(_save)
        dlg.exec()

    def studio_selected(self) -> None:
        doc = self._selected_doc()
        if not doc:
            return
        path = f"/api/documents/{doc['doc_uid']}/preview-image"
        cached = self._cached_bytes_or_none(path)
        if cached is not None:
            self._open_studio_dialog(doc, cached)
            return
        self.sync_status_lbl.setText("⏳ Opening Studio...")

        def _ok(raw: bytes) -> None:
            self.sync_status_lbl.setText(f"⚡ Encrypted & Synced ({len(self.docs)} docs)")
            self._open_studio_dialog(doc, raw)

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Studio error")
            QMessageBox.warning(self, "Studio Error", f"Could not load preview: {msg}")

        run_bg(self, lambda: self._api_bytes(path), _ok, _err)

    def _open_studio_dialog(self, doc: dict, src_raw: bytes) -> None:
        try:
            from ui_crop_canvas import ASPECT_PRESETS, MODE_CORNERS, MODE_CROP, CropCanvasWidget
            from image_lab_engine import warp_perspective
        except ImportError:
            from app.ui_crop_canvas import ASPECT_PRESETS, MODE_CORNERS, MODE_CROP, CropCanvasWidget  # type: ignore[no-redef]
            from app.image_lab_engine import warp_perspective  # type: ignore[no-redef]

        dlg = QDialog(self)
        dlg.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        dlg.setWindowTitle(f"Document Studio — {doc.get('title', '')}")
        dlg.setMinimumSize(620, 460)
        dlg.resize(1040, 680)
        studio_root = QVBoxLayout(dlg)
        studio_split = QSplitter(Qt.Horizontal)
        studio_root.addWidget(studio_split, 1)

        left_box = QWidget()
        left_lay = QVBoxLayout(left_box)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(8)

        mode_bar = QHBoxLayout()
        btn_mode_crop = QPushButton("Crop Box")
        btn_mode_crop.setProperty("accent", "cyan")
        btn_mode_corners = QPushButton("4-Corner Align")
        cb_aspect = QComboBox()
        for k in ASPECT_PRESETS:
            cb_aspect.addItem(k, ASPECT_PRESETS[k])
        btn_apply_tool = QPushButton("Apply Selection")
        btn_apply_tool.setProperty("accent", "emerald")
        btn_reset_geom = QPushButton("Reset Geometry")
        for w in (btn_mode_crop, btn_mode_corners, cb_aspect, btn_apply_tool, btn_reset_geom):
            mode_bar.addWidget(w)
        left_lay.addLayout(mode_bar)

        canvas = CropCanvasWidget(left_box)
        left_lay.addWidget(canvas, 1)
        studio_split.addWidget(left_box)

        ctrl_scroll = QScrollArea()
        ctrl_scroll.setWidgetResizable(True)
        ctrl_scroll.setFrameShape(QFrame.NoFrame)
        ctrl_host = QWidget()
        form_w = QVBoxLayout(ctrl_host)
        form = QFormLayout()
        cb_fmt = QComboBox()
        cb_fmt.addItems(["jpg", "png", "pdf"])

        def _make_slider_row(label: str, lo: int, hi: int, val: int) -> tuple[QSlider, QSpinBox]:
            sl = QSlider(Qt.Horizontal)
            sl.setRange(lo, hi)
            sl.setValue(val)
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setValue(val)
            sp.setFixedWidth(68)
            sl.valueChanged.connect(sp.setValue)
            sp.valueChanged.connect(sl.setValue)
            row = QHBoxLayout()
            row.addWidget(sl, 1)
            row.addWidget(sp)
            form.addRow(label, row)
            return sl, sp

        form.addRow("Format:", cb_fmt)
        sl_rot, _ = _make_slider_row("Rotate (-180°..+180°):", -180, 180, 0)
        sl_br, _ = _make_slider_row("Brightness:", 40, 180, 100)
        sl_ct, _ = _make_slider_row("Contrast:", 40, 200, 100)
        sl_sat, _ = _make_slider_row("Saturation:", 0, 220, 100)
        sl_shp, _ = _make_slider_row("Sharpness:", 50, 250, 100)
        sl_sm, _ = _make_slider_row("Smoothness:", 0, 5, 0)

        sp_cl = QDoubleSpinBox(); sp_cl.setRange(0.0, 95.0); sp_cl.setDecimals(1); sp_cl.setValue(0.0)
        sp_ct = QDoubleSpinBox(); sp_ct.setRange(0.0, 95.0); sp_ct.setDecimals(1); sp_ct.setValue(0.0)
        sp_cr = QDoubleSpinBox(); sp_cr.setRange(5.0, 100.0); sp_cr.setDecimals(1); sp_cr.setValue(100.0)
        sp_cb = QDoubleSpinBox(); sp_cb.setRange(5.0, 100.0); sp_cb.setDecimals(1); sp_cb.setValue(100.0)
        crop_row = QHBoxLayout()
        for lbl_t, sp_w in (("L%", sp_cl), ("T%", sp_ct), ("R%", sp_cr), ("B%", sp_cb)):
            crop_row.addWidget(QLabel(lbl_t))
            crop_row.addWidget(sp_w)
        form.addRow("Crop (%):", crop_row)
        chk_gray = QCheckBox("Black & White (Grayscale)")
        sp_kb = QSpinBox()
        sp_kb.setRange(0, 20480)
        sp_kb.setSpecialValueText("Auto")
        cb_save_mode = QComboBox()
        cb_save_mode.addItems(["Replace Original", "Save as New Version", "Save as New File"])
        ed_new_title = QLineEdit(str(doc.get("title", "")))
        cb_dest_cat = QComboBox()
        cb_dest_cat.addItems(self.categories or ["General"])
        cb_dest_cat.setCurrentText(str(doc.get("category", "General")))
        cb_dest_sub = QComboBox()

        def _sync_dest_subs(c_name: str, init_sub: str = "") -> None:
            cb_dest_sub.clear()
            cb_dest_sub.addItem("None", "")
            for s in self._sub_cats_for(c_name):
                cb_dest_sub.addItem(s, s)
            if init_sub:
                si = cb_dest_sub.findData(init_sub)
                if si >= 0:
                    cb_dest_sub.setCurrentIndex(si)

        cb_dest_cat.currentTextChanged.connect(lambda t: _sync_dest_subs(t, ""))
        _sync_dest_subs(cb_dest_cat.currentText(), str(doc.get("sub_category", "")))

        form.addRow("Save Mode:", cb_save_mode)
        form.addRow("Title:", ed_new_title)
        form.addRow("Category:", cb_dest_cat)
        form.addRow("Sub-Category:", cb_dest_sub)
        form.addRow("Target Size (KB):", sp_kb)
        form.addRow("", chk_gray)
        form_w.addLayout(form)

        save_btn = QPushButton("Save Document")
        save_btn.setProperty("accent", "emerald")
        save_btn.setMinimumHeight(40)
        form_w.addWidget(save_btn)
        form_w.addStretch()
        ctrl_scroll.setWidget(ctrl_host)
        studio_split.addWidget(ctrl_scroll)
        studio_split.setStretchFactor(0, 3)
        studio_split.setStretchFactor(1, 2)

        from PIL import Image, ImageEnhance, ImageFilter, ImageOps

        orig_img = ImageOps.exif_transpose(Image.open(io.BytesIO(src_raw))).convert("RGB")
        orig_img.thumbnail((960, 1080))
        working_img = orig_img.copy()
        op_log: list[dict] = []
        sync_guard = {"busy": False}

        def _refresh_preview(*, keep_crop: bool = True) -> None:
            im = working_img.copy()
            if sl_rot.value() != 0:
                im = im.rotate(-sl_rot.value(), expand=True)
            if sl_br.value() != 100:
                im = ImageEnhance.Brightness(im).enhance(sl_br.value() / 100.0)
            if sl_ct.value() != 100:
                im = ImageEnhance.Contrast(im).enhance(sl_ct.value() / 100.0)
            if sl_sat.value() != 100:
                im = ImageEnhance.Color(im).enhance(sl_sat.value() / 100.0)
            if sl_shp.value() != 100:
                im = ImageEnhance.Sharpness(im).enhance(sl_shp.value() / 100.0)
            if sl_sm.value() > 0:
                im = im.filter(ImageFilter.GaussianBlur(radius=float(sl_sm.value())))
            if chk_gray.isChecked():
                im = ImageOps.grayscale(im).convert("RGB")
            canvas.set_image(im, keep_crop=keep_crop)

        def _set_spins(l: float, t: float, r: float, b: float) -> None:
            sync_guard["busy"] = True
            sp_cl.setValue(round(l, 1))
            sp_ct.setValue(round(t, 1))
            sp_cr.setValue(round(r, 1))
            sp_cb.setValue(round(b, 1))
            sync_guard["busy"] = False

        def _on_canvas_crop_changed(box) -> None:
            if sync_guard["busy"]:
                return
            if box is None:
                _set_spins(0.0, 0.0, 100.0, 100.0)
            else:
                _set_spins(box[0] * 100.0, box[1] * 100.0, box[2] * 100.0, box[3] * 100.0)

        def _on_spins_changed() -> None:
            if sync_guard["busy"]:
                return
            sync_guard["busy"] = True
            canvas.set_crop_norm((sp_cl.value() / 100.0, sp_ct.value() / 100.0, sp_cr.value() / 100.0, sp_cb.value() / 100.0))
            sync_guard["busy"] = False

        def _bake_pending_rot() -> None:
            nonlocal working_img
            rot = sl_rot.value()
            if rot != 0:
                working_img = working_img.rotate(-rot, expand=True)
                op_log.append({"op": "rotate", "deg": ((rot % 360) + 360) % 360})
                sl_rot.blockSignals(True)
                sl_rot.setValue(0)
                sl_rot.blockSignals(False)

        def _switch_canvas_mode(mode: str) -> None:
            canvas.set_mode(mode)
            btn_mode_crop.setProperty("accent", "cyan" if mode == MODE_CROP else "")
            btn_mode_corners.setProperty("accent", "cyan" if mode == MODE_CORNERS else "")
            for b in (btn_mode_crop, btn_mode_corners):
                b.style().unpolish(b)
                b.style().polish(b)
            btn_apply_tool.setText("Apply Straighten" if mode == MODE_CORNERS else "Apply Crop")

        def _apply_active_tool() -> None:
            nonlocal working_img
            if canvas.mode() == MODE_CORNERS:
                try:
                    _bake_pending_rot()
                    pts = canvas.corners_norm()
                    op_log.append({"op": "quad", "quad_pct": [[round(x * 100.0, 2), round(y * 100.0, 2)] for x, y in pts]})
                    working_img = warp_perspective(working_img, pts).convert("RGB")
                    working_img.thumbnail((960, 1080))
                    canvas.reset_corners()
                    canvas.clear_crop()
                    _set_spins(0.0, 0.0, 100.0, 100.0)
                    _switch_canvas_mode(MODE_CROP)
                    _refresh_preview(keep_crop=False)
                except Exception as exc:
                    QMessageBox.warning(dlg, "Straighten Error", str(exc))
                return
            cn = canvas.crop_norm()
            if cn is None and (sp_cl.value() > 0.1 or sp_ct.value() > 0.1 or sp_cr.value() < 99.9 or sp_cb.value() < 99.9):
                cn = (sp_cl.value() / 100.0, sp_ct.value() / 100.0, sp_cr.value() / 100.0, sp_cb.value() / 100.0)
            if cn is None:
                return
            _bake_pending_rot()
            w, h = working_img.size
            x1 = max(0, min(w - 2, int(round(w * cn[0]))))
            y1 = max(0, min(h - 2, int(round(h * cn[1]))))
            x2 = max(x1 + 1, min(w, int(round(w * cn[2]))))
            y2 = max(y1 + 1, min(h, int(round(h * cn[3]))))
            if x1 > 0 or y1 > 0 or x2 < w or y2 < h:
                working_img = working_img.crop((x1, y1, x2, y2))
                op_log.append(
                    {
                        "op": "crop",
                        "crop_pct": [round(cn[0] * 100.0, 2), round(cn[1] * 100.0, 2), round(cn[2] * 100.0, 2), round(cn[3] * 100.0, 2)],
                    }
                )
            canvas.clear_crop()
            _set_spins(0.0, 0.0, 100.0, 100.0)
            _refresh_preview(keep_crop=False)

        def _reset_geometry() -> None:
            nonlocal working_img
            working_img = orig_img.copy()
            op_log.clear()
            sl_rot.setValue(0)
            canvas.reset_corners()
            canvas.clear_crop()
            _set_spins(0.0, 0.0, 100.0, 100.0)
            _switch_canvas_mode(MODE_CROP)
            _refresh_preview(keep_crop=False)

        btn_mode_crop.clicked.connect(lambda: _switch_canvas_mode(MODE_CROP))
        btn_mode_corners.clicked.connect(lambda: _switch_canvas_mode(MODE_CORNERS))
        cb_aspect.currentIndexChanged.connect(lambda: canvas.set_aspect_ratio(cb_aspect.currentData()))
        btn_apply_tool.clicked.connect(_apply_active_tool)
        btn_reset_geom.clicked.connect(_reset_geometry)
        canvas.cropChanged.connect(_on_canvas_crop_changed)
        for sp_w in (sp_cl, sp_ct, sp_cr, sp_cb):
            sp_w.valueChanged.connect(_on_spins_changed)
        for sl in (sl_rot, sl_br, sl_ct, sl_sat, sl_shp, sl_sm):
            sl.valueChanged.connect(lambda _v=None: _refresh_preview(keep_crop=True))
        chk_gray.toggled.connect(lambda _v=None: _refresh_preview(keep_crop=True))
        _switch_canvas_mode(MODE_CROP)
        _refresh_preview(keep_crop=False)

        def _process() -> None:
            if canvas.mode() == MODE_CORNERS:
                pts_cur = canvas.corners_norm()
                default_pts = [(0.08, 0.08), (0.92, 0.08), (0.92, 0.92), (0.08, 0.92)]
                if any(abs(a[0] - b[0]) > 0.005 or abs(a[1] - b[1]) > 0.005 for a, b in zip(pts_cur, default_pts)):
                    if QMessageBox.question(
                        dlg,
                        "Apply Corner Alignment?",
                        "You adjusted the 4 corners in Align mode. Apply 4-corner straighten before saving?",
                    ) == QMessageBox.Yes:
                        _apply_active_tool()
            final_ops = list(op_log)
            if sl_rot.value() != 0:
                final_ops.append({"op": "rotate", "deg": ((sl_rot.value() % 360) + 360) % 360})
            cn = canvas.crop_norm()
            if cn is None and (sp_cl.value() > 0.1 or sp_ct.value() > 0.1 or sp_cr.value() < 99.9 or sp_cb.value() < 99.9):
                cn = (sp_cl.value() / 100.0, sp_ct.value() / 100.0, sp_cr.value() / 100.0, sp_cb.value() / 100.0)
            if cn is not None:
                final_ops.append(
                    {
                        "op": "crop",
                        "crop_pct": [round(cn[0] * 100.0, 2), round(cn[1] * 100.0, 2), round(cn[2] * 100.0, 2), round(cn[3] * 100.0, 2)],
                    }
                )

            mode_map = {0: "replace", 1: "new_version", 2: "new_file"}
            payload: dict = {
                "format": cb_fmt.currentText(),
                "rotate_deg": 0,
                "save_mode": mode_map.get(cb_save_mode.currentIndex(), "replace"),
                "new_title": ed_new_title.text().strip(),
                "category": cb_dest_cat.currentText() or "General",
                "sub_category": str(cb_dest_sub.currentData() or ""),
                "brightness": sl_br.value() / 100.0,
                "contrast": sl_ct.value() / 100.0,
                "saturation": sl_sat.value() / 100.0,
                "sharpness": sl_shp.value() / 100.0,
                "smooth": float(sl_sm.value()),
                "grayscale": chk_gray.isChecked(),
                "target_kb": sp_kb.value() or None,
                "ops": final_ops,
            }
            save_btn.setEnabled(False)
            save_btn.setText("Processing & Syncing...")

            def _ok(res: dict) -> None:
                self._invalidate_doc_cache(str(doc.get("doc_uid") or ""))
                self.doc_gallery.invalidate_thumb(str(doc.get("doc_uid") or ""))
                new_doc = res.get("document") if isinstance(res, dict) else None
                if isinstance(new_doc, dict) and new_doc.get("doc_uid"):
                    self._invalidate_doc_cache(str(new_doc["doc_uid"]))
                    self.doc_gallery.invalidate_thumb(str(new_doc["doc_uid"]))
                    self._active_doc = new_doc
                self._inline_pm = None
                self._update_inline_preview(None)
                out_kb = res.get("output_kb") if isinstance(res, dict) else None
                if not out_kb and isinstance(new_doc, dict) and new_doc.get("size_bytes"):
                    out_kb = round(float(new_doc["size_bytes"]) / 1024.0, 1)
                size_note = f"\nOutput Size: {out_kb} KB" if out_kb else ""
                QMessageBox.information(dlg, "Saved", f"Document processed and saved securely!{size_note}")
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                save_btn.setEnabled(True)
                save_btn.setText("Save Document")
                QMessageBox.warning(dlg, "Studio Error", msg)

            run_bg(self, lambda: self._api_json("POST", f"/api/documents/{doc['doc_uid']}/process", payload, timeout=60.0), _ok, _err)

        save_btn.clicked.connect(_process)
        dlg.exec()

    def _download_multiple_docs(self, docs: list[dict]) -> None:
        if not docs:
            return
        msg = QMessageBox(self)
        msg.setWindowTitle(f"Download {len(docs)} Selected Files")
        msg.setText(f"How would you like to download {len(docs)} selected documents?")
        b_zip = msg.addButton("Save as Single ZIP Archive", QMessageBox.AcceptRole)
        b_dir = msg.addButton("Save Individual Files to Folder", QMessageBox.ActionRole)
        msg.addButton("Cancel", QMessageBox.RejectRole)
        msg.exec()
        clicked = msg.clickedButton()
        if clicked == b_zip:
            out_zip, _ = QFileDialog.getSaveFileName(self, "Save Documents ZIP", "documents.zip", "ZIP Archives (*.zip)")
            if not out_zip:
                return
            self.sync_status_lbl.setText(f"⏳ Creating ZIP of {len(docs)} docs...")
            ring_gen = self._begin_transfer_ring(f"Downloading ZIP ({len(docs)} files)")

            def _work_zip() -> None:
                srv_uids = [str(d["doc_uid"]) for d in docs if not str(d.get("doc_uid", "")).startswith("LOCAL-")]
                local_docs = [d for d in docs if str(d.get("doc_uid", "")).startswith("LOCAL-")]
                zip_bytes = b""
                if srv_uids:
                    hdrs = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json", **self._folder_tokens_header()}

                    def _on_zip_dn(got: int, tot: int) -> None:
                        pct = int(round(got * 100.0 / max(1, tot))) if tot > 0 else min(95, int(got / 4096))
                        self.transfer_ring.post_progress(pct, f"ZIP {pct}%")

                    status, raw = self._http.request_raw(
                        "POST",
                        "/api/documents/download-zip",
                        body=json.dumps({"doc_uids": srv_uids}).encode("utf-8"),
                        headers=hdrs,
                        timeout=90.0,
                        download_progress=_on_zip_dn,
                    )
                    if status < 200 or status >= 300:
                        err_msg = f"HTTP {status}"
                        try:
                            err_obj = json.loads(raw.decode("utf-8", errors="ignore"))
                            if err_obj.get("error"):
                                err_msg = str(err_obj["error"])
                        except Exception:
                            pass
                        raise RuntimeError(err_msg)
                    zip_bytes = raw
                if local_docs:
                    buf = io.BytesIO(zip_bytes)
                    mode = "a" if zip_bytes else "w"
                    with zipfile.ZipFile(buf, mode, compression=zipfile.ZIP_DEFLATED) as zf:
                        used = {n.lower() for n in zf.namelist()}
                        for d in local_docs:
                            raw_local = self._cached_bytes_or_none(f"/api/documents/{d['doc_uid']}/download")
                            if raw_local is not None:
                                sname = _sanitize_download_name(str(d.get("original_name") or ""), str(d["doc_uid"]), str(d.get("ext") or ""), used)
                                zf.writestr(sname, raw_local)
                    zip_bytes = buf.getvalue()
                Path(out_zip).write_bytes(zip_bytes)

            run_bg(
                self,
                _work_zip,
                lambda _r: (self._finish_transfer_ring(ring_gen, ok=True), self._update_sync_badge(online=True), show_frosted_toast(self, f"Saved ZIP ({len(docs)} docs)", "ok")),
                lambda e: (self._finish_transfer_ring(ring_gen, ok=False), self._update_sync_badge(online=True), QMessageBox.warning(self, "Download ZIP Failed", e)),
            )
            return

        if clicked != b_dir:
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Select Folder to Save Selected Documents")
        if not out_dir:
            return
        self.sync_status_lbl.setText(f"⏳ Downloading {len(docs)} files...")
        ring_gen_dir = self._begin_transfer_ring(f"Downloading {len(docs)} files")

        def _work_dir() -> int:
            used: set[str] = set()
            saved = 0
            tot_docs = max(1, len(docs))
            for idx_d, d in enumerate(docs, start=1):
                uid = str(d.get("doc_uid") or "")
                if uid.startswith("LOCAL-"):
                    raw = self._cached_bytes_or_none(f"/api/documents/{uid}/download")
                    if raw is None:
                        continue
                else:
                    def _on_item_dn(got: int, tot: int, ix: int = idx_d) -> None:
                        frac = (got / max(1, tot)) if tot > 0 else 0.5
                        overall = int(((ix - 1) + frac) * 100.0 / tot_docs)
                        self.transfer_ring.post_progress(overall, f"Download {overall}%")

                    raw = self._api_bytes(f"/api/documents/{uid}/download", download_progress=_on_item_dn)
                safe_name = _sanitize_download_name(str(d.get("original_name") or d.get("title") or ""), uid, str(d.get("ext") or ""), used)
                Path(out_dir, safe_name).write_bytes(raw)
                saved += 1
                self.transfer_ring.post_progress(int(saved * 100 / tot_docs), f"Saved {saved}/{tot_docs}")
            return saved

        run_bg(
            self,
            _work_dir,
            lambda n: (self._finish_transfer_ring(ring_gen_dir, ok=True), self._update_sync_badge(online=True), show_frosted_toast(self, f"Saved {n} files", "ok")),
            lambda msg: (self._finish_transfer_ring(ring_gen_dir, ok=False), self._update_sync_badge(online=True), QMessageBox.warning(self, "Download Failed", msg)),
        )

    def download_selected(self) -> None:
        picked = [d for d in self.docs if str(d.get("doc_uid") or "") in self.doc_gallery.selected_uids]
        if len(picked) > 1:
            self._download_multiple_docs(picked)
            return
        doc = picked[0] if len(picked) == 1 else self._selected_doc()
        if not doc:
            return
        default_name = _sanitize_download_name(
            str(doc.get("original_name") or doc.get("title") or "document"),
            str(doc.get("doc_uid") or "document"),
            str(doc.get("ext") or ""),
            set(),
        )
        save_path, _ = QFileDialog.getSaveFileName(self, "Save Document", default_name)
        if not save_path:
            return
        path = f"/api/documents/{doc['doc_uid']}/download"
        cached = self._cached_bytes_or_none(path)
        if cached is not None:
            Path(save_path).write_bytes(cached)
            QMessageBox.information(self, "Downloaded", f"Saved to {save_path}")
            return
        if str(doc.get("doc_uid") or "").startswith("LOCAL-"):
            QMessageBox.warning(self, "Unavailable Offline", "Pending local file bytes not found in cache.")
            return
        self.sync_status_lbl.setText(f"⏳ Downloading {doc.get('title', '')}...")
        ring_gen = self._begin_transfer_ring(f"Downloading {doc.get('title', '')}")

        def _work() -> None:
            def _on_dn(got: int, tot: int) -> None:
                pct = int(round(got * 100.0 / max(1, tot))) if tot > 0 else min(95, int(got / 2048))
                self.transfer_ring.post_progress(pct, f"Download {pct}%")

            raw = self._api_bytes(path, allow_cache=False, download_progress=_on_dn)
            Path(save_path).write_bytes(raw)

        def _ok(_res: None) -> None:
            self._finish_transfer_ring(ring_gen, ok=True)
            self._update_sync_badge(online=True)
            QMessageBox.information(self, "Downloaded", f"Saved to {save_path}")

        def _err(msg: str) -> None:
            self._finish_transfer_ring(ring_gen, ok=False)
            self.sync_status_lbl.setText("Download error")
            QMessageBox.critical(self, "Download Failed", msg)

        run_bg(self, _work, _ok, _err)

    def delete_selected(self) -> None:
        doc = self._selected_doc()
        if not doc:
            return
        if str(doc.get("doc_uid", "")).startswith("LOCAL-"):
            QMessageBox.information(self, "Pending Sync", "This document is waiting in the encrypted upload queue.")
            return
        if QMessageBox.question(self, "Delete", f"Delete '{doc.get('title', '')}'?") != QMessageBox.Yes:
            return
        self.sync_status_lbl.setText("⏳ Deleting...")

        def _after_del(res: dict) -> None:
            if res.get("queued_offline"):
                self.docs = [d for d in self.docs if d.get("doc_uid") != doc["doc_uid"]]
                self._save_cached_state()
                self._render_docs()
                self._update_sync_badge(online=False)
                show_frosted_toast(self, "Delete queued offline", "info")
            else:
                self.refresh_all(silent=True)

        run_bg(
            self,
            lambda: self._api_mutate("DELETE", f"/api/documents/{doc['doc_uid']}", op_tag="doc_del"),
            _after_del,
            lambda msg: QMessageBox.critical(self, "Delete Failed", msg),
        )

    def open_ledger_dialog(self) -> None:
        if self._ledger_data or self._sync_queue.pending_count() > 0:
            self._show_ledger_dialog(self._ledger_data or {})
            return
        run_bg(
            self,
            lambda: self._api_json("GET", "/api/me/ledger").get("ledger", {}),
            lambda lg: (self._apply_ledger(lg), self._save_cached_state(), self._show_ledger_dialog(lg)),
            lambda _msg: self._show_ledger_dialog(self._ledger_data or {}),
        )

    def _show_ledger_dialog(self, lg: dict) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Billing, Notes & To-Do — {self.customer.get('full_name', '')}")
        dlg.resize(780, 580)
        lay = QVBoxLayout(dlg)
        t = theme_tokens(self._theme_mode)
        kpi = QLabel(
            f"<b>Billed:</b> ₹{lg.get('total_billed', 0)} &nbsp;|&nbsp; "
            f"<b>Discount:</b> ₹{lg.get('total_discount', 0)} &nbsp;|&nbsp; "
            f"<b style='color:#10B981'>Paid:</b> ₹{lg.get('total_paid', 0)} &nbsp;|&nbsp; "
            f"<b style='color:{t['danger_fg']}'>Due:</b> ₹{lg.get('total_due', 0)}"
        )
        kpi.setProperty("glass", True)
        kpi.setStyleSheet(f"padding:10px;background:{t['tile']};border:1px solid {t['border']};border-radius:10px;font-size:13px;")
        lay.addWidget(kpi)

        tabs = QTabWidget()

        # Tab 1: Tasks & Payment History
        bill_w = QWidget()
        bl = QVBoxLayout(bill_w)
        bl.addWidget(QLabel("<b>Assigned Tasks</b>"))
        tlist = QListWidget()
        for t in lg.get("tasks", []):
            tlist.addItem(f"[{str(t.get('status', 'pending')).upper()}]  {t.get('title', '')}  —  Due: {t.get('due_date', '—') or '—'}  |  ₹{t.get('total_payable') or t.get('amount') or 0}")
        bl.addWidget(tlist, 1)
        bl.addWidget(QLabel("<b>Payment History</b>"))
        plist = QListWidget()
        for p in lg.get("payments", []):
            plist.addItem(f"₹{p.get('amount', 0)}  •  {p.get('note', 'Payment') or 'Payment'}  —  {p.get('paid_date', '') or str(p.get('created_at', ''))[:10]}")
        bl.addWidget(plist, 1)
        tabs.addTab(bill_w, "Billing & Tasks")

        # Tab 2 & 3: Encrypted Personal To-Do & Secure Notes
        ws_w = QWidget()
        wl = QVBoxLayout(ws_w)
        ws_list = QListWidget()
        wl.addWidget(ws_list, 1)

        def _render_ws() -> None:
            ws_list.clear()
            for item in self.workspace_items:
                kind = str(item.get("kind", "note")).upper()
                done_lbl = "✓ " if item.get("is_done") else ""
                due_lbl = f" (Due {item['due_date']})" if item.get("due_date") else ""
                body_lbl = f" — {item['body']}" if item.get("body") else ""
                li = QListWidgetItem(f"[{kind}] {done_lbl}{item.get('title', '')}{due_lbl}{body_lbl}")
                li.setData(Qt.UserRole, item)
                ws_list.addItem(li)

        ws_btns = QHBoxLayout()
        b_add_todo = QPushButton("+ Add To-Do")
        b_add_todo.setProperty("accent", "cyan")
        b_add_note = QPushButton("+ Add Encrypted Note")
        b_add_note.setProperty("accent", "primary")
        b_toggle = QPushButton("Toggle Done")
        b_toggle.setProperty("accent", "emerald")
        b_del_ws = QPushButton("Delete")
        b_del_ws.setProperty("accent", "danger")
        for b in (b_add_todo, b_add_note, b_toggle, b_del_ws):
            ws_btns.addWidget(b)
        wl.addLayout(ws_btns)
        tabs.addTab(ws_w, "Notes & To-Do")

        def _add_ws(kind: str) -> None:
            title, ok = QInputDialog.getText(dlg, "New To-Do" if kind == "todo" else "New Encrypted Note", "Title:")
            if not ok or not title.strip():
                return
            body, _ = QInputDialog.getText(dlg, "Details", "Details / Note content (optional):")
            due = ""
            if kind == "todo":
                due, _ = QInputDialog.getText(dlg, "Due Date", "Due Date YYYY-MM-DD (optional):")
            uid = f"WS-{secrets.token_hex(5).upper()}"
            payload = {
                "item_uid": uid,
                "kind": kind,
                "title": title.strip(),
                "body": body.strip(),
                "is_done": False,
                "due_date": due.strip(),
            }

            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    self.workspace_items.insert(0, payload)
                    self._save_cached_state()
                    _render_ws()
                    self._update_sync_badge(online=False)
                    show_frosted_toast(self, "Saved encrypted offline — auto-syncs online", "info")
                    return
                self.workspace_items = list(res.get("items") or [])
                self._save_cached_state()
                _render_ws()

            run_bg(self, lambda: self._api_mutate("POST", "/api/me/workspace-items", payload, op_tag="workspace"), _ok, lambda m: QMessageBox.warning(dlg, "Error", m))

        def _toggle_ws() -> None:
            it = ws_list.currentItem()
            item = it.data(Qt.UserRole) if it else None
            if not isinstance(item, dict):
                return
            new_done = not bool(item.get("is_done"))
            payload = {
                "item_uid": item["item_uid"],
                "kind": item.get("kind", "todo"),
                "title": item.get("title", ""),
                "body": item.get("body", ""),
                "is_done": new_done,
                "due_date": item.get("due_date", ""),
            }

            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    item["is_done"] = new_done
                    self._save_cached_state()
                    _render_ws()
                    self._update_sync_badge(online=False)
                    return
                self.workspace_items = list(res.get("items") or [])
                self._save_cached_state()
                _render_ws()

            run_bg(self, lambda: self._api_mutate("POST", "/api/me/workspace-items", payload, op_tag="workspace"), _ok, lambda m: QMessageBox.warning(dlg, "Error", m))

        def _delete_ws() -> None:
            it = ws_list.currentItem()
            item = it.data(Qt.UserRole) if it else None
            if not isinstance(item, dict):
                return

            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    self.workspace_items = [w for w in self.workspace_items if w.get("item_uid") != item["item_uid"]]
                    self._save_cached_state()
                    _render_ws()
                    self._update_sync_badge(online=False)
                    return
                self.workspace_items = list(res.get("items") or [])
                self._save_cached_state()
                _render_ws()

            run_bg(self, lambda: self._api_mutate("DELETE", f"/api/me/workspace-items/{item['item_uid']}", op_tag="workspace"), _ok, lambda m: QMessageBox.warning(dlg, "Error", m))

        b_add_todo.clicked.connect(lambda: _add_ws("todo"))
        b_add_note.clicked.connect(lambda: _add_ws("note"))
        b_toggle.clicked.connect(_toggle_ws)
        b_del_ws.clicked.connect(_delete_ws)

        _render_ws()
        run_bg(self, lambda: self._api_json("GET", "/api/me/workspace-items"),
               lambda res: (setattr(self, "workspace_items", list(res.get("items") or [])), _render_ws()),
               lambda _m: None)

        lay.addWidget(tabs, 1)
        dlg.exec()

    def open_security_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Security, Change Password & Activity Logs")
        dlg.resize(560, 520)
        lay = QVBoxLayout(dlg)

        t = theme_tokens(self._theme_mode)
        info = QLabel("<b>AES-256-GCM (256-bit)</b> encrypted vault • Changing password automatically revokes all older sessions.")
        info.setWordWrap(True)
        info.setStyleSheet(
            f"padding:10px;background:{t['tile']};border:1px solid #10B981;border-radius:10px;color:#10B981;"
        )
        lay.addWidget(info)

        form = QFormLayout()
        cur = QLineEdit(); cur.setEchoMode(QLineEdit.Password)
        nw = QLineEdit(); nw.setEchoMode(QLineEdit.Password); nw.setPlaceholderText("Min 8 chars (letters + numbers)")
        lbl_str = QLabel("Strength: —")
        lbl_str.setStyleSheet(f"color:{t['muted']};font-size:11px;")

        def _check_pw(s: str) -> None:
            sc = sum([len(s) >= 8, len(s) >= 12, any(c.islower() for c in s) and any(c.isupper() for c in s), any(c.isdigit() for c in s), any(not c.isalnum() for c in s)])
            words = ["Very Weak", "Weak", "Fair", "Strong", "Very Strong", "Maximum"]
            lbl_str.setText(f"Strength: {words[sc] if s else '—'}")

        nw.textChanged.connect(_check_pw)
        form.addRow("Current Password:", cur)
        form.addRow("New Password:", nw)
        form.addRow("", lbl_str)
        btn = QPushButton("Update Password")
        btn.setProperty("accent", "cyan")
        form.addRow("", btn)
        lay.addLayout(form)

        lay.addWidget(QLabel("<b>Recent Security Activity</b>"))
        act_list = QListWidget()
        for a in self.recent_activity:
            act_list.addItem(f"{a.get('created_at', '')[:16]}  •  {a.get('action', '')}  —  {a.get('detail', '')}")
        lay.addWidget(act_list, 1)

        def _upd() -> None:
            payload = {"current_password": cur.text(), "new_password": nw.text()}
            btn.setEnabled(False)
            btn.setText("Updating...")

            def _ok(res: dict) -> None:
                if res.get("token"):
                    self.token = str(res["token"])
                QMessageBox.information(dlg, "Updated", str(res.get("message", "Password updated!")))
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                btn.setText("Update Password")
                QMessageBox.warning(dlg, "Error", msg)

            run_bg(self, lambda: self._api_json("POST", "/api/me/password", payload), _ok, _err)

        btn.clicked.connect(_upd)
        dlg.exec()

    def closeEvent(self, event) -> None:
        self._relock_scopes_sync(clear_all=True)
        if hasattr(self, "_sync_timer"):
            self._sync_timer.stop()
        for th in list(getattr(self, "_bg_workers", [])):
            if th.isRunning():
                th.wait(5000)
        super().closeEvent(event)

    # Keep backwards-compatible alias
    open_change_password = open_security_dialog
