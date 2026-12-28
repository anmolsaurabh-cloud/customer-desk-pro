#!/usr/bin/env python3
"""Customer Desk Pro — High-Graphics Dashboard, Calendar, 3-Day Urgent Menu, Instant Search & Power Tools."""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

try:
    from hotpatch import activate_verified_hotpatches
except Exception:
    try:
        from app.hotpatch import activate_verified_hotpatches  # type: ignore[no-redef]
    except Exception:
        activate_verified_hotpatches = None  # type: ignore[assignment]

if activate_verified_hotpatches is not None:
    activate_verified_hotpatches()

from PySide6.QtCore import QDate, QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from db import Database, today_iso
from ui_dashboard_tools import (
    BackupRestoreDialog,
    CsvExportDialog,
    HotFolderDialog,
    HotFolderWatcherService,
    PinLockDialog,
    PinSetupDialog,
    ReportsChartsDialog,
    UdhaarListDialog,
)
from ui_doc_tools_dialogs import import_file_to_vault
from ui_profile_dialog import CustomerListDialog, CustomerProfileDialog
from ui_sync_dialog import SyncDialog
from sync_engine import sync_with_folder
from ui_theme import (
    AnimatedButton,
    StudioCalendarWidget,
    animate_window_entrance,
    apply_app_theme,
    apply_glow_shadow,
)
from ui_widgets import CustomerDialog


def _make_kpi_card(
    title: str,
    value: str = "0",
    accent: str = "#38BDF8",
    sub: str = "",
    featured: bool = False,
) -> tuple[QFrame, QLabel, QLabel]:
    card = QFrame()
    card.setMinimumHeight(96)
    bg_stop = "#1A2542" if featured else "#111A2E"
    card.setStyleSheet(
        f"QFrame {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {bg_stop}, stop:1 #0B1220); "
        f"border: 1px solid {'#F59E0B' if featured else '#1E2D4A'}; "
        f"border-left: 5px solid {accent}; border-radius: 12px; padding: 10px 14px; }}"
    )
    apply_glow_shadow(card, accent, blur=20 if featured else 14, alpha=85 if featured else 45)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(4, 2, 4, 2)
    lay.setSpacing(3)
    lbl_t = QLabel(title)
    lbl_t.setStyleSheet("font-size: 11px; font-weight: 600; color: #94A3B8; background: transparent; border: none;")
    lbl_v = QLabel(value)
    lbl_v.setStyleSheet("font-size: 24px; font-weight: 800; color: #F8FAFC; background: transparent; border: none;")
    lbl_s = QLabel(sub)
    lbl_s.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {accent}; background: transparent; border: none;")
    lay.addWidget(lbl_t)
    lay.addWidget(lbl_v)
    lay.addWidget(lbl_s)
    return card, lbl_v, lbl_s


