"""Document processing, conversion, crop/rotate, and exact target-KB sizing engine.

Supports:
- Images: JPEG, PNG, WEBP, TIFF, BMP
- PDF: Page rendering via `pdftoppm`, compression via Ghostscript (`gs`) / Pillow
- Exact target size (`target_kb`): quality binary search + progressive resolution scaling
- Non-destructive versioning in customer vault (`v1`, `v2`, `v3`, ...)
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

from PIL import Image, ImageDraw, ImageFile, ImageOps

ImageFile.MAXBLOCK = max(getattr(ImageFile, "MAXBLOCK", 65536), 8 * 1024 * 1024)

SUPPORTED_OUTPUT_FORMATS = ["JPEG", "PNG", "WEBP", "TIFF", "PDF"]

FORMAT_EXTENSIONS = {
    "JPEG": ".jpg",
    "JPG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
    "TIFF": ".tiff",
    "PDF": ".pdf",
}


def sanitize_filename(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return stem or "document"


def detect_format(path: str | Path) -> str:
    ext = Path(path).suffix.lower().lstrip(".")
    if ext in ("jpg", "jpeg"):
        return "JPEG"
    if ext == "tif":
        return "TIFF"
    if ext:
        return ext.upper()
    return "BIN"


def is_pdf(path: str | Path) -> bool:
    return Path(path).suffix.lower() == ".pdf"


def is_image(path: str | Path) -> bool:
    ext = Path(path).suffix.lower()
    return ext in {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif"}


def allocate_doc_dir(vault_dir: Path, customer_code: str, doc_id: int) -> Path:
    d = vault_dir / sanitize_filename(customer_code) / f"doc_{doc_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def store_initial_upload(
    vault_dir: Path,
    customer_code: str,
    src_path: str | Path,
    temp_tag: str = "upload",
) -> Tuple[Path, str, int, int, int]:
    """Copy a file into the customer's vault staging path and inspect dimensions."""
    src = Path(src_path)
    if not src.is_file():
        raise FileNotFoundError(f"Source file not found: {src}")
    cust_dir = vault_dir / sanitize_filename(customer_code)
    cust_dir.mkdir(parents=True, exist_ok=True)
    safe_name = sanitize_filename(src.name)
    fmt = detect_format(src)
    size_bytes = src.stat().st_size
    w, h = inspect_dimensions(src)
    return src, safe_name, size_bytes, w, h


def finalize_initial_vault_file(
    vault_dir: Path,
    customer_code: str,
    doc_id: int,
    src_path: str | Path,
    base_name: str,
) -> Path:
    doc_dir = allocate_doc_dir(vault_dir, customer_code, doc_id)
    dest = doc_dir / f"v1_{sanitize_filename(base_name)}"
    shutil.copy2(src_path, dest)
    return dest


def inspect_dimensions(path: str | Path) -> Tuple[int, int]:
    if is_image(path):
        try:
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                return im.width, im.height
        except Exception:
            return 0, 0
    return 0, 0


def _find_gs_exe() -> str | None:
    for name in ("gs", "gswin64c", "gswin32c"):
        found = shutil.which(name)
        if found:
            return found
    return None


def render_pdf_pages_to_images(pdf_path: str | Path, dpi: int = 150, max_pages: int = 10) -> list[Image.Image]:
    """Render PDF pages to PIL Images using `pdftoppm` or pure-Python `pypdfium2` fallback."""
    if shutil.which("pdftoppm"):
        with tempfile.TemporaryDirectory(prefix="cdesk_pdf_") as tmp:
            prefix = Path(tmp) / "page"
            cmd = ["pdftoppm", "-png", "-r", str(dpi), "-l", str(max_pages), str(pdf_path), str(prefix)]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"pdftoppm failed: {res.stderr.strip()}")
            files = sorted(Path(tmp).glob("page-*.png"))
            images: list[Image.Image] = []
            for f in files:
                with Image.open(f) as im:
                    images.append(im.convert("RGB"))
            return images

    try:
        import pypdfium2 as pdfium  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("PDF rendering requires 'pdftoppm' (Poppler) or 'pypdfium2'.") from exc

    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        scale = float(dpi) / 72.0
        images = []
        limit = min(len(doc), max(1, int(max_pages)))
        for idx in range(limit):
            page = doc[idx]
            bmp = page.render(scale=scale)
            images.append(bmp.to_pil().convert("RGB"))
        return images
    finally:
        doc.close()


