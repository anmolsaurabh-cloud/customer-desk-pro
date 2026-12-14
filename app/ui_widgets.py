"""Reusable dialogs and printer/scanner/desktop integration helpers for Customer Desk v2."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image
from PySide6.QtCore import QDate, QThread, Qt, Signal
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from db import DEFAULT_DOC_CHECKLIST, PAYMENT_MODES, SERVICE_TEMPLATES, TASK_STATUSES, today_iso
from doc_engine import is_pdf, load_editable_image, render_pdf_pages_to_images
from pdf_toolkit_engine import build_merged_pdf
from ui_theme import make_avatar_pixmap


def open_file_native(path: str) -> None:
    if not path or not os.path.exists(path):
        return
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _print_via_qt_dialog(path: str, parent=None) -> bool:
    """Cross-platform Qt print dialog (works with any Windows/macOS/Linux printer driver)."""
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter

    pages = render_pdf_pages_to_images(path, dpi=200, max_pages=50) if is_pdf(path) else [load_editable_image(path)]
    if not pages:
        return False

    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    dlg = QPrintDialog(printer, parent)
    dlg.setWindowTitle(f"Print — {Path(path).name}")
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return True

    painter = QPainter(printer)
    if not painter.isActive():
        return False
    try:
        page_rect = painter.viewport()
        for idx, im in enumerate(pages):
            if idx > 0:
                printer.newPage()
            rgba = im.convert("RGBA")
            qim = QImage(rgba.tobytes("raw", "RGBA"), rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
            pix = QPixmap.fromImage(qim)
            scaled = pix.scaled(page_rect.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            ox = (page_rect.width() - scaled.width()) // 2
            oy = (page_rect.height() - scaled.height()) // 2
            painter.drawPixmap(ox, oy, scaled)
    finally:
        painter.end()
    return True


def print_file_native(path: str, parent=None) -> None:
    if not path or not os.path.exists(path):
        QMessageBox.warning(parent, "Print", "File not found on disk.")
        return
    if sys.platform != "win32":
        canon_panel = "/usr/bin/canon-g2010-control-panel"
        if os.path.exists(canon_panel):
            subprocess.Popen([canon_panel, "--preview", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        if shutil.which("lp"):
            res = subprocess.run(["lp", path], capture_output=True, text=True)
            if res.returncode == 0:
                QMessageBox.information(parent, "Print Sent", res.stdout.strip() or "Job sent to default CUPS printer.")
            else:
                QMessageBox.warning(parent, "Print Error", res.stderr.strip() or "Failed to send print job.")
            return
    try:
        if _print_via_qt_dialog(path, parent=parent):
            return
    except Exception as exc:
        if sys.platform == "win32":
            try:
                os.startfile(path, "print")  # type: ignore[attr-defined]
                return
            except Exception:
                pass
        QMessageBox.warning(parent, "Print Error", str(exc))
        return
    open_file_native(path)


class CameraCaptureDialog(QDialog):
    """Live Webcam Passport Photo Capture using QtMultimedia (graceful fallback if no webcam)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("📷 Live Webcam Photo Capture")
        self.resize(560, 480)
        self.captured_path: str = ""
        self._camera = None
        self._capture = None
        self._session = None

        lay = QVBoxLayout(self)
        self.lbl_info = QLabel("Initializing camera...")
        lay.addWidget(self.lbl_info)

        self._video_holder = QVBoxLayout()
        lay.addLayout(self._video_holder, 1)

        btns = QHBoxLayout()
        self.btn_snap = QPushButton("📸 Capture Photo")
        self.btn_snap.setProperty("accent", "emerald")
        self.btn_snap.setEnabled(False)
        btn_cancel = QPushButton("Cancel")
        self.btn_snap.clicked.connect(self._snap)
        btn_cancel.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(self.btn_snap)
        btns.addWidget(btn_cancel)
        lay.addLayout(btns)

        self._init_camera()

    def _init_camera(self) -> None:
        try:
            from PySide6.QtMultimedia import QCamera, QImageCapture, QMediaCaptureSession, QMediaDevices
            from PySide6.QtMultimediaWidgets import QVideoWidget

            cams = QMediaDevices.videoInputs()
            if not cams:
                self.lbl_info.setText("No webcam detected. Connect a USB camera or use Upload Photo instead.")
                return
            vw = QVideoWidget()
            self._video_holder.addWidget(vw, 1)
            self._camera = QCamera(cams[0])
            self._capture = QImageCapture()
            self._session = QMediaCaptureSession()
            self._session.setCamera(self._camera)
            self._session.setImageCapture(self._capture)
            self._session.setVideoOutput(vw)
            self._capture.imageCaptured.connect(self._on_captured)
            self._camera.start()
            self.lbl_info.setText(f"Live camera: {cams[0].description()}")
            self.btn_snap.setEnabled(True)
        except Exception as exc:
            self.lbl_info.setText(f"Webcam unavailable: {exc}")

    def _snap(self) -> None:
        if self._capture is not None:
            self._capture.capture()

    def _on_captured(self, _req_id: int, qimage) -> None:
        fd, tmp_jpg = tempfile.mkstemp(prefix="cdesk_cam_", suffix=".jpg")
        os.close(fd)
        qimage.save(tmp_jpg, "JPEG", 95)
        self.captured_path = tmp_jpg
        self._stop_camera()
        self.accept()

    def _stop_camera(self) -> None:
        if self._camera is not None:
            try:
                self._camera.stop()
            except Exception:
                pass

    def closeEvent(self, event) -> None:
        self._stop_camera()
        super().closeEvent(event)

    def reject(self) -> None:
        self._stop_camera()
        super().reject()


