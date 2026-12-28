"""Generate a multi-size Windows .ico file from app/logo.svg."""

from __future__ import annotations

import io
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    svg_path = root / "app" / "logo.svg"
    out_ico = Path(__file__).resolve().parent / "app_icon.ico"

    app = QGuiApplication.instance() or QGuiApplication([])
    svg_bytes = svg_path.read_bytes()
    renderer = QSvgRenderer(QByteArray(svg_bytes))

    sizes = [16, 24, 32, 48, 64, 128, 256]
    images: list[Image.Image] = []
    for sz in sizes:
        qimg = QImage(sz, sz, QImage.Format.Format_RGBA8888)
        qimg.fill(Qt.GlobalColor.transparent)
        painter = QPainter(qimg)
        renderer.render(painter)
        painter.end()
        raw = bytes(qimg.bits())
        im = Image.frombytes("RGBA", (sz, sz), raw, "raw", "RGBA")
        images.append(im)

    images[-1].save(out_ico, format="ICO", sizes=[(s, s) for s in sizes], append_images=images[:-1])
    print(f"Generated {out_ico} ({out_ico.stat().st_size} bytes)")
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
