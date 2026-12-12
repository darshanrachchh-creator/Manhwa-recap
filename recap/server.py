"""Worker HTTP API so n8n (or anything else) can drive the pipeline.

Jobs run one at a time in a background thread, each as a `python -m recap ...`
subprocess with its own log file, so a crash never takes the API down.

  GET  /health
  GET  /series                    progress of every series (state.json)
  POST /jobs   {"command": "run" | "make" | "upload", "series": "slug" | null, "dry_run": false}
  GET  /jobs                      recent jobs
  GET  /jobs/{id}                 status: queued | running | succeeded | needs_script | failed, plus log tail and results

Set WORKER_TOKEN to require "Authorization: Bearer <token>" on every call.
Run:  uvicorn recap.server:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from .config import load_config, load_state, series_paths

CONFIG = os.environ.get("RECAP_CONFIG", "config.yaml")
ROOT = Path(CONFIG).resolve().parent
JOBS_DIR = ROOT / "workspace" / "_jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Manhwa Recap Worker")
_jobs: dict[str, dict] = {}
_queue: "queue.Queue[str]" = queue.Queue()
_lock = threading.Lock()


def auth(authorization: str = Header(default="")) -> None:
    token = os.environ.get("WORKER_TOKEN", "")
    if token and authorization != f"Bearer {token}":
        raise HTTPException(401, "bad or missing bearer token")


class JobIn(BaseModel):
    command: str = "run"
    series: str | None = None
    dry_run: bool = False


def _series_status() -> list[dict]:
    cfg = load_config(CONFIG)
    out = []
    for s in cfg.get("series", []):
        st = load_state(series_paths(cfg, s), s)
        eps = []
        for k, v in sorted(st["episodes"].items(), key=lambda kv: int(kv[0])):
            ep_dir = series_paths(cfg, s).episode(int(k))
            meta_f = ep_dir / "metadata.json"
            title = json.loads(meta_f.read_text()).get("title") if meta_f.exists() else None
            eps.append({"episode": int(k), "status": v["status"], "title": title,
                        "chapters": [v["manhwa_chapters"][0], v["manhwa_chapters"][-1]],
                        "video_id": v.get("video_id"),
                        "url": f"https://youtu.be/{v['video_id']}" if v.get("video_id") else None,
                        "video_path": str(ep_dir / "video.mp4")})
        out.append({"slug": s["slug"], "title": s.get("title"), "next_episode": st["next_episode"],
                    "next_manhwa_chapter": st["next_manhwa_chapter"], "episodes": eps})
    return out


def _tail(path: Path, n: int = 40) -> str:
    if not path.exists():
        return ""
    lines = path.read_text(errors="replace").replace("\r", "\n").splitlines()
    return "\n".join([ln for ln in lines if not ln.startswith(("frame=", "size="))][-n:])


def _save(job: dict) -> None:
    (JOBS_DIR / f"{job['id']}.json").write_text(json.dumps(job, indent=2))


def _worker() -> None:
    while True:
        jid = _queue.get()
        job = _jobs[jid]
        cmd = [sys.executable, "-m", "recap", "--config", CONFIG, job["command"]]
        if job["series"]:
            cmd += ["--series", job["series"]]
        if job["dry_run"] and job["command"] == "make":
            cmd.append("--dry-run")
        log = JOBS_DIR / f"{jid}.log"
        job.update(status="running", started=time.time())
        _save(job)
        with open(log, "w") as fh:
            rc = subprocess.run(cmd, cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT).returncode
        job.update(status={0: "succeeded", 3: "needs_script"}.get(rc, "failed"), returncode=rc, finished=time.time())
        try:
            job["series_status"] = _series_status()
        except Exception as e:  # noqa: BLE001
            job["series_status_error"] = str(e)
        _save(job)


threading.Thread(target=_worker, daemon=True).start()


@app.get("/health")
def health() -> dict:
    return {"ok": True, "queued": _queue.qsize()}


@app.get("/series", dependencies=[Depends(auth)])
def series() -> list[dict]:
    return _series_status()


@app.post("/jobs", dependencies=[Depends(auth)])
def create_job(body: JobIn) -> dict:
    if body.command not in ("run", "make", "upload"):
        raise HTTPException(400, "command must be run, make or upload")
    with _lock:
        active = [j for j in _jobs.values() if j["status"] in ("queued", "running")
                  and j["command"] == body.command and j["series"] == body.series]
        if active:  # don't stack duplicate jobs when a schedule fires while one is still running
            return active[0]
        jid = uuid.uuid4().hex[:12]
        job = {"id": jid, "command": body.command, "series": body.series, "dry_run": body.dry_run,
               "status": "queued", "created": time.time()}
        _jobs[jid] = job
        _save(job)
        _queue.put(jid)
    return job


@app.get("/jobs", dependencies=[Depends(auth)])
def list_jobs() -> list[dict]:
    return sorted(_jobs.values(), key=lambda j: j["created"], reverse=True)[:50]


@app.get("/jobs/{jid}", dependencies=[Depends(auth)])
def get_job(jid: str) -> dict:
    job = _jobs.get(jid)
    if not job:
        f = JOBS_DIR / f"{jid}.json"
        if not f.exists():
            raise HTTPException(404, "no such job")
        job = json.loads(f.read_text())
    return {**job, "log_tail": _tail(JOBS_DIR / f"{jid}.log")}