class CustomerDialog(QDialog):
    def __init__(self, initial: dict[str, Any] | None = None, prefill_name: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Customer Profile" if initial else "New Customer Profile")
        self.resize(500, 420)
        self._photo_path = initial.get("photo_path", "") if initial else ""

        lay = QVBoxLayout(self)

        photo_row = QHBoxLayout()
        self.lbl_photo = QLabel()
        self.lbl_photo.setFixedSize(72, 72)
        btn_photo = QPushButton("Upload / Change Photo...")
        btn_webcam = QPushButton("📷 Webcam")
        btn_webcam.setProperty("accent", "cyan")
        btn_clear_photo = QPushButton("Clear")
        btn_photo.clicked.connect(self._choose_photo)
        btn_webcam.clicked.connect(self._capture_webcam)
        btn_clear_photo.clicked.connect(self._clear_photo)
        photo_row.addWidget(self.lbl_photo)
        photo_row.addWidget(btn_photo)
        photo_row.addWidget(btn_webcam)
        photo_row.addWidget(btn_clear_photo)
        photo_row.addStretch()
        lay.addLayout(photo_row)

        form = QFormLayout()
        self.ed_name = QLineEdit(initial["name"] if initial else prefill_name)
        self.ed_phone = QLineEdit(initial["phone"] if initial else "")
        self.ed_email = QLineEdit(initial["email"] if initial else "")
        self.ed_address = QLineEdit(initial["address"] if initial else "")
        self.ed_notes = QTextEdit(initial["notes"] if initial else "")
        self.ed_notes.setMaximumHeight(80)

        self.ed_name.textChanged.connect(lambda _t: self._refresh_photo_preview())
        form.addRow("Full Name *:", self.ed_name)
        form.addRow("Mobile Number:", self.ed_phone)
        form.addRow("Email ID:", self.ed_email)
        form.addRow("Address:", self.ed_address)
        form.addRow("Notes:", self.ed_notes)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self._refresh_photo_preview()

    def _refresh_photo_preview(self) -> None:
        self.lbl_photo.setPixmap(make_avatar_pixmap(self.ed_name.text().strip() or "Customer", self._photo_path, 72))

    def _choose_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Customer Photo",
            str(Path.home()),
            "Images (*.jpg *.jpeg *.png *.webp *.bmp);;All Files (*)",
        )
        if path:
            self._photo_path = path
            self._refresh_photo_preview()

    def _capture_webcam(self) -> None:
        dlg = CameraCaptureDialog(parent=self)
        if dlg.exec() and dlg.captured_path:
            self._photo_path = dlg.captured_path
            self._refresh_photo_preview()

    def _clear_photo(self) -> None:
        self._photo_path = ""
        self._refresh_photo_preview()

    def _accept(self) -> None:
        if not self.ed_name.text().strip():
            QMessageBox.warning(self, "Validation", "Customer name is required.")
            return
        self.accept()

    def values(self) -> dict[str, str]:
        return {
            "name": self.ed_name.text().strip(),
            "phone": self.ed_phone.text().strip(),
            "email": self.ed_email.text().strip(),
            "address": self.ed_address.text().strip(),
            "notes": self.ed_notes.toPlainText().strip(),
            "photo_path": self._photo_path,
        }