def load_editable_image(path: str | Path, page_index: int = 0, pdf_dpi: int = 220) -> Image.Image:
    """Load an image file (or a specific PDF page) as an RGB/RGBA PIL Image."""
    if is_pdf(path):
        pages = render_pdf_pages_to_images(path, dpi=pdf_dpi, max_pages=page_index + 1)
        if not pages:
            raise RuntimeError("PDF has no renderable pages.")
        idx = min(page_index, len(pages) - 1)
        return pages[idx]
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
        return im.copy()


def _flatten_rgb(im: Image.Image) -> Image.Image:
    if im.mode == "RGBA":
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[3])
        return bg
    if im.mode != "RGB":
        return im.convert("RGB")
    return im


def _encode_image_bytes(im: Image.Image, fmt: str, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    fmt_u = fmt.upper()
    if fmt_u in ("JPEG", "JPG"):
        _flatten_rgb(im).save(buf, format="JPEG", quality=quality, optimize=True)
    elif fmt_u == "WEBP":
        im.save(buf, format="WEBP", quality=quality, method=6)
    elif fmt_u == "PNG":
        im.save(buf, format="PNG", optimize=True, compress_level=9)
    elif fmt_u == "TIFF":
        _flatten_rgb(im).save(buf, format="TIFF", compression="tiff_lzw")
    elif fmt_u == "PDF":
        _flatten_rgb(im).save(buf, format="PDF", resolution=150.0)
    else:
        raise ValueError(f"Unsupported format: {fmt}")
    return buf.getvalue()


def _fit_lossy_to_kb(im: Image.Image, fmt: str, target_bytes: int, min_quality: int = 15) -> Tuple[bytes, Image.Image]:
    """Binary-search quality, then progressively scale dimensions if still above target_bytes."""
    work = im
    for _scale_step in range(12):
        # Check highest quality first
        hi_data = _encode_image_bytes(work, fmt, quality=95)
        if len(hi_data) <= target_bytes:
            return hi_data, work

        lo, hi = min_quality, 94
        best_data: bytes | None = None
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = _encode_image_bytes(work, fmt, quality=mid)
            if len(candidate) <= target_bytes:
                best_data = candidate
                lo = mid + 1
            else:
                hi = mid - 1
        if best_data is not None:
            return best_data, work

        new_w = max(64, int(work.width * 0.84))
        new_h = max(64, int(work.height * 0.84))
        if new_w == work.width and new_h == work.height:
            break
        work = work.resize((new_w, new_h), Image.Resampling.LANCZOS)

    final_data = _encode_image_bytes(work, fmt, quality=min_quality)
    return final_data, work


def _fit_lossless_to_kb(im: Image.Image, fmt: str, target_bytes: int) -> Tuple[bytes, Image.Image]:
    """Fit PNG/TIFF under target_bytes via palette quantization and progressive resolution scaling."""
    work = im
    last_data = b""
    for _ in range(14):
        data = _encode_image_bytes(work, fmt)
        last_data = data
        if len(data) <= target_bytes:
            return data, work
        if fmt.upper() == "PNG":
            rgb_w = _flatten_rgb(work)
            for n_colors in (256, 128, 64, 32):
                try:
                    q_im = rgb_w.quantize(colors=n_colors, method=Image.Quantize.MEDIANCUT)
                    q_buf = io.BytesIO()
                    q_im.save(q_buf, format="PNG", optimize=True, compress_level=9)
                    q_data = q_buf.getvalue()
                    last_data = q_data
                    if len(q_data) <= target_bytes:
                        return q_data, work
                except Exception:
                    pass
        new_w = max(48, int(work.width * 0.84))
        new_h = max(48, int(work.height * 0.84))
        if new_w == work.width and new_h == work.height:
            break
        work = work.resize((new_w, new_h), Image.Resampling.LANCZOS)
    return last_data or _encode_image_bytes(work, fmt), work


def _pages_to_pdf_bytes(pages: list[Image.Image], jpeg_quality: int = 85) -> bytes:
    """Pack pages cleanly as JPEG DCTDecode streams inside a compact PDF."""
    objs: list[bytes] = []
    kids: list[str] = []
    next_id = 3
    dpi = 150.0
    for pg in pages:
        rgb = _flatten_rgb(pg)
        jbuf = io.BytesIO()
        rgb.save(jbuf, format="JPEG", quality=max(5, min(95, int(jpeg_quality))), optimize=True)
        jpg = jbuf.getvalue()
        w_pt = round(rgb.width * 72.0 / dpi, 2)
        h_pt = round(rgb.height * 72.0 / dpi, 2)
        pid, iid, cid = next_id, next_id + 1, next_id + 2
        next_id += 3
        kids.append(f"{pid} 0 R")
        cmd = f"q {w_pt} 0 0 {h_pt} 0 0 cm /Im0 Do Q\n".encode("ascii")
        objs.append(
            f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w_pt} {h_pt}] "
            f"/Resources << /XObject << /Im0 {iid} 0 R >> >> /Contents {cid} 0 R >>\nendobj\n".encode("ascii")
        )
        objs.append(
            f"{iid} 0 obj\n<< /Type /XObject /Subtype /Image /Width {rgb.width} /Height {rgb.height} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpg)} >>\nstream\n".encode("ascii")
            + jpg
            + b"\nendstream\nendobj\n"
        )
        objs.append(
            f"{cid} 0 obj\n<< /Length {len(cmd)} >>\nstream\n".encode("ascii")
            + cmd
            + b"endstream\nendobj\n"
        )
    header = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        f"2 0 obj\n<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>\nendobj\n".encode("ascii"),
    ]
    all_objs = header + objs
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offs = [0]
    for o in all_objs:
        offs.append(len(out))
        out.extend(o)
    xr = len(out)
    out.extend(f"xref\n0 {len(all_objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offs[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(all_objs) + 1} /Root 1 0 R >>\nstartxref\n{xr}\n%%EOF\n".encode("ascii"))
    return bytes(out)


