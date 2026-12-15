"""Unified Auto-Publisher for YouTube Shorts & TikTok with Conflict-Free Scheduling.

Supports:
  1. Direct file upload:
       python auto_publish.py --file video.mp4 --title "My Short Title #Shorts" --platforms youtube
  2. Batch Excel bank upload:
       python auto_publish.py --excel path/to/bank.xlsx --latest-rendered --platforms youtube
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
from typing import Any

import openpyxl
from dotenv import load_dotenv
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

HERE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(HERE, ".env"))

HISTORY_PATH = os.path.join(HERE, "upload_history.json")

sys.path.insert(0, HERE)
import youtube_upload as yt  # noqa: E402
import tiktok_upload as tt  # noqa: E402


def probe_video(mp4_path: str) -> dict[str, Any]:
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=codec_type,width,height",
            "-of",
            "json",
            mp4_path,
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return {"width": None, "height": None, "duration": None, "note": "ffprobe unavailable"}
    info = json.loads(r.stdout)
    v_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v_stream or not a_stream:
        raise RuntimeError(f"MP4 missing video or audio stream: {mp4_path}")
    w = int(v_stream.get("width", 0))
    h = int(v_stream.get("height", 0))
    dur = float(info.get("format", {}).get("duration", 0))
    return {"width": w, "height": h, "duration": dur, "is_vertical": h > w}


def load_history() -> dict[str, Any]:
    if os.path.exists(HISTORY_PATH):
        with open(HISTORY_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_history(hist: dict[str, Any]) -> None:
    with open(HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(hist, f, ensure_ascii=False, indent=2)


def ensure_upload_columns(ws_sheet) -> tuple[int, int, int]:
    headers = [ws_sheet.cell(row=1, column=c).value for c in range(1, ws_sheet.max_column + 1)]
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    hdr_fill = PatternFill("solid", fgColor="1B2A4A")
    hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

    def get_or_add(col_name: str, width: int) -> int:
        if col_name in headers:
            return headers.index(col_name) + 1
        col_idx = len(headers) + 1
        headers.append(col_name)
        cell = ws_sheet.cell(row=1, column=col_idx, value=col_name)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
        ws_sheet.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = width
        return col_idx

    return (
        get_or_add("YouTube Shorts URL", 34),
        get_or_add("YouTube Schedule", 28),
        get_or_add("TikTok Upload Status", 26),
    )


def resolve_mp4_path(folder_val: str, base_dir: str) -> str | None:
    folder_val = (folder_val or "").strip().replace("\\", "/")
    if not folder_val or folder_val.startswith("("):
        return None
    full_dir = folder_val if os.path.isabs(folder_val) else os.path.join(base_dir, folder_val.replace("/", os.sep))
    if not os.path.isdir(full_dir):
        return None
    slug = os.path.basename(full_dir.rstrip("/\\"))
    candidate = os.path.join(full_dir, f"{slug}.mp4")
    if os.path.isfile(candidate):
        return candidate
    for fn in os.listdir(full_dir):
        if fn.lower().endswith(".mp4"):
            return os.path.join(full_dir, fn)
    return None


def collect_excel_targets(args, xlsx_path: str, yt_live_info: dict[str, Any] | None) -> list[dict[str, Any]]:
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(xlsx_path)))
    wb = openpyxl.load_workbook(xlsx_path)
    ws_sheet = wb.active if "Bank Narasi" not in wb.sheetnames else wb["Bank Narasi"]
    headers = [ws_sheet.cell(row=1, column=c).value for c in range(1, ws_sheet.max_column + 1)]
    hist = load_history()

    yt_by_norm = {}
    if yt_live_info:
        yt_by_norm = {v["norm_title"]: v for v in yt_live_info.get("videos", []) if v.get("norm_title")}

    targets = []
    for r in range(2, ws_sheet.max_row + 1):
        vals = [ws_sheet.cell(row=r, column=c).value for c in range(1, len(headers) + 1)]
        if not vals[0]:
            continue
        rd = dict(zip(headers, vals))
        vid_id = str(rd.get("ID", r)).strip()
        if args.vid and vid_id not in args.vid:
            continue
        if args.latest_rendered and str(rd.get("Status", "")).strip().upper() not in ("SUDAH DIPAKAI", "READY", "RENDERED"):
            continue

        mp4 = resolve_mp4_path(str(rd.get("Folder Output") or rd.get("Output Folder") or ""), base_dir)
        if not mp4:
            continue

        title = str(rd.get("Judul YouTube Shorts") or rd.get("Title") or os.path.basename(mp4)).strip()
        hook = str(rd.get("Hook (3 Detik Pertama)") or rd.get("Hook") or "").strip()
        source = str(rd.get("Catatan Fakta / Sumber") or rd.get("Source") or "").strip()
        done_rec = hist.get(vid_id, {})
        nt = yt.norm_title(title)
        already_on_yt = bool(done_rec.get("youtube", {}).get("ok") or (nt and nt in yt_by_norm))
        need_yt = "youtube" in args.platforms and (args.force or not already_on_yt)
        need_tt = "tiktok" in args.platforms and (args.force or not done_rec.get("tiktok", {}).get("ok"))
        if not need_yt and not need_tt:
            continue

        targets.append({
            "row": r,
            "vid": vid_id,
            "mp4": mp4,
            "title": title,
            "hook": hook,
            "source": source,
            "need_yt": need_yt,
            "need_tt": need_tt,
            "publish_at": args.publish_at,
        })
    return targets


def main():
    parser = argparse.ArgumentParser(description="Auto-publish vertical Shorts MP4s to YouTube Shorts & TikTok")
    parser.add_argument("--file", help="Path to a single MP4 video for direct upload")
    parser.add_argument("--title", help="Video title when using --file")
    parser.add_argument("--desc", default="", help="Video description when using --file")
    parser.add_argument("--tags", default="", help="Comma-separated tags (overrides DEFAULT_TAGS)")
    parser.add_argument("--excel", default=os.getenv("EXCEL_PATH", ""), help="Optional Excel workbook path for batch uploads")
    parser.add_argument("--vid", nargs="+", help="One or more IDs when reading from --excel")
    parser.add_argument("--latest-rendered", action="store_true", help="Upload all rendered rows from --excel not yet uploaded")
    parser.add_argument("--platforms", nargs="+", default=["youtube"], help="youtube, tiktok, or both")
    parser.add_argument("--privacy", choices=["private", "unlisted", "public"], default=os.getenv("DEFAULT_PRIVACY", "private"))
    parser.add_argument("--tiktok-mode", choices=["inbox", "direct"], default="inbox")
    parser.add_argument("--tiktok-privacy", choices=["SELF_ONLY", "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS"], default="SELF_ONLY")
    parser.add_argument("--no-schedule", dest="schedule", action="store_false")
    parser.set_defaults(schedule=True)
    parser.add_argument("--publish-at", default=None, help="Explicit ISO-8601 timestamp for single upload")
    parser.add_argument("--start-date", default=None, help="Start date (YYYY-MM-DD) for smart anti-conflict slot search")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()
    # Normalize space-separated or comma-separated platforms cleanly
    norm_plats: list[str] = []
    for p in args.platforms:
        for tok in p.split(","):
            tok = tok.strip().lower()
            if tok and tok not in ("youtube", "tiktok"):
                parser.error(f"Invalid platform '{tok}'. Choose from: youtube, tiktok")
            if tok and tok not in norm_plats:
                norm_plats.append(tok)
    args.platforms = norm_plats or ["youtube"]
    if not args.file and not args.excel:
        parser.error("Provide --file <video.mp4> --title \"...\" OR --excel <workbook.xlsx>")

    yt_client = None
    yt_live_info = None
    if "youtube" in args.platforms:
        ok_yt, _ = yt.is_configured()
        if ok_yt:
            yt_client = yt.get_youtube_client(interactive=False)
            yt_live_info = yt.list_channel_videos(yt_client, max_items=150)

    targets: list[dict[str, Any]] = []
    if args.file:
        title = args.title or os.path.splitext(os.path.basename(args.file))[0].replace("-", " ").title()
        targets.append({
            "row": None,
            "vid": os.path.basename(args.file),
            "mp4": os.path.abspath(args.file),
            "title": title,
            "hook": args.desc or title,
            "source": "",
            "need_yt": "youtube" in args.platforms,
            "need_tt": "tiktok" in args.platforms,
            "publish_at": args.publish_at,
        })
    else:
        if not os.path.isfile(args.excel):
            raise FileNotFoundError(f"Excel file not found: {args.excel}")
        targets = collect_excel_targets(args, args.excel, yt_live_info)

    if not targets:
        print(json.dumps({"message": "No pending videos to upload.", "dry_run": args.dry_run}, indent=2))
        return

    if args.schedule:
        yt_need_slots = [t for t in targets if t["need_yt"] and not t.get("publish_at")]
        if yt_need_slots:
            occ = yt.build_occupied_map(yt_live_info["videos"] if yt_live_info else [])
            slots = yt.find_next_open_slots(len(yt_need_slots), occupied=occ, start_date=args.start_date)
            for item, dt in zip(yt_need_slots, slots):
                item["publish_at"] = dt.isoformat(timespec="seconds")

    tag_list = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else None
    hist = load_history()
    results = []

    for item in targets:
        vid = item["vid"]
        mp4 = item["mp4"]
        probe = probe_video(mp4)
        desc_parts = [item["hook"]]
        if item["source"]:
            desc_parts.append(f"Source: {item['source']}")
        yt_desc = "\n\n".join(p for p in desc_parts if p)
        tt_caption = f"{item['title']} {item['hook']}".strip()

        rec = hist.setdefault(vid, {"mp4": mp4})
        entry: dict[str, Any] = {"id": vid, "mp4": mp4, "scheduled_at": item["publish_at"], "probe": probe}

        if item["need_yt"]:
            try:
                yres = yt.upload_to_youtube(
                    video_path=mp4,
                    title=item["title"],
                    description=yt_desc,
                    tags=tag_list,
                    privacy=args.privacy,
                    publish_at=item["publish_at"],
                    dry_run=args.dry_run,
                    youtube_client=yt_client,
                )
                entry["youtube"] = yres
                if not args.dry_run and yres.get("ok"):
                    rec["youtube"] = {**yres, "at": datetime.now().isoformat(timespec="seconds")}
            except Exception as exc:
                entry["youtube"] = {"ok": False, "error": str(exc)}

        if item["need_tt"]:
            try:
                tres = tt.upload_to_tiktok(
                    video_path=mp4,
                    caption=tt_caption,
                    mode=args.tiktok_mode,
                    privacy_level=args.tiktok_privacy,
                    dry_run=args.dry_run,
                )
                entry["tiktok"] = tres
                if not args.dry_run and tres.get("ok"):
                    rec["tiktok"] = {**tres, "at": datetime.now().isoformat(timespec="seconds")}
            except Exception as exc:
                entry["tiktok"] = {"ok": False, "error": str(exc)}

        results.append(entry)

    if not args.dry_run:
        save_history(hist)
        if args.excel:
            wb = openpyxl.load_workbook(args.excel)
            ws_sheet = wb.active if "Bank Narasi" not in wb.sheetnames else wb["Bank Narasi"]
            yt_col, sched_col, tt_col = ensure_upload_columns(ws_sheet)
            for item, res in zip(targets, results):
                r = item["row"]
                if not r:
                    continue
                if res.get("youtube", {}).get("ok"):
                    ws_sheet.cell(row=r, column=yt_col, value=res["youtube"]["url"])
                    ws_sheet.cell(row=r, column=sched_col, value=res["youtube"].get("publish_at") or res["youtube"].get("privacy"))
                if res.get("tiktok", {}).get("ok"):
                    tinfo = res["tiktok"]
                    ws_sheet.cell(row=r, column=tt_col, value=f"{tinfo['status']} ({tinfo['publish_id']})")
            wb.save(args.excel)

    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
