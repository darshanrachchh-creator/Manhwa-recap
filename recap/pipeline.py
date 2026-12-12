"""End-to-end episode pipeline: download -> slice -> script -> voice -> video -> thumbnail -> upload.

Every step writes its output to the episode folder and is skipped when that
output already exists, so a crashed run can simply be started again.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from . import render, scraper, seo, shorts, slicer, tts
from .config import load_state, root_path, save_state, series_paths
from .media import probe_duration, require_ffmpeg
from .thumbnail import make_thumbnail


def _log(msg: str) -> None:
    print(msg, flush=True)


def plan_episode(paths, series: dict, state: dict, episode: int | None = None) -> dict:
    """The chapters of the next episode (fixed once chosen, so reruns are stable)."""
    ep = episode or state["next_episode"]
    if episode and not (paths.episode(ep) / "plan.json").exists():
        raise SystemExit(f"Episode {ep} has never been planned; run `make` without --episode first")
    plan_file = paths.episode(ep) / "plan.json"
    if plan_file.exists():
        return json.loads(plan_file.read_text())
    m0, n0 = state["next_manhwa_chapter"], state["next_novel_chapter"]
    mk = int(series.get("manhwa_chapters_per_episode", 8))
    have = available_chapters(paths, series)
    if have is not None:
        if have < m0:
            raise SystemExit(f"[{series['slug']}] no new chapters yet: the source has 1-{have}, "
                             f"the next episode starts at {m0}")
        min_k = int(series.get("min_chapters_per_episode", 1))
        if have - m0 + 1 < min(mk, min_k):
            raise SystemExit(f"[{series['slug']}] waiting for more chapters ({have - m0 + 1} new)")
        mk = min(mk, have - m0 + 1)     # an ongoing series: recap what is out so far
    nk = int(series.get("novel_chapters_per_episode", 0))
    has_novel = (series.get("novel") or {}).get("source", "none") != "none"
    plan = {"episode": ep,
            "manhwa_chapters": list(range(m0, m0 + mk)),
            "novel_chapters": list(range(n0, n0 + nk)) if has_novel and nk > 0 else []}
    plan_file.parent.mkdir(parents=True, exist_ok=True)
    plan_file.write_text(json.dumps(plan, indent=2))
    return plan


def _webtoon_episodes(paths, mcfg: dict) -> list[dict]:
    from . import webtoon
    return webtoon.cached_episode_list(mcfg["list_url"], paths.base / "webtoon_episodes.json")


def available_chapters(paths, series: dict) -> int | None:
    """How many chapters the source has right now (None when unknown, e.g. a URL template)."""
    mcfg = series.get("manhwa") or {}
    src = mcfg.get("source", "web")
    if src == "webtoon":
        return max((e["chapter"] or 0) for e in _webtoon_episodes(paths, mcfg)) if mcfg.get("list_url") else None
    if src == "local" and paths.raw_manhwa.exists():
        nums = [int(d.name[3:]) for d in paths.raw_manhwa.glob("ch_*") if d.name[3:].isdigit()]
        n = 0
        while n + 1 in nums:                       # contiguous from chapter 1
            n += 1
        return n
    return None


def fetch_sources(paths, series: dict, plan: dict) -> None:
    mcfg = series.get("manhwa") or {}
    for n in plan["manhwa_chapters"]:
        d = paths.manhwa_chapter(n)
        src = mcfg.get("source", "web")
        if src in ("web", "webtoon"):
            _log(f"  download manhwa ch {n}")
            if src == "webtoon":
                from . import webtoon
                url = webtoon.chapter_url(_webtoon_episodes(paths, mcfg), n)
                count = scraper.download_manhwa_chapter(n, {**mcfg, "chapter_url": url}, d)
            else:
                count = scraper.download_manhwa_chapter(n, mcfg, d)
            _log(f"    {count} images")
        elif not d.exists():
            raise SystemExit(f"Missing local manhwa images: {d}")
    ncfg = series.get("novel") or {}
    for n in plan["novel_chapters"]:
        f = paths.novel_chapter(n)
        if ncfg.get("source") == "web":
            _log(f"  download novel ch {n}")
            scraper.download_novel_chapter(n, ncfg, f)
        elif not f.exists():
            raise SystemExit(f"Missing local novel text: {f}")


def slice_panels(paths, plan: dict) -> dict[int, list[Path]]:
    out = {}
    for n in plan["manhwa_chapters"]:
        count = slicer.slice_chapter(paths.manhwa_chapter(n), paths.panel_dir(n))
        out[n] = slicer.list_panels(paths.panel_dir(n))
        _log(f"  ch {n}: {count} panels")
    return out


def novel_slices(plan: dict) -> dict[int, list[int]]:
    """Map each manhwa chapter to the novel chapters that cover the same events.

    Novels usually run 2-3 chapters per manhwa chapter; the ratio comes from the
    configured ranges. One extra novel chapter on each side gives Claude slack
    when the adaptation does not line up exactly.
    """
    m, n = plan["manhwa_chapters"], plan["novel_chapters"]
    if not n:
        return {c: [] for c in m}
    out = {}
    for i, c in enumerate(m):
        lo = int(i * len(n) / len(m))
        hi = int((i + 1) * len(n) / len(m))
        out[c] = n[max(0, lo - 1):min(len(n), max(hi, lo + 1) + 1)]
    return out


def build_description(series: dict, plan: dict, meta: dict, ycfg: dict) -> str:
    tpl = ycfg.get("description_template") or (
        "Manhwa name: {series}\nChapter summary: {first} ~ {last}\n\n~  Channel Tags\n\n{tags}\n{hashtags}")
    tags = ", ".join(meta.get("tags", []))
    hashtags = " ".join("#" + t.replace(" ", "").lower() for t in (ycfg.get("hashtags") or
                        ["manhwa", "manhwarecap", "manhwasummary", "webtoon", "manhua"]))
    return tpl.format(series=series.get("title", series["slug"]), first=plan["manhwa_chapters"][0],
                      last=plan["manhwa_chapters"][-1], tags=tags, hashtags=hashtags).strip()


def chapter_syncs(cfg, paths, plan, panels) -> dict:
    """Panel <-> novel alignment per manhwa chapter (novelsync). {} when switched off."""
    ccfg = cfg.get("claude", {})
    want = ccfg.get("novel_sync", "auto")
    has_novel = bool(plan.get("novel_chapters"))
    # speech-bubble text goes to every writer (and the canon check): it is the dialogue verbatim,
    # so names and who-said-what come out right. novel_sync: false switches it off.
    if want is False:
        return {}
    from . import novelsync
    slices = novel_slices(plan) if has_novel else {}
    out = {}
    for ch in plan["manhwa_chapters"]:
        novel = "\n\n".join(paths.novel_chapter(n).read_text(encoding="utf-8") for n in slices.get(ch, []))
        d = paths.panels / f"ch_{ch:04d}"
        _log(f"  novel sync ch {ch}: reading speech bubbles" + (" and lining up the novel" if novel else ""))
        out[ch] = novelsync.sync_chapter(panels[ch], novel, d)
        if novel:
            _log(f"    {out[ch]['anchors']}/{len(panels[ch])} panels matched to the novel by their bubbles")
    return out


_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'])")


def beats_of(text: str, panel_nums: list[int], max_panels: int = 2) -> list[tuple[str, list[int]]]:
    """Keep the picture on the words whoever wrote the script: a line that spans more than
    max_panels panels is split into its sentences, and the sentences and panels are dealt out
    in order (each sentence over its own share of the panels)."""
    if len(panel_nums) <= max_panels:
        return [(text, panel_nums)]
    sents = [x for x in _SENT.split(text.strip()) if x]
    k = min(len(sents), len(panel_nums))
    if k <= 1:
        return [(text, panel_nums)]
    # sentences into k groups balanced by length, panels into k equal runs
    total = sum(len(x) for x in sents)
    groups, cur, acc = [], [], 0
    for i, x in enumerate(sents):
        cur.append(x)
        acc += len(x)
        left_groups = k - len(groups) - 1
        if left_groups and (acc >= total * (len(groups) + 1) / k or len(sents) - i - 1 == left_groups):
            groups.append(" ".join(cur))
            cur = []
    groups.append(" ".join(cur))
    groups = [g for g in groups if g]
    k = len(groups)
    runs = [panel_nums[round(i * len(panel_nums) / k):round((i + 1) * len(panel_nums) / k)] for i in range(k)]
    return list(zip(groups, runs))


class ScriptNeeded(SystemExit):
    """claude.mode: session — the script is written by a Claude session, not the API."""


def paths_of(cfg, series):
    return series_paths(cfg, series)


def write_brief(cfg, series, plan, panels, ep_dir: Path) -> Path:
    """Instructions + panel list for a Claude session (scheduled task or chat) to write script.json."""
    from .scriptwriter import SYSTEM
    wpc = int(cfg.get("claude", {}).get("words_per_chapter", 1200))
    lines = [f"# Script brief: {series.get('title', series['slug'])}, episode {plan['episode']}", "",
             "You are writing the narration for this episode. Look at every panel image listed below, in order,",
             "then write `script.json` in this folder. When it is saved, run the command at the bottom.", "",
             "## Style", "", SYSTEM.strip(), "",
             "## Length", "",
             f"About {wpc} words per chapter. Every panel should appear in some segment's `panels`, in story order.",
             "Each segment is 1-2 sentences about ONE panel (two only for a reaction or sound-effect panel",
             "of the same moment). That panel is on screen while the line is read: describe only what it shows.", "",
             "## script.json format", "", "```json",
             json.dumps({"meta": {"hook_beats": [
                                      {"chapter": plan["manhwa_chapters"][0], "panels": [5],
                                       "narration": "a cold open teaser beat about what this panel shows"},
                                      {"chapter": plan["manhwa_chapters"][0], "panels": [40],
                                       "narration": "8-14 beats, 120-170 words in all, raising questions, no spoilers "
                                                    "past the setup. The last ends with: To understand all this, "
                                                    "let's go back to the beginning."}],
                                  "title": "[underdog] CAPS keywords ..., under 60 characters, the series name is appended for search",
                                  "shorts_titles": ["Shorts title for the cold open, under 60 characters"],
                                  "shorts": [{"title": "title for a 35-55 s scene, under 60 characters",
                                              "segment": "0-based index in segments where that scene starts"}],
                                  "tags": ["series name", "manhwa recap", "..."],
                                  "thumbnail_chapter": plan["manhwa_chapters"][0], "thumbnail_panel": 1,
                                  "thumbnail_label_left": "BEFORE (2-3 CAPS words)",
                                  "thumbnail_label_right": "AFTER (2-3 CAPS words)", "thumbnail_text": ""},
                         "summary": "a few sentences: the story so far, for the next episode",
                         "segments": [{"chapter": plan["manhwa_chapters"][0], "narration": "...", "panels": [1, 2]}]},
                        indent=2), "```", "",
             "`panels` numbers are 1-based within that chapter.", "", "## Panels", ""]
    syncs = chapter_syncs(cfg, paths_of(cfg, series), plan, panels)
    if syncs:
        lines += ["Each panel lists its speech-bubble text and, when the novel is available, the novel passage",
                  "it adapts (already lined up). Use the novel for inner thoughts and explanations of exactly",
                  "these events, in your own words: never copy its sentences.", ""]
    for ch in plan["manhwa_chapters"]:
        lines.append(f"### Chapter {ch} ({len(panels[ch])} panels)")
        for i, pp in enumerate(panels[ch], 1):
            lines.append(f"{i}. {pp.resolve()}")
            if ch in syncs:
                sp = syncs[ch]["panels"][i - 1]
                if sp["ocr"]:
                    lines.append(f"   bubbles: {sp['ocr']}")
                if sp["novel"]:
                    lines.append(f"   novel: {sp['novel']}")
        lines.append("")
    cmd = f"python -m recap make --series {series['slug']} --episode {plan['episode']}"
    lines += ["## Before saving: canon check", "",
              "Re-read every line next to its panel and fix any line that:",
              "- states something the panels, their bubbles, earlier chapters or the novel do not show",
              "  (an invented event, time, place, motive, name, number, or who said or did what);",
              "- reveals something before the panel that shows it;",
              "- misspells a name, skill or term (copy them from the bubbles);",
              "- covers more than two panels (split it; one beat per panel keeps the picture on the words).",
              "", "## When script.json is saved", "", f"    {cmd}", ""]
    out = ep_dir / "SCRIPT_BRIEF.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def check_script(script: dict, panels: dict) -> dict:
    """Validate a hand- or session-written script and repair what is safe to repair."""
    meta = script.get("meta") or {}
    if meta.get("hook_beats") and not meta.get("hook"):
        meta["hook"] = " ".join(b.get("narration", "") for b in meta["hook_beats"])
    for k in ("hook", "title", "thumbnail_chapter", "thumbnail_panel"):
        if k not in meta:
            raise SystemExit(f"script.json: meta.{k} is missing")
    segs = []
    for s in script.get("segments", []):
        ch = s.get("chapter")
        if ch not in panels or not str(s.get("narration", "")).strip():
            continue
        s["panels"] = [p for p in s.get("panels", []) if isinstance(p, int) and 1 <= p <= len(panels[ch])] or [1]
        segs.append(s)
    if not segs:
        raise SystemExit("script.json has no usable segments")
    script["segments"] = segs
    meta.setdefault("tags", [])
    meta.setdefault("thumbnail_label_left", "")
    meta.setdefault("thumbnail_label_right", "")
    meta.setdefault("thumbnail_text", "")
    return script


def write_script(cfg, series, paths, plan, panels, ep_dir: Path, dry_run: bool) -> dict:
    script_file = ep_dir / "script.json"
    if script_file.exists():
        script = check_script(json.loads(script_file.read_text(encoding="utf-8")), panels)
        if "description" not in script["meta"]:
            script["meta"]["description"] = build_description(series, plan, script["meta"], cfg.get("youtube", {}))
            script_file.write_text(json.dumps(script, indent=2, ensure_ascii=False), encoding="utf-8")
        return script
    if not dry_run and cfg.get("claude", {}).get("mode", "api") == "session":
        brief = write_brief(cfg, series, plan, panels, ep_dir)
        raise ScriptNeeded(f"SCRIPT NEEDED: a Claude session should follow {brief} and write {script_file}, "
                           f"then run: python -m recap make --series {series['slug']} --episode {plan['episode']}")
    from .scriptwriter import ScriptWriter, offline_chapter_script

    slices = novel_slices(plan)
    partial_file = ep_dir / "script.partial.json"
    prog = json.loads(partial_file.read_text()) if partial_file.exists() else {"segments": [], "summary": ""}
    segments, summary = prog["segments"], prog["summary"]
    done = {s["chapter"] for s in segments}
    ccfg = cfg.get("claude", {})
    if dry_run:
        writer = None
    elif ccfg.get("mode", "api") == "ollama":
        from .scriptwriter import OllamaWriter
        writer = OllamaWriter(ccfg, series)
    else:
        writer = ScriptWriter(ccfg, series)
    syncs = {} if dry_run else chapter_syncs(cfg, paths, plan, panels)

    for i, ch in enumerate(plan["manhwa_chapters"]):
        if ch in done:
            continue
        _log(f"  writing chapter {ch} ({i + 1}/{len(plan['manhwa_chapters'])})")
        if dry_run:
            segs = offline_chapter_script(ch, panels[ch])
        else:
            novel = "\n\n".join(f"=== Novel chapter {n} ===\n{paths.novel_chapter(n).read_text(encoding='utf-8')}"
                                for n in slices[ch])
            recent = " ".join(s["narration"] for s in segments[-12:])
            segs, summary = writer.write_chapter(ch, panels[ch], novel, summary, recent, is_first=not segments,
                                                 sync=syncs.get(ch))
        segments += segs
        partial_file.write_text(json.dumps({"segments": segments, "summary": summary}, indent=1, ensure_ascii=False))

    # thumbnail candidates spread over the whole run
    allp = [(ch, i + 1, p) for ch in plan["manhwa_chapters"] for i, p in enumerate(panels[ch])]
    step = max(1, len(allp) // 30)
    cands = allp[::step][:30]
    if dry_run:
        meta = {"hook": "This is a dry run preview. To understand all this, let's go back to the beginning.",
                "title": f"{series.get('title')} (preview) - Manhwa Recap", "tags": ["preview"],
                "thumbnail_chapter": cands[0][0], "thumbnail_panel": cands[0][1],
                "thumbnail_label_left": "F-RANK", "thumbnail_label_right": "SS-RANK",
                "thumbnail_text": "DRY RUN"}
    else:
        _log("  writing cold open, title, tags and thumbnail plan")
        opening = " ".join(s["narration"] for s in segments[:40])
        meta = writer.write_meta(plan["manhwa_chapters"], summary, opening, cands)
    ch, p = meta["thumbnail_chapter"], meta["thumbnail_panel"]
    if ch not in panels or not 1 <= p <= len(panels[ch]):
        meta["thumbnail_chapter"], meta["thumbnail_panel"] = cands[0][0], cands[0][1]
    meta["description"] = build_description(series, plan, meta, cfg.get("youtube", {}))
    script = {"meta": meta, "summary": summary, "segments": segments}
    script_file.write_text(json.dumps(script, indent=2, ensure_ascii=False))
    partial_file.unlink(missing_ok=True)
    return script


def make_episode(cfg: dict, series: dict, dry_run: bool = False, episode: int | None = None) -> Path:
    """Build the next episode, or rebuild an existing one with episode=N
    (delete the files you want redone first, e.g. video.mp4 or script.json)."""
    require_ffmpeg()
    paths = series_paths(cfg, series)
    state = load_state(paths, series)
    plan = plan_episode(paths, series, state, episode)
    ep = plan["episode"]
    # previews live in their own folder so a real run never reuses placeholder output
    ep_dir = paths.episodes / f"preview_{ep:03d}" if dry_run else paths.episode(ep)
    ep_dir.mkdir(parents=True, exist_ok=True)
    video = ep_dir / "video.mp4"
    _log(f"[{series['slug']}] episode {ep}: manhwa ch {plan['manhwa_chapters'][0]}-"
         f"{plan['manhwa_chapters'][-1]}" + (f", novel ch {plan['novel_chapters'][0]}-"
                                              f"{plan['novel_chapters'][-1]}" if plan["novel_chapters"] else ""))

    _log("1/6 sources (download chapters)");    fetch_sources(paths, series, plan)
    _log("2/6 panels");     panels = slice_panels(paths, plan)
    _log("3/6 script");     script = write_script(cfg, series, paths, plan, panels, ep_dir, dry_run)
    meta = script["meta"]
    thumb_panel = panels[meta["thumbnail_chapter"]][meta["thumbnail_panel"] - 1]

    _log("4/6 narration")
    tcfg, vcfg = cfg.get("tts", {}), cfg.get("video", {})
    pause = float(tcfg.get("pause_between_lines", 0.25))
    # cold open plays over a fast montage of striking panels from across the whole run
    allp = [p for ch in plan["manhwa_chapters"] for p in panels[ch]]
    montage = [thumb_panel] + allp[len(allp) // 12::max(1, len(allp) // 12)][:11]
    # a hook written as beats (each sentence with the panel it describes) stays in sync;
    # an old-style single hook string plays over the montage
    beats = [b for b in (meta.get("hook_beats") or [])
             if b.get("chapter") in panels and b.get("panels")
             and all(1 <= p <= len(panels[b["chapter"]]) for p in b["panels"])]
    if beats:
        lines = [{"text": b["narration"], "hook": True,
                  "panels": [panels[b["chapter"]][p - 1] for p in b["panels"]]} for b in beats]
    else:
        lines = [{"text": meta["hook"], "hook": True, "panels": montage}]
    for j, s in enumerate(script["segments"]):
        for text, ps in beats_of(s["narration"], s["panels"]):
            lines.append({"text": text, "chapter": s["chapter"], "seg": j,
                          "panels": [panels[s["chapter"]][p - 1] for p in ps]})
    wavs = [ep_dir / "audio" / f"line_{i:04d}.wav" for i in range(len(lines))]
    from concurrent.futures import ThreadPoolExecutor
    workers = int(tcfg.get("parallel", 4))
    with ThreadPoolExecutor(max(1, workers)) as ex:
        futs = [ex.submit(tts.synth_line, ln["text"], w, tcfg, dry_run) for ln, w in zip(lines, wavs)]
        for i, (ln, f) in enumerate(zip(lines, futs)):
            ln["duration"] = f.result()
            if i % 50 == 0 or i == len(lines) - 1:
                _log(f"    voice line {i + 1}/{len(lines)}")
    outro = float(vcfg.get("outro_seconds", 0))
    if outro > 0:
        w = ep_dir / "audio" / "outro.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-t", str(outro),
                        "-i", "anullsrc=r=48000:cl=mono", str(w)], check=True)
        lines.append({"text": "", "panels": lines[-1]["panels"][-1:], "duration": probe_duration(w)})
        wavs.append(w)
    narration = ep_dir / "narration.flac"
    tts.concat_wavs(wavs, narration)
    _log(f"    narration length {probe_duration(narration) / 60:.1f} min")

    if not video.exists():
        _log("5/6 video")
        shots = render.build_timeline(lines, float(vcfg.get("min_seconds_per_panel", 1.6)), pause)
        clips = render.render_clips(shots, ep_dir / "clips", vcfg)
        render.write_ass(lines, pause, ep_dir / "subs.ass", vcfg)
        render.final_render(ep_dir, clips, narration, video, vcfg,
                            root_path(cfg, "assets/music"), root_path(cfg, "assets/fonts"))
    _log("6/6 thumbnail")
    thumb = ep_dir / "thumbnail.jpg"
    make_thumbnail(thumb_panel, meta, thumb, cfg.get("thumbnail", {}), root_path(cfg, "assets/fonts"))
    # search optimisation: series name in title/description/tags, chapter timestamps
    ycfg = cfg.get("youtube", {})
    upload_meta = {**meta,
                   "title": seo.seo_title(meta["title"], series, ycfg),
                   "tags": seo.seo_tags(meta.get("tags", []), series, ycfg),
                   "description": seo.seo_description(series, plan, meta, meta.get("description", ""),
                                                      seo.chapter_timestamps(lines))}
    (ep_dir / "metadata.json").write_text(json.dumps(upload_meta, indent=2, ensure_ascii=False))
    if not dry_run and cfg.get("shorts", {}).get("enabled", True):
        _log("   shorts")
        made = shorts.make_shorts(ep_dir, lines, wavs, upload_meta, series, cfg,
                                  root_path(cfg, "assets/music"), root_path(cfg, "assets/fonts"))
        _log(f"    {len(made)} shorts")

    # advance the series only once the episode is fully built
    if not dry_run:
        prev = state["episodes"].get(str(ep), {})
        state["episodes"][str(ep)] = {**prev, "status": prev.get("status", "rendered"), **plan}
        if episode:   # rebuilding an old episode does not move the series forward
            save_state(paths, state)
            _log(f"done: {video}")
            return ep_dir
        state["next_episode"] = ep + 1
        state["next_manhwa_chapter"] = plan["manhwa_chapters"][-1] + 1
        if plan["novel_chapters"]:
            state["next_novel_chapter"] = plan["novel_chapters"][-1] + 1
    save_state(paths, state)
    _log(f"done: {video}")
    return ep_dir


def upload_pending(cfg: dict, series: dict) -> None:
    from .uploader import get_service, upload_video
    ycfg = cfg.get("youtube", {})
    paths = series_paths(cfg, series)
    state = load_state(paths, series)
    pending = [k for k, v in sorted(state["episodes"].items(), key=lambda kv: int(kv[0]))
               if v["status"] == "rendered"]
    if not pending:
        _log("nothing to upload")
        return
    yt = get_service(root_path(cfg, ycfg["client_secrets"]), root_path(cfg, ycfg["token_file"]),
                     interactive=False)
    for k in pending:
        ep_dir = paths.episode(int(k))
        meta = json.loads((ep_dir / "metadata.json").read_text())
        _log(f"[{series['slug']}] uploading episode {k}: {meta['title']}")
        vid = upload_video(yt, ep_dir / "video.mp4", ep_dir / "thumbnail.jpg", meta, ycfg,
                           series.get("playlist_id", ""))
        state["episodes"][k].update(status="uploaded", video_id=vid)
        save_state(paths, state)
        upload_shorts(yt, cfg, ep_dir, vid)


def upload_shorts(yt, cfg: dict, ep_dir: Path, long_id: str) -> None:
    """One Short a day (shorts.every_hours), each pointing at the full episode."""
    import datetime as dt
    from .uploader import upload_video
    scfg, ycfg = cfg.get("shorts", {}), cfg.get("youtube", {})
    if not scfg.get("upload", True):
        return
    every = float(scfg.get("every_hours", 24))
    base = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=float(scfg.get("first_after_hours", 3)))
    for k, d in enumerate(sorted((ep_dir / "shorts").glob("short_*"))):
        mf = d / "metadata.json"
        info = json.loads(mf.read_text())
        if info.get("video_id") or not (d / "video.mp4").exists():
            continue
        info["description"] = info["description"].replace(
            "Full story on the channel:", f"Full recap: https://youtu.be/{long_id}\n")
        when = (base + dt.timedelta(hours=every * k)).strftime("%Y-%m-%dT%H:%M:%SZ")
        _log(f"  short {d.name} scheduled {when}")
        info["video_id"] = upload_video(yt, d / "video.mp4", None, info, {**ycfg, "description_footer": ""},
                                        publish_at=when)
        mf.write_text(json.dumps(info, indent=2, ensure_ascii=False))
