"""Turn narration + panels into the final 16:9 video with ffmpeg.

Each panel becomes a short clip: blurred, darkened copy of the panel filling the
background, and the panel itself in front with motion. Tall panels scroll
top-to-bottom; the rest slowly pan. Clips are concatenated, the narration and
optional background music are mixed in, and subtitles are burned on top.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter


def _even(x: float) -> int:
    return max(2, int(round(x / 2)) * 2)


# ---------------------------------------------------------------- timeline
def build_timeline(lines: list[dict], min_sec: float, pause: float) -> list[dict]:
    """lines: [{'duration': s, 'panels': [Path,...]}] -> [{'panel': Path, 'dur': s}]

    Every panel a line names is shown while that line is spoken, in order, and none is ever
    dropped: the script decides what is on screen, the renderer only times it. A line's time is
    split evenly (or by optional per-panel 'weights'), so keep lines to one or two panels: one
    beat per panel is what makes the picture match the words."""
    shots = []
    for ln in lines:
        d = ln["duration"]
        panels = ln["panels"] or ([shots[-1]["panel"]] if shots else [])
        if not panels:
            continue
        weights = ln.get("weights") or [1.0] * len(panels)
        tot = sum(weights)
        for p, wt in zip(panels, weights):
            shots.append({"panel": p, "dur": d * wt / tot})
    # merge consecutive shots of the same panel
    merged: list[dict] = []
    for s in shots:
        if merged and merged[-1]["panel"] == s["panel"]:
            merged[-1]["dur"] += s["dur"]
        else:
            merged.append(dict(s))
    return merged


def frames_for(shots: list[dict], fps: int) -> list[int]:
    """Frame counts from cumulative time so rounding never drifts from the audio."""
    out, t, done = [], 0.0, 0
    for s in shots:
        t += s["dur"]
        end = round(t * fps)
        out.append(max(1, end - done))
        done += out[-1]
    return out


# ---------------------------------------------------------------- clips
def _background(panel: Path, out: Path, W: int, H: int, style: str = "stretch") -> None:
    """Full-frame background made from the panel itself.

    stretch: the panel squashed to 16:9 and smeared with heavy blur (the look used by the
             big recap channels: colours of the panel spill to the edges)
    cover:   the panel scaled to cover the frame, blurred and darkened
    """
    im = Image.open(panel).convert("RGB")
    if style == "stretch":
        top = int(im.height * 0.15)
        im = im.crop((0, top, im.width, max(top + 2, int(im.height * 0.85))))
        im = im.resize((W // 16, H // 16), Image.BILINEAR).filter(ImageFilter.GaussianBlur(2.2))
        im = im.resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(6))
        ImageEnhance.Brightness(ImageEnhance.Color(im).enhance(1.15)).enhance(0.8).save(out, quality=90)
        return
    scale = max(W / im.width, H / im.height)
    im = im.resize((math.ceil(im.width * scale), math.ceil(im.height * scale)), Image.BILINEAR)
    left, top = (im.width - W) // 2, max(0, int((im.height - H) * 0.3))
    im = im.crop((left, top, left + W, top + H))
    im = im.resize((W // 4, H // 4)).filter(ImageFilter.GaussianBlur(8)).resize((W, H), Image.BILINEAR)
    ImageEnhance.Brightness(im).enhance(0.45).save(out, quality=90)


def _fg_filter(pw: int, ph: int, W: int, H: int, D: float, variant: int,
               fill: float = 1.0, scroll_w: float = 0.42) -> str:
    s_fit = min(fill * W / pw, fill * H / ph)
    fit_w = pw * s_fit
    if fit_w < 0.33 * W:
        # tall panel: fixed width, full-height window, eased vertical scroll
        sw = _even(scroll_w * W)
        sh = _even(ph * sw / pw)
        if sh > H:
            ease = f"(1-cos(PI*min(t/{D:.3f},1)))/2"
            return (f"[1:v]scale={sw}:{sh}:flags=lanczos,"
                    f"crop={sw}:{H}:0:'(ih-oh)*{ease}'[fg]")
    FW, FH = _even(fit_w), _even(ph * s_fit)
    FW2, FH2 = _even(FW * 1.08), _even(FH * 1.08)
    dx, dy = FW2 - FW, FH2 - FH
    p = f"min(t/{D:.3f},1)"
    x, y = [(f"{dx}*{p}", f"{dy // 2}"), (f"{dx}*(1-{p})", f"{dy // 2}"),
            (f"{dx // 2}", f"{dy}*{p}"), (f"{dx // 2}", f"{dy}*(1-{p})")][variant % 4]
    return f"[1:v]scale={FW2}:{FH2}:flags=lanczos,crop={FW}:{FH}:'{x}':'{y}'[fg]"


def render_clip(panel: Path, frames: int, out: Path, vcfg: dict, variant: int) -> None:
    # reuse a clip only if it was made from the same panel, length and look
    key = hashlib.sha1(json.dumps([str(panel), frames, variant, vcfg], sort_keys=True,
                                  default=str).encode()).hexdigest()
    stamp = out.with_suffix(".key")
    if out.exists() and out.stat().st_size > 1000 and stamp.exists() and stamp.read_text() == key:
        return
    W, H, fps = int(vcfg.get("width", 1920)), int(vcfg.get("height", 1080)), int(vcfg.get("fps", 30))
    bg = out.with_suffix(".bg.jpg")
    _background(panel, bg, W, H, vcfg.get("background", "stretch"))
    pw, ph = Image.open(panel).size
    D = frames / fps
    fg = _fg_filter(pw, ph, W, H, D, variant, float(vcfg.get("panel_fill", 1.0)),
                    float(vcfg.get("scroll_width", 0.42)))
    graph = f"{fg};[0:v][fg]overlay=x=(W-w)/2:y=(H-h)/2,format=yuv420p[v]"
    tmp = out.with_suffix(".tmp.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                    "-loop", "1", "-framerate", str(fps), "-i", str(bg),
                    "-loop", "1", "-framerate", str(fps), "-i", str(panel),
                    "-filter_complex", graph, "-map", "[v]", "-frames:v", str(frames),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", str(vcfg.get("clip_crf", 17)), "-threads", "2",
                    "-r", str(fps), "-pix_fmt", "yuv420p", str(tmp)], check=True)
    tmp.rename(out)
    bg.unlink(missing_ok=True)
    stamp.write_text(key)


def render_clips(shots: list[dict], clip_dir: Path, vcfg: dict) -> list[Path]:
    clip_dir.mkdir(parents=True, exist_ok=True)
    fps = int(vcfg.get("fps", 30))
    counts = frames_for(shots, fps)
    paths = [clip_dir / f"c_{i:04d}.mp4" for i in range(len(shots))]
    workers = max(1, (os.cpu_count() or 2) // 2)
    with ThreadPoolExecutor(workers) as ex:
        futs = [ex.submit(render_clip, s["panel"], n, p, vcfg, i)
                for i, (s, n, p) in enumerate(zip(shots, counts, paths))]
        for i, f in enumerate(futs, 1):
            f.result()
            if i % 25 == 0 or i == len(futs):
                print(f"    clips {i}/{len(futs)}")
    return paths


# ---------------------------------------------------------------- subtitles
def _ass_time(t: float) -> str:
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def write_ass(lines: list[dict], pause: float, out: Path, vcfg: dict, words_per_chunk: int = 7) -> None:
    W, H = int(vcfg.get("width", 1920)), int(vcfg.get("height", 1080))
    font = vcfg.get("subtitle_font", "Arial Black")
    size = int(vcfg.get("subtitle_size", 64))
    margin_v = int(vcfg.get("subtitle_margin_v", 70))
    colour = vcfg.get("subtitle_colour", "&H00FFFFFF")
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},{colour},&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,2,120,120,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events, t = [], 0.0
    for ln in lines:
        speech = max(0.3, ln["duration"] - pause)
        words = ln["text"].split()
        chunks = [" ".join(words[i:i + words_per_chunk]) for i in range(0, len(words), words_per_chunk)]
        total_chars = sum(len(c) + 1 for c in chunks) or 1
        ct = t
        for c in chunks:
            d = speech * (len(c) + 1) / total_chars
            txt = c.replace("{", "(").replace("}", ")").replace("\n", " ")
            events.append(f"Dialogue: 0,{_ass_time(ct)},{_ass_time(ct + d)},Default,,0,0,0,,{txt}")
            ct += d
        t += ln["duration"]
    out.write_text(head + "\n".join(events) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- final mix
# Broadcast-style voice chain: cut rumble, a little chest warmth, presence for clarity,
# tame harsh "s" sounds, then even out the level so quiet words are not lost.
VOICE_MASTER = ("highpass=f=70,"
                "equalizer=f=180:t=q:w=1:g=2,"
                "equalizer=f=3200:t=q:w=1.2:g=2.5,"
                "equalizer=f=7000:t=q:w=2:g=-2,"
                "deesser=i=0.4,"
                "acompressor=threshold=0.1:ratio=3:attack=8:release=120:makeup=1.6,")
def final_render(ep_dir: Path, clips: list[Path], narration: Path, out: Path,
                 vcfg: dict, music_dir: Path, fonts_dir: Path) -> None:
    from . import fx

    W, H, fps = int(vcfg.get("width", 1920)), int(vcfg.get("height", 1080)), int(vcfg.get("fps", 30))
    lst = ep_dir / "clips.txt"
    lst.write_text("".join(f"file '{c.resolve().as_posix()}'\n" for c in clips))
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-stats",
           "-f", "concat", "-safe", "0", "-i", lst.name, "-i", str(narration.resolve())]
    n_inputs = 2
    graph = []
    vlabel = "0:v"

    # 1) cinematic FX pass (grade, light leaks, sparkles, vignette, grain)
    s = fx_cfg = fx.fx_settings(vcfg)
    if fx_cfg.get("enabled", True):
        overlay_idx = None
        if float(s.get("leaks", 0)) > 0:
            ov = fx.build_overlay(music_dir.parent / "fx" / f"overlay_{W}x{H}_{fps}_{s['seed']}_{s['sparkles']}.mp4",
                                  W, H, fps, s)
            cmd += ["-stream_loop", "-1", "-i", str(ov.resolve())]
            overlay_idx = n_inputs
            n_inputs += 1
        g, vlabel_raw = fx.video_filters("0:v", overlay_idx, W, H, s)
        graph.append(g)
        vlabel = f"[{vlabel_raw}]"

    # 2) subtitles on top, so they are not graded or grained
    if vcfg.get("burn_subtitles", True) and (ep_dir / "subs.ass").exists():
        opt = "ass=subs.ass"
        try:
            rel = os.path.relpath(fonts_dir.resolve(), ep_dir.resolve()).replace("\\", "/")
            if any(fonts_dir.glob("*.[ot]tf")):
                opt += f":fontsdir={rel}"
        except ValueError:
            pass
        src = vlabel if vlabel.startswith("[") else f"[{vlabel}]"
        graph.append(f"{src}{opt}[v]")
        vlabel = "[v]"

    # 3) narration: voice mastering, then levelled to YouTube loudness (-14 LUFS, peaks
    #    under -1.5 dB); the music bed ducks under the voice and swells in the pauses
    from . import music
    tracks = music.pick_tracks(music_dir, vcfg)
    vol = float(vcfg.get("music_volume", 0.6))
    lufs = float(vcfg.get("loudness_lufs", -14))
    master = VOICE_MASTER if vcfg.get("voice_master", True) else ""
    graph.append(f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,{master}"
                 f"loudnorm=I={lufs}:TP=-1.5:LRA=11,aresample=48000[n]")
    if tracks and vol > 0:
        cmd += ["-stream_loop", "-1", "-i", str(random.choice(tracks).resolve())]
        m = n_inputs
        n_inputs += 1
        graph.append(f"[n]asplit=2[nv][sc];"
                     f"[{m}:a]volume={vol},aformat=sample_rates=48000:channel_layouts=stereo,"
                     f"afade=t=in:d=3[m];"
                     f"[m][sc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=900:makeup=1[md];"
                     f"[nv][md]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
                     f"alimiter=limit=0.89:level=false[a]")
        alabel = "[a]"
    else:
        alabel = "[n]"
    if graph:
        cmd += ["-filter_complex", ";".join(graph)]
    if vlabel == "0:v":
        # no FX and no burned subtitles: the clips are already final, so copy the video
        # stream instead of re-encoding (minutes instead of hours for a multi-hour video)
        vcodec = ["-c:v", "copy"]
    else:
        vcodec = ["-c:v", "libx264", "-preset", vcfg.get("preset", "medium"),
                  "-crf", str(vcfg.get("crf", 20)), "-pix_fmt", "yuv420p"]
    cmd += ["-map", vlabel, "-map", alabel, *vcodec,
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            "-shortest", str(out.resolve())]
    subprocess.run(cmd, check=True, cwd=ep_dir)
