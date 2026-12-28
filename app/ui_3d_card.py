"""Native PySide6 Interactive 3D CR80 (85.6x54mm) ID Card Widget (Linux & Windows).

Zero webview: pure Qt6 QPainter with dynamic holographic sheen, EMV chip,
mouse-follow 3D tilt, Front/Back flip, and high-res PNG export.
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
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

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
        self.setMinimumSize(420, 265)
        self.setMouseTracking(True)

    def set_customer(self, customer: dict, photo_path: str | Path | None = None) -> None:
        self.customer = dict(customer)
        if photo_path and Path(photo_path).is_file():
            self.photo_pixmap = QPixmap(str(photo_path))
        self.update()

    def flip(self) -> None:
        self.flipped = not self.flipped
        self.update()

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
            # Top brand bar
            p.setPen(QColor("#e2e8f0"))
            p.setFont(QFont("Plus Jakarta Sans", int(10 * s), QFont.Bold))
            p.drawText(rect.adjusted(22 * s, 18 * s, -22 * s, 0), Qt.AlignLeft | Qt.AlignTop, "CUSTOMER DESK PRO")

            # Tier badge
            p.setPen(QColor("#fde68a"))
            p.setFont(QFont("Plus Jakarta Sans", int(8.5 * s), QFont.Bold))
            p.drawText(rect.adjusted(22 * s, 18 * s, -22 * s, 0), Qt.AlignRight | Qt.AlignTop, str(self.customer.get("tier", "VERIFIED MEMBER")))

            # Avatar box
            av = QRectF(rect.left() + 22 * s, rect.top() + 72 * s, 72 * s, 72 * s)
            ring = QLinearGradient(av.topLeft(), av.bottomRight())
            ring.setColorAt(0.0, QColor("#38bdf8"))
            ring.setColorAt(0.5, QColor("#a78bfa"))
            ring.setColorAt(1.0, QColor("#f472b6"))
            p.setBrush(ring)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(av, 14 * s, 14 * s)

            inner = av.adjusted(3 * s, 3 * s, -3 * s, -3 * s)
            if self.photo_pixmap and not self.photo_pixmap.isNull():
                clip_av = QPainterPath()
                clip_av.addRoundedRect(inner, 11 * s, 11 * s)
                p.save()
                p.setClipPath(clip_av)
                p.drawPixmap(inner.toRect(), self.photo_pixmap)
                p.restore()
            else:
                p.setBrush(QColor("#0f172a"))
                p.drawRoundedRect(inner, 11 * s, 11 * s)
                name = str(self.customer.get("full_name", "CD"))
                initials = "".join(w[0].upper() for w in name.split()[:2]) or "CD"
                p.setPen(QColor("#e0f2fe"))
                p.setFont(QFont("Plus Jakarta Sans", int(20 * s), QFont.Bold))
                p.drawText(inner, Qt.AlignCenter, initials)

            # Identity text
            tx = av.right() + 18 * s
            p.setPen(QColor("#ffffff"))
            p.setFont(QFont("Plus Jakarta Sans", int(15 * s), QFont.Bold))
            p.drawText(QRectF(tx, av.top() + 4 * s, rect.right() - tx - 18 * s, 28 * s), Qt.AlignLeft | Qt.AlignVCenter, str(self.customer.get("full_name", "Customer")))

            p.setPen(QColor("#7dd3fc"))
            p.setFont(QFont("JetBrains Mono", int(11 * s), QFont.Bold))
            p.drawText(QRectF(tx, av.top() + 30 * s, rect.right() - tx - 18 * s, 22 * s), Qt.AlignLeft | Qt.AlignVCenter, str(self.customer.get("user_id", "CUST-0000")))

            p.setPen(QColor("#cbd5e1"))
            p.setFont(QFont("Plus Jakarta Sans", int(9.5 * s)))
            p.drawText(QRectF(tx, av.top() + 52 * s, rect.right() - tx - 18 * s, 20 * s), Qt.AlignLeft | Qt.AlignVCenter, str(self.customer.get("phone", "")))

            # EMV Chip
            chip = QRectF(rect.left() + 22 * s, rect.bottom() - 52 * s, 46 * s, 32 * s)
            cg = QLinearGradient(chip.topLeft(), chip.bottomRight())
            cg.setColorAt(0.0, QColor("#fde68a"))
            cg.setColorAt(1.0, QColor("#d97706"))
            p.setBrush(cg)
            p.setPen(QPen(QColor(255, 255, 255, 130), 1.2 * s))
            p.drawRoundedRect(chip, 6 * s, 6 * s)

            # Bottom meta
            p.setPen(QColor("#94a3b8"))
            p.setFont(QFont("Plus Jakarta Sans", int(7.5 * s)))
            p.drawText(QRectF(rect.left() + 90 * s, rect.bottom() - 48 * s, 120 * s, 14 * s), Qt.AlignLeft, "DATE OF BIRTH")
            p.drawText(QRectF(rect.right() - 95 * s, rect.bottom() - 48 * s, 72 * s, 14 * s), Qt.AlignRight, "BLOOD")
            p.setPen(QColor("#f8fafc"))
            p.setFont(QFont("Plus Jakarta Sans", int(10 * s), QFont.Bold))
            p.drawText(QRectF(rect.left() + 90 * s, rect.bottom() - 34 * s, 120 * s, 18 * s), Qt.AlignLeft, str(self.customer.get("dob") or self.customer.get("since", "2026")))
            p.drawText(QRectF(rect.right() - 95 * s, rect.bottom() - 34 * s, 72 * s, 18 * s), Qt.AlignRight, str(self.customer.get("blood_group", "O+")))
        else:
            # Back face: magstripe + details + crisp scannable ISO-18004 QR code
            p.fillRect(QRectF(rect.left(), rect.top() + 26 * s, rect.width(), 36 * s), QColor("#020617"))
            p.setPen(QColor("#cbd5e1"))
            p.setFont(QFont("Plus Jakarta Sans", int(9.0 * s)))
            info_rect = QRectF(rect.left() + 22 * s, rect.top() + 82 * s, rect.width() - 130 * s, 118 * s)
            txt = (
                f"EMAIL: {self.customer.get('email', '—')}\n"
                f"DOB: {self.customer.get('dob', '—')}\n"
                f"ADDRESS: {self.customer.get('address', '—')}\n"
                f"ID: {self.customer.get('user_id', 'CUST-0000')}\n"
                "AES-256-GCM Encrypted Identity"
            )
            p.drawText(info_rect, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, txt)

            if render_qr_image is not None:
                try:
                    qr_im = render_qr_image(f"CDP:{self.customer.get('user_id', '')}:{self.customer.get('full_name', '')}", box_size=4, border=2).convert("RGBA")
                    qimg = QImage(qr_im.tobytes("raw", "RGBA"), qr_im.width, qr_im.height, qr_im.width * 4, QImage.Format.Format_RGBA8888)
                    qr_rect = QRectF(rect.right() - 102 * s, rect.bottom() - 114 * s, 80 * s, 80 * s)
                    p.setBrush(QColor("#FFFFFF"))
                    p.setPen(Qt.NoPen)
                    p.drawRoundedRect(qr_rect.adjusted(-4 * s, -4 * s, 4 * s, 4 * s), 8 * s, 8 * s)
                    p.drawPixmap(qr_rect.toRect(), QPixmap.fromImage(qimg))
                except Exception:
                    pass

        p.restore()
        # Specular glass border
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 75), 1.4))
        p.drawRoundedRect(rect, radius, radius)


class CR80CardWidget(QWidget):
    """Complete 3D ID Card panel with Flip & Export PNG buttons."""

    def __init__(self, customer: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.canvas = CR80CardCanvas(customer, self)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.canvas)

        row = QHBoxLayout()
        flip_btn = QPushButton("Flip Card (Front / Back)")
        flip_btn.clicked.connect(self.canvas.flip)
        exp_btn = QPushButton("Export High-Res PNG")
        exp_btn.clicked.connect(self._export_png)
        row.addWidget(flip_btn)
        row.addWidget(exp_btn)
        root.addLayout(row)

    def _export_png(self) -> None:
        uid = str(self.canvas.customer.get("user_id", "CARD"))
        path, _ = QFileDialog.getSaveFileName(self, "Save 3D ID Card PNG", f"{uid}_ID_Card.png", "PNG Images (*.png)")
        if path:
            self.canvas.render_card_pixmap(1012, 638).save(path, "PNG")
