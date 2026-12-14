# Customer Desk Pro — Architecture & UI Placement Tree (Features #1–#34)

Offline `PySide6` + `SQLite` + `Pillow` + `NumPy` desktop architecture for **Customer Desk Pro** (`/home/yuvarudransh/Projects/customer-desk`).

> **Design Principles**
> 1. **Zero-Clutter Surfaces:** Keep the **Main Dashboard** and **Compact ID Card Popup** visually calm and spacious; group secondary tools into a compact Tools bar/menu, dedicated popups, and `QTabWidget` Studio tabs.
> 2. **Headless Pure Engines:** Keep all image/PDF/QR/ZIP/CSV/crypto algorithms out of Qt widgets in dedicated engine modules so they can be unit-tested with `unittest` under `QT_QPA_PLATFORM=offscreen`.
> 3. **Offline & Dependency-Lean:** Build on already-available `PySide6 6.12`, `Pillow 12.3`, `NumPy 2.5`, Python stdlib (`sqlite3`, `zipfile`, `csv`, `http.server`, `hashlib`, `hmac`, `secrets`, `socket`), and Linux CLI tools (`pdftoppm`, `pdfunite`, `gs`, `scanimage`) with graceful capability checks.
> 4. **Consistent Studio Chrome:** Every Qt dialog uses `STUDIO_QSS` (or active `ThemeManager` QSS), `AnimatedButton` / `NavSectionButton`, `animate_window_entrance()`, and `verticalHeader().setVisible(False)` on all `QTableWidget` instances.

---

## 1. File & Module Layout Tree

```text
/home/yuvarudransh/Projects/customer-desk/
├── app/
│   ├── __init__.py
│   ├── main.py                    # [UPGRADED] CustomerDeskWindow (Dashboard + compact Tools bar/menu + PIN gate)
│   ├── db.py                      # [UPGRADED] SQLite Database (existing 6 tables + deleted_at, customer_links, app_settings)
│   ├── ui_theme.py                # [UPGRADED] STUDIO_QSS + LIGHT_STUDIO_QSS, ThemeManager, AnimatedButton, NavSectionButton, StudioCalendarWidget
│   ├── ui_widgets.py              # [UPGRADED] CustomerDialog, Add/EditDocumentDialog, TaskDialog, PaymentDialog, ScanDocumentDialog (+ Batch tab)
│   ├── ui_dashboard_tools.py      # [NEW] UdhaarListDialog, ReportsChartsDialog, HotFolderWatcherService & Dialog, BackupRestoreDialog, CsvExportDialog, PinLockOverlay/SetupDialog
│   ├── ui_profile_dialog.py       # [UPGRADED] CustomerListDialog, CustomerProfileDialog (Compact ID Card + Family Links + Copy Chips + QR ID Card), Tasks/History/Payments popups
│   ├── ui_documents_dialog.py     # [NEW - split from ui_profile_dialog.py] CustomerDocumentsDialog (Checklist, Dual Table, Drag&Drop, compact Toolbar)
│   ├── ui_doc_tools_dialogs.py    # [NEW] PdfMakerDialog, WifiQrUploadDialog, TrashRestoreDialog, PdfToolkitDialog (Split/Lock/Unlock)
│   ├── ui_doc_preview.py          # [EXISTING] DocumentPreviewDialog (Zoom, Fit, Rotate, PDF page nav, Copy Path, Studio, Print)
│   ├── ui_crop_canvas.py          # [UPGRADED] CropCanvasWidget (MODE_CROP + MODE_CORNERS 4-corner perspective + Stamp reticle)
│   ├── ui_doc_studio.py           # [UPGRADED] DocStudioDialog (Left Canvas+Basic Bar | Right QTabWidget: Enhance / Stick&Sheets / Stamp / Save&KB)
│   ├── doc_engine.py              # [UPGRADED] Vault IO, PDF render, TransformOptions/Result, Target-KB fitting, Smart 85.6x54mm ID Stick
│   ├── image_lab_engine.py        # [NEW] Pure NumPy+Pillow: 4-Corner Perspective Warp, CamScanner Enhance, Watermark/Stamp, Passport Sheet, Paper-Saver 2-in-1/4-in-1
│   ├── pdf_toolkit_engine.py      # [NEW] Pure PDF pipeline: Multi-File PDF Maker/Merge, Page Split/Extract, Lock/Unlock (gs/qpdf/pdftoppm)
│   ├── qr_wifi_engine.py          # [NEW] Pure-Python QR encoder + Printable QR ID Card renderer + LAN HTTP ThreadingHTTPServer upload receiver
│   └── vault_ops_engine.py        # [NEW] Backup/Restore ZIP + manifest, Customer ZIP Bundle, UTF-8 CSV Exporter, PBKDF2 PIN hash/verify, Hot Folder scanner
└── tests/
    ├── test_core.py               # [EXISTING] Core DB, Dashboard, Payments, Versioning, DocEngine & headless UI tests
    └── test_engines.py            # [NEW] Unit tests for image_lab_engine, pdf_toolkit_engine, qr_wifi_engine, vault_ops_engine & new DB migrations
```

