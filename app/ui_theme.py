"""High-Graphics Studio QSS Theme, Circular Avatar Renderer, Animated Buttons & Custom Calendar."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QDate, QEasingCurve, QPoint, QPropertyAnimation, QRect, QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QFontDatabase,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QTextCharFormat,
)
from PySide6.QtWidgets import (
    QApplication,
    QCalendarWidget,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QLabel,
    QLayout,
    QLayoutItem,
    QPushButton,
    QSizePolicy,
    QStyle,
    QWidget,
)

STUDIO_QSS = """
QMainWindow, QDialog {
    background-color: #070B14;
    color: #F1F5F9;
    font-family: "Noto Sans", "Inter", "Segoe UI", sans-serif;
    font-size: 13px;
}

QWidget {
    color: #F1F5F9;
    font-family: "Noto Sans", "Inter", "Segoe UI", sans-serif;
    font-size: 13px;
}

QLineEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit {
    background-color: #111A2E;
    color: #F8FAFC;
    border: 1px solid #263552;
    border-radius: 9px;
    padding: 7px 12px;
    selection-background-color: #6366F1;
}

QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus {
    border: 1.5px solid #38BDF8;
    background-color: #152038;
}

QPushButton {
    background-color: #16213A;
    color: #E2E8F0;
    border: 1px solid #2A3A5C;
    border-radius: 9px;
    padding: 7px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #1F2E4F;
    border-color: #38BDF8;
    color: #FFFFFF;
}

QPushButton:pressed {
    background-color: #0E1629;
}

QPushButton[accent="primary"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #4F46E5, stop:1 #6366F1);
    border: 1px solid #818CF8;
    color: #FFFFFF;
    font-weight: 700;
}
QPushButton[accent="primary"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6366F1, stop:1 #818CF8);
}

QPushButton[accent="cyan"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0284C7, stop:1 #0EA5E9);
    border: 1px solid #38BDF8;
    color: #FFFFFF;
    font-weight: 700;
}
QPushButton[accent="cyan"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0EA5E9, stop:1 #38BDF8);
}

QPushButton[accent="emerald"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #059669, stop:1 #10B981);
    border: 1px solid #34D399;
    color: #FFFFFF;
    font-weight: 700;
}
QPushButton[accent="emerald"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #10B981, stop:1 #34D399);
}

QPushButton[accent="danger"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #9F1239, stop:1 #E11D48);
    border: 1px solid #FB7185;
    color: #FFFFFF;
}
QPushButton[accent="danger"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #BE123C, stop:1 #F43F5E);
}

QGroupBox {
    background-color: #0E1628;
    border: 1px solid #1E2D4A;
    border-radius: 12px;
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    font-weight: 700;
    color: #CBD5E1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 14px;
    padding: 0 8px;
    color: #38BDF8;
}

QTabWidget::pane {
    border: 1px solid #1E2D4A;
    border-radius: 10px;
    background-color: #0E1628;
    top: -1px;
}

QTabBar::tab {
    background-color: #131E36;
    color: #94A3B8;
    border: 1px solid #1E2D4A;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 8px 12px;
    margin-right: 4px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #0E1628;
    color: #38BDF8;
    border-color: #38BDF8;
}

QTabBar::tab:hover {
    color: #F8FAFC;
    background-color: #1A2947;
}

QTableWidget, QListWidget {
    background-color: #0B1220;
    alternate-background-color: #101A2F;
    border: 1px solid #1F2E4A;
    border-radius: 10px;
    gridline-color: #19253D;
    color: #E2E8F0;
}

QHeaderView::section {
    background-color: #131E36;
    color: #93C5FD;
    border: none;
    border-bottom: 1px solid #263859;
    padding: 7px 9px;
    font-weight: 700;
}
QTableCornerButton::section {
    background-color: #131E36;
    border: none;
}

QListWidget::item {
    padding: 8px 10px;
    border-bottom: 1px solid #162238;
    border-radius: 7px;
}
QListWidget::item:selected {
    background-color: #1E3A8A;
    color: #FFFFFF;
}
QListWidget::item:hover {
    background-color: #182644;
}

QCalendarWidget QWidget#qt_calendar_navigationbar {
    background-color: #111B30;
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    padding: 4px;
}
QCalendarWidget QToolButton {
    color: #38BDF8;
    background-color: #172542;
    border: 1px solid #293C64;
    border-radius: 7px;
    padding: 5px 10px;
    font-weight: 700;
}
QCalendarWidget QToolButton:hover {
    background-color: #21345C;
    border-color: #38BDF8;
}
QCalendarWidget QMenu {
    background-color: #111B30;
    color: #F1F5F9;
    border: 1px solid #334155;
}
QCalendarWidget QSpinBox {
    background-color: #172542;
    color: #F8FAFC;
    border-radius: 6px;
}
QCalendarWidget QAbstractItemView:enabled {
    background-color: #0B1220;
    color: #E2E8F0;
    selection-background-color: transparent;
    selection-color: #FFFFFF;
}
QCalendarWidget QTableView {
    background-color: #0B1220;
    alternate-background-color: #111B30;
    color: #93C5FD;
}

