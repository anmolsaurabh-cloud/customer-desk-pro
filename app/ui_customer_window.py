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
import json
import secrets
from pathlib import Path

try:
    from local_sync_queue import create_scoped_sync_queue
    from net_client import DesktopDiskCache, KeepAliveHttpClient, run_bg
    from ui_3d_card import CR80CardWidget
    from ui_cloud_settings import CloudAndUpdaterDialog
    from ui_doc_views import VaultDocGallery
    from ui_icons import svg_icon
    from ui_theme import (
        FROST_THEMES,
        FlowLayout,
        GlowCard,
        STUDIO_QSS,
        apply_app_theme,
        paint_aurora_backdrop,
        show_frosted_toast,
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
        FROST_THEMES,
        FlowLayout,
        GlowCard,
        STUDIO_QSS,
        apply_app_theme,
        paint_aurora_backdrop,
        show_frosted_toast,
        try_apply_win_acrylic,
    )

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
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
        self.selected_sub_cat = "ALL"
        self._preview_cache: dict[str, bytes] = {}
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
        self._theme_mode = apply_app_theme("frost-obsidian")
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
        hdr_col.addLayout(hdr_top)

        hdr = FlowLayout(margin=0, h_spacing=6, v_spacing=6)

        btn_edit_prof = QPushButton("Profile")
        btn_edit_prof.setIcon(svg_icon("edit", "#FFFFFF", 15))
        btn_edit_prof.setProperty("accent", "primary")
        btn_edit_prof.clicked.connect(self.open_edit_profile)

        btn_sec = QPushButton("Security")
        btn_sec.setIcon(svg_icon("shield", "#38BDF8", 15))
        btn_sec.clicked.connect(self.open_security_dialog)

        self.btn_theme = QPushButton("Theme")
        self.btn_theme.setIcon(svg_icon("palette", "#38BDF8", 15))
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

        btn_ledger = QPushButton("Tasks & Billing")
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
        self.search_edit.setPlaceholderText("Search documents...")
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
            vb.setIcon(svg_icon(vicon, "#38BDF8", 15))
            vb.setToolTip(vtip)
            vb.setFixedWidth(36)
            vb.clicked.connect(lambda _c=False, m=vmode: self._switch_view_mode(m))
            self._view_btns[vmode] = vb

        btn_add_cat = QPushButton("+ Category")
        btn_add_cat.setIcon(svg_icon("plus", "#FFFFFF", 14))
        btn_add_cat.setProperty("accent", "emerald")
        btn_add_cat.clicked.connect(self.add_category_dialog)

        btn_del_cat = QPushButton("Del Category")
        btn_del_cat.setIcon(svg_icon("trash", "#FB7185", 14))
        btn_del_cat.setProperty("accent", "danger")
        btn_del_cat.clicked.connect(self.delete_selected_category)

        for vb in self._view_btns.values():
            bar.addWidget(vb)
        bar.addWidget(btn_add_cat)
        bar.addWidget(btn_del_cat)
        right.addLayout(bar)

        # Sub-category filter bar (Wraps automatically on resize)
        self.subcat_bar = QFrame()
        self.subcat_bar.setProperty("glass", True)
        self.subcat_lay = FlowLayout(self.subcat_bar, margin=8, h_spacing=6, v_spacing=6)
        self.subcat_bar.setVisible(False)
        right.addWidget(self.subcat_bar)

        self.vault_split = QSplitter(Qt.Horizontal)
        self.doc_gallery = VaultDocGallery(self._on_gallery_menu_action)
        self.doc_gallery.docSelected.connect(self._update_inline_preview)
        self.doc_gallery.docActivated.connect(lambda d: (setattr(self, "_active_doc", d), self.view_selected()))
        self.doc_gallery.batchAction.connect(self._on_batch_action)
        self.vault_split.addWidget(self.doc_gallery)

        self.inline_preview = QLabel("Select a document to preview\n(Double-click to zoom)")
        self.inline_preview.setProperty("glass", True)
        self.inline_preview.setAlignment(Qt.AlignCenter)
        self.inline_preview.setMinimumSize(160, 140)
        self.inline_preview.setStyleSheet("color:#94a3b8;padding:10px;border-radius:14px;")
        self.vault_split.addWidget(self.inline_preview)
        self.vault_split.setStretchFactor(0, 3)
        self.vault_split.setStretchFactor(1, 2)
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
            b.setIcon(svg_icon(icon_name, "#FFFFFF" if accent and accent != "danger" else "#94A3B8", 15))
            if accent:
                b.setProperty("accent", accent)
            b.clicked.connect(fn)
            acts.addWidget(b)
        right.addLayout(acts)

        self.main_split.addWidget(right_w)
        self.main_split.setStretchFactor(0, 1)
        self.main_split.setStretchFactor(1, 2)
        outer.addWidget(self.main_split, 1)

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
            out_dir = QFileDialog.getExistingDirectory(self, "Select Folder to Save Selected Documents")
            if not out_dir:
                return
            def _work_dl():
                for d in docs:
                    raw = self._api_bytes(f"/api/documents/{d['doc_uid']}/download")
                    fname = str(d.get("original_name") or f"{d['doc_uid']}{d.get('ext', '')}")
                    Path(out_dir, fname).write_bytes(raw)
            run_bg(self, _work_dl, lambda _r: show_frosted_toast(self, f"Saved {len(docs)} files", "ok"),
                   lambda msg: QMessageBox.warning(self, "Error", msg))

    def _toggle_theme(self) -> None:
        keys = list(FROST_THEMES.keys())
        idx = (keys.index(self._theme_mode) + 1) % len(keys) if self._theme_mode in keys else 0
        self._theme_mode = apply_app_theme(keys[idx])
        self.btn_theme.setText(FROST_THEMES[self._theme_mode]["label"])
        self.update()
        show_frosted_toast(self, f"Theme: {FROST_THEMES[self._theme_mode]['label']}", "info")

    def _handle_sign_out(self) -> None:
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
        lines = []
        for label, key in (
            ("User ID", "user_id"),
            ("Full Name", "full_name"),
            ("Mobile", "phone"),
            ("Date of Birth", "dob"),
            ("Email", "email"),
            ("Address", "address"),
            ("Blood Group", "blood_group"),
        ):
            val = str(c.get(key) or "").strip()
            if val:
                lines.append(f"<b>{label}:</b> {esc(val)}")
        for cf in c.get("custom_fields") or []:
            if isinstance(cf, dict) and str(cf.get("key") or "").strip() and str(cf.get("value") or "").strip():
                lines.append(f"<b>{esc(str(cf['key']))}:</b> {esc(str(cf['value']))}")
        return "<br>".join(lines) if lines else "<span style='color:#94A3B8'>No details added yet.</span>"

    def _sub_cats_for(self, cat_name: str) -> list[str]:
        for k, vals in (self.sub_categories or {}).items():
            if k.lower() == (cat_name or "").lower():
                return list(vals)
        return []

    def _sync_category_combo(self) -> None:
        cur = self.cat_combo.currentText() or "ALL"
        self.cat_combo.blockSignals(True)
        self.cat_combo.clear()
        self.cat_combo.addItem("ALL")
        for c in self.categories:
            self.cat_combo.addItem(c)
        idx = self.cat_combo.findText(cur)
        self.cat_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.cat_combo.blockSignals(False)
        self._rebuild_subcat_bar()

    def _on_category_filter_changed(self, _txt: str) -> None:
        self.selected_sub_cat = "ALL"
        self._rebuild_subcat_bar()
        self._render_docs()

    def _rebuild_subcat_bar(self) -> None:
        while self.subcat_lay.count():
            item = self.subcat_lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        cat = self.cat_combo.currentText()
        if not cat or cat == "ALL":
            self.subcat_bar.setVisible(False)
            return
        subs = self._sub_cats_for(cat)
        self.subcat_bar.setVisible(True)
        lbl = QLabel(f"<b>{html.escape(cat)}:</b>")
        lbl.setStyleSheet("border:none;background:transparent;color:#7DD3FC;font-size:12px;")
        self.subcat_lay.addWidget(lbl)
        for s in ["ALL", *subs]:
            btn = QPushButton("All" if s == "ALL" else s)
            if self.selected_sub_cat == s:
                btn.setProperty("accent", "cyan")
            btn.clicked.connect(lambda _c=False, sub=s: self._select_sub_cat(sub))
            self.subcat_lay.addWidget(btn)

        b_add_sub = QPushButton("+ Sub-Cat")
        b_add_sub.setIcon(svg_icon("plus", "#34D399", 13))
        b_add_sub.clicked.connect(lambda _c=False, c=cat: self.add_subcategory_dialog(c))
        self.subcat_lay.addWidget(b_add_sub)
        if subs:
            b_del_sub = QPushButton("Del Sub-Cat")
            b_del_sub.setIcon(svg_icon("trash", "#FB7185", 13))
            b_del_sub.setProperty("accent", "danger")
            b_del_sub.clicked.connect(lambda _c=False, c=cat: self.delete_subcategory_dialog(c))
            self.subcat_lay.addWidget(b_del_sub)

    def add_subcategory_dialog(self, cat: str) -> None:
        raw, ok = QInputDialog.getText(self, "Add Sub-Category", f"Sub-categories for '{cat}' (comma-separated):")
        if not ok or not raw.strip():
            return
        names = [x.strip() for x in raw.split(",") if x.strip()]
        if not names:
            return
        def _ok(res: dict) -> None:
            if res.get("queued_offline"):
                cur_subs = list(self.sub_categories.get(cat) or [])
                for nm in names:
                    if nm not in cur_subs:
                        cur_subs.append(nm)
                self.sub_categories[cat] = cur_subs
                self._save_cached_state()
                self._rebuild_subcat_bar()
                self._update_sync_badge(online=False)
                show_frosted_toast(self, "Sub-category encrypted & queued offline", "info")
                return
            if isinstance(res.get("sub_categories"), dict):
                self.sub_categories = dict(res["sub_categories"])
            self._save_cached_state()
            self._rebuild_subcat_bar()
            show_frosted_toast(self, "Sub-category added", "ok")
        run_bg(self, lambda: self._api_mutate("POST", "/api/me/subcategories", {"category": cat, "names": names}, op_tag="subcat"),
               _ok, lambda msg: QMessageBox.warning(self, "Error", msg))

    def delete_subcategory_dialog(self, cat: str) -> None:
        subs = self._sub_cats_for(cat)
        if not subs:
            return
        sub, ok = QInputDialog.getItem(self, "Delete Sub-Category", f"Select sub-category to remove from '{cat}':", subs, 0, False)
        if not ok or not sub:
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
            if self.selected_sub_cat == sub:
                self.selected_sub_cat = "ALL"
            self._rebuild_subcat_bar()
            self.refresh_all(silent=True)
            show_frosted_toast(self, "Sub-category deleted", "ok")
        run_bg(self, lambda: self._api_mutate("POST", "/api/me/subcategories/delete", {"category": cat, "name": sub}, op_tag="subcat"),
               _ok, lambda msg: QMessageBox.warning(self, "Error", msg))

    def _select_sub_cat(self, sub: str) -> None:
        self.selected_sub_cat = sub
        self._rebuild_subcat_bar()
        self._render_docs()

    def _api_json(self, method: str, path: str, body: dict | None = None, timeout: float = 45.0) -> dict:
        return self._http.request_json(method, path, body=body, token=self.token, timeout=timeout)

    def _api_mutate(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        op_tag: str = "sync",
        timeout: float = 45.0,
    ) -> dict:
        return self._sync_queue.send_or_enqueue(
            method,
            path,
            body,
            token=self.token,
            op_tag=op_tag,
            timeout=timeout,
        )

    def _bytes_cache_key(self, path: str) -> str:
        uid = str(self.customer.get("user_id") or "CUST").upper()
        return f"cust_{uid}_{path}"

    def _cached_bytes_or_none(self, path: str) -> bytes | None:
        hit = self._preview_cache.get(path)
        if hit:
            return hit
        disk = self._cache.get_bytes(self._bytes_cache_key(path))
        if disk:
            self._preview_cache[path] = disk
            return disk
        return None

    def _api_bytes(self, path: str, *, allow_cache: bool = True) -> bytes:
        if allow_cache:
            cached = self._cached_bytes_or_none(path)
            if cached is not None:
                return cached
        status, raw = self._http.request_raw("GET", path, headers={"Authorization": f"Bearer {self.token}"}, timeout=25.0)
        if status < 200 or status >= 300:
            err_msg = f"HTTP {status}"
            try:
                err_obj = json.loads(raw.decode("utf-8", errors="ignore"))
                if err_obj.get("error"):
                    err_msg = str(err_obj["error"])
            except Exception:
                pass
            raise RuntimeError(err_msg)
        if "/preview-image" in path or "/download" in path:
            self._preview_cache[path] = raw
            self._cache.put_bytes(self._bytes_cache_key(path), raw)
        return raw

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
                self.hdr_title.setText(
                    f"<b style='font-size:15px;color:#F8FAFC'>{html.escape(str(self.customer.get('full_name', '')))}</b>"
                    f" &nbsp; <span style='color:#7DD3FC;font-family:monospace'>[{html.escape(str(self.customer.get('user_id', '')))}]</span>"
                )
            if isinstance(boot.get("categories"), list) and boot["categories"]:
                self.categories = list(boot["categories"])
            if isinstance(boot.get("sub_categories"), dict):
                self.sub_categories = dict(boot["sub_categories"])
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
        cat = self.cat_combo.currentText() or "ALL"
        sub_cat = self.selected_sub_cat or "ALL"
        sort_by = self.sort_combo.currentText()
        items = [
            d for d in self.docs
            if (cat == "ALL" or str(d.get("category", "General")).lower() == cat.lower())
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
        name, ok = QInputDialog.getText(self, "Add Category", "New category name (e.g. Property, Medical, Tax):")
        if not ok or not name.strip():
            return
        self.sync_status_lbl.setText("⏳ Adding category...")

        def _ok(res: dict) -> None:
            clean_cat = name.strip()
            if res.get("queued_offline"):
                if clean_cat not in self.categories:
                    self.categories.append(clean_cat)
                self._save_cached_state()
                self._sync_category_combo()
                self._render_docs()
                self._update_sync_badge(online=False)
                show_frosted_toast(self, f"Category '{clean_cat}' encrypted & queued offline", "info")
                return
            self.categories = list(res.get("categories", self.categories))
            if isinstance(res.get("sub_categories"), dict):
                self.sub_categories = dict(res["sub_categories"])
            self._save_cached_state()
            self._sync_category_combo()
            self._render_docs()
            self._update_sync_badge(online=True)

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Category error")
            QMessageBox.warning(self, "Error", msg)

        run_bg(self, lambda: self._api_mutate("POST", "/api/me/categories", {"name": name.strip()}, op_tag="category"), _ok, _err)

    def delete_selected_category(self) -> None:
        choices = [c for c in self.categories if c.lower() != "general"]
        if not choices:
            QMessageBox.information(self, "No Deletable Category", "Only custom categories can be deleted ('General' is constant).")
            return
        pre = self.cat_combo.currentText()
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
                if self.cat_combo.currentText() == cat_name:
                    self.cat_combo.setCurrentText("ALL")
                self._save_cached_state()
                self._sync_category_combo()
                self._render_docs()
                self._update_sync_badge(online=False)
                show_frosted_toast(self, f"Category delete queued offline", "info")
                return
            self.categories = list(res.get("categories", self.categories))
            if isinstance(res.get("sub_categories"), dict):
                self.sub_categories = dict(res["sub_categories"])
            if self.cat_combo.currentText() == cat_name:
                self.cat_combo.setCurrentText("ALL")
            self.refresh_all(silent=True)

        def _err(msg: str) -> None:
            QMessageBox.warning(self, "Delete Category Error", msg)

        run_bg(self, lambda: self._api_mutate("POST", "/api/me/categories/delete", {"name": cat_name}, op_tag="category"), _ok, _err)

    # ── Profile Edit & Custom Fields ────────────────────────────────────────

    def open_edit_profile(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Edit Profile & Custom Fields")
        dlg.setMinimumWidth(520)
        lay = QVBoxLayout(dlg)
        form = QFormLayout()

        ed_uid = QLineEdit(str(self.customer.get("user_id", "")))
        ed_uid.setReadOnly(True)

        ed_name = QLineEdit(str(self.customer.get("full_name", "")))
        ed_phone = QLineEdit(str(self.customer.get("phone", "")))
        ed_dob = QLineEdit(str(self.customer.get("dob", "")))
        ed_dob.setPlaceholderText("YYYY-MM-DD")
        ed_addr = QLineEdit(str(self.customer.get("address", "")))
        ed_email = QLineEdit(str(self.customer.get("email", "")))
        ed_blood = QLineEdit(str(self.customer.get("blood_group", "")))

        form.addRow("User ID:", ed_uid)
        form.addRow("Full Name *:", ed_name)
        form.addRow("Mobile Number:", ed_phone)
        form.addRow("Date of Birth:", ed_dob)
        form.addRow("Address:", ed_addr)
        form.addRow("Email:", ed_email)
        form.addRow("Blood Group:", ed_blood)
        lay.addLayout(form)

        cf_hdr = QHBoxLayout()
        cf_hdr.addWidget(QLabel("<b>Custom Profile Fields</b>"))
        cf_hdr.addStretch()
        btn_add_cf = QPushButton("+ Add Field")
        btn_add_cf.setProperty("accent", "emerald")
        cf_hdr.addWidget(btn_add_cf)
        lay.addLayout(cf_hdr)

        cf_container = QVBoxLayout()
        cf_rows: list[tuple[QWidget, QLineEdit, QLineEdit]] = []

        def _add_cf_row(k: str = "", v: str = "") -> None:
            row_w = QWidget()
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(0, 0, 0, 0)
            ek = QLineEdit(k); ek.setPlaceholderText("Field Name (e.g. Father Name)")
            ev = QLineEdit(v); ev.setPlaceholderText("Value")
            bdel = QPushButton("Delete")
            bdel.setProperty("accent", "danger")

            def _remove() -> None:
                cf_rows[:] = [x for x in cf_rows if x[0] is not row_w]
                row_w.setParent(None)
                row_w.deleteLater()

            bdel.clicked.connect(_remove)
            rl.addWidget(ek, 1)
            rl.addWidget(ev, 2)
            rl.addWidget(bdel)
            cf_container.addWidget(row_w)
            cf_rows.append((row_w, ek, ev))

        for item in self.customer.get("custom_fields") or []:
            if isinstance(item, dict) and item.get("key"):
                _add_cf_row(str(item["key"]), str(item.get("value", "")))

        btn_add_cf.clicked.connect(lambda: _add_cf_row())
        lay.addLayout(cf_container)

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
                "full_name": ed_name.text().strip(),
                "phone": ed_phone.text().strip(),
                "dob": ed_dob.text().strip(),
                "address": ed_addr.text().strip(),
                "email": ed_email.text().strip(),
                "blood_group": ed_blood.text().strip(),
                "custom_fields": custom_fields,
            }
            save_btn.setEnabled(False)
            save_btn.setText("Saving & Encrypting...")

            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    self.customer.update({k: v for k, v in payload.items() if v != "" or k in ("custom_fields", "email", "blood_group")})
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
                QMessageBox.information(dlg, "Saved", "Profile details updated & encrypted!")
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
            "About Customer Desk Pro — v4.1.0",
            "Customer Desk Pro (v4.1.0)\n\n"
            "• End-to-End AES-256-GCM (CDP2) Encrypted Document Vault & Disk Cache\n"
            "• Frosted Glass UI with 4 Themes (Frost Obsidian, Crystal Mist, Aurora Velvet, Emerald Glass)\n"
            "• Interactive 3D Glass ID Card with Scannable QR Code\n"
            "• Document Studio with 4-Corner Perspective Align, Crop & Flexible Save\n"
            "• Encrypted Personal Notes & To-Do Checklist synced across devices",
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

    def upload_doc(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Document to Upload", "", "Documents (*.pdf *.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.txt)"
        )
        if not path:
            return
        fp = Path(path)
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Upload Document — {fp.name}")
        dlg.setMinimumWidth(420)
        form = QFormLayout(dlg)
        ed_title = QLineEdit(fp.stem)
        ed_cat = QComboBox()
        ed_cat.addItems(self.categories or ["General"])
        cur_cat = self.cat_combo.currentText()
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

        ed_cat.currentTextChanged.connect(_sync_subs)
        _sync_subs(ed_cat.currentText())

        ed_issue = QLineEdit(); ed_issue.setPlaceholderText("YYYY-MM-DD (optional)")
        ed_exp = QLineEdit(); ed_exp.setPlaceholderText("YYYY-MM-DD (optional)")
        form.addRow("Title:", ed_title)
        form.addRow("Category:", ed_cat)
        form.addRow("Sub-Category:", ed_sub)
        form.addRow("Issue Date:", ed_issue)
        form.addRow("Expiry Date:", ed_exp)
        up_btn = QPushButton("Encrypt & Upload")
        up_btn.setProperty("accent", "cyan")
        form.addRow("", up_btn)

        def _go() -> None:
            raw_bytes = fp.read_bytes()
            if len(raw_bytes) > 25 * 1024 * 1024:
                QMessageBox.warning(dlg, "File Too Large", "Please select a document under 25 MB.")
                return
            up_btn.setEnabled(False)
            up_btn.setText("Encrypting & Uploading...")
            payload = {
                "filename": fp.name,
                "title": ed_title.text().strip() or fp.stem,
                "category": ed_cat.currentText() or "General",
                "sub_category": str(ed_sub.currentData() or ""),
                "issue_date": ed_issue.text().strip(),
                "expiry_date": ed_exp.text().strip(),
                "content_base64": base64.b64encode(raw_bytes).decode("ascii"),
            }

            def _ok(res: dict) -> None:
                if res.get("queued_offline"):
                    temp_uid = f"LOCAL-{secrets.token_hex(4).upper()}"
                    self._cache.put_bytes(self._bytes_cache_key(f"/api/documents/{temp_uid}/download"), raw_bytes)
                    self.docs.insert(
                        0,
                        {
                            "doc_uid": temp_uid,
                            "title": f"{payload['title']} [Pending Sync]",
                            "original_name": fp.name,
                            "category": payload["category"],
                            "sub_category": payload["sub_category"],
                            "issue_date": payload["issue_date"],
                            "expiry_date": payload["expiry_date"],
                            "ext": fp.suffix.lower(),
                            "size_bytes": len(raw_bytes),
                            "pending_sync": True,
                        },
                    )
                    self._save_cached_state()
                    self._render_docs()
                    self._update_sync_badge(online=False)
                    dlg.accept()
                    show_frosted_toast(self, "Document AES-256-GCM encrypted & queued offline", "info")
                    return
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                up_btn.setEnabled(True)
                up_btn.setText("Encrypt & Upload")
                QMessageBox.critical(dlg, "Upload Failed", msg)

            run_bg(self, lambda: self._api_mutate("POST", "/api/documents/upload", payload, op_tag="upload", timeout=90.0), _ok, _err)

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
            pm = QPixmap()
            pm.loadFromData(raw)
            dlg = QDialog(self)
            dlg.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
            dlg.setWindowTitle(f"Preview — {doc.get('title', '')}")
            dlg.resize(920, 720)
            lay = QVBoxLayout(dlg)

            zoom_state = {"scale": 1.0}
            lbl = QLabel()
            lbl.setAlignment(Qt.AlignCenter)

            scroll = QScrollArea()
            scroll.setWidget(lbl)
            scroll.setWidgetResizable(True)
            scroll.setStyleSheet("background:#0b1222; border:1px solid #1e2d4a; border-radius:10px;")

            def _apply_zoom() -> None:
                s = max(0.25, min(5.0, zoom_state["scale"]))
                zoom_state["scale"] = s
                tw = max(100, int(pm.width() * s))
                th = max(100, int(pm.height() * s))
                lbl.setPixmap(pm.scaled(tw, th, Qt.KeepAspectRatio, Qt.SmoothTransformation))

            bar = QHBoxLayout()
            btn_out = QPushButton("Zoom Out (-)")
            btn_fit = QPushButton("Reset 100%")
            btn_in = QPushButton("Zoom In (+)")
            btn_out.clicked.connect(lambda: (zoom_state.update(scale=zoom_state["scale"] * 0.8), _apply_zoom()))
            btn_fit.clicked.connect(lambda: (zoom_state.update(scale=1.0), _apply_zoom()))
            btn_in.clicked.connect(lambda: (zoom_state.update(scale=zoom_state["scale"] * 1.25), _apply_zoom()))
            bar.addWidget(btn_out)
            bar.addWidget(btn_fit)
            bar.addWidget(btn_in)
            bar.addStretch()
            lay.addLayout(bar)
            lay.addWidget(scroll, 1)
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
        dlg = QDialog(self)
        dlg.setWindowFlags(Qt.Window | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint)
        dlg.setWindowTitle(f"Document Studio — {doc.get('title', '')}")
        dlg.setMinimumSize(560, 420)
        dlg.resize(980, 640)
        studio_root = QVBoxLayout(dlg)
        studio_split = QSplitter(Qt.Horizontal)
        studio_root.addWidget(studio_split, 1)

        class _CropPreviewLabel(QLabel):
            def __init__(self, on_crop) -> None:
                super().__init__()
                from PySide6.QtWidgets import QRubberBand
                self._rb = QRubberBand(QRubberBand.Rectangle, self)
                self._rb.setStyleSheet(
                    "QRubberBand { border: 3px solid #38bdf8; background-color: rgba(56, 189, 248, 65); }"
                )
                self._origin = None
                self._on_crop = on_crop
                self.on_resized = None
                self.setCursor(Qt.CrossCursor)

            def resizeEvent(self, ev) -> None:
                super().resizeEvent(ev)
                if callable(self.on_resized):
                    self.on_resized()

            def mousePressEvent(self, ev) -> None:
                if ev.button() == Qt.LeftButton:
                    self._origin = ev.position().toPoint()
                    from PySide6.QtCore import QRect, QSize
                    self._rb.setGeometry(QRect(self._origin, QSize()))
                    self._rb.show()

            def mouseMoveEvent(self, ev) -> None:
                if self._origin is not None:
                    from PySide6.QtCore import QRect
                    self._rb.setGeometry(QRect(self._origin, ev.position().toPoint()).normalized())

            def mouseReleaseEvent(self, ev) -> None:
                if self._origin is not None:
                    rect = self._rb.geometry()
                    self._origin = None
                    pm = self.pixmap()
                    if pm and not pm.isNull():
                        pw, ph = pm.width(), pm.height()
                        ox = max(0, (self.width() - pw) // 2)
                        oy = max(0, (self.height() - ph) // 2)
                        rx1 = max(0, min(pw, rect.left() - ox))
                        ry1 = max(0, min(ph, rect.top() - oy))
                        rx2 = max(rx1 + 1, min(pw, rect.right() - ox))
                        ry2 = max(ry1 + 1, min(ph, rect.bottom() - oy))
                        if (rx2 - rx1) > 12 and (ry2 - ry1) > 12:
                            l = max(0, min(90, int(rx1 * 100 / pw)))
                            t = max(0, min(90, int(ry1 * 100 / ph)))
                            r = max(l + 5, min(100, int(rx2 * 100 / pw)))
                            b = max(t + 5, min(100, int(ry2 * 100 / ph)))
                            self._on_crop(l, t, r, b)
                    else:
                        self._rb.hide()

        pending_crop = {"box": None}
        preview_lbl = _CropPreviewLabel(lambda l, t, r, b: pending_crop.update(box=(l, t, r, b)))
        preview_lbl.setAlignment(Qt.AlignCenter)
        preview_lbl.setMinimumSize(220, 220)
        preview_lbl.setStyleSheet("background:#0b1222; border:1px solid #1e2d4a; border-radius:12px; padding:8px;")
        studio_split.addWidget(preview_lbl)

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
        sp_cl = QSpinBox(); sp_cl.setRange(0, 90); sp_cl.setValue(0)
        sp_ct = QSpinBox(); sp_ct.setRange(0, 90); sp_ct.setValue(0)
        sp_cr = QSpinBox(); sp_cr.setRange(10, 100); sp_cr.setValue(100)
        sp_cb = QSpinBox(); sp_cb.setRange(10, 100); sp_cb.setValue(100)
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

        btn_row = QHBoxLayout()
        crop_btn = QPushButton("Apply Drag Crop")
        reset_crop_btn = QPushButton("Reset Crop")
        persp_btn = QPushButton("4-Corner Straighten")
        btn_row.addWidget(crop_btn)
        btn_row.addWidget(reset_crop_btn)
        btn_row.addWidget(persp_btn)
        form_w.addLayout(btn_row)

        save_btn = QPushButton("Save Document")
        save_btn.setProperty("accent", "emerald")
        save_btn.setMinimumHeight(40)
        form_w.addWidget(save_btn)
        form_w.addStretch()
        ctrl_scroll.setWidget(ctrl_host)
        studio_split.addWidget(ctrl_scroll)
        studio_split.setStretchFactor(0, 3)
        studio_split.setStretchFactor(1, 2)

        pending_quad: dict = {"pts": None}

        import io
        from PIL import Image, ImageEnhance, ImageFilter, ImageOps
        base_img = Image.open(io.BytesIO(src_raw)).convert("RGB")
        base_img.thumbnail((640, 720))

        def _refresh_preview() -> None:
            im = base_img.copy()
            if sl_rot.value() != 0:
                im = im.rotate(-sl_rot.value(), expand=True)
            cw, ch = im.size
            cl = int(cw * (sp_cl.value() / 100.0))
            ct_px = int(ch * (sp_ct.value() / 100.0))
            cr = max(cl + 1, int(cw * (sp_cr.value() / 100.0)))
            cb_px = max(ct_px + 1, int(ch * (sp_cb.value() / 100.0)))
            if cl > 0 or ct_px > 0 or cr < cw or cb_px < ch:
                im = im.crop((cl, ct_px, cr, cb_px))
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
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            pm = QPixmap()
            pm.loadFromData(buf.getvalue())
            pw = max(180, preview_lbl.width() - 16)
            ph = max(180, preview_lbl.height() - 16)
            preview_lbl.setPixmap(pm.scaled(pw, ph, Qt.KeepAspectRatio, Qt.SmoothTransformation))

        preview_lbl.on_resized = _refresh_preview

        def _do_crop_click() -> None:
            preview_lbl._rb.hide()
            box = pending_crop.get("box")
            if box:
                sp_cl.setValue(box[0])
                sp_ct.setValue(box[1])
                sp_cr.setValue(box[2])
                sp_cb.setValue(box[3])
            _refresh_preview()

        def _do_reset_crop() -> None:
            preview_lbl._rb.hide()
            pending_crop["box"] = None
            sp_cl.setValue(0); sp_ct.setValue(0); sp_cr.setValue(100); sp_cb.setValue(100)
            _refresh_preview()

        def _open_perspective() -> None:
            try:
                from ui_crop_canvas import CropCanvasWidget
                from image_lab_engine import warp_perspective
            except ImportError:
                from app.ui_crop_canvas import CropCanvasWidget  # type: ignore[no-redef]
                from app.image_lab_engine import warp_perspective  # type: ignore[no-redef]
            pdlg = QDialog(dlg)
            pdlg.setWindowTitle("4-Corner Perspective Straighten")
            pdlg.resize(820, 660)
            play = QVBoxLayout(pdlg)
            canvas = CropCanvasWidget(pdlg)
            canvas.set_image(base_img.copy())
            canvas.set_mode("corners")
            play.addWidget(canvas, 1)
            row = QHBoxLayout()
            btn_reset = QPushButton("Reset Corners")
            btn_reset.clicked.connect(canvas.reset_corners)
            btn_apply = QPushButton("Apply Straighten")
            btn_apply.setProperty("accent", "emerald")
            btn_close = QPushButton("Cancel")
            btn_close.clicked.connect(pdlg.reject)

            def _apply_persp() -> None:
                nonlocal base_img
                try:
                    pts = canvas.corners_norm()
                    pending_quad["pts"] = [[round(x * 100.0, 2), round(y * 100.0, 2)] for x, y in pts]
                    warped = warp_perspective(base_img, pts)
                    base_img = warped.convert("RGB")
                    base_img.thumbnail((640, 720))
                    _refresh_preview()
                    pdlg.accept()
                except Exception as exc:
                    QMessageBox.warning(pdlg, "Straighten Error", str(exc))

            btn_apply.clicked.connect(_apply_persp)
            row.addWidget(btn_reset)
            row.addStretch()
            row.addWidget(btn_close)
            row.addWidget(btn_apply)
            play.addLayout(row)
            pdlg.exec()

        crop_btn.clicked.connect(_do_crop_click)
        reset_crop_btn.clicked.connect(_do_reset_crop)
        persp_btn.clicked.connect(_open_perspective)
        for sl in (sl_rot, sl_br, sl_ct, sl_sat, sl_shp, sl_sm, sp_cl, sp_ct, sp_cr, sp_cb):
            sl.valueChanged.connect(_refresh_preview)
        chk_gray.toggled.connect(_refresh_preview)
        _refresh_preview()

        def _process() -> None:
            mode_map = {0: "replace", 1: "new_version", 2: "new_file"}
            payload = {
                "format": cb_fmt.currentText(),
                "rotate_deg": ((sl_rot.value() % 360) + 360) % 360,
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
                "crop_pct": [sp_cl.value(), sp_ct.value(), sp_cr.value(), sp_cb.value()],
            }
            if pending_quad.get("pts"):
                payload["quad_pct"] = pending_quad["pts"]
            save_btn.setEnabled(False)
            save_btn.setText("Processing & Syncing...")

            def _ok(_res: dict) -> None:
                self._preview_cache.pop(f"/api/documents/{doc['doc_uid']}/preview-image", None)
                self._preview_cache.pop(f"/api/documents/{doc['doc_uid']}/download", None)
                QMessageBox.information(dlg, "Saved", "Document processed and saved securely!")
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                save_btn.setEnabled(True)
                save_btn.setText("Save Document")
                QMessageBox.warning(dlg, "Studio Error", msg)

            run_bg(self, lambda: self._api_json("POST", f"/api/documents/{doc['doc_uid']}/process", payload, timeout=60.0), _ok, _err)

        save_btn.clicked.connect(_process)
        dlg.exec()

    def download_selected(self) -> None:
        doc = self._selected_doc()
        if not doc:
            return
        save_path, _ = QFileDialog.getSaveFileName(self, "Save Document", doc.get("original_name", "document"))
        if not save_path:
            return
        path = f"/api/documents/{doc['doc_uid']}/download"
        cached = self._cached_bytes_or_none(path)
        if cached is not None:
            Path(save_path).write_bytes(cached)
            QMessageBox.information(self, "Downloaded", f"Saved to {save_path}")
            return
        self.sync_status_lbl.setText(f"⏳ Downloading {doc.get('title', '')}...")

        def _work() -> None:
            raw = self._api_bytes(path)
            Path(save_path).write_bytes(raw)

        def _ok(_res: None) -> None:
            self.sync_status_lbl.setText(f"⚡ Encrypted & Synced ({len(self.docs)} docs)")
            QMessageBox.information(self, "Downloaded", f"Saved to {save_path}")

        def _err(msg: str) -> None:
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
        kpi = QLabel(
            f"<b>Billed:</b> ₹{lg.get('total_billed', 0)} &nbsp;|&nbsp; "
            f"<b>Discount:</b> ₹{lg.get('total_discount', 0)} &nbsp;|&nbsp; "
            f"<b style='color:#34d399'>Paid:</b> ₹{lg.get('total_paid', 0)} &nbsp;|&nbsp; "
            f"<b style='color:#fb7185'>Due:</b> ₹{lg.get('total_due', 0)}"
        )
        kpi.setStyleSheet("padding:10px;background:#111c33;border:1px solid #24365a;border-radius:10px;font-size:13px;")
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

        info = QLabel("<b>AES-256-GCM (256-bit)</b> encrypted vault • Changing password automatically revokes all older sessions.")
        info.setWordWrap(True)
        info.setStyleSheet("padding:10px;background:#0F172A;border:1px solid #10B981;border-radius:10px;color:#6EE7B7;")
        lay.addWidget(info)

        form = QFormLayout()
        cur = QLineEdit(); cur.setEchoMode(QLineEdit.Password)
        nw = QLineEdit(); nw.setEchoMode(QLineEdit.Password); nw.setPlaceholderText("Min 8 chars (letters + numbers)")
        lbl_str = QLabel("Strength: —")
        lbl_str.setStyleSheet("color:#94A3B8;font-size:11px;")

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
        if hasattr(self, "_sync_timer"):
            self._sync_timer.stop()
        for th in list(getattr(self, "_bg_workers", [])):
            if th.isRunning():
                th.wait(5000)
        super().closeEvent(event)

    # Keep backwards-compatible alias
    open_change_password = open_security_dialog
