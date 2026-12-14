"""Headless Image Lab engine using Pillow and NumPy (no OpenCV).

Provides:
- 4-point perspective warp (`compute_perspective_coeffs`, `warp_perspective`)
- Document scanner enhancement & shadow removal (`enhance_document_image`)
- Diagonal tiled watermark & image stamp overlay (`apply_watermark_and_stamp`)
- 300 DPI passport photo sheet composer (`compose_passport_sheet`)
- 150 DPI A4 2-in-1 / 4-in-1 paper-saver composer (`compose_paper_saver_sheet`)
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

PASSPORT_SHEET_SIZES: dict[str, tuple[int, int]] = {
    "4x6": (1800, 1200),   # 6x4 in landscape @ 300 DPI
    "a4": (2480, 3508),    # A4 portrait @ 300 DPI
}

PASSPORT_PHOTO_PRESETS: dict[str, tuple[int, int]] = {
    "35x45mm": (413, 531),  # 35x45 mm @ 300 DPI
    "2x2in": (600, 600),    # 2x2 in @ 300 DPI
}

A4_150_PORTRAIT = (1240, 1754)
A4_150_LANDSCAPE = (1754, 1240)

_FONT_CANDIDATES = (
    "/usr/share/fonts/google-noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/google-noto/NotoSans-SemiCondensedBold.ttf",
    "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
)


def _load_font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Load a crisp TrueType font at `size`, falling back to Pillow's default."""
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


def _split_alpha(im: Image.Image) -> tuple[Image.Image, Image.Image | None]:
    """Return an RGB copy and an optional alpha channel."""
    if im.mode == "RGBA":
        return im.convert("RGB"), im.split()[3]
    if im.mode != "RGB":
        return im.convert("RGB"), None
    return im.copy(), None


def _reattach_alpha(rgb: Image.Image, alpha: Image.Image | None) -> Image.Image:
    if alpha is None:
        return rgb
    out = rgb.convert("RGBA")
    out.putalpha(alpha)
    return out


def _flatten_rgb(im: Image.Image) -> Image.Image:
    if im.mode == "RGBA":
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[3])
        return bg
    if im.mode != "RGB":
        return im.convert("RGB")
    return im.copy()


def compute_perspective_coeffs(
    src_pts: Sequence[tuple[float, float]],
    dst_pts: Sequence[tuple[float, float]],
) -> list[float]:
    """Solve the 8-parameter planar homography mapping `src_pts` -> `dst_pts`.

    For Pillow's `Image.Transform.PERSPECTIVE`, which maps output pixels `(x, y)`
    back to input pixels `(X, Y)`, pass `(dst_corners, src_corners)`.
    """
    if len(src_pts) != 4 or len(dst_pts) != 4:
        raise ValueError("compute_perspective_coeffs requires exactly 4 source and 4 destination points.")

    matrix_rows: list[list[float]] = []
    rhs: list[float] = []
    for (sx, sy), (dx, dy) in zip(src_pts, dst_pts):
        sx_f, sy_f = float(sx), float(sy)
        dx_f, dy_f = float(dx), float(dy)
        matrix_rows.append([sx_f, sy_f, 1.0, 0.0, 0.0, 0.0, -dx_f * sx_f, -dx_f * sy_f])
        matrix_rows.append([0.0, 0.0, 0.0, sx_f, sy_f, 1.0, -dy_f * sx_f, -dy_f * sy_f])
        rhs.extend([dx_f, dy_f])

    mat = np.asarray(matrix_rows, dtype=np.float64)
    vec = np.asarray(rhs, dtype=np.float64)
    try:
        coeffs = np.linalg.solve(mat, vec)
    except np.linalg.LinAlgError as exc:
        raise ValueError("Degenerate perspective corners: cannot compute homography.") from exc
    return [float(v) for v in coeffs.tolist()]


def warp_perspective(
    im: Image.Image,
    corners_norm: list[tuple[float, float]],
) -> Image.Image:
    """Rectify a quadrilateral region specified by 4 normalized TL, TR, BR, BL corners."""
    if len(corners_norm) != 4:
        raise ValueError("corners_norm must contain exactly 4 (x, y) points in TL, TR, BR, BL order.")

    w, h = im.size
    src_px = [
        (max(0.0, min(1.0, float(x))) * w, max(0.0, min(1.0, float(y))) * h)
        for x, y in corners_norm
    ]
    tl, tr, br, bl = src_px

    top_w = math.hypot(tr[0] - tl[0], tr[1] - tl[1])
    bot_w = math.hypot(br[0] - bl[0], br[1] - bl[1])
    left_h = math.hypot(bl[0] - tl[0], bl[1] - tl[1])
    right_h = math.hypot(br[0] - tr[0], br[1] - tr[1])

    target_w = max(16, int(round(max(top_w, bot_w))))
    target_h = max(16, int(round(max(left_h, right_h))))

    dst_px = [
        (0.0, 0.0),
        (float(target_w), 0.0),
        (float(target_w), float(target_h)),
        (0.0, float(target_h)),
    ]
    coeffs = compute_perspective_coeffs(dst_px, src_px)
    work = im if im.mode in ("RGB", "RGBA") else im.convert("RGB")
    return work.transform(
        (target_w, target_h),
        Image.Transform.PERSPECTIVE,
        coeffs,
        resample=Image.Resampling.BICUBIC,
    )


