"""YouTube search optimisation for each upload.

A new channel gets almost no browse or suggested traffic at first, so early views come from
search: people typing the manhwa's name plus "recap", "explained", "summary" or "spoilers".
That is why the series name (and its other names) goes into the title, the first line of the
description, the tags and the hashtags, and why every video gets chapter timestamps (they
show up as "key moments" in Google and YouTube search and raise watch time).
"""
from __future__ import annotations

import re


def fmt_ts(sec: float) -> str:
    s = int(sec)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def chapter_timestamps(lines: list[dict], max_marks: int = 60) -> str:
    """'0:00 Intro / 0:42 Chapter 1 / ...' from the narration timeline.

    lines[0] is the cold open; the rest carry their manhwa chapter number. YouTube needs at
    least 3 timestamps, the first at 0:00, each at least 10 s apart. A one-chapter episode is
    split into parts so it still gets chapters."""
    marks, t, last_ch = [(0.0, "Intro")], 0.0, None
    starts = []
    for ln in lines:
        ch = ln.get("chapter")
        if ch is not None and ch != last_ch:
            starts.append((t, ch))
            last_ch = ch
        t += ln.get("duration", 0)
    total = t
    if len(starts) >= 2:
        step = max(1, len(starts) // max_marks + (1 if len(starts) % max_marks else 0))
        marks += [(s, f"Chapter {c}") for s, c in starts[::step]]
    elif starts:
        s0, c = starts[0]
        marks.append((s0, f"Chapter {c}"))
        parts = max(0, min(4, int((total - s0) // 120)))     # a mark every 2+ minutes
        for i in range(1, parts):
            marks.append((s0 + (total - s0) * i / parts, f"Chapter {c} (part {i + 1})"))
    out, prev = [], -99.0
    for s, label in marks:
        if s - prev >= 10:
            out.append(f"{fmt_ts(s)} {label}")
            prev = s
    return "\n".join(out) if len(out) >= 3 else ""


def seo_title(title: str, series: dict, cfg: dict) -> str:
    """'<hook> - Manhwa Recap' -> '<hook> | <Series> Manhwa Recap' when it fits in 100 chars."""
    mode = cfg.get("title_series_name", True)
    name = series.get("short_title") or series.get("title", "")
    if not mode or not name or name.lower() in title.lower():
        return title[:100]
    base = re.sub(r"\s*[-|]\s*manhwa recap\s*$", "", title, flags=re.I).strip()
    short = re.sub(r"^(the|a)\s+", "", name, flags=re.I)
    for cand in (f"{base} | {name} Manhwa Recap", f"{base} | {name} Recap", f"{base} | {name}",
                 f"{base} | {short} Recap", f"{base} | {short}"):
        if len(cand) <= 100:
            return cand
    return title[:100]


def seo_tags(meta_tags: list[str], series: dict, ycfg: dict) -> list[str]:
    names = [series.get("title", "")] + list(series.get("aliases", []))
    names = [n for n in names if n]
    main = names[0] if names else ""
    tags = []
    for n in names:
        tags += [n, f"{n} recap", f"{n} manhwa"]
    if main:
        tags += [f"{main} explained", f"{main} summary", f"{main} manhwa recap", f"{main} webtoon",
                 f"{main} spoilers"]
    tags += list(meta_tags) + list(series.get("tags", [])) + list(ycfg.get("default_tags", []))
    out, seen, size = [], set(), 0
    for t in tags:
        t = re.sub(r"[<>\"]", "", t).strip()
        if t and t.lower() not in seen and size + len(t) + 3 < 490:
            out.append(t)
            seen.add(t.lower())
            size += len(t) + 3
    return out


def seo_description(series: dict, plan: dict, meta: dict, body: str, timestamps: str) -> str:
    """First 2 lines are what search results show: name the series and say what the video is."""
    name = series.get("title", series["slug"])
    first, last = plan["manhwa_chapters"][0], plan["manhwa_chapters"][-1]
    chs = f"chapter {first}" if first == last else f"chapters {first} to {last}"
    hook = re.split(r"(?<=[.!?])\s", meta.get("hook", "").strip())
    teaser = " ".join(hook[:2]).strip()
    aka = series.get("aliases") or []
    parts = [f"{name} manhwa recap, {chs}. {teaser}".strip()]
    if aka:
        parts.append("Also known as: " + ", ".join(aka))
    if timestamps:
        parts.append("Chapters\n" + timestamps)
    parts.append(body.strip())
    return "\n\n".join(p for p in parts if p)
