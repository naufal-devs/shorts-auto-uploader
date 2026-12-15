"""Official YouTube Data API v3 Shorts Uploader & Conflict-Free Live Schedule Inspector.

Setup once:
  1. Download OAuth Desktop App JSON from Google Cloud Console -> save as:
       secrets/youtube_client_secret.json
  2. Authorize once in browser:
       python youtube_upload.py auth
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
from datetime import datetime, timedelta, timezone
from typing import Any

from dotenv import load_dotenv
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

HERE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(HERE, ".env"))

SECRETS_DIR = os.path.join(HERE, "secrets")
CLIENT_SECRET_PATH = os.path.join(SECRETS_DIR, "youtube_client_secret.json")
TOKEN_PATH = os.path.join(SECRETS_DIR, "youtube_token.json")

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def _parse_slots(raw: str) -> list[tuple[int, int]]:
    out = []
    for part in raw.split(","):
        part = part.strip()
        if ":" in part:
            hh, mm = part.split(":", 1)
            out.append((int(hh), int(mm)))
    return out or [(8, 45), (12, 15), (16, 45)]


TZ_OFFSET_HOURS = float(os.getenv("TIMEZONE_OFFSET_HOURS", "7"))
LOCAL_TZ = timezone(timedelta(hours=TZ_OFFSET_HOURS))
DAILY_SLOTS = _parse_slots(os.getenv("SLOTS_LOCAL", "08:45,12:15,16:45"))
MAX_PER_DAY = int(os.getenv("MAX_PER_DAY", "3"))
MIN_GAP_HOURS = float(os.getenv("MIN_GAP_HOURS", "3.5"))


def is_configured() -> tuple[bool, str]:
    if os.path.exists(TOKEN_PATH):
        return True, "YouTube OAuth token is ready."
    if os.path.exists(CLIENT_SECRET_PATH):
        return False, f"Client secret found ({CLIENT_SECRET_PATH}). Run once: python youtube_upload.py auth"
    return False, f"Missing Google OAuth Desktop JSON at: {CLIENT_SECRET_PATH}"


def get_credentials(interactive: bool = False) -> Credentials:
    os.makedirs(SECRETS_DIR, exist_ok=True)
    creds: Credentials | None = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(TOKEN_PATH, "w", encoding="utf-8") as f:
            f.write(creds.to_json())

    if not creds or not creds.valid:
        if not os.path.exists(CLIENT_SECRET_PATH):
            raise FileNotFoundError(
                f"OAuth JSON not found: {CLIENT_SECRET_PATH}\n"
                "Download OAuth Desktop App JSON from Google Cloud Console and save it there."
            )
        if not interactive:
            raise RuntimeError(
                "YouTube token missing or expired. Run once in browser: python youtube_upload.py auth"
            )
        flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_PATH, SCOPES)
        creds = flow.run_local_server(port=8766, open_browser=True)
        with open(TOKEN_PATH, "w", encoding="utf-8") as f:
            f.write(creds.to_json())
    return creds


def get_youtube_client(interactive: bool = False):
    creds = get_credentials(interactive=interactive)
    return build("youtube", "v3", credentials=creds)


def get_channel_info(youtube) -> dict[str, str]:
    resp = youtube.channels().list(part="snippet,contentDetails", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        return {"id": "", "title": "(Channel not found)", "uploads_playlist": ""}
    ch = items[0]
    return {
        "id": ch.get("id", ""),
        "title": ch.get("snippet", {}).get("title", ""),
        "uploads_playlist": ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads", ""),
    }


def _parse_iso_local(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(LOCAL_TZ)
    except Exception:
        return None


def norm_title(s: str) -> str:
    """Normalize title for duplicate checks (strips #shorts, emojis, punctuation, spaces)."""
    s = re.sub(r"#shorts\b", "", s, flags=re.IGNORECASE)
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def list_channel_videos(youtube, max_items: int = 120) -> dict[str, Any]:
    """Fetch recent & scheduled videos from the authenticated YouTube channel."""
    ch = get_channel_info(youtube)
    pl_id = ch.get("uploads_playlist", "")
    video_ids: list[str] = []
    seen: set[str] = set()
    page_token = None
    while pl_id and len(video_ids) < max_items:
        resp = youtube.playlistItems().list(
            part="contentDetails",
            playlistId=pl_id,
            maxResults=min(50, max_items - len(video_ids)),
            pageToken=page_token,
        ).execute()
        for it in resp.get("items", []):
            vid = it.get("contentDetails", {}).get("videoId")
            if vid and vid not in seen:
                seen.add(vid)
                video_ids.append(vid)
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    try:
        s_resp = youtube.search().list(part="id", forMine=True, type="video", maxResults=50, order="date").execute()
        for it in s_resp.get("items", []):
            vid = it.get("id", {}).get("videoId")
            if vid and vid not in seen:
                seen.add(vid)
                video_ids.append(vid)
    except Exception:
        pass

    now_local = datetime.now(LOCAL_TZ)
    videos: list[dict[str, Any]] = []
    for i in range(0, len(video_ids), 50):
        batch = video_ids[i : i + 50]
        vr = youtube.videos().list(part="snippet,status", id=",".join(batch)).execute()
        for v in vr.get("items", []):
            sn = v.get("snippet", {})
            st = v.get("status", {})
            privacy = st.get("privacyStatus", "")
            sched_dt = _parse_iso_local(st.get("publishAt"))
            pub_dt = _parse_iso_local(sn.get("publishedAt"))
            eff_dt = sched_dt if sched_dt else pub_dt
            videos.append({
                "video_id": v["id"],
                "title": sn.get("title", ""),
                "norm_title": norm_title(sn.get("title", "")),
                "privacy": privacy,
                "publishAt": sched_dt.isoformat(timespec="minutes") if sched_dt else None,
                "publishedAt": pub_dt.isoformat(timespec="minutes") if pub_dt else None,
                "effective_date": eff_dt.strftime("%Y-%m-%d") if eff_dt else None,
                "effective_time": eff_dt.strftime("%H:%M") if eff_dt else None,
                "is_scheduled": bool(sched_dt and sched_dt > now_local),
                "url": f"https://www.youtube.com/shorts/{v['id']}",
            })

    scheduled = [v for v in videos if v["is_scheduled"]]
    scheduled.sort(key=lambda x: x["publishAt"] or "")
    return {
        "channel": ch,
        "now": now_local.isoformat(timespec="minutes"),
        "total_checked": len(videos),
        "scheduled": scheduled,
        "videos": videos,
    }


def build_occupied_map(videos: list[dict[str, Any]]) -> dict[str, list[datetime]]:
    """Map YYYY-MM-DD -> sorted list of datetimes already scheduled/published today or in the future."""
    today_str = datetime.now(LOCAL_TZ).strftime("%Y-%m-%d")
    occupied: dict[str, list[datetime]] = {}
    for v in videos:
        dt = _parse_iso_local(v.get("publishAt") or v.get("publishedAt"))
        if not dt:
            continue
        dkey = dt.strftime("%Y-%m-%d")
        if dkey >= today_str:
            occupied.setdefault(dkey, []).append(dt)
    for dkey in occupied:
        occupied[dkey].sort()
    return occupied


def find_next_open_slots(
    count: int,
    occupied: dict[str, list[datetime]],
    slots: list[tuple[int, int]] | None = None,
    max_per_day: int = MAX_PER_DAY,
    min_gap_hours: float = MIN_GAP_HOURS,
    start_date: str | None = None,
) -> list[datetime]:
    """Find `count` conflict-free publish timestamps respecting daily caps and spacing."""
    slot_list = slots or DAILY_SLOTS
    now_local = datetime.now(LOCAL_TZ)
    min_start = now_local + timedelta(minutes=25)
    cur_day = (
        datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=LOCAL_TZ)
        if start_date
        else now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    )

    occ_copy: dict[str, list[datetime]] = {k: list(v) for k, v in occupied.items()}
    picked: list[datetime] = []

    for day_offset in range(60):
        if len(picked) >= count:
            break
        d = cur_day + timedelta(days=day_offset)
        dkey = d.strftime("%Y-%m-%d")
        day_events = occ_copy.setdefault(dkey, [])
        if len(day_events) >= max_per_day:
            continue

        for hh, mm in slot_list:
            if len(picked) >= count or len(day_events) >= max_per_day:
                break
            cand = d.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if cand < min_start:
                continue
            if any(abs((cand - ex).total_seconds()) < min_gap_hours * 3600 for ex in day_events):
                continue
            picked.append(cand)
            day_events.append(cand)
            day_events.sort()
    return picked