class AddDocumentDialog(QDialog):
    """Supports adding 1 or multiple files into the customer vault at once."""

    def __init__(self, default_category: str = "Aadhaar Card", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Document(s) to Customer Vault")
        self.resize(520, 270)
        self._selected_files: list[str] = []

        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.ed_files = QLineEdit()
        self.ed_files.setPlaceholderText("Select 1 or multiple document files...")
        btn_browse = QPushButton("Browse Files...")
        btn_browse.setProperty("accent", "cyan")
        btn_browse.clicked.connect(self._browse)
        frow = QHBoxLayout()
        frow.addWidget(self.ed_files, 1)
        frow.addWidget(btn_browse)

        self.cb_category = QComboBox()
        self.cb_category.setEditable(True)
        self.cb_category.addItems(DEFAULT_DOC_CHECKLIST + ["Application Form", "Receipt", "Other"])
        self.cb_category.setCurrentText(default_category)

        self.ed_title = QLineEdit()
        self.ed_title.setPlaceholderText("Auto-filled from filename (or custom title)")
        self.ed_notes = QLineEdit()

        self.chk_expiry = QCheckBox("Set Document Expiry Date")
        self.dt_expiry = QDateEdit()
        self.dt_expiry.setCalendarPopup(True)
        self.dt_expiry.setDisplayFormat("yyyy-MM-dd")
        self.dt_expiry.setDate(QDate.currentDate().addYears(1))
        self.dt_expiry.setEnabled(False)
        self.chk_expiry.toggled.connect(self.dt_expiry.setEnabled)

        form.addRow("Select File(s) *:", frow)
        form.addRow("Category:", self.cb_category)
        form.addRow("Title (for single file):", self.ed_title)
        form.addRow(self.chk_expiry, self.dt_expiry)
        form.addRow("Notes:", self.ed_notes)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _browse(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select One or Multiple Customer Documents",
            str(Path.home()),
            "Documents & Images (*.pdf *.jpg *.jpeg *.png *.webp *.tif *.tiff *.bmp);;All Files (*)",
        )
        if paths:
            self._selected_files = paths
            if len(paths) == 1:
                self.ed_files.setText(paths[0])
                if not self.ed_title.text().strip():
                    self.ed_title.setText(Path(paths[0]).stem.replace("_", " "))
            else:
                self.ed_files.setText(f"{len(paths)} files selected: " + ", ".join(Path(p).name for p in paths[:3]))

    def _accept(self) -> None:
        if not self._selected_files:
            raw = self.ed_files.text().strip()
            if raw and os.path.isfile(raw):
                self._selected_files = [raw]
        valid = [p for p in self._selected_files if os.path.isfile(p)]
        if not valid:
            QMessageBox.warning(self, "Validation", "Please choose at least one valid file.")
            return
        self._selected_files = valid
        self.accept()

    def values(self) -> dict[str, Any]:
        return {
            "file_paths": self._selected_files,
            "category": self.cb_category.currentText().strip() or "Other",
            "title": self.ed_title.text().strip(),
            "notes": self.ed_notes.text().strip(),
            "expiry_date": self.dt_expiry.date().toString("yyyy-MM-dd") if self.chk_expiry.isChecked() else "",
        }


class EditDocumentDialog(QDialog):
    def __init__(self, doc: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Edit Document Info — {doc['title']}")
        self.resize(460, 260)
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.ed_title = QLineEdit(doc["title"])
        self.cb_category = QComboBox()
        self.cb_category.setEditable(True)
        self.cb_category.addItems(DEFAULT_DOC_CHECKLIST + ["Application Form", "Receipt", "Other"])
        self.cb_category.setCurrentText(doc["category"])
        self.ed_notes = QLineEdit(doc.get("notes", ""))

        exp = (doc.get("expiry_date") or "").strip()
        self.chk_expiry = QCheckBox("Set Expiry / Validity Date")
        self.dt_expiry = QDateEdit()
        self.dt_expiry.setCalendarPopup(True)
        self.dt_expiry.setDisplayFormat("yyyy-MM-dd")
        if exp:
            qd = QDate.fromString(exp[:10], "yyyy-MM-dd")
            self.dt_expiry.setDate(qd if qd.isValid() else QDate.currentDate().addYears(1))
            self.chk_expiry.setChecked(True)
            self.dt_expiry.setEnabled(True)
        else:
            self.dt_expiry.setDate(QDate.currentDate().addYears(1))
            self.chk_expiry.setChecked(False)
            self.dt_expiry.setEnabled(False)
        self.chk_expiry.toggled.connect(self.dt_expiry.setEnabled)

        form.addRow("Document Title *:", self.ed_title)
        form.addRow("Category:", self.cb_category)
        form.addRow(self.chk_expiry, self.dt_expiry)
        form.addRow("Notes:", self.ed_notes)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _accept(self) -> None:
        if not self.ed_title.text().strip():
            QMessageBox.warning(self, "Validation", "Document title cannot be empty.")
            return
        self.accept()

    def values(self) -> dict[str, str]:
        return {
            "title": self.ed_title.text().strip(),
            "category": self.cb_category.currentText().strip() or "Other",
            "notes": self.ed_notes.text().strip(),
            "expiry_date": self.dt_expiry.date().toString("yyyy-MM-dd") if self.chk_expiry.isChecked() else "",
        }


class TaskDialog(QDialog):
    def __init__(self, initial: dict[str, Any] | None = None, available_doc_cats: set[str] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Task" if initial else "Add Task (With Service Presets & Ref Tracker)")
        self.resize(520, 480)
        self._available_cats = {c.lower() for c in (available_doc_cats or set())}
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.cb_template = QComboBox()
        self.cb_template.addItems(list(SERVICE_TEMPLATES.keys()))
        self.cb_template.currentTextChanged.connect(self._apply_template)
        self.lbl_req_docs = QLabel("")
        self.lbl_req_docs.setWordWrap(True)
        self.lbl_req_docs.setStyleSheet("color: #FCD34D; font-size: 11px;")

        self.ed_title = QLineEdit(initial["title"] if initial else "")
        self.ed_title.setPlaceholderText("e.g. PAN Card Correction / Scholarship Form")

        self.cb_cat = QComboBox()
        self.cb_cat.setEditable(True)
        self.cb_cat.addItems(
            ["Form Filling", "PAN / Aadhaar Service", "Certificate Apply", "Print & Scan", "Photo & Resize", "General"]
        )
        if initial:
            self.cb_cat.setCurrentText(initial["category"])

        self.cb_status = QComboBox()
        self.cb_status.addItems(TASK_STATUSES)
        if initial and initial["status"] in TASK_STATUSES:
            self.cb_status.setCurrentText(initial["status"])

        self.sp_fee = QDoubleSpinBox()
        self.sp_fee.setRange(0.0, 1000000.0)
        self.sp_fee.setPrefix("₹ ")
        self.sp_fee.setDecimals(2)
        self.sp_fee.setValue(float(initial["fee_amount"]) if initial else 0.0)

        self.sp_discount = QDoubleSpinBox()
        self.sp_discount.setRange(0.0, 1000000.0)
        self.sp_discount.setPrefix("₹ ")
        self.sp_discount.setDecimals(2)
        self.sp_discount.setValue(float(initial.get("discount_amount", 0.0)) if initial else 0.0)

        self.dt_due = QDateEdit()
        self.dt_due.setCalendarPopup(True)
        self.dt_due.setDisplayFormat("yyyy-MM-dd")
        due_str = initial["due_date"] if initial and initial.get("due_date") else today_iso()
        qd = QDate.fromString(due_str[:10], "yyyy-MM-dd")
        self.dt_due.setDate(qd if qd.isValid() else QDate.currentDate())

        self.ed_portal = QLineEdit(initial.get("portal_name", "") if initial else "")
        self.ed_portal.setPlaceholderText("e.g. NSDL / RTPS / Parivahan / Passport Seva")

        self.ed_ref = QLineEdit(initial.get("ref_number", "") if initial else "")
        self.ed_ref.setPlaceholderText("Acknowledgement / Application Reference No.")
        btn_copy_ref = QPushButton("📋 Copy")
        btn_copy_ref.clicked.connect(lambda: QApplication.clipboard().setText(self.ed_ref.text().strip()) if self.ed_ref.text().strip() else None)
        ref_row = QHBoxLayout()
        ref_row.addWidget(self.ed_ref, 1)
        ref_row.addWidget(btn_copy_ref)

        self.ed_notes = QTextEdit(initial["notes"] if initial else "")
        self.ed_notes.setMaximumHeight(72)

        if not initial:
            form.addRow("Service Preset:", self.cb_template)
            form.addRow("", self.lbl_req_docs)
        form.addRow("Task Title *:", self.ed_title)
        form.addRow("Service Type:", self.cb_cat)
        form.addRow("Status:", self.cb_status)
        form.addRow("Total Fee (₹):", self.sp_fee)
        form.addRow("Discount (₹):", self.sp_discount)
        form.addRow("Due Date:", self.dt_due)
        form.addRow("Portal Name:", self.ed_portal)
        form.addRow("App / Ref No.:", ref_row)
        form.addRow("Notes:", self.ed_notes)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _apply_template(self, tpl_name: str) -> None:
        tpl = SERVICE_TEMPLATES.get(tpl_name)
        if not tpl:
            return
        if tpl_name != "Custom / General":
            self.ed_title.setText(tpl_name)
        self.cb_cat.setCurrentText(tpl["category"])
        self.sp_fee.setValue(float(tpl["fee"]))
        self.dt_due.setDate(QDate.currentDate().addDays(int(tpl["due_days"])))
        self.ed_portal.setText(tpl.get("portal", ""))
        reqs = tpl.get("docs", [])
        if reqs:
            missing = [d for d in reqs if d.lower() not in self._available_cats]
            if missing and self._available_cats:
                self.lbl_req_docs.setText("Required Docs: " + ", ".join(reqs) + "  |  Missing: " + ", ".join(missing))
            else:
                self.lbl_req_docs.setText("Required Docs: " + ", ".join(reqs))
        else:
            self.lbl_req_docs.setText("")

    def _accept(self) -> None:
        if not self.ed_title.text().strip():
            QMessageBox.warning(self, "Validation", "Task title is required.")
            return
        self.accept()

    def values(self) -> dict[str, Any]:
        return {
            "title": self.ed_title.text().strip(),
            "category": self.cb_cat.currentText().strip() or "General",
            "status": self.cb_status.currentText(),
            "fee_amount": float(self.sp_fee.value()),
            "discount_amount": float(self.sp_discount.value()),
            "due_date": self.dt_due.date().toString("yyyy-MM-dd"),
            "portal_name": self.ed_portal.text().strip(),
            "ref_number": self.ed_ref.text().strip(),
            "notes": self.ed_notes.toPlainText().strip(),
        }


class PaymentDialog(QDialog):
    def __init__(self, tasks: list[dict[str, Any]], preselect_task_id: int | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Record Payment (Paise) with Date & Discount")
        self.resize(460, 300)
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.dt_paid = QDateEdit()
        self.dt_paid.setCalendarPopup(True)
        self.dt_paid.setDisplayFormat("yyyy-MM-dd")
        self.dt_paid.setDate(QDate.currentDate())

        self.sp_amount = QDoubleSpinBox()
        self.sp_amount.setRange(0.0, 1000000.0)
        self.sp_amount.setPrefix("₹ ")
        self.sp_amount.setDecimals(2)
        self.sp_amount.setValue(50.0)

        self.sp_discount = QDoubleSpinBox()
        self.sp_discount.setRange(0.0, 1000000.0)
        self.sp_discount.setPrefix("₹ ")
        self.sp_discount.setDecimals(2)
        self.sp_discount.setValue(0.0)

        self.cb_mode = QComboBox()
        self.cb_mode.addItems(PAYMENT_MODES)

        self.cb_task = QComboBox()
        self.cb_task.addItem("General / Account Payment", None)
        for t in tasks:
            net_fee = max(0.0, float(t["fee_amount"]) - float(t.get("discount_amount", 0.0)))
            bal = max(0.0, net_fee - float(t.get("paid_for_task", 0.0)))
            self.cb_task.addItem(f"{t['title']} (Net ₹{net_fee:.0f}, Due ₹{bal:.0f})", t["id"])
            if preselect_task_id is not None and t["id"] == preselect_task_id:
                self.cb_task.setCurrentIndex(self.cb_task.count() - 1)
                if bal > 0:
                    self.sp_amount.setValue(bal)

        self.ed_note = QLineEdit()
        self.ed_note.setPlaceholderText("e.g. Cash / PhonePe / Advance / Final settlement")

        form.addRow("Payment Date *:", self.dt_paid)
        form.addRow("Amount Received (₹):", self.sp_amount)
        form.addRow("Discount Given (₹):", self.sp_discount)
        form.addRow("Payment Mode:", self.cb_mode)
        form.addRow("Linked Task:", self.cb_task)
        form.addRow("Note:", self.ed_note)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _accept(self) -> None:
        if self.sp_amount.value() <= 0 and self.sp_discount.value() <= 0:
            QMessageBox.warning(self, "Validation", "Amount or Discount must be greater than 0.")
            return
        self.accept()

    def values(self) -> dict[str, Any]:
        return {
            "amount": float(self.sp_amount.value()),
            "discount": float(self.sp_discount.value()),
            "mode": self.cb_mode.currentText(),
            "task_id": self.cb_task.currentData(),
            "note": self.ed_note.text().strip(),
            "paid_date": self.dt_paid.date().toString("yyyy-MM-dd"),
        }


class _ScanWorker(QThread):
    finishedOk = Signal(str)
    failed = Signal(str)

    def __init__(self, dpi: int, mode: str, out_jpg: str) -> None:
        super().__init__()
        self.dpi = dpi
        self.mode = mode
        self.out_jpg = out_jpg

    def run(self) -> None:
        try:
            if sys.platform == "win32":
                self._run_windows_wia()
                return
            if not shutil.which("scanimage"):
                self.failed.emit("scanimage (SANE) not found on this system.")
                return
            with tempfile.TemporaryDirectory(prefix="cdesk_scan_") as tmp:
                pnm = Path(tmp) / "scan.pnm"
                cmd = ["scanimage", "--resolution", str(self.dpi), "--mode", self.mode, "--format=pnm", "-o", str(pnm)]
                res = subprocess.run(cmd, capture_output=True, text=True)
                if res.returncode != 0 or not pnm.is_file():
                    self.failed.emit(res.stderr.strip() or "Scanner failed or not connected.")
                    return
                with Image.open(pnm) as im:
                    im.convert("RGB").save(self.out_jpg, format="JPEG", quality=92)
            self.finishedOk.emit(self.out_jpg)
        except Exception as exc:
            self.failed.emit(str(exc))

    def _run_windows_wia(self) -> None:
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if not ps:
            self.failed.emit("PowerShell not found for Windows WIA scanning.")
            return
        with tempfile.TemporaryDirectory(prefix="cdesk_wia_") as tmp:
            raw_out = str(Path(tmp) / "wia_scan.bmp")
            intent = 2 if self.mode.lower().startswith("gray") else 1
            script = (
                "$ErrorActionPreference='Stop';"
                "$dlg=New-Object -ComObject WIA.CommonDialog;"
                f"$img=$dlg.ShowAcquireImage(1,{intent},65536,'{{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}}',$false,$true,$false);"
                "if($img -eq $null){throw 'Scan cancelled or no scanner found.'};"
                f"$img.SaveFile('{raw_out.replace(chr(39), chr(39)*2)}')"
            )
            res = subprocess.run([ps, "-NoProfile", "-Command", script], capture_output=True, text=True)
            if res.returncode != 0 or not os.path.isfile(raw_out):
                self.failed.emit((res.stderr or res.stdout).strip() or "Windows WIA scanner failed or cancelled.")
                return
            with Image.open(raw_out) as im:
                im.convert("RGB").save(self.out_jpg, format="JPEG", quality=92)
            self.finishedOk.emit(self.out_jpg)


class ScanDocumentDialog(QDialog):
    """Single-Page Scan OR Multi-Page Batch Scanner -> 1 Compressed PDF."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("🖨 Scan Document (Single or Multi-Page Batch PDF)")
        self.resize(500, 420)
        self.scanned_path: str = ""
        self._batch_pages: list[str] = []
        self._worker: _ScanWorker | None = None
        self._batch_mode = False

        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.cb_category = QComboBox()
        self.cb_category.setEditable(True)
        self.cb_category.addItems(DEFAULT_DOC_CHECKLIST + ["Other"])

        self.ed_title = QLineEdit("Scanned Document")
        self.cb_dpi = QComboBox()
        self.cb_dpi.addItems(["150", "300", "600"])
        self.cb_dpi.setCurrentText("300")
        self.cb_mode = QComboBox()
        self.cb_mode.addItems(["Color", "Gray"])

        form.addRow("Category:", self.cb_category)
        form.addRow("Title:", self.ed_title)
        form.addRow("DPI:", self.cb_dpi)
        form.addRow("Color Mode:", self.cb_mode)
        lay.addLayout(form)

        self.tabs = QTabWidget()

        # Tab 0: Single Scan
        t_single = QWidget()
        slay = QVBoxLayout(t_single)
        self.lbl_status = QLabel("Place document on flatbed and click Start Single Scan.")
        slay.addWidget(self.lbl_status)
        self.btn_scan = QPushButton("🖨 Start Single Scan")
        self.btn_scan.setProperty("accent", "primary")
        self.btn_scan.clicked.connect(lambda: self._start_scan(batch=False))
        slay.addWidget(self.btn_scan)
        slay.addStretch()
        self.tabs.addTab(t_single, "Single Page")

        # Tab 1: Batch Multi-Page PDF
        t_batch = QWidget()
        blay = QVBoxLayout(t_batch)
        self.lst_pages = QListWidget()
        blay.addWidget(self.lst_pages, 1)

        kb_row = QHBoxLayout()
        self.chk_batch_kb = QCheckBox("Compress PDF under (KB):")
        self.sp_batch_kb = QSpinBox()
        self.sp_batch_kb.setRange(20, 20000)
        self.sp_batch_kb.setValue(300)
        self.sp_batch_kb.setEnabled(False)
        self.chk_batch_kb.toggled.connect(self.sp_batch_kb.setEnabled)
        kb_row.addWidget(self.chk_batch_kb)
        kb_row.addWidget(self.sp_batch_kb)
        blay.addLayout(kb_row)

        b_btns = QHBoxLayout()
        self.btn_scan_next = QPushButton("+ Scan Next Page")
        self.btn_scan_next.setProperty("accent", "cyan")
        self.btn_save_batch = QPushButton("💾 Save All as 1 PDF")
        self.btn_save_batch.setProperty("accent", "emerald")
        self.btn_save_batch.setEnabled(False)
        self.btn_scan_next.clicked.connect(lambda: self._start_scan(batch=True))
        self.btn_save_batch.clicked.connect(self._finish_batch_pdf)
        b_btns.addWidget(self.btn_scan_next)
        b_btns.addWidget(self.btn_save_batch)
        blay.addLayout(b_btns)
        self.tabs.addTab(t_batch, "Batch Multi-Page -> PDF")

        lay.addWidget(self.tabs, 1)

        btns = QHBoxLayout()
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(self.btn_cancel)
        lay.addLayout(btns)

    def _start_scan(self, batch: bool) -> None:
        self._batch_mode = batch
        self.btn_scan.setEnabled(False)
        self.btn_scan_next.setEnabled(False)
        self.lbl_status.setText("Scanning via SANE... please wait.")
        fd, tmp_jpg = tempfile.mkstemp(prefix="cdesk_scan_", suffix=".jpg")
        os.close(fd)
        self._worker = _ScanWorker(int(self.cb_dpi.currentText()), self.cb_mode.currentText(), tmp_jpg)
        self._worker.finishedOk.connect(self._on_done)
        self._worker.failed.connect(self._on_err)
        self._worker.start()

    def _on_done(self, path: str) -> None:
        self.btn_scan.setEnabled(True)
        self.btn_scan_next.setEnabled(True)
        if not self._batch_mode:
            self.scanned_path = path
            self.accept()
            return
        self._batch_pages.append(path)
        self.lst_pages.addItem(f"Page {len(self._batch_pages)}: {Path(path).name}")
        self.btn_save_batch.setEnabled(True)
        self.lbl_status.setText(f"Scanned page {len(self._batch_pages)}.")

    def _finish_batch_pdf(self) -> None:
        if not self._batch_pages:
            return
        try:
            target_kb = self.sp_batch_kb.value() if self.chk_batch_kb.isChecked() else 0
            res = build_merged_pdf(self._batch_pages, target_kb=target_kb, add_page_numbers=True)
            fd, out_pdf = tempfile.mkstemp(prefix="cdesk_batch_", suffix=".pdf")
            os.close(fd)
            Path(out_pdf).write_bytes(res.data)
            self.scanned_path = out_pdf
            self.accept()
        except Exception as exc:
            QMessageBox.warning(self, "Batch PDF Error", str(exc))

    def _on_err(self, msg: str) -> None:
        self.btn_scan.setEnabled(True)
        self.btn_scan_next.setEnabled(True)
        self.lbl_status.setText(f"Scan error: {msg}")
        QMessageBox.warning(self, "Scan Failed", msg)

    def values(self) -> dict[str, str]:
        return {
            "file_path": self.scanned_path,
            "category": self.cb_category.currentText().strip() or "Other",
            "title": self.ed_title.text().strip() or "Scanned Document",
        }
