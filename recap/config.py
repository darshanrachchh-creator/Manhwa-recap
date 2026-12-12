"""Config loading and per-series paths/state."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import yaml


# Visual presets. Anything set under `video:` in config.yaml overrides these.
STYLE_PRESETS = {
    # long-form recap channel look: panel at full height over a smeared blur of itself,
    # no on-screen text, clean image (no grain/leaks), fast to render
    "channel": {"background": "stretch", "panel_fill": 1.0, "scroll_width": 0.42,
                "burn_subtitles": False, "fx": {"enabled": False}},
    # atmospheric trailer look: subtitles, colour grade, light leaks, sparkles, vignette, grain
    "cinematic": {"background": "cover", "panel_fill": 0.92, "scroll_width": 0.42,
                  "burn_subtitles": True, "fx": {"enabled": True}},
}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(path: str | Path) -> dict:
    path = Path(path)
    if not path.exists():
        raise SystemExit(f"Config not found: {path}. Copy config.example.yaml to config.yaml first.")
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cfg["_root"] = str(path.resolve().parent)
    style = cfg.get("style", "channel")
    if style not in STYLE_PRESETS:
        raise SystemExit(f"Unknown style '{style}'. Use one of: {', '.join(STYLE_PRESETS)}")
    cfg["video"] = _merge(STYLE_PRESETS[style], cfg.get("video") or {})
    return cfg


def get_series(cfg: dict, slug: str | None) -> dict:
    series = cfg.get("series") or []
    if not series:
        raise SystemExit("No series defined in config.yaml")
    if slug is None:
        return series[0]
    for s in series:
        if s["slug"] == slug:
            return s
    raise SystemExit(f"Series '{slug}' not in config. Known: {[s['slug'] for s in series]}")


def root_path(cfg: dict, p: str) -> Path:
    p = Path(p)
    return p if p.is_absolute() else Path(cfg["_root"]) / p


@dataclass
class SeriesPaths:
    base: Path

    @property
    def raw_manhwa(self) -> Path:
        return self.base / "raw" / "manhwa"

    @property
    def raw_novel(self) -> Path:
        return self.base / "raw" / "novel"

    @property
    def panels(self) -> Path:
        return self.base / "panels"

    @property
    def episodes(self) -> Path:
        return self.base / "episodes"

    @property
    def state_file(self) -> Path:
        return self.base / "state.json"

    def manhwa_chapter(self, n: int) -> Path:
        return self.raw_manhwa / f"ch_{n:04d}"

    def novel_chapter(self, n: int) -> Path:
        return self.raw_novel / f"ch_{n:04d}.txt"

    def panel_dir(self, n: int) -> Path:
        return self.panels / f"ch_{n:04d}"

    def episode(self, n: int) -> Path:
        return self.episodes / f"ep_{n:03d}"


def series_paths(cfg: dict, series: dict) -> SeriesPaths:
    base = root_path(cfg, cfg.get("workspace", "workspace")) / series["slug"]
    base.mkdir(parents=True, exist_ok=True)
    return SeriesPaths(base)


def load_state(paths: SeriesPaths, series: dict) -> dict:
    if paths.state_file.exists():
        return json.loads(paths.state_file.read_text())
    return {
        "next_episode": 1,
        "next_manhwa_chapter": int(series.get("start_manhwa_chapter", 1)),
        "next_novel_chapter": int(series.get("start_novel_chapter", 1)),
        "episodes": {},
    }


def save_state(paths: SeriesPaths, state: dict) -> None:
    paths.state_file.write_text(json.dumps(state, indent=2))
