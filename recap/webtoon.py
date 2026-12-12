"""Official WEBTOON (webtoons.com) support: find a series by name or link, list every episode
that can be read on the web, and map recap chapter numbers onto real episodes.

Why not just `episode_no={n}`: on many series the episode number is not the chapter number
(a prologue, notices, hiatus announcements, season breaks), and completed series often keep
only the first few episodes on the web (the rest are app-only). The episode list is the truth.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import requests
from bs4 import BeautifulSoup

BASE = "https://www.webtoons.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
# listed items that are not story chapters
NOT_A_CHAPTER = re.compile(r"\b(notice|announcement|hiatus|q\s*&\s*a|break|delay|schedule|"
                           r"recap|character profiles?|behind the scenes|illustration)\b", re.I)


def _get(url: str) -> str:
    for attempt in range(4):
        try:
            r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9",
                                           "Referer": BASE + "/"}, timeout=60)
            r.raise_for_status()
            return r.text
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    return ""


def search(keyword: str, limit: int = 8) -> list[dict]:
    """Official series (not Canvas) matching a name: [{title, list_url, title_no, views}]."""
    soup = BeautifulSoup(_get(f"{BASE}/en/search?keyword={quote(keyword)}"), "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href*='title_no']"):
        href = a.get("href", "")
        if "/canvas/" in href or "/list?" not in href:
            continue
        no = parse_qs(urlparse(href).query).get("title_no", [""])[0]
        if no in seen:
            continue
        seen.add(no)
        title = (a.select_one(".title, .subj, strong") or a).get_text(" ", strip=True)
        out.append({"title": title, "list_url": href.split("&")[0], "title_no": no,
                    "text": a.get_text(" ", strip=True)})
        if len(out) >= limit:
            break
    return out


def list_url_of(link_or_name: str) -> str:
    """A series list URL from a series link, an episode link, or a name."""
    s = link_or_name.strip()
    if "webtoons.com" in s:
        u = urlparse(s)
        no = parse_qs(u.query).get("title_no", [""])[0]
        if not no:
            raise SystemExit("That WEBTOON link has no title_no; open the series page and copy its link")
        parts = [p for p in u.path.split("/") if p]          # en / genre / name / (list|episode-x/viewer)
        return f"{BASE}/{parts[0]}/{parts[1]}/{parts[2]}/list?title_no={no}"
    hits = search(s)
    # the site's search always returns something; only accept a real title match
    from rapidfuzz import fuzz
    scored = sorted(((fuzz.token_set_ratio(s.lower(), h["title"].lower()), h) for h in hits),
                    key=lambda t: -t[0])
    if not scored or scored[0][0] < 85:
        near = ", ".join(h["title"] for _, h in scored[:4]) or "nothing"
        raise SystemExit(f"'{s}' is not on the English WEBTOON site (closest: {near}). "
                         f"Paste the series link instead, or use manhwa.source: local.")
    return scored[0][1]["list_url"]


def series_info(list_url: str) -> dict:
    soup = BeautifulSoup(_get(list_url), "html.parser")
    title = (soup.select_one("meta[property='og:title']") or {}).get("content") or \
        (soup.select_one("h1.subj") or soup.select_one("h1")).get_text(strip=True)
    text = soup.get_text(" ", strip=True)
    status = "completed" if "COMPLETED" in text else "ongoing"
    genre = urlparse(list_url).path.split("/")[2]
    summary = (soup.select_one("p.summary") or soup.select_one("meta[property='og:description']"))
    summary = summary.get("content") if summary and summary.name == "meta" else (
        summary.get_text(" ", strip=True) if summary else "")
    author = ", ".join(a.get_text(" ", strip=True) for a in soup.select(".author_area a, .author"))[:120]
    return {"title": title, "status": status, "genre": genre, "summary": summary, "author": author}


def episode_list(list_url: str, max_pages: int = 200) -> list[dict]:
    """Every episode the web list shows, oldest first: [{episode_no, title, url, chapter}]."""
    eps: dict[int, dict] = {}
    page = 1
    while page <= max_pages:
        soup = BeautifulSoup(_get(f"{list_url}&page={page}"), "html.parser")
        items = soup.select("#_listUl li")
        new = 0
        for li in items:
            a = li.select_one("a")
            try:
                no = int(li.get("data-episode-no") or 0)
            except ValueError:
                continue
            if not a or not no or no in eps:
                continue
            title = (li.select_one(".subj span") or li.select_one(".subj") or a).get_text(" ", strip=True)
            eps[no] = {"episode_no": no, "title": title, "url": a.get("href")}
            new += 1
        if not new:          # past the last page the site repeats it, so nothing new: done
            break
        page += 1
        time.sleep(0.4)
    ordered = [eps[k] for k in sorted(eps)]
    ch = 0
    for e in ordered:
        if NOT_A_CHAPTER.search(e["title"]) and not re.search(r"\b(episode|ep\.?|chapter)\s*\d", e["title"], re.I):
            e["chapter"] = None              # notices etc. are listed but not narrated
        else:
            ch += 1
            e["chapter"] = ch
    return ordered


def cached_episode_list(list_url: str, cache: Path, max_age_h: float = 12) -> list[dict]:
    """The episode list, refreshed at most every max_age_h hours (new episodes come weekly)."""
    if cache.exists() and time.time() - cache.stat().st_mtime < max_age_h * 3600:
        data = json.loads(cache.read_text())
        if data.get("list_url") == list_url:
            return data["episodes"]
    eps = episode_list(list_url)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"list_url": list_url, "episodes": eps}, indent=1))
    return eps


def chapter_url(eps: list[dict], n: int) -> str:
    for e in eps:
        if e["chapter"] == n:
            return e["url"]
    have = max((e["chapter"] or 0) for e in eps) if eps else 0
    raise ChapterNotAvailable(n, have)


class ChapterNotAvailable(SystemExit):
    def __init__(self, n: int, have: int):
        super().__init__(f"Chapter {n} is not readable on the WEBTOON website (it has chapters 1-{have}). "
                         f"App-only or paid chapters are not downloaded: pick a series with its chapters free "
                         f"on the website (python -m recap add shows the count).")
        self.n, self.have = n, have


def series_block(link_or_name: str, slug: str | None = None, per_episode: int = 20) -> tuple[str, dict]:
    """YAML for a new `series:` entry, plus what was found (title, chapters, status)."""
    lu = list_url_of(link_or_name)
    info = series_info(lu)
    eps = episode_list(lu)
    chapters = sum(1 for e in eps if e["chapter"])
    slug = slug or re.sub(r"[^a-z0-9]+", "-", info["title"].lower()).strip("-")
    title = info["title"].replace('"', "'")
    yaml = f'''
  - slug: {slug}
    title: "{title}"
    aliases: []
    playlist_id: ""
    manhwa_chapters_per_episode: {min(per_episode, max(1, chapters))}
    novel_chapters_per_episode: 0
    start_manhwa_chapter: 1
    start_novel_chapter: 1
    manhwa:
      source: webtoon                  # chapters come from the official episode list
      list_url: "{lu}"
      image_selector: "#_imageList img"
      headers: {{Referer: "https://www.webtoons.com/"}}
      delay_seconds: 1.5
    novel:
      source: none                     # or local: workspace/{slug}/raw/novel/ch_0001.txt
    writer_notes: ""                   # character name spellings, terms, tone
'''
    return yaml, {"slug": slug, "list_url": lu, "chapters": chapters, "listed": len(eps), **info}
