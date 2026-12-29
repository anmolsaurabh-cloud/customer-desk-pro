"""Focused PDF Toolkit, Wi-Fi QR Mobile Upload, and Trash Restore dialogs."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable

from PIL import Image
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from db import DEFAULT_DOC_CHECKLIST, Database
from doc_engine import (
    detect_format,
    finalize_initial_vault_file,
    inspect_dimensions,
    sanitize_filename,
    save_new_version_file,
)
from pdf_toolkit_engine import (
    build_merged_pdf,
    extract_pdf_pages_as_images,
    get_pdf_page_count,
    lock_pdf,
    split_pdf_pages,
    unlock_pdf,
)
from qr_wifi_engine import WifiUploadServer, render_qr_image
from ui_theme import AnimatedButton, animate_window_entrance, apply_app_theme, apply_glow_shadow, load_saved_theme_id


def _ensure_studio_qss(widget: QWidget) -> None:
    app = QApplication.instance()
    if app is None or not app.styleSheet():
        apply_app_theme(load_saved_theme_id(), persist=False)


def _pil_to_qpixmap(im: Image.Image) -> QPixmap:
    rgba = im.convert("RGBA")
    qim = QImage(
        rgba.tobytes("raw", "RGBA"),
        rgba.width,
        rgba.height,
        rgba.width * 4,
        QImage.Format.Format_RGBA8888,
    )
    return QPixmap.fromImage(qim.copy())


def import_file_to_vault(
    db: Database,
    customer: dict[str, Any],
    src_path: str,
    title: str,
    category: str = "Other",
    notes: str = "",
    expiry_date: str = "",
) -> dict[str, Any]:
    """Copy a file on disk into the customer's vault as v1 and return the created document row."""
    src = Path(src_path)
    fmt = detect_format(src)
    size_bytes = src.stat().st_size
    w, h = inspect_dimensions(src)
    clean_title = title.strip() or src.stem.replace("_", " ") or "Document"

    doc = db.create_document(
        customer_id=int(customer["id"]),
        title=clean_title,
        category=(category or "Other").strip() or "Other",
        file_path="",
        original_name=src.name,
        file_format=fmt,
        size_bytes=size_bytes,
        width=w,
        height=h,
        notes=notes,
    )
    dest = finalize_initial_vault_file(
        db.vault_dir,
        customer["customer_code"],
        doc["id"],
        src,
        src.name,
    )
    with db._connect() as conn:
        conn.execute(
            "UPDATE document_versions SET file_path = ? WHERE document_id = ? AND version_num = 1",
            (str(dest), doc["id"]),
        )
    if expiry_date.strip():
        db.set_document_expiry(doc["id"], expiry_date.strip())
    return db.get_document(doc["id"]) or doc


