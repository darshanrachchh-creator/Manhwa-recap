"""1280x720 thumbnail in the long-form recap style: a striking character panel,
punchy colour, and big yellow CAPS labels with black outlines and arrows
("F-RANK HUNTER" -> / <- "SS-RANK HUNTER")."""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

FONT_CANDIDATES = [
    "C:/Windows/Fonts/impact.ttf", "C:/Windows/Fonts/ariblk.ttf", "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Impact.ttf", "/Library/Fonts/Arial Black.ttf",
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/Impact.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
]
W, H = 1280, 720


def find_font(preferred: str, fonts_dir: Path) -> str:
    if preferred and os.path.exists(preferred):
        return preferred
    for f in sorted(fonts_dir.glob("*.[ot]tf")):
        return str(f)
    for f in FONT_CANDIDATES:
        if os.path.exists(f):
            return f
    raise SystemExit("No bold font found: put a .ttf in assets/fonts/ or set thumbnail.font_file")


def _fit_font(draw, lines, font_path, max_w, start=110, min_size=40):
    size = start
    while size > min_size:
        font = ImageFont.truetype(font_path, size)
        if all(draw.textlength(ln, font=font) <= max_w for ln in lines):
            return font, size
        size -= 6
    return ImageFont.truetype(font_path, min_size), min_size


def _split(label: str) -> list[str]:
    words = label.upper().split()
    if len(words) <= 1:
        return words
    mid = (len(words) + 1) // 2
    return [" ".join(words[:mid]), " ".join(words[mid:])]


def _arrow(draw, tip, direction, color, size):
    """Chunky arrow with black outline. direction: 'right' or 'left'."""
    x, y = tip
    s = size
    sign = 1 if direction == "right" else -1
    pts = [(x, y), (x - sign * s, y - s * 0.75), (x - sign * s, y - s * 0.3),
           (x - sign * s * 2.4, y - s * 0.3), (x - sign * s * 2.4, y + s * 0.3),
           (x - sign * s, y + s * 0.3), (x - sign * s, y + s * 0.75)]
    draw.polygon(pts, fill=color, outline="black", width=max(3, s // 9))


def _label(draw, text, font_path, x_anchor, top, align, color, max_w):
    lines = _split(text)
    font, size = _fit_font(draw, lines, font_path, max_w)
    y = top
    boxes = []
    for ln in lines:
        w = draw.textlength(ln, font=font)
        x = x_anchor if align == "left" else x_anchor - w
        draw.text((x, y), ln, font=font, fill=color, stroke_width=max(5, size // 11), stroke_fill="black")
        boxes.append((x, y, x + w, y + size))
        y += int(size * 1.02)
    return boxes, size


def make_thumbnail(panel: Path, meta: dict, out: Path, tcfg: dict, fonts_dir: Path) -> None:
    im = Image.open(panel).convert("RGB")
    # background: smeared blur of the panel; foreground: the panel at full height
    bg = im.resize((W // 10, H // 10)).filter(ImageFilter.GaussianBlur(2)).resize((W, H), Image.BICUBIC)
    bg = ImageEnhance.Brightness(bg).enhance(0.85)
    scale = H / im.height
    fw = int(im.width * scale)
    if fw < W * 0.55:                       # tall panel: crop around the upper part (faces) instead
        scale = (W * 0.62) / im.width
        fw = int(im.width * scale)
        fg = im.resize((fw, int(im.height * scale)), Image.LANCZOS)
        top = max(0, int((fg.height - H) * 0.25))
        fg = fg.crop((0, top, fw, top + H))
    else:
        fg = im.resize((fw, H), Image.LANCZOS)
        if fw > W:
            fg = fg.crop(((fw - W) // 2, 0, (fw - W) // 2 + W, H))
            fw = W
    bg.paste(fg, ((W - fw) // 2, 0))
    img = ImageEnhance.Color(ImageEnhance.Contrast(bg).enhance(1.15)).enhance(1.3)

    draw = ImageDraw.Draw(img)
    font_path = find_font(tcfg.get("font_file", ""), fonts_dir)
    color = tcfg.get("text_color", "#FFE600")
    left = (meta.get("thumbnail_label_left") or "").strip()
    right = (meta.get("thumbnail_label_right") or "").strip()
    if not left and not right:
        left = meta.get("thumbnail_text", "")
    if left:
        boxes, size = _label(draw, left, font_path, 22, 14, "left", color, int(W * 0.36))
        bx = boxes[-1]
        _arrow(draw, (bx[0] + size * 2.9, bx[3] + size * 0.85), "right", color, int(size * 0.55))
    if right:
        boxes, size = _label(draw, right, font_path, W - 22, 14, "right", color, int(W * 0.36))
        bx = boxes[-1]
        _arrow(draw, (bx[2] - size * 2.9, bx[3] + size * 0.85), "left", color, int(size * 0.55))
    img.save(out, quality=93)
