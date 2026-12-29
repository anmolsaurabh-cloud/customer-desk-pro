"""Modular Frosted Glass Document Gallery (Grid / Tile / List + Multi-Select + 3-Dots Menu)."""

from __future__ import annotations

import threading
from typing import Any, Callable

from PySide6.QtCore import QBuffer, QIODevice, Qt, Signal
from PySide6.QtGui import QImageReader, QPixmap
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

try:
    from ui_icons import svg_icon, svg_pixmap
    from ui_theme import FlowLayout, GlowCard, hex_rgba, theme_tokens
except ImportError:  # pragma: no cover
    from app.ui_icons import svg_icon, svg_pixmap  # type: ignore[no-redef]
    from app.ui_theme import FlowLayout, GlowCard, hex_rgba, theme_tokens  # type: ignore[no-redef]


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
        self._mode = mode
        self._on_menu_action = on_menu_action
        t = theme_tokens()
        uid = str(doc.get("doc_uid") or "")
        ext = str(doc.get("ext") or "").upper()
        title = str(doc.get("title") or uid)
        cat = str(doc.get("category") or "General")
        sub = str(doc.get("sub_category") or "")
        kb = max(1, int(doc.get("size_bytes") or 0) // 1024)
        ver = int(doc.get("version_num") or 1)

        if selected:
            self.setStyleSheet(
                f"QFrame[glass='true'] {{ border: 1.5px solid {t['accent']}; background: {hex_rgba(t['accent'], 0.16)}; }}"
            )

        self.setCursor(Qt.PointingHandCursor)

        icon_name = "file" if ext == ".PDF" else ("image" if ext in (".PNG", ".JPG", ".JPEG", ".WEBP", ".BMP") else "file")

        self.chk = QCheckBox()
        self.chk.setChecked(selected)
        self.chk.toggled.connect(lambda on: self.selectToggled.emit(uid, on))

        more_btn = QPushButton()
        more_btn.setIcon(svg_icon("more_vert", t["muted"], 16))
        more_btn.setFixedSize(30, 30)
        more_btn.setToolTip("Document actions")
        more_btn.clicked.connect(lambda _c=False: self._show_menu(more_btn))

        t_lbl = QLabel(title)
        t_lbl.setWordWrap(mode != "list")
        t_lbl.setStyleSheet("font-weight:700;font-size:13px;border:none;background:transparent;")

        meta_parts = [ext.lstrip(".") or "DOC", f"{kb} KB", f"v{ver}", cat]
        if sub:
            meta_parts.append(sub)
        if doc.get("pending_sync") or str(uid).startswith("LOCAL-"):
            meta_parts.append("Pending Sync")
        m_lbl = QLabel(" · ".join(meta_parts))
        m_lbl.setStyleSheet(f"font-size:11px;color:{t['muted']};border:none;background:transparent;")

        art = QLabel()
        art.setAlignment(Qt.AlignCenter)
        art.setPixmap(svg_pixmap(icon_name, t["accent"], 34 if mode == "grid" else 26))
        art.setStyleSheet(
            f"border:none;background:{hex_rgba(t['accent'], 0.10)};border-radius:12px;padding:6px;"
        )
        self.art = art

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

    def set_thumbnail(self, pm: QPixmap) -> None:
        if pm.isNull():
            return
        if self._mode == "grid":
            tw, th = 168, 76
        elif self._mode == "tile":
            tw, th = 48, 48
        else:
            tw, th = 30, 30
        scaled = pm.scaled(tw, th, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.art.setPixmap(scaled)

    def _show_menu(self, anchor: QWidget, global_pos=None) -> None:
        t = theme_tokens()
        menu = QMenu(self)
        act_view = menu.addAction(svg_icon("eye", t["accent"], 15), "View")
        act_studio = menu.addAction(svg_icon("sliders", t["accent2"], 15), "Edit Studio")
        act_edit = menu.addAction(svg_icon("edit", t["text"], 15), "Rename / Move")
        act_dl = menu.addAction(svg_icon("download", "#10B981", 15), "Download")
        menu.addSeparator()
        act_del = menu.addAction(svg_icon("trash", t["danger_fg"], 15), "Delete")
        pos = global_pos if global_pos is not None else anchor.mapToGlobal(anchor.rect().bottomLeft())
        chosen = menu.exec(pos)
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

    def contextMenuEvent(self, event) -> None:
        self._show_menu(self, event.globalPos())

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
    _thumbLoaded = Signal(str, int, bytes)

    def __init__(self, on_menu_action: Callable[[str, dict[str, Any]], None], parent=None) -> None:
        super().__init__(parent)
        self._on_menu_action = on_menu_action
        self.view_mode = "grid"
        self.docs: list[dict[str, Any]] = []
        self.selected_uids: set[str] = set()
        self.current_doc: dict[str, Any] | None = None
        self._last_cols = 0
        self._thumb_fetcher: Callable[[dict[str, Any]], bytes | None] | None = None
        self._thumb_pix: dict[str, QPixmap] = {}
        self._thumb_inflight: set[str] = set()
        self._card_map: dict[str, _DocCardTile] = {}
        self._thumbLoaded.connect(self._on_thumb_loaded)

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

    def set_thumbnail_fetcher(self, fetcher: Callable[[dict[str, Any]], bytes | None] | None) -> None:
        self._thumb_fetcher = fetcher

    def invalidate_thumb(self, doc_uid: str) -> None:
        prefix = f"{doc_uid}:"
        for k in list(self._thumb_pix.keys()):
            if k.startswith(prefix):
                self._thumb_pix.pop(k, None)
        for k in list(self._thumb_inflight):
            if k.startswith(prefix):
                self._thumb_inflight.discard(k)

    def clear_thumbs(self) -> None:
        self._thumb_pix.clear()
        self._thumb_inflight.clear()

    def _on_thumb_loaded(self, uid: str, ver: int, raw_bytes: bytes) -> None:
        tkey = f"{uid}:{ver}"
        self._thumb_inflight.discard(tkey)
        if not raw_bytes:
            return
        buf = QBuffer()
        buf.setData(raw_bytes)
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        reader = QImageReader(buf)
        reader.setAutoTransform(True)
        img = reader.read()
        if img.isNull():
            return
        pm = QPixmap.fromImage(img)
        if pm.isNull():
            return
        self._thumb_pix[tkey] = pm
        card = self._card_map.get(uid)
        if card is not None and int(card.doc.get("version_num") or 1) == ver:
            card.set_thumbnail(pm)

    def _request_thumb_async(self, doc: dict[str, Any]) -> None:
        if self._thumb_fetcher is None:
            return
        uid = str(doc.get("doc_uid") or "")
        ver = int(doc.get("version_num") or 1)
        tkey = f"{uid}:{ver}"
        if not uid or tkey in self._thumb_pix or tkey in self._thumb_inflight:
            return
        self._thumb_inflight.add(tkey)
        fetcher = self._thumb_fetcher

        def _worker() -> None:
            try:
                raw = fetcher(doc) or b""
            except Exception:
                raw = b""
            try:
                self._thumbLoaded.emit(uid, ver, raw)
            except RuntimeError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def set_docs(self, docs: list[dict[str, Any]]) -> None:
        self.docs = list(docs or [])
        valid = {str(d.get("doc_uid") or "") for d in self.docs}
        self.selected_uids.intersection_update(valid)
        self._card_map.clear()

        while self.grid_lay.count():
            it = self.grid_lay.takeAt(0)
            w = it.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        t = theme_tokens()
        if not self.docs:
            empty = QLabel("No documents found.\nClick Upload to store encrypted documents.")
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet(f"color:{t['muted']};padding:48px;font-size:13px;")
            self.grid_lay.addWidget(empty, 0, 0)
            self._update_batch_bar()
            return

        cols = self._compute_cols()
        self._last_cols = cols
        for idx, doc in enumerate(self.docs):
            uid = str(doc.get("doc_uid") or "")
            ver = int(doc.get("version_num") or 1)
            card = _DocCardTile(
                doc,
                self.view_mode,
                uid in self.selected_uids,
                on_menu_action=self._on_menu_action,
            )
            card.clicked.connect(self._on_card_clicked)
            card.doubleClicked.connect(lambda d: self.docActivated.emit(d))
            card.selectToggled.connect(self._on_sel_toggled)
            self._card_map[uid] = card
            self.grid_lay.addWidget(card, idx // cols, idx % cols)
            cached_pm = self._thumb_pix.get(f"{uid}:{ver}")
            if cached_pm is not None:
                card.set_thumbnail(cached_pm)
            elif str(doc.get("ext") or "").lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".pdf"):
                self._request_thumb_async(doc)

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
