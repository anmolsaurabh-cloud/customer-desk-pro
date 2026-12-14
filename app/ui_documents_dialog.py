"""Dedicated Customer Documents Vault Dialog with PDF Tools, Wi-Fi QR Upload, Drag & Drop & Trash."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from db import CHECKLIST_PROFILES, Database
from doc_engine import is_pdf, sanitize_filename
from pdf_toolkit_engine import get_pdf_page_count
from ui_doc_preview import DocumentPreviewDialog
from ui_doc_studio import DocStudioDialog
from ui_doc_tools_dialogs import (
    PdfMakerDialog,
    PdfToolkitDialog,
    TrashRestoreDialog,
    WifiQrUploadDialog,
    _ensure_studio_qss,
    import_file_to_vault,
)
from ui_theme import AnimatedButton, animate_window_entrance, apply_glow_shadow
from ui_widgets import (
    AddDocumentDialog,
    EditDocumentDialog,
    ScanDocumentDialog,
    open_file_native,
    print_file_native,
)
from vault_ops_engine import export_customer_zip

_SUPPORTED_DROP_EXTS = {
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".tif",
    ".tiff",
    ".bmp",
    ".gif",
}


class CustomerDocumentsDialog(QDialog):
    """Dedicated Vault window for a customer's documents, checklist profiles, PDF tools, QR upload, Trash & Studio."""

    def __init__(self, db: Database, customer_id: int, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.customer_id = customer_id
        self.selected_doc_id: int | None = None

        cust = self.db.get_customer(customer_id)
        if not cust:
            raise ValueError("Customer not found.")

        self.setWindowTitle(f"Documents — {cust['customer_code']} • {cust['name']}")
        self.resize(1260, 810)
        self.setAcceptDrops(True)
        _ensure_studio_qss(self)

        self._build_ui(cust)
        self.refresh_documents()
        animate_window_entrance(self, duration=180)

    def _build_ui(self, cust: dict[str, Any]) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        # Title + Drag-Drop hint strip
        hdr_row = QHBoxLayout()
        lbl_hdr = QLabel(f"📁 {cust['name']} ({cust['customer_code']}) — Documents Vault & Tools")
        lbl_hdr.setStyleSheet("font-size: 15px; font-weight: 800; color: #38BDF8;")
        lbl_drop = QLabel("💡 Tip: Drag & Drop PDF or Image files anywhere here to add to Vault")
        lbl_drop.setStyleSheet("font-size: 11px; color: #94A3B8;")
        hdr_row.addWidget(lbl_hdr, 1)
        hdr_row.addWidget(lbl_drop)
        lay.addLayout(hdr_row)

        # Clean Grouped Toolbar
        tb_frame = QFrame()
        tb_frame.setStyleSheet(
            "QFrame { background-color: #111A2E; border: 1px solid #223354; border-radius: 11px; }"
        )
        apply_glow_shadow(tb_frame, "#38BDF8", blur=16, alpha=35)
        bar = QHBoxLayout(tb_frame)
        bar.setContentsMargins(10, 8, 10, 8)
        bar.setSpacing(6)

        b_add_doc = AnimatedButton("+ Add Doc(s)", glow_color="#0EA5E9")
        b_add_doc.setProperty("accent", "cyan")
        b_scan = AnimatedButton("🖨 Scan / Batch", glow_color="#38BDF8")
        b_wifi = AnimatedButton("📱 Wi-Fi QR Upload", glow_color="#10B981")
        b_wifi.setProperty("accent", "emerald")

        b_pdf_tools = AnimatedButton("📄 PDF Tools ▾", glow_color="#818CF8")
        b_pdf_tools.setProperty("accent", "primary")
        pdf_menu = QMenu(b_pdf_tools)
        act_merge = pdf_menu.addAction("📄 Make / Merge PDF + Compress")
        act_split = pdf_menu.addAction("✂ Split / Extract PDF")
        act_lock = pdf_menu.addAction("🔐 Lock / Unlock PDF")
        act_merge.triggered.connect(self.open_pdf_maker)
        act_split.triggered.connect(lambda: self.open_pdf_toolkit(initial_tab=0))
        act_lock.triggered.connect(lambda: self.open_pdf_toolkit(initial_tab=1))
        b_pdf_tools.setMenu(pdf_menu)

        b_zip = AnimatedButton("📦 ZIP Bundle", glow_color="#38BDF8")
        b_stick = AnimatedButton("🪪 Stick ID", glow_color="#6366F1")
        self.btn_trash = AnimatedButton("🗑 Trash (0)", glow_color="#F43F5E")
        self.btn_trash.setProperty("accent", "danger")
        b_vault = AnimatedButton("📂 Vault", glow_color="#38BDF8")

        b_add_doc.clicked.connect(lambda: self.open_add_document_dialog())
        b_scan.clicked.connect(self.open_scan_dialog)
        b_wifi.clicked.connect(self.open_wifi_qr_dialog)
        b_zip.clicked.connect(self.export_zip_bundle)
        b_stick.clicked.connect(self.open_stick_mode)
        self.btn_trash.clicked.connect(self.open_trash_dialog)
        b_vault.clicked.connect(self.open_vault_folder)

        for btn in (b_add_doc, b_scan, b_wifi, b_pdf_tools, b_zip, b_stick, self.btn_trash, b_vault):
            bar.addWidget(btn)
        bar.addStretch()
        lay.addWidget(tb_frame)

        # Checklist + Customer-Type Profile Selector
        self.grp_checklist = QGroupBox("Available Documents Checklist (Click missing item to add)")
        chk_outer = QVBoxLayout(self.grp_checklist)
        chk_outer.setSpacing(8)

        prof_row = QHBoxLayout()
        lbl_prof = QLabel("Customer Profile:")
        lbl_prof.setStyleSheet("font-weight: 700; color: #CBD5E1;")
        self.cb_profile = QComboBox()
        self.cb_profile.addItems(list(CHECKLIST_PROFILES.keys()))
        self.cb_profile.setCurrentText(cust.get("checklist_profile") or "General")
        self.cb_profile.currentTextChanged.connect(self._on_profile_changed)
        prof_row.addWidget(lbl_prof)
        prof_row.addWidget(self.cb_profile)
        prof_row.addStretch()
        chk_outer.addLayout(prof_row)

        self.chk_grid = QGridLayout()
        self.chk_grid.setSpacing(6)
        chk_outer.addLayout(self.chk_grid)
        lay.addWidget(self.grp_checklist)

        # Dual QSplitter: Documents + Versions
        split = QSplitter(Qt.Orientation.Vertical)

        top_w = QWidget()
        tlay = QVBoxLayout(top_w)
        tlay.setContentsMargins(0, 0, 0, 0)
        self.tbl_docs = QTableWidget(0, 8)
        self.tbl_docs.setAlternatingRowColors(True)
        self.tbl_docs.setHorizontalHeaderLabels(
            ["Title", "Category", "Latest", "Format", "Size", "Dimensions", "Expiry", "Actions"]
        )
        self.tbl_docs.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl_docs.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_docs.verticalHeader().setDefaultSectionSize(42)
        self.tbl_docs.verticalHeader().setVisible(False)
        self.tbl_docs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_docs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_docs.itemSelectionChanged.connect(self._on_doc_row_selected)
        self.tbl_docs.doubleClicked.connect(self._preview_selected_doc)
        tlay.addWidget(self.tbl_docs)
        split.addWidget(top_w)

        ver_box = QGroupBox("All Saved Versions of Selected Document (Preview, Copy Path, Edit in Studio, Print)")
        vlay = QVBoxLayout(ver_box)
        self.lbl_ver_title = QLabel("Select a document above to view all saved versions (v1, v2, v3...).")
        self.lbl_ver_title.setStyleSheet("color: #38BDF8; font-weight: bold;")
        self.tbl_versions = QTableWidget(0, 8)
        self.tbl_versions.setAlternatingRowColors(True)
        self.tbl_versions.setHorizontalHeaderLabels(
            ["Ver", "File Name", "Format", "Size", "Dimensions", "Action Note", "Saved At", "Version Actions"]
        )
        self.tbl_versions.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_versions.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.tbl_versions.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_versions.verticalHeader().setDefaultSectionSize(42)
        self.tbl_versions.verticalHeader().setVisible(False)
        self.tbl_versions.setMinimumHeight(140)
        self.tbl_versions.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        vlay.addWidget(self.lbl_ver_title)
        vlay.addWidget(self.tbl_versions)
        split.addWidget(ver_box)
        split.setSizes([240, 220])
        lay.addWidget(split, 1)

        bot = QHBoxLayout()
        self.lbl_toast = QLabel("Ready — double-click a document or click '👁 Preview' to inspect.")
        self.lbl_toast.setStyleSheet("color: #38BDF8; font-weight: 600;")
        btn_close = AnimatedButton("Close", glow_color="#6366F1")
        btn_close.clicked.connect(self.accept)
        bot.addWidget(self.lbl_toast, 1)
        bot.addWidget(btn_close)
        lay.addLayout(bot)

    def toast(self, msg: str) -> None:
        self.lbl_toast.setText(msg)
        QTimer.singleShot(
            5000,
            lambda: self.lbl_toast.setText("Ready.") if self.lbl_toast.text() == msg else None,
        )

    def _on_profile_changed(self, profile_name: str) -> None:
        self.db.set_customer_checklist_profile(self.customer_id, profile_name)
        self.refresh_documents()
        self.toast(f"Checklist profile switched to '{profile_name}'.")

    def refresh_documents(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        if cust:
            self.cb_profile.blockSignals(True)
            self.cb_profile.setCurrentText(cust.get("checklist_profile") or "General")
            self.cb_profile.blockSignals(False)

        trashed_count = len(self.db.list_trashed_documents(self.customer_id))
        self.btn_trash.setText(f"🗑 Trash ({trashed_count})")

        while self.chk_grid.count():
            child = self.chk_grid.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        checklist = self.db.get_document_availability(self.customer_id)
        for idx, item in enumerate(checklist):
            cat = item["category"]
            if item["available"]:
                btn = QPushButton(f"✓ {cat} ({item['count']})")
                btn.setStyleSheet(
                    "background-color: rgba(16,185,129,0.20); color: #A7F3D0; border: 1px solid #10B981; "
                    "border-radius: 7px; padding: 4px 8px; font-weight: 600;"
                )
            else:
                btn = QPushButton(f"+ {cat} (Missing)")
                btn.setStyleSheet(
                    "background-color: #0B1220; color: #94A3B8; border: 1px dashed #334155; "
                    "border-radius: 7px; padding: 4px 8px;"
                )
            btn.clicked.connect(lambda _=False, c=cat: self.open_add_document_dialog(default_category=c))
            self.chk_grid.addWidget(btn, idx // 5, idx % 5)

        docs = self.db.list_customer_documents(self.customer_id)
        self.tbl_docs.blockSignals(True)
        self.tbl_docs.setRowCount(0)
        select_row = 0 if docs else -1

        for row_idx, d in enumerate(docs):
            self.tbl_docs.insertRow(row_idx)
            it_title = QTableWidgetItem(d["title"])
            it_title.setData(Qt.ItemDataRole.UserRole, d["id"])
            if self.selected_doc_id == d["id"]:
                select_row = row_idx
            self.tbl_docs.setItem(row_idx, 0, it_title)
            self.tbl_docs.setItem(row_idx, 1, QTableWidgetItem(d["category"]))
            self.tbl_docs.setItem(row_idx, 2, QTableWidgetItem(f"v{d['current_version']}"))
            self.tbl_docs.setItem(row_idx, 3, QTableWidgetItem(d.get("latest_format") or ""))
            kb = round((d.get("latest_size") or 0) / 1024.0, 1)
            self.tbl_docs.setItem(row_idx, 4, QTableWidgetItem(f"{kb} KB"))
            w, h = d.get("latest_width") or 0, d.get("latest_height") or 0
            self.tbl_docs.setItem(row_idx, 5, QTableWidgetItem(f"{w}x{h}" if w > 0 else "PDF"))
            self.tbl_docs.setItem(row_idx, 6, QTableWidgetItem((d.get("expiry_date") or "").strip() or "—"))

            act_w = QWidget()
            act_lay = QHBoxLayout(act_w)
            act_lay.setContentsMargins(2, 2, 2, 2)
            act_lay.setSpacing(4)
            latest_path = str(d.get("latest_path") or "")

            b_prev = QPushButton("👁 Preview")
            b_prev.setProperty("accent", "emerald")
            b_copy = QPushButton("📋 Copy Path")
            b_copy.setProperty("accent", "cyan")
            b_studio = QPushButton("✨ Studio")
            b_studio.setProperty("accent", "primary")
            b_info = QPushButton("Info")
            b_print = QPushButton("Print")
            b_del = QPushButton("Del")
            b_del.setProperty("accent", "danger")

            b_prev.clicked.connect(
                lambda _=False, p=latest_path, t=d["title"], did=d["id"], vn=int(d["current_version"]): self.open_preview(
                    p, t, f"v{vn}", did, vn
                )
            )
            b_copy.clicked.connect(lambda _=False, p=latest_path: self._copy_path(p))
            b_studio.clicked.connect(lambda _=False, did=d["id"]: self.open_doc_studio(did))
            b_info.clicked.connect(lambda _=False, did=d["id"]: self.edit_document_info(did))
            b_print.clicked.connect(lambda _=False, p=latest_path, t=d["title"]: self._print_document(p, t))
            b_del.clicked.connect(lambda _=False, did=d["id"], t=d["title"]: self.delete_document(did, t))
            for b in (b_prev, b_copy, b_studio, b_info, b_print, b_del):
                act_lay.addWidget(b)
            self.tbl_docs.setCellWidget(row_idx, 7, act_w)

        self.tbl_docs.blockSignals(False)

        if select_row >= 0:
            self.tbl_docs.selectRow(select_row)
            self._populate_versions_table(docs[select_row]["id"])
        else:
            self.selected_doc_id = None
            self.lbl_ver_title.setText("No documents yet — click '+ Add Doc(s)' or Drag & Drop files.")
            self.tbl_versions.setRowCount(0)

    def _on_doc_row_selected(self) -> None:
        row = self.tbl_docs.currentRow()
        if row < 0:
            return
        it = self.tbl_docs.item(row, 0)
        if it:
            self._populate_versions_table(int(it.data(Qt.ItemDataRole.UserRole)))

    def _populate_versions_table(self, document_id: int) -> None:
        self.selected_doc_id = document_id
        doc = self.db.get_document(document_id)
        if not doc:
            return
        self.lbl_ver_title.setText(
            f"All Versions of '{doc['title']}' ({len(doc['versions'])} saved — v1 is original):"
        )
        self.tbl_versions.setRowCount(0)
        for r, v in enumerate(doc["versions"]):
            self.tbl_versions.insertRow(r)
            self.tbl_versions.setItem(r, 0, QTableWidgetItem(f"v{v['version_num']}"))
            self.tbl_versions.setItem(r, 1, QTableWidgetItem(v["original_name"]))
            self.tbl_versions.setItem(r, 2, QTableWidgetItem(v["file_format"]))
            self.tbl_versions.setItem(r, 3, QTableWidgetItem(f"{round(v['size_bytes'] / 1024.0, 1)} KB"))
            dim = f"{v['width']}x{v['height']}" if v["width"] > 0 else "PDF"
            self.tbl_versions.setItem(r, 4, QTableWidgetItem(dim))
            self.tbl_versions.setItem(r, 5, QTableWidgetItem(v["action_note"]))
            self.tbl_versions.setItem(r, 6, QTableWidgetItem(v["created_at"]))

            act = QWidget()
            alay = QHBoxLayout(act)
            alay.setContentsMargins(2, 2, 2, 2)
            alay.setSpacing(4)
            vpath = v["file_path"]
            vnum = int(v["version_num"])

            b_prev = QPushButton("👁 Preview")
            b_prev.setProperty("accent", "emerald")
            b_copy = QPushButton("📋 Copy Path")
            b_copy.setProperty("accent", "cyan")
            b_edit = QPushButton("✨ Studio")
            b_edit.setProperty("accent", "primary")
            b_prt = QPushButton("Print")

            b_prev.clicked.connect(
                lambda _=False, p=vpath, t=v["original_name"] or doc["title"], vn=vnum: self.open_preview(
                    p, t, f"v{vn}", document_id, vn
                )
            )
            b_copy.clicked.connect(lambda _=False, p=vpath: self._copy_path(p))
            b_edit.clicked.connect(
                lambda _=False, did=document_id, vn=vnum: self.open_doc_studio(did, initial_version_num=vn)
            )
            b_prt.clicked.connect(
                lambda _=False, p=vpath, t=f"{doc['title']} (v{vnum})": self._print_document(p, t)
            )
            for b in (b_prev, b_copy, b_edit, b_prt):
                alay.addWidget(b)
            self.tbl_versions.setCellWidget(r, 7, act)

    def _selected_pdf_path(self) -> str:
        if self.selected_doc_id is None:
            return ""
        doc = self.db.get_document(self.selected_doc_id)
        if not doc or not doc.get("versions"):
            return ""
        p = str(doc["versions"][0].get("file_path") or "")
        return p if p and os.path.isfile(p) and is_pdf(p) else ""

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for u in event.mimeData().urls():
                if u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in _SUPPORTED_DROP_EXTS:
                    event.acceptProposedAction()
                    return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if not event.mimeData().hasUrls():
            super().dropEvent(event)
            return
        files: list[str] = []
        for u in event.mimeData().urls():
            if u.isLocalFile():
                p = u.toLocalFile()
                if os.path.isfile(p) and Path(p).suffix.lower() in _SUPPORTED_DROP_EXTS:
                    files.append(p)
        if not files:
            return
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        for fpath in files:
            doc = import_file_to_vault(
                self.db,
                cust,
                fpath,
                title=Path(fpath).stem.replace("_", " "),
                category="Other",
                notes="Dropped into Vault",
            )
            self.selected_doc_id = doc["id"]
        self.refresh_documents()
        self.toast(f"Imported {len(files)} dropped file(s) into Vault!")
        event.acceptProposedAction()

    def open_preview(self, path: str, title: str, ver_label: str, document_id: int, version_num: int) -> None:
        dlg = DocumentPreviewDialog(
            file_path=path,
            title=title,
            version_label=ver_label,
            on_open_studio=lambda: self.open_doc_studio(document_id, initial_version_num=version_num),
            on_print=lambda p: self._print_document(p, f"{title} ({ver_label})"),
            on_open_external=open_file_native,
            parent=self,
        )
        dlg.exec()

    def _preview_selected_doc(self) -> None:
        row = self.tbl_docs.currentRow()
        if row < 0:
            return
        it = self.tbl_docs.item(row, 0)
        if not it:
            return
        did = int(it.data(Qt.ItemDataRole.UserRole))
        doc = self.db.get_document(did)
        if doc and doc["versions"]:
            v = doc["versions"][0]
            self.open_preview(v["file_path"], doc["title"], f"v{v['version_num']}", did, int(v["version_num"]))

    def _copy_path(self, path: str) -> None:
        if not path:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(path)
        self.toast(f"Path copied: {path}")

    def _print_document(self, path: str, title: str) -> None:
        if not path or not os.path.isfile(path):
            QMessageBox.warning(self, "Print", "File not found on disk.")
            return
        pages = 1
        if is_pdf(path):
            try:
                pages = max(1, get_pdf_page_count(path))
            except Exception:
                pages = 1
        self.db.record_print_job(self.customer_id, title, pages=pages)
        print_file_native(path, self)
        self.toast(f"Print job logged for '{title}' ({pages}p).")

    def open_add_document_dialog(self, default_category: str = "Aadhaar Card") -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        dlg = AddDocumentDialog(default_category=default_category, parent=self)
        if dlg.exec():
            vals = dlg.values()
            for fpath in vals["file_paths"]:
                title = (
                    vals["title"]
                    if (len(vals["file_paths"]) == 1 and vals["title"])
                    else Path(fpath).stem.replace("_", " ")
                )
                doc = import_file_to_vault(
                    self.db,
                    cust,
                    fpath,
                    title=title,
                    category=vals["category"],
                    notes=vals["notes"],
                    expiry_date=vals.get("expiry_date", ""),
                )
                self.selected_doc_id = doc["id"]
            self.refresh_documents()
            self.toast(f"Added {len(vals['file_paths'])} document(s)!")

    def open_scan_dialog(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        dlg = ScanDocumentDialog(parent=self)
        if dlg.exec():
            vals = dlg.values()
            if vals["file_path"]:
                doc = import_file_to_vault(
                    self.db,
                    cust,
                    vals["file_path"],
                    title=vals["title"],
                    category=vals["category"],
                    notes="Scanned directly",
                )
                self.selected_doc_id = doc["id"]
                self.refresh_documents()
                self.toast("Scanned document saved!")

    def open_wifi_qr_dialog(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        dlg = WifiQrUploadDialog(self.db, cust, on_files_added=self.refresh_documents, parent=self)
        dlg.exec()
        self.refresh_documents()

    def open_pdf_maker(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        dlg = PdfMakerDialog(self.db, cust, on_saved=self.refresh_documents, parent=self)
        dlg.exec()
        self.refresh_documents()

    def open_pdf_toolkit(self, initial_tab: int = 0) -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        dlg = PdfToolkitDialog(
            self.db,
            cust,
            initial_pdf_path=self._selected_pdf_path(),
            initial_tab=initial_tab,
            on_saved=self.refresh_documents,
            parent=self,
        )
        dlg.exec()
        self.refresh_documents()

    def export_zip_bundle(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        docs = self.db.list_customer_documents(self.customer_id)
        if not docs:
            QMessageBox.information(self, "ZIP Bundle", "No active documents to export.")
            return
        default_zip = str(Path.home() / f"{sanitize_filename(cust['customer_code'])}_documents.zip")
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Export Customer Documents ZIP Bundle", default_zip, "ZIP Archives (*.zip)"
        )
        if not out_path:
            return
        try:
            zip_path, count = export_customer_zip(cust, docs, out_path)
            self.toast(f"Exported {count} document(s) to {Path(zip_path).name}")
            QMessageBox.information(self, "ZIP Bundle Ready", f"Exported {count} document(s) to:\n{zip_path}")
        except Exception as exc:
            QMessageBox.critical(self, "ZIP Export Failed", str(exc))

    def edit_document_info(self, document_id: int) -> None:
        doc = self.db.get_document(document_id)
        if not doc:
            return
        dlg = EditDocumentDialog(doc, parent=self)
        if dlg.exec():
            vals = dlg.values()
            self.db.update_document_metadata(
                document_id,
                title=vals["title"],
                category=vals["category"],
                notes=vals.get("notes", ""),
            )
            self.db.set_document_expiry(document_id, vals.get("expiry_date", ""))
            self.refresh_documents()
            self.toast("Document details & expiry updated!")

    def open_stick_mode(self) -> None:
        docs = self.db.list_customer_documents(self.customer_id)
        if not docs:
            QMessageBox.information(self, "Stick ID", "Please add at least 1 document first.")
            return
        did = self.selected_doc_id or docs[0]["id"]
        self.open_doc_studio(did, start_stick_mode=True)

    def open_doc_studio(
        self,
        document_id: int,
        start_stick_mode: bool = False,
        initial_version_num: int | None = None,
    ) -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        dlg = DocStudioDialog(
            db=self.db,
            customer=cust,
            document_id=document_id,
            open_fn=open_file_native,
            print_fn=lambda p: print_file_native(p, self),
            start_stick_mode=start_stick_mode,
            initial_version_num=initial_version_num,
            parent=self,
        )
        dlg.exec()
        self.refresh_documents()

    def delete_document(self, document_id: int, title: str) -> None:
        ans = QMessageBox.question(
            self,
            "Move to Trash",
            f"Move '{title}' to Trash?\n(You can restore or permanently purge it anytime from Trash.)",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.db.soft_delete_document(document_id)
        if self.selected_doc_id == document_id:
            self.selected_doc_id = None
        self.refresh_documents()
        self.toast(f"Moved '{title}' to Trash.")

    def open_trash_dialog(self) -> None:
        dlg = TrashRestoreDialog(
            self.db,
            self.customer_id,
            on_changed=self.refresh_documents,
            parent=self,
        )
        dlg.exec()
        self.refresh_documents()

    def open_vault_folder(self) -> None:
        cust = self.db.get_customer(self.customer_id)
        if not cust:
            return
        cdir = self.db.vault_dir / sanitize_filename(cust["customer_code"])
        cdir.mkdir(parents=True, exist_ok=True)
        open_file_native(str(cdir))