def _fit_pdf_pages_to_kb(pages: list[Image.Image], target_bytes: int) -> Tuple[bytes, int, int]:
    """Fit single or multi-page images into a PDF <= target_bytes."""
    work_pages = [p.copy() for p in pages]
    for _ in range(12):
        hi_data = _pages_to_pdf_bytes(work_pages, jpeg_quality=92)
        if len(hi_data) <= target_bytes:
            return hi_data, work_pages[0].width, work_pages[0].height

        lo, hi = 18, 90
        best_data: bytes | None = None
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = _pages_to_pdf_bytes(work_pages, jpeg_quality=mid)
            if len(cand) <= target_bytes:
                best_data = cand
                lo = mid + 1
            else:
                hi = mid - 1
        if best_data is not None:
            return best_data, work_pages[0].width, work_pages[0].height

        scaled = []
        for p in work_pages:
            nw = max(120, int(p.width * 0.82))
            nh = max(120, int(p.height * 0.82))
            scaled.append(p.resize((nw, nh), Image.Resampling.LANCZOS))
        work_pages = scaled

    final_data = _pages_to_pdf_bytes(work_pages, jpeg_quality=18)
    return final_data, work_pages[0].width, work_pages[0].height


@dataclass
class TransformOptions:
    output_format: str = "JPEG"
    rotate_deg: int = 0  # 0, 90, 180, 270 clockwise
    flip_h: bool = False
    flip_v: bool = False
    crop_norm: Tuple[float, float, float, float] | None = None  # (x1, y1, x2, y2) in 0..1
    target_kb: int = 0  # 0 = no size limit
    quality: int = 90
    max_width: int = 0  # 0 = keep width
    page_index: int = 0  # For PDF -> single-page image/crop


