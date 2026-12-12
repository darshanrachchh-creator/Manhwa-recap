"""Royalty-free background music, generated on the spot.

When assets/music/ has no tracks of your own, a soft cinematic ambient bed is
synthesised once (slow minor-key pad chords, a low drone and a gentle pulse)
and cached in assets/music/_generated/. It loops seamlessly, so one file
covers a video of any length. Drop your own tracks in assets/music/ to use
those instead.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

SR = 44100
# A minor progression: Am - F - C - G   (MIDI notes)
PROGRESSIONS = {
    "dark":   [[45, 57, 60, 64], [41, 53, 57, 60], [48, 55, 60, 64], [43, 55, 59, 62]],
    "epic":   [[38, 50, 53, 57], [46, 53, 58, 62], [41, 53, 57, 60], [45, 52, 57, 61]],
    "hopeful": [[48, 55, 60, 64], [43, 55, 59, 62], [45, 57, 60, 64], [41, 53, 57, 60]],
}


def _hz(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def _pad(freq: float, n: int, rng) -> np.ndarray:
    t = np.arange(n) / SR
    out = np.zeros(n)
    for det in (-0.07, 0.0, 0.06):                  # three detuned voices = warm chorus
        f = freq * 2 ** (det / 12)
        ph = rng.uniform(0, 2 * np.pi)
        out += np.sin(2 * np.pi * f * t + ph) + 0.25 * np.sin(4 * np.pi * f * t + ph) \
            + 0.08 * np.sin(6 * np.pi * f * t + ph)
    return out / 3


def generate_bed(out: Path, mood: str = "dark", bpm: float = 70, bars_per_chord: int = 4, seed: int = 3) -> Path:
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    base = PROGRESSIONS.get(mood, PROGRESSIONS["dark"])
    # the progression, then a re-voiced pass an octave-shifted inversion higher: ~2 min loop
    chords = base + [[c[0], *(n + 12 if k == 1 else n for k, n in enumerate(c[1:], 1))] for c in base]
    beat = 60 / bpm
    chord_len = int(SR * beat * 4 * bars_per_chord)
    total = chord_len * len(chords)
    mix = np.zeros((total, 2))
    fade = int(SR * 1.5)
    for i, chord in enumerate(chords):
        seg = np.zeros(chord_len + fade)
        for j, note in enumerate(chord):
            seg += _pad(_hz(note), chord_len + fade, rng) * (0.5 if j == 0 else 0.3)
        env = np.ones(chord_len + fade)
        env[:fade] = np.sin(np.linspace(0, np.pi / 2, fade)) ** 2
        env[-fade:] = np.cos(np.linspace(0, np.pi / 2, fade)) ** 2
        seg *= env
        start = i * chord_len
        idx = (np.arange(chord_len + fade) + start) % total          # wrap: seamless loop
        pan = 0.15 * np.sin(np.linspace(0, np.pi, chord_len + fade) + i)
        mix[idx, 0] += seg * (1 - pan)
        mix[idx, 1] += seg * (1 + pan)
    t = np.arange(total) / SR
    # sub drone on the root of the key and a soft heartbeat pulse
    root = _hz(chords[0][0] - 12)
    drone = 0.35 * np.sin(2 * np.pi * root * t) * (0.8 + 0.2 * np.sin(2 * np.pi * t / (total / SR)))
    pulse_env = np.exp(-((t % beat) / 0.12)) * 0.25
    pulse = np.sin(2 * np.pi * root * 2 * t) * pulse_env
    mix += (drone + pulse)[:, None]
    # slow breathing swell over the whole loop
    mix *= (0.85 + 0.15 * np.sin(2 * np.pi * t / (total / SR) * 2))[:, None]
    mix /= np.abs(mix).max() * 1.25
    raw = out.with_suffix(".raw.wav")
    import soundfile as sf
    sf.write(str(raw), mix.astype(np.float32), SR)
    # reverb + gentle low-pass so it sits behind the voice
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af",
                    "aecho=0.8:0.7:60|120|240:0.35|0.25|0.15,lowpass=f=5000,highpass=f=35,"
                    "loudnorm=I=-20:TP=-3", "-ar", "48000", str(out)], check=True)
    raw.unlink()
    return out


def pick_tracks(music_dir: Path, vcfg: dict) -> list[Path]:
    exts = (".mp3", ".wav", ".m4a", ".ogg", ".flac")
    own = sorted(p for p in music_dir.glob("*") if p.is_file() and p.suffix.lower() in exts)
    if own:
        return own
    if vcfg.get("music", "auto") == "auto":
        mood = vcfg.get("music_mood", "dark")
        return [generate_bed(music_dir / "_generated" / f"bed_{mood}.wav", mood)]
    return []
