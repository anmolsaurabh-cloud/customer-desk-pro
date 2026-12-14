"""Built-in High-Graphics Document Preview Menu for Images & Multi-Page PDFs."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
)

from doc_engine import apply_image_edits, is_pdf, load_editable_image, render_pdf_pages_to_images
from ui_theme import AnimatedButton, animate_window_entrance, apply_glow_shadow


def _pil_to_qpixmap(im: Image.Image) -> QPixmap:
    rgba = im.convert("RGBA")
    qim = QImage(rgba.tobytes("raw", "RGBA"), rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qim.copy())


class DocumentPreviewDialog(QDialog):
    """Built-in preview viewer with zoom, PDF page navigation, rotate preview, Copy Path, Studio & Print."""

    def __init__(
        self,
        file_path: str,
        title: str = "Document Preview",
        version_label: str = "",
        on_open_studio: Callable[[], None] | None = None,
        on_print: Callable[[str], None] | None = None,
        on_open_external: Callable[[str], None] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.file_path = file_path
        self.doc_title = title
        self.version_label = version_label
        self.on_open_studio = on_open_studio
        self.on_print = on_print
        self.on_open_external = on_open_external

        self._pages: list[Image.Image] = []
        self._page_idx = 0
        self._zoom = 1.0
        self._fit_mode = True
        self._view_rot = 0

        ver_part = f" ({version_label})" if version_label else ""
        self.setWindowTitle(f"Preview — {title}{ver_part}")
        self.resize(980, 740)
        self._build_ui()
        self._load_file()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        # Header Strip
        hdr = QFrame()
        hdr.setStyleSheet(
            "QFrame { background-color: #111B30; border: 1px solid #263B63; border-radius: 11px; }"
        )
        apply_glow_shadow(hdr, "#38BDF8", blur=18, alpha=45)
        hlay = QHBoxLayout(hdr)
        hlay.setContentsMargins(12, 8, 12, 8)
        hlay.setSpacing(8)

        self.lbl_meta = QLabel(self.doc_title)
        self.lbl_meta.setStyleSheet("font-weight: 700; color: #F8FAFC; background: transparent; border: none;")
        hlay.addWidget(self.lbl_meta, 1)

        self.sp_page = QSpinBox()
        self.sp_page.setPrefix("Page ")
        self.sp_page.setMinimum(1)
        self.sp_page.setMaximum(1)
        self.sp_page.setVisible(False)
        self.sp_page.valueChanged.connect(self._on_page_changed)
        hlay.addWidget(self.sp_page)

        btn_z_out = AnimatedButton("➖", glow_color="#38BDF8")
        btn_fit = AnimatedButton("Fit", glow_color="#38BDF8")
        btn_z_in = AnimatedButton("➕", glow_color="#38BDF8")
        btn_rot = AnimatedButton("↻ Rotate", glow_color="#818CF8")
        btn_z_out.clicked.connect(lambda: self._adjust_zoom(0.82))
        btn_fit.clicked.connect(self._reset_fit)
        btn_z_in.clicked.connect(lambda: self._adjust_zoom(1.22))
        btn_rot.clicked.connect(self._rotate_preview)

        for b in (btn_z_out, btn_fit, btn_z_in, btn_rot):
            hlay.addWidget(b)
        lay.addWidget(hdr)

        # Scrollable Preview Surface
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setStyleSheet(
            "QScrollArea { background-color: #070B14; border: 1px solid #1E2D4A; border-radius: 12px; }"
        )
        self.lbl_img = QLabel("Loading preview...")
        self.lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_img.setStyleSheet("background-color: #070B14; padding: 14px;")
        self.scroll.setWidget(self.lbl_img)
        lay.addWidget(self.scroll, 1)

        # Bottom Actions
        bot = QHBoxLayout()
        bot.setSpacing(8)
        self.lbl_path = QLabel(self.file_path)
        self.lbl_path.setStyleSheet("color: #94A3B8; font-size: 11px;")
        self.lbl_path.setWordWrap(True)

        btn_copy = AnimatedButton("📋 Copy Path", glow_color="#0EA5E9")
        btn_copy.setProperty("accent", "cyan")
        btn_copy.clicked.connect(self._copy_path)

        btn_studio = AnimatedButton("✨ Edit / Rename in Studio", glow_color="#6366F1")
        btn_studio.setProperty("accent", "primary")
        btn_studio.setVisible(self.on_open_studio is not None)
        btn_studio.clicked.connect(self._trigger_studio)

        btn_print = AnimatedButton("🖨 Print", glow_color="#10B981")
        btn_print.setVisible(self.on_print is not None)
        btn_print.clicked.connect(lambda: self.on_print(self.file_path) if self.on_print else None)

        btn_ext = AnimatedButton("External App", glow_color="#38BDF8")
        btn_ext.setVisible(self.on_open_external is not None)
        btn_ext.clicked.connect(lambda: self.on_open_external(self.file_path) if self.on_open_external else None)

        btn_close = AnimatedButton("Close", glow_color="#6366F1")
        btn_close.clicked.connect(self.accept)

        bot.addWidget(self.lbl_path, 1)
        bot.addWidget(btn_copy)
        bot.addWidget(btn_studio)
        bot.addWidget(btn_print)
        bot.addWidget(btn_ext)
        bot.addWidget(btn_close)
        lay.addLayout(bot)

    def _load_file(self) -> None:
        if not self.file_path or not os.path.isfile(self.file_path):
            self.lbl_img.setText("File not found on disk.")
            return
        try:
            if is_pdf(self.file_path):
                self._pages = render_pdf_pages_to_images(self.file_path, dpi=160, max_pages=30)
                self.sp_page.blockSignals(True)
                self.sp_page.setMaximum(max(1, len(self._pages)))
                self.sp_page.setValue(1)
                self.sp_page.setVisible(len(self._pages) > 1)
                self.sp_page.blockSignals(False)
            else:
                self._pages = [load_editable_image(self.file_path)]
                self.sp_page.setVisible(False)
        except Exception as exc:
            self.lbl_img.setText(f"Could not render preview:\n{exc}")
            return

        self._render_current()

    def _current_image(self) -> Image.Image | None:
        if not self._pages:
            return None
        im = self._pages[min(self._page_idx, len(self._pages) - 1)]
        if self._view_rot % 360:
            im = apply_image_edits(im, rotate_deg=self._view_rot)
        return im

    def _render_current(self) -> None:
        im = self._current_image()
        if im is None:
            return
        pix = _pil_to_qpixmap(im)
        kb = round(Path(self.file_path).stat().st_size / 1024.0, 1)
        ver_txt = f" • {self.version_label}" if self.version_label else ""
        pg_txt = f" • Page {self._page_idx + 1}/{len(self._pages)}" if len(self._pages) > 1 else ""
        self.lbl_meta.setText(f"👁 {self.doc_title}{ver_txt}  —  {im.width}×{im.height} px • {kb} KB{pg_txt}")

        if self._fit_mode:
            vp = self.scroll.viewport().size()
            tw = max(320, vp.width() - 36)
            th = max(260, vp.height() - 36)
            scaled = pix.scaled(tw, th, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        else:
            nw = max(64, int(pix.width() * self._zoom))
            nh = max(64, int(pix.height() * self._zoom))
            scaled = pix.scaled(nw, nh, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.lbl_img.setPixmap(scaled)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fit_mode and self._pages:
            self._render_current()

    def _on_page_changed(self, page_num: int) -> None:
        self._page_idx = max(0, page_num - 1)
        self._render_current()

    def _adjust_zoom(self, factor: float) -> None:
        self._fit_mode = False
        self._zoom = max(0.15, min(4.0, self._zoom * factor))
        self._render_current()

    def _reset_fit(self) -> None:
        self._fit_mode = True
        self._zoom = 1.0
        self._render_current()

    def _rotate_preview(self) -> None:
        self._view_rot = (self._view_rot + 90) % 360
        self._render_current()

    def _copy_path(self) -> None:
        QApplication.clipboard().setText(self.file_path)
        QMessageBox.information(self, "Copied", f"File path copied to clipboard:\n{self.file_path}")

    def _trigger_studio(self) -> None:
        self.accept()
        if self.on_open_studio:
            self.on_open_studio()
