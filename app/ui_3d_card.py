"""Native PySide6 Interactive 3D Frosted Glass ID Card Widget (Linux & Windows).

Zero webview: pure Qt6 QPainter with dynamic holographic sheen,
circular avatar, click-to-flip Front/Back, and crisp QR + adaptive address.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

try:
    from qr_wifi_engine import render_qr_image
except Exception:  # pragma: no cover
    try:
        from app.qr_wifi_engine import render_qr_image  # type: ignore[no-redef]
    except Exception:
        render_qr_image = None  # type: ignore[assignment]


class CR80CardCanvas(QWidget):
    def __init__(self, customer: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.customer = customer or {
            "user_id": "CUST-1001",
            "full_name": "Customer Name",
            "phone": "+91 ••••• •••••",
            "email": "—",
            "address": "—",
            "blood_group": "O+",
            "tier": "VERIFIED MEMBER",
            "since": "2026",
        }
        self.flipped = False
        self.tilt_x = 0.0  # -1..1
        self.tilt_y = 0.0  # -1..1
        self.photo_pixmap: QPixmap | None = None
        self._press_pos: QPointF | None = None
        self.setMinimumSize(250, 158)
        sp = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return max(158, int(round(max(220, width) * (54.0 / 85.6))) + 24)

    def set_customer(self, customer: dict, photo_path: str | Path | None = None) -> None:
        self.customer = dict(customer)
        if photo_path and Path(photo_path).is_file():
            self.photo_pixmap = QPixmap(str(photo_path))
        self.update()

    def flip(self) -> None:
        self.flipped = not self.flipped
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._press_pos = event.position()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._press_pos is not None:
            delta = (event.position() - self._press_pos).manhattanLength()
            self._press_pos = None
            if delta < 12.0:
                self.flip()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._open_portrait_dialog()
        super().mouseDoubleClickEvent(event)

    def _open_portrait_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Digital ID Card")
        dlg.resize(460, 560)
        lay = QVBoxLayout(dlg)
        big = CR80CardCanvas(self.customer, dlg)
        big.photo_pixmap = self.photo_pixmap
        big.flipped = self.flipped
        big.setMinimumSize(420, 280)
        lay.addWidget(big, 1)
        hint = QLabel("Click card to flip Front / Back")
        hint.setAlignment(Qt.AlignCenter)
        hint.setStyleSheet("color:#94A3B8;font-size:12px;border:none;background:transparent;")
        lay.addWidget(hint)
        close_btn = QPushButton("Done")
        close_btn.setProperty("accent", "primary")
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(close_btn)
        dlg.exec()
    def mouseMoveEvent(self, event) -> None:
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        self.tilt_x = (event.position().x() / w - 0.5) * 2.0
        self.tilt_y = (event.position().y() / h - 0.5) * 2.0
        self.update()

    def leaveEvent(self, event) -> None:
        self.tilt_x = 0.0
        self.tilt_y = 0.0
        self.update()

    def render_card_pixmap(self, width: int = 1012, height: int = 638) -> QPixmap:
        pm = QPixmap(width, height)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        self._draw_card(p, QRectF(0, 0, width, height), include_tilt=False)
        p.end()
        return pm

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pad_x = 18 + abs(self.tilt_x) * 8
        pad_y = 14 + abs(self.tilt_y) * 6
        rect = QRectF(pad_x, pad_y, self.width() - 2 * pad_x, self.height() - 2 * pad_y)
        self._draw_card(p, rect, include_tilt=True)
        p.end()

    def _draw_card(self, p: QPainter, rect: QRectF, *, include_tilt: bool) -> None:
        radius = rect.height() * 0.075
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        # Drop shadow
        shadow_rect = rect.translated(self.tilt_x * 6, 8 + self.tilt_y * 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawRoundedRect(shadow_rect, radius, radius)

        p.save()
        p.setClipPath(path)

        # Card background gradient
        bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if not self.flipped:
            bg.setColorAt(0.0, QColor("#0c1b33"))
            bg.setColorAt(0.5, QColor("#111c3d"))
            bg.setColorAt(1.0, QColor("#091326"))
        else:
            bg.setColorAt(0.0, QColor("#0b1220"))
            bg.setColorAt(1.0, QColor("#17203a"))
        p.fillRect(rect, bg)

        # Ambient glow blobs + Vector Guilloché security waves
        glow1 = QRadialGradient(QPointF(rect.left() + rect.width() * 0.85, rect.top() + rect.height() * 0.15), rect.width() * 0.55)
        glow1.setColorAt(0.0, QColor(56, 189, 248, 95))
        glow1.setColorAt(1.0, QColor(56, 189, 248, 0))
        p.fillRect(rect, QBrush(glow1))

        p.setPen(QPen(QColor(125, 211, 252, 34), 1.0))
        p.setBrush(Qt.NoBrush)
        for wi in range(7):
            wy = rect.top() + rect.height() * (0.14 + wi * 0.12)
            wp = QPainterPath()
            wp.moveTo(rect.left(), wy)
            wp.quadTo(rect.center().x(), wy - rect.height() * 0.09, rect.right(), wy)
            p.drawPath(wp)

        # Holographic sheen moving with cursor
        if include_tilt:
            sheen_x = rect.left() + rect.width() * (0.5 + self.tilt_x * 0.45)
            sheen = QLinearGradient(sheen_x - 80, rect.top(), sheen_x + 80, rect.bottom())
            sheen.setColorAt(0.0, QColor(255, 255, 255, 0))
            sheen.setColorAt(0.5, QColor(255, 255, 255, 42))
            sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(rect, QBrush(sheen))

        s = rect.height() / 240.0
        if not self.flipped:
            # Front Face: Circular Photo + Name, User ID, Mobile, DOB, Email
            av = QRectF(rect.left() + 24 * s, rect.center().y() - 44 * s, 88 * s, 88 * s)
            ring = QLinearGradient(av.topLeft(), av.bottomRight())
            ring.setColorAt(0.0, QColor("#38bdf8"))
            ring.setColorAt(0.5, QColor("#818cf8"))
            ring.setColorAt(1.0, QColor("#34d399"))
            p.setBrush(ring)
            p.setPen(Qt.NoPen)
            p.drawEllipse(av)

            inner = av.adjusted(3.5 * s, 3.5 * s, -3.5 * s, -3.5 * s)
            if self.photo_pixmap and not self.photo_pixmap.isNull():
                clip_av = QPainterPath()
                clip_av.addEllipse(inner)
                p.save()
                p.setClipPath(clip_av)
                p.drawPixmap(inner.toRect(), self.photo_pixmap)
                p.restore()
            else:
                p.setBrush(QColor("#0f172a"))
                p.drawEllipse(inner)
                name = str(self.customer.get("full_name", "CD"))
                initials = "".join(w[0].upper() for w in name.split()[:2]) or "CD"
                p.setPen(QColor("#e0f2fe"))
                p.setFont(QFont("Plus Jakarta Sans", int(22 * s), QFont.Bold))
                p.drawText(inner, Qt.AlignCenter, initials)

            tx = av.right() + 20 * s
            tw = rect.right() - tx - 18 * s
            p.setPen(QColor("#ffffff"))
            p.setFont(QFont("Plus Jakarta Sans", int(15.0 * s), QFont.Bold))
            p.drawText(QRectF(tx, rect.top() + 24 * s, tw, 26 * s), Qt.AlignLeft | Qt.AlignVCenter, str(self.customer.get("full_name", "Customer")))

            p.setPen(QColor("#7dd3fc"))
            p.setFont(QFont("JetBrains Mono", int(11.0 * s), QFont.Bold))
            p.drawText(QRectF(tx, rect.top() + 52 * s, tw, 20 * s), Qt.AlignLeft | Qt.AlignVCenter, str(self.customer.get("user_id", "")))

            c_dict = self.customer or {}
            father = str(c_dict.get("father_name") or "").strip()
            mother = str(c_dict.get("mother_name") or "").strip()
            cf_list = c_dict.get("custom_fields") or []
            if isinstance(cf_list, list):
                for cf in cf_list:
                    if not isinstance(cf, dict):
                        continue
                    ck = str(cf.get("key") or "").strip().lower()
                    cv = str(cf.get("value") or "").strip()
                    if not cv:
                        continue
                    if not father and any(tok in ck for tok in ("father", "s/o", "d/o")):
                        father = cv
                    elif not mother and "mother" in ck:
                        mother = cv

            field_rows_map = {
                "father_name": (f"Father: {father}" if father else "", "#cbd5e1"),
                "mother_name": (f"Mother: {mother}" if mother else "", "#cbd5e1"),
                "phone": (str(c_dict.get("phone") or "").strip(), "#e2e8f0"),
                "dob": (f"DOB: {c_dict.get('dob')}" if str(c_dict.get("dob") or "").strip() else "", "#94a3b8"),
                "email": (str(c_dict.get("email") or "").strip(), "#94a3b8"),
                "blood_group": (f"Blood: {c_dict.get('blood_group')}" if str(c_dict.get("blood_group") or "").strip() else "", "#fda4af"),
            }
            default_keys = ["father_name", "mother_name", "phone", "dob", "email", "blood_group"]
            raw_order = c_dict.get("profile_order") if isinstance(c_dict.get("profile_order"), list) else []
            ordered_keys = [k for k in raw_order if k in field_rows_map]
            for dk in default_keys:
                if dk not in ordered_keys:
                    ordered_keys.append(dk)

            y_cur = rect.top() + 80 * s
            max_y = rect.bottom() - 12 * s
            for k_row in ordered_keys:
                val, col = field_rows_map[k_row]
                if not val:
                    continue
                if y_cur + 17 * s > max_y:
                    break
                p.setPen(QColor(col))
                p.setFont(QFont("Plus Jakarta Sans", max(7, int(9.0 * s))))
                p.drawText(QRectF(tx, y_cur, tw, 18 * s), Qt.AlignLeft | Qt.AlignVCenter, val)
                y_cur += 19.5 * s
        else:
            # Back Face: Adaptive Auto-Wrapped Full Address (Left) + Crisp QR Code (Right)
            qr_sz = 104 * s
            qr_rect = QRectF(rect.right() - qr_sz - 22 * s, rect.center().y() - qr_sz / 2.0, qr_sz, qr_sz)

            p.setPen(QColor("#38bdf8"))
            p.setFont(QFont("Plus Jakarta Sans", int(8.5 * s), QFont.Bold))
            p.drawText(QRectF(rect.left() + 24 * s, rect.top() + 34 * s, qr_rect.left() - rect.left() - 40 * s, 18 * s), Qt.AlignLeft | Qt.AlignVCenter, "ADDRESS")

            addr_txt = str(self.customer.get("address") or "").strip() or "Address not added"
            addr_rect = QRectF(rect.left() + 24 * s, rect.top() + 56 * s, qr_rect.left() - rect.left() - 40 * s, rect.height() - 84 * s)
            font_sz = 11.0 if len(addr_txt) < 70 else (9.5 if len(addr_txt) < 130 else 8.2)
            p.setPen(QColor("#f8fafc"))
            p.setFont(QFont("Plus Jakarta Sans", int(font_sz * s), QFont.DemiBold))
            p.drawText(addr_rect, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, addr_txt)

            if render_qr_image is not None:
                try:
                    qr_im = render_qr_image(
                        f"CDP:{self.customer.get('user_id', '')}:{self.customer.get('full_name', '')}:{self.customer.get('phone', '')}",
                        box_size=4,
                        border=2,
                    ).convert("RGBA")
                    qimg = QImage(qr_im.tobytes("raw", "RGBA"), qr_im.width, qr_im.height, qr_im.width * 4, QImage.Format.Format_RGBA8888)
                    p.setBrush(QColor("#FFFFFF"))
                    p.setPen(Qt.NoPen)
                    p.drawRoundedRect(qr_rect.adjusted(-5 * s, -5 * s, 5 * s, 5 * s), 10 * s, 10 * s)
                    p.drawPixmap(qr_rect.toRect(), QPixmap.fromImage(qimg))
                except Exception:
                    pass

        p.restore()
        # Specular glass border
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 75), 1.4))
        p.drawRoundedRect(rect, radius, radius)


class CR80CardWidget(QWidget):
    """Complete 3D Frosted ID Card panel (click to flip, double-click for portrait preview)."""

    def __init__(self, customer: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.canvas = CR80CardCanvas(customer, self)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)
        root.addWidget(self.canvas)
        hint = QLabel("Click card to flip · Double-click to expand")
        hint.setAlignment(Qt.AlignCenter)
        hint.setStyleSheet("color:#94A3B8;font-size:11px;border:none;background:transparent;")
        root.addWidget(hint)