@dataclass
class TransformResult:
    data: bytes
    file_format: str
    width: int
    height: int
    size_bytes: int
    summary: str


def apply_image_edits(
    im: Image.Image,
    rotate_deg: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
    crop_norm: Tuple[float, float, float, float] | None = None,
) -> Image.Image:
    out = im.copy()
    deg = rotate_deg % 360
    if deg == 90:
        out = out.transpose(Image.Transpose.ROTATE_270)
    elif deg == 180:
        out = out.transpose(Image.Transpose.ROTATE_180)
    elif deg == 270:
        out = out.transpose(Image.Transpose.ROTATE_90)
    if flip_h:
        out = out.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if flip_v:
        out = out.transpose(Image.Transpose.FLIP_TOP_BOTTOM)

    if crop_norm is not None:
        x1, y1, x2, y2 = crop_norm
        x1, x2 = sorted((max(0.0, min(1.0, x1)), max(0.0, min(1.0, x2))))
        y1, y2 = sorted((max(0.0, min(1.0, y1)), max(0.0, min(1.0, y2))))
        px1 = int(round(x1 * out.width))
        py1 = int(round(y1 * out.height))
        px2 = int(round(x2 * out.width))
        py2 = int(round(y2 * out.height))
        if px2 - px1 >= 4 and py2 - py1 >= 4:
            out = out.crop((px1, py1, px2, py2))
    return out


def apply_rotation_and_crop(im: Image.Image, rotate_deg: int, crop_norm: Tuple[float, float, float, float] | None) -> Image.Image:
    return apply_image_edits(im, rotate_deg=rotate_deg, crop_norm=crop_norm)