def _remove_shadow_luminance(rgb_im: Image.Image) -> Image.Image:
    """Normalize uneven document lighting via downsampled BoxBlur luminance division."""
    w, h = rgb_im.size
    ds_w = max(16, w // 4)
    ds_h = max(16, h // 4)
    blur_radius = max(6, min(ds_w, ds_h) // 12)

    lum_ds = rgb_im.convert("L").resize((ds_w, ds_h), Image.Resampling.BILINEAR)
    bg_ds = lum_ds.filter(ImageFilter.BoxBlur(radius=blur_radius))
    bg_full = bg_ds.resize((w, h), Image.Resampling.BILINEAR)

    rgb_arr = np.asarray(rgb_im, dtype=np.float32)
    bg_arr = np.asarray(bg_full, dtype=np.float32)
    scale = 250.0 / np.maximum(bg_arr, 16.0)
    normalized = np.clip(rgb_arr * scale[..., None], 0.0, 255.0).astype(np.uint8)
    return Image.fromarray(normalized, mode="RGB")


def _adaptive_bw_scan(rgb_im: Image.Image) -> Image.Image:
    """Produce a crisp black-and-white scan using local BoxBlur thresholding."""
    w, h = rgb_im.size
    gray = rgb_im.convert("L")
    ds_w = max(16, w // 4)
    ds_h = max(16, h // 4)
    blur_radius = max(4, min(ds_w, ds_h) // 18)

    local_mean_ds = gray.resize((ds_w, ds_h), Image.Resampling.BILINEAR).filter(
        ImageFilter.BoxBlur(radius=blur_radius)
    )
    local_mean = np.asarray(
        local_mean_ds.resize((w, h), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )
    gray_arr = np.asarray(gray, dtype=np.float32)
    # Dark ink pixels fall noticeably below local paper mean (or absolute dark floor)
    ink_mask = (gray_arr < (local_mean - 14.0)) | (gray_arr < 48.0)
    bw = np.where(ink_mask, np.uint8(0), np.uint8(255))
    return Image.fromarray(bw, mode="L").convert("RGB")


def enhance_document_image(
    im: Image.Image,
    mode: str = "original",
    brightness: float = 1.0,
    contrast: float = 1.0,
    sharpness: float = 1.0,
    remove_shadow: bool = False,
) -> Image.Image:
    """Enhance a document image with scan modes, shadow removal, and tone sliders.

    Supported modes: `"original"`, `"magic_color"`, `"bw_scan"`, `"gray_doc"`.
    """
    mode_key = (mode or "original").strip().lower()
    valid_modes = {"original", "magic_color", "bw_scan", "gray_doc"}
    if mode_key not in valid_modes:
        raise ValueError(f"Unsupported enhancement mode '{mode}'. Choose from {sorted(valid_modes)}.")

    work, alpha = _split_alpha(im)

    if remove_shadow:
        work = _remove_shadow_luminance(work)

    if mode_key == "magic_color":
        work = ImageOps.autocontrast(work, cutoff=1)
        work = ImageEnhance.Contrast(work).enhance(1.25)
        work = ImageEnhance.Color(work).enhance(1.18)
        work = ImageEnhance.Sharpness(work).enhance(1.25)
    elif mode_key == "gray_doc":
        gray = ImageOps.autocontrast(work.convert("L"), cutoff=2)
        work = ImageEnhance.Contrast(gray.convert("RGB")).enhance(1.2)
    elif mode_key == "bw_scan":
        work = _adaptive_bw_scan(work)

    b_val = max(0.05, float(brightness))
    c_val = max(0.05, float(contrast))
    s_val = max(0.0, float(sharpness))

    if abs(b_val - 1.0) > 1e-3:
        work = ImageEnhance.Brightness(work).enhance(b_val)
    if abs(c_val - 1.0) > 1e-3:
        work = ImageEnhance.Contrast(work).enhance(c_val)
    if abs(s_val - 1.0) > 1e-3:
        work = ImageEnhance.Sharpness(work).enhance(s_val)

    return _reattach_alpha(work, alpha)


def apply_watermark_and_stamp(
    im: Image.Image,
    watermark_text: str = "",
    wm_opacity: int = 80,
    wm_angle: int = 32,
    wm_color: tuple[int, int, int] = (30, 64, 175),
    stamp_path: str = "",
    stamp_pos_norm: tuple[float, float] = (0.78, 0.82),
    stamp_scale: float = 0.22,
    stamp_opacity: int = 230,
) -> Image.Image:
    """Composite an optional tiled diagonal watermark and/or image stamp onto `im`."""
    orig_is_rgba = im.mode == "RGBA"
    base = im.convert("RGBA")
    w, h = base.size

    text = (watermark_text or "").strip()
    if text:
        alpha_val = max(0, min(255, int(wm_opacity)))
        r, g, b = (max(0, min(255, int(c))) for c in wm_color)
        diag = int(math.ceil(math.hypot(w, h) * 1.4))
        wm_canvas = Image.new("RGBA", (diag, diag), (0, 0, 0, 0))
        draw = ImageDraw.Draw(wm_canvas)

        font_size = max(18, int(round(min(w, h) * 0.045)))
        font = _load_font(font_size)
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = max(24, bbox[2] - bbox[0])
        th = max(16, bbox[3] - bbox[1])
        step_x = tw + max(64, int(font_size * 2.2))
        step_y = th + max(56, int(font_size * 2.0))

        row_idx = 0
        for y in range(0, diag, step_y):
            offset_x = (step_x // 2) if (row_idx % 2) else 0
            for x in range(-offset_x, diag, step_x):
                draw.text((x, y), text, fill=(r, g, b, alpha_val), font=font)
            row_idx += 1

        rotated = wm_canvas.rotate(float(wm_angle), resample=Image.Resampling.BICUBIC)
        cx = (rotated.width - w) // 2
        cy = (rotated.height - h) // 2
        overlay = rotated.crop((cx, cy, cx + w, cy + h))
        base = Image.alpha_composite(base, overlay)

    if stamp_path and Path(stamp_path).is_file():
        with Image.open(stamp_path) as raw_stamp:
            stamp = ImageOps.exif_transpose(raw_stamp).convert("RGBA")
        scale_clamped = max(0.03, min(0.95, float(stamp_scale)))
        target_w = max(16, int(round(w * scale_clamped)))
        target_h = max(16, int(round(stamp.height * (target_w / max(1, stamp.width)))))
        stamp = stamp.resize((target_w, target_h), Image.Resampling.LANCZOS)

        opacity_factor = max(0, min(255, int(stamp_opacity))) / 255.0
        if opacity_factor < 1.0:
            s_alpha = stamp.split()[3].point(lambda p: int(round(p * opacity_factor)))
            stamp.putalpha(s_alpha)

        px = int(round(max(0.0, min(1.0, float(stamp_pos_norm[0]))) * w - target_w / 2.0))
        py = int(round(max(0.0, min(1.0, float(stamp_pos_norm[1]))) * h - target_h / 2.0))

        stamp_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        stamp_layer.paste(stamp, (px, py), stamp)
        base = Image.alpha_composite(base, stamp_layer)

    return base if orig_is_rgba else base.convert("RGB")


def _pick_grid_layout(
    sheet_w: int,
    sheet_h: int,
    photo_w: int,
    photo_h: int,
    copies: int,
) -> tuple[int, int, int]:
    """Choose `(cols, rows, gap)` that fits `copies` cleanly on the sheet."""
    max_cols = max(1, sheet_w // photo_w)
    max_rows = max(1, sheet_h // photo_h)

    best_cols = min(max_cols, copies)
    best_rows = min(max_rows, math.ceil(copies / best_cols))
    # Prefer balanced layout that fits within max_cols x max_rows
    if best_rows > max_rows:
        best_rows = max_rows
        best_cols = max_cols

    for gap in (28, 20, 12, 6, 0):
        c_fit = max(1, (sheet_w + gap) // (photo_w + gap))
        r_fit = max(1, (sheet_h + gap) // (photo_h + gap))
        if c_fit * r_fit >= min(copies, max_cols * max_rows):
            cols = min(c_fit, max(1, math.ceil(min(copies, c_fit * r_fit) / r_fit)))
            # Keep single-row compact when copies <= c_fit
            if copies <= c_fit:
                cols = copies
                rows = 1
            else:
                cols = c_fit
                rows = min(r_fit, math.ceil(copies / cols))
            if cols * photo_w + (cols - 1) * gap <= sheet_w and rows * photo_h + (rows - 1) * gap <= sheet_h:
                return cols, rows, gap

    return best_cols, best_rows, 0


def compose_passport_sheet(
    im: Image.Image,
    sheet_size: str = "4x6",
    photo_preset: str = "35x45mm",
    copies: int = 6,
    cut_guides: bool = True,
) -> Image.Image:
    """Arrange passport photo copies at 300 DPI onto a 4x6 or A4 print sheet."""
    s_key = (sheet_size or "4x6").strip().lower()
    if s_key not in PASSPORT_SHEET_SIZES:
        raise ValueError(f"Unsupported sheet_size '{sheet_size}'. Choose from {list(PASSPORT_SHEET_SIZES)}.")

    p_key = (photo_preset or "35x45mm").strip().lower()
    if p_key not in PASSPORT_PHOTO_PRESETS:
        raise ValueError(f"Unsupported photo_preset '{photo_preset}'. Choose from {list(PASSPORT_PHOTO_PRESETS)}.")

    sw, sh = PASSPORT_SHEET_SIZES[s_key]
    pw, ph = PASSPORT_PHOTO_PRESETS[p_key]
    count = max(1, int(copies))

    photo = ImageOps.fit(_flatten_rgb(im), (pw, ph), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
    cols, rows, gap = _pick_grid_layout(sw, sh, pw, ph, count)
    actual_count = min(count, cols * rows)

    grid_w = cols * pw + max(0, cols - 1) * gap
    grid_h = rows * ph + max(0, rows - 1) * gap
    start_x = (sw - grid_w) // 2
    start_y = (sh - grid_h) // 2

    sheet = Image.new("RGB", (sw, sh), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)

    for idx in range(actual_count):
        r = idx // cols
        c = idx % cols
        x = start_x + c * (pw + gap)
        y = start_y + r * (ph + gap)
        sheet.paste(photo, (x, y))

        if cut_guides:
            guide_color = (196, 200, 208)
            draw.rectangle([x, y, x + pw - 1, y + ph - 1], outline=guide_color, width=1)
            tick = min(14, max(4, gap // 2)) if gap >= 8 else 0
            if tick > 0:
                tick_color = (165, 170, 180)
                # Crisp exterior corner crop ticks
                draw.line([(x - tick, y), (x - 2, y)], fill=tick_color, width=1)
                draw.line([(x, y - tick), (x, y - 2)], fill=tick_color, width=1)
                draw.line([(x + pw + 1, y), (x + pw + tick, y)], fill=tick_color, width=1)
                draw.line([(x + pw - 1, y - tick), (x + pw - 1, y - 2)], fill=tick_color, width=1)
                draw.line([(x - tick, y + ph - 1), (x - 2, y + ph - 1)], fill=tick_color, width=1)
                draw.line([(x, y + ph + 1), (x, y + ph + tick)], fill=tick_color, width=1)
                draw.line([(x + pw + 1, y + ph - 1), (x + pw + tick, y + ph - 1)], fill=tick_color, width=1)
                draw.line([(x + pw - 1, y + ph + 1), (x + pw - 1, y + ph + tick)], fill=tick_color, width=1)

    sheet.info["dpi"] = (300, 300)
    return sheet


def compose_paper_saver_sheet(
    images: list[Image.Image],
    copies_per_page: int = 2,
    orientation: str = "portrait",
) -> Image.Image:
    """Arrange 1..4 images cleanly into 2-in-1 or 4-in-1 slots on A4 @ 150 DPI."""
    if not images:
        raise ValueError("compose_paper_saver_sheet requires at least 1 image.")

    orient = (orientation or "portrait").strip().lower()
    if orient not in ("portrait", "landscape"):
        raise ValueError(f"Unsupported orientation '{orientation}'. Use 'portrait' or 'landscape'.")

    cw, ch = A4_150_PORTRAIT if orient == "portrait" else A4_150_LANDSCAPE
    use_four = int(copies_per_page) >= 4 or len(images) > 2
    slot_items = list(images[:4] if use_four else images[:2])

    if use_four:
        cols, rows = 2, 2
    elif orient == "portrait":
        cols, rows = 1, 2
    else:
        cols, rows = 2, 1

    canvas = Image.new("RGB", (cw, ch), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)

    slot_w = cw // cols
    slot_h = ch // rows
    pad = 28
    inner_w = max(32, slot_w - 2 * pad)
    inner_h = max(32, slot_h - 2 * pad)

    for idx, src_im in enumerate(slot_items):
        r = idx // cols
        c = idx % cols
        fit = ImageOps.contain(_flatten_rgb(src_im), (inner_w, inner_h), method=Image.Resampling.LANCZOS)
        ox = c * slot_w + (slot_w - fit.width) // 2
        oy = r * slot_h + (slot_h - fit.height) // 2
        canvas.paste(fit, (ox, oy))

    divider_color = (203, 210, 219)
    if cols == 2:
        draw.line([(slot_w, 20), (slot_w, ch - 20)], fill=divider_color, width=2)
    if rows == 2:
        draw.line([(20, slot_h), (cw - 20, slot_h)], fill=divider_color, width=2)

    canvas.info["dpi"] = (150, 150)
    return canvas
