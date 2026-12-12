"""Cinematic finishing pass: colour grade, animated light leaks, sparkles, vignette, film grain.

The light leaks and sparkles are drawn procedurally once into a seamless loop
(assets/fx/overlay_<seed>.mp4) and screen-blended over the whole video in the
final render, so they drift continuously across panel cuts. Grade, vignette and
grain are plain ffmpeg filters. Subtitles are burned after this pass so they
stay clean.
"""
from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

# prism-like leak colours: blue, teal/green, magenta-red, violet, warm orange
LEAK_COLORS = [(40, 110, 255), (20, 220, 170), (255, 40, 90), (150, 60, 255), (60, 200, 255), (255, 140, 40)]

DEFAULTS = {
    "enabled": True,
    "grade": True,          # cool shadows, warm highlights, a bit more contrast/saturation
    "leaks": 0.6,          # light-leak + sparkle overlay strength (0 = off)
    "sparkles": 70,         # number of drifting dust/sparkle particles in the overlay
    "vignette": 0.75,       # 0 = off, 1 = very heavy
    "grain": 9,             # film grain strength (0 = off, ~6-14 looks natural)
    "loop_seconds": 12,
    "seed": 7,
}


def fx_settings(vcfg: dict) -> dict:
    s = dict(DEFAULTS)
    s.update(vcfg.get("fx") or {})
    return s


def _leak_layer(t: float, L: float, w: int, h: int, rng_streaks: list) -> Image.Image:
    """Soft diagonal colour streaks at time t (periodic in L so the loop is seamless)."""
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img, "RGBA")
    diag = math.hypot(w, h)
    for st in rng_streaks:
        ph = 2 * math.pi * (t / L * st["speed"] + st["phase"])
        # position sweeps across the frame and back; brightness pulses
        pos = 0.5 + 0.65 * math.sin(ph)
        alpha = max(0.0, math.sin(ph * 0.5 + st["phase"] * 3)) ** 2.2
        if alpha < 0.02:
            continue
        ang = st["angle"]
        cx = w * pos
        cy = h * (0.5 + 0.35 * math.cos(ph * 0.7))
        half_w = st["width"] * w
        dx, dy = math.cos(ang), math.sin(ang)          # streak direction
        nx, ny = -dy, dx                               # streak normal
        pts = [(cx + dx * diag - nx * half_w, cy + dy * diag - ny * half_w),
               (cx + dx * diag + nx * half_w, cy + dy * diag + ny * half_w),
               (cx - dx * diag + nx * half_w, cy - dy * diag + ny * half_w),
               (cx - dx * diag - nx * half_w, cy - dy * diag - ny * half_w)]
        r, g, b = st["color"]
        d.polygon(pts, fill=(r, g, b, int(255 * alpha)))
    img = img.filter(ImageFilter.GaussianBlur(w / 24))
    return img.point(lambda v: min(255, int(v * 1.35)))   # punchier, still soft-edged


def build_overlay(out: Path, W: int, H: int, fps: int, s: dict) -> Path:
    """Render the seamless light-leak + sparkle loop (only once; cached)."""
    if out.exists() and out.stat().st_size > 10_000:
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(s["seed"])
    L = float(s["loop_seconds"])
    n = int(L * fps)
    lw, lh = 320, 180                         # leaks are very soft: draw small, upscale
    ow, oh = W // 2, H // 2                    # overlay resolution (upscaled in the final pass)
    streaks = [{"color": rng.choice(LEAK_COLORS), "angle": math.radians(rng.uniform(-60, -25)),
                "width": rng.uniform(0.035, 0.09), "speed": rng.choice([1, 1, 2]),
                "phase": rng.random()} for _ in range(6)]
    parts = [{"x": rng.random(), "y": rng.random(), "vx": rng.choice([-1, 1]) * rng.randint(0, 1),
              "vy": -rng.randint(1, 2), "size": rng.uniform(1.0, 2.6), "tw": rng.randint(1, 4),
              "ph": rng.random(), "warm": rng.random() < 0.4} for _ in range(int(s["sparkles"]))]

    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-s", f"{ow}x{oh}", "-r", str(fps), "-i", "-",
                             "-c:v", "libx264", "-preset", "veryfast", "-crf", "14",
                             "-pix_fmt", "yuv444p", str(out)], stdin=subprocess.PIPE)
    for i in range(n):
        t = i / fps
        leak = _leak_layer(t, L, lw, lh, streaks).resize((ow, oh), Image.BILINEAR)
        spark = Image.new("RGB", (ow, oh))
        sd = ImageDraw.Draw(spark)
        for p in parts:
            # integer velocities in loops-per-L keep motion seamless
            x = ((p["x"] + p["vx"] * t / L) % 1) * ow
            y = ((p["y"] + p["vy"] * t / L) % 1) * oh
            a = max(0.0, math.sin(2 * math.pi * (p["tw"] * t / L + p["ph"])))
            if a < 0.05:
                continue
            c = (255, 200, 140) if p["warm"] else (200, 225, 255)
            v = tuple(int(ch * a) for ch in c)
            r = p["size"] * (0.7 + 0.8 * a)
            halo = tuple(int(ch * 0.35) for ch in v)
            sd.ellipse((x - 3 * r, y - 3 * r, x + 3 * r, y + 3 * r), fill=halo)   # soft glow
            sd.ellipse((x - r, y - r, x + r, y + r), fill=v)                      # bright core
        spark = spark.filter(ImageFilter.GaussianBlur(1.2))
        frame = np.clip(np.asarray(leak, np.uint16) + np.asarray(spark, np.uint16), 0, 255).astype(np.uint8)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("failed to render FX overlay")
    return out


def video_filters(in_label: str, overlay_idx: int | None, W: int, H: int, s: dict) -> tuple[str, str]:
    """ffmpeg filtergraph for the finishing pass. Returns (graph, output_label)."""
    chain, cur = [], in_label
    pre = []
    if s.get("grade"):
        pre.append("eq=contrast=1.08:saturation=1.18:gamma=0.97,"
                   "colorbalance=rs=-0.06:gs=-0.01:bs=0.10:rh=0.07:gh=0.02:bh=-0.05")
    if pre:
        chain.append(f"[{cur}]{','.join(pre)}[fxg]")
        cur = "fxg"
    if overlay_idx is not None and float(s.get("leaks", 0)) > 0:
        op = min(1.0, float(s["leaks"]))
        chain.append(f"[{overlay_idx}:v]scale={W}:{H}:flags=bicubic,format=gbrp[fxo]")
        chain.append(f"[{cur}]format=gbrp[fxb]")
        chain.append(f"[fxb][fxo]blend=all_mode=screen:all_opacity={op}:shortest=1[fxl]")
        cur = "fxl"
    post = []
    vig = float(s.get("vignette", 0))
    if vig > 0:
        # angle PI/5 is ffmpeg's mild default; ~PI/2.6 is very heavy
        angle = math.pi / (5 - 2.4 * min(1.0, vig))
        post.append(f"vignette=angle={angle:.4f}")
    g = int(s.get("grain", 0))
    if g > 0:
        post.append(f"noise=c0s={g}:c0f=t+u:c1s={max(1, g // 3)}:c1f=t+u:c2s={max(1, g // 3)}:c2f=t+u")
    post.append("format=yuv420p")
    chain.append(f"[{cur}]{','.join(post)}[fxout]")
    return ";".join(chain), "fxout"
