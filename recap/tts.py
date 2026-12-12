"""Narration audio.

engine: edge        free Microsoft neural voices (needs internet)
engine: kokoro      free open-source neural voice that runs offline on your CPU
                    (model files, ~350 MB, are downloaded once into assets/models/)
engine: elevenlabs  paid, most natural; needs ELEVENLABS_API_KEY and tts.elevenlabs_voice_id
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import requests

from .media import probe_duration


async def _edge(text: str, voice: str, rate: str, pitch: str, out: Path) -> None:
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(str(out))


KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
_kokoro = None
_kokoro_lock = threading.Lock()


def _kokoro_engine(cfg: dict):
    global _kokoro
    if _kokoro is None:
        try:
            from kokoro_onnx import Kokoro
        except ImportError as e:
            raise SystemExit("tts.engine: kokoro needs  pip install kokoro-onnx soundfile") from e
        models = Path(cfg.get("kokoro_dir", "assets/models"))
        models.mkdir(parents=True, exist_ok=True)
        for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
            f = models / name
            if not f.exists():
                print(f"    downloading voice model {name} (one time)...", flush=True)
                with requests.get(KOKORO_URL + name, stream=True, timeout=600) as r:
                    r.raise_for_status()
                    tmp = f.with_suffix(".part")
                    with open(tmp, "wb") as fh:
                        for chunk in r.iter_content(1 << 20):
                            fh.write(chunk)
                    tmp.rename(f)
        _kokoro = Kokoro(str(models / "kokoro-v1.0.onnx"), str(models / "voices-v1.0.bin"))
    return _kokoro


def _kokoro_voice(k, spec: str):
    """'am_michael' or a blend such as 'am_michael*0.6 + am_fenrir*0.4'."""
    if "+" not in spec and "*" not in spec:
        return spec
    style, total = None, 0.0
    for part in spec.split("+"):
        name, _, w = part.strip().partition("*")
        w = float(w or 1)
        v = k.get_voice_style(name.strip()) * w
        style = v if style is None else style + v
        total += w
    return style / total


def _kokoro_tts(text: str, cfg: dict, out: Path) -> None:
    import soundfile as sf
    with _kokoro_lock:   # one synthesis at a time; onnxruntime already uses every core
        k = _kokoro_engine(cfg)
        audio, sr = k.create(text, voice=_kokoro_voice(k, cfg.get("kokoro_voice", "am_michael")),
                             speed=float(cfg.get("kokoro_speed", 1.2)), lang=cfg.get("kokoro_lang", "en-us"),
                             sentence_pause=float(cfg.get("sentence_pause", 0.3)),
                             clause_pause=float(cfg.get("clause_pause", 0.12)))
    sf.write(str(out), audio, sr)


# ---------------------------------------------------------------- text clean-up
_ABBR = {"Mr.": "Mister", "Mrs.": "Missus", "Dr.": "Doctor", "St.": "Saint", "vs.": "versus",
         "etc.": "et cetera", "e.g.": "for example", "i.e.": "that is", "&": " and ", "%": " percent",
         "MC": "M.C.", "OP": "overpowered"}


def normalize_text(text: str, cfg: dict) -> str:
    """Make a line easier to read aloud: abbreviations, numbers, names from tts.pronunciations."""
    import re
    t = " ".join(text.split())
    for a, b in {**_ABBR, **(cfg.get("pronunciations") or {})}.items():
        if re.match(r"^\w+$", a):
            t = re.sub(rf"\b{re.escape(a)}\b", b, t)
        else:
            t = t.replace(a, b)
    t = re.sub(r"(?<=\d),(?=\d{3})", "", t)                 # 3,000 -> 3000
    t = re.sub(r"\b(\d+)(st|nd|rd|th)\b", r"\1\2", t)
    t = re.sub(r"\s*(\.\.\.|…)\s*", "... ", t)               # ellipsis = dramatic pause
    t = re.sub(r"\s+[-–—]+\s+", ", ", t)                      # dashes read as a short pause
    # ALL-CAPS words (not acronyms of 1-3 letters) are spoken as words, not spelled out
    t = re.sub(r"\b[A-Z]{4,}\b", lambda m: m.group(0).capitalize(), t)
    return t.strip()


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
    # the cache is keyed by the words and voice settings, so an edited line is re-read
    key = hashlib.sha1(json.dumps([text, {k: v for k, v in sorted(cfg.items()) if k != "parallel"}],
                                  default=str).encode()).hexdigest()
    stamp = out_wav.with_suffix(".key")
    if out_wav.exists() and out_wav.stat().st_size > 1000 and stamp.exists() and stamp.read_text() == key:
        return probe_duration(out_wav)
    pause = float(cfg.get("pause_between_lines", 0.15))
    if text.rstrip().endswith(("?", "!", "...", "…")):
        pause += float(cfg.get("dramatic_pause", 0.2))   # let questions and reveals land
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    if dry_run:
        secs = max(1.5, len(text.split()) / 3.4)   # ~200 wpm
        src = ["-f", "lavfi", "-t", f"{secs:.2f}", "-i", "anullsrc=r=48000:cl=mono"]
        mp3 = None
    else:
        mp3 = out_wav.with_suffix(".mp3")
        engine = cfg.get("engine", "edge")
        text = normalize_text(text, cfg)
        for attempt in range(5):
            try:
                if engine == "elevenlabs":
                    _elevenlabs(text, cfg, mp3)
                elif engine == "kokoro":
                    mp3 = out_wav.with_suffix(".kokoro.wav")
                    _kokoro_tts(text, cfg, mp3)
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
    if not dry_run:
        stamp.write_text(key)
    return probe_duration(out_wav)


def concat_wavs(wavs: list[Path], out: Path) -> None:
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{w.resolve().as_posix()}'\n" for w in wavs))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c:a", "flac", str(out)], check=True)   # flac: no 4 GB WAV limit
    lst.unlink()