---

## 2. UI Placement Hierarchy Tree

```text
CustomerDeskWindow (app/main.py) — Ultra-Clean Main Dashboard
├── [Gate] PinLockOverlay (if App PIN Lock enabled) ...................................... [#11]
├── [Top Hero Bar]
│   ├── Brand Label ("✦ CUSTOMER DESK")
│   ├── "👥 Customer List" -> CustomerListDialog ......................................... [#5]
│   ├── Live Search QLineEdit + Floating search_popup .................................... [#5]
│   ├── Quick Name QLineEdit + "+ Quick Add" + "+ Full Profile" .......................... [#5]
│   └── Compact Tools Trigger ("🧰 Tools ▾" / Quick Pill Strip) -> Launchers for #6–#12
├── [KPI Row — 5 Cards]
│   └── Pending Tasks (w/ 3d alert), Customers, Completed, Paid ₹, Due ₹ ................. [#1]
├── [Center 3-Panel Splitter]
│   ├── Left: StudioCalendarWidget + Selected-Date Anonymous Summary ..................... [#2]
│   ├── Middle: Date-wise Pending Tasks Table (tbl_date_counts) .......................... [#3]
│   └── Right: 3-Day Urgent Menu (lst_expiring_3d -> click opens ID Card) ................ [#4]
└── [Bottom Status & Compact Tools Strip]
    ├── Status Toast + Hot Folder Watcher live badge ("📥 Hot Folder: ON/OFF") ........... [#8]
    └── Compact Tools Buttons (low-profile pills, 1 click each):
        ├── "📒 Udhaar List" -> UdhaarListDialog ......................................... [#6]
        ├── "📈 Reports" -> ReportsChartsDialog .......................................... [#7]
        ├── "📥 Hot Folder" -> HotFolderDialog ........................................... [#8]
        ├── "🛡 Backup/Restore" -> BackupRestoreDialog ................................... [#9]
        ├── "📤 CSV Export" -> CsvExportDialog ........................................... [#10]
        ├── "🔒 PIN Lock" -> PinSetupDialog / Lock Now ................................... [#11]
        └── "🌗 Theme" -> ThemeManager Dark/Light toggle ................................. [#12]

CustomerProfileDialog (app/ui_profile_dialog.py) — Compact ID Card Popup (~520x660)
├── [Card Top Utility Row]
│   ├── "✏ Edit" -> CustomerDialog
│   ├── "🪪 QR ID Card" -> Export/Print Printable QR ID Card Dialog ...................... [#17]
│   └── "📷 Photo" -> Quick Photo Picker
├── [Card Focal Identity]
│   ├── Circular Glowing Avatar (118px) + Randomized ID ("CUST-XXXXXX") + Name ........... [#13]
│   ├── Contact Pill + Address + Financial Line (Billed / Paid / Due) .................... [#13]
│   ├── Family Links Strip ("👨‍👩‍👧 Family: + Link" + clickable member pills) ................ [#14]
│   └── Collapsible "📋 Copy Chips" Toggle -> [Copy ID] [Copy Phone] [Copy Email] [Copy Addr] [#15]
└── [4 Main Navigation Buttons (2x2 Grid)] ............................................... [#16]
    ├── "📁 Documents (N)" -> CustomerDocumentsDialog
    ├── "✅ Tasks (Open/Total)" -> CustomerTasksDialog (Add/Edit/Status/Fee/Due/Discount)
    ├── "📜 History (N)" -> CustomerHistoryDialog (Filtered Audit Log)
    └── "💰 Payment History (Due ₹)" -> CustomerPaymentsDialog (Multi-date, Discount, Running Due)

CustomerDocumentsDialog (app/ui_documents_dialog.py) — Dedicated Documents Popup
├── [Header & Compact Grouped Toolbar] (Table stays clean — NO extra per-row clutter!)
│   ├── "+ Add Doc(s)" -> AddDocumentDialog
│   ├── "🖨 Scan / Batch" -> ScanDocumentDialog (Single & Multi-Page Batch ADF/Flatbed) ... [#22]
│   ├── "📱 Wi-Fi QR Upload" -> WifiQrUploadDialog ....................................... [#23]
│   ├── "📄 PDF Tools ▾" Menu:
│   │   ├── "Make / Merge PDF + Compress" -> PdfMakerDialog .............................. [#21]
│   │   ├── "Split / Extract Pages" -> PdfToolkitDialog (Split tab) ...................... [#26]
│   │   └── "Lock / Unlock PDF" -> PdfToolkitDialog (Security tab) ....................... [#26]
│   ├── "📦 ZIP Bundle" -> Customer ZIP Export ........................................... [#24]
│   ├── "🪪 Stick ID" -> DocStudioDialog (Stick & Sheets tab) ............................ [#33]
│   ├── "🗑 Trash (N)" -> TrashRestoreDialog ............................................. [#25]
│   └── "📂 Vault Folder" -> Native File Manager
├── [Available Documents Checklist Grid] (10-slot ✓ / + Missing) ......................... [#18]
├── [Drag & Drop Event Handler on Dialog + tbl_docs] ..................................... [#20]
└── [Vertical QSplitter: Documents Table + All Versions Table] ........................... [#19]
    └── Per-row actions preserved cleanly: Preview | Copy Path | Studio | Info | Print | Del (->Trash)

DocStudioDialog (app/ui_doc_studio.py) — Document Studio
├── [Left Panel: Canvas & Geometry Toolbar]
│   ├── Toolbar: ↺90°L | ↻90°R | ⟳180° | ⇄Flip H | ⇅Flip V | Aspect Preset | Clear | PDF Page [#27]
│   ├── Mode Toggle: "📐 4-Corner Straighten" (switches CropCanvasWidget to MODE_CORNERS) [#28]
│   ├── CropCanvasWidget (Drag crop box OR 4 perspective corners OR stamp anchor) ....... [#27, #28, #30]
│   └── Live Canvas Info Label (dimensions, crop px, rotation, perspective state)
└── [Right Panel: QTabWidget (4 Clean Tool Tabs) + Bottom Quick Versions]
    ├── Tab 1: "✨ Enhance" (CamScanner Modes: Original/Magic Color/B&W/Gray, Shadow Removal, Brightness/Contrast/Sharpness) [#29]
    ├── Tab 2: "🪪 Stick & Sheets"
    │   ├── Mode A: Smart 85.6x54mm ID Card Stick (ISO ID-1 @ 300 DPI + A4/4x6/Tight + Swap + Rot/Flip) [#33]
    │   ├── Mode B: Passport Photo Sheet (35x45mm / 2x2in, 6/8/12/20 copies, 4x6 / A4, cut guides) [#31]
    │   └── Mode C: Paper-Saver 2-in-1 / 4-in-1 A4 Sheet Composer .......................... [#32]
    ├── Tab 3: "✒ Stamp & Watermark"
    │   ├── Text Watermark (text, opacity, angle, font size, color) ........................ [#30]
    │   └── Image Signature / Stamp Overlay (Customer 'Signature' doc or browse PNG, scale, opacity, corner/canvas placement) [#30]
    └── Tab 4: "💾 Save & Target KB"
        ├── Rename Version / Update Main Doc Title, Output Format (JPEG/PNG/WEBP/TIFF/PDF) . [#34]
        ├── Target KB (20/50/100/200/500 KB presets + custom), Quality Slider, Max Width ... [#34]
        ├── Preview Output Size | Save as New Version | Save as New Doc | Export Copy ...... [#34]
        └── Compact Versions List (v1..vN: Preview, Copy Path, External, Print)
```