def transform_document(src_path: str | Path, opts: TransformOptions) -> TransformResult:
    """Transform source document (image or PDF) according to opts and return encoded bytes."""
    fmt = opts.output_format.upper()
    if fmt == "JPG":
        fmt = "JPEG"
    if fmt not in SUPPORTED_OUTPUT_FORMATS:
        raise ValueError(f"Unsupported output format: {fmt}")

    # Special fast path: multi-page PDF -> PDF without crop/rotation/flip, try Ghostscript compression first
    if (
        is_pdf(src_path)
        and fmt == "PDF"
        and opts.crop_norm is None
        and (opts.rotate_deg % 360 == 0)
        and not opts.flip_h
        and not opts.flip_v
        and opts.max_width == 0
    ):
        gs_exe = _find_gs_exe()
        if opts.target_kb > 0 and gs_exe:
            target_bytes = opts.target_kb * 1024
            with tempfile.TemporaryDirectory(prefix="cdesk_gs_") as tmp:
                for dpi in (150, 110, 72, 50):
                    out_pdf = Path(tmp) / f"out_{dpi}.pdf"
                    cmd = [
                        gs_exe,
                        "-sDEVICE=pdfwrite",
                        "-dCompatibilityLevel=1.4",
                        "-dNOPAUSE",
                        "-dQUIET",
                        "-dBATCH",
                        "-dDownsampleColorImages=true",
                        f"-dColorImageResolution={dpi}",
                        "-dDownsampleGrayImages=true",
                        f"-dGrayImageResolution={dpi}",
                        f"-sOutputFile={out_pdf}",
                        str(src_path),
                    ]
                    res = subprocess.run(cmd, capture_output=True)
                    if res.returncode == 0 and out_pdf.is_file():
                        data = out_pdf.read_bytes()
                        if len(data) <= target_bytes:
                            return TransformResult(
                                data=data,
                                file_format="PDF",
                                width=0,
                                height=0,
                                size_bytes=len(data),
                                summary=f"PDF compressed via Ghostscript ({dpi} DPI, {round(len(data)/1024,1)} KB)",
                            )
            # Fallback to rasterized page compression to strictly honor target_kb
            pages = render_pdf_pages_to_images(src_path, dpi=150, max_pages=30)
            if pages:
                data, w, h = _fit_pdf_pages_to_kb(pages, opts.target_kb * 1024)
                return TransformResult(
                    data=data,
                    file_format="PDF",
                    width=w,
                    height=h,
                    size_bytes=len(data),
                    summary=f"PDF resized to target <= {opts.target_kb} KB ({round(len(data)/1024,1)} KB)",
                )

    # Standard path: load editable page/image, rotate, flip, crop, optional resize, encode/target-KB
    base_im = load_editable_image(src_path, page_index=opts.page_index, pdf_dpi=220)
    work = apply_image_edits(base_im, opts.rotate_deg, opts.flip_h, opts.flip_v, opts.crop_norm)

    if opts.max_width > 0 and work.width > opts.max_width:
        ratio = opts.max_width / float(work.width)
        work = work.resize((opts.max_width, max(1, int(round(work.height * ratio)))), Image.Resampling.LANCZOS)

    if fmt == "PDF":
        if opts.target_kb > 0:
            data, w, h = _fit_pdf_pages_to_kb([work], opts.target_kb * 1024)
        else:
            data = _pages_to_pdf_bytes([work], jpeg_quality=opts.quality)
            w, h = work.width, work.height
    elif fmt in ("JPEG", "WEBP"):
        if opts.target_kb > 0:
            data, final_im = _fit_lossy_to_kb(work, fmt, opts.target_kb * 1024)
            w, h = final_im.width, final_im.height
        else:
            data = _encode_image_bytes(work, fmt, quality=opts.quality)
            w, h = work.width, work.height
    else:  # PNG / TIFF
        if opts.target_kb > 0:
            data, final_im = _fit_lossless_to_kb(work, fmt, opts.target_kb * 1024)
            w, h = final_im.width, final_im.height
        else:
            data = _encode_image_bytes(work, fmt)
            w, h = work.width, work.height

    parts = []
    if opts.rotate_deg % 360:
        parts.append(f"Rotated {opts.rotate_deg % 360}°")
    if opts.flip_h:
        parts.append("Flipped H")
    if opts.flip_v:
        parts.append("Flipped V")
    if opts.crop_norm is not None:
        parts.append("Cropped")
    parts.append(f"{fmt}")
    if opts.target_kb > 0:
        parts.append(f"Target <={opts.target_kb} KB")
    parts.append(f"Actual {round(len(data)/1024.0, 1)} KB")
    return TransformResult(
        data=data,
        file_format=fmt,
        width=w,
        height=h,
        size_bytes=len(data),
        summary=" • ".join(parts),
    )


