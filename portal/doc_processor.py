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
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFile, ImageFilter, ImageOps

try:
    import pypdfium2 as pdfium  # type: ignore[import-not-found]

    _HAS_PYPDFIUM = True
except ImportError:
    pdfium = None
    _HAS_PYPDFIUM = False

ImageFile.MAXBLOCK = max(getattr(ImageFile, "MAXBLOCK", 65536), 8 * 1024 * 1024)


def _jpeg_bytes(img: Image.Image, quality: int) -> bytes:
    """Encode RGB image to JPEG cleanly, falling back if optimize buffer exceeds limits."""
    rgb = img if img.mode == "RGB" else img.convert("RGB")
    q = max(5, min(95, int(quality)))
    for opt in (True, False):
        buf = io.BytesIO()
        try:
            rgb.save(buf, format="JPEG", quality=q, optimize=opt)
            return buf.getvalue()
        except OSError:
            if not opt:
                raise
    return buf.getvalue()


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
    """Render a single PDF page to PNG bytes using pypdfium2 or pdftoppm fallback."""
    if _HAS_PYPDFIUM and pdfium is not None:
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            n_pages = len(doc)
            if n_pages <= 0:
                raise ValueError("PDF has no pages.")
            idx = max(0, min(n_pages - 1, int(page) - 1))
            scale = float(dpi) / 72.0
            im = doc[idx].render(scale=scale).to_pil().convert("RGB")
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            return buf.getvalue()
        finally:
            doc.close()

    if not shutil.which("pdftoppm"):
        raise ValueError("Could not render PDF page (install pypdfium2 or poppler).")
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


def normalize_image_exif(raw_bytes: bytes, ext: str) -> bytes:
    """Apply EXIF orientation transpose if present so raw previews match Studio coordinates 1:1."""
    low = (ext or "").lower()
    if low not in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"):
        return raw_bytes
    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            exif = im.getexif() if hasattr(im, "getexif") else None
            orient = int(exif.get(274, 1)) if exif else 1
            if orient == 1:
                return raw_bytes
            transposed = ImageOps.exif_transpose(im)
            buf = io.BytesIO()
            fmt = "PNG" if low == ".png" else ("WEBP" if low == ".webp" else "JPEG")
            if fmt == "JPEG" and transposed.mode in ("RGBA", "P"):
                transposed = transposed.convert("RGB")
            transposed.save(buf, format=fmt, quality=92) if fmt in ("JPEG", "WEBP") else transposed.save(buf, format=fmt)
            return buf.getvalue()
    except Exception:
        return raw_bytes


def process_image_document(
    raw_bytes: bytes,
    *,
    output_format: str = "jpg",
    rotate_deg: int = 0,
    target_kb: int | None = None,
    crop_pct: tuple[float, float, float, float] | None = None,
    quad_pct: list[tuple[float, float]] | None = None,
    ops: list[dict] | None = None,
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
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "P") and fmt in ("jpg", "pdf"):
        img = img.convert("RGB")
    elif img.mode == "P":
        img = img.convert("RGB")

    def _do_rotate(cur: Image.Image, deg: float | int) -> Image.Image:
        d = float(deg or 0)
        if int(round(d)) % 360 == 0 and abs(d) < 0.01:
            return cur
        fill = (255, 255, 255) if cur.mode == "RGB" else (255, 255, 255, 255) if cur.mode == "RGBA" else None
        return cur.rotate(-d, expand=True, fillcolor=fill)

    def _do_crop(cur: Image.Image, box: tuple[float, float, float, float]) -> Image.Image:
        l, t, r, b = float(box[0]), float(box[1]), float(box[2]), float(box[3])
        if l <= 0.1 and t <= 0.1 and r >= 99.9 and b >= 99.9:
            return cur
        w, h = cur.size
        left = max(0, min(w - 1, int(round(w * (l / 100.0)))))
        top = max(0, min(h - 1, int(round(h * (t / 100.0)))))
        right = max(left + 1, min(w, int(round(w * (r / 100.0)))))
        bottom = max(top + 1, min(h, int(round(h * (b / 100.0)))))
        return cur.crop((left, top, right, bottom))

    if isinstance(ops, list) and len(ops) > 0:
        for step in ops:
            if not isinstance(step, dict):
                continue
            kind = str(step.get("op", "")).strip().lower()
            if kind == "quad":
                pts_raw = step.get("pts") if step.get("pts") is not None else step.get("quad_pct")
                if isinstance(pts_raw, list) and len(pts_raw) == 4:
                    img = _apply_quad_perspective(img, [(float(pt[0]), float(pt[1])) for pt in pts_raw])
            elif kind == "rotate":
                img = _do_rotate(img, float(step.get("deg", 0) or 0))
            elif kind == "crop":
                box_raw = step.get("box") if step.get("box") is not None else step.get("crop_pct")
                if isinstance(box_raw, list) and len(box_raw) == 4:
                    img = _do_crop(img, (float(box_raw[0]), float(box_raw[1]), float(box_raw[2]), float(box_raw[3])))
    else:
        if quad_pct is not None:
            img = _apply_quad_perspective(img, quad_pct)

        if rotate_deg and int(rotate_deg) % 360 != 0:
            img = _do_rotate(img, rotate_deg)

        if crop_pct is not None:
            img = _do_crop(img, crop_pct)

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
            out = _fit_jpg_to_bytes(img, target_bytes)
        else:
            out = _jpeg_bytes(img, 88)
        ext = ".jpg"
    elif fmt == "png":
        if target_bytes:
            out = _fit_png_to_bytes(img, target_bytes)
        else:
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True, compress_level=9)
            out = buf.getvalue()
        ext = ".png"
    else:
        if target_bytes:
            out = _fit_pdf_to_bytes([img], target_bytes)
        else:
            out = _images_to_dct_pdf([img], quality=88)
        ext = ".pdf"

    return out, ext