---

## 3. Complete Feature Matrix (#1–#34)

| # | Feature Name | Status | Engine / DB Module | UI Class & Exact Placement |
|---|---|---|---|---|
| **1** | **Live KPI Summary Strip (5 Cards)** | Existing | `app/db.py` (`get_dashboard_stats`) | `app/main.py` -> `CustomerDeskWindow` (`kpi_row` top cards) |
| **2** | **Interactive Work & Payment Calendar + Day Summary** | Existing | `app/db.py` (`get_calendar_events_map`, `get_day_anonymous_summary`) | `app/main.py` + `app/ui_theme.py` -> `StudioCalendarWidget` (left splitter pane) |
| **3** | **Date-wise Pending Tasks Table** | Existing | `app/db.py` (`get_upcoming_pending_task_counts`) | `app/main.py` -> `tbl_date_counts` (middle splitter pane) |
| **4** | **3-Day Urgent Expiring Menu** | Existing | `app/db.py` (`get_expiring_tasks`) | `app/main.py` -> `lst_expiring_3d` (right splitter pane) |
| **5** | **Instant Live Search + Quick Add + Customer Directory** | Existing | `app/db.py` (`search_customers`, `get_customer_by_code`, `create_customer`) | `app/main.py` -> Top Hero Bar (`ed_search`, `search_popup`, `ed_quick_name`) & `app/ui_profile_dialog.py` (`CustomerListDialog`) |
| **6** | **Global Udhaar (Pending Dues) List & Reminder** | New | `app/db.py` (`list_udhaar_customers`) | `app/ui_dashboard_tools.py` -> `UdhaarListDialog` (Dashboard Tools Strip: `📒 Udhaar List`) |
| **7** | **Reports & Visual Analytics Charts** | New | `app/db.py` (`get_analytics_summary`) | `app/ui_dashboard_tools.py` -> `ReportsChartsDialog` (`QPainter` bar/category charts; Dashboard Tools Strip: `📈 Reports`) |
| **8** | **Hot Folder Auto-Watcher** | New | `app/vault_ops_engine.py` (`scan_new_hot_files`) + `app/db.py` (`app_settings`) | `app/ui_dashboard_tools.py` -> `HotFolderWatcherService` (`QFileSystemWatcher`) + `HotFolderDialog` (Dashboard Tools Strip: `📥 Hot Folder`) |
| **9** | **Full Vault Backup & One-Click Restore** | New | `app/vault_ops_engine.py` (`create_full_backup_zip`, `restore_full_backup_zip`) | `app/ui_dashboard_tools.py` -> `BackupRestoreDialog` (Dashboard Tools Strip: `🛡 Backup/Restore`) |
| **10** | **CSV Ledger Export** | New | `app/vault_ops_engine.py` (`export_csv_report`) | `app/ui_dashboard_tools.py` -> `CsvExportDialog` (Dashboard Tools Strip: `📤 CSV Export`) |
| **11** | **App PIN Lock & Auto-Lock Screen** | New | `app/vault_ops_engine.py` (`hash_pin`, `verify_pin`) + `app/db.py` (`app_settings`) | `app/ui_dashboard_tools.py` -> `PinLockOverlay` + `PinSetupDialog` (Dashboard startup gate & Tools Strip: `🔒 PIN Lock`) |
| **12** | **Theme Toggle (Studio Dark ↔ Daylight Light)** | New | `app/db.py` (`app_settings`) | `app/ui_theme.py` (`STUDIO_QSS`, `LIGHT_STUDIO_QSS`, `apply_app_theme`) + `app/main.py` (Dashboard Tools Strip: `🌗 Theme`) |
| **13** | **Circular Glowing Avatar, Randomized ID & Contact Card** | Existing | `app/db.py` (`get_customer`, `get_financial_summary`, `set_customer_photo`) | `app/ui_profile_dialog.py` -> `CustomerProfileDialog` (top circular photo, `CUST-XXXXXX`, contact, stats pill) |
| **14** | **Family / Household Member Links** | New | `app/db.py` (`customer_links` table, `link_family_member`, `list_family_links`) | `app/ui_profile_dialog.py` -> `CustomerProfileDialog` (compact `Family Links` pill strip + `+ Link` picker) |
| **15** | **1-Click Copy Chips Toggle** | New | `QApplication.clipboard()` | `app/ui_profile_dialog.py` -> `CustomerProfileDialog` (`📋 Quick Copy` toggle revealing `[ID] [Phone] [Email] [Addr]` copy chips) |
| **16** | **4 Dedicated Navigation Popups (Docs, Tasks, History, Payments)** | Existing | `app/db.py` (documents, tasks, payments, history_logs) | `app/ui_profile_dialog.py` -> `CustomerProfileDialog` 2×2 `NavSectionButton` grid -> `CustomerDocumentsDialog`, `CustomerTasksDialog`, `CustomerHistoryDialog`, `CustomerPaymentsDialog` |
| **17** | **Print / Export Scannable QR ID Card** | New | `app/qr_wifi_engine.py` (`encode_qr_matrix`, `render_qr_id_card`) | `app/ui_profile_dialog.py` -> `CustomerProfileDialog` top utility button (`🪪 QR ID Card` -> preview/print/export PNG or PDF) |
| **18** | **Available Documents Checklist (10 Categories)** | Existing | `app/db.py` (`DEFAULT_DOC_CHECKLIST`, `get_document_availability`) | `app/ui_documents_dialog.py` -> `CustomerDocumentsDialog` (`grp_checklist` 5×2 grid) |
| **19** | **Documents & Immutable Versions Dual-Table + Preview** | Existing | `app/db.py` (`list_customer_documents`, `get_document`) | `app/ui_documents_dialog.py` (`tbl_docs` + `tbl_versions`) & `app/ui_doc_preview.py` (`DocumentPreviewDialog`) |
| **20** | **Drag & Drop Multi-File Upload** | New | `app/doc_engine.py` (`finalize_initial_vault_file`, `inspect_dimensions`) | `app/ui_documents_dialog.py` -> `CustomerDocumentsDialog` (`dragEnterEvent` / `dropEvent` onto dialog/table) |
| **21** | **Multi-File PDF Maker & Compressor** | New | `app/pdf_toolkit_engine.py` (`build_merged_pdf`) + `app/doc_engine.py` (`_fit_pdf_pages_to_kb`) | `app/ui_doc_tools_dialogs.py` -> `PdfMakerDialog` (Documents Toolbar: `📄 PDF Tools ▾ -> Make/Merge PDF`) |
| **22** | **Batch Flatbed / ADF Scanner** | Upgraded | `app/ui_widgets.py` (`_ScanWorker`, `scanimage`) + `app/pdf_toolkit_engine.py` | `app/ui_widgets.py` -> `ScanDocumentDialog` (Single & Multi-Page Batch tab; Documents Toolbar: `🖨 Scan / Batch`) |
| **23** | **Phone Wi-Fi QR Upload Server** | New | `app/qr_wifi_engine.py` (`WifiUploadServer`, `encode_qr_matrix`) | `app/ui_doc_tools_dialogs.py` -> `WifiQrUploadDialog` (Documents Toolbar: `📱 Wi-Fi QR Upload`) |
| **24** | **Customer ZIP Bundle Export** | New | `app/vault_ops_engine.py` (`export_customer_zip`) | `app/ui_documents_dialog.py` -> `CustomerDocumentsDialog` (Documents Toolbar: `📦 ZIP Bundle`) |
| **25** | **Soft-Delete Trash & Restore Bin** | New | `app/db.py` (`documents.deleted_at`, `soft_delete_document`, `restore_document`, `purge_document`) | `app/ui_doc_tools_dialogs.py` -> `TrashRestoreDialog` (Documents Toolbar: `🗑 Trash (N)`) |
| **26** | **PDF Split / Extract Pages, Lock & Unlock** | New | `app/pdf_toolkit_engine.py` (`split_pdf_pages`, `lock_pdf`, `unlock_pdf` via `gs`/`qpdf`) | `app/ui_doc_tools_dialogs.py` -> `PdfToolkitDialog` (Documents Toolbar: `📄 PDF Tools ▾ -> Split / Lock / Unlock`) |
| **27** | **Crop, Rotate (90° L/R, 180°), Flip (H/V) & Aspect Presets** | Existing | `app/doc_engine.py` (`apply_image_edits`) | `app/ui_crop_canvas.py` (`CropCanvasWidget`) & `app/ui_doc_studio.py` (`DocStudioDialog` top-left canvas toolbar) |
| **28** | **4-Corner Perspective Straighten (Dewarp)** | New | `app/image_lab_engine.py` (`compute_perspective_coeffs`, `warp_perspective`) | `app/ui_crop_canvas.py` (`MODE_CORNERS`) & `app/ui_doc_studio.py` (`DocStudioDialog` top-left `📐 4-Corner Straighten` toggle) |
| **29** | **CamScanner Document Enhance (Magic Color / B&W / Shadow)** | New | `app/image_lab_engine.py` (`enhance_document_image`) | `app/ui_doc_studio.py` -> `DocStudioDialog` Right `QTabWidget` Tab 1 (`✨ Enhance`) |
| **30** | **Watermark & Digital Signature / Stamp Overlay** | New | `app/image_lab_engine.py` (`apply_watermark_and_stamp`) | `app/ui_doc_studio.py` -> `DocStudioDialog` Right `QTabWidget` Tab 3 (`✒ Stamp & Watermark`) |
| **31** | **Passport Photo Sheet Maker (6/8/12/20 on 4×6 or A4)** | New | `app/image_lab_engine.py` (`compose_passport_sheet`) | `app/ui_doc_studio.py` -> `DocStudioDialog` Right `QTabWidget` Tab 2 (`🪪 Stick & Sheets -> Passport Sheet`) |
| **32** | **Paper-Saver 2-in-1 / 4-in-1 A4 Sheet Composer** | New | `app/image_lab_engine.py` (`compose_paper_saver_sheet`) | `app/ui_doc_studio.py` -> `DocStudioDialog` Right `QTabWidget` Tab 2 (`🪪 Stick & Sheets -> Paper-Saver 2/4-in-1`) |
| **33** | **Smart 85.6×54mm ISO ID Card Stick (Front + Back)** | Upgraded | `app/doc_engine.py` (`compose_stick_image`, `compose_smart_id_card_stick` @ 300 DPI `1011×638px`) | `app/ui_doc_studio.py` -> `DocStudioDialog` Right `QTabWidget` Tab 2 (`🪪 Stick & Sheets -> Smart ID Stick`) |
| **34** | **Rename, Format Convert, Resize & Exact Target KB + Versions** | Existing | `app/doc_engine.py` (`transform_document`, `_fit_lossy_to_kb`, `_fit_pdf_pages_to_kb`, `save_new_version_file`) | `app/ui_doc_studio.py` -> `DocStudioDialog` Right `QTabWidget` Tab 4 (`💾 Save & Target KB`) |

