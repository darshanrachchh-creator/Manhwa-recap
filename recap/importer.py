"""Bring chapters you already have on disk into a series: folders of images, PDF, CBZ/ZIP or EPUB
files, one chapter each. Chapter numbers come from the names ("Chapter 12", "ep_012", "12.pdf"),
pages are kept in natural order (page 2 before page 10), and every page is saved as an image in
workspace/<slug>/raw/manhwa/ch_NNNN/, which is what `manhwa.source: local` reads.
"""
from __future__ import annotations

import io
import re
import shutil
import zipfile
from pathlib import Path

from PIL import Image

IMG = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp")
BOOK = (".pdf", ".cbz", ".zip", ".epub")
_CH = re.compile(r"(?:ch(?:apter)?|ep(?:isode)?|#)\s*[._-]?\s*(\d+(?:\.\d+)?)", re.I)


def natural_key(s: str) -> list:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def chapter_number(name: str) -> float | None:
    stem = Path(name).stem
    m = _CH.search(stem)
    if m:
        return float(m.group(1))
    nums = re.findall(r"\d+(?:\.\d+)?", stem)
    return float(nums[-1]) if nums else None


def _pages_from_archive(path: Path) -> list[bytes]:
    with zipfile.ZipFile(path) as z:
        names = sorted((n for n in z.namelist() if n.lower().endswith(IMG) and not n.startswith("__MACOSX")),
                       key=natural_key)
        return [z.read(n) for n in names]


def _pages_from_pdf(path: Path) -> list[bytes]:
    import pymupdf
    out = []
    with pymupdf.open(path) as doc:
        for page in doc:
            imgs = page.get_images(full=True)
            if len(imgs) == 1:                    # a scanned/exported page: keep the original image
                out.append(doc.extract_image(imgs[0][0])["image"])
            else:                                 # render the page at ~1600 px wide
                zoom = 1600 / max(1, page.rect.width)
                out.append(page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png"))
    return out


def pages_of(src: Path) -> list[bytes]:
    if src.is_dir():
        files = sorted((f for f in src.rglob("*") if f.suffix.lower() in IMG), key=lambda f: natural_key(str(f)))
        return [f.read_bytes() for f in files]
    ext = src.suffix.lower()
    if ext in (".cbz", ".zip", ".epub"):
        return _pages_from_archive(src)
    if ext == ".pdf":
        return _pages_from_pdf(src)
    raise ValueError(f"not a chapter: {src}")


def find_chapters(paths: list[Path]) -> list[Path]:
    """Each folder of images or book file is one chapter. A folder that only holds chapter
    folders/files (e.g. the whole downloads folder) is opened up."""
    out = []
    for p in paths:
        if p.is_file() and p.suffix.lower() in BOOK:
            out.append(p)
        elif p.is_dir():
            kids = [k for k in p.iterdir() if not k.name.startswith(".")]
            has_pages = any(k.is_file() and k.suffix.lower() in IMG for k in kids)
            if has_pages:
                out.append(p)
            else:
                out += find_chapters(sorted(kids, key=lambda k: natural_key(k.name)))
    return out


def import_chapters(paths: list[Path], dest_root: Path, start: int | None = None,
                    overwrite: bool = False) -> list[tuple[int, str, int]]:
    """Copy chapters into dest_root/ch_NNNN/. Returns [(chapter, source name, pages)]."""
    chapters = find_chapters(paths)
    if not chapters:
        raise SystemExit("No chapters found: give folders of images, or PDF/CBZ/ZIP/EPUB files")
    numbered = [(chapter_number(c.name), c) for c in chapters]
    if start is not None or any(n is None for n, _ in numbered) or \
            len({n for n, _ in numbered}) < len(numbered):
        # names do not carry clear chapter numbers: keep their natural order from `start`
        ordered = sorted(chapters, key=lambda c: natural_key(c.name))
        numbered = [(float((start or 1) + i), c) for i, c in enumerate(ordered)]
    done = []
    for n, src in sorted(numbered, key=lambda t: t[0]):
        if n != int(n):
            print(f"  skipping {src.name}: chapter {n} is a half chapter (add it by hand if it is story)")
            continue
        d = dest_root / f"ch_{int(n):04d}"
        if d.exists() and any(d.iterdir()) and not overwrite:
            done.append((int(n), src.name, len(list(d.iterdir()))))
            continue
        pages = pages_of(src)
        if not pages:
            print(f"  skipping {src.name}: no page images inside")
            continue
        tmp = d.with_suffix(".part")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        for i, data in enumerate(pages, 1):
            im = Image.open(io.BytesIO(data))
            im.load()
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            im.save(tmp / f"{i:03d}.png")
        shutil.rmtree(d, ignore_errors=True)
        tmp.rename(d)
        done.append((int(n), src.name, len(pages)))
    return done