class _VaultDocPickerDialog(QDialog):
    """Select one or more existing documents from a customer's vault."""

    def __init__(
        self,
        db: Database,
        customer_id: int,
        pdf_only: bool = False,
        multi_select: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Select Vault PDF" if pdf_only else "Select Customer Vault Document(s)")
        self.resize(560, 400)
        _ensure_studio_qss(self)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        lbl = QLabel(
            "Select a PDF from this customer's vault:"
            if pdf_only
            else "Select one or more documents from this customer's vault:"
        )
        lbl.setStyleSheet("font-weight: 700; color: #38BDF8;")
        lay.addWidget(lbl)

        self.lst = QListWidget()
        if multi_select:
            self.lst.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        else:
            self.lst.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

        for d in db.list_customer_documents(customer_id):
            latest_path = str(d.get("latest_path") or "")
            if not latest_path or not os.path.isfile(latest_path):
                continue
            fmt = str(d.get("latest_format") or "").upper()
            if pdf_only and fmt != "PDF" and Path(latest_path).suffix.lower() != ".pdf":
                continue
            kb = round((d.get("latest_size") or 0) / 1024.0, 1)
            it = QListWidgetItem(f"{d['title']}  [{d['category']}]  •  {fmt}  •  {kb} KB")
            it.setData(Qt.ItemDataRole.UserRole, {"path": latest_path, "title": d["title"]})
            self.lst.addItem(it)

        self.lst.itemDoubleClicked.connect(lambda _item: self.accept())
        lay.addWidget(self.lst, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._on_accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _on_accept(self) -> None:
        if not self.lst.selectedItems():
            QMessageBox.information(self, "Selection", "Please select at least one document.")
            return
        self.accept()

    def selected_docs(self) -> list[dict[str, str]]:
        return [it.data(Qt.ItemDataRole.UserRole) for it in self.lst.selectedItems()]


class PdfMakerDialog(QDialog):
    """Merge 1..N vault documents or disk images/PDFs into a compressed, numbered PDF in Vault."""

    def __init__(
        self,
        db: Database,
        customer: dict[str, Any],
        on_saved: Callable[[], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.customer = customer
        self.on_saved = on_saved

        self.setWindowTitle(f"Make / Merge PDF — {customer['customer_code']} • {customer['name']}")
        self.resize(780, 640)
        _ensure_studio_qss(self)
        self._build_ui()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel("📄 Merge Images & PDFs into a Single Compressed PDF")
        hdr.setStyleSheet("font-size: 15px; font-weight: 800; color: #38BDF8;")
        lay.addWidget(hdr)

        # Source buttons
        src_bar = QHBoxLayout()
        btn_vault = AnimatedButton("+ Add Vault Doc", glow_color="#0EA5E9")
        btn_vault.setProperty("accent", "cyan")
        btn_disk = AnimatedButton("+ Browse Files...", glow_color="#6366F1")
        btn_disk.setProperty("accent", "primary")
        btn_vault.clicked.connect(self._add_from_vault)
        btn_disk.clicked.connect(self._browse_files)
        src_bar.addWidget(btn_vault)
        src_bar.addWidget(btn_disk)
        src_bar.addStretch()
        lay.addLayout(src_bar)

        # Reorder list + side controls
        mid = QHBoxLayout()
        self.lst_items = QListWidget()
        self.lst_items.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        mid.addWidget(self.lst_items, 1)

        ctrl = QVBoxLayout()
        ctrl.setSpacing(6)
        btn_up = AnimatedButton("⬆ Move Up", glow_color="#38BDF8")
        btn_down = AnimatedButton("⬇ Move Down", glow_color="#38BDF8")
        btn_rot = AnimatedButton("↻ Rotate 90°", glow_color="#818CF8")
        btn_rem = AnimatedButton("Remove", glow_color="#F43F5E")
        btn_rem.setProperty("accent", "danger")

        btn_up.clicked.connect(self._move_up)
        btn_down.clicked.connect(self._move_down)
        btn_rot.clicked.connect(self._rotate_selected)
        btn_rem.clicked.connect(self._remove_selected)

        for b in (btn_up, btn_down, btn_rot, btn_rem):
            ctrl.addWidget(b)
        ctrl.addStretch()
        mid.addLayout(ctrl)
        lay.addLayout(mid, 1)

        # PDF Options
        grp_opts = QGroupBox("PDF Output & Compression Options")
        form = QFormLayout(grp_opts)

        self.ed_title = QLineEdit("Merged Document")
        self.ed_title.setPlaceholderText("Enter output document title...")

        self.cb_category = QComboBox()
        self.cb_category.setEditable(True)
        self.cb_category.addItems(DEFAULT_DOC_CHECKLIST + ["Application Form", "Receipt", "Other"])
        self.cb_category.setCurrentText("Application Form")

        self.chk_page_nums = QCheckBox('Add Page Numbers ("Page X of Y")')
        self.sp_margin = QSpinBox()
        self.sp_margin.setRange(0, 150)
        self.sp_margin.setValue(24)
        self.sp_margin.setSuffix(" px")

        kb_box = QHBoxLayout()
        self.chk_target_kb = QCheckBox("Exact Max Size (KB)")
        self.sp_target_kb = QSpinBox()
        self.sp_target_kb.setRange(20, 20000)
        self.sp_target_kb.setValue(200)
        self.sp_target_kb.setSuffix(" KB")
        self.sp_target_kb.setEnabled(False)
        self.chk_target_kb.toggled.connect(self.sp_target_kb.setEnabled)
        kb_box.addWidget(self.chk_target_kb)
        kb_box.addWidget(self.sp_target_kb)

        for kb in (100, 200, 300, 500, 1024):
            pb = QPushButton(f"{kb}KB")
            pb.clicked.connect(lambda _=False, val=kb: self._apply_kb_preset(val))
            kb_box.addWidget(pb)
        kb_box.addStretch()

        form.addRow("Output Title *:", self.ed_title)
        form.addRow("Category:", self.cb_category)
        form.addRow("Margins (px):", self.sp_margin)
        form.addRow("Footer:", self.chk_page_nums)
        form.addRow("Target Size:", kb_box)
        lay.addWidget(grp_opts)

        # Footer buttons
        bot = QHBoxLayout()
        bot.addStretch()
        btn_build = AnimatedButton("💾 Build & Save PDF to Vault", glow_color="#10B981")
        btn_build.setProperty("accent", "emerald")
        btn_cancel = AnimatedButton("Cancel", glow_color="#64748B")
        btn_build.clicked.connect(self._build_and_save)
        btn_cancel.clicked.connect(self.reject)
        bot.addWidget(btn_build)
        bot.addWidget(btn_cancel)
        lay.addLayout(bot)

    def _apply_kb_preset(self, kb: int) -> None:
        self.chk_target_kb.setChecked(True)
        self.sp_target_kb.setValue(kb)

    def _append_item(self, path: str, label: str) -> None:
        it = QListWidgetItem()
        it.setData(Qt.ItemDataRole.UserRole, {"path": path, "label": label, "rot": 0})
        self.lst_items.addItem(it)
        self._refresh_item_labels()

    def _refresh_item_labels(self) -> None:
        for i in range(self.lst_items.count()):
            it = self.lst_items.item(i)
            d = it.data(Qt.ItemDataRole.UserRole)
            rot = int(d.get("rot", 0)) % 360
            rot_txt = f"  [↻ {rot}°]" if rot else ""
            ext = Path(d["path"]).suffix.upper().lstrip(".") or "FILE"
            it.setText(f"{i + 1}. {d['label']}  ({ext}){rot_txt}")

    def _add_from_vault(self) -> None:
        dlg = _VaultDocPickerDialog(self.db, int(self.customer["id"]), pdf_only=False, multi_select=True, parent=self)
        if dlg.exec():
            for d in dlg.selected_docs():
                self._append_item(d["path"], d["title"])

    def _browse_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Images or PDFs to Merge",
            str(Path.home()),
            "Documents & Images (*.pdf *.jpg *.jpeg *.png *.webp *.tif *.tiff *.bmp);;All Files (*)",
        )
        for p in paths:
            self._append_item(p, Path(p).name)

    def _move_up(self) -> None:
        row = self.lst_items.currentRow()
        if row <= 0:
            return
        it = self.lst_items.takeItem(row)
        self.lst_items.insertItem(row - 1, it)
        self.lst_items.setCurrentRow(row - 1)
        self._refresh_item_labels()

    def _move_down(self) -> None:
        row = self.lst_items.currentRow()
        if row < 0 or row >= self.lst_items.count() - 1:
            return
        it = self.lst_items.takeItem(row)
        self.lst_items.insertItem(row + 1, it)
        self.lst_items.setCurrentRow(row + 1)
        self._refresh_item_labels()

    def _rotate_selected(self) -> None:
        row = self.lst_items.currentRow()
        if row < 0:
            return
        it = self.lst_items.item(row)
        d = dict(it.data(Qt.ItemDataRole.UserRole))
        d["rot"] = (int(d.get("rot", 0)) + 90) % 360
        it.setData(Qt.ItemDataRole.UserRole, d)
        self._refresh_item_labels()

    def _remove_selected(self) -> None:
        row = self.lst_items.currentRow()
        if row >= 0:
            self.lst_items.takeItem(row)
            self._refresh_item_labels()

    def _build_and_save(self) -> None:
        if self.lst_items.count() == 0:
            QMessageBox.warning(self, "No Files", "Please add at least 1 file from the Vault or disk.")
            return
        title = self.ed_title.text().strip()
        if not title:
            QMessageBox.warning(self, "Validation", "Please enter an Output Title.")
            return

        file_paths: list[str] = []
        rotations: list[int] = []
        for i in range(self.lst_items.count()):
            d = self.lst_items.item(i).data(Qt.ItemDataRole.UserRole)
            file_paths.append(d["path"])
            rotations.append(int(d.get("rot", 0)))

        target_kb = int(self.sp_target_kb.value()) if self.chk_target_kb.isChecked() else 0
        try:
            res = build_merged_pdf(
                file_paths=file_paths,
                rotations=rotations,
                target_kb=target_kb,
                add_page_numbers=self.chk_page_nums.isChecked(),
                margin_px=int(self.sp_margin.value()),
            )
            category = self.cb_category.currentText().strip() or "Other"
            doc = self.db.create_document(
                customer_id=int(self.customer["id"]),
                title=title,
                category=category,
                file_path="",
                original_name=f"{sanitize_filename(title)}.pdf",
                file_format="PDF",
                size_bytes=res.size_bytes,
                width=res.width,
                height=res.height,
                notes=res.summary,
            )
            dest = save_new_version_file(
                self.db.vault_dir,
                self.customer["customer_code"],
                doc["id"],
                1,
                title,
                res,
            )
            with self.db._connect() as conn:
                conn.execute(
                    "UPDATE document_versions SET file_path = ? WHERE document_id = ? AND version_num = 1",
                    (str(dest), doc["id"]),
                )
        except Exception as exc:
            QMessageBox.critical(self, "Merge PDF Failed", str(exc))
            return

        if self.on_saved:
            self.on_saved()
        QMessageBox.information(self, "PDF Saved", f"Saved '{title}' to Vault!\n\n{res.summary}")
        self.accept()


class PdfToolkitDialog(QDialog):
    """Split/Extract pages from PDFs and Unlock/Lock password-protected PDFs."""

    def __init__(
        self,
        db: Database,
        customer: dict[str, Any],
        initial_pdf_path: str = "",
        initial_tab: int = 0,
        on_saved: Callable[[], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.customer = customer
        self.on_saved = on_saved

        self.setWindowTitle(f"PDF Toolkit — {customer['customer_code']} • {customer['name']}")
        self.resize(700, 470)
        _ensure_studio_qss(self)
        self._build_ui()

        if initial_pdf_path and os.path.isfile(initial_pdf_path):
            self._set_split_pdf(initial_pdf_path)
            self._set_sec_pdf(initial_pdf_path)

        self.tabs.setCurrentIndex(1 if int(initial_tab) == 1 else 0)
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel("🧰 PDF Toolkit — Split, Extract Pages & Unlock / Lock PDFs")
        hdr.setStyleSheet("font-size: 15px; font-weight: 800; color: #38BDF8;")
        lay.addWidget(hdr)

        self.tabs = QTabWidget()

        # --- Tab 0: Split / Extract ---
        t_split = QWidget()
        slay = QVBoxLayout(t_split)
        slay.setSpacing(10)

        s_form = QFormLayout()
        self.ed_split_pdf = QLineEdit()
        self.ed_split_pdf.setPlaceholderText("Choose a PDF from Vault or disk...")
        self.ed_split_pdf.editingFinished.connect(lambda: self._inspect_split_pdf(self.ed_split_pdf.text().strip()))
        btn_s_vault = AnimatedButton("Vault PDF...", glow_color="#0EA5E9")
        btn_s_browse = AnimatedButton("Browse...", glow_color="#6366F1")
        btn_s_vault.clicked.connect(lambda: self._pick_vault_pdf(for_split=True))
        btn_s_browse.clicked.connect(lambda: self._browse_pdf(for_split=True))
        s_pick = QHBoxLayout()
        s_pick.addWidget(self.ed_split_pdf, 1)
        s_pick.addWidget(btn_s_vault)
        s_pick.addWidget(btn_s_browse)

        self.lbl_page_count = QLabel("No PDF selected")
        self.lbl_page_count.setStyleSheet("color: #38BDF8; font-weight: 700;")

        range_row = QHBoxLayout()
        self.sp_start = QSpinBox()
        self.sp_start.setRange(1, 1)
        self.sp_end = QSpinBox()
        self.sp_end.setRange(1, 1)
        self.sp_start.valueChanged.connect(self._sync_range_bounds)
        range_row.addWidget(QLabel("Start Page:"))
        range_row.addWidget(self.sp_start)
        range_row.addSpacing(12)
        range_row.addWidget(QLabel("End Page:"))
        range_row.addWidget(self.sp_end)
        range_row.addStretch()

        self.ed_split_title = QLineEdit()
        self.ed_split_title.setPlaceholderText("Title prefix for output in Vault")

        s_form.addRow("Source PDF *:", s_pick)
        s_form.addRow("Page Count:", self.lbl_page_count)
        s_form.addRow("Page Range:", range_row)
        s_form.addRow("Output Title:", self.ed_split_title)
        slay.addLayout(s_form)

        s_btns = QHBoxLayout()
        btn_save_range = AnimatedButton("✂ Save Range as New PDF in Vault", glow_color="#10B981")
        btn_save_range.setProperty("accent", "emerald")
        btn_extract_jpg = AnimatedButton("🖼 Extract Pages as JPEG Images into Vault", glow_color="#0EA5E9")
        btn_extract_jpg.setProperty("accent", "cyan")
        btn_save_range.clicked.connect(self._run_split_pdf)
        btn_extract_jpg.clicked.connect(self._run_extract_jpegs)
        s_btns.addWidget(btn_save_range)
        s_btns.addWidget(btn_extract_jpg)
        slay.addLayout(s_btns)
        slay.addStretch()
        self.tabs.addTab(t_split, "Split / Extract")

        # --- Tab 1: Unlock / Lock PDF ---
        t_sec = QWidget()
        klay = QVBoxLayout(t_sec)
        klay.setSpacing(10)

        k_form = QFormLayout()
        self.ed_sec_pdf = QLineEdit()
        self.ed_sec_pdf.setPlaceholderText("Choose a PDF (e.g. E-Aadhaar, Bank Statement)...")
        btn_k_vault = AnimatedButton("Vault PDF...", glow_color="#0EA5E9")
        btn_k_browse = AnimatedButton("Browse...", glow_color="#6366F1")
        btn_k_vault.clicked.connect(lambda: self._pick_vault_pdf(for_split=False))
        btn_k_browse.clicked.connect(lambda: self._browse_pdf(for_split=False))
        k_pick = QHBoxLayout()
        k_pick.addWidget(self.ed_sec_pdf, 1)
        k_pick.addWidget(btn_k_vault)
        k_pick.addWidget(btn_k_browse)

        pw_row = QHBoxLayout()
        self.ed_password = QLineEdit()
        self.ed_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_password.setPlaceholderText("Enter PDF password (e.g. E-Aadhaar PIN / DOB)...")
        self.chk_show_pw = QCheckBox("Show")
        self.chk_show_pw.toggled.connect(
            lambda checked: self.ed_password.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        pw_row.addWidget(self.ed_password, 1)
        pw_row.addWidget(self.chk_show_pw)

        self.ed_sec_title = QLineEdit()
        self.ed_sec_title.setPlaceholderText("Output document title (for Vault)")

        self.chk_save_vault = QCheckBox("Save output directly into Customer Vault (uncheck to export to disk)")
        self.chk_save_vault.setChecked(True)

        k_form.addRow("Source PDF *:", k_pick)
        k_form.addRow("Password *:", pw_row)
        k_form.addRow("Output Title:", self.ed_sec_title)
        k_form.addRow("Destination:", self.chk_save_vault)
        klay.addLayout(k_form)

        k_btns = QHBoxLayout()
        btn_unlock = AnimatedButton("🔓 Unlock Protected PDF (E-Aadhaar/Bank)", glow_color="#10B981")
        btn_unlock.setProperty("accent", "emerald")
        btn_lock = AnimatedButton("🔒 Lock PDF with Password", glow_color="#6366F1")
        btn_lock.setProperty("accent", "primary")
        btn_unlock.clicked.connect(self._run_unlock_pdf)
        btn_lock.clicked.connect(self._run_lock_pdf)
        k_btns.addWidget(btn_unlock)
        k_btns.addWidget(btn_lock)
        klay.addLayout(k_btns)
        klay.addStretch()
        self.tabs.addTab(t_sec, "Unlock / Lock PDF")

        lay.addWidget(self.tabs, 1)

        bot = QHBoxLayout()
        bot.addStretch()
        btn_close = AnimatedButton("Close", glow_color="#64748B")
        btn_close.clicked.connect(self.accept)
        bot.addWidget(btn_close)
        lay.addLayout(bot)

    def _pick_vault_pdf(self, for_split: bool) -> None:
        dlg = _VaultDocPickerDialog(self.db, int(self.customer["id"]), pdf_only=True, multi_select=False, parent=self)
        if dlg.exec():
            docs = dlg.selected_docs()
            if docs:
                if for_split:
                    self._set_split_pdf(docs[0]["path"])
                else:
                    self._set_sec_pdf(docs[0]["path"])

    def _browse_pdf(self, for_split: bool) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select PDF File", str(Path.home()), "PDF Files (*.pdf);;All Files (*)"
        )
        if path:
            if for_split:
                self._set_split_pdf(path)
            else:
                self._set_sec_pdf(path)

    def _set_split_pdf(self, path: str) -> None:
        self.ed_split_pdf.setText(path)
        if not self.ed_split_title.text().strip():
            self.ed_split_title.setText(Path(path).stem.replace("_", " "))
        self._inspect_split_pdf(path)

    def _set_sec_pdf(self, path: str) -> None:
        self.ed_sec_pdf.setText(path)
        if not self.ed_sec_title.text().strip():
            self.ed_sec_title.setText(Path(path).stem.replace("_", " "))

    def _inspect_split_pdf(self, path: str) -> None:
        if not path or not os.path.isfile(path):
            self.lbl_page_count.setText("No PDF selected")
            return
        try:
            total = get_pdf_page_count(path)
            self.lbl_page_count.setText(f"{total} page{'s' if total != 1 else ''}")
            self.sp_start.setRange(1, total)
            self.sp_end.setRange(1, total)
            self.sp_start.setValue(1)
            self.sp_end.setValue(total)
        except ValueError as exc:
            self.lbl_page_count.setText(f"Locked / Encrypted ({exc})")
        except Exception as exc:
            self.lbl_page_count.setText(f"Error: {exc}")

    def _sync_range_bounds(self, val: int) -> None:
        if self.sp_end.value() < val:
            self.sp_end.setValue(val)

    def _run_split_pdf(self) -> None:
        src = self.ed_split_pdf.text().strip()
        if not src or not os.path.isfile(src):
            QMessageBox.warning(self, "Validation", "Please select a valid PDF file.")
            return
        start_p = int(self.sp_start.value())
        end_p = int(self.sp_end.value())
        if end_p < start_p:
            QMessageBox.warning(self, "Invalid Range", "End Page must be >= Start Page.")
            return

        base_title = self.ed_split_title.text().strip() or Path(src).stem.replace("_", " ")
        out_title = f"{base_title} (p{start_p}-{end_p})"
        try:
            with tempfile.TemporaryDirectory(prefix="cdesk_split_") as tmp:
                out_pdf = Path(tmp) / f"{sanitize_filename(out_title)}.pdf"
                split_pdf_pages(src, start_p, end_p, str(out_pdf))
                import_file_to_vault(
                    self.db,
                    self.customer,
                    str(out_pdf),
                    title=out_title,
                    category="Other",
                    notes=f"Split pages {start_p}-{end_p} from {Path(src).name}",
                )
        except Exception as exc:
            QMessageBox.critical(self, "Split Failed", str(exc))
            return

        if self.on_saved:
            self.on_saved()
        QMessageBox.information(self, "Saved", f"Saved '{out_title}' into Customer Vault.")

    def _run_extract_jpegs(self) -> None:
        src = self.ed_split_pdf.text().strip()
        if not src or not os.path.isfile(src):
            QMessageBox.warning(self, "Validation", "Please select a valid PDF file.")
            return
        start_p = int(self.sp_start.value())
        end_p = int(self.sp_end.value())
        if end_p < start_p:
            QMessageBox.warning(self, "Invalid Range", "End Page must be >= Start Page.")
            return

        base_title = self.ed_split_title.text().strip() or Path(src).stem.replace("_", " ")
        pages = list(range(start_p, end_p + 1))
        try:
            with tempfile.TemporaryDirectory(prefix="cdesk_extract_") as tmp:
                img_paths = extract_pdf_pages_as_images(src, pages, tmp, fmt="JPEG")
                for p_num, img_p in zip(pages, img_paths):
                    import_file_to_vault(
                        self.db,
                        self.customer,
                        img_p,
                        title=f"{base_title} Page {p_num}",
                        category="Other",
                        notes=f"Extracted page {p_num} from {Path(src).name}",
                    )
        except Exception as exc:
            QMessageBox.critical(self, "Extract Failed", str(exc))
            return

        if self.on_saved:
            self.on_saved()
        QMessageBox.information(
            self, "Extracted", f"Extracted {len(pages)} JPEG image(s) into Customer Vault."
        )

    def _run_unlock_pdf(self) -> None:
        self._process_security_pdf(unlock=True)

    def _run_lock_pdf(self) -> None:
        self._process_security_pdf(unlock=False)

    def _process_security_pdf(self, unlock: bool) -> None:
        src = self.ed_sec_pdf.text().strip()
        if not src or not os.path.isfile(src):
            QMessageBox.warning(self, "Validation", "Please select a valid PDF file.")
            return
        pw = self.ed_password.text()
        if not pw:
            QMessageBox.warning(self, "Password Required", "Please enter the PDF password.")
            return

        suffix = "Unlocked" if unlock else "Locked"
        base_title = self.ed_sec_title.text().strip() or Path(src).stem.replace("_", " ")
        out_title = f"{base_title} ({suffix})"
        save_to_vault = self.chk_save_vault.isChecked()

        export_dest = ""
        if not save_to_vault:
            default_name = f"{sanitize_filename(out_title)}.pdf"
            export_dest, _ = QFileDialog.getSaveFileName(
                self, f"Save {suffix} PDF", str(Path.home() / default_name), "PDF Files (*.pdf)"
            )
            if not export_dest:
                return

        try:
            with tempfile.TemporaryDirectory(prefix="cdesk_pdfsec_") as tmp:
                tmp_out = str(Path(tmp) / f"{sanitize_filename(out_title)}.pdf")
                if unlock:
                    unlock_pdf(src, pw, tmp_out)
                else:
                    lock_pdf(src, pw, pw, tmp_out)

                if save_to_vault:
                    import_file_to_vault(
                        self.db,
                        self.customer,
                        tmp_out,
                        title=out_title,
                        category="Other",
                        notes=f"{suffix} PDF from {Path(src).name}",
                    )
                else:
                    Path(export_dest).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(tmp_out, export_dest)
        except Exception as exc:
            QMessageBox.critical(self, f"{suffix} PDF Failed", str(exc))
            return

        if save_to_vault:
            if self.on_saved:
                self.on_saved()
            QMessageBox.information(self, f"PDF {suffix}", f"Saved '{out_title}' into Customer Vault.")
        else:
            QMessageBox.information(self, f"PDF {suffix}", f"Exported {suffix.lower()} PDF to:\n{export_dest}")


class WifiQrUploadDialog(QDialog):
    """Start ephemeral LAN HTTP server + scannable QR code to receive files from phone into Vault."""

    filesReceived = Signal(list)

    def __init__(
        self,
        db: Database,
        customer: dict[str, Any],
        on_files_added: Callable[[], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.customer = customer
        self.on_files_added = on_files_added
        self._closed = False
        self._imported_paths: set[str] = set()
        self._staging_dir = Path(tempfile.mkdtemp(prefix="cdesk_wifi_"))

        self.setWindowTitle(f"Wi-Fi QR Mobile Upload — {customer['customer_code']} • {customer['name']}")
        self.resize(620, 560)
        _ensure_studio_qss(self)

        self.filesReceived.connect(self._on_files_received)
        self.server = WifiUploadServer(
            staging_dir=self._staging_dir,
            on_files_received=self._emit_from_server,
            title="Customer Desk Mobile Upload",
            customer_label=f"{customer['customer_code']} • {customer['name']}",
        )

        self._build_ui()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel(f"📱 Scan QR from Phone to Upload Directly to {self.customer['name']}'s Vault")
        hdr.setStyleSheet("font-size: 14px; font-weight: 800; color: #10B981;")
        hdr.setWordWrap(True)
        lay.addWidget(hdr)

        top = QHBoxLayout()
        top.setSpacing(14)

        qr_frame = QFrame()
        qr_frame.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 2px solid #38BDF8; border-radius: 12px; padding: 8px; }"
        )
        apply_glow_shadow(qr_frame, "#38BDF8", blur=18, alpha=65)
        qrlay = QVBoxLayout(qr_frame)
        qr_im = render_qr_image(self.server.url, box_size=6, border=3)
        lbl_qr = QLabel()
        lbl_qr.setPixmap(_pil_to_qpixmap(qr_im))
        lbl_qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_qr.setStyleSheet("background: transparent; border: none;")
        qrlay.addWidget(lbl_qr)
        top.addWidget(qr_frame)

        info_lay = QVBoxLayout()
        lbl_inst = QLabel(
            "1. Connect phone & PC to the same Wi-Fi / Hotspot.\n"
            "2. Scan the QR code with your phone camera (or open the URL below).\n"
            "3. Select photos/PDFs on your phone and tap Upload — files auto-save to Vault!"
        )
        lbl_inst.setWordWrap(True)
        lbl_inst.setStyleSheet("color: #CBD5E1; line-height: 1.4;")
        info_lay.addWidget(lbl_inst)

        url_row = QHBoxLayout()
        self.ed_url = QLineEdit(self.server.url)
        self.ed_url.setReadOnly(True)
        btn_copy = AnimatedButton("📋 Copy URL", glow_color="#38BDF8")
        btn_copy.setProperty("accent", "cyan")
        btn_copy.clicked.connect(self._copy_url)
        url_row.addWidget(self.ed_url, 1)
        url_row.addWidget(btn_copy)
        info_lay.addLayout(url_row)

        self.lbl_count = QLabel("Waiting for mobile uploads...")
        self.lbl_count.setStyleSheet("color: #38BDF8; font-weight: 700;")
        info_lay.addWidget(self.lbl_count)
        info_lay.addStretch()

        top.addLayout(info_lay, 1)
        lay.addLayout(top)

        grp = QGroupBox("Received & Imported Files")
        glay = QVBoxLayout(grp)
        self.lst_received = QListWidget()
        glay.addWidget(self.lst_received)
        lay.addWidget(grp, 1)

        bot = QHBoxLayout()
        bot.addStretch()
        btn_done = AnimatedButton("Done & Stop Server", glow_color="#6366F1")
        btn_done.setProperty("accent", "primary")
        btn_done.clicked.connect(self.accept)
        bot.addWidget(btn_done)
        lay.addLayout(bot)

    def _copy_url(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.server.url)
        self.lbl_count.setText("URL copied to clipboard! Waiting for mobile uploads...")

    def _emit_from_server(self, paths: list[str]) -> None:
        if not self._closed:
            self.filesReceived.emit(list(paths))

    def _on_files_received(self, paths: list[str]) -> None:
        if self._closed:
            return
        added = 0
        for p in paths:
            if not p or p in self._imported_paths or not os.path.isfile(p):
                continue
            try:
                doc = import_file_to_vault(
                    self.db,
                    self.customer,
                    p,
                    title=Path(p).stem.replace("_", " "),
                    category="Other",
                    notes="Uploaded via Wi-Fi QR",
                )
                self._imported_paths.add(p)
                self.lst_received.addItem(f"✓ {doc['title']} ({Path(p).name})")
                added += 1
            except Exception as exc:
                self.lst_received.addItem(f"✗ Failed {Path(p).name}: {exc}")

        if added:
            self.lbl_count.setText(f"Received & imported {len(self._imported_paths)} file(s) into Vault!")
            if self.on_files_added:
                self.on_files_added()

    def _stop_server(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.server.stop()
        except Exception:
            pass
        shutil.rmtree(self._staging_dir, ignore_errors=True)

    def accept(self) -> None:
        self._stop_server()
        super().accept()

    def reject(self) -> None:
        self._stop_server()
        super().reject()

    def closeEvent(self, event) -> None:
        self._stop_server()
        super().closeEvent(event)


class TrashRestoreDialog(QDialog):
    """View soft-deleted customer documents and Restore or Permanently Purge them."""

    def __init__(
        self,
        db: Database,
        customer_id: int,
        on_changed: Callable[[], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.customer_id = customer_id
        self.on_changed = on_changed

        cust = self.db.get_customer(customer_id)
        label = f"{cust['customer_code']} • {cust['name']}" if cust else f"Customer #{customer_id}"
        self.setWindowTitle(f"Document Trash — {label}")
        self.resize(840, 460)
        _ensure_studio_qss(self)
        self._build_ui()
        self.refresh_trash()
        animate_window_entrance(self, duration=170)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel("🗑 Trashed Documents — Restore to Vault or Purge Permanently")
        hdr.setStyleSheet("font-size: 14px; font-weight: 800; color: #F43F5E;")
        lay.addWidget(hdr)

        self.tbl_trash = QTableWidget(0, 6)
        self.tbl_trash.setAlternatingRowColors(True)
        self.tbl_trash.setHorizontalHeaderLabels(
            ["Title", "Category", "Format", "Size", "Deleted At", "Actions"]
        )
        self.tbl_trash.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl_trash.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_trash.verticalHeader().setDefaultSectionSize(42)
        self.tbl_trash.verticalHeader().setVisible(False)
        self.tbl_trash.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_trash.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        lay.addWidget(self.tbl_trash, 1)

        bot = QHBoxLayout()
        self.lbl_status = QLabel("Ready.")
        self.lbl_status.setStyleSheet("color: #94A3B8;")
        btn_close = AnimatedButton("Close", glow_color="#6366F1")
        btn_close.clicked.connect(self.accept)
        bot.addWidget(self.lbl_status, 1)
        bot.addWidget(btn_close)
        lay.addLayout(bot)

    def refresh_trash(self) -> None:
        rows = self.db.list_trashed_documents(self.customer_id)
        self.tbl_trash.setRowCount(0)
        for r, d in enumerate(rows):
            self.tbl_trash.insertRow(r)
            self.tbl_trash.setItem(r, 0, QTableWidgetItem(d["title"]))
            self.tbl_trash.setItem(r, 1, QTableWidgetItem(d["category"]))
            self.tbl_trash.setItem(r, 2, QTableWidgetItem(d.get("latest_format") or ""))
            kb = round((d.get("latest_size") or 0) / 1024.0, 1)
            self.tbl_trash.setItem(r, 3, QTableWidgetItem(f"{kb} KB"))
            self.tbl_trash.setItem(r, 4, QTableWidgetItem(d.get("deleted_at") or ""))

            act = QWidget()
            alay = QHBoxLayout(act)
            alay.setContentsMargins(2, 2, 2, 2)
            alay.setSpacing(6)
            b_rest = QPushButton("♻ Restore")
            b_rest.setProperty("accent", "emerald")
            b_purge = QPushButton("🔥 Purge Permanently")
            b_purge.setProperty("accent", "danger")
            b_rest.clicked.connect(lambda _=False, did=d["id"], t=d["title"]: self._restore_doc(did, t))
            b_purge.clicked.connect(lambda _=False, did=d["id"], t=d["title"]: self._purge_doc(did, t))
            alay.addWidget(b_rest)
            alay.addWidget(b_purge)
            self.tbl_trash.setCellWidget(r, 5, act)

        self.lbl_status.setText(f"{len(rows)} trashed document(s).")

    def _restore_doc(self, doc_id: int, title: str) -> None:
        self.db.restore_document(doc_id)
        self.refresh_trash()
        self.lbl_status.setText(f"Restored '{title}' back to Vault.")
        if self.on_changed:
            self.on_changed()

    def _purge_doc(self, doc_id: int, title: str) -> None:
        ans = QMessageBox.question(
            self,
            "Purge Permanently",
            f"Permanently delete '{title}' and all saved versions from disk?\nThis cannot be undone.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        for p in self.db.delete_document(doc_id):
            try:
                if p and os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass
        self.refresh_trash()
        self.lbl_status.setText(f"Permanently purged '{title}'.")
        if self.on_changed:
            self.on_changed()