def encode_composed_image(
    work: Image.Image,
    output_format: str,
    target_kb: int = 0,
    quality: int = 90,
    action_label: str = "",
) -> TransformResult:
    """Encode an already-composed PIL Image to the desired format and optional target_kb."""
    fmt = output_format.upper()
    if fmt == "JPG":
        fmt = "JPEG"
    if fmt not in SUPPORTED_OUTPUT_FORMATS:
        raise ValueError(f"Unsupported output format: {fmt}")

    if fmt == "PDF":
        if target_kb > 0:
            data, w, h = _fit_pdf_pages_to_kb([work], target_kb * 1024)
        else:
            data = _pages_to_pdf_bytes([work], jpeg_quality=quality)
            w, h = work.width, work.height
    elif fmt in ("JPEG", "WEBP"):
        if target_kb > 0:
            data, final_im = _fit_lossy_to_kb(work, fmt, target_kb * 1024)
            w, h = final_im.width, final_im.height
        else:
            data = _encode_image_bytes(work, fmt, quality=quality)
            w, h = work.width, work.height
    else:  # PNG / TIFF
        if target_kb > 0:
            data, final_im = _fit_lossless_to_kb(work, fmt, target_kb * 1024)
            w, h = final_im.width, final_im.height
        else:
            data = _encode_image_bytes(work, fmt)
            w, h = work.width, work.height

    parts = [action_label] if action_label else []
    parts.append(fmt)
    if target_kb > 0:
        parts.append(f"Target <={target_kb} KB")
    parts.append(f"Actual {round(len(data)/1024.0, 1)} KB")
    return TransformResult(
        data=data,
        file_format=fmt,
        width=w,
        height=h,
        size_bytes=len(data),
        summary=" • ".join(parts),
    )


