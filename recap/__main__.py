"""Command line:  python -m recap <command> [--series SLUG] [--config config.yaml]"""
from __future__ import annotations

import argparse

from .config import get_series, load_config, load_state, root_path, series_paths


def main() -> None:
    ap = argparse.ArgumentParser(prog="recap", description="Automated manhwa recap channel")
    ap.add_argument("--config", default="config.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("make", help="build the next episode video (no upload)")
    p.add_argument("--series")
    p.add_argument("--dry-run", action="store_true",
                   help="placeholder narration + silent audio: check visuals without API costs")
    p.add_argument("--episode", type=int, help="rebuild this existing episode instead of making the next one")
    p = sub.add_parser("upload", help="upload rendered episodes that are not on YouTube yet")
    p.add_argument("--series")
    p = sub.add_parser("run", help="make the next episode and upload it (use this from cron)")
    p.add_argument("--series", help="default: every series in config")
    sub.add_parser("auth-youtube", help="one-time browser login to your YouTube channel")
    p = sub.add_parser("import", help="bring in chapters you have: folders of images, PDF, CBZ/ZIP or EPUB")
    p.add_argument("--series", required=True)
    p.add_argument("paths", nargs="+")
    p.add_argument("--start", type=int, help="number the chapters from here instead of from their names")
    p.add_argument("--overwrite", action="store_true")
    p = sub.add_parser("add", help="add a WEBTOON series by name or link, e.g. recap add \"doom breaker\"")
    p.add_argument("series_name_or_link")
    p.add_argument("--slug")
    p.add_argument("--chapters-per-episode", type=int, default=20)
    p.add_argument("--print", action="store_true", help="only print the config block")
    p = sub.add_parser("status", help="show progress per series")
    p.add_argument("--series")

    a = ap.parse_args()
    if a.cmd == "add":
        add_series(a)
        return
    cfg = load_config(a.config)

    if a.cmd == "auth-youtube":
        from .uploader import get_service
        y = cfg["youtube"]
        yt = get_service(root_path(cfg, y["client_secrets"]), root_path(cfg, y["token_file"]))
        ch = yt.channels().list(part="snippet", mine=True).execute()
        print("Authorized for channel:", ch["items"][0]["snippet"]["title"] if ch.get("items") else "(none)")
        return

    if a.cmd == "import":
        from pathlib import Path

        from .importer import import_chapters
        series = get_series(cfg, a.series)
        dest = series_paths(cfg, series).raw_manhwa
        done = import_chapters([Path(x) for x in a.paths], dest, a.start, a.overwrite)
        for n, name, pages in done:
            print(f"  chapter {n:>4}: {pages:>3} pages  <- {name}")
        if (series.get("manhwa") or {}).get("source") != "local":
            print(f"note: set manhwa.source: local for {series['slug']} in {a.config} to use these")
        return
    from .pipeline import ScriptNeeded, make_episode, upload_pending
    if a.cmd == "make":
        try:
            make_episode(cfg, get_series(cfg, a.series), dry_run=a.dry_run, episode=a.episode)
        except ScriptNeeded as e:
            print(e.code)
            raise SystemExit(3)
    elif a.cmd == "upload":
        upload_pending(cfg, get_series(cfg, a.series))
    elif a.cmd == "run":
        targets = [get_series(cfg, a.series)] if a.series else cfg["series"]
        waiting = []
        for s in targets:
            try:
                make_episode(cfg, s)
            except ScriptNeeded as e:
                print(e.code)
                waiting.append(s["slug"])
            if cfg.get("youtube", {}).get("enabled", True):
                upload_pending(cfg, s)
        if waiting:
            raise SystemExit(3)
    elif a.cmd == "status":
        targets = [get_series(cfg, a.series)] if a.series else cfg["series"]
        for s in targets:
            st = load_state(series_paths(cfg, s), s)
            print(f"{s['slug']}: next episode {st['next_episode']}, next manhwa ch "
                  f"{st['next_manhwa_chapter']}, next novel ch {st['next_novel_chapter']}")
            for k, v in sorted(st["episodes"].items(), key=lambda kv: int(kv[0])):
                print(f"  ep {k}: {v['status']}" + (f"  https://youtu.be/{v['video_id']}" if v.get("video_id") else ""))


def add_series(a) -> None:
    import re
    from pathlib import Path

    import yaml

    from .webtoon import series_block
    block, info = series_block(a.series_name_or_link, a.slug, a.chapters_per_episode)
    print(f"{info['title']} ({info['genre']}, {info['status']}): {info['chapters']} chapters readable "
          f"on the WEBTOON website\n  {info['list_url']}")
    if info["status"] == "completed" and info["chapters"] < 30:
        print("  note: completed series often keep only their first episodes on the website; the rest "
              "are app-only, and those are not downloaded. Pick a series with more free chapters.")
    path = Path(a.config)
    if a.print or not path.exists():
        print(block)
        return
    text = path.read_text(encoding="utf-8")
    cfg = yaml.safe_load(text) or {}
    if any(s.get("slug") == info["slug"] for s in cfg.get("series") or []):
        raise SystemExit(f"{path} already has a series with slug {info['slug']} (use --slug)")
    m = re.search(r"^series:[^\n]*\n", text, re.M)
    if not m or re.match(r"series:\s*\[\s*\]", m.group(0)):
        new = text.rstrip("\n") + ("\n" if m else "\nseries:\n") + block if not m else \
            text[:m.start()] + "series:\n" + block.lstrip("\n") + text[m.end():]
    else:
        nxt = re.search(r"^[A-Za-z_]+:", text[m.end():], re.M)     # the section after series:
        cut = m.end() + nxt.start() if nxt else len(text)
        new = text[:cut].rstrip("\n") + "\n" + block + ("\n" + text[cut:] if nxt else "")
    data = yaml.safe_load(new)
    if not any(s.get("slug") == info["slug"] for s in data.get("series") or []):
        print(f"could not place the block in {path}; paste this under series:\n{block}")
        return
    path.write_text(new, encoding="utf-8")
    print(f"added to {path} as '{info['slug']}'. Make the first episode with:\n"
          f"  python -m recap make --series {info['slug']}")


if __name__ == "__main__":
    main()