QScrollBar:vertical {
    background: #090E1A;
    width: 9px;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: #2C3E66;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #38BDF8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QScrollBar:horizontal {
    background: #090E1A;
    height: 9px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal {
    background: #2C3E66;
    border-radius: 4px;
    min-width: 24px;
}
QScrollBar::handle:horizontal:hover {
    background: #38BDF8;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
"""

LIGHT_STUDIO_QSS = """
QMainWindow, QDialog {
    background-color: #F1F5F9;
    color: #0F172A;
    font-family: "Noto Sans", "Inter", "Segoe UI", sans-serif;
    font-size: 13px;
}
QWidget {
    color: #0F172A;
    font-family: "Noto Sans", "Inter", "Segoe UI", sans-serif;
    font-size: 13px;
}
QLineEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 9px;
    padding: 7px 12px;
    selection-background-color: #4F46E5;
}
QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus {
    border: 1.5px solid #0284C7;
}
QPushButton {
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    border-radius: 9px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #E2E8F0;
    border-color: #0284C7;
}
QPushButton[accent="primary"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #4F46E5, stop:1 #6366F1);
    border: 1px solid #4338CA;
    color: #FFFFFF;
    font-weight: 700;
}
QPushButton[accent="cyan"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #0284C7, stop:1 #0EA5E9);
    border: 1px solid #0369A1;
    color: #FFFFFF;
    font-weight: 700;
}
QPushButton[accent="emerald"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #059669, stop:1 #10B981);
    border: 1px solid #047857;
    color: #FFFFFF;
    font-weight: 700;
}
QPushButton[accent="danger"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #BE123C, stop:1 #E11D48);
    border: 1px solid #9F1239;
    color: #FFFFFF;
}
QGroupBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 12px;
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    font-weight: 700;
    color: #1E293B;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 14px;
    padding: 0 8px;
    color: #0284C7;
}
QTabWidget::pane {
    border: 1px solid #CBD5E1;
    border-radius: 10px;
    background-color: #FFFFFF;
    top: -1px;
}
QTabBar::tab {
    background-color: #E2E8F0;
    color: #475569;
    border: 1px solid #CBD5E1;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 8px 12px;
    margin-right: 4px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #FFFFFF;
    color: #0284C7;
    border-color: #0284C7;
}
QTableWidget, QListWidget {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-radius: 10px;
    gridline-color: #E2E8F0;
    color: #0F172A;
}
QHeaderView::section {
    background-color: #E2E8F0;
    color: #0F172A;
    border: none;
    border-bottom: 1px solid #CBD5E1;
    padding: 7px 9px;
    font-weight: 700;
}
QTableCornerButton::section {
    background-color: #E2E8F0;
    border: none;
}
QListWidget::item {
    padding: 8px 10px;
    border-bottom: 1px solid #E2E8F0;
    border-radius: 7px;
}
QListWidget::item:selected {
    background-color: #DBEAFE;
    color: #1E3A8A;
}
"""


_FONTS_LOADED = False
_CURRENT_THEME_ID: str | None = None


def _theme_pref_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "CustomerDeskPro" / "theme.txt"


def normalize_theme_id(mode: str | None) -> str:
    low = str(mode or "").strip().lower()
    if low == "light":
        return "crystal-mist"
    if low == "dark":
        return "frost-obsidian"
    return low if low in FROST_THEMES else "frost-obsidian"


def load_saved_theme_id(default: str = "frost-obsidian") -> str:
    if _CURRENT_THEME_ID and _CURRENT_THEME_ID in FROST_THEMES:
        return _CURRENT_THEME_ID
    try:
        p = _theme_pref_path()
        if p.exists():
            txt = p.read_text(encoding="utf-8").strip()
            if txt:
                return normalize_theme_id(txt)
    except Exception:
        pass
    return normalize_theme_id(default)


def get_current_theme_id() -> str:
    return _CURRENT_THEME_ID or load_saved_theme_id()


def hex_rgba(hex_color: str, alpha: float) -> str:
    c = QColor(hex_color)
    if not c.isValid():
        c = QColor("#38BDF8")
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {max(0.0, min(1.0, float(alpha))):.2f})"


def theme_tokens(mode: str | None = None) -> dict[str, Any]:
    tid = normalize_theme_id(mode or get_current_theme_id())
    t = FROST_THEMES.get(tid) or FROST_THEMES["frost-obsidian"]
    is_dark = bool(t.get("dark", True))
    return {
        **t,
        "id": tid,
        "popup_bg": "#0D1528" if is_dark else "#FFFFFF",
        "alt_row": "rgba(255, 255, 255, 0.035)" if is_dark else "rgba(15, 23, 42, 0.035)",
        "header_bg": "rgba(255, 255, 255, 0.08)" if is_dark else "#E2E8F0",
        "sel_bg": hex_rgba(t["accent"], 0.27) if is_dark else "#DBEAFE",
        "sel_fg": "#F8FAFC" if is_dark else "#0F172A",
        "danger_fg": "#FB7185" if is_dark else "#E11D48",
        "toast_bg": "rgba(15, 23, 42, 0.94)" if is_dark else "rgba(255, 255, 255, 0.96)",
    }

FROST_THEMES: dict[str, dict[str, Any]] = {
    "frost-obsidian": {
        "label": "Frost Obsidian",
        "dark": True,
        "bg": "#060913",
        "surface": "rgba(15, 23, 42, 0.72)",
        "tile": "rgba(21, 32, 58, 0.66)",
        "border": "rgba(226, 232, 240, 0.16)",
        "text": "#F8FAFC",
        "muted": "#94A3B8",
        "accent": "#38BDF8",
        "accent2": "#6366F1",
        "orb1": "#0EA5E9",
        "orb2": "#6366F1",
    },
    "crystal-mist": {
        "label": "Crystal Mist",
        "dark": False,
        "bg": "#EDF3FA",
        "surface": "rgba(255, 255, 255, 0.78)",
        "tile": "rgba(241, 246, 253, 0.85)",
        "border": "rgba(15, 23, 42, 0.12)",
        "text": "#0F172A",
        "muted": "#475569",
        "accent": "#0284C7",
        "accent2": "#4F46E5",
        "orb1": "#38BDF8",
        "orb2": "#818CF8",
    },
    "aurora-velvet": {
        "label": "Aurora Velvet",
        "dark": True,
        "bg": "#0B0618",
        "surface": "rgba(28, 16, 56, 0.72)",
        "tile": "rgba(40, 22, 78, 0.66)",
        "border": "rgba(233, 213, 255, 0.18)",
        "text": "#FAF5FF",
        "muted": "#C4B5FD",
        "accent": "#E879F9",
        "accent2": "#8B5CF6",
        "orb1": "#EC4899",
        "orb2": "#7C3AED",
    },
    "emerald-glass": {
        "label": "Emerald Glass",
        "dark": True,
        "bg": "#031512",
        "surface": "rgba(7, 36, 30, 0.74)",
        "tile": "rgba(11, 52, 44, 0.68)",
        "border": "rgba(167, 243, 208, 0.18)",
        "text": "#ECFDF5",
        "muted": "#A7F3D0",
        "accent": "#34D399",
        "accent2": "#0D9488",
        "orb1": "#10B981",
        "orb2": "#0EA5E9",
    },
}


def load_bundled_fonts() -> None:
    global _FONTS_LOADED
    if _FONTS_LOADED:
        return
    fonts_dir = Path(__file__).resolve().parent / "fonts"
    if fonts_dir.is_dir():
        for ttf in fonts_dir.glob("*.ttf"):
            try:
                QFontDatabase.addApplicationFont(str(ttf))
            except Exception:
                pass
    app = QApplication.instance()
    if app is not None:
        f = QFont("Plus Jakarta Sans", 10)
        f.setHintingPreference(QFont.PreferNoHinting)
        app.setFont(f)
    _FONTS_LOADED = True


def build_frosted_qss(theme_id: str = "frost-obsidian") -> str:
    t = theme_tokens(theme_id)
    is_dark = bool(t.get("dark", True))
    dis_fg = "rgba(148, 163, 184, 0.55)" if is_dark else "rgba(100, 116, 139, 0.65)"
    dis_bg = "rgba(255, 255, 255, 0.04)" if is_dark else "rgba(15, 23, 42, 0.05)"
    chk_bg = "rgba(15, 23, 42, 0.55)" if is_dark else "#FFFFFF"
    sb_bg = "rgba(255, 255, 255, 0.05)" if is_dark else "rgba(15, 23, 42, 0.06)"
    sb_handle = "rgba(148, 163, 184, 0.38)" if is_dark else "rgba(100, 116, 139, 0.42)"
    return f"""
