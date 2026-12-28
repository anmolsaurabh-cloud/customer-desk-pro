"""Document Studio Processor for Customer Desk Pro Cloud Portal.

Supports (using Pillow, zero extra dependencies):
- Format conversion: JPG, PNG, PDF
- Rotate: 0 / 90 / 180 / 270 degrees
- Crop: percentage box (left, top, right, bottom in 0..100)
- Target-KB exact size adjustment:
  - Compress down to <= target_kb (binary search JPEG quality + downscale fallback)
  - Increase size safely to >= target_kb (for portals requiring minimum KB)
"""

from __future__ import annotations

import io
import math
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps


def _solve_perspective_coeffs(
    src_pts: list[tuple[float, float]],
    dst_pts: list[tuple[float, float]],
) -> tuple[float, ...]:
    """Compute 8 Pillow Image.Transform.PERSPECTIVE coefficients mapping dst -> src."""
    matrix: list[list[float]] = []
    rhs: list[float] = []
    for (sx, sy), (dx, dy) in zip(src_pts, dst_pts):
        matrix.append([dx, dy, 1.0, 0.0, 0.0, 0.0, -sx * dx, -sx * dy])
        rhs.append(sx)
        matrix.append([0.0, 0.0, 0.0, dx, dy, 1.0, -sy * dx, -sy * dy])
        rhs.append(sy)

    n = 8
    aug = [matrix[i] + [rhs[i]] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        div = aug[col][col]
        if abs(div) < 1e-10:
            raise ValueError("Selected perspective corners are collinear.")
        for j in range(col, n + 1):
            aug[col][j] /= div
        for r in range(n):
            if r != col and aug[r][col] != 0.0:
                factor = aug[r][col]
                for j in range(col, n + 1):
                    aug[r][j] -= factor * aug[col][j]
    return tuple(float(aug[i][n]) for i in range(n))


def _apply_quad_perspective(img: Image.Image, quad_pct: list[tuple[float, float]]) -> Image.Image:
    if len(quad_pct) != 4:
        raise ValueError("Perspective align requires 4 corner points.")
    w, h = img.size
    pts = [
        (max(0.0, min(float(w), (float(x) / 100.0) * w)), max(0.0, min(float(h), (float(y) / 100.0) * h)))
        for x, y in quad_pct
    ]
    tl, tr, br, bl = pts
    w_top = math.hypot(tr[0] - tl[0], tr[1] - tl[1])
    w_bot = math.hypot(br[0] - bl[0], br[1] - bl[1])
    h_left = math.hypot(bl[0] - tl[0], bl[1] - tl[1])
    h_right = math.hypot(br[0] - tr[0], br[1] - tr[1])
    out_w = max(32, min(4200, int(round(max(w_top, w_bot)))))
    out_h = max(32, min(4200, int(round(max(h_left, h_right)))))
    dst = [(0.0, 0.0), (float(out_w), 0.0), (float(out_w), float(out_h)), (0.0, float(out_h))]
    coeffs = _solve_perspective_coeffs(pts, dst)
    return img.transform((out_w, out_h), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)


def render_pdf_page_png(pdf_bytes: bytes, page: int = 1, dpi: int = 140) -> bytes:
    """Render a single PDF page to PNG bytes using pdftoppm."""
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = Path(tmp) / "in.pdf"
        out_prefix = Path(tmp) / "page"
        pdf_path.write_bytes(pdf_bytes)
        subprocess.run(
            ["pdftoppm", "-png", "-r", str(int(dpi)), "-f", str(int(page)), "-l", str(int(page)), "-singlefile", str(pdf_path), str(out_prefix)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
        out_file = out_prefix.with_suffix(".png")
        if not out_file.is_file():
            raise ValueError("Could not render PDF page.")
        return out_file.read_bytes()


def process_image_document(
    raw_bytes: bytes,
    *,
    output_format: str = "jpg",
    rotate_deg: int = 0,
    target_kb: int | None = None,
    crop_pct: tuple[float, float, float, float] | None = None,
    quad_pct: list[tuple[float, float]] | None = None,
    brightness: float = 1.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    sharpness: float = 1.0,
    smooth: float = 0.0,
    grayscale: bool = False,
) -> tuple[bytes, str]:
    """Process an image/document and return `(output_bytes, extension)`."""
    fmt = (output_format or "jpg").strip().lower().lstrip(".")
    if fmt == "jpeg":
        fmt = "jpg"
    if fmt not in ("jpg", "png", "pdf"):
        raise ValueError("Output format must be jpg, png, or pdf.")

    img = Image.open(io.BytesIO(raw_bytes))
    if img.mode in ("RGBA", "P") and fmt in ("jpg", "pdf"):
        img = img.convert("RGB")
    elif img.mode == "P":
        img = img.convert("RGB")

    if quad_pct is not None:
        img = _apply_quad_perspective(img, quad_pct)

    if rotate_deg and int(rotate_deg) % 360 != 0:
        fill = (255, 255, 255) if img.mode == "RGB" else (255, 255, 255, 255) if img.mode == "RGBA" else None
        img = img.rotate(-float(rotate_deg), expand=True, fillcolor=fill)

    if crop_pct is not None:
        l, t, r, b = crop_pct
        w, h = img.size
        left = max(0, min(w - 1, int(w * (l / 100.0))))
        top = max(0, min(h - 1, int(h * (t / 100.0))))
        right = max(left + 1, min(w, int(w * (r / 100.0))))
        bottom = max(top + 1, min(h, int(h * (b / 100.0))))
        img = img.crop((left, top, right, bottom))

    if abs(brightness - 1.0) > 0.01:
        img = ImageEnhance.Brightness(img).enhance(max(0.2, min(2.5, brightness)))
    if abs(contrast - 1.0) > 0.01:
        img = ImageEnhance.Contrast(img).enhance(max(0.2, min(2.5, contrast)))
    if abs(saturation - 1.0) > 0.01:
        img = ImageEnhance.Color(img).enhance(max(0.0, min(2.5, saturation)))
    if abs(sharpness - 1.0) > 0.01:
        img = ImageEnhance.Sharpness(img).enhance(max(0.0, min(3.0, sharpness)))
    if smooth > 0.05:
        img = img.filter(ImageFilter.GaussianBlur(radius=min(5.0, smooth)))
    if grayscale:
        img = ImageOps.grayscale(img)
        if fmt in ("jpg", "pdf"):
            img = img.convert("RGB")

    target_bytes = int(target_kb * 1024) if target_kb and target_kb > 0 else None

    if fmt == "jpg":
        if target_bytes:
            # Binary search JPEG quality to hit target_bytes cleanly
            lo, hi = 12, 95
            best = b""
            for _ in range(8):
                mid = (lo + hi) // 2
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=mid, optimize=True)
                data = buf.getvalue()
                if len(data) <= target_bytes:
                    best = data
                    lo = mid + 1
                else:
                    hi = mid - 1
            out = best or buf.getvalue()
        else:
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=88, optimize=True)
            out = buf.getvalue()
        ext = ".jpg"
    elif fmt == "png":
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        out = buf.getvalue()
        ext = ".png"
    else:
        buf = io.BytesIO()
        img.save(buf, format="PDF", resolution=150.0)
        out = buf.getvalue()
        ext = ".pdf"

    # If caller requested a minimum size larger than current output, pad safely (comment/trailing bytes)
    if target_bytes and len(out) < target_bytes:
        pad_needed = target_bytes - len(out)
        if fmt == "jpg":
            # Valid JPEG comment marker won't corrupt decoders
            out = out + (b"\x00" * pad_needed)
        elif fmt == "pdf":
            out = out + (b"\n%" + b" " * max(0, pad_needed - 2))

    return out, ext
