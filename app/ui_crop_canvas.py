"""Interactive Qt6 canvas widget supporting Crop Box, 4-Corner Perspective Straighten, and Stamp Reticle."""

from __future__ import annotations

import math
from typing import Tuple

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPaintEvent, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

ASPECT_PRESETS: dict[str, float | None] = {
    "Free Crop": None,
    "Passport Photo (35:45)": 35.0 / 45.0,
    "Square (1:1)": 1.0,
    "A4 Portrait (210:297)": 210.0 / 297.0,
    "A4 Landscape (297:210)": 297.0 / 210.0,
    "Signature (3:1)": 3.0,
    "ID Card (85:54)": 85.0 / 54.0,
}

MODE_CROP = "crop"
MODE_CORNERS = "corners"
MODE_STAMP = "stamp"


def pil_to_qpixmap(im: Image.Image) -> QPixmap:
    rgb = im.convert("RGBA")
    data = rgb.tobytes("raw", "RGBA")
    qimg = QImage(data, rgb.width, rgb.height, rgb.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qimg.copy())


class CropCanvasWidget(QWidget):
    """Displays a PIL image and supports rectangle crop, 4-corner perspective quad, or stamp anchor placement."""

    cropChanged = Signal(object)     # emits (x1, y1, x2, y2) or None
    cornersChanged = Signal(object)  # emits [(x,y), (x,y), (x,y), (x,y)]
    stampMoved = Signal(object)      # emits (x, y)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 320)
        self.setMouseTracking(True)
        self._pixmap: QPixmap | None = None
        self._img_rect = QRectF()
        self._mode: str = MODE_CROP
        self._crop_norm: Tuple[float, float, float, float] | None = None
        self._aspect: float | None = None
        self._dragging = False
        self._moving = False
        self._drag_start = QPointF()
        self._move_start_crop: Tuple[float, float, float, float] | None = None

        # 4 normalized perspective corners: TL, TR, BR, BL
        self._corners: list[Tuple[float, float]] = [(0.08, 0.08), (0.92, 0.08), (0.92, 0.92), (0.08, 0.92)]
        self._active_corner: int = -1

        # Stamp anchor normalized (cx, cy)
        self._stamp_pos: Tuple[float, float] = (0.78, 0.82)
        self._dragging_stamp = False

    def set_mode(self, mode: str) -> None:
        self._mode = mode if mode in (MODE_CROP, MODE_CORNERS, MODE_STAMP) else MODE_CROP
        self.update()

    def mode(self) -> str:
        return self._mode

    def reset_corners(self) -> None:
        self._corners = [(0.08, 0.08), (0.92, 0.08), (0.92, 0.92), (0.08, 0.92)]
        self.cornersChanged.emit(list(self._corners))
        self.update()

    def corners_norm(self) -> list[Tuple[float, float]]:
        return list(self._corners)

    def stamp_pos_norm(self) -> Tuple[float, float]:
        return self._stamp_pos

    def set_stamp_pos_norm(self, nx: float, ny: float) -> None:
        self._stamp_pos = (max(0.05, min(0.95, nx)), max(0.05, min(0.95, ny)))
        self.update()

    def set_image(self, im: Image.Image | None, keep_crop: bool = False) -> None:
        self._pixmap = pil_to_qpixmap(im) if im is not None else None
        if not keep_crop:
            self._crop_norm = None
            self.cropChanged.emit(None)
        self.update()

    def set_aspect_ratio(self, ratio: float | None) -> None:
        self._aspect = ratio
        if self._crop_norm is not None and ratio is not None and not self._img_rect.isEmpty():
            x1, y1, x2, y2 = self._crop_norm
            w_px = (x2 - x1) * self._img_rect.width()
            h_px = w_px / ratio
            if y1 * self._img_rect.height() + h_px > self._img_rect.height():
                h_px = (1.0 - y1) * self._img_rect.height()
                w_px = h_px * ratio
            nx2 = min(1.0, x1 + w_px / self._img_rect.width())
            ny2 = min(1.0, y1 + h_px / self._img_rect.height())
            self._crop_norm = (x1, y1, nx2, ny2)
            self.cropChanged.emit(self._crop_norm)
            self.update()

    def clear_crop(self) -> None:
        self._crop_norm = None
        self.cropChanged.emit(None)
        self.update()

    def set_crop_norm(self, box: Tuple[float, float, float, float] | None) -> None:
        if box is None:
            self.clear_crop()
            return
        x1, y1, x2, y2 = box
        nx1 = max(0.0, min(0.95, float(x1)))
        ny1 = max(0.0, min(0.95, float(y1)))
        nx2 = max(nx1 + 0.02, min(1.0, float(x2)))
        ny2 = max(ny1 + 0.02, min(1.0, float(y2)))
        if nx1 <= 0.001 and ny1 <= 0.001 and nx2 >= 0.999 and ny2 >= 0.999:
            self._crop_norm = None
        else:
            self._crop_norm = (nx1, ny1, nx2, ny2)
        self.cropChanged.emit(self._crop_norm)
        self.update()

    def crop_norm(self) -> Tuple[float, float, float, float] | None:
        return self._crop_norm

    def _compute_image_rect(self) -> QRectF:
        if self._pixmap is None or self._pixmap.isNull():
            return QRectF()
        pad = 12.0
        avail_w = max(10.0, self.width() - 2 * pad)
        avail_h = max(10.0, self.height() - 2 * pad)
        pw = float(self._pixmap.width())
        ph = float(self._pixmap.height())
        scale = min(avail_w / pw, avail_h / ph)
        dw = pw * scale
        dh = ph * scale
        ox = (self.width() - dw) / 2.0
        oy = (self.height() - dh) / 2.0
        return QRectF(ox, oy, dw, dh)

    def _widget_to_norm(self, pt: QPointF) -> Tuple[float, float]:
        r = self._img_rect
        if r.isEmpty():
            return 0.0, 0.0
        nx = max(0.0, min(1.0, (pt.x() - r.left()) / r.width()))
        ny = max(0.0, min(1.0, (pt.y() - r.top()) / r.height()))
        return nx, ny

    def _norm_to_widget(self, nx: float, ny: float) -> QPointF:
        r = self._img_rect
        return QPointF(r.left() + nx * r.width(), r.top() + ny * r.height())

    def _crop_widget_rect(self) -> QRectF:
        if self._crop_norm is None or self._img_rect.isEmpty():
            return QRectF()
        x1, y1, x2, y2 = self._crop_norm
        r = self._img_rect
        return QRectF(
            r.left() + x1 * r.width(),
            r.top() + y1 * r.height(),
            (x2 - x1) * r.width(),
            (y2 - y1) * r.height(),
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._pixmap is None or event.button() != Qt.MouseButton.LeftButton:
            return
        self._img_rect = self._compute_image_rect()
        pt = event.position()
        if not self._img_rect.adjusted(-18, -18, 18, 18).contains(pt):
            return

        if self._mode == MODE_CORNERS:
            best_i, best_d = -1, 22.0
            for idx, (cx, cy) in enumerate(self._corners):
                wp = self._norm_to_widget(cx, cy)
                d = math.hypot(pt.x() - wp.x(), pt.y() - wp.y())
                if d < best_d:
                    best_d = d
                    best_i = idx
            if best_i >= 0:
                self._active_corner = best_i
                self.setCursor(Qt.CursorShape.CrossCursor)
            return

        if self._mode == MODE_STAMP:
            self._dragging_stamp = True
            nx, ny = self._widget_to_norm(pt)
            self._stamp_pos = (nx, ny)
            self.stampMoved.emit(self._stamp_pos)
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.update()
            return

        crect = self._crop_widget_rect()
        if not crect.isEmpty() and crect.contains(pt):
            self._moving = True
            self._drag_start = pt
            self._move_start_crop = self._crop_norm
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            self._dragging = True
            self._drag_start = pt
            nx, ny = self._widget_to_norm(pt)
            self._crop_norm = (nx, ny, nx, ny)
            self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._pixmap is None or self._img_rect.isEmpty():
            return
        pt = event.position()

        if self._mode == MODE_CORNERS and self._active_corner >= 0:
            nx, ny = self._widget_to_norm(pt)
            self._corners[self._active_corner] = (nx, ny)
            self.cornersChanged.emit(list(self._corners))
            self.update()
            return

        if self._mode == MODE_STAMP and self._dragging_stamp:
            nx, ny = self._widget_to_norm(pt)
            self._stamp_pos = (nx, ny)
            self.stampMoved.emit(self._stamp_pos)
            self.update()
            return

        if self._moving and self._move_start_crop is not None:
            dx = (pt.x() - self._drag_start.x()) / self._img_rect.width()
            dy = (pt.y() - self._drag_start.y()) / self._img_rect.height()
            x1, y1, x2, y2 = self._move_start_crop
            cw, ch = x2 - x1, y2 - y1
            nx1 = max(0.0, min(1.0 - cw, x1 + dx))
            ny1 = max(0.0, min(1.0 - ch, y1 + dy))
            self._crop_norm = (nx1, ny1, nx1 + cw, ny1 + ch)
            self.cropChanged.emit(self._crop_norm)
            self.update()
            return

        if self._dragging:
            sx, sy = self._widget_to_norm(self._drag_start)
            cx, cy = self._widget_to_norm(pt)
            if self._aspect is not None:
                dx_px = (cx - sx) * self._img_rect.width()
                dy_px = (cy - sy) * self._img_rect.height()
                sign_x = 1.0 if dx_px >= 0 else -1.0
                sign_y = 1.0 if dy_px >= 0 else -1.0
                w_px = abs(dx_px)
                h_px = w_px / self._aspect
                cx = max(0.0, min(1.0, sx + sign_x * (w_px / self._img_rect.width())))
                cy = max(0.0, min(1.0, sy + sign_y * (h_px / self._img_rect.height())))
            x1, x2 = sorted((sx, cx))
            y1, y2 = sorted((sy, cy))
            self._crop_norm = (x1, y1, x2, y2)
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._active_corner = -1
        self._dragging_stamp = False
        if self._moving:
            self._moving = False
            self._move_start_crop = None
            return
        if self._dragging:
            self._dragging = False
            if self._crop_norm is not None:
                x1, y1, x2, y2 = self._crop_norm
                if (x2 - x1) < 0.02 or (y2 - y1) < 0.02:
                    self._crop_norm = None
            self.cropChanged.emit(self._crop_norm)
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        painter.fillRect(self.rect(), QColor("#0B1220"))
        self._img_rect = self._compute_image_rect()
        if self._pixmap is None or self._img_rect.isEmpty():
            painter.setPen(QColor("#9CA3AF"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Select a document or image to preview")
            return

        painter.drawPixmap(self._img_rect.toRect(), self._pixmap)

        if self._mode == MODE_CORNERS:
            pts = [self._norm_to_widget(cx, cy) for (cx, cy) in self._corners]
            poly = QPolygonF(pts)
            painter.setPen(QPen(QColor("#F59E0B"), 2.5))
            painter.setBrush(QColor(245, 158, 11, 35))
            painter.drawPolygon(poly)
            labels = ["TL", "TR", "BR", "BL"]
            for idx, wp in enumerate(pts):
                painter.setBrush(QColor("#38BDF8"))
                painter.setPen(QPen(QColor("#0F172A"), 2))
                painter.drawEllipse(wp, 8.0, 8.0)
                badge_rect = QRectF(wp.x() + 9, wp.y() - 18, 28, 17)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(15, 23, 42, 215))
                painter.drawRoundedRect(badge_rect, 4.0, 4.0)
                painter.setPen(QColor("#FDE68A"))
                painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, labels[idx])
            # 4x circular magnifier loupe while dragging a corner
            dc = self._active_corner
            if 0 <= dc < len(self._corners) and self._pixmap and not self._pixmap.isNull():
                nx, ny = self._corners[dc]
                wp = pts[dc]
                pw, ph = self._pixmap.width(), self._pixmap.height()
                loupe_r = 68.0
                src_half = loupe_r / 4.0 * (pw / max(1.0, self._img_rect.width()))
                sx = nx * pw
                sy = ny * ph
                src_rect = QRectF(sx - src_half, sy - src_half, src_half * 2, src_half * 2)
                lx = wp.x() - loupe_r - 18 if wp.x() > self.width() / 2 else wp.x() + 18
                ly = max(12.0, min(self.height() - loupe_r * 2 - 12, wp.y() - loupe_r))
                lrect = QRectF(lx, ly, loupe_r * 2, loupe_r * 2)
                from PySide6.QtGui import QPainterPath
                clip = QPainterPath()
                clip.addEllipse(lrect)
                painter.save()
                painter.setClipPath(clip)
                painter.fillRect(lrect, QColor("#020617"))
                painter.drawPixmap(lrect, self._pixmap, src_rect)
                painter.setPen(QPen(QColor("#38BDF8"), 1.5))
                painter.drawLine(QPointF(lrect.center().x() - 14, lrect.center().y()), QPointF(lrect.center().x() + 14, lrect.center().y()))
                painter.drawLine(QPointF(lrect.center().x(), lrect.center().y() - 14), QPointF(lrect.center().x(), lrect.center().y() + 14))
                painter.restore()
                painter.setPen(QPen(QColor("#38BDF8"), 3.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(lrect)
            return

        if self._mode == MODE_STAMP:
            sp = self._norm_to_widget(*self._stamp_pos)
            painter.setPen(QPen(QColor("#10B981"), 2.0, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(16, 185, 129, 45))
            painter.drawRect(QRectF(sp.x() - 48, sp.y() - 22, 96, 44))
            painter.setPen(QColor("#34D399"))
            painter.drawText(QRectF(sp.x() - 48, sp.y() - 22, 96, 44), Qt.AlignmentFlag.AlignCenter, "STAMP")
            return

        crect = self._crop_widget_rect()
        if not crect.isEmpty():
            dim = QColor(0, 0, 0, 135)
            ir = self._img_rect
            painter.fillRect(QRectF(ir.left(), ir.top(), ir.width(), crect.top() - ir.top()), dim)
            painter.fillRect(QRectF(ir.left(), crect.bottom(), ir.width(), ir.bottom() - crect.bottom()), dim)
            painter.fillRect(QRectF(ir.left(), crect.top(), crect.left() - ir.left(), crect.height()), dim)
            painter.fillRect(QRectF(crect.right(), crect.top(), ir.right() - crect.right(), crect.height()), dim)

            painter.setPen(QPen(QColor("#38BDF8"), 2))
            painter.drawRect(crect)
            painter.setBrush(QColor("#38BDF8"))
            for pt in (crect.topLeft(), crect.topRight(), crect.bottomLeft(), crect.bottomRight()):
                painter.drawRect(QRectF(pt.x() - 4, pt.y() - 4, 8, 8))