def compose_stick_image(
    front_im: Image.Image,
    back_im: Image.Image,
    layout: str = "a4_vertical",
    padding_px: int = 44,
    gap_px: int = 36,
) -> Image.Image:
    """Stick two document images (e.g., Aadhaar Front + Back) onto one clean white canvas."""
    f = _flatten_rgb(front_im)
    b = _flatten_rgb(back_im)

    if layout == "a4_vertical":
        # A4 portrait at ~150 DPI (1240 x 1754)
        cw, ch = 1240, 1754
        canvas = Image.new("RGB", (cw, ch), (255, 255, 255))
        slot_w = cw - 2 * padding_px
        slot_h = (ch - 2 * padding_px - gap_px) // 2
        for idx, card in enumerate((f, b)):
            fit = ImageOps.contain(card, (slot_w, slot_h), method=Image.Resampling.LANCZOS)
            ox = (cw - fit.width) // 2
            oy = padding_px + idx * (slot_h + gap_px) + (slot_h - fit.height) // 2
            canvas.paste(fit, (ox, oy))
        return canvas

    if layout == "a4_horizontal":
        # A4 landscape at ~150 DPI (1754 x 1240): Side 1 Left, Side 2 Right
        cw, ch = 1754, 1240
        canvas = Image.new("RGB", (cw, ch), (255, 255, 255))
        slot_w = (cw - 2 * padding_px - gap_px) // 2
        slot_h = ch - 2 * padding_px
        for idx, card in enumerate((f, b)):
            fit = ImageOps.contain(card, (slot_w, slot_h), method=Image.Resampling.LANCZOS)
            ox = padding_px + idx * (slot_w + gap_px) + (slot_w - fit.width) // 2
            oy = (ch - fit.height) // 2
            canvas.paste(fit, (ox, oy))
        return canvas

    if layout == "horizontal":
        target_h = max(f.height, b.height)
        f_scaled = ImageOps.contain(f, (max(f.width, int(f.width * (target_h / max(1, f.height)))), target_h), Image.Resampling.LANCZOS)
        b_scaled = ImageOps.contain(b, (max(b.width, int(b.width * (target_h / max(1, b.height)))), target_h), Image.Resampling.LANCZOS)
        cw = padding_px * 2 + f_scaled.width + gap_px + b_scaled.width
        ch = padding_px * 2 + max(f_scaled.height, b_scaled.height)
        canvas = Image.new("RGB", (cw, ch), (255, 255, 255))
        canvas.paste(f_scaled, (padding_px, (ch - f_scaled.height) // 2))
        canvas.paste(b_scaled, (padding_px + f_scaled.width + gap_px, (ch - b_scaled.height) // 2))
        return canvas

    # Default: "vertical" (Front Top + Back Bottom, matched to widest width)
    target_w = max(f.width, b.width)
    f_scaled = f.resize((target_w, max(1, int(round(f.height * (target_w / max(1, f.width)))))), Image.Resampling.LANCZOS)
    b_scaled = b.resize((target_w, max(1, int(round(b.height * (target_w / max(1, b.width)))))), Image.Resampling.LANCZOS)
    cw = padding_px * 2 + target_w
    ch = padding_px * 2 + f_scaled.height + gap_px + b_scaled.height
    canvas = Image.new("RGB", (cw, ch), (255, 255, 255))
    canvas.paste(f_scaled, (padding_px, padding_px))
    canvas.paste(b_scaled, (padding_px, padding_px + f_scaled.height + gap_px))
    return canvas


def compose_smart_id_card_stick(
    front_im: Image.Image,
    back_im: Image.Image,
    layout: str = "id_a4_vertical",
    add_border: bool = True,
) -> Image.Image:
    """Arrange Front + Back at exact ISO ID-1 physical size (85.6x54mm = 1011x638px @ 300 DPI)."""
    card_w, card_h = 1011, 638  # 85.6 x 54 mm at 300 DPI
    f = _flatten_rgb(front_im).resize((card_w, card_h), Image.Resampling.LANCZOS)
    b = _flatten_rgb(back_im).resize((card_w, card_h), Image.Resampling.LANCZOS)

    if layout == "id_4x6_vertical":
        cw, ch = 1200, 1800  # 4x6 in @ 300 DPI
        gap = 72
    elif layout == "id_a4_horizontal":
        cw, ch = 3508, 2480  # A4 landscape @ 300 DPI
        gap = 120
    else:
        cw, ch = 2480, 3508  # A4 portrait @ 300 DPI
        gap = 110

    canvas = Image.new("RGB", (cw, ch), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    if layout == "id_a4_horizontal":
        start_x = (cw - (2 * card_w + gap)) // 2
        oy = (ch - card_h) // 2
        positions = [(start_x, oy), (start_x + card_w + gap, oy)]
    else:
        ox = (cw - card_w) // 2
        start_y = max(140, (ch - (2 * card_h + gap)) // 3)
        positions = [(ox, start_y), (ox, start_y + card_h + gap)]

    for card, (px, py) in zip((f, b), positions):
        canvas.paste(card, (px, py))
        if add_border:
            draw.rectangle([px - 2, py - 2, px + card_w + 1, py + card_h + 1], outline=(55, 65, 81), width=3)
    return canvas


def stick_two_documents(
    front_im: Image.Image,
    back_path: str | Path,
    back_rotate_deg: int = 0,
    back_flip_h: bool = False,
    back_flip_v: bool = False,
    back_crop_norm: Tuple[float, float, float, float] | None = None,
    layout: str = "a4_vertical",
    output_format: str = "PDF",
    target_kb: int = 0,
    quality: int = 90,
) -> Tuple[Image.Image, TransformResult]:
    """Load back document, apply optional rotate/flip/crop, stick with front_im, and encode."""
    back_raw = load_editable_image(back_path, page_index=0, pdf_dpi=220)
    back_ed = apply_image_edits(back_raw, back_rotate_deg, back_flip_h, back_flip_v, back_crop_norm)
    composed = compose_stick_image(front_im, back_ed, layout=layout)
    res = encode_composed_image(
        composed,
        output_format=output_format,
        target_kb=target_kb,
        quality=quality,
        action_label=f"Stuck ({layout})",
    )
    return composed, res


def save_new_version_file(
    vault_dir: Path,
    customer_code: str,
    doc_id: int,
    version_num: int,
    base_title: str,
    result: TransformResult,
) -> Path:
    doc_dir = allocate_doc_dir(vault_dir, customer_code, doc_id)
    ext = FORMAT_EXTENSIONS.get(result.file_format.upper(), ".bin")
    fname = f"v{version_num}_{sanitize_filename(base_title)}{ext}"
    dest = doc_dir / fname
    dest.write_bytes(result.data)
    return dest
