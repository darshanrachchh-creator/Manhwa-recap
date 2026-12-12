"""Cut long vertical webtoon strips into individual panels.

Chapter images are treated as one continuous strip (sites split strips at
arbitrary heights, so panels often cross image boundaries). A panel boundary is
a run of near-uniform rows (white/black gutters).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

MIN_GAP = 24          # rows of uniform colour that count as a gutter
ROW_STD = 7.0         # a row is "uniform" if its pixel std-dev is below this
MIN_PANEL_H = 120     # ignore slivers shorter than this
MAX_ASPECT = 3.2      # split panels taller than width * MAX_ASPECT
TARGET_W = 800


def _load(path: Path, width: int) -> np.ndarray:
    im = Image.open(path).convert("RGB")
    if im.width != width:
        im = im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS)
    return np.asarray(im)


_GUTTER_RGB: tuple | None = None   # the series' own gutter colour when it is not white/black


def _uniform_rows(arr: np.ndarray) -> np.ndarray:
    """Gutter rows: one flat colour that is near-white, near-black, or the gutter colour this
    chapter uses (some series put panels on grey, cream or coloured backgrounds).
    (Other flat mid-tone rows are usually sky/background inside a panel, not a gutter.)"""
    gray = arr.mean(axis=2)
    mean = gray.mean(axis=1)
    flat = gray.std(axis=1) < ROW_STD
    ok = (mean > 225) | (mean < 28)
    if _GUTTER_RGB is not None:
        rgb = arr.mean(axis=1)
        ok |= np.abs(rgb - np.array(_GUTTER_RGB)).max(axis=1) < 10
    return flat & ok


def _gutter_colour(files: list[Path], width: int) -> tuple | None:
    """The dominant flat row colour across the chapter, when it is neither white nor black and
    covers a big share of all rows (a real background colour, not one panel's sky)."""
    counts: dict[tuple, int] = {}
    total = 0
    for f in files[::max(1, len(files) // 12)]:
        try:
            arr = _load(f, width)
        except Exception:
            continue
        gray = arr.mean(axis=2)
        flat = gray.std(axis=1) < ROW_STD
        total += len(flat)
        for c in (arr.mean(axis=1)[flat] // 8 * 8).astype(int):
            k = tuple(c)
            counts[k] = counts.get(k, 0) + 1
    if not counts or not total:
        return None
    best, n = max(counts.items(), key=lambda kv: kv[1])
    lum = sum(best) / 3
    if 28 <= lum <= 225 and n > 0.15 * total:
        return tuple(x + 4 for x in best)
    return None


def _save_panel(rows: list[np.ndarray], out_dir: Path, idx: int) -> int:
    panel = np.concatenate(rows, axis=0)
    # trim uniform borders left/right/top/bottom
    keep_r = np.where(~_uniform_rows(panel))[0]
    keep_c = np.where(~_uniform_rows(panel.transpose(1, 0, 2)))[0]
    if len(keep_r) == 0 or len(keep_c) == 0:
        return idx
    panel = panel[keep_r[0]:keep_r[-1] + 1, keep_c[0]:keep_c[-1] + 1]
    h, w = panel.shape[:2]
    if h < MIN_PANEL_H or w < 100 or panel.std() < 12:
        return idx
    # split very tall panels into overlapping chunks so they stay readable
    max_h = int(w * MAX_ASPECT)
    chunks = [panel] if h <= max_h else [
        panel[y:min(h, y + max_h)] for y in range(0, h - int(max_h * 0.15), int(max_h * 0.85))
    ]
    for c in chunks:
        if c.shape[0] < MIN_PANEL_H:
            continue
        idx += 1
        Image.fromarray(c).save(out_dir / f"p_{idx:03d}.png", optimize=False)
    return idx


def slice_chapter(src_dir: Path, out_dir: Path) -> int:
    """Slice all images in src_dir into panels in out_dir. Returns panel count."""
    if out_dir.exists() and any(out_dir.glob("p_*.png")):
        return len(list(out_dir.glob("p_*.png")))
    files = sorted(p for p in src_dir.iterdir() if p.suffix.lower() in
                   (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"))
    if not files:
        raise RuntimeError(f"No images in {src_dir}")
    widths = [Image.open(f).width for f in files]
    width = min(TARGET_W, int(np.median(widths)))
    global _GUTTER_RGB
    _GUTTER_RGB = _gutter_colour(files, width)

    tmp = out_dir.with_suffix(".part")
    tmp.mkdir(parents=True, exist_ok=True)
    for old in tmp.glob("*.png"):
        old.unlink()

    idx = 0
    current: list[np.ndarray] = []   # content rows of the panel being built
    gap = 0                          # current run length of uniform rows
    for f in files:
        try:
            arr = _load(f, width)
        except Exception:
            continue
        uni = _uniform_rows(arr)
        # walk runs of uniform / non-uniform rows
        change = np.flatnonzero(np.diff(uni.astype(np.int8))) + 1
        starts = np.concatenate([[0], change])
        ends = np.concatenate([change, [len(uni)]])
        for s, e in zip(starts, ends):
            if uni[s]:
                gap += e - s
                if current:
                    current.append(arr[s:e])
                if gap >= MIN_GAP and current:
                    idx = _save_panel(current, tmp, idx)
                    current = []
            else:
                gap = 0
                current.append(arr[s:e])
    if current:
        idx = _save_panel(current, tmp, idx)

    if idx == 0:
        raise RuntimeError(f"Slicing produced no panels for {src_dir}")
    if out_dir.exists():
        for old in out_dir.glob("*"):
            old.unlink()
        out_dir.rmdir()
    tmp.rename(out_dir)
    return idx


def list_panels(panel_dir: Path) -> list[Path]:
    return sorted(panel_dir.glob("p_*.png"))
