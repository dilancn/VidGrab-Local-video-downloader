# Universal Video Downloader 🎬

> A powerful, locally-hosted video downloader that works across **20+ social media platforms** — built with Python, Flask, yt-dlp, and Vanilla web technologies.

---

## ✨ What It Does

VidGrab is a sleek, single-page web application that runs entirely on your own machine. Paste any video URL, select your preferred format and quality, and download — with no third-party servers, no subscriptions, and no watermarks.

---

## 🌐 Supported Platforms

| Platform                | Notes                                           |
|-------------------------|-------------------------------------------------|
| **YouTube**             | Full videos, Shorts, Clips                      |
| **TikTok**              | Downloads **without watermark** by default      |
| **Instagram**           | Reels, Posts, Stories (public)                  |
| **Facebook**            | Public videos                                   |
| **Twitter / X.com**     | Video tweets                                    |
| **Threads**             | Video posts                                     |
| **Reddit**              | v.reddit hosted videos                          |
| **Pinterest**           | Video pins                                      |
| **9GAG**                | Videos                                          |
| **VK Video**            | Russian social platform                         |
| **RuTube**              | Russian video platform                          |
| **Douyin**              | Chinese TikTok                                  |
| **Kuaishou**            | Chinese short-video platform                    |
| **Generic / Others**    | yt-dlp's generic extractor handles many more    |

---

## 🚀 Features

- 🔍 **Metadata Fetching** — Thumbnail, title, uploader, duration extracted before download
- 🎬 **MP4 Video** — Select quality: 4K, 1440p, 1080p, 720p, 480p, 360p, and more
- 🎵 **MP3 Audio** — Extract audio at 320 / 192 / 128 kbps
- ✂️ **Custom Clip Range** — Enter Start / End timestamps to cut a specific segment using ffmpeg
- 📊 **Real-time Progress** — Live progress bar, download speed (MB/s), and ETA via polling
- 💾 **Auto Save-As** — Browser automatically prompts you to save the finished file
- 🌑 **Dark Premium UI** — Animated background, glassmorphism cards, smooth transitions

---

## 🛠 Prerequisites

### 1. Python 3.10+
Install from [python.org](https://www.python.org/downloads/). Ensure Python is added to PATH.

```bash
python --version   # should be 3.10 or newer
```

### 2. FFmpeg (Required for MP3 extraction and clip cutting)
FFmpeg must be installed and accessible from your terminal's PATH.

**Windows:**
1. Download the FFmpeg build from [ffmpeg.org](https://ffmpeg.org/download.html) or [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) (choose the **essentials** release build).
2. Extract the archive. Copy `ffmpeg.exe`, `ffprobe.exe`, and `ffplay.exe` from the `bin/` folder.
3. Paste them into `C:\Windows\System32\` **OR** add the `bin/` folder to your System PATH environment variable.
4. Verify:

```bash
ffmpeg -version
```

**macOS (via Homebrew):**
```bash
brew install ffmpeg
```

**Linux (Ubuntu/Debian):**
```bash
sudo apt update && sudo apt install ffmpeg -y
```

---

## 📦 Installation

### Step 1 — Clone or Download the Project

Place the project folder anywhere on your machine. No server required.

### Step 2 — Create a Virtual Environment (Recommended)

```bash
cd "path/to/Social Media Video Downloader"
python -m venv venv
```

Activate it:

- **Windows:** `venv\Scripts\activate`
- **macOS/Linux:** `source venv/bin/activate`

### Step 3 — Install Python Dependencies

```bash
pip install -r requirements.txt
```

This installs:
- `flask` — Web framework
- `flask-cors` — Cross-origin headers
- `yt-dlp` — The core download engine

### Step 4 — Run the Application

```bash
python app.py
```

You should see:

```
🚀  Universal Video Downloader running at http://127.0.0.1:5000
```

### Step 5 — Open in Browser

Navigate to **[http://127.0.0.1:5000](http://127.0.0.1:5000)** in Chrome, Edge, or Firefox.

---

## 📁 Project Structure

```
Social Media Video Downloader/
├── app.py                  # Flask backend
├── requirements.txt        # Python dependencies
├── README.md               # This file
├── downloads/              # Downloaded files land here (auto-created)
└── static/
    ├── index.html          # Frontend HTML structure
    ├── style.css           # Premium dark theme styles
    └── script.js           # Frontend JavaScript logic
```

---

## 🔌 API Endpoints

| Method | Endpoint                        | Description                                 |
|--------|---------------------------------|---------------------------------------------|
| POST   | `/api/video-info`               | Fetch metadata for a given URL              |
| POST   | `/api/download`                 | Start a background download for a client ID |
| GET    | `/api/progress?client_id=<id>`  | Poll download progress                      |
| GET    | `/api/download-file?client_id=<id>` | Stream the completed file to the browser |
| DELETE | `/api/progress?client_id=<id>`  | Clean up after file is served               |

---

## ⚙ Configuration Tips

- **Downloaded files** are saved to the `downloads/` folder in the project root.
- **ffmpeg location**: If ffmpeg is not on PATH, open `app.py` and set `ffmpeg_location` in `ydl_opts`:
  ```python
  "ffmpeg_location": r"C:\path\to\ffmpeg\bin",
  ```
- **yt-dlp updates**: Keep yt-dlp updated for the latest platform support:
  ```bash
  pip install -U yt-dlp
  ```

---

## ⚠ Legal Disclaimer

This tool is for **personal, local, non-commercial use only**. Always respect the Terms of Service of each platform and applicable copyright laws. Do not use this tool to download content you do not have permission to download.

---

## 🏗 Tech Stack

| Layer      | Technology         |
|------------|--------------------|
| Backend    | Python 3, Flask    |
| Downloader | yt-dlp             |
| Processor  | FFmpeg             |
| Frontend   | Vanilla HTML5, CSS3, JavaScript |
| Styling    | CSS Variables, Dark Theme |
