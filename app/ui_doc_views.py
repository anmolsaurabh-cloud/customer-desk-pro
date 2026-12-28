"""Modular Frosted Glass Document Gallery (Grid / Tile / List + Multi-Select + 3-Dots Menu)."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui_icons import svg_icon, svg_pixmap
from ui_theme import FlowLayout, GlowCard


class _DocCardTile(GlowCard):
    clicked = Signal(dict)
    doubleClicked = Signal(dict)
    selectToggled = Signal(str, bool)

    def __init__(
        self,
        doc: dict[str, Any],
        mode: str,
        selected: bool,
        *,
        on_menu_action: Callable[[str, dict[str, Any]], None],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.doc = doc
        self._on_menu_action = on_menu_action
        uid = str(doc.get("doc_uid") or "")
        ext = str(doc.get("ext") or "").upper()
        title = str(doc.get("title") or uid)
        cat = str(doc.get("category") or "General")
        sub = str(doc.get("sub_category") or "")
        kb = max(1, int(doc.get("size_bytes") or 0) // 1024)
        ver = int(doc.get("version_num") or 1)

        if selected:
            self.setStyleSheet("QFrame[glass='true'] { border: 1.5px solid #38BDF8; background: rgba(56, 189, 248, 0.16); }")

        self.setCursor(Qt.PointingHandCursor)

        icon_name = "file" if ext == ".PDF" else ("image" if ext in (".PNG", ".JPG", ".JPEG", ".WEBP", ".BMP") else "file")

        self.chk = QCheckBox()
        self.chk.setChecked(selected)
        self.chk.toggled.connect(lambda on: self.selectToggled.emit(uid, on))

        more_btn = QPushButton()
        more_btn.setIcon(svg_icon("more_vert", "#94A3B8", 16))
        more_btn.setFixedSize(30, 30)
        more_btn.setToolTip("Document actions")
        more_btn.clicked.connect(lambda _c=False: self._show_menu(more_btn))

        t_lbl = QLabel(title)
        t_lbl.setWordWrap(mode != "list")
        t_lbl.setStyleSheet("font-weight:700;font-size:13px;border:none;background:transparent;")

        meta_parts = [ext.lstrip(".") or "DOC", f"{kb} KB", f"v{ver}", cat]
        if sub:
            meta_parts.append(sub)
        m_lbl = QLabel(" · ".join(meta_parts))
        m_lbl.setStyleSheet("font-size:11px;color:#94A3B8;border:none;background:transparent;")

        art = QLabel()
        art.setAlignment(Qt.AlignCenter)
        art.setPixmap(svg_pixmap(icon_name, "#38BDF8", 34 if mode == "grid" else 26))
        art.setStyleSheet("border:none;background:rgba(56,189,248,0.10);border-radius:12px;padding:10px;")

        if mode == "grid":
            lay = QVBoxLayout(self)
            lay.setContentsMargins(12, 10, 12, 10)
            lay.setSpacing(8)
            top = QHBoxLayout()
            top.addWidget(self.chk)
            top.addStretch()
            top.addWidget(more_btn)
            lay.addLayout(top)
            art.setMinimumHeight(74)
            lay.addWidget(art)
            lay.addWidget(t_lbl)
            lay.addWidget(m_lbl)
        elif mode == "tile":
            lay = QHBoxLayout(self)
            lay.setContentsMargins(12, 10, 12, 10)
            lay.setSpacing(10)
            lay.addWidget(self.chk)
            art.setFixedSize(54, 54)
            lay.addWidget(art)
            col = QVBoxLayout()
            col.setSpacing(3)
            col.addWidget(t_lbl)
            col.addWidget(m_lbl)
            lay.addLayout(col, 1)
            lay.addWidget(more_btn)
        else:
            lay = QHBoxLayout(self)
            lay.setContentsMargins(12, 7, 12, 7)
            lay.setSpacing(10)
            lay.addWidget(self.chk)
            art.setFixedSize(36, 36)
            lay.addWidget(art)
            lay.addWidget(t_lbl, 2)
            lay.addWidget(m_lbl, 2)
            lay.addWidget(more_btn)

    def _show_menu(self, anchor: QWidget) -> None:
        menu = QMenu(self)
        act_view = menu.addAction(svg_icon("eye", "#38BDF8", 15), "View")
        act_studio = menu.addAction(svg_icon("sliders", "#818CF8", 15), "Edit Studio")
        act_edit = menu.addAction(svg_icon("edit", "#F8FAFC", 15), "Rename / Move")
        act_dl = menu.addAction(svg_icon("download", "#34D399", 15), "Download")
        menu.addSeparator()
        act_del = menu.addAction(svg_icon("trash", "#FB7185", 15), "Delete")
        chosen = menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        if chosen == act_view:
            self._on_menu_action("view", self.doc)
        elif chosen == act_studio:
            self._on_menu_action("studio", self.doc)
        elif chosen == act_edit:
            self._on_menu_action("edit", self.doc)
        elif chosen == act_dl:
            self._on_menu_action("download", self.doc)
        elif chosen == act_del:
            self._on_menu_action("delete", self.doc)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.doc)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.doubleClicked.emit(self.doc)
        super().mouseDoubleClickEvent(event)


class VaultDocGallery(QWidget):
    """Switchable Grid / Tile / List Document Gallery with Multi-Select Batch Toolbar."""

    docSelected = Signal(dict)
    docActivated = Signal(dict)
    batchAction = Signal(str, list)  # action, list[dict]

    def __init__(self, on_menu_action: Callable[[str, dict[str, Any]], None], parent=None) -> None:
        super().__init__(parent)
        self._on_menu_action = on_menu_action
        self.view_mode = "grid"
        self.docs: list[dict[str, Any]] = []
        self.selected_uids: set[str] = set()
        self.current_doc: dict[str, Any] | None = None
        self._last_cols = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        self.batch_bar = QFrame()
        self.batch_bar.setProperty("glass", True)
        b_lay = FlowLayout(self.batch_bar, margin=8, h_spacing=6, v_spacing=6)
        self.lbl_sel = QLabel("0 selected")
        self.lbl_sel.setStyleSheet("font-weight:700;border:none;background:transparent;")
        b_lay.addWidget(self.lbl_sel)
        for label, key, accent in (
            ("All", "select_all", ""),
            ("Move", "move", ""),
            ("Download", "download", "primary"),
            ("Delete", "delete", "danger"),
            ("Clear", "clear", ""),
        ):
            btn = QPushButton(label)
            if accent:
                btn.setProperty("accent", accent)
            btn.clicked.connect(lambda _c=False, k=key: self._handle_batch(k))
            b_lay.addWidget(btn)
        self.batch_bar.setVisible(False)
        outer.addWidget(self.batch_bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.host = QWidget()
        self.host.setStyleSheet("background: transparent;")
        self.grid_lay = QGridLayout(self.host)
        self.grid_lay.setContentsMargins(2, 2, 2, 2)
        self.grid_lay.setSpacing(10)
        self.scroll.setWidget(self.host)
        outer.addWidget(self.scroll, 1)

    def _compute_cols(self) -> int:
        w = max(240, self.scroll.viewport().width() if self.scroll.viewport() else self.width())
        if self.view_mode == "list":
            return 1
        if self.view_mode == "tile":
            return max(1, min(4, w // 320))
        return max(1, min(6, w // 210))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cols = self._compute_cols()
        if cols != self._last_cols and self.docs:
            self.set_docs(self.docs)

    def set_view_mode(self, mode: str) -> None:
        self.view_mode = mode if mode in ("grid", "tile", "list") else "grid"
        self.set_docs(self.docs)

    def set_docs(self, docs: list[dict[str, Any]]) -> None:
        self.docs = list(docs or [])
        valid = {str(d.get("doc_uid") or "") for d in self.docs}
        self.selected_uids.intersection_update(valid)

        while self.grid_lay.count():
            it = self.grid_lay.takeAt(0)
            w = it.widget()
            if w:
                w.deleteLater()

        if not self.docs:
            empty = QLabel("No documents found.\nClick Upload to store encrypted documents.")
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet("color:#94A3B8;padding:48px;font-size:13px;")
            self.grid_lay.addWidget(empty, 0, 0)
            self._update_batch_bar()
            return

        cols = self._compute_cols()
        self._last_cols = cols
        for idx, doc in enumerate(self.docs):
            uid = str(doc.get("doc_uid") or "")
            card = _DocCardTile(
                doc,
                self.view_mode,
                uid in self.selected_uids,
                on_menu_action=self._on_menu_action,
            )
            card.clicked.connect(self._on_card_clicked)
            card.doubleClicked.connect(lambda d: self.docActivated.emit(d))
            card.selectToggled.connect(self._on_sel_toggled)
            self.grid_lay.addWidget(card, idx // cols, idx % cols)

        self.grid_lay.setRowStretch((len(self.docs) // cols) + 1, 1)
        self._update_batch_bar()

    def _on_card_clicked(self, doc: dict[str, Any]) -> None:
        self.current_doc = doc
        self.docSelected.emit(doc)

    def _on_sel_toggled(self, uid: str, checked: bool) -> None:
        if checked:
            self.selected_uids.add(uid)
        else:
            self.selected_uids.discard(uid)
        self._update_batch_bar()

    def _update_batch_bar(self) -> None:
        n = len(self.selected_uids)
        self.batch_bar.setVisible(n > 0)
        self.lbl_sel.setText(f"{n} selected")

    def _handle_batch(self, key: str) -> None:
        if key == "select_all":
            self.selected_uids = {str(d.get("doc_uid") or "") for d in self.docs if d.get("doc_uid")}
            self.set_docs(self.docs)
            return
        if key == "clear":
            self.selected_uids.clear()
            self.set_docs(self.docs)
            return
        picked = [d for d in self.docs if str(d.get("doc_uid") or "") in self.selected_uids]
        if picked:
            self.batchAction.emit(key, picked)
