"""Vertical Shorts cut from each episode, to pull subscribers to the long videos.

Shorts views do not count toward the 4,000 watch hours, but they are the fastest way for a
new channel to gain subscribers, and every Short links to the full recap. Each episode gives:
  short_01  the cold open (the hook), which is written to stop the scroll
  short_02+ 35-55 s story moments taken from across the episode
The voice lines are reused (no new TTS), the panels fill the width of a 1080x1920 frame,
with big burned captions since most Shorts are watched muted at first.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import render, tts


def _pick_runs(lines: list[dict], n: int, lo: float = 35, hi: float = 55) -> list[list[int]]:
    """n runs of consecutive story lines lasting lo-hi seconds, spread over the episode."""
    body = [i for i, ln in enumerate(lines) if not ln.get("hook")]
    if not body or n <= 0:
        return []
    runs, starts = [], [body[int(len(body) * (k + 0.5) / (n + 1))] for k in range(n)]
    for s in starts:
        run, t = [], 0.0
        for i in range(s, len(lines)):
            if t + lines[i]["duration"] > hi and t >= lo:
                break
            run.append(i)
            t += lines[i]["duration"]
            if t >= hi:
                break
        if t >= lo * 0.8:
            runs.append(run)
    return runs


def _run_from(lines: list[dict], start: int, lo: float = 35, hi: float = 55) -> list[int]:
    run, t = [], 0.0
    for i in range(start, len(lines)):
        if t + lines[i]["duration"] > hi and t >= lo:
            break
        run.append(i)
        t += lines[i]["duration"]
    return run


def make_shorts(ep_dir: Path, lines: list[dict], wavs: list[Path], meta: dict, series: dict,
                cfg: dict, music_dir: Path, fonts_dir: Path) -> list[Path]:
    scfg = cfg.get("shorts", {})
    if not scfg.get("enabled", True):
        return []
    vcfg = {**cfg.get("video", {}),
            "width": 1080, "height": 1920, "background": "cover", "panel_fill": 1.0,
            "scroll_width": 1.0, "burn_subtitles": True, "fx": {"enabled": False},
            "subtitle_size": int(scfg.get("subtitle_size", 84)),
            "subtitle_margin_v": 640, "subtitle_colour": "&H0000E6FF",   # yellow, above the Shorts UI
            "min_seconds_per_panel": 1.4,
            "preset": "veryfast", "crf": 21}
    pause = float(cfg.get("tts", {}).get("pause_between_lines", 0.15))
    out_dir = ep_dir / "shorts"
    out_dir.mkdir(exist_ok=True)
    runs = []
    hook = [i for i, ln in enumerate(lines) if ln.get("hook")] or [0]   # the cold open line(s)
    if lines and sum(lines[i]["duration"] for i in hook) <= 59:
        runs.append(hook)
    want = int(scfg.get("per_episode", 3)) - len(runs)
    picked = []   # scenes chosen by the script writer: meta.shorts = [{"title", "segment"}] (0-based segment)
    for sh in (meta.get("shorts") or [])[:want]:
        seg = int(sh.get("segment", -1))                  # first line of that script segment
        start = next((i for i, ln in enumerate(lines) if ln.get("seg") == seg), -1)
        if start >= 0:
            picked.append((_run_from(lines, start), sh.get("title", "")))
    runs += [r for r, _ in picked] + _pick_runs(lines, want - len(picked))
    chosen_titles = {tuple(r): t for r, t in picked}
    made = []
    name = series.get("short_title") or series.get("title", "")
    for k, run in enumerate(runs, 1):
        d = out_dir / f"short_{k:02d}"
        video = d / "video.mp4"
        if not video.exists():
            d.mkdir(exist_ok=True)
            sub = [dict(lines[i]) for i in run]
            if run == [0] and len(sub[0]["panels"]) > 8:   # old-style cold open montage: fewer, longer shots read better vertically
                sub[0]["panels"] = sub[0]["panels"][:8]
            tts.concat_wavs([wavs[i] for i in run], d / "narration.flac")
            shots = render.build_timeline(sub, vcfg["min_seconds_per_panel"], pause)
            clips = render.render_clips(shots, d / "clips", vcfg)
            render.write_ass(sub, pause, d / "subs.ass", vcfg, words_per_chunk=3)
            render.final_render(d, clips, d / "narration.flac", video, vcfg, music_dir, fonts_dir)
            shutil.rmtree(d / "clips", ignore_errors=True)
        first = lines[run[0]]["text"].split(". ")[0].strip().rstrip(".")
        given = list(meta.get("shorts_titles") or [])
        if run == hook and given and given[0]:
            first = given[0]                              # hook title
        elif chosen_titles.get(tuple(run)):
            first = chosen_titles[tuple(run)]             # title written for this exact scene
        title = (first if len(first) <= 70 else first[:67].rsplit(" ", 1)[0] + "...")
        info = {"title": f"{title} #manhwa #shorts"[:100],
                "description": f"{name} manhwa recap. Full story on the channel: {meta.get('title', '')}\n\n"
                               f"#manhwa #manhwarecap #webtoon #shorts",
                "tags": [name, f"{name} recap", "manhwa", "manhwa recap", "shorts"],
                "kind": "hook" if run == hook else "moment"}
        (d / "metadata.json").write_text(json.dumps(info, indent=2, ensure_ascii=False))
        made.append(video)
    return made
