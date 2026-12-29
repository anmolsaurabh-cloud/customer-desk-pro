"""Dashboard Power Tools for Customer Desk Pro:
- Udhaar (Pending Dues) List & Payment Reminder Dialog
- Revenue & Analytics Charts Dialog with custom QPainter _BarChartWidget
- Hot-Folder Watcher Service (QFileSystemWatcher + 4s QTimer fallback) & Dialog
- Full Database + Vault Backup & Restore Dialog
- Excel-Ready CSV Ledger Export Dialog
- App PIN Lock Setup & Centered Glass Unlock Dialog
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QFileSystemWatcher, QObject, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QIntValidator,
    QLinearGradient,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

try:
    from . import vault_ops_engine
    from .db import Database
    from .ui_theme import (
        AnimatedButton,
        animate_window_entrance,
        apply_app_theme,
        apply_glow_shadow,
        load_saved_theme_id,
    )
    from .ui_widgets import PaymentDialog
except ImportError:  # pragma: no cover - direct script execution fallback
    import vault_ops_engine  # type: ignore
    from db import Database  # type: ignore
    from ui_theme import (  # type: ignore
        AnimatedButton,
        animate_window_entrance,
        apply_app_theme,
        apply_glow_shadow,
        load_saved_theme_id,
    )
    from ui_widgets import PaymentDialog  # type: ignore


def _ensure_studio_theme() -> None:
    """Apply the saved theme if the QApplication does not already have a theme stylesheet."""
    app = QApplication.instance()
    if app is not None and not app.styleSheet():
        apply_app_theme(load_saved_theme_id(), persist=False)


def _make_kpi_tile(title: str, value: str, sub: str, accent: str) -> tuple[QFrame, QLabel, QLabel]:
    """Create a compact glowing KPI tile matching the Studio dashboard aesthetic."""
    card = QFrame()
    card.setMinimumHeight(88)
    card.setStyleSheet(
        f"QFrame {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #111A2E, stop:1 #0B1220); "
        f"border: 1px solid #1E2D4A; border-left: 4px solid {accent}; border-radius: 12px; padding: 8px 12px; }}"
    )
    apply_glow_shadow(card, accent, blur=14, alpha=45)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(4, 2, 4, 2)
    lay.setSpacing(2)

    lbl_t = QLabel(title)
    lbl_t.setStyleSheet("font-size: 11px; font-weight: 600; color: #94A3B8; background: transparent; border: none;")
    lbl_v = QLabel(value)
    lbl_v.setStyleSheet("font-size: 20px; font-weight: 800; color: #F8FAFC; background: transparent; border: none;")
    lbl_s = QLabel(sub)
    lbl_s.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {accent}; background: transparent; border: none;")

    lay.addWidget(lbl_t)
    lay.addWidget(lbl_v)
    lay.addWidget(lbl_s)
    return card, lbl_v, lbl_s


def build_udhaar_reminder(cust: dict[str, Any]) -> str:
    """Build a polite Hindi/English payment reminder message for clipboard sharing."""
    name = str(cust.get("name") or "Customer")
    code = str(cust.get("customer_code") or "")
    due = float(cust.get("balance_due", 0.0))
    return (
        f"Namaste {name} ji ({code}),\n"
        f"Aapka Customer Desk Pro par ₹{due:,.2f} balance due hai. "
        f"Kripya jaldi payment clear kar dein. Dhanyavaad!\n"
        f"(Friendly reminder: ₹{due:,.2f} is pending on your account {code}. Thank you!)"
    )


# =============================================================================
# 1. Udhaar List Dialog (Pending Dues Ledger)
# =============================================================================


class UdhaarListDialog(QDialog):
    """Shows ONLY customers with balance_due > 0, sorted highest due first."""

    def __init__(
        self,
        db: Database,
        on_open_profile: Callable[[int], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        _ensure_studio_theme()
        self.db = db
        self.on_open_profile = on_open_profile
        self._rows_cache: list[dict[str, Any]] = []

        self.setWindowTitle("Udhaar / Pending Dues Ledger")
        self.resize(980, 600)
        self._build_ui()
        self.refresh()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr_row = QHBoxLayout()
        title = QLabel("💰 Udhaar / Pending Dues (Highest Balance First)")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #F59E0B;")
        self.lbl_summary = QLabel("0 customers • Total Due ₹0.00")
        self.lbl_summary.setStyleSheet(
            "background-color: #1E1B4B; color: #FDE68A; border: 1px solid #F59E0B; "
            "border-radius: 10px; padding: 5px 12px; font-weight: 700;"
        )
        hdr_row.addWidget(title)
        hdr_row.addStretch()
        hdr_row.addWidget(self.lbl_summary)
        lay.addLayout(hdr_row)

        filter_row = QHBoxLayout()
        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText("🔍 Filter Udhaar list by Code, Name, or Mobile...")
        self.ed_filter.setClearButtonEnabled(True)
        self.ed_filter.textChanged.connect(self._render_rows)
        btn_refresh = AnimatedButton("↻ Refresh", glow_color="#38BDF8")
        btn_refresh.clicked.connect(self.refresh)
        filter_row.addWidget(self.ed_filter, 1)
        filter_row.addWidget(btn_refresh)
        lay.addLayout(filter_row)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Code", "Name", "Mobile", "Billed ₹", "Paid ₹", "Balance Due ₹", "Actions"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(6, 300)
        lay.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        self.lbl_status = QLabel("Tip: Click 'Copy Reminder' to copy a ready Hindi/English WhatsApp reminder.")
        self.lbl_status.setStyleSheet("color: #94A3B8; font-size: 12px;")
        btn_close = AnimatedButton("Close", glow_color="#64748B")
        btn_close.clicked.connect(self.accept)
        bottom.addWidget(self.lbl_status, 1)
        bottom.addWidget(btn_close)
        lay.addLayout(bottom)

    def refresh(self) -> None:
        self._rows_cache = self.db.list_udhaar_customers()
        self._render_rows()

    def _render_rows(self) -> None:
        needle = self.ed_filter.text().strip().lower()
        filtered = [
            c
            for c in self._rows_cache
            if not needle
            or needle in str(c.get("customer_code", "")).lower()
            or needle in str(c.get("name", "")).lower()
            or needle in str(c.get("phone", "")).lower()
        ]

        total_due = sum(float(c.get("balance_due", 0.0)) for c in self._rows_cache)
        self.lbl_summary.setText(
            f"{len(self._rows_cache)} customer(s) • Total Due ₹{total_due:,.2f}"
        )

        self.table.setRowCount(0)
        for row_idx, c in enumerate(filtered):
            self.table.insertRow(row_idx)
            self.table.setRowHeight(row_idx, 46)

            cid = int(c["id"])
            billed = float(c.get("net_payable", 0.0))
            paid = float(c.get("total_paid", 0.0))
            due = float(c.get("balance_due", 0.0))

            it_code = QTableWidgetItem(str(c.get("customer_code") or ""))
            it_name = QTableWidgetItem(str(c.get("name") or ""))
            it_phone = QTableWidgetItem(str(c.get("phone") or "-"))
            it_billed = QTableWidgetItem(f"₹{billed:,.2f}")
            it_paid = QTableWidgetItem(f"₹{paid:,.2f}")
            it_due = QTableWidgetItem(f"₹{due:,.2f}")

            for num_item in (it_billed, it_paid, it_due):
                num_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_due.setForeground(QColor("#FBBF24"))
            f_bold = it_due.font()
            f_bold.setBold(True)
            it_due.setFont(f_bold)

            self.table.setItem(row_idx, 0, it_code)
            self.table.setItem(row_idx, 1, it_name)
            self.table.setItem(row_idx, 2, it_phone)
            self.table.setItem(row_idx, 3, it_billed)
            self.table.setItem(row_idx, 4, it_paid)
            self.table.setItem(row_idx, 5, it_due)

            act_widget = QWidget()
            act_widget.setStyleSheet("background: transparent;")
            act_lay = QHBoxLayout(act_widget)
            act_lay.setContentsMargins(4, 4, 4, 4)
            act_lay.setSpacing(6)

            btn_pay = AnimatedButton("Pay ₹", glow_color="#10B981")
            btn_pay.setProperty("accent", "emerald")
            btn_pay.setStyleSheet("padding: 4px 10px; font-size: 11px;")
            btn_pay.clicked.connect(lambda _chk=False, cust_id=cid: self.open_pay_dialog(cust_id))

            btn_copy = AnimatedButton("Copy Reminder", glow_color="#38BDF8")
            btn_copy.setProperty("accent", "cyan")
            btn_copy.setStyleSheet("padding: 4px 10px; font-size: 11px;")
            btn_copy.clicked.connect(lambda _chk=False, cust=dict(c): self.copy_reminder(cust))

            btn_card = AnimatedButton("Open ID Card", glow_color="#6366F1")
            btn_card.setProperty("accent", "primary")
            btn_card.setStyleSheet("padding: 4px 10px; font-size: 11px;")
            btn_card.clicked.connect(lambda _chk=False, cust_id=cid: self._open_profile(cust_id))

            act_lay.addWidget(btn_pay)
            act_lay.addWidget(btn_copy)
            act_lay.addWidget(btn_card)
            self.table.setCellWidget(row_idx, 6, act_widget)

    def copy_reminder(self, cust: dict[str, Any]) -> str:
        msg = build_udhaar_reminder(cust)
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(msg)
        self.lbl_status.setText(
            f"✅ Copied payment reminder for {cust.get('name', 'Customer')} "
            f"(₹{float(cust.get('balance_due', 0.0)):,.2f}) to clipboard!"
        )
        self.lbl_status.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 700;")
        return msg

    def open_pay_dialog(self, customer_id: int) -> None:
        tasks = self.db.list_customer_tasks(customer_id)
        dlg = PaymentDialog(tasks=tasks, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        self.db.add_payment(
            customer_id,
            amount=vals["amount"],
            discount=vals["discount"],
            mode=vals["mode"],
            task_id=vals["task_id"],
            note=vals["note"],
            paid_date=vals["paid_date"],
        )
        self.refresh()
        self.lbl_status.setText(f"✅ Recorded payment of ₹{vals['amount']:,.2f}.")
        self.lbl_status.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 700;")
        if self.parent() is not None and hasattr(self.parent(), "refresh_all"):
            self.parent().refresh_all()

    def _open_profile(self, customer_id: int) -> None:
        if callable(self.on_open_profile):
            self.on_open_profile(customer_id)
            self.refresh()


# =============================================================================
# 2. Reports & Custom QPainter Bar Chart Widget
# =============================================================================


class _BarChartWidget(QWidget):
    """Custom QPainter vertical/horizontal gradient bar chart widget."""

    def __init__(
        self,
        title: str,
        orientation: str = "vertical",
        bar_start: str = "#38BDF8",
        bar_end: str = "#6366F1",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title = title
        self._orientation = "horizontal" if orientation == "horizontal" else "vertical"
        self._bar_start = QColor(bar_start)
        self._bar_end = QColor(bar_end)
        self._items: list[tuple[str, float, str]] = []
        self.setMinimumHeight(250)
        self.setMinimumWidth(340)

    def set_data(self, items: list[tuple[str, float, str]]) -> None:
        """Set chart bars as [(label, value, sublabel), ...]."""
        self._items = list(items)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QColor("#0F172A"))
        bg.setColorAt(1.0, QColor("#090F1E"))
        painter.setBrush(QBrush(bg))
        painter.setPen(QPen(QColor("#1E2D4A"), 1.2))
        painter.drawRoundedRect(rect, 12.0, 12.0)

        # Header
        tf = QFont(painter.font())
        tf.setBold(True)
        tf.setPointSize(11)
        painter.setFont(tf)
        painter.setPen(QColor("#E2E8F0"))
        painter.drawText(QRectF(rect.left() + 16, rect.top() + 10, rect.width() - 32, 24), self._title)

        plot = rect.adjusted(18, 44, -18, -16)
        if not self._items:
            ef = QFont(painter.font())
            ef.setBold(False)
            ef.setPointSize(10)
            painter.setFont(ef)
            painter.setPen(QColor("#64748B"))
            painter.drawText(plot, Qt.AlignmentFlag.AlignCenter, "No analytics data recorded yet.")
            painter.end()
            return

        max_val = max((max(0.0, v) for _lbl, v, _sub in self._items), default=0.0)
        if max_val <= 0.0:
            max_val = 1.0

        if self._orientation == "vertical":
            self._paint_vertical(painter, plot, max_val)
        else:
            self._paint_horizontal(painter, plot, max_val)
        painter.end()

    def _paint_vertical(self, painter: QPainter, plot: QRectF, max_val: float) -> None:
        chart_area = plot.adjusted(44, 14, -8, -34)
        if chart_area.width() <= 20 or chart_area.height() <= 20:
            return

        # Subtle horizontal gridlines
        grid_pen = QPen(QColor("#1E293B"), 1.0, Qt.PenStyle.DashLine)
        lbl_font = QFont(painter.font())
        lbl_font.setBold(False)
        lbl_font.setPointSize(8)
        painter.setFont(lbl_font)

        for step in range(4):
            frac = step / 3.0
            y = chart_area.bottom() - frac * chart_area.height()
            painter.setPen(grid_pen)
            painter.drawLine(int(chart_area.left()), int(y), int(chart_area.right()), int(y))
            painter.setPen(QColor("#64748B"))
            tick_val = max_val * frac
            painter.drawText(
                QRectF(plot.left(), y - 8, 40, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"₹{tick_val:,.0f}",
            )

        items = self._items[-10:]
        n = len(items)
        slot_w = chart_area.width() / max(1, n)
        bar_w = min(46.0, max(12.0, slot_w * 0.56))

        for idx, (label, value, _sub) in enumerate(items):
            ratio = max(0.0, value) / max_val
            bar_h = max(4.0 if value > 0 else 0.0, ratio * chart_area.height())
            cx = chart_area.left() + (idx + 0.5) * slot_w
            bx = cx - bar_w / 2.0
            by = chart_area.bottom() - bar_h
            brect = QRectF(bx, by, bar_w, bar_h)

            if bar_h > 0:
                grad = QLinearGradient(brect.topLeft(), brect.bottomLeft())
                grad.setColorAt(0.0, self._bar_start)
                grad.setColorAt(1.0, self._bar_end)
                painter.setBrush(QBrush(grad))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(brect, 5.0, 5.0)

            painter.setPen(QColor("#E2E8F0"))
            painter.drawText(
                QRectF(cx - slot_w / 2.0, max(plot.top(), by - 18), slot_w, 16),
                Qt.AlignmentFlag.AlignCenter,
                f"₹{value:,.0f}",
            )
            painter.setPen(QColor("#94A3B8"))
            short_lbl = label if len(label) <= 9 else label[-7:]
            painter.drawText(
                QRectF(cx - slot_w / 2.0, chart_area.bottom() + 4, slot_w, 24),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                short_lbl,
            )

    def _paint_horizontal(self, painter: QPainter, plot: QRectF, max_val: float) -> None:
        items = self._items[:8]
        n = len(items)
        row_h = min(36.0, plot.height() / max(1, n))
        lbl_w = min(160.0, plot.width() * 0.34)
        val_w = 88.0
        bar_area_w = max(40.0, plot.width() - lbl_w - val_w - 16.0)

        f = QFont(painter.font())
        f.setPointSize(9)
        f.setBold(False)
        painter.setFont(f)
        fm = painter.fontMetrics()

        for idx, (label, value, sub) in enumerate(items):
            ry = plot.top() + idx * row_h
            bar_h = min(18.0, row_h * 0.56)
            by = ry + (row_h - bar_h) / 2.0

            lbl_text = fm.elidedText(f"{label} {sub}".strip(), Qt.TextElideMode.ElideRight, int(lbl_w - 8))
            painter.setPen(QColor("#CBD5E1"))
            painter.drawText(
                QRectF(plot.left(), ry, lbl_w - 8, row_h),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                lbl_text,
            )

            track = QRectF(plot.left() + lbl_w, by, bar_area_w, bar_h)
            painter.setBrush(QColor("#172542"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(track, 5.0, 5.0)

            fill_w = max(6.0 if value > 0 else 0.0, (max(0.0, value) / max_val) * bar_area_w)
            if fill_w > 0:
                fill = QRectF(track.left(), by, min(fill_w, bar_area_w), bar_h)
                grad = QLinearGradient(fill.topLeft(), fill.topRight())
                grad.setColorAt(0.0, self._bar_start)
                grad.setColorAt(1.0, self._bar_end)
                painter.setBrush(QBrush(grad))
                painter.drawRoundedRect(fill, 5.0, 5.0)

            painter.setPen(QColor("#F8FAFC"))
            painter.drawText(
                QRectF(track.right() + 8, ry, val_w, row_h),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"₹{value:,.0f}",
            )


class ReportsChartsDialog(QDialog):
    """Financial KPIs + custom QPainter Monthly Collections & Service Category charts."""

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        _ensure_studio_theme()
        self.db = db
        self.setWindowTitle("Revenue Reports & Analytics Charts")
        self.resize(980, 700)
        self._build_ui()
        self.refresh()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        lbl = QLabel("📊 Business Revenue, Today's Collection & Service Analytics")
        lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #38BDF8;")
        btn_refresh = AnimatedButton("↻ Refresh", glow_color="#38BDF8")
        btn_refresh.clicked.connect(self.refresh)
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(btn_refresh)
        lay.addLayout(hdr)

        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(10)
        c_rev, self.v_rev, self.s_rev = _make_kpi_tile("Total Revenue", "₹0.00", "Paid across all tasks", "#10B981")
        c_due, self.v_due, self.s_due = _make_kpi_tile("Total Due (Udhaar)", "₹0.00", "Pending collection", "#F59E0B")
        c_today, self.v_today, self.s_today = _make_kpi_tile("Today's Collection ₹", "₹0.00", "0 payments today", "#38BDF8")
        c_print, self.v_print, self.s_print = _make_kpi_tile("Total Prints & Revenue", "0", "0 pages • ₹0.00", "#818CF8")
        kpi_grid.addWidget(c_rev, 0, 0)
        kpi_grid.addWidget(c_due, 0, 1)
        kpi_grid.addWidget(c_today, 0, 2)
        kpi_grid.addWidget(c_print, 0, 3)
        lay.addLayout(kpi_grid)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        charts_host = QWidget()
        charts_lay = QVBoxLayout(charts_host)
        charts_lay.setContentsMargins(0, 0, 0, 0)
        charts_lay.setSpacing(12)

        self.monthly_chart = _BarChartWidget(
            "Monthly Collections (₹)",
            orientation="vertical",
            bar_start="#38BDF8",
            bar_end="#4F46E5",
        )
        self.category_chart = _BarChartWidget(
            "Revenue by Service Category (₹)",
            orientation="horizontal",
            bar_start="#10B981",
            bar_end="#0EA5E9",
        )
        charts_lay.addWidget(self.monthly_chart)
        charts_lay.addWidget(self.category_chart)
        scroll.setWidget(charts_host)
        lay.addWidget(scroll, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = AnimatedButton("Close", glow_color="#64748B")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        lay.addLayout(foot)

    def refresh(self) -> None:
        summary = self.db.get_analytics_summary()
        today = self.db.get_today_collection()

        stats = summary.get("stats", {})
        prints = summary.get("prints", {})
        monthly = summary.get("monthly_payments", [])
        categories = summary.get("task_categories", [])

        total_paid = float(stats.get("total_paid", 0.0))
        total_billed = float(stats.get("total_billed", 0.0))
        total_due = float(stats.get("total_due", 0.0))
        due_tasks = int(stats.get("due_tasks", 0))

        self.v_rev.setText(f"₹{total_paid:,.2f}")
        self.s_rev.setText(f"Billed: ₹{total_billed:,.2f}")

        self.v_due.setText(f"₹{total_due:,.2f}")
        self.s_due.setText(f"{due_tasks} open task(s)")

        self.v_today.setText(f"₹{float(today.get('total', 0.0)):,.2f}")
        self.s_today.setText(f"{int(today.get('count', 0))} payment(s) on {today.get('date', '')}")

        p_cnt = int(prints.get("cnt", 0))
        p_pages = int(prints.get("pages", 0))
        p_cost = float(prints.get("cost", 0.0))
        self.v_print.setText(f"{p_cnt} jobs • ₹{p_cost:,.2f}")
        self.s_print.setText(f"{p_pages} total page(s) logged")

        self.monthly_chart.set_data(
            [(str(m.get("ym", "")), float(m.get("total", 0.0)), f"({int(m.get('cnt', 0))})") for m in monthly]
        )
        self.category_chart.set_data(
            [
                (str(c.get("category") or "General"), float(c.get("net_fee", 0.0)), f"({int(c.get('cnt', 0))})")
                for c in categories
            ]
        )


# =============================================================================
# 3. Hot-Folder Watcher Service & Dialog
# =============================================================================


class HotFolderWatcherService(QObject):
    """Watches a folder via QFileSystemWatcher + 4s QTimer fallback for new images/PDFs."""

    newFilesDetected = Signal(list)

    def __init__(
        self,
        folder: str | Path | None = None,
        enabled: bool = False,
        poll_ms: int = 4000,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._folder = str(folder or (Path.home() / "Downloads"))
        self._enabled = False
        self._known_mtimes: dict[str, float] = {}
        self._recent_files: list[str] = []

        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._on_directory_changed)

        self._timer = QTimer(self)
        self._timer.setInterval(max(500, int(poll_ms)))
        self._timer.timeout.connect(self.scan_now)

        self.set_folder(self._folder, seed_existing=False)
        if enabled:
            self.set_enabled(True)

    def folder(self) -> str:
        return self._folder

    def is_enabled(self) -> bool:
        return self._enabled

    def recent_files(self) -> list[str]:
        return [p for p in self._recent_files if os.path.isfile(p)]

    def clear_recent(self) -> None:
        self._recent_files.clear()

    def set_folder(self, folder: str | Path, seed_existing: bool = False) -> None:
        self._folder = str(Path(folder).expanduser())
        self._known_mtimes.clear()
        existing_dirs = self._watcher.directories()
        if existing_dirs:
            self._watcher.removePaths(existing_dirs)
        if self._enabled and os.path.isdir(self._folder):
            self._watcher.addPath(self._folder)
        if seed_existing and os.path.isdir(self._folder):
            vault_ops_engine.scan_new_hot_files(self._folder, self._known_mtimes)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        existing_dirs = self._watcher.directories()
        if existing_dirs:
            self._watcher.removePaths(existing_dirs)
        if self._enabled:
            if os.path.isdir(self._folder):
                self._watcher.addPath(self._folder)
            self._timer.start()
        else:
            self._timer.stop()

    def _on_directory_changed(self, _path: str) -> None:
        if self._enabled:
            self.scan_now()

    def scan_now(self) -> list[str]:
        if not self._folder or not os.path.isdir(self._folder):
            return []
        found = vault_ops_engine.scan_new_hot_files(self._folder, self._known_mtimes)
        if found:
            for p in found:
                if p in self._recent_files:
                    self._recent_files.remove(p)
                self._recent_files.insert(0, p)
            self._recent_files = self._recent_files[:100]
            self.newFilesDetected.emit(found)
        return found


class HotFolderDialog(QDialog):
    """Configure hot-folder auto-watch and assign detected files to customers in 1 click."""

    def __init__(
        self,
        db: Database,
        on_assign_file: Callable[[str], None] | None = None,
        watcher: HotFolderWatcherService | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        _ensure_studio_theme()
        self.db = db
        self.on_assign_file = on_assign_file
        self._owns_watcher = watcher is None
        saved_folder = self.db.get_setting("hot_folder_path", "") or str(Path.home() / "Downloads")
        saved_enabled = self.db.get_setting("hot_folder_enabled", "0") == "1"
        self.watcher = watcher or HotFolderWatcherService(folder=saved_folder, enabled=saved_enabled, parent=self)

        self.setWindowTitle("Hot-Folder Auto-Import Watcher")
        self.resize(860, 560)
        self._build_ui()
        self.watcher.newFilesDetected.connect(self._on_new_files)
        if self.watcher.is_enabled():
            self.watcher.scan_now()
        self.refresh_list()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel("📥 Hot-Folder Watcher — Auto-Detect New Downloads & Scans")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800; color: #38BDF8;")
        lay.addWidget(hdr)

        cfg_box = QFrame()
        cfg_box.setStyleSheet(
            "QFrame { background-color: #0E1628; border: 1px solid #1E2D4A; border-radius: 12px; padding: 10px; }"
        )
        cfg_lay = QVBoxLayout(cfg_box)
        cfg_lay.setSpacing(8)

        row_top = QHBoxLayout()
        self.chk_enable = QCheckBox("Enable Hot-Folder Watch (Live QFileSystemWatcher + 4s Poll)")
        self.chk_enable.setChecked(self.watcher.is_enabled())
        self.chk_enable.toggled.connect(self._toggle_watch)
        row_top.addWidget(self.chk_enable)
        row_top.addStretch()
        cfg_lay.addLayout(row_top)

        row_dir = QHBoxLayout()
        self.ed_folder = QLineEdit(self.watcher.folder())
        self.ed_folder.setReadOnly(True)
        btn_browse = AnimatedButton("Browse Folder...", glow_color="#0EA5E9")
        btn_browse.setProperty("accent", "cyan")
        btn_browse.clicked.connect(self._browse_folder)
        btn_scan = AnimatedButton("Scan Now", glow_color="#6366F1")
        btn_scan.setProperty("accent", "primary")
        btn_scan.clicked.connect(self._scan_manual)
        row_dir.addWidget(QLabel("Watched Folder:"))
        row_dir.addWidget(self.ed_folder, 1)
        row_dir.addWidget(btn_browse)
        row_dir.addWidget(btn_scan)
        cfg_lay.addLayout(row_dir)
        lay.addWidget(cfg_box)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["File Name", "Format", "Modified", "Action"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        thdr = self.table.horizontalHeader()
        thdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        thdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        thdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        thdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(3, 195)
        lay.addWidget(self.table, 1)

        foot = QHBoxLayout()
        self.lbl_status = QLabel("Ready.")
        self.lbl_status.setStyleSheet("color: #94A3B8; font-size: 12px;")
        btn_clear = AnimatedButton("Clear List", glow_color="#64748B")
        btn_clear.clicked.connect(self._clear_list)
        btn_close = AnimatedButton("Close", glow_color="#64748B")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(self.lbl_status, 1)
        foot.addWidget(btn_clear)
        foot.addWidget(btn_close)
        lay.addLayout(foot)

    def _toggle_watch(self, checked: bool) -> None:
        self.db.set_setting("hot_folder_enabled", "1" if checked else "0")
        self.db.set_setting("hot_folder_path", self.watcher.folder())
        self.watcher.set_enabled(checked)
        if checked:
            self.watcher.scan_now()
        self.lbl_status.setText("Hot-folder watching enabled." if checked else "Hot-folder watching paused.")

    def _browse_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Select Hot Folder to Watch",
            self.watcher.folder() or str(Path.home()),
        )
        if not chosen:
            return
        self.ed_folder.setText(chosen)
        self.db.set_setting("hot_folder_path", chosen)
        self.watcher.set_folder(chosen, seed_existing=False)
        self.watcher.scan_now()
        self.refresh_list()

    def _scan_manual(self) -> None:
        found = self.watcher.scan_now()
        self.refresh_list()
        self.lbl_status.setText(
            f"Scan complete: {len(found)} new file(s) detected."
            if found
            else "Scan complete: no new files since last check."
        )

    def _on_new_files(self, files: list[str]) -> None:
        self.refresh_list()
        self.lbl_status.setText(f"🔔 Detected {len(files)} new file(s) in hot folder!")
        self.lbl_status.setStyleSheet("color: #38BDF8; font-size: 12px; font-weight: 700;")

    def _clear_list(self) -> None:
        self.watcher.clear_recent()
        self.refresh_list()

    def refresh_list(self) -> None:
        files = self.watcher.recent_files()
        self.table.setRowCount(0)
        for idx, fpath in enumerate(files):
            p = Path(fpath)
            if not p.is_file():
                continue
            self.table.insertRow(idx)
            self.table.setRowHeight(idx, 42)
            mtime = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            self.table.setItem(idx, 0, QTableWidgetItem(p.name))
            self.table.setItem(idx, 1, QTableWidgetItem(p.suffix.lstrip(".").upper() or "FILE"))
            self.table.setItem(idx, 2, QTableWidgetItem(mtime))

            btn_assign = AnimatedButton("Assign to Customer...", glow_color="#10B981")
            btn_assign.setProperty("accent", "emerald")
            btn_assign.setStyleSheet("padding: 4px 10px; font-size: 11px;")
            btn_assign.clicked.connect(lambda _chk=False, path=str(p): self.assign_file(path))
            wrap = QWidget()
            wrap.setStyleSheet("background: transparent;")
            wlay = QHBoxLayout(wrap)
            wlay.setContentsMargins(6, 4, 6, 4)
            wlay.addWidget(btn_assign)
            self.table.setCellWidget(idx, 3, wrap)

    def assign_file(self, file_path: str) -> None:
        if callable(self.on_assign_file):
            self.on_assign_file(file_path)


# =============================================================================
# 4. Full Backup & Restore Dialog
# =============================================================================


class BackupRestoreDialog(QDialog):
    """Create full DB + Vault ZIP backups and safely restore with .pre_restore_bak safety copy."""

    def __init__(
        self,
        db: Database,
        on_restored: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        _ensure_studio_theme()
        self.db = db
        self.on_restored = on_restored
        self.setWindowTitle("Full Backup & Restore (.zip)")
        self.resize(580, 340)
        self._build_ui()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        hdr = QLabel("🛡 Full Vault & Database Backup / Restore")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800; color: #38BDF8;")
        lay.addWidget(hdr)

        info = QFrame()
        info.setStyleSheet(
            "QFrame { background-color: #0E1628; border: 1px solid #1E2D4A; border-radius: 12px; padding: 12px; }"
        )
        ilay = QVBoxLayout(info)
        ilay.setSpacing(6)
        self.lbl_last = QLabel(f"Last Backup: {self.db.get_setting('last_backup_at', 'Never')}")
        self.lbl_last.setStyleSheet("font-size: 14px; font-weight: 700; color: #34D399;")
        lbl_dir = QLabel(f"Data Folder: {self.db.data_dir}")
        lbl_dir.setStyleSheet("color: #94A3B8; font-size: 12px;")
        lbl_dir.setWordWrap(True)
        ilay.addWidget(self.lbl_last)
        ilay.addWidget(lbl_dir)
        lay.addWidget(info)

        btn_row = QHBoxLayout()
        btn_backup = AnimatedButton("💾 Create Full Backup (.zip)", glow_color="#10B981")
        btn_backup.setProperty("accent", "emerald")
        btn_backup.setMinimumHeight(44)
        btn_backup.clicked.connect(lambda: self.run_backup())

        btn_restore = AnimatedButton("♻ Restore from Backup (.zip)", glow_color="#F59E0B")
        btn_restore.setProperty("accent", "primary")
        btn_restore.setMinimumHeight(44)
        btn_restore.clicked.connect(lambda: self.run_restore())

        btn_row.addWidget(btn_backup)
        btn_row.addWidget(btn_restore)
        lay.addLayout(btn_row)

        self.lbl_status = QLabel("Backups include SQLite database (WAL-safe) + entire customer document vault.")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color: #94A3B8; font-size: 12px;")
        lay.addWidget(self.lbl_status)

        lay.addStretch()
        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = AnimatedButton("Close", glow_color="#64748B")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        lay.addLayout(foot)

    def run_backup(self, out_zip_path: str | None = None) -> tuple[str, int] | None:
        if not out_zip_path:
            default_name = f"customer_desk_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
            out_zip_path, _ = QFileDialog.getSaveFileName(
                self,
                "Save Full Backup ZIP",
                str(Path.home() / default_name),
                "ZIP Archives (*.zip)",
            )
        if not out_zip_path:
            return None

        zip_str, entries = vault_ops_engine.create_full_backup_zip(self.db.data_dir, out_zip_path)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.db.set_setting("last_backup_at", ts)
        self.lbl_last.setText(f"Last Backup: {ts}")
        self.lbl_status.setText(f"✅ Backup created ({entries} items): {zip_str}")
        self.lbl_status.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 700;")
        return zip_str, entries

    def run_restore(self, zip_path: str | None = None, confirm: bool = False) -> dict[str, Any] | None:
        if not zip_path:
            zip_path, _ = QFileDialog.getOpenFileName(
                self,
                "Select Backup ZIP to Restore",
                str(Path.home()),
                "ZIP Archives (*.zip)",
            )
        if not zip_path:
            return None

        if not confirm:
            ans = QMessageBox.warning(
                self,
                "Confirm Full Restore",
                "Restoring will replace the current database and document vault with the backup.\n"
                "A safety copy will be saved in `.pre_restore_bak`.\n\nProceed?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return None

        result = vault_ops_engine.restore_full_backup_zip(zip_path, self.db.data_dir)
        self.lbl_status.setText(
            f"✅ Restored backup (vault files: {result.get('restored_vault_files', 0)})."
        )
        self.lbl_status.setStyleSheet("color: #38BDF8; font-size: 12px; font-weight: 700;")
        if callable(self.on_restored):
            self.on_restored()
        return result


# =============================================================================
# 5. CSV Ledger Export Dialog
# =============================================================================


class CsvExportDialog(QDialog):
    """Exports customers_ledger.csv, tasks_ledger.csv, and payments_ledger.csv."""

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        _ensure_studio_theme()
        self.db = db
        self.exported_paths: list[str] = []
        self.setWindowTitle("Export Excel-Ready CSV Ledgers")
        self.resize(620, 340)
        self._build_ui()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        hdr = QLabel("📑 Export Accounting Ledgers (UTF-8 CSV for Excel)")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800; color: #38BDF8;")
        lay.addWidget(hdr)

        dir_row = QHBoxLayout()
        default_dir = Path.home() / "Desktop"
        if not default_dir.is_dir():
            default_dir = Path.home()
        self.ed_dir = QLineEdit(str(default_dir))
        btn_browse = AnimatedButton("Browse...", glow_color="#0EA5E9")
        btn_browse.setProperty("accent", "cyan")
        btn_browse.clicked.connect(self._browse_dir)
        dir_row.addWidget(QLabel("Output Folder:"))
        dir_row.addWidget(self.ed_dir, 1)
        dir_row.addWidget(btn_browse)
        lay.addLayout(dir_row)

        btn_export = AnimatedButton("📤 Export 3 CSV Ledgers Now", glow_color="#10B981")
        btn_export.setProperty("accent", "emerald")
        btn_export.setMinimumHeight(42)
        btn_export.clicked.connect(lambda: self.export_now())
        lay.addWidget(btn_export)

        self.lbl_result = QLabel("Generates: customers_ledger.csv, tasks_ledger.csv, payments_ledger.csv")
        self.lbl_result.setWordWrap(True)
        self.lbl_result.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.lbl_result.linkActivated.connect(self._open_link)
        self.lbl_result.setStyleSheet(
            "background-color: #0E1628; border: 1px solid #1E2D4A; border-radius: 10px; "
            "padding: 12px; color: #CBD5E1;"
        )
        lay.addWidget(self.lbl_result, 1)

        foot = QHBoxLayout()
        self.btn_open_dir = AnimatedButton("📂 Open Output Folder", glow_color="#38BDF8")
        self.btn_open_dir.clicked.connect(lambda: self._open_link(QUrl.fromLocalFile(self.ed_dir.text().strip()).toString()))
        btn_close = AnimatedButton("Close", glow_color="#64748B")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(self.btn_open_dir)
        foot.addStretch()
        foot.addWidget(btn_close)
        lay.addLayout(foot)

    def _browse_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose CSV Output Folder", self.ed_dir.text().strip() or str(Path.home()))
        if chosen:
            self.ed_dir.setText(chosen)

    def _open_link(self, url_str: str) -> None:
        QDesktopServices.openUrl(QUrl(url_str))

    def export_now(self, out_dir: str | None = None) -> list[str]:
        target_dir = out_dir or self.ed_dir.text().strip()
        if not target_dir:
            QMessageBox.warning(self, "Export CSV", "Please select a valid output folder.")
            return []
        self.ed_dir.setText(target_dir)
        paths = vault_ops_engine.export_csv_report(self.db, target_dir)
        self.exported_paths = paths
        links = "<br>".join(
            f"• <a style='color:#38BDF8;' href='{QUrl.fromLocalFile(p).toString()}'>{Path(p).name}</a>"
            for p in paths
        )
        folder_url = QUrl.fromLocalFile(str(Path(target_dir))).toString()
        self.lbl_result.setText(
            f"<b style='color:#34D399;'>✅ Exported {len(paths)} CSV ledgers successfully!</b><br><br>"
            f"{links}<br><br>"
            f"<a style='color:#93C5FD;' href='{folder_url}'>Open folder: {target_dir}</a>"
        )
        return paths


# =============================================================================
# 6. PIN Lock Setup & Glass Unlock Dialog
# =============================================================================


class PinSetupDialog(QDialog):
    """Set a 4–8 digit security PIN or disable PIN lock."""

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        _ensure_studio_theme()
        self.db = db
        self.setWindowTitle("App PIN Lock Settings")
        self.resize(440, 290)
        self._build_ui()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        hdr = QLabel("🔐 Security PIN Lock (4–8 Digits)")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800; color: #38BDF8;")
        lay.addWidget(hdr)

        has_pin = bool(self.db.get_setting("pin_hash", ""))
        self.lbl_state = QLabel(
            "Current Status: 🔒 PIN Lock ENABLED" if has_pin else "Current Status: 🔓 PIN Lock DISABLED"
        )
        self.lbl_state.setStyleSheet(
            f"font-weight: 700; color: {'#34D399' if has_pin else '#94A3B8'};"
        )
        lay.addWidget(self.lbl_state)

        validator = QIntValidator(0, 99999999, self)
        self.ed_pin = QLineEdit()
        self.ed_pin.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_pin.setMaxLength(8)
        self.ed_pin.setValidator(validator)
        self.ed_pin.setPlaceholderText("Enter new 4–8 digit PIN")

        self.ed_confirm = QLineEdit()
        self.ed_confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_confirm.setMaxLength(8)
        self.ed_confirm.setValidator(validator)
        self.ed_confirm.setPlaceholderText("Confirm 4–8 digit PIN")

        lay.addWidget(QLabel("New PIN:"))
        lay.addWidget(self.ed_pin)
        lay.addWidget(QLabel("Confirm PIN:"))
        lay.addWidget(self.ed_confirm)

        self.lbl_error = QLabel("")
        self.lbl_error.setStyleSheet("color: #FB7185; font-size: 12px; font-weight: 600;")
        lay.addWidget(self.lbl_error)

        btns = QHBoxLayout()
        btn_save = AnimatedButton("Save PIN Lock", glow_color="#6366F1")
        btn_save.setProperty("accent", "primary")
        btn_save.clicked.connect(lambda: self.save_pin())

        btn_disable = AnimatedButton("Disable PIN Lock", glow_color="#E11D48")
        btn_disable.setProperty("accent", "danger")
        btn_disable.clicked.connect(self.disable_pin)

        btn_cancel = AnimatedButton("Cancel", glow_color="#64748B")
        btn_cancel.clicked.connect(self.reject)

        btns.addWidget(btn_save)
        btns.addWidget(btn_disable)
        btns.addStretch()
        btns.addWidget(btn_cancel)
        lay.addLayout(btns)

    def save_pin(self, pin: str | None = None, confirm: str | None = None) -> bool:
        p1 = self.ed_pin.text().strip() if pin is None else pin.strip()
        p2 = self.ed_confirm.text().strip() if confirm is None else confirm.strip()

        if not p1.isdigit() or not (4 <= len(p1) <= 8):
            self.lbl_error.setText("PIN must be 4 to 8 numeric digits.")
            return False
        if p1 != p2:
            self.lbl_error.setText("PIN and Confirm PIN do not match.")
            return False

        hashed = vault_ops_engine.hash_pin(p1)
        self.db.set_setting("pin_hash", hashed)
        self.lbl_state.setText("Current Status: 🔒 PIN Lock ENABLED")
        self.lbl_error.setText("")
        self.accept()
        return True

    def disable_pin(self) -> None:
        self.db.set_setting("pin_hash", "")
        self.lbl_state.setText("Current Status: 🔓 PIN Lock DISABLED")
        self.lbl_error.setText("")
        self.accept()


class PinLockDialog(QDialog):
    """Clean centered glass lock screen verifying PIN via vault_ops_engine.verify_pin."""

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        _ensure_studio_theme()
        self.db = db
        self._attempts = 0
        self.setWindowTitle("Customer Desk Pro — Locked")
        self.setModal(True)
        self.resize(420, 310)
        self._build_ui()
        animate_window_entrance(self, duration=180)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setStyleSheet(
            "QFrame { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
            "stop:0 rgba(17, 26, 46, 240), stop:1 rgba(11, 18, 34, 245)); "
            "border: 1.5px solid #38BDF8; border-radius: 18px; padding: 18px; }"
        )
        apply_glow_shadow(card, "#38BDF8", blur=28, alpha=90)
        clay = QVBoxLayout(card)
        clay.setSpacing(10)
        clay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        badge = QLabel("🔒 LOCKED")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #4F46E5, stop:1 #0284C7); "
            "color: #FFFFFF; border-radius: 12px; padding: 6px 18px; "
            "font-size: 13px; font-weight: 800; letter-spacing: 1px; border: none;"
        )
        clay.addWidget(badge, alignment=Qt.AlignmentFlag.AlignCenter)

        sub = QLabel("Enter your 4–8 digit PIN to unlock Customer Desk Pro")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #CBD5E1; font-size: 13px; background: transparent; border: none;")
        clay.addWidget(sub)

        self.ed_pin = QLineEdit()
        self.ed_pin.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_pin.setMaxLength(8)
        self.ed_pin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ed_pin.setPlaceholderText("••••")
        self.ed_pin.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 4px;")
        self.ed_pin.returnPressed.connect(self.attempt_unlock)
        clay.addWidget(self.ed_pin)

        self.lbl_error = QLabel("")
        self.lbl_error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_error.setStyleSheet(
            "color: #FB7185; font-size: 12px; font-weight: 700; background: transparent; border: none;"
        )
        clay.addWidget(self.lbl_error)

        btns = QHBoxLayout()
        btn_unlock = AnimatedButton("Unlock", glow_color="#10B981")
        btn_unlock.setProperty("accent", "emerald")
        btn_unlock.clicked.connect(lambda: self.attempt_unlock())
        btn_exit = AnimatedButton("Cancel", glow_color="#64748B")
        btn_exit.clicked.connect(self.reject)
        btns.addWidget(btn_unlock)
        btns.addWidget(btn_exit)
        clay.addLayout(btns)

        outer.addWidget(card)
        self.ed_pin.setFocus()

    def attempt_unlock(self, pin: str | None = None) -> bool:
        stored = self.db.get_setting("pin_hash", "")
        if not stored:
            self.accept()
            return True
        entered = self.ed_pin.text().strip() if pin is None else pin.strip()
        if vault_ops_engine.verify_pin(entered, stored):
            self.lbl_error.setText("")
            self.accept()
            return True
        self._attempts += 1
        self.lbl_error.setText(f"Incorrect PIN (attempt {self._attempts}). Try again.")
        self.ed_pin.selectAll()
        self.ed_pin.setFocus()
        return False


PinLockOverlay = PinLockDialog
