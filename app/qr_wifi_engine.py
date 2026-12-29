"""Pure-Python ISO-18004 QR Code encoder, Printable Digital ID Card renderer,
and LAN Wi-Fi Mobile Upload HTTP server for Customer Desk Pro.

Zero external QR dependencies and Python 3.13+ compatible (no deprecated `cgi`).
"""

from __future__ import annotations

import hmac
import html
import itertools
import json
import os
import re
import secrets
import socket
import threading
import urllib.parse
from email.parser import BytesParser
from email.policy import default as email_default_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

# =============================================================================
# 1. Pure-Python ISO-18004 QR Code Encoder (Byte Mode, EC Level L, V1..V9)
# =============================================================================

# (version, size, total_data_cw, ec_cw_per_block, num_blocks, align_centers, rem_bits)
_QR_SPECS: list[tuple[int, int, int, int, int, tuple[int, ...], int]] = [
    (1, 21, 19, 7, 1, (), 0),
    (2, 25, 34, 10, 1, (6, 18), 7),
    (3, 29, 55, 15, 1, (6, 22), 7),
    (4, 33, 80, 20, 1, (6, 26), 7),
    (5, 37, 108, 26, 1, (6, 30), 7),
    (6, 41, 136, 18, 2, (6, 34), 7),
    (7, 45, 156, 20, 2, (6, 22, 38), 0),
    (8, 49, 194, 24, 2, (6, 24, 42), 0),
    (9, 53, 232, 30, 2, (6, 26, 46), 0),
]


def _init_gf256() -> tuple[list[int], list[int]]:
    exp = [0] * 512
    log = [0] * 256
    x = 1
    for i in range(255):
        exp[i] = x
        log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log


_GF_EXP, _GF_LOG = _init_gf256()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        factor = [1, _GF_EXP[i]]
        nxt = [0] * (len(poly) + 1)
        for p_idx, p_val in enumerate(poly):
            for f_idx, f_val in enumerate(factor):
                nxt[p_idx + f_idx] ^= _gf_mul(p_val, f_val)
        poly = nxt
    return poly


def _rs_compute_ec(data: list[int], ec_count: int) -> list[int]:
    gen = _rs_generator_poly(ec_count)
    buf = list(data) + [0] * ec_count
    for i in range(len(data)):
        coef = buf[i]
        if coef != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], coef)
    return buf[len(data):]


def _format_info_bits(mask_id: int) -> int:
    """Compute 15-bit BCH(15,5) + mask XORed format bits for EC Level L (01)."""
    data = (0b01 << 3) | (mask_id & 0x7)
    rem = data << 10
    gen = 0x537
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= gen << shift
    return ((data << 10) | rem) ^ 0x5412


def _version_info_bits(version: int) -> int:
    """Compute 18-bit BCH(18,6) version info bits for versions >= 7."""
    rem = version << 12
    gen = 0x1F25
    for shift in range(5, -1, -1):
        if rem & (1 << (shift + 12)):
            rem ^= gen << shift
    return (version << 12) | rem


