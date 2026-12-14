"""Headless PDF Toolkit engine built on Pillow, doc_engine, Poppler, and Ghostscript.

Provides:
- Page footer numbering (`add_page_footer_number`)
- Multi-file PDF + image merger with per-item rotations, margins, page numbers,
  and strict target-KB compression (`build_merged_pdf`)
- PDF page inspection (`get_pdf_page_count`)
- Page-range PDF splitting (`split_pdf_pages`)
- PDF page-to-image extraction (`extract_pdf_pages_as_images`)
- PDF password decryption and encryption (`unlock_pdf`, `lock_pdf`)
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

try:
    from doc_engine import (
        FORMAT_EXTENSIONS,
        TransformResult,
        _fit_pdf_pages_to_kb,
        _flatten_rgb,
        _pages_to_pdf_bytes,
        apply_image_edits,
        is_pdf,
        load_editable_image,
        render_pdf_pages_to_images,
    )
except ImportError:
    from app.doc_engine import (  # type: ignore[no-redef]
        FORMAT_EXTENSIONS,
        TransformResult,
        _fit_pdf_pages_to_kb,
        _flatten_rgb,
        _pages_to_pdf_bytes,
        apply_image_edits,
        is_pdf,
        load_editable_image,
        render_pdf_pages_to_images,
    )

_FONT_CANDIDATES = (
    "/usr/share/fonts/google-noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/google-noto/NotoSans-SemiCondensed.ttf",
    "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
)

_SUPPORTED_IMAGE_FORMATS = {"JPEG", "JPG", "PNG", "WEBP", "TIFF"}


def _find_gs_exe() -> str | None:
    for name in ("gs", "gswin64c", "gswin32c"):
        exe = shutil.which(name)
        if exe:
            return exe
    return None


def _load_footer_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    sz = max(10, int(size))
    for path in _FONT_CANDIDATES:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, sz)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=sz)
    except TypeError:
        return ImageFont.load_default()


def _require_tool(tool_name: str) -> str:
    exe = shutil.which(tool_name)
    if not exe:
        raise RuntimeError(f"Required system tool '{tool_name}' was not found on PATH.")
    return exe


def add_page_footer_number(
    im: Image.Image,
    page_num: int,
    total_pages: int,
    margin_px: int = 36,
) -> Image.Image:
    """Draw a centered `'Page X of Y'` footer cleanly along the bottom margin."""
    out = _flatten_rgb(im)
    w, h = out.size
    band_h = max(24, int(margin_px))
    font_size = max(13, min(28, int(round(w * 0.018))))
    font = _load_footer_font(font_size)

    label = f"Page {int(page_num)} of {int(total_pages)}"
    draw = ImageDraw.Draw(out)
    bbox = draw.textbbox((0, 0), label, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]

    tx = max(8, (w - tw) // 2)
    ty = max(4, h - band_h + max(2, (band_h - th) // 2) - bbox[1])

    pad_x, pad_y = 10, 4
    draw.rectangle(
        [tx - pad_x, ty + bbox[1] - pad_y, tx + tw + pad_x, ty + bbox[3] + pad_y],
        fill=(255, 255, 255),
    )
    draw.text((tx, ty), label, fill=(71, 85, 105), font=font)
    return out


def get_pdf_page_count(pdf_path: str) -> int:
    """Return total number of pages in a PDF using `pdfinfo` (or `pdftoppm` fallback)."""
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF file not found: {src}")

    if shutil.which("pdfinfo"):
        res = subprocess.run(["pdfinfo", str(src)], capture_output=True, text=True)
        if res.returncode == 0:
            match = re.search(r"^Pages:\s+(\d+)", res.stdout, flags=re.MULTILINE)
            if match:
                return int(match.group(1))
        err = (res.stderr or res.stdout).strip()
        if "Incorrect password" in err:
            raise ValueError("PDF is password-protected.")

    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
        reader = PdfReader(str(src))
        if reader.is_encrypted:
            raise ValueError("PDF is password-protected.")
        return len(reader.pages)
    except ImportError:
        pass

    pages = render_pdf_pages_to_images(src, dpi=72, max_pages=500)
    if not pages:
        raise RuntimeError(f"Unable to inspect PDF pages: {src}")
    return len(pages)


def build_merged_pdf(
    file_paths: list[str],
    rotations: list[int] | None = None,
    target_kb: int = 0,
    quality: int = 88,
    add_page_numbers: bool = False,
    margin_px: int = 24,
) -> TransformResult:
    """Merge PDFs and images in exact user order into a single compressed PDF."""
    if not file_paths:
        raise ValueError("build_merged_pdf requires at least one file path.")

    collected: list[Image.Image] = []
    for idx, fpath in enumerate(file_paths):
        src = Path(fpath)
        if not src.is_file():
            raise FileNotFoundError(f"Input file not found: {src}")
        rot = rotations[idx] if (rotations is not None and idx < len(rotations)) else 0

        if is_pdf(src):
            page_count = max(1, get_pdf_page_count(str(src)))
            pdf_pages = render_pdf_pages_to_images(src, dpi=180, max_pages=page_count)
            for pg in pdf_pages:
                collected.append(apply_image_edits(pg, rotate_deg=rot))
        else:
            im = load_editable_image(src)
            collected.append(apply_image_edits(im, rotate_deg=rot))

    if not collected:
        raise RuntimeError("No renderable pages were found across the supplied files.")

    margin = max(0, int(margin_px))
    total = len(collected)
    processed: list[Image.Image] = []
    for idx, pg in enumerate(collected, start=1):
        work = _flatten_rgb(pg)
        if margin > 0:
            work = ImageOps.expand(work, border=margin, fill=(255, 255, 255))
        if add_page_numbers:
            work = add_page_footer_number(work, idx, total, margin_px=max(margin, 36))
        processed.append(work)

    if target_kb > 0:
        data, w, h = _fit_pdf_pages_to_kb(processed, int(target_kb) * 1024)
    else:
        data = _pages_to_pdf_bytes(processed, jpeg_quality=max(20, min(95, int(quality))))
        w, h = processed[0].width, processed[0].height

    parts = [f"Merged {total} page{'s' if total != 1 else ''}"]
    if add_page_numbers:
        parts.append("Page numbers")
    if target_kb > 0:
        parts.append(f"Target <={target_kb} KB")
    parts.append(f"Actual {round(len(data) / 1024.0, 1)} KB")

    return TransformResult(
        data=data,
        file_format="PDF",
        width=w,
        height=h,
        size_bytes=len(data),
        summary=" • ".join(parts),
    )


def split_pdf_pages(
    pdf_path: str,
    start_page: int,
    end_page: int,
    out_path: str,
) -> str:
    """Extract an inclusive 1-based page range `[start_page, end_page]` via Ghostscript or `pypdf`."""
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF file not found: {src}")

    start_i = int(start_page)
    end_i = int(end_page)
    if start_i < 1 or end_i < start_i:
        raise ValueError(f"Invalid page range: start_page={start_page}, end_page={end_page}.")

    total = get_pdf_page_count(str(src))
    if end_i > total:
        raise ValueError(f"Requested end_page={end_i} exceeds PDF page count ({total}).")

    dst = Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    gs_exe = _find_gs_exe()
    if gs_exe:
        cmd = [
            gs_exe,
            "-q",
            "-dNOPAUSE",
            "-dBATCH",
            "-sDEVICE=pdfwrite",
            f"-dFirstPage={start_i}",
            f"-dLastPage={end_i}",
            f"-sOutputFile={dst}",
            str(src),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
            raise RuntimeError(f"Ghostscript split failed: {(res.stderr or res.stdout).strip()}")
        return str(dst)

    try:
        from pypdf import PdfReader, PdfWriter  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("PDF split requires Ghostscript ('gs'/'gswin64c') or 'pypdf'.") from exc

    reader = PdfReader(str(src))
    writer = PdfWriter()
    for p_idx in range(start_i - 1, end_i):
        writer.add_page(reader.pages[p_idx])
    with open(dst, "wb") as f:
        writer.write(f)
    return str(dst)


def _save_pil_image_to_path(im: Image.Image, out_file: Path, fmt_u: str) -> None:
    rgb = _flatten_rgb(im)
    if fmt_u == "JPEG":
        rgb.save(out_file, format="JPEG", quality=92, optimize=True)
    elif fmt_u == "WEBP":
        rgb.save(out_file, format="WEBP", quality=92, method=6)
    elif fmt_u == "PNG":
        rgb.save(out_file, format="PNG", optimize=True, compress_level=9)
    elif fmt_u == "TIFF":
        rgb.save(out_file, format="TIFF", compression="tiff_lzw")


def extract_pdf_pages_as_images(
    pdf_path: str,
    page_indices_1based: list[int],
    out_dir: str,
    fmt: str = "JPEG",
) -> list[str]:
    """Render selected 1-based PDF pages via `pdftoppm` or `pypdfium2` and save as images in `out_dir`."""
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF file not found: {src}")
    if not page_indices_1based:
        raise ValueError("page_indices_1based must contain at least one 1-based page number.")

    fmt_u = (fmt or "JPEG").strip().upper()
    if fmt_u == "JPG":
        fmt_u = "JPEG"
    if fmt_u not in _SUPPORTED_IMAGE_FORMATS:
        raise ValueError(f"Unsupported image format '{fmt}'. Choose from {sorted(_SUPPORTED_IMAGE_FORMATS)}.")

    total = get_pdf_page_count(str(src))
    for p in page_indices_1based:
        if int(p) < 1 or int(p) > total:
            raise ValueError(f"Page index {p} is out of range (1..{total}).")

    dest_dir = Path(out_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    ext = FORMAT_EXTENSIONS.get(fmt_u, ".jpg")
    out_paths: list[str] = []

    if shutil.which("pdftoppm"):
        with tempfile.TemporaryDirectory(prefix="cdesk_extract_") as tmp:
            tmp_dir = Path(tmp)
            for p in page_indices_1based:
                p_int = int(p)
                prefix = tmp_dir / f"p_{p_int}"
                cmd = [
                    "pdftoppm",
                    "-png",
                    "-r",
                    "200",
                    "-f",
                    str(p_int),
                    "-l",
                    str(p_int),
                    str(src),
                    str(prefix),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True)
                if res.returncode != 0:
                    raise RuntimeError(f"pdftoppm failed for page {p_int}: {res.stderr.strip()}")
                rendered = sorted(tmp_dir.glob(f"p_{p_int}-*.png"))
                if not rendered:
                    raise RuntimeError(f"pdftoppm produced no image for page {p_int}.")

                out_file = dest_dir / f"page_{p_int:03d}{ext}"
                with Image.open(rendered[0]) as im:
                    _save_pil_image_to_path(im, out_file, fmt_u)
                out_paths.append(str(out_file))
        return out_paths

    max_p = max(int(p) for p in page_indices_1based)
    all_pages = render_pdf_pages_to_images(src, dpi=200, max_pages=max_p)
    for p in page_indices_1based:
        p_int = int(p)
        out_file = dest_dir / f"page_{p_int:03d}{ext}"
        _save_pil_image_to_path(all_pages[p_int - 1], out_file, fmt_u)
        out_paths.append(str(out_file))
    return out_paths


def unlock_pdf(pdf_path: str, password: str, out_path: str) -> str:
    """Decrypt a password-protected PDF using Ghostscript or pure-Python `pypdf`."""
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF file not found: {src}")

    dst = Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    gs_exe = _find_gs_exe()
    if gs_exe:
        cmd = [
            gs_exe,
            "-q",
            "-dNOPAUSE",
            "-dBATCH",
            "-sDEVICE=pdfwrite",
            f"-sPDFPassword={password}",
            f"-sOutputFile={dst}",
            str(src),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        combined = f"{res.stdout}\n{res.stderr}"
        lower = combined.lower()
        if (
            "password did not work" in lower
            or "cannot decrypt" in lower
            or "incorrect password" in lower
            or "couldn't initialise file" in lower
        ):
            if dst.exists():
                dst.unlink(missing_ok=True)
            raise ValueError("Incorrect PDF password: unable to decrypt PDF.")

        if res.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
            if dst.exists():
                dst.unlink(missing_ok=True)
            raise RuntimeError(f"Ghostscript unlock failed: {combined.strip()}")
        return str(dst)

    try:
        from pypdf import PdfReader, PdfWriter  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("PDF unlock requires Ghostscript ('gs'/'gswin64c') or 'pypdf'.") from exc

    reader = PdfReader(str(src))
    if reader.is_encrypted:
        if not reader.decrypt(password):
            raise ValueError("Incorrect PDF password: unable to decrypt PDF.")
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    with open(dst, "wb") as f:
        writer.write(f)
    return str(dst)


def lock_pdf(
    pdf_path: str,
    user_password: str,
    owner_password: str,
    out_path: str,
) -> str:
    """Encrypt a PDF with user/owner passwords using Ghostscript or pure-Python `pypdf`."""
    src = Path(pdf_path)
    if not src.is_file():
        raise FileNotFoundError(f"PDF file not found: {src}")
    if not user_password and not owner_password:
        raise ValueError("At least one of user_password or owner_password must be provided.")

    eff_user = user_password or ""
    eff_owner = owner_password or user_password

    dst = Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    gs_exe = _find_gs_exe()
    if gs_exe:
        cmd = [
            gs_exe,
            "-q",
            "-dNOPAUSE",
            "-dBATCH",
            "-sDEVICE=pdfwrite",
            f"-sUserPassword={eff_user}",
            f"-sOwnerPassword={eff_owner}",
            f"-sOutputFile={dst}",
            str(src),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
            raise RuntimeError(f"Ghostscript lock failed: {(res.stderr or res.stdout).strip()}")
        return str(dst)

    try:
        from pypdf import PdfReader, PdfWriter  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("PDF lock requires Ghostscript ('gs'/'gswin64c') or 'pypdf'.") from exc

    reader = PdfReader(str(src))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(user_password=eff_user, owner_password=eff_owner)
    with open(dst, "wb") as f:
        writer.write(f)
    return str(dst)
