"""Upload to YouTube with the YouTube Data API v3 (OAuth, resumable upload)."""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube"]


def get_service(client_secrets: Path, token_file: Path, interactive: bool = True):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        if not interactive:
            raise SystemExit("No valid YouTube token. Run:  python -m recap auth-youtube")
        if not client_secrets.exists():
            raise SystemExit(f"Missing {client_secrets}. See README: 'YouTube setup'.")
        flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets), SCOPES)
        creds = flow.run_local_server(port=0, open_browser=True)
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json())
    return build("youtube", "v3", credentials=creds)


def next_publish_time(hhmm: str) -> str | None:
    """Next occurrence of local HH:MM as an RFC3339 UTC timestamp."""
    if not hhmm:
        return None
    h, m = map(int, hhmm.split(":"))
    now = dt.datetime.now().astimezone()
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if t <= now + dt.timedelta(minutes=20):
        t += dt.timedelta(days=1)
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def upload_video(yt, video: Path, thumb: Path | None, meta: dict, ycfg: dict,
                 playlist_id: str = "", publish_at: str | None = None) -> str:
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    tags, seen = [], set()
    for t in list(meta.get("tags", [])) + list(ycfg.get("default_tags", [])):
        if t.lower() not in seen and sum(len(x) + 2 for x in tags) + len(t) < 480:
            tags.append(t)
            seen.add(t.lower())
    description = meta.get("description", "").strip()
    if ycfg.get("description_footer"):
        description += "\n\n" + ycfg["description_footer"].strip()

    status = {"privacyStatus": ycfg.get("privacy", "public"),
              "selfDeclaredMadeForKids": bool(ycfg.get("made_for_kids", False)),
              "containsSyntheticMedia": bool(ycfg.get("synthetic_media", False))}
    publish_at = publish_at or next_publish_time(ycfg.get("publish_time", ""))
    if publish_at:
        status["privacyStatus"] = "private"   # required by YouTube for scheduled videos
        status["publishAt"] = publish_at

    body = {"snippet": {"title": meta["title"][:100], "description": description[:4900],
                        "tags": tags, "categoryId": str(ycfg.get("category_id", "24"))},
            "status": status}
    media = MediaFileUpload(str(video), chunksize=16 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp, retries = None, 0
    while resp is None:
        try:
            st, resp = req.next_chunk()
            if st:
                print(f"    upload {int(st.progress() * 100)}%")
        except HttpError as e:
            if e.resp.status in (500, 502, 503, 504) and retries < 8:
                retries += 1
                time.sleep(2 ** retries)
                continue
            raise
    video_id = resp["id"]
    print(f"    uploaded: https://youtu.be/{video_id}" + (f" (scheduled {publish_at})" if publish_at else ""))

    if thumb and thumb.exists():
        try:
            yt.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(thumb))).execute()
        except HttpError as e:
            print(f"    thumbnail not set ({e.resp.status}): custom thumbnails need a verified channel")
    if playlist_id:
        yt.playlistItems().insert(part="snippet", body={"snippet": {
            "playlistId": playlist_id,
            "resourceId": {"kind": "youtube#video", "videoId": video_id}}}).execute()
    return video_id
