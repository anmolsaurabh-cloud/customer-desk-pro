"""Native PySide6 Customer Self-Service Window — Full 1:1 Web Portal Parity.

Zero webview: pure Qt6 widgets connected to `portal/` REST API with Bearer auth.
Includes:
- Interactive 3D CR80 ID Card + Photo Upload + High-Res PNG Export
- Profile Info + Billing Ledger Summary (Billed / Discount / Paid / Due)
- Live Search, Category Filter & Sort
- Upload, View Preview, Edit Metadata (Rename / Category / Sub-Category / Issue & Expiry Dates)
- Full Native Studio Dialog (Format, Rotate, Brightness, Contrast, Saturation, Sharpness, Smooth, B&W, Crop %, Target-KB, Auto v2+)
- Download, Delete, and Change Password Dialog
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

try:
    from net_client import DesktopDiskCache, KeepAliveHttpClient, run_bg
except ImportError:
    from app.net_client import DesktopDiskCache, KeepAliveHttpClient, run_bg  # type: ignore[no-redef]

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

try:
    from ui_3d_card import CR80CardWidget
    from ui_theme import STUDIO_QSS
except ImportError:
    from app.ui_3d_card import CR80CardWidget  # type: ignore[no-redef]
    from app.ui_theme import STUDIO_QSS  # type: ignore[no-redef]


class CustomerPortalWindow(QDialog):
    def __init__(self, base_url: str, token: str, customer: dict, parent=None) -> None:
        super().__init__(parent)
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.customer = dict(customer or {})
        self.docs: list[dict] = []
        self.filtered_docs: list[dict] = []
        self._folder_locks: dict[str, str] = {}
        self._unlocked_folders: set[str] = set()
        self._preview_cache: dict[str, bytes] = {}
        self._http = KeepAliveHttpClient(self.base_url)
        self._cache = DesktopDiskCache()
        self._preview_gen = 0
        self._refresh_gen = 0
        self._ledger_data: dict = {}

        self.setWindowTitle(f"Customer Desk Pro — {self.customer.get('full_name', '')} ({self.customer.get('user_id', '')})")
        self.resize(1280, 720)
        self.setStyleSheet(STUDIO_QSS)

        root = QHBoxLayout(self)
        root.setSpacing(16)

        # ── Left Panel: 3D ID Card + Photo + Profile + Ledger KPIs ──────────
        left = QVBoxLayout()
        self.card_widget = CR80CardWidget(self.customer, self)
        photo_b64 = str(self.customer.get("photo_base64") or "")
        if photo_b64:
            if "," in photo_b64 and photo_b64.startswith("data:"):
                photo_b64 = photo_b64.split(",", 1)[1]
            pm = QPixmap()
            if pm.loadFromData(base64.b64decode(photo_b64)):
                self.card_widget.canvas.photo_pixmap = pm
                self.card_widget.canvas.update()
        left.addWidget(self.card_widget)

        btn_photo = QPushButton("Upload / Change ID Card Photo")
        btn_photo.clicked.connect(self.upload_photo)
        left.addWidget(btn_photo)

        self.prof_lbl = QLabel(self._profile_html())
        self.prof_lbl.setWordWrap(True)
        self.prof_lbl.setStyleSheet("padding:10px;background:#0f172a;border-radius:10px;color:#e2e8f0;")
        left.addWidget(self.prof_lbl)

        self.ledger_lbl = QLabel("Billing: loading...")
        self.ledger_lbl.setStyleSheet("padding:10px;background:#111827;border-radius:10px;color:#7dd3fc;font-weight:bold;")
        left.addWidget(self.ledger_lbl)

        btn_ledger = QPushButton("View My Tasks & Payments History")
        btn_ledger.clicked.connect(self.open_ledger_dialog)
        left.addWidget(btn_ledger)

        btn_pw = QPushButton("Security / Change Password")
        btn_pw.clicked.connect(self.open_change_password)
        left.addWidget(btn_pw)
        left.addStretch()
        root.addLayout(left, 1)

        # ── Right Panel: Search / Filter / Sort + Full Document Actions ─────
        right = QVBoxLayout()

        bar = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search documents...")
        self.search_edit.textChanged.connect(self._render_docs)
        self.cat_combo = QComboBox()
        self.cat_combo.addItems(["ALL", "ID Proof", "Education", "Finance", "General"])
        self.cat_combo.currentTextChanged.connect(self._render_docs)
        self.sort_combo = QComboBox()
        self.sort_combo.addItems(["Newest", "Name A-Z", "Category", "Largest"])
        self.sort_combo.currentTextChanged.connect(self._render_docs)
        bar.addWidget(self.search_edit, 2)
        bar.addWidget(self.cat_combo, 1)
        bar.addWidget(self.sort_combo, 1)
        right.addLayout(bar)

        self.doc_list = QTreeWidget()
        self.doc_list.setHeaderHidden(True)
        self.doc_list.setStyleSheet(
            "QTreeWidget { background:#0e1628; border:1px solid #1e2d4a; border-radius:12px; padding:6px; }"
            "QTreeWidget::item { padding:8px 10px; border-radius:8px; margin-bottom:2px; }"
            "QTreeWidget::item:selected { background:#1d4ed8; color:#ffffff; }"
            "QTreeWidget::item:hover { background:#16213a; }"
        )
        self.doc_list.currentItemChanged.connect(lambda cur, _prev: self._update_inline_preview(cur))

        mid_row = QHBoxLayout()
        mid_row.addWidget(self.doc_list, 3)

        self.inline_preview = QLabel("Select a document to preview")
        self.inline_preview.setAlignment(Qt.AlignCenter)
        self.inline_preview.setMinimumWidth(280)
        self.inline_preview.setStyleSheet(
            "background:#0b1222; border:1px solid #1e2d4a; border-radius:12px; color:#94a3b8; padding:10px;"
        )
        mid_row.addWidget(self.inline_preview, 2)
        right.addLayout(mid_row, 1)

        acts = QHBoxLayout()
        for label, fn in (
            ("+ Folder", self.create_custom_folder),
            ("Upload", self.upload_doc),
            ("View", self.view_selected),
            ("Edit", self.edit_selected),
            ("Studio", self.studio_selected),
            ("Download", self.download_selected),
            ("Delete", self.delete_selected),
            ("Refresh", self.refresh_all),
        ):
            b = QPushButton(label)
            b.clicked.connect(fn)
            acts.addWidget(b)
        right.addLayout(acts)
        self.sync_status_lbl = QLabel("Loading vault...")
        self.sync_status_lbl.setStyleSheet("color:#7dd3fc;font-size:11.5px;padding:2px 4px;")
        right.addWidget(self.sync_status_lbl)
        root.addLayout(right, 2)

        self._load_cached_first()
        self.refresh_all(silent=True)

    def _profile_html(self) -> str:
        c = self.customer
        return (
            f"<b>{c.get('full_name', '')}</b> &nbsp; [{c.get('user_id', '')}]<br>"
            f"Phone: {c.get('phone', '—') or '—'}<br>"
            f"Email: {c.get('email', '—') or '—'}<br>"
            f"Address: {c.get('address', '—') or '—'}"
        )

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "User-Agent": "CustomerDeskPro-Desktop/2.7",
        }

    def _api_json(self, method: str, path: str, body: dict | None = None, timeout: float = 45.0) -> dict:
        return self._http.request_json(
            method,
            path,
            body=body,
            token=self.token,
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
        status, raw = self._http.request_raw(
            "GET",
            path,
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=25.0,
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
        if "/preview-image" in path or "/download" in path:
            self._preview_cache[path] = raw
            self._cache.put_bytes(self._bytes_cache_key(path), raw)
        return raw

    def _selected_doc(self) -> dict | None:
        item = self.doc_list.currentItem()
        doc = item.data(0, Qt.UserRole) if item is not None else None
        if not isinstance(doc, dict):
            QMessageBox.information(self, "Select Document", "Please expand a category folder and select a document.")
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

    def _load_cached_first(self) -> None:
        uid = self._uid_key()
        cdocs = self._cache.load_json(f"cust_docs_{uid}")
        if isinstance(cdocs, list):
            self.docs = cdocs
            self._render_docs()
        clg = self._cache.load_json(f"cust_ledger_{uid}")
        if isinstance(clg, dict):
            self._apply_ledger(clg)
        if isinstance(cdocs, list) or isinstance(clg, dict):
            self.sync_status_lbl.setText(f"Cached ({len(self.docs)} docs) • Syncing Cloud...")
            self.sync_status_lbl.setStyleSheet("color:#fbbf24;font-size:11.5px;padding:2px 4px;")

    def refresh_all(self, _checked: bool = False, *, silent: bool = False) -> None:
        self._refresh_gen += 1
        gen = self._refresh_gen
        self.sync_status_lbl.setText("⏳ Syncing Cloud Vault...")
        self.sync_status_lbl.setStyleSheet("color:#7dd3fc;font-size:11.5px;padding:2px 4px;")

        def _fetch() -> tuple[list[dict], dict | None]:
            try:
                boot = self._api_json("GET", "/api/customer/bootstrap")
                if isinstance(boot, dict) and "documents" in boot:
                    if isinstance(boot.get("customer"), dict):
                        self.customer.update(boot["customer"])
                    return list(boot.get("documents", []) or []), boot.get("ledger", {})
            except Exception as exc:
                msg = str(exc).lower()
                if "404" not in msg and "not found" not in msg and "mock" not in msg:
                    raise
            dres = self._api_json("GET", "/api/documents")
            docs = list(dres.get("documents", []) or [])
            try:
                lres = self._api_json("GET", "/api/me/ledger")
                lg = lres.get("ledger", {})
            except Exception:
                lg = None
            return docs, lg

        def _ok(res: tuple[list[dict], dict | None]) -> None:
            if gen != self._refresh_gen:
                return
            docs, lg = res
            uid = self._uid_key()
            self.docs = docs
            self._cache.save_json(f"cust_docs_{uid}", docs)
            self._render_docs()
            if lg is not None:
                self._apply_ledger(lg)
                self._cache.save_json(f"cust_ledger_{uid}", lg)
            elif not self._ledger_data:
                self._apply_ledger({})
            self.sync_status_lbl.setText(f"⚡ Cloud Synced ({len(self.docs)} docs)")
            self.sync_status_lbl.setStyleSheet("color:#34d399;font-size:11.5px;padding:2px 4px;")

        def _err(msg: str) -> None:
            if gen != self._refresh_gen:
                return
            self.sync_status_lbl.setText("⚠ Offline cache active")
            self.sync_status_lbl.setStyleSheet("color:#fbbf24;font-size:11.5px;padding:2px 4px;")
            if not silent and not self.docs:
                QMessageBox.warning(self, "Error", f"Could not load documents: {msg}")

        run_bg(self, _fetch, _ok, _err)

    def _render_docs(self) -> None:
        q = self.search_edit.text().strip().lower()
        cat = self.cat_combo.currentText()
        sort_by = self.sort_combo.currentText()
        items = [
            d for d in self.docs
            if (cat == "ALL" or d.get("category") == cat)
            and (not q or q in str(d.get("title", "")).lower() or q in str(d.get("sub_category", "")).lower())
        ]
        if sort_by == "Name A-Z":
            items.sort(key=lambda x: str(x.get("title", "")).lower())
        elif sort_by == "Category":
            items.sort(key=lambda x: str(x.get("category", "")).lower())
        elif sort_by == "Largest":
            items.sort(key=lambda x: int(x.get("size_bytes", 0)), reverse=True)
        self.filtered_docs = items
        self.doc_list.clear()
        grouped: dict[str, list[dict]] = {}
        for d in items:
            grouped.setdefault(str(d.get("category") or "General"), []).append(d)
        for cat_name in sorted(grouped.keys()):
            folder = QTreeWidgetItem([f"📁 {cat_name}  ({len(grouped[cat_name])})"])
            folder.setData(0, Qt.UserRole, None)
            self.doc_list.addTopLevelItem(folder)
            for d in grouped[cat_name]:
                kb = max(1, int(d.get("size_bytes", 0)) // 1024)
                sub = f" / {d['sub_category']}" if d.get("sub_category") else ""
                exp = f"  •  Exp: {d['expiry_date']}" if d.get("expiry_date") else ""
                child = QTreeWidgetItem(folder)
                child.setData(0, Qt.UserRole, d)
                card = QLabel(
                    f"<div style='line-height:1.4'>"
                    f"<b style='color:#f8fafc;font-size:13px'>📄 {d.get('title', '')}</b><br>"
                    f"<span style='color:#7dd3fc;font-size:11px'>{cat_name}{sub}</span>"
                    f"<span style='color:#94a3b8;font-size:11px'>  •  {kb} KB{exp}</span>"
                    f"</div>"
                )
                card.setStyleSheet(
                    "background:#111c33; border:1px solid #24365a; border-radius:10px; "
                    "padding:8px 12px; margin:2px 0;"
                )
                self.doc_list.setItemWidget(child, 0, card)
            if q:
                folder.setExpanded(True)

    def create_custom_folder(self) -> None:
        import hashlib
        dlg = QDialog(self)
        dlg.setWindowTitle("Create New Folder (Optional Password Lock)")
        form = QFormLayout(dlg)
        ed = QLineEdit()
        ed.setPlaceholderText("e.g. Property Papers")
        ed_pw = QLineEdit()
        ed_pw.setEchoMode(QLineEdit.Password)
        ed_pw.setPlaceholderText("Optional folder lock password")
        form.addRow("Folder Name:", ed)
        form.addRow("Lock Password:", ed_pw)
        btn = QPushButton("Create Folder")
        form.addRow("", btn)

        def _add() -> None:
            name = ed.text().strip()
            if not name:
                return
            pw = ed_pw.text()
            if pw:
                self._folder_locks[name] = hashlib.sha256(pw.encode("utf-8")).hexdigest()
            if self.cat_combo.findText(name) < 0:
                self.cat_combo.addItem(name)
            icon = "🔒" if pw else "📁"
            folder = QTreeWidgetItem([f"{icon} {name}  (0)"])
            folder.setData(0, Qt.UserRole, None)
            folder.setData(0, Qt.UserRole + 1, name)
            self.doc_list.addTopLevelItem(folder)
            dlg.accept()

        btn.clicked.connect(_add)
        dlg.exec()

    def upload_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select ID Card Photo", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if not path:
            return
        fp = Path(path)
        self.sync_status_lbl.setText("⏳ Uploading ID photo...")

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
            return self._api_json("POST", "/api/me/photo", {"photo_base64": b64_url})

        def _ok(_res: dict) -> None:
            self.sync_status_lbl.setText(f"⚡ Cloud Synced ({len(self.docs)} docs)")
            self.card_widget.canvas.set_customer(self.customer, photo_path=fp)
            QMessageBox.information(self, "Updated", "ID Card photo saved!")

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Photo error")
            QMessageBox.critical(self, "Photo Error", msg)

        run_bg(self, _work, _ok, _err)

    def upload_doc(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Upload Document", "", "Documents (*.pdf *.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.txt)"
        )
        if not path:
            return
        fp = Path(path)
        self.sync_status_lbl.setText(f"⏳ Encrypting & uploading {fp.name}...")

        def _work() -> dict:
            return self._api_json(
                "POST",
                "/api/documents/upload",
                {
                    "filename": fp.name,
                    "title": fp.stem,
                    "category": "General",
                    "content_base64": base64.b64encode(fp.read_bytes()).decode("ascii"),
                },
                timeout=90.0,
            )

        def _ok(_res: dict) -> None:
            self.refresh_all(silent=True)

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Upload error")
            QMessageBox.critical(self, "Upload Failed", msg)

        run_bg(self, _work, _ok, _err)

    def _set_inline_pixmap(self, raw: bytes) -> None:
        pm = QPixmap()
        if pm.loadFromData(raw):
            self.inline_preview.setPixmap(pm.scaled(300, 420, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.inline_preview.setText("")
        else:
            self.inline_preview.setPixmap(QPixmap())
            self.inline_preview.setText("Preview unavailable")

    def _update_inline_preview(self, item) -> None:
        doc = item.data(0, Qt.UserRole) if item is not None else None
        self._preview_gen += 1
        gen = self._preview_gen
        if not isinstance(doc, dict):
            self.inline_preview.setPixmap(QPixmap())
            self.inline_preview.setText("Expand a folder & select a document")
            return
        path = f"/api/documents/{doc['doc_uid']}/preview-image"
        cached = self._cached_bytes_or_none(path)
        if cached is not None:
            self._set_inline_pixmap(cached)
            return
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
            self.sync_status_lbl.setText(f"⚡ Cloud Synced ({len(self.docs)} docs)")
            self._open_preview_dialog(doc, raw)

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Preview error")
            QMessageBox.warning(self, "Preview Error", msg)

        run_bg(self, lambda: self._api_bytes(path), _ok, _err)

    def _open_preview_dialog(self, doc: dict, raw: bytes) -> None:
        try:
            from PySide6.QtWidgets import QScrollArea
            pm = QPixmap()
            pm.loadFromData(raw)
            dlg = QDialog(self)
            dlg.setWindowTitle(f"Preview — {doc.get('title', '')}")
            dlg.resize(900, 700)
            dlg.setStyleSheet(STUDIO_QSS)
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
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Edit — {doc.get('title', '')}")
        dlg.setMinimumWidth(380)
        form = QFormLayout(dlg)
        ed_title = QLineEdit(str(doc.get("title", "")))
        ed_cat = QComboBox()
        ed_cat.addItems(["ID Proof", "Education", "Finance", "General"])
        ed_cat.setCurrentText(str(doc.get("category", "General")))
        ed_sub = QLineEdit(str(doc.get("sub_category", "")))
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
        form.addRow("", save_btn)

        def _save() -> None:
            payload = {
                "title": ed_title.text().strip(),
                "category": ed_cat.currentText(),
                "sub_category": ed_sub.text().strip(),
                "issue_date": ed_issue.text().strip(),
                "expiry_date": ed_exp.text().strip(),
            }
            save_btn.setEnabled(False)
            save_btn.setText("Saving...")

            def _ok(_res: dict) -> None:
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                save_btn.setEnabled(True)
                save_btn.setText("Save Changes")
                QMessageBox.warning(dlg, "Error", msg)

            run_bg(self, lambda: self._api_json("PUT", f"/api/documents/{doc['doc_uid']}", payload), _ok, _err)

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
            self.sync_status_lbl.setText(f"⚡ Cloud Synced ({len(self.docs)} docs)")
            self._open_studio_dialog(doc, raw)

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Studio error")
            QMessageBox.warning(self, "Studio Error", f"Could not load preview: {msg}")

        run_bg(self, lambda: self._api_bytes(path), _ok, _err)

    def _open_studio_dialog(self, doc: dict, src_raw: bytes) -> None:

        dlg = QDialog(self)
        dlg.setWindowTitle(f"Document Studio — {doc.get('title', '')}")
        dlg.resize(940, 620)
        dlg.setStyleSheet(STUDIO_QSS)
        outer = QHBoxLayout(dlg)
        outer.setSpacing(16)

        class _CropPreviewLabel(QLabel):
            def __init__(self, on_crop) -> None:
                super().__init__()
                from PySide6.QtWidgets import QRubberBand
                self._rb = QRubberBand(QRubberBand.Rectangle, self)
                self._rb.setStyleSheet(
                    "QRubberBand { border: 4px solid #38bdf8; background-color: rgba(56, 189, 248, 65); }"
                )
                self._origin = None
                self._on_crop = on_crop
                self.setCursor(Qt.CrossCursor)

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

        def _apply_drag_crop(l: int, t: int, r: int, b: int) -> None:
            pending_crop["box"] = (l, t, r, b)

        preview_lbl = _CropPreviewLabel(_apply_drag_crop)
        preview_lbl.setAlignment(Qt.AlignCenter)
        preview_lbl.setMinimumSize(460, 520)
        preview_lbl.setStyleSheet("background:#0b1222; border:1px solid #1e2d4a; border-radius:12px; padding:8px;")
        outer.addWidget(preview_lbl, 3)

        form_w = QVBoxLayout()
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
        sl_rot, _ = _make_slider_row("Rotate (-180°..+180° | 0°):", -180, 180, 0)
        sl_br, _ = _make_slider_row("Brightness (40..180 | 100):", 40, 180, 100)
        sl_ct, _ = _make_slider_row("Contrast (40..200 | 100):", 40, 200, 100)
        sl_sat, _ = _make_slider_row("Saturation (0..220 | 100):", 0, 220, 100)
        sl_shp, _ = _make_slider_row("Sharpness (50..250 | 100):", 50, 250, 100)
        sl_sm, _ = _make_slider_row("Smoothness (0..5 | 0):", 0, 5, 0)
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
        form.addRow("Target Size (KB):", sp_kb)
        form.addRow("", chk_gray)
        form_w.addLayout(form)
        btn_row = QHBoxLayout()
        crop_btn = QPushButton("Crop")
        reset_crop_btn = QPushButton("Reset Crop")
        persp_btn = QPushButton("4-Corner Straighten")
        btn_row.addWidget(crop_btn)
        btn_row.addWidget(reset_crop_btn)
        btn_row.addWidget(persp_btn)
        form_w.addLayout(btn_row)
        save_btn = QPushButton("Save as New Version (v2+)")
        form_w.addWidget(save_btn)
        form_w.addStretch()
        outer.addLayout(form_w, 2)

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
            preview_lbl.setPixmap(pm.scaled(preview_lbl.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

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
            sp_cl.setValue(0)
            sp_ct.setValue(0)
            sp_cr.setValue(100)
            sp_cb.setValue(100)
            _refresh_preview()

        def _open_perspective() -> None:
            try:
                from ui_crop_canvas import CropCanvasWidget
            except ImportError:
                from app.ui_crop_canvas import CropCanvasWidget  # type: ignore[no-redef]
            pdlg = QDialog(dlg)
            pdlg.setWindowTitle("4-Corner Perspective Straighten")
            pdlg.resize(820, 660)
            pdlg.setStyleSheet(STUDIO_QSS)
            play = QVBoxLayout(pdlg)
            canvas = CropCanvasWidget(pdlg)
            canvas.set_image(base_img.copy())
            canvas.set_mode("corners")
            play.addWidget(canvas, 1)
            row = QHBoxLayout()
            btn_reset = QPushButton("Reset Corners")
            btn_reset.clicked.connect(canvas.reset_corners)
            btn_apply = QPushButton("Apply Straighten")
            btn_close = QPushButton("Cancel")
            btn_close.clicked.connect(pdlg.reject)

            def _apply_persp() -> None:
                nonlocal base_img
                try:
                    from image_lab_engine import warp_perspective
                except ImportError:
                    from app.image_lab_engine import warp_perspective  # type: ignore[no-redef]
                try:
                    warped = warp_perspective(base_img, canvas.corners_norm())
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
            payload = {
                "format": cb_fmt.currentText(),
                "rotate_deg": sl_rot.value(),
                "brightness": sl_br.value() / 100.0,
                "contrast": sl_ct.value() / 100.0,
                "saturation": sl_sat.value() / 100.0,
                "sharpness": sl_shp.value() / 100.0,
                "smooth": float(sl_sm.value()),
                "grayscale": chk_gray.isChecked(),
                "target_kb": sp_kb.value() or None,
                "crop_pct": [sp_cl.value(), sp_ct.value(), sp_cr.value(), sp_cb.value()],
            }
            save_btn.setEnabled(False)
            save_btn.setText("Processing & Syncing...")

            def _ok(_res: dict) -> None:
                QMessageBox.information(dlg, "Saved", "Processed and saved as a new version!")
                dlg.accept()
                self.refresh_all(silent=True)

            def _err(msg: str) -> None:
                save_btn.setEnabled(True)
                save_btn.setText("Save as New Version (v2+)")
                QMessageBox.warning(dlg, "Studio Error", msg)

            run_bg(
                self,
                lambda: self._api_json("POST", f"/api/documents/{doc['doc_uid']}/process", payload, timeout=60.0),
                _ok,
                _err,
            )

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
            QMessageBox.information(self, "Downloaded", f"Saved from cache to {save_path}")
            return
        self.sync_status_lbl.setText(f"⏳ Downloading {doc.get('title', '')}...")

        def _work() -> None:
            raw = self._api_bytes(path)
            Path(save_path).write_bytes(raw)

        def _ok(_res: None) -> None:
            self.sync_status_lbl.setText(f"⚡ Cloud Synced ({len(self.docs)} docs)")
            QMessageBox.information(self, "Downloaded", f"Saved to {save_path}")

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Download error")
            QMessageBox.critical(self, "Download Failed", msg)

        run_bg(self, _work, _ok, _err)

    def delete_selected(self) -> None:
        doc = self._selected_doc()
        if not doc:
            return
        if QMessageBox.question(self, "Delete", f"Delete '{doc.get('title', '')}'?") != QMessageBox.Yes:
            return
        self.sync_status_lbl.setText("⏳ Deleting...")

        def _ok(_res: dict) -> None:
            self.refresh_all(silent=True)

        def _err(msg: str) -> None:
            self.sync_status_lbl.setText("Delete error")
            QMessageBox.critical(self, "Delete Failed", msg)

        run_bg(self, lambda: self._api_json("DELETE", f"/api/documents/{doc['doc_uid']}"), _ok, _err)

    def open_ledger_dialog(self) -> None:
        if self._ledger_data:
            self._show_ledger_dialog(self._ledger_data)
            return
        self.sync_status_lbl.setText("⏳ Loading ledger...")
        run_bg(
            self,
            lambda: self._api_json("GET", "/api/me/ledger").get("ledger", {}),
            lambda lg: (self._apply_ledger(lg), self.sync_status_lbl.setText(f"⚡ Cloud Synced ({len(self.docs)} docs)"), self._show_ledger_dialog(lg)),
            lambda msg: QMessageBox.warning(self, "Error", msg),
        )

    def _show_ledger_dialog(self, lg: dict) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Tasks & Payments — {self.customer.get('full_name', '')}")
        dlg.resize(740, 520)
        dlg.setStyleSheet(STUDIO_QSS)
        lay = QVBoxLayout(dlg)
        kpi = QLabel(
            f"<b>Billed:</b> ₹{lg.get('total_billed', 0)} &nbsp;|&nbsp; "
            f"<b>Discount:</b> ₹{lg.get('total_discount', 0)} &nbsp;|&nbsp; "
            f"<b style='color:#34d399'>Paid:</b> ₹{lg.get('total_paid', 0)} &nbsp;|&nbsp; "
            f"<b style='color:#fb7185'>Due:</b> ₹{lg.get('total_due', 0)}"
        )
        kpi.setStyleSheet("padding:10px;background:#111c33;border:1px solid #24365a;border-radius:10px;font-size:13px;")
        lay.addWidget(kpi)

        lay.addWidget(QLabel("<b>My Tasks</b>"))
        tlist = QListWidget()
        for t in lg.get("tasks", []):
            tlist.addItem(f"[{str(t.get('status', 'pending')).upper()}]  {t.get('title', '')}  —  Due: {t.get('due_date', '—') or '—'}  |  ₹{t.get('total_payable') or t.get('amount') or 0}")
        lay.addWidget(tlist, 1)

        lay.addWidget(QLabel("<b>Payment History</b>"))
        plist = QListWidget()
        for p in lg.get("payments", []):
            plist.addItem(f"₹{p.get('amount', 0)}  •  {p.get('note', 'Payment') or 'Payment'}  —  {p.get('paid_date', '') or p.get('created_at', '')[:10]}")
        lay.addWidget(plist, 1)
        dlg.exec()

    def open_change_password(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Change Password")
        form = QFormLayout(dlg)
        cur = QLineEdit()
        cur.setEchoMode(QLineEdit.Password)
        nw = QLineEdit()
        nw.setEchoMode(QLineEdit.Password)
        form.addRow("Current Password:", cur)
        form.addRow("New Password:", nw)
        btn = QPushButton("Update Password")
        form.addRow("", btn)

        def _upd() -> None:
            payload = {"current_password": cur.text(), "new_password": nw.text()}
            btn.setEnabled(False)
            btn.setText("Updating...")

            def _ok(_res: dict) -> None:
                QMessageBox.information(dlg, "Updated", "Password updated!")
                dlg.accept()

            def _err(msg: str) -> None:
                btn.setEnabled(True)
                btn.setText("Update Password")
                QMessageBox.warning(dlg, "Error", msg)

            run_bg(self, lambda: self._api_json("POST", "/api/me/password", payload), _ok, _err)

        btn.clicked.connect(_upd)
        dlg.exec()
