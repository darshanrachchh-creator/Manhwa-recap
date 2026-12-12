"""Download manhwa chapter images and novel chapter text from websites.

Sites differ, so everything is configured per series with a chapter URL
template and a CSS selector. Pages that need JavaScript can be rendered with
Playwright (use_browser: true).
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
IMG_ATTRS = ("data-src", "data-lazy-src", "data-original", "data-url", "src")
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif")


def _session(headers: dict | None) -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    if headers:
        s.headers.update(headers)
    return s


def fetch_html(url: str, src_cfg: dict, session: requests.Session) -> str:
    if src_cfg.get("use_browser"):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            raise SystemExit("use_browser: true needs `pip install playwright && playwright install chromium`") from e
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(user_agent=UA, extra_http_headers=src_cfg.get("headers") or {})
            page.goto(url, wait_until="networkidle", timeout=90_000)
            # scroll to trigger lazy-loaded images
            for _ in range(40):
                page.mouse.wheel(0, 4000)
                page.wait_for_timeout(250)
            html = page.content()
            browser.close()
            return html
    r = session.get(url, timeout=60)
    r.raise_for_status()
    return r.text


def _img_url(tag, base: str) -> str | None:
    for attr in IMG_ATTRS:
        v = (tag.get(attr) or "").strip()
        if v and not v.startswith("data:"):
            return urljoin(base, v)
    srcset = tag.get("srcset") or tag.get("data-srcset")
    if srcset:
        return urljoin(base, srcset.split(",")[-1].strip().split(" ")[0])
    return None


def download_manhwa_chapter(n: int, src_cfg: dict, out_dir: Path) -> int:
    """Download all page images of chapter n into out_dir. Returns image count."""
    if out_dir.exists() and any(out_dir.iterdir()):
        return len(list(out_dir.iterdir()))
    url = src_cfg["chapter_url"].format(n=n)
    session = _session(src_cfg.get("headers"))
    html = fetch_html(url, src_cfg, session)
    soup = BeautifulSoup(html, "html.parser")
    tags = soup.select(src_cfg.get("image_selector", "img"))
    urls = []
    for t in tags:
        u = _img_url(t, url)
        if u and u not in urls:
            urls.append(u)
    if not urls:
        raise RuntimeError(f"No images matched '{src_cfg.get('image_selector')}' on {url}")

    tmp = out_dir.with_suffix(".part")
    tmp.mkdir(parents=True, exist_ok=True)
    session.headers.setdefault("Referer", url)
    for i, u in enumerate(urls, 1):
        ext = Path(u.split("?")[0]).suffix.lower()
        ext = ext if ext in IMG_EXT else ".jpg"
        dest = tmp / f"{i:03d}{ext}"
        if dest.exists():
            continue
        for attempt in range(4):
            try:
                r = session.get(u, timeout=60)
                r.raise_for_status()
                dest.write_bytes(r.content)
                break
            except requests.RequestException:
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)
        time.sleep(0.2)
    tmp.rename(out_dir)
    time.sleep(float(src_cfg.get("delay_seconds", 1.0)))
    return len(urls)


_JUNK = re.compile(r"(next chapter|previous chapter|prev chapter|table of contents|"
                   r"read (it )?(first )?(on|at)|translator|editor:|tl note|advertisement)", re.I)


def clean_novel_text(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines()]
    out = [ln for ln in lines if ln and not (len(ln) < 80 and _JUNK.search(ln))]
    return "\n".join(out)


def download_novel_chapter(n: int, src_cfg: dict, out_file: Path) -> int:
    if out_file.exists() and out_file.stat().st_size > 0:
        return len(out_file.read_text(encoding="utf-8"))
    url = src_cfg["chapter_url"].format(n=n)
    session = _session(src_cfg.get("headers"))
    html = fetch_html(url, src_cfg, session)
    soup = BeautifulSoup(html, "html.parser")
    node = soup.select_one(src_cfg.get("text_selector", "article"))
    if node is None:
        raise RuntimeError(f"No element matched '{src_cfg.get('text_selector')}' on {url}")
    for bad in node.select("script, style, noscript, ins, iframe, .ads, .adsbygoogle"):
        bad.decompose()
    text = clean_novel_text(node.get_text("\n"))
    if len(text) < 200:
        raise RuntimeError(f"Novel text for chapter {n} looks empty ({len(text)} chars): {url}")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(text, encoding="utf-8")
    time.sleep(float(src_cfg.get("delay_seconds", 1.0)))
    return len(text)