---

## 4. Database Schema Additions (`app/db.py`)

All new schema additions remain backward-compatible via `_ensure_column` and `CREATE TABLE IF NOT EXISTS`:

1. **`documents.deleted_at TEXT NOT NULL DEFAULT ''`** (#25)
   - `list_customer_documents()` filters `WHERE deleted_at = ''` by default.
   - `soft_delete_document()` sets `deleted_at = now_iso()` without deleting vault files; `purge_document()` removes DB rows and deletes files on disk.
2. **`customer_links` Table** (#14)
   - Columns: `id INTEGER PRIMARY KEY AUTOINCREMENT`, `customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE`, `related_customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE`, `relation TEXT NOT NULL DEFAULT 'Family'`, `created_at TEXT NOT NULL`, `UNIQUE(customer_id, related_customer_id)`.
3. **`app_settings` Key-Value Table** (#8, #11, #12)
   - Columns: `key TEXT PRIMARY KEY`, `value TEXT NOT NULL`, `updated_at TEXT NOT NULL`.
   - Keys: `theme_mode` (`"dark"` | `"light"`), `pin_hash` (`pbkdf2_hmac` string), `pin_idle_minutes`, `hot_folder_path`, `hot_folder_enabled`.

---

## 5. Non-Trivial Engine Contracts & Guardrails

- **Perspective Dewarp (#28):** Use `numpy.linalg.solve` on the 8×8 homography system mapping destination corners `(0,0), (w,0), (w,h), (0,h)` back to user-dragged source quad `(x_i, y_i)`, then `PIL.Image.transform((w, h), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)`. Zero `cv2` dependency required.
- **CamScanner Enhance (#29):** Estimate uneven lighting via downsampled Gaussian/box background blur (`PIL.ImageFilter.BoxBlur`), divide luminance in `float32` NumPy array (`img / bg * 255`), then apply S-curve contrast (`magic_color`) or Otsu/local threshold (`bw_scan`).
- **QR & Phone Wi-Fi Upload (#17, #23):** Pure-Python ISO-18004 byte-mode QR encoder renders crisp modules via `PIL.Image` (no `qrcode` package needed). `WifiUploadServer` binds to `(lan_ip, 0)` on a daemon thread, requires an ephemeral URL token (`/?t=<secret>`), validates filename sanitization, and emits uploaded paths via Qt signal to `CustomerDocumentsDialog`.
- **PDF Lock / Unlock / Split (#26):** Uses installed `gs` (`-dFirstPage`/`-dLastPage` for split; `-sOwnerPassword`/`-sUserPassword` for lock; `-sPDFPassword` for unlock) with `qpdf` fast-path if present and clear user error messages if an encrypted PDF has an incorrect password.
- **Image Processing Pipeline Order in `DocStudioDialog`:**
  1. Load Base Image / PDF Page
  2. 4-Corner Perspective Straighten (#28) *or* Crop + Rotate + Flip (#27)
  3. CamScanner Enhance (#29)
  4. Watermark & Signature/Stamp Overlay (#30)
  5. Optional Multi-Image Composition (Smart 85.6×54mm ID Stick #33 / Passport Sheet #31 / Paper-Saver 2-in-1 or 4-in-1 #32)
  6. Resize + Output Format Encode + Exact Target-KB Binary Search (#34)