class CustomerDeskWindow(QMainWindow):
    """Clean Main Dashboard with Calendar, Date-wise Pending, 3-Day Menu, Live Search & Compact Tools Strip."""

    def __init__(self, db: Database) -> None:
        super().__init__()
        self.db = db
        self._theme_mode = apply_app_theme(self.db.get_setting("theme_mode", "dark"))
        self._build_ui()
        self._setup_shortcuts()
        self._setup_hot_folder_watcher()
        self._run_startup_sync_if_enabled()
        self.refresh_dashboard()
        animate_window_entrance(self, duration=190)

    def _build_ui(self) -> None:
        self.setWindowTitle("Customer Desk Pro — Dashboard")
        self.resize(1380, 880)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(12)

        # ---- Top Glass Hero Bar ----
        hero = QFrame()
        hero.setStyleSheet(
            "QFrame { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0F172A, stop:0.5 #15223D, stop:1 #0F172A); "
            "border: 1px solid #263B63; border-radius: 14px; }"
        )
        apply_glow_shadow(hero, "#38BDF8", blur=22, alpha=50)
        top = QHBoxLayout(hero)
        top.setContentsMargins(14, 10, 14, 10)
        top.setSpacing(10)

        brand = QLabel("✦ CUSTOMER DESK")
        brand.setStyleSheet(
            "font-size: 15px; font-weight: 800; color: #38BDF8; letter-spacing: 0.8px; "
            "background: transparent; border: none; padding-right: 6px;"
        )
        top.addWidget(brand)

        btn_cust_list = AnimatedButton("👥 Customer List", glow_color="#6366F1")
        btn_cust_list.setProperty("accent", "primary")
        btn_cust_list.clicked.connect(self.open_customer_list_dialog)
        top.addWidget(btn_cust_list)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText(
            "🔍 Search Customer (ID, Name, Mobile, Doc, Task — Ctrl+F) — Click result or Enter..."
        )
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(self._on_search_text_changed)
        self.ed_search.returnPressed.connect(self._on_search_enter)
        self.ed_search.installEventFilter(self)
        top.addWidget(self.ed_search, 3)

        self.ed_quick_name = QLineEdit()
        self.ed_quick_name.setPlaceholderText("New Customer Name...")
        self.ed_quick_name.setMaximumWidth(210)
        self.ed_quick_name.returnPressed.connect(self.quick_create_customer)
        top.addWidget(self.ed_quick_name, 1)

        btn_quick_add = AnimatedButton("+ Quick Add", glow_color="#10B981")
        btn_quick_add.setProperty("accent", "emerald")
        btn_quick_add.clicked.connect(self.quick_create_customer)
        top.addWidget(btn_quick_add)

        btn_full_new = AnimatedButton("+ Full Profile", glow_color="#0EA5E9")
        btn_full_new.setProperty("accent", "cyan")
        btn_full_new.clicked.connect(self.open_new_customer_dialog)
        top.addWidget(btn_full_new)

        root.addWidget(hero)

        # ---- Top 5 High-Graphics KPI Cards ----
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        c_due_t, self.d_val_due_t, self.d_sub_due_t = _make_kpi_card(
            "Total Pending Tasks", "0", "#F59E0B", "0 expiring within 3 days", featured=True
        )
        c_cust, self.d_val_cust, _ = _make_kpi_card("Total Customers", "0", "#38BDF8", "Search or Customer List")
        c_done_t, self.d_val_done_t, _ = _make_kpi_card("Tasks Completed", "0", "#10B981", "Finished / Delivered")
        c_paid, self.d_val_paid, self.d_sub_paid = _make_kpi_card("Paise Collected", "₹ 0", "#22D3EE", "Today: ₹ 0")
        c_due_p, self.d_val_due_p, _ = _make_kpi_card("Paise Due (Baaki)", "₹ 0", "#F43F5E", "Pending balance")
        for c in (c_due_t, c_cust, c_done_t, c_paid, c_due_p):
            kpi_row.addWidget(c)
        root.addLayout(kpi_row)

        # ---- Center 3-Panel Splitter ----
        mid = QSplitter(Qt.Orientation.Horizontal)
        mid.setHandleWidth(8)
        root.addWidget(mid, 1)

        # 1) Left: Custom Calendar + Selected Date Summary
        cal_box = QGroupBox("📅 Interactive Work • Due Date Calendar")
        cal_lay = QVBoxLayout(cal_box)
        cal_lay.setSpacing(10)

        self.calendar = StudioCalendarWidget()
        self.calendar.clicked.connect(self._on_calendar_date_clicked)
        cal_lay.addWidget(self.calendar, 3)

        self.lbl_day_summary = QLabel("Select any date on the calendar to inspect task & payment totals.")
        self.lbl_day_summary.setWordWrap(True)
        self.lbl_day_summary.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #111B30, stop:1 #0B1220); "
            "border: 1px solid #263B63; border-left: 4px solid #38BDF8; "
            "border-radius: 10px; padding: 12px; font-size: 13px;"
        )
        cal_lay.addWidget(self.lbl_day_summary)
        mid.addWidget(cal_box)

        # 2) Middle: Date-wise Pending Tasks Count Table
        sched_box = QGroupBox("📊 Date-wise Pending Tasks (Kis Date Me Kitne Pending)")
        slay = QVBoxLayout(sched_box)
        slay.setSpacing(8)
        info_lbl = QLabel(
            "Har date me kitne pending / in-progress tasks hain yahan dikhte hain. "
            "Kisi bhi row par click karke calendar par woh date dekhein."
        )
        info_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")
        info_lbl.setWordWrap(True)
        slay.addWidget(info_lbl)

        self.tbl_date_counts = QTableWidget(0, 5)
        self.tbl_date_counts.setAlternatingRowColors(True)
        self.tbl_date_counts.setHorizontalHeaderLabels(["Due Date", "Status", "Pending", "In Prog", "Total"])
        self.tbl_date_counts.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tbl_date_counts.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_date_counts.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_date_counts.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_date_counts.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_date_counts.verticalHeader().setDefaultSectionSize(36)
        self.tbl_date_counts.verticalHeader().setVisible(False)
        self.tbl_date_counts.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_date_counts.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_date_counts.itemSelectionChanged.connect(self._on_schedule_row_selected)
        slay.addWidget(self.tbl_date_counts, 1)
        mid.addWidget(sched_box)

        # 3) Right: Compact 3-Day Urgent Menu + Expiring Docs Alert
        urgent_box = QGroupBox("⏰ 3 Days Urgent Menu (Jald Khatam Hone Wale)")
        urgent_box.setStyleSheet(
            "QGroupBox { background-color: #10172A; border: 1px solid #F59E0B; border-radius: 12px; "
            "margin-top: 14px; padding: 14px 12px 12px 12px; font-weight: 700; color: #FDE68A; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 8px; color: #F59E0B; }"
        )
        ulay = QVBoxLayout(urgent_box)
        ulay.setSpacing(8)

        self.lbl_urgent_sub = QLabel("Tasks due within the next 3 days appear at the top. Click to open ID Card.")
        self.lbl_urgent_sub.setStyleSheet("color: #FCD34D; font-size: 12px; font-weight: 500;")
        self.lbl_urgent_sub.setWordWrap(True)
        ulay.addWidget(self.lbl_urgent_sub)

        self.lst_expiring_3d = QListWidget()
        self.lst_expiring_3d.setSpacing(5)
        self.lst_expiring_3d.setWordWrap(True)
        self.lst_expiring_3d.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.lst_expiring_3d.itemClicked.connect(self._on_urgent_task_clicked)
        ulay.addWidget(self.lst_expiring_3d, 1)
        mid.addWidget(urgent_box)

        mid.setSizes([460, 480, 410])

        # ---- Bottom Compact Tools Strip + Status Bar ----
        tools_bar = QHBoxLayout()
        tools_bar.setSpacing(6)

        self.lbl_toast = QLabel("Dashboard ready.")
        self.lbl_toast.setStyleSheet(
            "background-color: #111B30; color: #38BDF8; border: 1px solid #263B63; "
            "border-radius: 8px; padding: 6px 12px; font-weight: 600;"
        )
        tools_bar.addWidget(self.lbl_toast, 1)

        btn_udhaar = QPushButton("📒 Udhaar List")
        btn_reports = QPushButton("📈 Reports")
        self.btn_hot_folder = QPushButton("📥 Hot Folder")
        self.btn_backup = QPushButton("🛡 Backup/Restore")
        btn_csv = QPushButton("📤 CSV Export")
        btn_sync = QPushButton("🔄 Sync")
        btn_pin = QPushButton("🔒 PIN Lock")
        self.btn_theme = QPushButton("🌗 Theme")

        for b in (btn_udhaar, btn_reports, self.btn_hot_folder, self.btn_backup, btn_csv, btn_sync, btn_pin, self.btn_theme):
            b.setStyleSheet("padding: 5px 10px; font-size: 12px;")
            tools_bar.addWidget(b)

        btn_udhaar.clicked.connect(self.open_udhaar_dialog)
        btn_reports.clicked.connect(self.open_reports_dialog)
        self.btn_hot_folder.clicked.connect(self.open_hot_folder_dialog)
        self.btn_backup.clicked.connect(self.open_backup_dialog)
        btn_csv.clicked.connect(self.open_csv_dialog)
        btn_sync.clicked.connect(self.open_sync_dialog)
        btn_pin.clicked.connect(self.open_pin_menu)
        self.btn_theme.clicked.connect(self.toggle_theme)

        root.addLayout(tools_bar)

        # ---- Floating Instant Clickable Search Dropdown ----
        self.search_popup = QListWidget(self)
        self.search_popup.setVisible(False)
        self.search_popup.setMaximumHeight(320)
        self.search_popup.setStyleSheet(
            "QListWidget { background-color: #0F172A; border: 1.5px solid #38BDF8; border-radius: 10px; padding: 4px; }"
            "QListWidget::item { padding: 8px 10px; border-bottom: 1px solid #1E293B; border-radius: 6px; }"
            "QListWidget::item:hover, QListWidget::item:selected { background-color: #1D4ED8; color: #FFFFFF; }"
        )
        apply_glow_shadow(self.search_popup, "#38BDF8", blur=26, alpha=140)
        self.search_popup.itemClicked.connect(self._on_search_popup_clicked)

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: self.ed_search.setFocus())
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.open_new_customer_dialog)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self.lock_app_now)

    def _setup_hot_folder_watcher(self) -> None:
        enabled = self.db.get_setting("hot_folder_enabled", "0") == "1"
        folder = self.db.get_setting("hot_folder_path", "") or str(Path.home() / "Downloads")
        self.hot_watcher = HotFolderWatcherService(folder=folder, enabled=enabled, parent=self)
        self.hot_watcher.newFilesDetected.connect(self._on_hot_files_detected)
        self._refresh_hot_folder_badge()

    def _refresh_hot_folder_badge(self) -> None:
        enabled = self.db.get_setting("hot_folder_enabled", "0") == "1"
        self.btn_hot_folder.setText("📥 Hot Folder: ON" if enabled else "📥 Hot Folder")

    def _on_hot_files_detected(self, paths: list[str]) -> None:
        if paths:
            self.toast(f"📥 {len(paths)} new file(s) detected in Hot Folder — click 'Hot Folder' to assign!")

    def _assign_hot_file_to_customer(self, file_path: str) -> None:
        custs = self.db.search_customers("")
        if not custs:
            QMessageBox.information(self, "Assign File", "Create a customer first.")
            return
        labels = [f"{c['customer_code']} — {c['name']}" for c in custs]
        choice, ok = QInputDialog.getItem(self, "Assign Hot Folder File", f"File: {Path(file_path).name}\nSelect Customer:", labels, 0, False)
        if not ok or not choice:
            return
        cust = custs[labels.index(choice)]
        import_file_to_vault(self.db, cust, file_path, category="Other", title=Path(file_path).stem.replace("_", " "), notes="Via Hot Folder")
        self.toast(f"Assigned {Path(file_path).name} to {cust['customer_code']}")
        self.refresh_dashboard()

    # ---------------- Event Filter / Positioning for Instant Search Popup ----------------

    def eventFilter(self, obj, event) -> bool:
        if obj is self.ed_search:
            if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
                if event.key() == Qt.Key.Key_Escape:
                    self.search_popup.hide()
                    return True
                if event.key() == Qt.Key.Key_Down and self.search_popup.isVisible() and self.search_popup.count() > 0:
                    row = min(self.search_popup.currentRow() + 1, self.search_popup.count() - 1)
                    self.search_popup.setCurrentRow(max(0, row))
                    return True
                if event.key() == Qt.Key.Key_Up and self.search_popup.isVisible() and self.search_popup.count() > 0:
                    row = max(0, self.search_popup.currentRow() - 1)
                    self.search_popup.setCurrentRow(row)
                    return True
            elif event.type() == QEvent.Type.FocusOut:
                QTimer.singleShot(160, self._hide_search_if_unfocused)
        return super().eventFilter(obj, event)

    def _hide_search_if_unfocused(self) -> None:
        if not self.ed_search.hasFocus() and not self.search_popup.hasFocus():
            self.search_popup.hide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.search_popup.isVisible():
            self._position_search_popup()

    def _position_search_popup(self) -> None:
        pos = self.ed_search.mapTo(self, QPoint(0, self.ed_search.height() + 4))
        w = max(self.ed_search.width(), 440)
        h = min(320, max(72, self.search_popup.count() * 54 + 14))
        self.search_popup.setGeometry(pos.x(), pos.y(), w, h)
        self.search_popup.raise_()

    def toast(self, msg: str) -> None:
        self.lbl_toast.setText(msg)
        QTimer.singleShot(5000, lambda: self.lbl_toast.setText("Dashboard ready.") if self.lbl_toast.text() == msg else None)

    # ---------------- Dashboard Refresh ----------------

    def refresh_dashboard(self) -> None:
        stats = self.db.get_dashboard_stats()
        expiring = self.db.get_expiring_tasks(days_ahead=3)
        exp_docs = self.db.get_expiring_documents(days_ahead=15)
        today_col = self.db.get_today_collection()

        self.d_val_due_t.setText(str(stats["due_tasks"]))
        self.d_sub_due_t.setText(
            f"{len(expiring)} expiring within 3 days" if expiring else "0 expiring within 3 days"
        )
        self.d_val_cust.setText(str(stats["customers"]))
        self.d_val_done_t.setText(str(stats["done_tasks"]))
        self.d_val_paid.setText(f"₹ {stats['total_paid']:.0f}")
        self.d_sub_paid.setText(f"Today: ₹ {today_col['total']:.0f} ({today_col['count']} pays)")
        self.d_val_due_p.setText(f"₹ {stats['total_due']:.0f}")

        self.calendar.set_events_map(self.db.get_calendar_events_map())
        self._refresh_date_wise_counts()
        self._refresh_expiring_menu(expiring, exp_docs)
        self._on_calendar_date_clicked(self.calendar.selectedDate())
        self._check_backup_reminder()

    def _check_backup_reminder(self) -> None:
        last_bk = self.db.get_setting("last_backup_at", "")
        if not last_bk:
            self.btn_backup.setText("🛡 Backup (Recommended)")
            return
        try:
            dt = datetime.strptime(last_bk[:10], "%Y-%m-%d").date()
            days = (datetime.now().date() - dt).days
            if days >= 7:
                self.btn_backup.setText(f"🛡 Backup ({days}d ago!)")
            else:
                self.btn_backup.setText("🛡 Backup/Restore")
        except ValueError:
            self.btn_backup.setText("🛡 Backup/Restore")

    def _refresh_date_wise_counts(self) -> None:
        today = today_iso()
        rows = self.db.get_upcoming_pending_task_counts()
        self.tbl_date_counts.setRowCount(0)
        for r, item in enumerate(rows):
            ddate = item["ddate"]
            self.tbl_date_counts.insertRow(r)
            self.tbl_date_counts.setItem(r, 0, QTableWidgetItem(ddate))

            if ddate == "No Due Date":
                tag, color = "Unscheduled", "#94A3B8"
            elif ddate < today:
                tag, color = "Overdue!", "#F43F5E"
            elif ddate == today:
                tag, color = "Today (Due)", "#F59E0B"
            else:
                tag, color = "Upcoming", "#38BDF8"

            it_tag = QTableWidgetItem(tag)
            it_tag.setForeground(QColor(color))
            self.tbl_date_counts.setItem(r, 1, it_tag)
            self.tbl_date_counts.setItem(r, 2, QTableWidgetItem(str(item["pending_cnt"])))
            self.tbl_date_counts.setItem(r, 3, QTableWidgetItem(str(item["in_progress_cnt"])))
            it_tot = QTableWidgetItem(str(item["total_open"]))
            it_tot.setForeground(QColor("#FDE68A"))
            self.tbl_date_counts.setItem(r, 4, it_tot)

    def _refresh_expiring_menu(self, expiring: list[dict], exp_docs: list[dict]) -> None:
        self.lst_expiring_3d.clear()
        if not expiring and not exp_docs:
            self.lbl_urgent_sub.setText("✅ All clear! Koi bhi task agle 3 din me expire nahi ho raha.")
            it = QListWidgetItem("✨ No urgent tasks due within the next 3 days.")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            it.setForeground(QColor("#34D399"))
            self.lst_expiring_3d.addItem(it)
            return

        self.lbl_urgent_sub.setText(f"🔥 {len(expiring)} task(s) due within 3 days — click any item to open ID Card:")
        for t in expiring:
            days = int(t.get("days_left", 999))
            if days < 0:
                badge, color = f"🚨 OVERDUE ({abs(days)}d ago)", "#FB7185"
            elif days == 0:
                badge, color = "🔥 TODAY (Ends Today)", "#F59E0B"
            elif days == 1:
                badge, color = "⏳ 1 DAY LEFT", "#FBBF24"
            else:
                badge, color = f"⏳ {days} DAYS LEFT", "#38BDF8"

            txt = (
                f"{badge}  •  {t['title']}\n"
                f"   ID: {t['customer_code']}  |  Due: {t['due_date']}  |  {t['status']}"
            )
            it = QListWidgetItem(txt)
            it.setForeground(QColor(color))
            it.setData(Qt.ItemDataRole.UserRole, int(t["customer_id"]))
            self.lst_expiring_3d.addItem(it)

        for d in exp_docs:
            days = int(d.get("days_left", 999))
            txt = f"🪪 DOC EXPIRING ({days}d)  •  {d['title']}\n   ID: {d['customer_code']}  |  Valid Till: {d['expiry_date']}"
            it = QListWidgetItem(txt)
            it.setForeground(QColor("#C084FC"))
            it.setData(Qt.ItemDataRole.UserRole, int(d["customer_id"]))
            self.lst_expiring_3d.addItem(it)

    def _on_urgent_task_clicked(self, item: QListWidgetItem) -> None:
        cid = item.data(Qt.ItemDataRole.UserRole)
        if cid:
            self.open_customer_profile(int(cid))

    def _on_schedule_row_selected(self) -> None:
        row = self.tbl_date_counts.currentRow()
        if row < 0:
            return
        ddate = self.tbl_date_counts.item(row, 0).text()
        qd = QDate.fromString(ddate, "yyyy-MM-dd")
        if qd.isValid():
            self.calendar.setSelectedDate(qd)
            self._on_calendar_date_clicked(qd)

    def _on_calendar_date_clicked(self, qdate: QDate) -> None:
        dstr = qdate.toString("yyyy-MM-dd")
        s = self.db.get_day_anonymous_summary(dstr)
        self.lbl_day_summary.setText(
            f"<b style='color:#38BDF8;font-size:14px;'>Date: {s['date']}</b><br>"
            f"⏳ Pending Tasks: <b style='color:#F59E0B;'>{s['due_tasks']}</b>   •   "
            f"✅ Completed: <b style='color:#10B981;'>{s['done_tasks']}</b><br>"
            f"💰 Payments: <b>{s['pay_count']}</b>   •   "
            f"Collected: <b style='color:#22D3EE;'>₹{s['pay_total']:.2f}</b>"
        )

    # ---------------- Dashboard Tools Strip Dialogs ----------------

    def open_udhaar_dialog(self) -> None:
        dlg = UdhaarListDialog(self.db, on_open_profile=self.open_customer_profile, parent=self)
        dlg.exec()
        self.refresh_dashboard()

    def open_reports_dialog(self) -> None:
        dlg = ReportsChartsDialog(self.db, parent=self)
        dlg.exec()

    def open_hot_folder_dialog(self) -> None:
        dlg = HotFolderDialog(self.db, on_assign_file=self._assign_hot_file_to_customer, watcher=self.hot_watcher, parent=self)
        dlg.exec()
        self._refresh_hot_folder_badge()

    def open_backup_dialog(self) -> None:
        dlg = BackupRestoreDialog(self.db, on_restored=self.refresh_dashboard, parent=self)
        dlg.exec()
        self.refresh_dashboard()

    def open_csv_dialog(self) -> None:
        dlg = CsvExportDialog(self.db, parent=self)
        dlg.exec()

    def _run_startup_sync_if_enabled(self) -> None:
        if self.db.get_setting("sync_auto_startup", "0") == "1":
            folder = self.db.get_setting("sync_folder_path", "")
            if folder and os.path.isdir(folder):
                try:
                    sync_with_folder(self.db, folder)
                except Exception:
                    pass

    def open_sync_dialog(self) -> None:
        dlg = SyncDialog(self.db, on_synced=self.refresh_dashboard, parent=self)
        dlg.exec()
        self.refresh_dashboard()

    def open_pin_menu(self) -> None:
        if self.db.get_setting("pin_hash", ""):
            ans = QMessageBox.question(
                self,
                "App PIN Lock",
                "PIN Lock is active.\nClick 'Yes' to Lock Screen Now, or 'No' to Change/Disable PIN.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self.lock_app_now()
                return
            if ans == QMessageBox.StandardButton.Cancel:
                return
        dlg = PinSetupDialog(self.db, parent=self)
        dlg.exec()

    def lock_app_now(self) -> None:
        if not self.db.get_setting("pin_hash", ""):
            dlg = PinSetupDialog(self.db, parent=self)
            if not dlg.exec():
                return
        if self.db.get_setting("pin_hash", ""):
            lock = PinLockDialog(self.db, parent=self)
            if not lock.exec():
                self.close()

    def toggle_theme(self) -> None:
        is_dark = self._theme_mode in ("dark", "frost-obsidian", "aurora-velvet", "emerald-glass")
        next_mode = "light" if is_dark else "dark"
        self._theme_mode = apply_app_theme(next_mode)
        self.db.set_setting("theme_mode", self._theme_mode)
        self.toast(f"Theme switched to {self._theme_mode.title()} mode.")

    # ---------------- Search & Profile Popup ----------------

    def _on_search_text_changed(self, text: str) -> None:
        q = text.strip()
        if not q:
            self.search_popup.hide()
            return
        matches = self.db.search_customers(q)[:10]
        self.search_popup.clear()
        if not matches:
            it = QListWidgetItem(f"No customer found for '{q}'")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            it.setForeground(QColor("#94A3B8"))
            self.search_popup.addItem(it)
        else:
            for c in matches:
                net = max(0.0, float(c["total_fee"]) - float(c["task_discount"]) - float(c["pay_discount"]))
                due = max(0.0, net - float(c["total_paid"]))
                txt = (
                    f"🆔 {c['customer_code']}  —  {c['name']}   (📞 {c['phone'] or '-'})\n"
                    f"     📁 Docs: {c['doc_count']}  •  ⏳ Pending: {c['open_tasks']}  •  💰 Due: ₹{due:.0f}"
                )
                it = QListWidgetItem(txt)
                it.setData(Qt.ItemDataRole.UserRole, int(c["id"]))
                self.search_popup.addItem(it)
            self.search_popup.setCurrentRow(0)
        self._position_search_popup()
        self.search_popup.show()

    def _on_search_popup_clicked(self, item: QListWidgetItem) -> None:
        cid = item.data(Qt.ItemDataRole.UserRole)
        if not cid:
            return
        self.search_popup.hide()
        self.ed_search.clear()
        self.open_customer_profile(int(cid))

    def open_customer_profile(self, customer_id: int) -> None:
        self.search_popup.hide()
        dlg = CustomerProfileDialog(self.db, customer_id, parent=self)
        dlg.exec()
        self.refresh_dashboard()

    def open_customer_list_dialog(self) -> None:
        self.search_popup.hide()
        dlg = CustomerListDialog(self.db, on_open_profile=self.open_customer_profile, parent=self)
        dlg.exec()

    def _on_search_enter(self) -> None:
        if self.search_popup.isVisible() and self.search_popup.currentItem():
            cid = self.search_popup.currentItem().data(Qt.ItemDataRole.UserRole)
            if cid:
                self.search_popup.hide()
                self.ed_search.clear()
                self.open_customer_profile(int(cid))
                return

        q = self.ed_search.text().strip()
        if not q:
            return
        exact_code = self.db.get_customer_by_code(q)
        if exact_code:
            self.search_popup.hide()
            self.ed_search.clear()
            self.open_customer_profile(exact_code["id"])
            return
        matches = self.db.search_customers(q)
        if len(matches) == 1:
            self.search_popup.hide()
            self.ed_search.clear()
            self.open_customer_profile(matches[0]["id"])
        elif len(matches) > 1:
            self.search_popup.hide()
            dlg = CustomerListDialog(self.db, on_open_profile=self.open_customer_profile, parent=self)
            dlg.ed_filter.setText(q)
            dlg.exec()
        else:
            QMessageBox.information(self, "Search", f"No customer matched '{q}'.")

    def quick_create_customer(self) -> None:
        name = self.ed_quick_name.text().strip()
        if not name:
            return
        matches = [c for c in self.db.search_customers(name) if c["name"].strip().lower() == name.lower()]
        if matches:
            ans = QMessageBox.question(
                self,
                "Customer Already Exists",
                f"'{matches[0]['name']}' ({matches[0]['customer_code']}) already exists.\nOpen existing ID Card?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            )
            if ans == QMessageBox.StandardButton.Cancel:
                return
            if ans == QMessageBox.StandardButton.Yes:
                self.ed_quick_name.clear()
                self.open_customer_profile(matches[0]["id"])
                return

        cust = self.db.create_customer(name=name)
        self.ed_quick_name.clear()
        self.toast(f"Created {cust['customer_code']} ({cust['name']})")
        self.open_customer_profile(cust["id"])

    def open_new_customer_dialog(self) -> None:
        dlg = CustomerDialog(prefill_name=self.ed_quick_name.text().strip(), parent=self)
        if dlg.exec():
            cust = self.db.create_customer(**dlg.values())
            self.ed_quick_name.clear()
            self.toast(f"Created {cust['customer_code']} ({cust['name']})")
            self.open_customer_profile(cust["id"])


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Customer Desk Pro")
    for icon_cand in (
        Path(__file__).resolve().parent / "logo.svg",
        Path(__file__).resolve().parent.parent / "portal" / "static" / "logo.svg",
    ):
        if icon_cand.is_file():
            app.setWindowIcon(QIcon(str(icon_cand)))
            break
    data_dir = os.environ.get("CUSTOMER_DESK_DATA")
    db = Database(data_dir=data_dir)
    apply_app_theme(db.get_setting("theme_mode", "frost-obsidian"))

    if db.get_setting("pin_hash", ""):
        lock = PinLockDialog(db)
        if not lock.exec():
            return 0

    if os.environ.get("CDP_REQUIRE_PORTAL_LOGIN", "1") == "1":
        try:
            from ui_portal_login import PortalLoginDialog
            from ui_customer_window import CustomerPortalWindow
            from ui_admin_window import AdminPortalWindow
        except ImportError:
            from app.ui_portal_login import PortalLoginDialog  # type: ignore[no-redef]
            from app.ui_customer_window import CustomerPortalWindow  # type: ignore[no-redef]
            from app.ui_admin_window import AdminPortalWindow  # type: ignore[no-redef]

        while True:
            login_dlg = PortalLoginDialog()
            if not login_dlg.exec():
                return 0
            portal_url = login_dlg.url_edit.text().strip()
            if login_dlg.role_mode == "customer":
                win_portal = CustomerPortalWindow(portal_url, login_dlg.session_token, login_dlg.user_info)
            elif login_dlg.role_mode == "admin":
                win_portal = AdminPortalWindow(portal_url, login_dlg.session_token, login_dlg.user_info)
            else:
                return 0
            win_portal.exec()
            if not getattr(win_portal, "sign_out_requested", False):
                return 0

    win = CustomerDeskWindow(db)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