QMainWindow, QDialog, QMessageBox, QInputDialog {{
    background-color: {t['bg']};
    color: {t['text']};
    font-family: "Plus Jakarta Sans", "Segoe UI", "Noto Sans", sans-serif;
    font-size: 13px;
}}
QWidget {{
    color: {t['text']};
    font-family: "Plus Jakarta Sans", "Segoe UI", "Noto Sans", sans-serif;
    font-size: 13px;
}}
QLabel {{
    background: transparent;
    color: {t['text']};
}}
QScrollArea, QScrollArea > QWidget > QWidget {{
    background: transparent;
    border: none;
}}
QCheckBox, QRadioButton {{
    background: transparent;
    color: {t['text']};
    spacing: 8px;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1.5px solid {t['border']};
    background-color: {chk_bg};
}}
QRadioButton::indicator {{
    border-radius: 9px;
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {t['accent']};
    border-color: {t['accent']};
}}
QFrame[glass="true"], QGroupBox {{
    background-color: {t['surface']};
    border: 1px solid {t['border']};
    border-radius: 16px;
}}
QGroupBox {{
    margin-top: 14px;
    padding-top: 12px;
    font-weight: 700;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 14px;
    padding: 0 6px;
    color: {t['accent']};
}}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit {{
    background-color: {t['tile']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 11px;
    padding: 8px 12px;
    selection-background-color: {t['accent2']};
    selection-color: #FFFFFF;
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus {{
    border: 1.5px solid {t['accent']};
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox QAbstractItemView {{
    background-color: {t['popup_bg']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 10px;
    selection-background-color: {t['sel_bg']};
    selection-color: {t['sel_fg']};
    outline: none;
}}
QPushButton {{
    background-color: {t['tile']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 11px;
    padding: 7px 13px;
    font-weight: 600;
}}
QPushButton:hover {{
    border-color: {t['accent']};
    background-color: {hex_rgba(t['accent'], 0.14)};
}}
QPushButton:pressed {{
    padding-top: 8px;
    padding-bottom: 6px;
    background-color: {hex_rgba(t['accent'], 0.34)};
    border-color: {t['accent']};
}}
QPushButton:disabled {{
    background-color: {dis_bg};
    color: {dis_fg};
    border-color: {t['border']};
}}
QPushButton[accent="primary"], QPushButton[accent="cyan"] {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {t['accent']}, stop:1 {t['accent2']});
    border: 1px solid rgba(255,255,255,0.28);
    color: #FFFFFF;
    font-weight: 700;
}}
QPushButton[accent="emerald"] {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #059669, stop:1 #10B981);
    border: 1px solid rgba(167,243,208,0.38);
    color: #FFFFFF;
    font-weight: 700;
}}
QPushButton[accent="danger"] {{
    background: rgba(225, 29, 72, 0.16);
    border: 1px solid rgba(251, 113, 133, 0.55);
    color: {t['danger_fg']};
    font-weight: 700;
}}
QTabWidget::pane {{
    background-color: {t['surface']};
    border: 1px solid {t['border']};
    border-radius: 14px;
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {t['muted']};
    padding: 8px 16px;
    border-radius: 10px;
    font-weight: 700;
}}
QTabBar::tab:selected {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {t['accent']}, stop:1 {t['accent2']});
    color: #FFFFFF;
}}
QListWidget, QTableWidget, QTreeWidget {{
    background-color: {t['tile']};
    alternate-background-color: {t['alt_row']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 12px;
    gridline-color: {t['border']};
    outline: none;
}}
QListWidget::item {{
    padding: 7px 10px;
    border-radius: 8px;
    color: {t['text']};
}}
QListWidget::item:hover {{
    background-color: {hex_rgba(t['accent'], 0.14)};
}}
QListWidget::item:selected, QTableWidget::item:selected, QTreeWidget::item:selected {{
    background-color: {t['sel_bg']};
    color: {t['sel_fg']};
}}
QHeaderView::section, QTableCornerButton::section {{
    background-color: {t['header_bg']};
    color: {t['text']};
    border: none;
    border-bottom: 1px solid {t['border']};
    padding: 7px 10px;
    font-weight: 700;
}}
QMenu {{
    background-color: {t['popup_bg']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 16px;
    border-radius: 7px;
    color: {t['text']};
}}
QMenu::item:selected {{
    background-color: {t['sel_bg']};
    color: {t['sel_fg']};
}}
QMenu::separator {{
    height: 1px;
    background: {t['border']};
    margin: 4px 8px;
}}
QToolTip {{
    background-color: {t['popup_bg']};
    color: {t['text']};
    border: 1px solid {t['accent']};
    border-radius: 8px;
    padding: 6px 9px;
}}
QScrollBar:vertical, QScrollBar:horizontal {{
    background: {sb_bg};
    border: none;
    border-radius: 5px;
    width: 10px;
    height: 10px;
}}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background: {sb_handle};
    border-radius: 5px;
    min-height: 28px;
    min-width: 28px;
}}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
    border: none;
    width: 0px;
    height: 0px;
}}
QProgressBar {{
    background-color: {t['tile']};
    border: 1px solid {t['border']};
    border-radius: 8px;
    text-align: center;
    height: 18px;
    color: {t['text']};
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t['accent']}, stop:1 {t['accent2']});
    border-radius: 7px;
}}
"""


def try_apply_win_acrylic(widget: QWidget) -> None:
    if sys.platform != "win32" or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return
    try:
        import ctypes

        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        val = ctypes.c_int(2)  # Mica/Backdrop hint on Win11 22H2+
        dwm.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def paint_aurora_backdrop(widget: QWidget, painter: QPainter, theme_id: str = "frost-obsidian") -> None:
    t = theme_tokens(theme_id)
    rect = widget.rect()
    painter.fillRect(rect, QColor(t["bg"]))
    for cx, cy, col, alpha in (
        (rect.width() * 0.14, rect.height() * 0.15, t["orb1"], 48),
        (rect.width() * 0.86, rect.height() * 0.82, t["orb2"], 52),
    ):
        c = QColor(col)
        c.setAlpha(alpha)
        grad = QRadialGradient(cx, cy, max(240.0, rect.width() * 0.45))
        grad.setColorAt(0.0, c)
        grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(rect, QBrush(grad))


def apply_app_theme(mode: str = "frost-obsidian", *, persist: bool = True) -> str:
    global _CURRENT_THEME_ID
    load_bundled_fonts()
    low = str(mode or "frost-obsidian").strip().lower()
    chosen = normalize_theme_id(low)
    _CURRENT_THEME_ID = chosen
    if persist:
        try:
            p = _theme_pref_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(chosen, encoding="utf-8")
        except Exception:
            pass
    app = QApplication.instance()
    if app is not None:
        from PySide6.QtGui import QPalette
        from PySide6.QtWidgets import QStyleFactory

        try:
            if app.style() is None or app.style().objectName().lower() != "fusion":
                fusion = QStyleFactory.create("Fusion")
                if fusion is not None:
                    app.setStyle(fusion)
        except Exception:
            pass
        t = theme_tokens(chosen)
        pal = QPalette()
        is_dark = bool(t.get("dark", True))
        base_col = QColor("#0F172A" if is_dark else "#FFFFFF")
        alt_col = QColor("#162038" if is_dark else "#F8FAFC")
        btn_col = QColor("#15203A" if is_dark else "#F1F5F9")
        pal.setColor(QPalette.ColorRole.Window, QColor(t["bg"]))
        pal.setColor(QPalette.ColorRole.WindowText, QColor(t["text"]))
        pal.setColor(QPalette.ColorRole.Base, base_col)
        pal.setColor(QPalette.ColorRole.AlternateBase, alt_col)
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(t["popup_bg"]))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor(t["text"]))
        pal.setColor(QPalette.ColorRole.Text, QColor(t["text"]))
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(t["muted"]))
        pal.setColor(QPalette.ColorRole.Button, btn_col)
        pal.setColor(QPalette.ColorRole.ButtonText, QColor(t["text"]))
        pal.setColor(QPalette.ColorRole.Highlight, QColor(t["accent"]))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.BrightText, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.Link, QColor(t["accent"]))
        app.setPalette(pal)
        app.setStyleSheet(build_frosted_qss(chosen))
    return low if low in ("light", "dark") else chosen


class GlowCard(QFrame):
    """Frosted glass card with smooth hover glow elevation (Qt6 PropertyAnimation)."""

    def __init__(self, parent=None, *, glow_color: str = "#38BDF8") -> None:
        super().__init__(parent)
        self.setProperty("glass", True)
        self._shadow = QGraphicsDropShadowEffect(self)
        c = QColor(glow_color)
        c.setAlpha(35)
        self._shadow.setColor(c)
        self._shadow.setBlurRadius(12)
        self._shadow.setOffset(0, 4)
        self.setGraphicsEffect(self._shadow)
        self._anim = QPropertyAnimation(self._shadow, b"blurRadius", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def enterEvent(self, event) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._shadow.blurRadius())
        self._anim.setEndValue(28)
        self._anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._shadow.blurRadius())
        self._anim.setEndValue(12)
        self._anim.start()
        super().leaveEvent(event)


def show_frosted_toast(parent: QWidget, message: str, kind: str = "info") -> None:
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return
    t = theme_tokens()
    col = "#10B981" if kind == "ok" else ("#FB7185" if kind == "err" else t["accent"])
    lbl = QLabel(f"  {message}  ", parent)
    lbl.setStyleSheet(
        f"background:{t['toast_bg']};color:{t['text']};border:1.5px solid {col};"
        "border-radius:12px;padding:9px 14px;font-weight:700;"
    )
    lbl.adjustSize()
    lbl.move(max(12, parent.width() - lbl.width() - 22), max(12, parent.height() - lbl.height() - 22))
    lbl.show()
    QTimer.singleShot(2800, lbl.deleteLater)


def make_circular_avatar_pixmap(
    name: str,
    photo_path: str = "",
    size: int = 112,
    ring_width: int = 4,
) -> QPixmap:
    """Render a crisp circular profile photo with a glowing multi-stop gradient ring."""
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)

    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    # Outer glowing gradient ring
    grad = QConicalGradient(size / 2.0, size / 2.0, 45.0)
    grad.setColorAt(0.0, QColor("#38BDF8"))
    grad.setColorAt(0.35, QColor("#818CF8"))
    grad.setColorAt(0.7, QColor("#22D3EE"))
    grad.setColorAt(1.0, QColor("#38BDF8"))

    outer_rect = QRectF(ring_width / 2.0, ring_width / 2.0, size - ring_width, size - ring_width)
    painter.setPen(QPen(QBrush(grad), float(ring_width)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(outer_rect)

    # Inner dark gap + circular photo clip
    inset = ring_width + 3
    inner_size = size - 2 * inset
    inner_rect = QRectF(inset, inset, inner_size, inner_size)

    clip = QPainterPath()
    clip.addEllipse(inner_rect)
    painter.setClipPath(clip)

    loaded = False
    if photo_path and os.path.isfile(photo_path):
        src = QPixmap(photo_path)
        if not src.isNull():
            scaled = src.scaled(
                inner_size,
                inner_size,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            ox = (scaled.width() - inner_size) // 2
            oy = (scaled.height() - inner_size) // 2
            painter.drawPixmap(inset, inset, scaled, ox, oy, inner_size, inner_size)
            loaded = True

    if not loaded:
        bg_grad = QLinearGradient(0, 0, size, size)
        bg_grad.setColorAt(0.0, QColor("#1E3A8A"))
        bg_grad.setColorAt(0.55, QColor("#312E81"))
        bg_grad.setColorAt(1.0, QColor("#0E7490"))
        painter.fillRect(inner_rect, QBrush(bg_grad))
        parts = [p[0].upper() for p in name.split() if p]
        initials = "".join(parts[:2]) or "CU"
        painter.setPen(QColor("#F0F9FF"))
        f = QFont()
        f.setPointSize(max(13, inner_size // 3))
        f.setBold(True)
        painter.setFont(f)
        painter.drawText(inner_rect, Qt.AlignmentFlag.AlignCenter, initials)

    painter.end()
    return out


def make_avatar_pixmap(name: str, photo_path: str = "", size: int = 86) -> QPixmap:
    """Backward-compatible helper returning circular high-graphics avatar."""
    return make_circular_avatar_pixmap(name, photo_path, size=size, ring_width=3)


def apply_glow_shadow(widget: QWidget, color: str = "#38BDF8", blur: int = 22, alpha: int = 90) -> QGraphicsDropShadowEffect:
    eff = QGraphicsDropShadowEffect(widget)
    c = QColor(color)
    c.setAlpha(alpha)
    eff.setColor(c)
    eff.setBlurRadius(float(blur))
    eff.setOffset(0.0, 2.0)
    widget.setGraphicsEffect(eff)
    return eff


def animate_window_entrance(window: QWidget, duration: int = 190) -> QPropertyAnimation:
    """Smooth window-level opacity fade-in (never conflicts with child drop-shadow effects)."""
    window.setWindowOpacity(0.0)
    anim = QPropertyAnimation(window, b"windowOpacity", window)
    anim.setDuration(duration)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)
    anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
    return anim


def fade_in_widget(widget: QWidget, duration: int = 210) -> QPropertyAnimation:
    """Smooth opacity fade-in animation (safely clears effect at end so child shadows work)."""
    eff = QGraphicsOpacityEffect(widget)
    eff.setOpacity(0.0)
    widget.setGraphicsEffect(eff)
    anim = QPropertyAnimation(eff, b"opacity", widget)
    anim.setDuration(duration)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _cleanup() -> None:
        if widget.graphicsEffect() is eff:
            widget.setGraphicsEffect(None)

    anim.finished.connect(_cleanup)
    anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
    return anim


class AnimatedButton(QPushButton):
    """QPushButton with smooth hover glow and click-pulse feedback animation."""

    def __init__(self, text: str = "", glow_color: str = "#38BDF8", parent=None) -> None:
        super().__init__(text, parent)
        self._glow_color = glow_color
        self._shadow = QGraphicsDropShadowEffect(self)
        c = QColor(glow_color)
        c.setAlpha(0)
        self._shadow.setColor(c)
        self._shadow.setBlurRadius(6.0)
        self._shadow.setOffset(0.0, 1.0)
        self.setGraphicsEffect(self._shadow)

        self._anim = QPropertyAnimation(self._shadow, b"blurRadius", self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _animate_glow(self, target_blur: float, alpha: int) -> None:
        c = QColor(self._glow_color)
        c.setAlpha(alpha)
        self._shadow.setColor(c)
        self._anim.stop()
        self._anim.setStartValue(self._shadow.blurRadius())
        self._anim.setEndValue(target_blur)
        self._anim.start()

    def enterEvent(self, event) -> None:
        self._animate_glow(22.0, 130)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._animate_glow(6.0, 0)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        self._animate_glow(30.0, 210)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._animate_glow(20.0 if self.underMouse() else 6.0, 120 if self.underMouse() else 0)
        super().mouseReleaseEvent(event)


class NavSectionButton(AnimatedButton):
    """Profile section selector button with active state indicator & animated feedback."""

    def __init__(self, title: str, accent_hex: str = "#38BDF8", parent=None) -> None:
        super().__init__(title, glow_color=accent_hex, parent=parent)
        self._accent = accent_hex
        self._active = False
        self.setMinimumHeight(46)
        self._apply_style()

    def set_active(self, active: bool) -> None:
        self._active = active
        self._apply_style()
        if active:
            self._animate_glow(26.0, 175)
        else:
            self._animate_glow(6.0, 0)

    def leaveEvent(self, event) -> None:
        if self._active:
            self._animate_glow(22.0, 145)
        else:
            self._animate_glow(6.0, 0)
        QPushButton.leaveEvent(self, event)

    def _apply_style(self) -> None:
        t = theme_tokens()
        if self._active:
            self.setStyleSheet(
                f"QPushButton {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {hex_rgba(self._accent, 0.27)}, stop:1 {hex_rgba(t['accent2'], 0.34)}); "
                f"color: {t['text']}; border: 2px solid {self._accent}; border-radius: 11px; "
                f"padding: 8px 16px; font-weight: 700; font-size: 13px; }}"
            )
        else:
            self.setStyleSheet(
                f"QPushButton {{ background-color: {t['tile']}; color: {t['text']}; "
                f"border: 1px solid {t['border']}; border-radius: 11px; "
                f"padding: 8px 16px; font-weight: 600; font-size: 13px; }}"
                f"QPushButton:hover {{ border-color: {self._accent}; color: {t['text']}; background-color: {hex_rgba(self._accent, 0.14)}; }}"
            )


class StudioCalendarWidget(QCalendarWidget):
    """Custom-painted high-graphics calendar showing per-date pending task badges & payment dots."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._events_map: dict[str, dict[str, int]] = {}
        self.setGridVisible(False)
        self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        hdr_fmt = QTextCharFormat()
        hdr_fmt.setBackground(QColor("#111B30"))
        hdr_fmt.setForeground(QColor("#93C5FD"))
        hdr_fmt.setFontWeight(QFont.Weight.Bold)
        self.setHeaderTextFormat(hdr_fmt)
        wk_fmt = QTextCharFormat()
        wk_fmt.setBackground(QColor("#111B30"))
        wk_fmt.setForeground(QColor("#FB7185"))
        wk_fmt.setFontWeight(QFont.Weight.Bold)
        self.setWeekdayTextFormat(Qt.DayOfWeek.Saturday, wk_fmt)
        self.setWeekdayTextFormat(Qt.DayOfWeek.Sunday, wk_fmt)

    def set_events_map(self, ev_map: dict[str, dict[str, int]]) -> None:
        self._events_map = ev_map
        self.updateCells()

    def paintCell(self, painter: QPainter, rect: QRect, date: QDate) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        dstr = date.toString("yyyy-MM-dd")
        counts: dict[str, Any] = self._events_map.get(dstr, {})
        due_cnt = int(counts.get("due_tasks", 0))
        done_cnt = int(counts.get("done_tasks", 0))
        pay_cnt = int(counts.get("payments", 0))

        is_selected = date == self.selectedDate()
        is_today = date == QDate.currentDate()
        is_curr_month = date.month() == self.monthShown()

        cell = rect.adjusted(3, 3, -3, -3)

        # Base tile fill
        if is_selected:
            grad = QLinearGradient(cell.topLeft(), cell.bottomRight())
            grad.setColorAt(0.0, QColor("#2563EB"))
            grad.setColorAt(1.0, QColor("#4F46E5"))
            painter.setBrush(QBrush(grad))
            painter.setPen(QPen(QColor("#38BDF8"), 1.6))
            painter.drawRoundedRect(cell, 8, 8)
        elif due_cnt > 0:
            painter.setBrush(QColor(120, 53, 15, 115))
            painter.setPen(QPen(QColor("#F59E0B" if not is_today else "#38BDF8"), 1.2))
            painter.drawRoundedRect(cell, 8, 8)
        elif pay_cnt > 0 or done_cnt > 0:
            painter.setBrush(QColor(6, 78, 59, 105))
            painter.setPen(QPen(QColor("#10B981" if not is_today else "#38BDF8"), 1.0))
            painter.drawRoundedRect(cell, 8, 8)
        else:
            painter.setBrush(QColor(17, 27, 48, 175 if is_curr_month else 80))
            painter.setPen(QPen(QColor("#38BDF8") if is_today else QColor("#1E2C47"), 1.4 if is_today else 1.0))
            painter.drawRoundedRect(cell, 8, 8)

        # Day number
        txt_color = QColor("#FFFFFF") if is_selected else (QColor("#F1F5F9") if is_curr_month else QColor("#64748B"))
        painter.setPen(txt_color)
        f = painter.font()
        f.setBold(is_selected or is_today or due_cnt > 0)
        f.setPointSize(10)
        painter.setFont(f)
        num_rect = cell.adjusted(4, 2, -4, -12)
        painter.drawText(num_rect, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, str(date.day()))

        # Pending badge count (bottom-right)
        if due_cnt > 0:
            badge_txt = f"{due_cnt} due" if cell.width() >= 58 else str(due_cnt)
            badge_w = min(cell.width() - 8, 38 if cell.width() >= 58 else 20)
            badge_rect = QRect(cell.right() - badge_w - 3, cell.bottom() - 16, badge_w, 13)
            painter.setBrush(QColor("#F59E0B" if dstr >= QDate.currentDate().toString("yyyy-MM-dd") else "#F43F5E"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(badge_rect, 6, 6)
            painter.setPen(QColor("#0F172A"))
            bf = QFont()
            bf.setPointSize(7)
            bf.setBold(True)
            painter.setFont(bf)
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_txt)

        # Payment / Completed dot (bottom-left)
        if pay_cnt > 0 or done_cnt > 0:
            painter.setBrush(QColor("#10B981"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(cell.left() + 5, cell.bottom() - 11, 7, 7)

        painter.restore()


class FlowLayout(QLayout):
    """Responsive wrapping layout that automatically reflows widgets on window resize."""

    def __init__(self, parent: QWidget | None = None, margin: int = 0, h_spacing: int = 8, v_spacing: int = 6) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self) -> None:
        while self.count():
            self.takeAt(0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _smart_spacing(self, pm: QStyle.PixelMetric) -> int:
        parent = self.parent()
        if parent is None:
            return -1
        if parent.isWidgetType():
            return parent.style().pixelMetric(pm, None, parent)
        return parent.spacing()

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        h_sp = self._h_space if self._h_space >= 0 else max(6, self._smart_spacing(QStyle.PM_LayoutHorizontalSpacing))
        v_sp = self._v_space if self._v_space >= 0 else max(6, self._smart_spacing(QStyle.PM_LayoutVerticalSpacing))

        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            sz = item.sizeHint()
            item_w = min(sz.width(), max(60, eff.width())) if eff.width() > 0 else sz.width()
            next_x = x + item_w + h_sp
            if next_x - h_sp > eff.right() and line_h > 0:
                x = eff.x()
                y = y + line_h + v_sp
                next_x = x + item_w + h_sp
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), QSize(item_w, sz.height())))
            x = next_x
            line_h = max(line_h, sz.height())

        return (y + line_h - rect.y()) + m.bottom()