def _build_data_codewords(raw: bytes, total_data_cw: int) -> list[int]:
    bits: list[int] = []

    def push_bits(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push_bits(0b0100, 4)  # Byte mode
    push_bits(len(raw), 8)  # 8-bit char count for V1..V9
    for b in raw:
        push_bits(b, 8)

    cap_bits = total_data_cw * 8
    term_len = min(4, cap_bits - len(bits))
    bits.extend([0] * term_len)
    while len(bits) % 8 != 0:
        bits.append(0)

    out: list[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i : i + 8]:
            val = (val << 1) | b
        out.append(val)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(out) < total_data_cw:
        out.append(pad_bytes[pad_idx % 2])
        pad_idx += 1
    return out


def _interleave_blocks(
    data_cw: list[int], ec_per_block: int, num_blocks: int
) -> list[int]:
    block_size = len(data_cw) // num_blocks
    data_blocks = [
        data_cw[i * block_size : (i + 1) * block_size] for i in range(num_blocks)
    ]
    ec_blocks = [_rs_compute_ec(blk, ec_per_block) for blk in data_blocks]

    interleaved: list[int] = []
    for col in range(block_size):
        for blk in data_blocks:
            interleaved.append(blk[col])
    for col in range(ec_per_block):
        for ec in ec_blocks:
            interleaved.append(ec[col])
    return interleaved


def _place_function_patterns(
    version: int, size: int, align_centers: tuple[int, ...]
) -> tuple[list[list[bool]], list[list[bool]]]:
    grid = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, dark: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = dark
            is_func[r][c] = True

    def draw_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_func(r, c, False)
                else:
                    dist = max(abs(dr - 3), abs(dc - 3))
                    set_func(r, c, dist != 2)

    draw_finder(0, 0)
    draw_finder(0, size - 7)
    draw_finder(size - 7, 0)

    # Alignment patterns (V2+)
    for cy, cx in itertools.product(align_centers, align_centers):
        if (cy < 9 and cx < 9) or (cy < 9 and cx >= size - 8) or (cy >= size - 8 and cx < 9):
            continue
        for dr in range(-2, 3):
            for dc in range(-2, 3):
                dist = max(abs(dr), abs(dc))
                set_func(cy + dr, cx + dc, dist != 1)

    # Timing patterns
    for i in range(8, size - 8):
        dark = i % 2 == 0
        set_func(6, i, dark)
        set_func(i, 6, dark)

    # Dark module
    set_func(4 * version + 9, 8, True)

    # Reserve format info modules
    for i in range(9):
        if i != 6:
            set_func(8, i, False)
            set_func(i, 8, False)
    for i in range(size - 8, size):
        set_func(8, i, False)
    for i in range(size - 7, size):
        set_func(i, 8, False)

    # Version info modules for V7..V9
    if version >= 7:
        vbits = _version_info_bits(version)
        for i in range(6):
            for j in range(3):
                bit = bool((vbits >> (i * 3 + j)) & 1)
                set_func(size - 11 + j, i, bit)
                set_func(i, size - 11 + j, bit)

    return grid, is_func


def _apply_format_bits(grid: list[list[bool]], mask_id: int) -> None:
    size = len(grid)
    fmt = _format_info_bits(mask_id)

    # Top-left copy: bits 14..0
    tl_coords = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    for idx, (r, c) in enumerate(tl_coords):
        grid[r][c] = bool((fmt >> (14 - idx)) & 1)

    # Bottom-left & top-right copy: bits 14..0
    br_coords = [(size - 1 - i, 8) for i in range(7)] + [
        (8, size - 8 + i) for i in range(8)
    ]
    for idx, (r, c) in enumerate(br_coords):
        grid[r][c] = bool((fmt >> (14 - idx)) & 1)


def _place_data_bits(
    grid: list[list[bool]], is_func: list[list[bool]], bitstream: list[int]
) -> None:
    size = len(grid)
    bit_idx = 0
    upward = True
    col = size - 1
    while col >= 1:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not is_func[r][c]:
                    grid[r][c] = bool(bitstream[bit_idx]) if bit_idx < len(bitstream) else False
                    bit_idx += 1
        upward = not upward
        col -= 2


def _mask_predicate(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask_id == 5:
        return (r * c) % 2 + (r * c) % 3 == 0
    if mask_id == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def _score_penalty(grid: list[list[bool]]) -> int:
    size = len(grid)
    penalty = 0

    # N1: 5+ consecutive same-color modules in rows & cols
    for r in range(size):
        run = 1
        for c in range(1, size):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    penalty += 3 + (run - 5)
                run = 1
        if run >= 5:
            penalty += 3 + (run - 5)

    for c in range(size):
        run = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    penalty += 3 + (run - 5)
                run = 1
        if run >= 5:
            penalty += 3 + (run - 5)

    # N2: 2x2 same-color blocks
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                penalty += 3

    # N3: Finder-like 1:1:3:1:1 patterns with 4-module light quiet zone
    pat_a = (True, False, True, True, True, False, True, False, False, False, False)
    pat_b = (False, False, False, False, True, False, True, True, True, False, True)
    for r in range(size):
        row = grid[r]
        for c in range(size - 10):
            seg = tuple(row[c : c + 11])
            if seg == pat_a or seg == pat_b:
                penalty += 40
    for c in range(size):
        for r in range(size - 10):
            seg = tuple(grid[r + k][c] for k in range(11))
            if seg == pat_a or seg == pat_b:
                penalty += 40

    # N4: Dark module balance around 50%
    dark_count = sum(1 for row in grid for cell in row if cell)
    pct = (dark_count * 100.0) / (size * size)
    penalty += (int(abs(pct - 50.0)) // 5) * 10
    return penalty


def encode_qr_matrix(data: str) -> list[list[bool]]:
    """Encode a UTF-8 string into a standard ISO-18004 QR boolean matrix (EC Level L)."""
    raw = data.encode("utf-8")
    spec = None
    for candidate in _QR_SPECS:
        max_bytes = (candidate[2] * 8 - 12) // 8
        if len(raw) <= max_bytes:
            spec = candidate
            break
    if spec is None:
        raise ValueError(
            f"Data too long for QR V1..V9 EC-L ({len(raw)} bytes > 230 bytes)."
        )

    version, size, total_data_cw, ec_per_block, num_blocks, align_centers, rem_bits = spec
    data_cw = _build_data_codewords(raw, total_data_cw)
    all_cw = _interleave_blocks(data_cw, ec_per_block, num_blocks)

    bitstream: list[int] = []
    for cw in all_cw:
        for shift in range(7, -1, -1):
            bitstream.append((cw >> shift) & 1)
    bitstream.extend([0] * rem_bits)

    base_grid, is_func = _place_function_patterns(version, size, align_centers)
    _place_data_bits(base_grid, is_func, bitstream)

    best_grid: list[list[bool]] | None = None
    best_score = 10**9
    for mask_id in range(8):
        cand = [row[:] for row in base_grid]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and _mask_predicate(mask_id, r, c):
                    cand[r][c] = not cand[r][c]
        _apply_format_bits(cand, mask_id)
        score = _score_penalty(cand)
        if score < best_score:
            best_score = score
            best_grid = cand

    assert best_grid is not None
    return best_grid


def render_qr_image(data: str, box_size: int = 8, border: int = 4) -> Image.Image:
    """Render a crisp black-on-white RGB PIL Image of the QR code."""
    matrix = encode_qr_matrix(data)
    n = len(matrix)
    box = max(1, int(box_size))
    pad = max(0, int(border))
    dim = (n + 2 * pad) * box

    im = Image.new("RGB", (dim, dim), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    for r, row in enumerate(matrix):
        y0 = (r + pad) * box
        y1 = y0 + box - 1
        for c, is_dark in enumerate(row):
            if is_dark:
                x0 = (c + pad) * box
                x1 = x0 + box - 1
                draw.rectangle((x0, y0, x1, y1), fill=(0, 0, 0))
    return im


# =============================================================================
# 2. Printable Digital ID Card Renderer (1050 x 640 px)
# =============================================================================


def _load_font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.ImageFont:
    if mono:
        candidates = [
            "/usr/share/fonts/google-noto/NotoSansMono-Bold.ttf" if bold else "/usr/share/fonts/google-noto/NotoSansMono-Regular.ttf",
            "/usr/share/fonts/caelestia/JetBrainsMonoNLNerdFont-Regular.ttf",
        ]
    elif bold:
        candidates = [
            "/usr/share/fonts/google-noto/NotoSans-Bold.ttf",
            "/usr/share/fonts/gnu-free/FreeSansBold.ttf",
            "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Bold.ttf",
        ]
    else:
        candidates = [
            "/usr/share/fonts/google-noto/NotoSans-Regular.ttf",
            "/usr/share/fonts/gnu-free/FreeSans.ttf",
            "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf",
        ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_text(
    draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int, max_lines: int = 2
) -> list[str]:
    clean = " ".join((text or "").split())
    if not clean:
        return []
    words = clean.split(" ")
    lines: list[str] = []
    cur = ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
                if len(lines) >= max_lines:
                    break
            cur = word
    if len(lines) < max_lines and cur:
        lines.append(cur)
    if len(lines) == max_lines and len(" ".join(lines)) < len(clean):
        last = lines[-1]
        while last and draw.textlength(last + "...", font=font) > max_width:
            last = last[:-1]
        lines[-1] = (last.rstrip() + "...") if last else "..."
    return lines


def _build_circular_avatar(photo_path: str, name: str, size: int = 188) -> Image.Image:
    """Create a glowing circular avatar from photo_path or stylized initials."""
    canvas_dim = size + 36
    layer = Image.new("RGBA", (canvas_dim, canvas_dim), (0, 0, 0, 0))
    cx = cy = canvas_dim // 2

    # Outer cyan/indigo glow ring
    glow = Image.new("RGBA", (canvas_dim, canvas_dim), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    r_outer = size // 2 + 6
    gd.ellipse((cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer), fill=(56, 189, 248, 120))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=9))
    layer.alpha_composite(glow)

    avatar_im: Image.Image | None = None
    if photo_path and os.path.isfile(photo_path):
        try:
            with Image.open(photo_path) as raw:
                raw = ImageOps.exif_transpose(raw).convert("RGBA")
                avatar_im = ImageOps.fit(raw, (size, size), method=Image.Resampling.LANCZOS)
        except Exception:
            avatar_im = None

    if avatar_im is None:
        avatar_im = Image.new("RGBA", (size, size), (30, 41, 82, 255))
        ad = ImageDraw.Draw(avatar_im)
        for y in range(size):
            t = y / max(1, size - 1)
            col = (int(37 + 42 * t), int(99 - 20 * t), int(235 - 45 * t), 255)
            ad.line((0, y, size, y), fill=col)
        parts = [p[0].upper() for p in (name or "C").split() if p]
        initials = "".join(parts[:2]) or "CD"
        f_init = _load_font(int(size * 0.36), bold=True)
        bbox = ad.textbbox((0, 0), initials, font=f_init)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        ad.text(
            ((size - tw) // 2 - bbox[0], (size - th) // 2 - bbox[1]),
            initials,
            fill=(248, 250, 252, 255),
            font=f_init,
        )

    mask = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(mask)
    md.ellipse((0, 0, size - 1, size - 1), fill=255)
    avatar_im.putalpha(mask)

    off = (canvas_dim - size) // 2
    layer.alpha_composite(avatar_im, (off, off))

    ring_draw = ImageDraw.Draw(layer)
    ring_draw.ellipse(
        (off - 3, off - 3, off + size + 2, off + size + 2),
        outline=(125, 211, 252, 230),
        width=4,
    )
    return layer


def render_qr_id_card(
    customer: dict[str, Any], photo_path: str = "", qr_payload: str = ""
) -> Image.Image:
    """Render a crisp 1050x640px high-graphics Printable Digital ID Card."""
    w, h = 1050, 640
    card = Image.new("RGBA", (w, h), (11, 17, 32, 255))
    draw = ImageDraw.Draw(card)

    # Smooth diagonal slate -> indigo gradient
    for y in range(h):
        ty = y / (h - 1)
        r = int(12 + 18 * ty)
        g = int(18 + 10 * (1 - abs(ty - 0.5)))
        b = int(42 + 44 * (1 - ty * 0.5))
        draw.line((0, y, w, y), fill=(r, g, b, 255))

    # Subtle ambient radial glow accents
    acc = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ad = ImageDraw.Draw(acc)
    ad.ellipse((-120, -140, 420, 380), fill=(56, 189, 248, 36))
    ad.ellipse((680, 260, 1220, 760), fill=(99, 102, 241, 48))
    acc = acc.filter(ImageFilter.GaussianBlur(radius=48))
    card.alpha_composite(acc)

    draw = ImageDraw.Draw(card)
    # Outer glass border & top accent bar
    draw.rounded_rectangle((16, 16, w - 17, h - 17), radius=28, outline=(148, 163, 184, 70), width=2)
    draw.rounded_rectangle((16, 16, w - 17, 94), radius=28, fill=(15, 23, 42, 165))
    draw.rectangle((16, 70, w - 17, 95), fill=(15, 23, 42, 165))
    draw.line((36, 95, w - 37, 95), fill=(99, 102, 241, 140), width=2)

    code = str(customer.get("customer_code") or customer.get("user_id") or "CUST-0000")
    name = str(customer.get("name") or customer.get("full_name") or "Customer")
    phone = str(customer.get("phone") or "Not provided")
    email = str(customer.get("email") or "Not provided")
    address = str(customer.get("address") or "Address not recorded")
    father = str(customer.get("father_name") or "").strip()
    mother = str(customer.get("mother_name") or "").strip()
    if not father or not mother:
        for cf in (customer.get("custom_fields") or []):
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

    f_brand = _load_font(20, bold=True)
    f_sub = _load_font(14, bold=False)
    f_badge = _load_font(20, bold=True, mono=True)
    f_name = _load_font(34, bold=True)
    f_lbl = _load_font(13, bold=True)
    f_val = _load_font(19, bold=False)
    f_qr_cap = _load_font(15, bold=True)

    draw.text((48, 36), "CUSTOMER DESK PRO", fill=(248, 250, 252, 255), font=f_brand)
    draw.text((48, 63), "DIGITAL MEMBER PASS  •  VERIFIED VAULT IDENTITY", fill=(148, 163, 184, 255), font=f_sub)

    # Top-right ID badge pill
    badge_text = f"ID: {code}"
    tb = draw.textbbox((0, 0), badge_text, font=f_badge)
    bw = (tb[2] - tb[0]) + 36
    bh = 42
    bx1 = w - 44
    bx0 = bx1 - bw
    by0 = 35
    draw.rounded_rectangle(
        (bx0, by0, bx1, by0 + bh),
        radius=21,
        fill=(30, 58, 138, 220),
        outline=(56, 189, 248, 210),
        width=2,
    )
    draw.text((bx0 + 18, by0 + 9), badge_text, fill=(224, 242, 254, 255), font=f_badge)

    # Left avatar
    effective_photo = photo_path or str(customer.get("photo_path") or "")
    avatar_layer = _build_circular_avatar(effective_photo, name, size=192)
    card.alpha_composite(avatar_layer, (44, 134))

    # Secondary ID tag under avatar
    id_chip_y = 370
    draw.rounded_rectangle(
        (58, id_chip_y, 258, id_chip_y + 38),
        radius=12,
        fill=(15, 23, 42, 210),
        outline=(99, 102, 241, 160),
        width=1,
    )
    draw.text((76, id_chip_y + 8), badge_text, fill=(165, 180, 252, 255), font=_load_font(17, bold=True, mono=True))

    # Middle customer details
    info_x = 292
    max_info_w = 435
    name_lines = _wrap_text(draw, name, f_name, max_info_w, max_lines=2)
    cur_y = 128
    for line in name_lines:
        draw.text((info_x, cur_y), line, fill=(255, 255, 255, 255), font=f_name)
        cur_y += 40

    cur_y += 8
    draw.line((info_x, cur_y, info_x + max_info_w, cur_y), fill=(148, 163, 184, 65), width=1)
    cur_y += 14

    fields: list[tuple[str, str]] = []
    if father:
        fields.append(("FATHER'S NAME", father))
    if mother:
        fields.append(("MOTHER'S NAME", mother))
    fields.extend([
        ("MOBILE", phone),
        ("EMAIL", email),
        ("ADDRESS", address),
    ])
    for label, val in fields:
        if cur_y > 575:
            break
        draw.text((info_x, cur_y), label, fill=(56, 189, 248, 255), font=f_lbl)
        cur_y += 19
        max_l = 2 if label == "ADDRESS" else 1
        for vline in _wrap_text(draw, val, f_val, max_info_w, max_lines=max_l):
            draw.text((info_x, cur_y), vline, fill=(226, 232, 240, 255), font=f_val)
            cur_y += 25
        cur_y += 9

    # Right QR white container
    qr_box_x0, qr_box_y0 = 758, 134
    qr_box_w, qr_box_h = 250, 310
    draw.rounded_rectangle(
        (qr_box_x0, qr_box_y0, qr_box_x0 + qr_box_w, qr_box_y0 + qr_box_h),
        radius=22,
        fill=(255, 255, 255, 255),
        outline=(199, 210, 254, 255),
        width=3,
    )

    payload = (qr_payload or "").strip()
    if not payload:
        payload = f"CUSTOMER:{code}|{name}|{phone}"
    qr_raw = render_qr_image(payload, box_size=6, border=2)
    qr_target = 212
    qr_resized = qr_raw.resize((qr_target, qr_target), Image.Resampling.NEAREST).convert("RGBA")
    card.alpha_composite(qr_resized, (qr_box_x0 + (qr_box_w - qr_target) // 2, qr_box_y0 + 18))

    cap_txt = "SCAN TO VERIFY"
    cb = draw.textbbox((0, 0), cap_txt, font=f_qr_cap)
    draw.text(
        (qr_box_x0 + (qr_box_w - (cb[2] - cb[0])) // 2, qr_box_y0 + 244),
        cap_txt,
        fill=(30, 41, 59, 255),
        font=f_qr_cap,
    )
    sub_cap = code
    sb = draw.textbbox((0, 0), sub_cap, font=_load_font(14, bold=True, mono=True))
    draw.text(
        (qr_box_x0 + (qr_box_w - (sb[2] - sb[0])) // 2, qr_box_y0 + 268),
        sub_cap,
        fill=(79, 70, 229, 255),
        font=_load_font(14, bold=True, mono=True),
    )

    # Footer bar
    draw.line((44, h - 66, w - 45, h - 66), fill=(148, 163, 184, 55), width=1)
    draw.text(
        (48, h - 48),
        "Issued by Customer Desk Pro  •  Present this pass for instant service & vault lookup",
        fill=(148, 163, 184, 255),
        font=f_sub,
    )
    return card.convert("RGB")


def save_qr_id_card_pdf(card_im: Image.Image, out_path: str) -> str:
    """Save a rendered QR ID card image as a crisp print-ready PDF."""
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    card_im.convert("RGB").save(str(dest), "PDF", resolution=150.0)
    return str(dest)


# =============================================================================
# 3. LAN IP Discovery & Wi-Fi Mobile Upload Server
# =============================================================================


def get_lan_ip() -> str:
    """Determine the primary LAN IPv4 address via UDP socket probe."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(1.0)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        return ip or "127.0.0.1"
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def _sanitize_upload_name(raw_name: str) -> str:
    base = os.path.basename(raw_name.replace("\\", "/")).strip()
    stem, ext = os.path.splitext(base)
    clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "upload"
    clean_ext = re.sub(r"[^A-Za-z0-9.]+", "", ext)[:12]
    return f"{clean_stem}{clean_ext}"


def _unique_dest_path(staging_dir: Path, filename: str) -> Path:
    candidate = staging_dir / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    ext = candidate.suffix
    for idx in range(1, 10000):
        nxt = staging_dir / f"{stem}_{idx}{ext}"
        if not nxt.exists():
            return nxt
    return staging_dir / f"{stem}_{secrets.token_hex(4)}{ext}"


def _build_mobile_upload_html(token: str, title: str, customer_label: str = "") -> str:
    esc_title = html.escape(title)
    esc_cust = html.escape(customer_label) if customer_label else "Customer Vault Intake"
    esc_tok = urllib.parse.quote(token, safe="")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>{esc_title}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: linear-gradient(160deg, #0b1120 0%, #1e1b4b 100%);
    color: #f8fafc; min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 18px;
  }}
  .card {{
    width: 100%; max-width: 460px; background: rgba(15, 23, 42, 0.92);
    border: 1px solid rgba(148, 163, 184, 0.25); border-radius: 22px; padding: 24px;
    box-shadow: 0 20px 50px rgba(0,0,0,0.45);
  }}
  .pill {{
    display: inline-block; padding: 4px 12px; border-radius: 999px; font-size: 12px; font-weight: 700;
    background: rgba(56, 189, 248, 0.16); color: #7dd3fc; border: 1px solid rgba(56, 189, 248, 0.35);
    margin-bottom: 10px;
  }}
  h1 {{ margin: 0 0 6px; font-size: 22px; }}
  p.sub {{ margin: 0 0 18px; color: #94a3b8; font-size: 14px; }}
  .drop {{
    display: block; border: 2px dashed rgba(99, 102, 241, 0.65); border-radius: 16px;
    padding: 28px 16px; text-align: center; cursor: pointer; background: rgba(30, 41, 59, 0.55);
    margin-bottom: 16px;
  }}
  .drop input {{ display: none; }}
  .btn {{
    width: 100%; padding: 14px; border: 0; border-radius: 14px; font-size: 16px; font-weight: 700;
    background: linear-gradient(90deg, #4f46e5, #0ea5e9); color: #fff; cursor: pointer;
  }}
  .btn:disabled {{ opacity: 0.55; }}
  #fileList {{ font-size: 13px; color: #cbd5e1; margin-bottom: 14px; word-break: break-word; }}
  #status {{ margin-top: 14px; font-size: 14px; font-weight: 600; min-height: 20px; }}
</style>
</head>
<body>
  <div class="card">
    <div class="pill">LOCAL WI-FI TRANSFER</div>
    <h1>{esc_title}</h1>
    <p class="sub">{esc_cust} &bull; Select photos, camera shots, or PDFs</p>
    <form id="upForm" method="POST" action="/upload?t={esc_tok}" enctype="multipart/form-data">
      <label class="drop">
        <input id="fileInput" type="file" name="files" multiple accept="image/*,.pdf">
        <strong>Tap to Take Photo or Choose Files</strong><br>
        <span style="font-size:12px;color:#94a3b8;">Supports JPG, PNG, WEBP, PDF (multiple allowed)</span>
      </label>
      <div id="fileList">No files selected yet.</div>
      <button id="sendBtn" class="btn" type="submit">Send to Customer Desk</button>
    </form>
    <div id="status"></div>
  </div>
<script>
const inp = document.getElementById('fileInput');
const fl = document.getElementById('fileList');
const form = document.getElementById('upForm');
const btn = document.getElementById('sendBtn');
const st = document.getElementById('status');
inp.addEventListener('change', () => {{
  const names = Array.from(inp.files).map(f => f.name + ' (' + Math.ceil(f.size/1024) + ' KB)');
  fl.textContent = names.length ? names.join(', ') : 'No files selected yet.';
}});
form.addEventListener('submit', async (e) => {{
  if (!inp.files.length) {{ e.preventDefault(); st.textContent = 'Please select at least one file.'; return; }}
  if (!window.fetch || !window.FormData) return;
  e.preventDefault();
  btn.disabled = true;
  st.style.color = '#7dd3fc';
  st.textContent = 'Uploading ' + inp.files.length + ' file(s)...';
  try {{
    const res = await fetch(form.action, {{
      method: 'POST',
      headers: {{ 'X-Requested-With': 'fetch' }},
      body: new FormData(form)
    }});
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Upload failed');
    st.style.color = '#4ade80';
    st.textContent = 'Sent ' + data.count + ' file(s) to Customer Desk!';
    form.reset();
    fl.textContent = 'Ready for more files.';
  }} catch (err) {{
    st.style.color = '#f87171';
    st.textContent = err.message || 'Upload error.';
  }} finally {{
    btn.disabled = false;
  }}
}});
</script>
</body>
</html>"""


class WifiUploadServer:
    """Ephemeral LAN HTTP server for scanning/uploading customer documents from mobile."""

    MAX_UPLOAD_BYTES = 200 * 1024 * 1024  # 200 MB safety cap

    def __init__(
        self,
        staging_dir: str | Path,
        on_files_received: Callable[[list[str]], Any] | None = None,
        title: str = "Customer Desk Mobile Upload",
        customer_label: str = "",
        host: str | None = None,
        port: int = 0,
    ) -> None:
        self.staging_dir = Path(staging_dir)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.on_files_received = on_files_received
        self.title = title
        self.customer_label = customer_label
        self.token = secrets.token_urlsafe(12)
        self.host = host or get_lan_ip()
        self._lock = threading.Lock()
        self.received_files: list[str] = []

        parent = self

        class _UploadHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                return  # Silence stdout HTTP logs inside desktop app

            def _check_token(self) -> tuple[str, bool]:
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                tok = qs.get("t", [""])[0]
                valid = bool(tok) and hmac.compare_digest(tok, parent.token)
                return parsed.path, valid

            def _send_bytes(
                self, status: int, content_type: str, payload: bytes
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self) -> None:
                path, valid = self._check_token()
                if not valid:
                    self._send_bytes(403, "text/plain; charset=utf-8", b"Forbidden: invalid or missing token.")
                    return
                if path not in ("/", "/index.html"):
                    self._send_bytes(404, "text/plain; charset=utf-8", b"Not Found")
                    return
                body = _build_mobile_upload_html(
                    parent.token, parent.title, parent.customer_label
                ).encode("utf-8")
                self._send_bytes(200, "text/html; charset=utf-8", body)

            def do_POST(self) -> None:
                path, valid = self._check_token()
                if not valid:
                    self._send_bytes(403, "application/json", b'{"error":"Forbidden"}')
                    return
                if path != "/upload":
                    self._send_bytes(404, "application/json", b'{"error":"Not Found"}')
                    return

                ctype = self.headers.get("Content-Type", "")
                if "multipart/form-data" not in ctype.lower():
                    self._send_bytes(400, "application/json", b'{"error":"Expected multipart/form-data"}')
                    return

                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._send_bytes(400, "application/json", b'{"error":"Invalid Content-Length"}')
                    return
                if length <= 0 or length > parent.MAX_UPLOAD_BYTES:
                    self._send_bytes(413, "application/json", b'{"error":"Upload size out of range"}')
                    return

                raw_body = self.rfile.read(length)
                mime_blob = (
                    f"Content-Type: {ctype}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1")
                    + raw_body
                )
                msg = BytesParser(policy=email_default_policy).parsebytes(mime_blob)
                if not msg.is_multipart():
                    self._send_bytes(400, "application/json", b'{"error":"Malformed multipart payload"}')
                    return

                saved_paths: list[str] = []
                for part in msg.iter_parts():
                    filename = part.get_filename()
                    if not filename:
                        continue
                    payload = part.get_payload(decode=True)
                    if payload is None:
                        continue
                    safe_name = _sanitize_upload_name(filename)
                    with parent._lock:
                        dest = _unique_dest_path(parent.staging_dir, safe_name)
                        dest.write_bytes(payload)
                        saved_paths.append(str(dest))
                        parent.received_files.append(str(dest))

                if saved_paths and parent.on_files_received is not None:
                    try:
                        parent.on_files_received(list(saved_paths))
                    except Exception:
                        pass

                wants_json = (
                    self.headers.get("X-Requested-With") == "fetch"
                    or "application/json" in self.headers.get("Accept", "").lower()
                )
                if wants_json:
                    res = json.dumps({"count": len(saved_paths), "files": saved_paths}).encode("utf-8")
                    self._send_bytes(200, "application/json", res)
                else:
                    esc_tok = urllib.parse.quote(parent.token, safe="")
                    ack = (
                        f"<!DOCTYPE html><html><body style='font-family:sans-serif;padding:24px;'>"
                        f"<h2>Uploaded {len(saved_paths)} file(s)</h2>"
                        f"<p><a href='/?t={esc_tok}'>Upload more files</a></p>"
                        f"</body></html>"
                    ).encode("utf-8")
                    self._send_bytes(200, "text/html; charset=utf-8", ack)

        self._server = ThreadingHTTPServer(("0.0.0.0", port), _UploadHandler)
        self.port = int(self._server.server_address[1])
        self._running = True
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="cdesk-wifi-upload", daemon=True
        )
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/?t={self.token}"

    def start(self) -> str:
        """Return active upload URL (server starts automatically on construction)."""
        return self.url

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        try:
            self._server.shutdown()
        finally:
            self._server.server_close()
            self._thread.join(timeout=2.0)

    def __enter__(self) -> "WifiUploadServer":
        return self

    def __exit__(self, *args: Any) -> None:
        self.stop()
