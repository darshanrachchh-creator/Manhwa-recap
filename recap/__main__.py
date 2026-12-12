"""Command line:  python -m recap <command> [--series SLUG] [--config config.yaml]"""
from __future__ import annotations

import argparse
import json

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
    p = sub.add_parser("status", help="show progress per series")
    p.add_argument("--series")

    a = ap.parse_args()
    cfg = load_config(a.config)

    if a.cmd == "auth-youtube":
        from .uploader import get_service
        y = cfg["youtube"]
        yt = get_service(root_path(cfg, y["client_secrets"]), root_path(cfg, y["token_file"]))
        ch = yt.channels().list(part="snippet", mine=True).execute()
        print("Authorized for channel:", ch["items"][0]["snippet"]["title"] if ch.get("items") else "(none)")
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


if __name__ == "__main__":
    main()