class CircularProgressBadge(QWidget):
    """Compact high-DPI circular progress donut showing percentage (0%-100%) for uploads/downloads."""

    progressPosted = Signal(int, str)

    def __init__(self, size: int = 36, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._sz = max(24, int(size))
        self._pct = 0
        self._caption = ""
        self.setFixedSize(self._sz, self._sz)
        self.setToolTip("0%")
        self.progressPosted.connect(self.set_progress)

    def post_progress(self, pct: int | float, caption: str = "") -> None:
        """Thread-safe progress update safe to call from background worker threads."""
        val = max(0, min(100, int(round(float(pct)))))
        try:
            self.progressPosted.emit(val, str(caption or ""))
        except RuntimeError:
            pass

    def set_progress(self, pct: int | float, caption: str = "") -> None:
        val = max(0, min(100, int(round(float(pct)))))
        self._pct = val
        if caption:
            self._caption = caption
            self.setToolTip(f"{caption} ({val}%)")
        else:
            self.setToolTip(f"{val}%")
        self.update()

    def reset(self) -> None:
        self._pct = 0
        self._caption = ""
        self.setToolTip("Ready")
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        tok = theme_tokens(load_saved_theme_id())
        stroke = max(3.0, self._sz * 0.11)
        pad = stroke / 2.0 + 2.0
        rect = QRectF(pad, pad, self.width() - 2 * pad, self.height() - 2 * pad)

        track_col = QColor(148, 163, 184, 58) if tok.get("dark", True) else QColor(100, 116, 139, 55)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(track_col, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawEllipse(rect)

        if self._pct > 0:
            accent_hex = "#10B981" if self._pct >= 100 else str(tok.get("accent") or "#38BDF8")
            pen = QPen(QColor(accent_hex), stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            span_angle = -int(round(360.0 * 16.0 * (self._pct / 100.0)))
            p.drawArc(rect, 90 * 16, span_angle)

        p.setPen(QColor(str(tok.get("text") or "#F8FAFC")))
        font = p.font()
        font.setBold(True)
        font.setPointSize(max(7, int(self._sz * 0.24)))
        p.setFont(font)
        p.drawText(QRectF(0, 0, self.width(), self.height()), Qt.AlignmentFlag.AlignCenter, f"{self._pct}%")
        p.end()
