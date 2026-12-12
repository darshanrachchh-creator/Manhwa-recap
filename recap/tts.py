"""Narration audio.

engine: edge        free Microsoft neural voices (default)
engine: elevenlabs  paid, most natural; needs ELEVENLABS_API_KEY and tts.elevenlabs_voice_id
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import time
from pathlib import Path

import requests

from .media import probe_duration


async def _edge(text: str, voice: str, rate: str, pitch: str, out: Path) -> None:
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(str(out))


def _elevenlabs(text: str, cfg: dict, out: Path) -> None:
    key = os.environ.get("ELEVENLABS_API_KEY")
    voice = cfg.get("elevenlabs_voice_id")
    if not key or not voice:
        raise SystemExit("ElevenLabs needs the ELEVENLABS_API_KEY env var and tts.elevenlabs_voice_id")
    r = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
        params={"output_format": "mp3_44100_128"},
        headers={"xi-api-key": key, "Content-Type": "application/json"},
        json={"text": text, "model_id": cfg.get("elevenlabs_model", "eleven_multilingual_v2"),
              "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.25,
                                 "speed": float(cfg.get("elevenlabs_speed", 1.1))}},
        timeout=120)
    r.raise_for_status()
    out.write_bytes(r.content)


def synth_line(text: str, out_wav: Path, cfg: dict, dry_run: bool = False) -> float:
    """Mono 48 kHz WAV for one narration line (plus trailing pause). Returns seconds."""
    if out_wav.exists() and out_wav.stat().st_size > 1000:
        return probe_duration(out_wav)
    pause = float(cfg.get("pause_between_lines", 0.15))
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    if dry_run:
        secs = max(1.5, len(text.split()) / 3.4)   # ~200 wpm
        src = ["-f", "lavfi", "-t", f"{secs:.2f}", "-i", "anullsrc=r=48000:cl=mono"]
        mp3 = None
    else:
        mp3 = out_wav.with_suffix(".mp3")
        engine = cfg.get("engine", "edge")
        for attempt in range(5):
            try:
                if engine == "elevenlabs":
                    _elevenlabs(text, cfg, mp3)
                else:
                    asyncio.run(_edge(text, cfg.get("voice", "en-US-AndrewNeural"),
                                      cfg.get("rate", "+20%"), cfg.get("pitch", "+0Hz"), mp3))
                if mp3.exists() and mp3.stat().st_size > 500:
                    break
            except SystemExit:
                raise
            except Exception:
                if attempt == 4:
                    raise
            time.sleep(2 ** attempt)
        src = ["-i", str(mp3)]
    tmp = out_wav.with_suffix(".tmp.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *src,
                    "-af", f"apad=pad_dur={pause}", "-ar", "48000", "-ac", "1", str(tmp)], check=True)
    tmp.rename(out_wav)
    if mp3:
        mp3.unlink(missing_ok=True)
    return probe_duration(out_wav)


def concat_wavs(wavs: list[Path], out: Path) -> None:
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{w.resolve().as_posix()}'\n" for w in wavs))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c:a", "flac", str(out)], check=True)   # flac: no 4 GB WAV limit
    lst.unlink()