def _fit_jpg_to_bytes(img: Image.Image, target_bytes: int, min_quality: int = 16) -> bytes:
    """Binary-search JPEG quality + progressive Lanczos downscale so output <= target_bytes."""
    work = img if img.mode == "RGB" else img.convert("RGB")
    last_data = b""
    for _ in range(14):
        hi_data = _jpeg_bytes(work, 94)
        if len(hi_data) <= target_bytes:
            return hi_data

        lo, hi = min_quality, 93
        best = b""
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = _jpeg_bytes(work, mid)
            if len(cand) <= target_bytes:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        if best:
            return best

        last_data = _jpeg_bytes(work, min_quality)
        if len(last_data) <= target_bytes:
            return last_data

        ratio = (float(target_bytes) / float(max(1, len(last_data)))) ** 0.5 * 0.90
        scale = max(0.45, min(0.84, ratio))
        nw = max(48, int(round(work.width * scale)))
        nh = max(48, int(round(work.height * scale)))
        if nw == work.width and nh == work.height:
            break
        work = work.resize((nw, nh), Image.Resampling.LANCZOS)

    for q in (12, 8, 5):
        last_data = _jpeg_bytes(work, q)
        if len(last_data) <= target_bytes:
            return last_data
    return last_data


def _fit_png_to_bytes(img: Image.Image, target_bytes: int) -> bytes:
    """Fit PNG under target_bytes via optimize=True, adaptive palette quantize, and progressive downscale."""
    work = img
    last_data = b""
    for _ in range(14):
        buf = io.BytesIO()
        work.save(buf, format="PNG", optimize=True, compress_level=9)
        data = buf.getvalue()
        if len(data) <= target_bytes:
            return data

        rgb_w = work.convert("RGB")
        for n_colors in (256, 128, 64, 32):
            try:
                q_im = rgb_w.quantize(colors=n_colors, method=Image.Quantize.MEDIANCUT)
                q_buf = io.BytesIO()
                q_im.save(q_buf, format="PNG", optimize=True, compress_level=9)
                q_data = q_buf.getvalue()
                last_data = q_data
                if len(q_data) <= target_bytes:
                    return q_data
            except Exception:
                pass

        ratio = (float(target_bytes) / float(max(1, len(last_data or data)))) ** 0.5 * 0.88
        scale = max(0.45, min(0.84, ratio))
        nw = max(48, int(round(work.width * scale)))
        nh = max(48, int(round(work.height * scale)))
        if nw == work.width and nh == work.height:
            break
        work = work.resize((nw, nh), Image.Resampling.LANCZOS)
    return last_data


