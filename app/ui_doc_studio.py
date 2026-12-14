"""4-Tab High-Graphics Document Studio: Crop/Rotate/Flip, 4-Corner Straighten, Enhance, Stick/Passport/Paper-Saver Sheets, Stamp/Watermark, Rename & Target KB."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from db import Database
from doc_engine import (
    FORMAT_EXTENSIONS,
    SUPPORTED_OUTPUT_FORMATS,
    TransformResult,
    apply_image_edits,
    compose_smart_id_card_stick,
    compose_stick_image,
    encode_composed_image,
    is_pdf,
    load_editable_image,
    render_pdf_pages_to_images,
    save_new_version_file,
)
from image_lab_engine import (
    apply_watermark_and_stamp,
    compose_paper_saver_sheet,
    compose_passport_sheet,
    enhance_document_image,
    warp_perspective,
)
from ui_crop_canvas import ASPECT_PRESETS, MODE_CORNERS, MODE_CROP, MODE_STAMP, CropCanvasWidget
from ui_doc_preview import DocumentPreviewDialog
from ui_theme import AnimatedButton, animate_window_entrance

_WM_COLORS = {
    "Navy Blue": (30, 64, 175),
    "Slate Gray": (71, 85, 105),
    "Crimson Red": (185, 28, 28),
    "Emerald": (5, 150, 105),
}


class DocStudioDialog(QDialog):
    """Edit any document/version with 4-corner straighten, CamScanner enhance, sheets, stamp/watermark, rename & target KB."""

    def __init__(
        self,
        db: Database,
        customer: dict,
        document_id: int,
        open_fn: Callable[[str], None],
        print_fn: Callable[[str], None],
        start_stick_mode: bool = False,
        initial_version_num: int | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.customer = customer
        self.document_id = document_id
        self.open_fn = open_fn
        self.print_fn = print_fn

        self.doc = self.db.get_document(document_id)
        if not self.doc or not self.doc["versions"]:
            raise ValueError("Document has no versions.")

        self.active_ver = self.doc["versions"][0]
        if initial_version_num is not None:
            for v in self.doc["versions"]:
                if int(v["version_num"]) == int(initial_version_num):
                    self.active_ver = v
                    break

        self.rotate_deg = 0
        self.flip_h = False
        self.flip_v = False
        self.page_index = 0
        self.base_image: Image.Image | None = None
        self.stuck_preview_image: Image.Image | None = None
        self.last_preview_result: TransformResult | None = None
        self._stick_updating = False

        self.setWindowTitle(f"Document Studio — {self.doc['title']} ({customer['customer_code']})")
        self.resize(1340, 860)
        self._build_ui()
        self._reload_versions()
        self._load_customer_stick_candidates()
        self._load_signature_candidates()
        self._load_version_into_canvas(self.active_ver)

        if start_stick_mode:
            self.right_tabs.setCurrentIndex(1)
            self.grp_stick.setChecked(True)
            self._preview_stick_on_canvas()
        else:
            self.right_tabs.setCurrentIndex(3)
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setSpacing(12)

        # ---- Left Panel: Canvas + Geometry / 4-Corner Straighten Toolbars ----
        left = QVBoxLayout()
        left.setSpacing(6)

        toolbar = QHBoxLayout()
        btn_rot_l = QPushButton("↺ 90° L")
        btn_rot_r = QPushButton("↻ 90° R")
        btn_rot_180 = QPushButton("⟳ 180°")
        btn_flip_h = QPushButton("⇄ Flip H")
        btn_flip_v = QPushButton("⇅ Flip V")
        btn_clear_crop = QPushButton("Clear Crop")

        self.cb_aspect = QComboBox()
        for k in ASPECT_PRESETS:
            self.cb_aspect.addItem(k)

        self.sp_page = QSpinBox()
        self.sp_page.setPrefix("PDF Page ")
        self.sp_page.setMinimum(1)
        self.sp_page.setMaximum(1)
        self.sp_page.setVisible(False)

        btn_rot_l.clicked.connect(lambda: self._rotate(-90))
        btn_rot_r.clicked.connect(lambda: self._rotate(90))
        btn_rot_180.clicked.connect(lambda: self._rotate(180))
        btn_flip_h.clicked.connect(self._toggle_flip_h)
        btn_flip_v.clicked.connect(self._toggle_flip_v)
        btn_clear_crop.clicked.connect(lambda: self.canvas.clear_crop())
        self.cb_aspect.currentTextChanged.connect(self._on_aspect_changed)
        self.sp_page.valueChanged.connect(self._on_page_changed)

        for b in (btn_rot_l, btn_rot_r, btn_rot_180, btn_flip_h, btn_flip_v):
            toolbar.addWidget(b)
        toolbar.addWidget(self.cb_aspect)
        toolbar.addWidget(btn_clear_crop)
        toolbar.addWidget(self.sp_page)
        toolbar.addStretch()

        # Straighten sub-bar
        straight_bar = QHBoxLayout()
        self.btn_corners_mode = QPushButton("📐 4-Corner Straighten")
        self.btn_corners_mode.setCheckable(True)
        self.btn_corners_mode.toggled.connect(self._toggle_corners_mode)
        self.btn_apply_corners = AnimatedButton("Apply Straighten", glow_color="#F59E0B")
        self.btn_apply_corners.setProperty("accent", "primary")
        self.btn_apply_corners.setVisible(False)
        self.btn_apply_corners.clicked.connect(self._apply_perspective_straighten)
        self.btn_reset_corners = QPushButton("Reset Corners")
        self.btn_reset_corners.setVisible(False)
        self.btn_reset_corners.clicked.connect(lambda: self.canvas.reset_corners())

        straight_bar.addWidget(self.btn_corners_mode)
        straight_bar.addWidget(self.btn_apply_corners)
        straight_bar.addWidget(self.btn_reset_corners)
        straight_bar.addStretch()

        self.canvas = CropCanvasWidget()
        self.canvas.cropChanged.connect(self._on_crop_changed)
        self.canvas.stampMoved.connect(self._on_stamp_canvas_moved)

        self.lbl_canvas_info = QLabel("Drag on image to select crop area.")
        left.addLayout(toolbar)
        left.addLayout(straight_bar)
        left.addWidget(self.canvas, 1)
        left.addWidget(self.lbl_canvas_info)
        root.addLayout(left, 3)

        # ---- Right Panel: 4-Tab QTabWidget ----
        right = QVBoxLayout()
        right.setSpacing(8)
        self.right_tabs = QTabWidget()

        self.right_tabs.addTab(self._build_enhance_tab(), "✨ Enhance")
        self.right_tabs.addTab(self._build_stick_sheets_tab(), "🪪 Stick / Sheets")
        self.right_tabs.addTab(self._build_stamp_tab(), "✒ Stamp / Watermark")
        self.right_tabs.addTab(self._build_save_tab(), "💾 Save / Target KB")

        right.addWidget(self.right_tabs, 1)
        root.addLayout(right, 2)

    # ---------------- Tab 1: CamScanner Enhance ----------------

    def _build_enhance_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        grp = QGroupBox("CamScanner-Style Document Enhancer")
        form = QFormLayout(grp)

        self.cb_enh_mode = QComboBox()
        self.cb_enh_mode.addItem("Original (No Filter)", "original")
        self.cb_enh_mode.addItem("Magic Color (Vibrant Scan)", "magic_color")
        self.cb_enh_mode.addItem("Crisp B&W Document Scan", "bw_scan")
        self.cb_enh_mode.addItem("Clean Grayscale Doc", "gray_doc")

        self.chk_remove_shadow = QCheckBox("Remove Uneven Phone Shadow")

        self.sl_bright = QSlider(Qt.Orientation.Horizontal)
        self.sl_bright.setRange(50, 180)
        self.sl_bright.setValue(100)
        self.lbl_bright = QLabel("1.00")
        self.sl_bright.valueChanged.connect(lambda v: self.lbl_bright.setText(f"{v/100:.2f}"))

        self.sl_contrast = QSlider(Qt.Orientation.Horizontal)
        self.sl_contrast.setRange(50, 200)
        self.sl_contrast.setValue(100)
        self.lbl_contrast = QLabel("1.00")
        self.sl_contrast.valueChanged.connect(lambda v: self.lbl_contrast.setText(f"{v/100:.2f}"))

        self.sl_sharp = QSlider(Qt.Orientation.Horizontal)
        self.sl_sharp.setRange(50, 250)
        self.sl_sharp.setValue(100)
        self.lbl_sharp = QLabel("1.00")
        self.sl_sharp.valueChanged.connect(lambda v: self.lbl_sharp.setText(f"{v/100:.2f}"))

        def _row(sl, lbl):
            r = QHBoxLayout()
            r.addWidget(sl, 1)
            r.addWidget(lbl)
            return r

        form.addRow("Enhance Preset:", self.cb_enh_mode)
        form.addRow("", self.chk_remove_shadow)
        form.addRow("Brightness:", _row(self.sl_bright, self.lbl_bright))
        form.addRow("Contrast:", _row(self.sl_contrast, self.lbl_contrast))
        form.addRow("Sharpness:", _row(self.sl_sharp, self.lbl_sharp))
        lay.addWidget(grp)

        btns = QHBoxLayout()
        b_prev = AnimatedButton("👁 Preview Enhance on Canvas", glow_color="#0EA5E9")
        b_prev.setProperty("accent", "cyan")
        b_reset = QPushButton("Reset Enhance")
        b_prev.clicked.connect(self._preview_single_pipeline)
        b_reset.clicked.connect(self._reset_enhance)
        btns.addWidget(b_prev)
        btns.addWidget(b_reset)
        lay.addLayout(btns)
        lay.addStretch()
        return tab

    # ---------------- Tab 2: Stick & Sheets ----------------

    def _build_stick_sheets_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)

        self.grp_stick = QGroupBox("Activate Stick / Sheet Mode on Save")
        self.grp_stick.setCheckable(True)
        self.grp_stick.setChecked(False)
        self.grp_stick.toggled.connect(self._on_stick_toggled)
        glay = QVBoxLayout(self.grp_stick)

        top_mode = QHBoxLayout()
        top_mode.addWidget(QLabel("Sheet Mode:"))
        self.cb_sheet_mode = QComboBox()
        self.cb_sheet_mode.addItem("Standard Front + Back Stick", "stick")
        self.cb_sheet_mode.addItem("Smart 85.6×54mm ISO ID Card Stick", "smart_id")
        self.cb_sheet_mode.addItem("Passport Photo Sheet (4×6 / A4)", "passport")
        self.cb_sheet_mode.addItem("Paper-Saver 2-in-1 / 4-in-1 A4", "paper_saver")
        self.cb_sheet_mode.currentIndexChanged.connect(self._on_sheet_mode_changed)
        top_mode.addWidget(self.cb_sheet_mode, 1)
        glay.addLayout(top_mode)

        self.sheet_stack = QStackedWidget()

        # Page 0: Stick / Smart ID
        p_stick = QWidget()
        sform = QFormLayout(p_stick)

        self.cb_doc1 = QComboBox()
        btn_browse1 = QPushButton("Browse...")
        btn_browse1.clicked.connect(lambda: self._browse_stick_file(self.cb_doc1, "Select 1st Document (Top / Left)"))
        row1 = QHBoxLayout()
        row1.addWidget(self.cb_doc1, 1)
        row1.addWidget(btn_browse1)

        self.cb_rot1 = QComboBox()
        for deg in (0, 90, 180, 270):
            self.cb_rot1.addItem(f"Rot {deg}°", deg)
        self.chk_fh1 = QCheckBox("Flip H")
        self.chk_fv1 = QCheckBox("Flip V")
        opt1 = QHBoxLayout()
        opt1.addWidget(self.cb_rot1)
        opt1.addWidget(self.chk_fh1)
        opt1.addWidget(self.chk_fv1)

        btn_swap = QPushButton("⇅ Swap Doc 1 ↔ Doc 2")
        btn_swap.setProperty("accent", "primary")
        btn_swap.clicked.connect(self._swap_stick_docs)

        self.cb_doc2 = QComboBox()
        btn_browse2 = QPushButton("Browse...")
        btn_browse2.clicked.connect(lambda: self._browse_stick_file(self.cb_doc2, "Select 2nd Document (Bottom / Right)"))
        row2 = QHBoxLayout()
        row2.addWidget(self.cb_doc2, 1)
        row2.addWidget(btn_browse2)

        self.cb_rot2 = QComboBox()
        for deg in (0, 90, 180, 270):
            self.cb_rot2.addItem(f"Rot {deg}°", deg)
        self.chk_fh2 = QCheckBox("Flip H")
        self.chk_fv2 = QCheckBox("Flip V")
        opt2 = QHBoxLayout()
        opt2.addWidget(self.cb_rot2)
        opt2.addWidget(self.chk_fh2)
        opt2.addWidget(self.chk_fv2)

        self.cb_stick_layout = QComboBox()
        self.cb_stick_layout.addItem("Vertically — Top + Bottom (A4 Sheet)", "a4_vertical")
        self.cb_stick_layout.addItem("Vertically — Top + Bottom (Tight)", "vertical")
        self.cb_stick_layout.addItem("Horizontally — Left + Right (A4 Sheet)", "a4_horizontal")
        self.cb_stick_layout.addItem("Horizontally — Left + Right (Tight)", "horizontal")
        self.cb_stick_layout.addItem("ISO ID Card 85.6×54mm — A4 Vertical", "id_a4_vertical")
        self.cb_stick_layout.addItem("ISO ID Card 85.6×54mm — 4×6 Vertical", "id_4x6_vertical")
        self.cb_stick_layout.addItem("ISO ID Card 85.6×54mm — A4 Horizontal", "id_a4_horizontal")

        self.chk_id_border = QCheckBox("Add Thin Cut Border (ISO ID Card)")
        self.chk_id_border.setChecked(True)

        sform.addRow("Doc 1 (Top/Left):", row1)
        sform.addRow("Doc 1 Edit:", opt1)
        sform.addRow("", btn_swap)
        sform.addRow("Doc 2 (Bottom/Right):", row2)
        sform.addRow("Doc 2 Edit:", opt2)
        sform.addRow("Orientation:", self.cb_stick_layout)
        sform.addRow("", self.chk_id_border)
        self.sheet_stack.addWidget(p_stick)

        # Page 1: Passport Sheet
        p_pass = QWidget()
        pform = QFormLayout(p_pass)
        self.cb_pass_sheet = QComboBox()
        self.cb_pass_sheet.addItem("4×6 Photo Paper (300 DPI)", "4x6")
        self.cb_pass_sheet.addItem("A4 Paper (300 DPI)", "a4")
        self.cb_pass_size = QComboBox()
        self.cb_pass_size.addItem("Indian Passport (35×45 mm)", "35x45mm")
        self.cb_pass_size.addItem("US / Square (2×2 inch)", "2x2in")
        self.cb_pass_copies = QComboBox()
        for n in (4, 6, 8, 12, 20):
            self.cb_pass_copies.addItem(f"{n} Photos", n)
        self.cb_pass_copies.setCurrentIndex(2)
        self.chk_pass_guides = QCheckBox("Draw Light Cut Guides")
        self.chk_pass_guides.setChecked(True)
        pform.addRow("Paper Size:", self.cb_pass_sheet)
        pform.addRow("Photo Size:", self.cb_pass_size)
        pform.addRow("Copies:", self.cb_pass_copies)
        pform.addRow("", self.chk_pass_guides)
        self.sheet_stack.addWidget(p_pass)

        # Page 2: Paper-Saver 2-in-1 / 4-in-1
        p_saver = QWidget()
        psform = QFormLayout(p_saver)
        self.cb_saver_copies = QComboBox()
        self.cb_saver_copies.addItem("2-in-1 on A4 Sheet", 2)
        self.cb_saver_copies.addItem("4-in-1 on A4 Sheet", 4)
        self.cb_saver_orient = QComboBox()
        self.cb_saver_orient.addItem("A4 Portrait", "portrait")
        self.cb_saver_orient.addItem("A4 Landscape", "landscape")
        psform.addRow("Layout:", self.cb_saver_copies)
        psform.addRow("Orientation:", self.cb_saver_orient)
        psform.addRow("", QLabel("Uses current edited document (apply Enhance/Crop first if desired)."))
        self.sheet_stack.addWidget(p_saver)

        glay.addWidget(self.sheet_stack)

        btn_preview_stick = AnimatedButton("👁 Preview Combined / Sheet on Canvas", glow_color="#0EA5E9")
        btn_preview_stick.setProperty("accent", "cyan")
        btn_preview_stick.clicked.connect(self._preview_stick_on_canvas)
        glay.addWidget(btn_preview_stick)

        for w in (self.cb_doc1, self.cb_rot1, self.cb_doc2, self.cb_rot2, self.cb_stick_layout):
            w.currentIndexChanged.connect(self._on_stick_param_changed)
        for chk in (self.chk_fh1, self.chk_fv1, self.chk_fh2, self.chk_fv2):
            chk.toggled.connect(self._on_stick_param_changed)

        lay.addWidget(self.grp_stick)
        lay.addStretch()
        return tab

    # ---------------- Tab 3: Stamp & Watermark ----------------

    def _build_stamp_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        grp = QGroupBox("Diagonal Watermark & Signature / Stamp Overlay")
        form = QFormLayout(grp)

        self.ed_wm_text = QLineEdit()
        self.ed_wm_text.setPlaceholderText("e.g. SELF ATTESTED / FOR KYC ONLY")

        self.sl_wm_opacity = QSlider(Qt.Orientation.Horizontal)
        self.sl_wm_opacity.setRange(20, 220)
        self.sl_wm_opacity.setValue(85)

        self.sp_wm_angle = QSpinBox()
        self.sp_wm_angle.setRange(-90, 90)
        self.sp_wm_angle.setValue(32)
        self.sp_wm_angle.setSuffix("°")

        self.cb_wm_color = QComboBox()
        self.cb_wm_color.addItems(list(_WM_COLORS.keys()))

        self.cb_stamp_img = QComboBox()
        btn_browse_stamp = QPushButton("Browse PNG...")
        btn_browse_stamp.clicked.connect(self._browse_stamp_image)
        srow = QHBoxLayout()
        srow.addWidget(self.cb_stamp_img, 1)
        srow.addWidget(btn_browse_stamp)

        self.sl_stamp_scale = QSlider(Qt.Orientation.Horizontal)
        self.sl_stamp_scale.setRange(8, 50)
        self.sl_stamp_scale.setValue(22)

        self.sl_stamp_opacity = QSlider(Qt.Orientation.Horizontal)
        self.sl_stamp_opacity.setRange(40, 255)
        self.sl_stamp_opacity.setValue(230)

        self.btn_stamp_place = QPushButton("🎯 Click Canvas to Position Stamp")
        self.btn_stamp_place.setCheckable(True)
        self.btn_stamp_place.toggled.connect(self._toggle_stamp_mode)

        form.addRow("Watermark Text:", self.ed_wm_text)
        form.addRow("Watermark Opacity:", self.sl_wm_opacity)
        form.addRow("Watermark Angle:", self.sp_wm_angle)
        form.addRow("Watermark Color:", self.cb_wm_color)
        form.addRow("Signature / Stamp:", srow)
        form.addRow("Stamp Size (%):", self.sl_stamp_scale)
        form.addRow("Stamp Opacity:", self.sl_stamp_opacity)
        form.addRow("", self.btn_stamp_place)
        lay.addWidget(grp)

        b_prev = AnimatedButton("👁 Preview Watermark / Stamp", glow_color="#10B981")
        b_prev.setProperty("accent", "emerald")
        b_prev.clicked.connect(self._preview_single_pipeline)
        lay.addWidget(b_prev)
        lay.addStretch()
        return tab

    # ---------------- Tab 4: Save, Rename & Target KB ----------------

    def _build_save_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)

        grp_cfg = QGroupBox("Rename, Format, Resize / Exact Target KB")
        form = QFormLayout(grp_cfg)

        self.ed_save_name = QLineEdit(self.doc["title"])
        self.ed_save_name.setPlaceholderText("Rename file for this new version...")
        self.chk_rename_doc = QCheckBox("Also update main Document Title")
        self.chk_rename_doc.setChecked(False)
        name_col = QVBoxLayout()
        name_col.setSpacing(4)
        name_col.addWidget(self.ed_save_name)
        name_col.addWidget(self.chk_rename_doc)
        form.addRow("New Version Name:", name_col)

        self.cb_format = QComboBox()
        self.cb_format.addItems(SUPPORTED_OUTPUT_FORMATS)
        form.addRow("Output Format:", self.cb_format)

        self.chk_target_kb = QCheckBox("Limit Exact Max Size (KB)")
        self.chk_target_kb.setChecked(True)
        self.sp_target_kb = QSpinBox()
        self.sp_target_kb.setRange(5, 50000)
        self.sp_target_kb.setValue(100)
        self.sp_target_kb.setSuffix(" KB")
        self.chk_target_kb.toggled.connect(self.sp_target_kb.setEnabled)

        kb_presets = QHBoxLayout()
        for preset in (20, 50, 100, 200, 500):
            b = QPushButton(f"{preset}KB")
            b.setMinimumWidth(58)
            b.setStyleSheet("padding: 5px 6px; font-size: 11px;")
            b.clicked.connect(lambda _=False, v=preset: self._apply_kb_preset(v))
            kb_presets.addWidget(b)

        form.addRow(self.chk_target_kb, self.sp_target_kb)
        form.addRow("Quick Presets:", kb_presets)

        self.sl_quality = QSlider(Qt.Orientation.Horizontal)
        self.sl_quality.setRange(15, 100)
        self.sl_quality.setValue(90)
        self.lbl_quality = QLabel("90%")
        self.sl_quality.valueChanged.connect(lambda v: self.lbl_quality.setText(f"{v}%"))
        qrow = QHBoxLayout()
        qrow.addWidget(self.sl_quality)
        qrow.addWidget(self.lbl_quality)
        form.addRow("Quality (no limit):", qrow)

        self.sp_max_w = QSpinBox()
        self.sp_max_w.setRange(0, 8000)
        self.sp_max_w.setValue(0)
        self.sp_max_w.setSpecialValueText("Original Width")
        self.sp_max_w.setSuffix(" px")
        form.addRow("Max Width:", self.sp_max_w)
        lay.addWidget(grp_cfg)

        self.lbl_estimate = QLabel("Click 'Preview Output Size' to check final KB & dimensions.")
        self.lbl_estimate.setWordWrap(True)
        lay.addWidget(self.lbl_estimate)

        btn_row = QHBoxLayout()
        btn_calc = QPushButton("Preview Output Size")
        btn_save_ver = AnimatedButton("💾 Save as New Version", glow_color="#10B981")
        btn_save_ver.setProperty("accent", "emerald")
        self.btn_save_new_doc = AnimatedButton("Save as New Combined Doc", glow_color="#6366F1")
        self.btn_save_new_doc.setProperty("accent", "primary")
        self.btn_save_new_doc.setVisible(False)
        btn_export = QPushButton("Export...")

        btn_calc.clicked.connect(self._preview_output_size)
        btn_save_ver.clicked.connect(self._save_new_version)
        self.btn_save_new_doc.clicked.connect(self._save_as_new_combined_document)
        btn_export.clicked.connect(self._export_copy)

        btn_row.addWidget(btn_calc)
        btn_row.addWidget(btn_save_ver)
        btn_row.addWidget(self.btn_save_new_doc)
        btn_row.addWidget(btn_export)
        lay.addLayout(btn_row)

        grp_vers = QGroupBox("All Versions (v1, v2, v3... — Click to Load, Preview or Copy Path)")
        vlay = QVBoxLayout(grp_vers)
        self.lst_versions = QListWidget()
        self.lst_versions.itemClicked.connect(self._on_version_clicked)
        vlay.addWidget(self.lst_versions)

        ver_btns = QHBoxLayout()
        btn_prev_v = QPushButton("👁 Preview")
        btn_copy_p = QPushButton("📋 Copy Path")
        btn_copy_p.setProperty("accent", "cyan")
        btn_open_v = QPushButton("External")
        btn_print_v = QPushButton("Print")
        btn_prev_v.clicked.connect(self._preview_active_version)
        btn_copy_p.clicked.connect(self._copy_active_path)
        btn_open_v.clicked.connect(lambda: self.open_fn(self.active_ver["file_path"]))
        btn_print_v.clicked.connect(lambda: self.print_fn(self.active_ver["file_path"]))
        ver_btns.addWidget(btn_prev_v)
        ver_btns.addWidget(btn_copy_p)
        ver_btns.addWidget(btn_open_v)
        ver_btns.addWidget(btn_print_v)
        vlay.addLayout(ver_btns)
        lay.addWidget(grp_vers, 1)
        return tab

    # ---------------- Candidate Loaders ----------------

    def _load_customer_stick_candidates(self) -> None:
        self._stick_updating = True
        try:
            self.cb_doc1.clear()
            self.cb_doc2.clear()
            docs = self.db.list_customer_documents(self.customer["id"])
            for d in docs:
                full_doc = self.db.get_document(d["id"])
                if not full_doc:
                    continue
                for v in full_doc["versions"]:
                    label = f"{d['title']} (v{v['version_num']}, {v['file_format']}) [{d['category']}]"
                    self.cb_doc1.addItem(label, v["file_path"])
                    self.cb_doc2.addItem(label, v["file_path"])

            idx1 = self.cb_doc1.findData(self.active_ver["file_path"])
            if idx1 >= 0:
                self.cb_doc1.setCurrentIndex(idx1)
            for i in range(self.cb_doc2.count()):
                if self.cb_doc2.itemData(i) != self.active_ver["file_path"]:
                    self.cb_doc2.setCurrentIndex(i)
                    break
        finally:
            self._stick_updating = False

    def _load_signature_candidates(self) -> None:
        self.cb_stamp_img.clear()
        self.cb_stamp_img.addItem("None (Text Watermark Only)", "")
        for d in self.db.list_customer_documents(self.customer["id"]):
            if "sign" in d["category"].lower() or "stamp" in d["category"].lower() or "sign" in d["title"].lower():
                if d.get("latest_path"):
                    self.cb_stamp_img.addItem(f"Signature: {d['title']}", d["latest_path"])

    def _browse_stamp_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Signature / Stamp PNG", str(Path.home()), "Images (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            self.cb_stamp_img.addItem(f"File: {Path(path).name}", path)
            self.cb_stamp_img.setCurrentIndex(self.cb_stamp_img.count() - 1)

    def _browse_stick_file(self, combo: QComboBox, title: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, title, str(Path.home()), "Documents & Images (*.pdf *.jpg *.jpeg *.png *.webp *.tif *.tiff *.bmp)"
        )
        if path:
            self._stick_updating = True
            try:
                combo.addItem(f"External: {Path(path).name}", path)
                combo.setCurrentIndex(combo.count() - 1)
            finally:
                self._stick_updating = False
            if self.grp_stick.isChecked():
                self._preview_stick_on_canvas()

    def _on_sheet_mode_changed(self, _idx: int) -> None:
        mode = self.cb_sheet_mode.currentData()
        if mode in ("stick", "smart_id"):
            self.sheet_stack.setCurrentIndex(0)
            if mode == "smart_id" and not str(self.cb_stick_layout.currentData()).startswith("id_"):
                idx = self.cb_stick_layout.findData("id_a4_vertical")
                if idx >= 0:
                    self.cb_stick_layout.setCurrentIndex(idx)
        elif mode == "passport":
            self.sheet_stack.setCurrentIndex(1)
        else:
            self.sheet_stack.setCurrentIndex(2)

    def _on_stick_param_changed(self, *_args) -> None:
        if not self._stick_updating and self.grp_stick.isChecked():
            self._preview_stick_on_canvas()

    def _swap_stick_docs(self) -> None:
        self._stick_updating = True
        try:
            p1, t1 = self.cb_doc1.currentData(), self.cb_doc1.currentText()
            p2, t2 = self.cb_doc2.currentData(), self.cb_doc2.currentText()
            r1, r2 = self.cb_rot1.currentIndex(), self.cb_rot2.currentIndex()
            fh1, fh2 = self.chk_fh1.isChecked(), self.chk_fh2.isChecked()
            fv1, fv2 = self.chk_fv1.isChecked(), self.chk_fv2.isChecked()

            if p2:
                i1 = self.cb_doc1.findData(p2)
                if i1 < 0:
                    self.cb_doc1.addItem(t2, p2)
                    i1 = self.cb_doc1.count() - 1
                self.cb_doc1.setCurrentIndex(i1)
            if p1:
                i2 = self.cb_doc2.findData(p1)
                if i2 < 0:
                    self.cb_doc2.addItem(t1, p1)
                    i2 = self.cb_doc2.count() - 1
                self.cb_doc2.setCurrentIndex(i2)

            self.cb_rot1.setCurrentIndex(r2)
            self.cb_rot2.setCurrentIndex(r1)
            self.chk_fh1.setChecked(fh2)
            self.chk_fh2.setChecked(fh1)
            self.chk_fv1.setChecked(fv2)
            self.chk_fv2.setChecked(fv1)
        finally:
            self._stick_updating = False
        if self.grp_stick.isChecked():
            self._preview_stick_on_canvas()

    def _on_stick_toggled(self, checked: bool) -> None:
        self.btn_save_new_doc.setVisible(checked)
        self.last_preview_result = None
        if checked and self.cb_format.currentText() in ("JPEG", "PNG"):
            self.cb_format.setCurrentText("PDF")
        elif not checked and self.base_image is not None:
            self._preview_single_pipeline()

    # ---------------- Geometry / Straighten / Enhance / Stamp ----------------

    def _toggle_corners_mode(self, checked: bool) -> None:
        self.btn_apply_corners.setVisible(checked)
        self.btn_reset_corners.setVisible(checked)
        if checked:
            self.btn_stamp_place.setChecked(False)
            self.canvas.set_mode(MODE_CORNERS)
            self.lbl_canvas_info.setText("Drag the 4 amber/cyan corners to document edges, then click 'Apply Straighten'.")
        else:
            self.canvas.set_mode(MODE_CROP)
            self.lbl_canvas_info.setText("Drag on image to select crop area.")

    def _apply_perspective_straighten(self) -> None:
        if self.base_image is None:
            return
        ed = apply_image_edits(self.base_image, self.rotate_deg, self.flip_h, self.flip_v, None)
        warped = warp_perspective(ed, self.canvas.corners_norm())
        self.base_image = warped
        self.rotate_deg = 0
        self.flip_h = False
        self.flip_v = False
        self.btn_corners_mode.setChecked(False)
        self.canvas.set_mode(MODE_CROP)
        self.canvas.set_image(warped, keep_crop=False)
        self.lbl_canvas_info.setText(f"Straightened: {warped.width}×{warped.height} px")

    def _toggle_stamp_mode(self, checked: bool) -> None:
        if checked:
            self.btn_corners_mode.setChecked(False)
            self.canvas.set_mode(MODE_STAMP)
            self.lbl_canvas_info.setText("Click/drag green STAMP reticle on canvas to place signature/stamp.")
        else:
            self.canvas.set_mode(MODE_CROP)

    def _on_stamp_canvas_moved(self, pos) -> None:
        self.lbl_canvas_info.setText(f"Stamp anchor set at ({int(pos[0]*100)}%, {int(pos[1]*100)}%).")

    def _reset_enhance(self) -> None:
        self.cb_enh_mode.setCurrentIndex(0)
        self.chk_remove_shadow.setChecked(False)
        self.sl_bright.setValue(100)
        self.sl_contrast.setValue(100)
        self.sl_sharp.setValue(100)
        self._preview_single_pipeline()

    def _apply_kb_preset(self, kb: int) -> None:
        self.chk_target_kb.setChecked(True)
        self.sp_target_kb.setValue(kb)

    def _on_aspect_changed(self, text: str) -> None:
        self.canvas.set_aspect_ratio(ASPECT_PRESETS.get(text))

    def _on_crop_changed(self, crop) -> None:
        self.last_preview_result = None
        if crop is None or self.base_image is None:
            self.lbl_canvas_info.setText(f"Drag on image to crop (Rot {self.rotate_deg}°).")
        else:
            ed = apply_image_edits(self.base_image, self.rotate_deg, self.flip_h, self.flip_v, None)
            x1, y1, x2, y2 = crop
            cw = int(round((x2 - x1) * ed.width))
            ch = int(round((y2 - y1) * ed.height))
            self.lbl_canvas_info.setText(f"Crop: {cw} x {ch} px (Rot {self.rotate_deg}°)")

    def _build_processed_single_image(self, include_crop: bool = True) -> Image.Image:
        if self.base_image is None:
            raise ValueError("No document image loaded.")
        crop = self.canvas.crop_norm() if (include_crop and self.canvas.mode() == MODE_CROP) else None
        work = apply_image_edits(self.base_image, self.rotate_deg, self.flip_h, self.flip_v, crop)
        enh_mode = self.cb_enh_mode.currentData() or "original"
        work = enhance_document_image(
            work,
            mode=enh_mode,
            brightness=self.sl_bright.value() / 100.0,
            contrast=self.sl_contrast.value() / 100.0,
            sharpness=self.sl_sharp.value() / 100.0,
            remove_shadow=self.chk_remove_shadow.isChecked(),
        )
        wm_text = self.ed_wm_text.text().strip()
        stamp_path = self.cb_stamp_img.currentData() or ""
        if wm_text or stamp_path:
            work = apply_watermark_and_stamp(
                work,
                watermark_text=wm_text,
                wm_opacity=self.sl_wm_opacity.value(),
                wm_angle=self.sp_wm_angle.value(),
                wm_color=_WM_COLORS.get(self.cb_wm_color.currentText(), (30, 64, 175)),
                stamp_path=stamp_path,
                stamp_pos_norm=self.canvas.stamp_pos_norm(),
                stamp_scale=self.sl_stamp_scale.value() / 100.0,
                stamp_opacity=self.sl_stamp_opacity.value(),
            )
        return work

    def _preview_single_pipeline(self) -> None:
        if self.base_image is None:
            return
        ed = self._build_processed_single_image(include_crop=False)
        self.canvas.set_image(ed, keep_crop=False)
        flips = (" FlipH" if self.flip_h else "") + (" FlipV" if self.flip_v else "")
        self.lbl_canvas_info.setText(f"Preview: {ed.width}x{ed.height} px • Rot {self.rotate_deg}°{flips}")

    def _rotate(self, delta: int) -> None:
        self.rotate_deg = (self.rotate_deg + delta) % 360
        self.last_preview_result = None
        self._preview_single_pipeline()

    def _toggle_flip_h(self) -> None:
        self.flip_h = not self.flip_h
        self.last_preview_result = None
        self._preview_single_pipeline()

    def _toggle_flip_v(self) -> None:
        self.flip_v = not self.flip_v
        self.last_preview_result = None
        self._preview_single_pipeline()

    def _on_page_changed(self, page_num: int) -> None:
        self.page_index = max(0, page_num - 1)
        self._load_version_into_canvas(self.active_ver, preserve_page=True)

    def _load_version_into_canvas(self, ver: dict, preserve_page: bool = False) -> None:
        self.active_ver = ver
        self.rotate_deg = 0
        self.flip_h = False
        self.flip_v = False
        self.stuck_preview_image = None
        if not preserve_page:
            self.page_index = 0
        fpath = ver["file_path"]
        if is_pdf(fpath):
            pages = render_pdf_pages_to_images(fpath, dpi=150, max_pages=20)
            self.sp_page.blockSignals(True)
            self.sp_page.setMaximum(max(1, len(pages)))
            self.sp_page.setValue(self.page_index + 1)
            self.sp_page.setVisible(len(pages) > 1)
            self.sp_page.blockSignals(False)
            self.base_image = pages[min(self.page_index, len(pages) - 1)] if pages else None
        else:
            self.sp_page.setVisible(False)
            self.base_image = load_editable_image(fpath)
        self.canvas.set_image(self.base_image, keep_crop=False)
        fmt = ver["file_format"].upper()
        if not self.grp_stick.isChecked() and fmt in SUPPORTED_OUTPUT_FORMATS:
            self.cb_format.setCurrentText(fmt)
        kb = round(ver["size_bytes"] / 1024.0, 1)
        self.lbl_canvas_info.setText(f"Loaded v{ver['version_num']} ({fmt}, {kb} KB) — {fpath}")

    def _reload_versions(self) -> None:
        self.doc = self.db.get_document(self.document_id)
        self.lst_versions.clear()
        for idx, v in enumerate(self.doc["versions"]):
            kb = round(v["size_bytes"] / 1024.0, 1)
            dim = f" {v['width']}x{v['height']}" if v["width"] > 0 else ""
            txt = f"v{v['version_num']} • {v['original_name']} ({v['file_format']}, {kb} KB{dim})\n   {v['action_note']} ({v['created_at']})"
            item = QListWidgetItem(txt)
            item.setData(Qt.ItemDataRole.UserRole, v)
            self.lst_versions.addItem(item)
            if int(v["version_num"]) == int(self.active_ver["version_num"]):
                self.lst_versions.setCurrentRow(idx)

    def _on_version_clicked(self, item: QListWidgetItem) -> None:
        ver = item.data(Qt.ItemDataRole.UserRole)
        if ver:
            self.grp_stick.setChecked(False)
            self._load_version_into_canvas(ver)

    def _preview_active_version(self) -> None:
        fpath = self.active_ver.get("file_path", "")
        if not fpath:
            return
        dlg = DocumentPreviewDialog(
            file_path=fpath,
            title=self.active_ver.get("original_name") or self.doc["title"],
            version_label=f"v{self.active_ver['version_num']}",
            on_print=self.print_fn,
            on_open_external=self.open_fn,
            parent=self,
        )
        dlg.exec()

    def _copy_active_path(self) -> None:
        fpath = self.active_ver.get("file_path", "")
        if fpath:
            QApplication.clipboard().setText(fpath)
            self.lbl_estimate.setText(f"Copied v{self.active_ver['version_num']} path:\n{fpath}")

    # ---------------- Transform / Sheet / Encode ----------------

    def _compute_transform(self) -> TransformResult | None:
        try:
            target_kb = self.sp_target_kb.value() if self.chk_target_kb.isChecked() else 0
            quality = self.sl_quality.value()
            out_fmt = self.cb_format.currentText()

            if self.grp_stick.isChecked():
                mode = self.cb_sheet_mode.currentData()
                if mode in ("stick", "smart_id"):
                    p1 = self.cb_doc1.currentData()
                    p2 = self.cb_doc2.currentData()
                    if not p1 or not p2:
                        raise ValueError("Please select both Doc 1 and Doc 2.")
                    im1_raw = load_editable_image(p1, page_index=0, pdf_dpi=220)
                    im2_raw = load_editable_image(p2, page_index=0, pdf_dpi=220)
                    im1 = apply_image_edits(im1_raw, int(self.cb_rot1.currentData() or 0), self.chk_fh1.isChecked(), self.chk_fv1.isChecked(), None)
                    im2 = apply_image_edits(im2_raw, int(self.cb_rot2.currentData() or 0), self.chk_fh2.isChecked(), self.chk_fv2.isChecked(), None)
                    layout = self.cb_stick_layout.currentData()
                    if str(layout).startswith("id_"):
                        composed = compose_smart_id_card_stick(im1, im2, layout=layout, add_border=self.chk_id_border.isChecked())
                    else:
                        composed = compose_stick_image(im1, im2, layout=layout)
                    label = f"Stuck ({layout})"
                elif mode == "passport":
                    base = self._build_processed_single_image(include_crop=True)
                    composed = compose_passport_sheet(
                        base,
                        sheet_size=self.cb_pass_sheet.currentData(),
                        photo_preset=self.cb_pass_size.currentData(),
                        copies=int(self.cb_pass_copies.currentData()),
                        cut_guides=self.chk_pass_guides.isChecked(),
                    )
                    label = f"Passport Sheet ({self.cb_pass_copies.currentData()}x)"
                else:
                    base = self._build_processed_single_image(include_crop=True)
                    copies = int(self.cb_saver_copies.currentData())
                    composed = compose_paper_saver_sheet(
                        [base] * copies,
                        copies_per_page=copies,
                        orientation=self.cb_saver_orient.currentData(),
                    )
                    label = f"Paper-Saver {copies}-in-1"

                res = encode_composed_image(composed, output_format=out_fmt, target_kb=target_kb, quality=quality, action_label=label)
                self.stuck_preview_image = composed
                self.last_preview_result = res
                return res

            work = self._build_processed_single_image(include_crop=True)
            if self.sp_max_w.value() > 0 and work.width > self.sp_max_w.value():
                ratio = self.sp_max_w.value() / float(work.width)
                work = work.resize((self.sp_max_w.value(), max(1, int(round(work.height * ratio)))), Image.Resampling.LANCZOS)
            res = encode_composed_image(work, output_format=out_fmt, target_kb=target_kb, quality=quality, action_label="Edited")
            self.last_preview_result = res
            return res
        except Exception as exc:
            QMessageBox.critical(self, "Processing Error", str(exc))
            return None

    def _preview_stick_on_canvas(self) -> None:
        res = self._compute_transform()
        if not res:
            return
        if self.stuck_preview_image is not None:
            self.canvas.set_image(self.stuck_preview_image, keep_crop=False)
            self.last_preview_result = res
            self.lbl_canvas_info.setText(f"Sheet Preview ({self.stuck_preview_image.width}x{self.stuck_preview_image.height} px)")
        kb = round(res.size_bytes / 1024.0, 1)
        self.lbl_estimate.setText(f"Combined Output Ready: {res.file_format} • {kb} KB\n({res.summary})")

    def _preview_output_size(self) -> None:
        res = self._compute_transform()
        if not res:
            return
        kb = round(res.size_bytes / 1024.0, 1)
        dim = f"{res.width}x{res.height} px" if res.width > 0 else "PDF"
        self.lbl_estimate.setText(f"Output Ready: {res.file_format} • {kb} KB • {dim}\n({res.summary})")

    def _save_new_version(self) -> None:
        res = self._compute_transform()
        if not res:
            return
        doc_fresh = self.db.get_document(self.document_id)
        next_num = int(doc_fresh["current_version"]) + 1
        save_title = self.ed_save_name.text().strip() or doc_fresh["title"]
        if self.chk_rename_doc.isChecked() and save_title != doc_fresh["title"]:
            self.db.update_document_metadata(self.document_id, save_title, doc_fresh["category"], doc_fresh.get("notes", ""))
        dest = save_new_version_file(self.db.vault_dir, self.customer["customer_code"], self.document_id, next_num, save_title, res)
        rename_note = f" [Renamed: {save_title}]" if save_title != doc_fresh["title"] else ""
        new_ver = self.db.add_document_version(
            document_id=self.document_id,
            file_path=str(dest),
            original_name=dest.name,
            file_format=res.file_format,
            size_bytes=res.size_bytes,
            width=res.width,
            height=res.height,
            action_note=f"From v{self.active_ver['version_num']}: {res.summary}{rename_note}",
        )
        self.grp_stick.setChecked(False)
        self._reload_versions()
        self._load_customer_stick_candidates()
        self._load_version_into_canvas(new_ver)
        QMessageBox.information(
            self,
            "New Version Saved",
            f"Saved v{new_ver['version_num']} as '{dest.name}' ({res.file_format}, {round(res.size_bytes/1024,1)} KB).\n"
            f"Older versions (v1..v{next_num-1}) remain untouched.",
        )

    def _save_as_new_combined_document(self) -> None:
        res = self._compute_transform()
        if not res:
            return
        default_title = f"{self.doc['title']} Combined"
        title, ok = QInputDialog.getText(self, "New Combined Document Title", "Document Title:", text=default_title)
        if not ok or not title.strip():
            return
        new_doc = self.db.create_document(
            customer_id=self.customer["id"],
            title=title.strip(),
            category=self.doc["category"],
            file_path="",
            original_name=f"{title.strip()}{FORMAT_EXTENSIONS.get(res.file_format, '.pdf')}",
            file_format=res.file_format,
            size_bytes=res.size_bytes,
            width=res.width,
            height=res.height,
            notes=res.summary,
        )
        dest = save_new_version_file(self.db.vault_dir, self.customer["customer_code"], new_doc["id"], 1, title.strip(), res)
        with self.db._connect() as conn:
            conn.execute(
                "UPDATE document_versions SET file_path = ?, original_name = ? WHERE document_id = ? AND version_num = 1",
                (str(dest), dest.name, new_doc["id"]),
            )
        self._load_customer_stick_candidates()
        QMessageBox.information(
            self,
            "Combined Document Saved",
            f"Saved '{title.strip()}' ({res.file_format}, {round(res.size_bytes/1024,1)} KB) to {self.customer['customer_code']} vault!",
        )

    def _export_copy(self) -> None:
        res = self._compute_transform()
        if not res:
            return
        ext = FORMAT_EXTENSIONS.get(res.file_format.upper(), ".bin")
        default_name = f"{self.customer['customer_code']}_{self.doc['title'].replace(' ', '_')}{ext}"
        out_path, _ = QFileDialog.getSaveFileName(self, "Export Processed Document", default_name)
        if not out_path:
            return
        if not Path(out_path).suffix:
            out_path += ext
        Path(out_path).write_bytes(res.data)
        QMessageBox.information(self, "Exported", f"Saved to {out_path} ({round(res.size_bytes/1024,1)} KB)")
