"""Line the novel up with the manhwa panels.

The webtoon adapts the novel, so most speech bubbles quote (or closely follow) the novel's
dialogue. Reading the bubbles with OCR and finding those lines in the novel tells us exactly
which novel passage each panel shows:

  1. OCR every panel (RapidOCR, offline and free, ~0.3 s a panel on a CPU).
  2. Split the novel into paragraphs ("units").
  3. Score every (panel, unit) pair by fuzzy match of the bubble text against the unit,
     ignoring spaces and punctuation, which OCR often gets wrong.
  4. Pick the best *in-order* path (dynamic programming), so one stray match cannot make the
     story jump backwards.
  5. Panels with no text, or no confident match, are placed between their neighbours.

Each panel then gets the novel passage that leads up to it. The script writer receives
"[Panel 14] novel: ..." so narration and panels stay in sync, and it retells the passage in its
own words (reading the novel verbatim would republish the author's text).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_ocr = None


def _engine():
    global _ocr
    if _ocr is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as e:
            raise SystemExit("novel sync needs:  pip install rapidocr-onnxruntime rapidfuzz") from e
        _ocr = RapidOCR()
    return _ocr


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


SFX = re.compile(r"^(dong|ding|bang|bbo|ggo|ha|huh|ugh|ah|oh|sigh|clap|tap|thud|whoosh|crack|boom)+$")


def ocr_panels(panels: list[Path], cache: Path) -> list[str]:
    """Bubble text per panel, cached in cache (json)."""
    done = json.loads(cache.read_text()) if cache.exists() else {}
    out = []
    for p in panels:
        if p.name not in done:
            res, _ = _engine()(str(p))
            words = [r[1] for r in (res or []) if float(r[2]) >= 0.6]
            done[p.name] = " ".join(w for w in words if not SFX.match(_norm(w)))
        out.append(done[p.name])
    cache.write_text(json.dumps(done, indent=0, ensure_ascii=False))
    return out


def split_units(text: str, max_words: int = 90) -> list[str]:
    units = []
    for para in re.split(r"\n\s*\n|\n", text):
        para = para.strip()
        if not para:
            continue
        words = para.split()
        if len(words) <= max_words:
            units.append(para)
            continue
        sents, cur = re.split(r"(?<=[.!?\"”])\s+", para), []
        for s in sents:
            cur.append(s)
            if sum(len(c.split()) for c in cur) >= max_words // 2:
                units.append(" ".join(cur))
                cur = []
        if cur:
            units.append(" ".join(cur))
    return units


def align(ocr: list[str], units: list[str], min_score: float = 72) -> list[dict]:
    """Monotonic panel -> unit alignment. Returns per panel {unit, score, anchor}."""
    from rapidfuzz import fuzz
    un = [_norm(u) for u in units]
    n, m = len(ocr), len(units)
    # candidate anchors: panels with enough bubble text
    cand = [i for i, t in enumerate(ocr) if len(_norm(t)) >= 10]
    S = {}
    for i in cand:
        q = _norm(ocr[i])
        row = [fuzz.partial_ratio(q, u) if len(u) >= len(q) * 0.5 else 0 for u in un]
        S[i] = row
    # DP over anchors: best[j] = best total score of a path whose last anchor sits at unit j
    NEG = -1e9
    best = [0.0] * m            # path that has not used any anchor yet can end "at" any unit
    back = []
    for i in cand:
        row = S[i]
        pref, arg = [], []
        run, run_j = NEG, -1
        for j in range(m):
            if best[j] > run:
                run, run_j = best[j], j
            pref.append(run)
            arg.append(run_j)
        new, choice = best[:], [None] * m      # default: skip this anchor
        for j in range(m):
            gain = row[j] - min_score
            if gain > 0 and pref[j] + gain > new[j]:
                new[j], choice[j] = pref[j] + gain, arg[j]
        back.append((i, choice))
        best = new
    # backtrack
    j = max(range(m), key=lambda k: best[k]) if m else 0
    matched = {}
    for i, choice in reversed(back):
        if choice[j] is not None and S[i][j] >= min_score:
            matched[i] = (j, S[i][j])
            j = choice[j]
    # fill: interpolate unanchored panels between anchors (story order)
    pos = [None] * n
    for i, (j, _) in matched.items():
        pos[i] = float(j)
    known = [i for i in range(n) if pos[i] is not None]
    if not known:
        for i in range(n):
            pos[i] = (i + 0.5) * m / max(1, n)
    else:
        first, last = known[0], known[-1]
        for i in range(first):
            pos[i] = pos[first] * (i + 1) / (first + 1)
        for i in range(last + 1, n):
            pos[i] = pos[last] + (m - 1 - pos[last]) * (i - last) / (n - last)
        for a, b in zip(known, known[1:]):
            for i in range(a + 1, b):
                pos[i] = pos[a] + (pos[b] - pos[a]) * (i - a) / (b - a)
    return [{"unit": round(pos[i], 2), "anchor": i in matched,
             "score": round(matched[i][1]) if i in matched else 0} for i in range(n)]


def sync_chapter(panels: list[Path], novel_text: str, cache_dir: Path) -> dict:
    """Panel -> novel passage map for one manhwa chapter, cached in cache_dir/novel_sync.json."""
    import hashlib
    out = cache_dir / "novel_sync.json"
    key = hashlib.sha1(novel_text.encode("utf-8")).hexdigest()[:12]
    if out.exists():
        old = json.loads(out.read_text())
        if old.get("novel_hash") == key and len(old["panels"]) == len(panels):
            return old
    ocr = ocr_panels(panels, cache_dir / "ocr.json")
    units = split_units(novel_text)
    if not units:   # no novel for this chapter: bubbles only
        al = [{"unit": 0, "anchor": False, "score": 0} for _ in panels]
        data = {"novel_hash": key,
                "panels": [{"panel": i + 1, "ocr": ocr[i], **al[i], "novel": ""} for i in range(len(panels))],
                "anchors": 0, "units": 0, "novel_span": [0, 0], "leftover": ""}
        out.write_text(json.dumps(data, indent=1, ensure_ascii=False))
        return data
    al = align(ocr, units)
    passages, prev = [], -1
    for a in al:
        end = int(round(a["unit"]))
        end = max(end, prev)
        passages.append(" ".join(units[prev + 1:end + 1]))
        prev = end
    anchors = sum(a["anchor"] for a in al)
    used_from = int(min((a["unit"] for a in al if a["anchor"]), default=0))
    used_to = int(max((a["unit"] for a in al if a["anchor"]), default=len(units) - 1))
    data = {"novel_hash": key,
            "panels": [{"panel": i + 1, "ocr": ocr[i], **al[i], "novel": passages[i]} for i in range(len(panels))],
            "anchors": anchors, "units": len(units), "novel_span": [used_from, used_to],
            "leftover": " ".join(units[prev + 1:])}
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    return data


def panel_prompt(sync: dict, idxs: list[int], max_chars: int = 1800) -> list[str]:
    """'[Panel n] bubbles / novel' text blocks for the writer, for the given 0-based panels."""
    blocks = []
    for i in idxs:
        p = sync["panels"][i]
        nov = p["novel"].strip()
        if len(nov) > max_chars:
            nov = nov[:max_chars].rsplit(" ", 1)[0] + " ..."
        txt = f"[Panel {i + 1}]"
        if p["ocr"]:
            txt += f"\nbubbles: {p['ocr']}"
        if nov:
            txt += f"\nnovel (events leading up to this panel): {nov}"
        blocks.append(txt)
    return blocks
