# Shorts Auto-Uploader (YouTube Shorts & TikTok)

Official, API-only automation for uploading and smart-scheduling **YouTube Shorts** (YouTube Data API v3) and **TikTok** videos (TikTok Content Posting API v2) from the command line — no browser automation or anti-bot hacks.

## Features
- **Conflict-Free YouTube Scheduler:** Inspects currently published and scheduled videos on your YouTube channel (`check-schedule`), prevents duplicate title uploads, enforces daily upload caps (`MAX_PER_DAY=3`), maintains minimum spacing (`MIN_GAP_HOURS=3.5`), and skips slots occupied by manual uploads.
- **Official OAuth 2.0 + Auto-Refresh:** Login once in your browser; refresh tokens are stored locally in `secrets/` (excluded via `.gitignore`).
- **Two Upload Modes:**
  - Single video (`--file video.mp4 --title "..."`)
  - Optional Excel workbook batch mode (`--excel bank.xlsx --latest-rendered`) with automatic URL & timestamp writeback.
- **TikTok Support (`inbox` & `direct`):** Official Content Posting API v2 with OAuth PKCE (`inbox` mode works immediately even before TikTok app public audit).

---

## Quick Start (Download to Running in 3 Minutes)

### 1. Clone & Install Dependencies
```powershell
git clone https://github.com/naufal-devs/shorts-auto-uploader.git
cd shorts-auto-uploader

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
*(Requires `ffmpeg`/`ffprobe` on `PATH` for automatic aspect-ratio & stream checks.)*

### 2. Configure Settings (Optional `.env`)
```powershell
Copy-Item .env.example .env
```
Edit `.env` to customize your preferred local timezone offset, daily schedule slots (`SLOTS_LOCAL=08:45,12:15,16:45`), tags, or TikTok Developer credentials.

### 3. One-Time Login: YouTube Shorts
1. Go to [Google Cloud Console](https://console.cloud.google.com/) -> Create a project -> Search & enable **YouTube Data API v3**.
2. Open **OAuth consent screen / Audience**: set **External** and add your Google account email under **Test users** *(important to avoid Error 403 while in Testing status)*.
3. Open **Credentials -> + Create Credentials -> OAuth client ID -> Desktop app** -> click **Download JSON**.
4. Create the `secrets` folder (`mkdir secrets` / `New-Item -ItemType Directory -Force secrets`) and save the downloaded file as:
   `secrets\youtube_client_secret.json`
5. Authorize once in browser:
   ```powershell
   .\auth_youtube.ps1
   # or: python youtube_upload.py auth
   ```

### 4. One-Time Login: TikTok *(Optional)*
1. Create an app in [TikTok Developer Portal](https://developers.tiktok.com/) with **Login Kit** + **Content Posting API** (`video.upload` / `video.publish`).
2. Add Redirect URI: `http://localhost:8765/callback`.
3. Put `TIKTOK_CLIENT_KEY` and `TIKTOK_CLIENT_SECRET` inside `.env`.
4. Authorize once:
   ```powershell
   .\auth_tiktok.ps1
   # or: python tiktok_upload.py auth
   ```

---

## Usage Examples

### Check Current YouTube Schedule & Next Free Slots
```powershell
.\cek_jadwal_youtube.ps1
# or: python youtube_upload.py check-schedule
```

### Dry-Run Before Uploading (Recommended First Test)
```powershell
python auto_publish.py --file ".\my_short.mp4" --title "Amazing Science Fact!" --platforms youtube --dry-run
```

### Upload & Smart-Schedule to YouTube Shorts
```powershell
python auto_publish.py --file ".\my_short.mp4" --title "Amazing Science Fact!" --desc "Quick explanation." --platforms youtube
```

### Upload to Both YouTube Shorts & TikTok Draft Inbox
```powershell
python auto_publish.py --file ".\my_short.mp4" --title "Amazing Science Fact!" --platforms youtube tiktok --tiktok-mode inbox
```

---

## Security & Privacy
`.gitignore` automatically excludes `secrets/`, `.env`, `upload_history.json`, `*.xlsx`, and `*.mp4` so your personal OAuth tokens and upload history are never committed to Git.