def _images_to_dct_pdf(pages: list[Image.Image], quality: int = 85, dpi: float = 150.0) -> bytes:
    """Encode 1..N PIL Images cleanly using JPEG DCTDecode streams inside a compact PDF."""
    objs: list[bytes] = []
    kids: list[str] = []
    next_id = 3
    for pg in pages:
        rgb = pg if pg.mode == "RGB" else pg.convert("RGB")
        jpg = _jpeg_bytes(rgb, quality)
        w_pt = round(rgb.width * 72.0 / dpi, 2)
        h_pt = round(rgb.height * 72.0 / dpi, 2)
        page_id = next_id
        img_id = next_id + 1
        cnt_id = next_id + 2
        next_id += 3
        kids.append(f"{page_id} 0 R")
        stream_cmd = f"q {w_pt} 0 0 {h_pt} 0 0 cm /Im0 Do Q\n".encode("ascii")
        objs.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w_pt} {h_pt}] "
            f"/Resources << /XObject << /Im0 {img_id} 0 R >> >> /Contents {cnt_id} 0 R >>\nendobj\n".encode("ascii")
        )
        objs.append(
            f"{img_id} 0 obj\n<< /Type /XObject /Subtype /Image /Width {rgb.width} /Height {rgb.height} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpg)} >>\nstream\n".encode("ascii")
            + jpg
            + b"\nendstream\nendobj\n"
        )
        objs.append(
            f"{cnt_id} 0 obj\n<< /Length {len(stream_cmd)} >>\nstream\n".encode("ascii")
            + stream_cmd
            + b"endstream\nendobj\n"
        )

    header = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        f"2 0 obj\n<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>\nendobj\n".encode("ascii"),
    ]
    all_objs = header + objs
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for o in all_objs:
        offsets.append(len(out))
        out.extend(o)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(all_objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(all_objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


def _fit_pdf_to_bytes(pages: list[Image.Image], target_bytes: int, min_quality: int = 16) -> bytes:
    """Binary-search JPEG quality + progressive scale to pack 1..N pages into a PDF <= target_bytes."""
    work_pages = [pg.copy() for pg in pages]
    last_pdf = b""
    for _ in range(14):
        hi_pdf = _images_to_dct_pdf(work_pages, quality=92)
        if len(hi_pdf) <= target_bytes:
            return hi_pdf

        lo, hi = min_quality, 91
        best = b""
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = _images_to_dct_pdf(work_pages, quality=mid)
            if len(cand) <= target_bytes:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        if best:
            return best

        min_pdf = _images_to_dct_pdf(work_pages, quality=min_quality)
        last_pdf = min_pdf
        if len(last_pdf) <= target_bytes:
            return last_pdf

        ratio = (float(target_bytes) / float(max(1, len(last_pdf)))) ** 0.5 * 0.90
        scale = max(0.45, min(0.84, ratio))
        scaled: list[Image.Image] = []
        changed = False
        for pg in work_pages:
            nw = max(72, int(round(pg.width * scale)))
            nh = max(72, int(round(pg.height * scale)))
            if nw != pg.width or nh != pg.height:
                changed = True
            scaled.append(pg.resize((nw, nh), Image.Resampling.LANCZOS))
        if not changed:
            break
        work_pages = scaled

    for q in (12, 8, 5):
        last_pdf = _images_to_dct_pdf(work_pages, quality=q)
        if len(last_pdf) <= target_bytes:
            return last_pdf
    return last_pdf


def compress_multipage_pdf_document(
    pdf_bytes: bytes,
    *,
    target_kb: int | None = None,
    brightness: float = 1.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    sharpness: float = 1.0,
    smooth: float = 0.0,
    grayscale: bool = False,
    max_pages: int = 25,
) -> bytes:
    """Render all pages of a PDF (up to max_pages), apply tone filters, and compress <= target_kb."""
    rendered: list[Image.Image] = []
    if _HAS_PYPDFIUM and pdfium is not None:
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            n_pages = min(len(doc), max(1, int(max_pages)))
            scale = 150.0 / 72.0
            for idx in range(n_pages):
                im = doc[idx].render(scale=scale).to_pil().convert("RGB")
                rendered.append(im)
        finally:
            doc.close()
    elif shutil.which("pdftoppm"):
        import subprocess
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory(prefix="cdesk_mp_") as tmp:
            in_pdf = Path(tmp) / "in.pdf"
            in_pdf.write_bytes(pdf_bytes)
            pref = Path(tmp) / "p"
            subprocess.run(["pdftoppm", "-png", "-r", "150", "-l", str(max_pages), str(in_pdf), str(pref)], check=True)
            for p_png in sorted(Path(tmp).glob("p-*.png")):
                with Image.open(p_png) as pim:
                    rendered.append(pim.convert("RGB"))
    if not rendered:
        raise ValueError("Unable to render PDF pages for compression.")

    filtered: list[Image.Image] = []
    for pg in rendered:
        im = pg
        if abs(brightness - 1.0) > 0.01:
            im = ImageEnhance.Brightness(im).enhance(max(0.2, min(2.5, brightness)))
        if abs(contrast - 1.0) > 0.01:
            im = ImageEnhance.Contrast(im).enhance(max(0.2, min(2.5, contrast)))
        if abs(saturation - 1.0) > 0.01:
            im = ImageEnhance.Color(im).enhance(max(0.0, min(2.5, saturation)))
        if abs(sharpness - 1.0) > 0.01:
            im = ImageEnhance.Sharpness(im).enhance(max(0.0, min(3.0, sharpness)))
        if smooth > 0.05:
            im = im.filter(ImageFilter.GaussianBlur(radius=min(5.0, smooth)))
        if grayscale:
            im = ImageOps.grayscale(im).convert("RGB")
        filtered.append(im)

    if target_kb and target_kb > 0:
        return _fit_pdf_to_bytes(filtered, int(target_kb) * 1024)
    return _images_to_dct_pdf(filtered, quality=86)
