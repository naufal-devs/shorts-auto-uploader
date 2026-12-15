"""Official TikTok Content Posting API v2 Uploader + OAuth PKCE Helper.

Setup once:
  1. Create an app at https://developers.tiktok.com/ (Login Kit + Content Posting API).
  2. Set Redirect URI to: http://localhost:8765/callback
  3. Copy .env.example -> .env and fill TIKTOK_CLIENT_KEY & TIKTOK_CLIENT_SECRET.
  4. Run once: python tiktok_upload.py auth
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import math
import os
import secrets
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
import urllib.parse
import webbrowser
from typing import Any

import requests
from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(HERE, ".env"))

SECRETS_DIR = os.path.join(HERE, "secrets")
TOKEN_PATH = os.path.join(SECRETS_DIR, "tiktok_token.json")

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
DIRECT_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/video/init/"
INBOX_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"

CHUNK_SIZE = 10 * 1024 * 1024  # 10 MB per TikTok chunk upload spec


def _cfg() -> tuple[str, str, str]:
    key = os.getenv("TIKTOK_CLIENT_KEY", "").strip()
    secret = os.getenv("TIKTOK_CLIENT_SECRET", "").strip()
    redir = os.getenv("TIKTOK_REDIRECT_URI", "http://localhost:8765/callback").strip()
    return key, secret, redir


def is_configured() -> tuple[bool, str]:
    key, secret, _ = _cfg()
    if not key or not secret or "your_tiktok" in key:
        return False, "Missing TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET in .env"
    if not os.path.exists(TOKEN_PATH):
        return False, "TikTok credentials present in .env; run once: python tiktok_upload.py auth"
    return True, "TikTok OAuth token is ready."


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def _save_token(tok: dict[str, Any]) -> dict[str, Any]:
    os.makedirs(SECRETS_DIR, exist_ok=True)
    tok = dict(tok)
    tok["saved_at"] = int(time.time())
    tok["expires_at"] = int(time.time()) + int(tok.get("expires_in", 86400))
    with open(TOKEN_PATH, "w", encoding="utf-8") as f:
        json.dump(tok, f, indent=2)
    return tok


def authenticate_browser() -> dict[str, Any]:
    client_key, client_secret, redirect_uri = _cfg()
    if not client_key or not client_secret:
        raise RuntimeError("Fill TIKTOK_CLIENT_KEY and TIKTOK_CLIENT_SECRET in .env first.")

    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(24)
    scopes = os.getenv("TIKTOK_SCOPES", "user.info.basic,video.upload,video.publish").strip()

    params = {
        "client_key": client_key,
        "scope": scopes,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    url = AUTH_URL + "?" + urllib.parse.urlencode(params)
    auth_result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            auth_result["code"] = (qs.get("code") or [""])[0]
            auth_result["state"] = (qs.get("state") or [""])[0]
            auth_result["error"] = (qs.get("error") or [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<h2>TikTok OAuth complete. You may close this browser tab.</h2>")

        def log_message(self, *args):
            return

    port = urllib.parse.urlparse(redirect_uri).port or 8765
    server = http.server.HTTPServer(("localhost", port), Handler)
    print(f"[tiktok] Opening browser for TikTok OAuth (callback localhost:{port})...", file=sys.stderr)
    webbrowser.open(url)
    server.handle_request()
    server.server_close()

    if auth_result.get("error"):
        raise RuntimeError(f"TikTok OAuth error: {auth_result['error']}")
    if auth_result.get("state") != state or not auth_result.get("code"):
        raise RuntimeError("Invalid or cancelled TikTok OAuth callback.")

    resp = requests.post(
        TOKEN_URL,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "client_key": client_key,
            "client_secret": client_secret,
            "code": auth_result["code"],
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if "access_token" not in data:
        raise RuntimeError(f"Token exchange failed: {data}")
    return _save_token(data)


def get_valid_access_token() -> str:
    if not os.path.exists(TOKEN_PATH):
        raise RuntimeError("Not logged in to TikTok. Run: python tiktok_upload.py auth")
    with open(TOKEN_PATH, "r", encoding="utf-8") as f:
        tok = json.load(f)

    if time.time() >= tok.get("expires_at", 0) - 120:
        client_key, client_secret, _ = _cfg()
        refresh_tok = tok.get("refresh_token")
        if not refresh_tok:
            raise RuntimeError("Missing TikTok refresh token. Re-run: python tiktok_upload.py auth")
        resp = requests.post(
            TOKEN_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "client_key": client_key,
                "client_secret": client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_tok,
            },
            timeout=30,
        )
        resp.raise_for_status()
        new_tok = resp.json()
        if "access_token" not in new_tok:
            raise RuntimeError(f"Refresh failed: {new_tok}")
        tok = _save_token(new_tok)
    return tok["access_token"]


def upload_to_tiktok(
    video_path: str,
    caption: str,
    mode: str = "inbox",
    privacy_level: str = "SELF_ONLY",
    dry_run: bool = False,
) -> dict[str, Any]:
    if not os.path.isfile(video_path):
        raise FileNotFoundError(f"Video file not found: {video_path}")

    size = os.path.getsize(video_path)
    if size <= 64 * 1024 * 1024:
        chunk_size = size
        total_chunks = 1
    else:
        chunk_size = CHUNK_SIZE
        total_chunks = int(math.ceil(size / chunk_size))

    source_info = {
        "source": "FILE_UPLOAD",
        "video_size": size,
        "chunk_size": chunk_size,
        "total_chunk_count": total_chunks,
    }
    if mode == "direct":
        init_url = DIRECT_INIT_URL
        init_body: dict[str, Any] = {
            "post_info": {
                "title": caption[:2200],
                "privacy_level": privacy_level,
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
            },
            "source_info": source_info,
        }
    else:
        init_url = INBOX_INIT_URL
        init_body = {"source_info": source_info}

    if dry_run:
        ok_cfg, msg = is_configured()
        return {
            "platform": "tiktok",
            "dry_run": True,
            "configured": ok_cfg,
            "config_note": msg,
            "mode": mode,
            "video_path": video_path,
            "init_url": init_url,
            "payload": init_body,
        }

    token = get_valid_access_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}

    r_init = requests.post(init_url, headers=headers, json=init_body, timeout=30)
    r_init.raise_for_status()
    j_init = r_init.json()
    if j_init.get("error", {}).get("code") not in (None, "ok"):
        raise RuntimeError(f"TikTok init failed: {j_init}")

    publish_id = j_init["data"]["publish_id"]
    upload_url = j_init["data"]["upload_url"]

    with open(video_path, "rb") as vf:
        offset = 0
        for idx in range(total_chunks):
            chunk = vf.read(chunk_size)
            end = offset + len(chunk) - 1
            put_headers = {
                "Content-Range": f"bytes {offset}-{end}/{size}",
                "Content-Length": str(len(chunk)),
                "Content-Type": "video/mp4",
            }
            rp = requests.put(upload_url, headers=put_headers, data=chunk, timeout=180)
            if rp.status_code not in (200, 201, 206):
                raise RuntimeError(f"TikTok chunk PUT failed ({rp.status_code}): {rp.text}")
            print(f"[tiktok] chunk {idx + 1}/{total_chunks} uploaded", file=sys.stderr, flush=True)
            offset += len(chunk)

    final_status = "PROCESSING"
    for _ in range(12):
        time.sleep(2.5)
        rs = requests.post(STATUS_URL, headers=headers, json={"publish_id": publish_id}, timeout=20)
        if rs.ok:
            st = rs.json().get("data", {}).get("status", "")
            if st in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX", "FAILED"):
                final_status = st
                break

    return {
        "platform": "tiktok",
        "ok": final_status != "FAILED",
        "mode": mode,
        "publish_id": publish_id,
        "status": final_status,
        "caption": caption[:120],
    }


def main():
    parser = argparse.ArgumentParser(description="Upload MP4 to TikTok via Content Posting API v2")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth", help="Run TikTok browser OAuth & save refresh token")
    sub.add_parser("status", help="Check TikTok OAuth readiness")

    up = sub.add_parser("upload", help="Upload one MP4 to TikTok")
    up.add_argument("video", help="Path to MP4 file")
    up.add_argument("--caption", required=True)
    up.add_argument("--mode", choices=["inbox", "direct"], default="inbox")
    up.add_argument("--privacy", choices=["SELF_ONLY", "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS"], default="SELF_ONLY")
    up.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()
    if args.cmd == "status":
        ok, msg = is_configured()
        print(json.dumps({"ok": ok, "message": msg}))
        sys.exit(0 if ok else 1)
    elif args.cmd == "auth":
        tok = authenticate_browser()
        print(f"TikTok login OK! open_id={tok.get('open_id', '')}")
    elif args.cmd == "upload":
        res = upload_to_tiktok(
            video_path=args.video,
            caption=args.caption,
            mode=args.mode,
            privacy_level=args.privacy,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