def format_shorts_title(title: str) -> str:
    clean = " ".join(title.strip().split())
    if "#shorts" not in clean.lower() and len(clean) <= 91:
        clean = f"{clean} #Shorts"
    if len(clean) > 100:
        clean = clean[:97].rstrip() + "..."
    return clean


def upload_to_youtube(
    video_path: str,
    title: str,
    description: str,
    tags: list[str] | None = None,
    privacy: str = "private",
    publish_at: str | None = None,
    category_id: str | None = None,
    language: str | None = None,
    contains_synthetic_media: bool = False,
    dry_run: bool = False,
    youtube_client=None,
) -> dict[str, Any]:
    if not os.path.isfile(video_path):
        raise FileNotFoundError(f"Video file not found: {video_path}")

    yt_title = format_shorts_title(title)
    if "#shorts" not in description.lower():
        description = f"{description.rstrip()}\n\n#Shorts"

    status_obj: dict[str, Any] = {
        "privacyStatus": "private" if publish_at else privacy,
        "selfDeclaredMadeForKids": False,
    }
    if publish_at:
        status_obj["publishAt"] = publish_at
    if contains_synthetic_media:
        status_obj["containsSyntheticMedia"] = True

    default_tags = [t.strip() for t in os.getenv("DEFAULT_TAGS", "Shorts,Education,Facts").split(",") if t.strip()]
    lang = language or os.getenv("DEFAULT_LANGUAGE", "en")
    body = {
        "snippet": {
            "title": yt_title,
            "description": description[:4950],
            "tags": (tags or default_tags)[:20],
            "categoryId": category_id or os.getenv("DEFAULT_CATEGORY_ID", "27"),
            "defaultLanguage": lang,
            "defaultAudioLanguage": lang,
        },
        "status": status_obj,
    }

    if dry_run:
        ok_cfg, msg = is_configured()
        return {
            "platform": "youtube",
            "dry_run": True,
            "configured": ok_cfg,
            "config_note": msg,
            "video_path": video_path,
            "payload": body,
        }

    youtube = youtube_client or get_youtube_client(interactive=False)
    ch = get_channel_info(youtube)

    media = MediaFileUpload(video_path, mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = req.next_chunk()
        if status:
            print(f"[youtube] upload {int(status.progress() * 100)}%...", file=sys.stderr, flush=True)

    vid_id = response["id"]
    return {
        "platform": "youtube",
        "ok": True,
        "video_id": vid_id,
        "url": f"https://www.youtube.com/shorts/{vid_id}",
        "channel": ch.get("title", ""),
        "channel_id": ch.get("id", ""),
        "privacy": status_obj["privacyStatus"],
        "publish_at": publish_at,
        "title": yt_title,
    }


def main():
    parser = argparse.ArgumentParser(description="Upload & schedule YouTube Shorts via YouTube Data API v3")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth", help="Run one-time browser OAuth and store refresh token in secrets/")
    sub.add_parser("status", help="Check YouTube OAuth readiness")

    cs = sub.add_parser("check-schedule", help="List scheduled YouTube videos & open anti-collision slots")
    cs.add_argument("--suggest", type=int, default=6)

    up = sub.add_parser("upload", help="Upload a single MP4 to YouTube Shorts")
    up.add_argument("video", help="Path to MP4 file")
    up.add_argument("--title", required=True)
    up.add_argument("--desc", default="Short-form video.")
    up.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    up.add_argument("--publish-at", default=None, help="ISO-8601 timestamp e.g. 2026-12-17T08:45:00+07:00")
    up.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()
    if args.cmd == "status":
        ok, msg = is_configured()
        print(json.dumps({"ok": ok, "message": msg}))
        sys.exit(0 if ok else 1)
    elif args.cmd == "auth":
        yc = get_youtube_client(interactive=True)
        ch = get_channel_info(yc)
        print(f"YouTube login OK! Channel: {ch['title']} ({ch['id']})")
    elif args.cmd == "check-schedule":
        yc = get_youtube_client(interactive=False)
        info = list_channel_videos(yc)
        occ = build_occupied_map(info["videos"])
        suggestions = [dt.isoformat(timespec="seconds") for dt in find_next_open_slots(args.suggest, occ)]
        print(json.dumps({
            "channel": info["channel"],
            "now": info["now"],
            "total_videos_scanned": info["total_checked"],
            "scheduled_count": len(info["scheduled"]),
            "scheduled": info["scheduled"],
            "occupied_by_day": {k: [d.strftime("%H:%M") for d in v] for k, v in sorted(occ.items())},
            "suggested_next_slots": suggestions,
        }, ensure_ascii=False, indent=2))
    elif args.cmd == "upload":
        res = upload_to_youtube(
            video_path=args.video,
            title=args.title,
            description=args.desc,
            privacy=args.privacy,
            publish_at=args.publish_at,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
