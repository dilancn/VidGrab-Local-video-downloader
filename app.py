"""
VidGrab Pro – Flask Backend
============================
Engine    : yt-dlp
Processing: ffmpeg (must be on PATH)
"""

import os, re, time, json, queue, threading, traceback, subprocess
from pathlib import Path
from flask import (Flask, request, jsonify, send_file,
                   abort, make_response, Response, stream_with_context)
from flask_cors import CORS
import yt_dlp

# ─────────────────────────────────────────────────────────────────────────────
#  App init
# ─────────────────────────────────────────────────────────────────────────────
app = Flask(__name__, static_folder="static", static_url_path="")
CORS(app)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

@app.after_request
def _no_cache_assets(resp):
    ct = resp.content_type or ""
    if "javascript" in ct or "css" in ct:
        resp.headers.update({
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache", "Expires": "0",
        })
    return resp

# ─────────────────────────────────────────────────────────────────────────────
#  Constants & paths
# ─────────────────────────────────────────────────────────────────────────────
DOWNLOAD_DIR  = Path("downloads")
DOWNLOAD_DIR.mkdir(exist_ok=True)
HISTORY_FILE  = DOWNLOAD_DIR / ".history.json"

MANDATORY_LOW = [360, 240, 144]
LABEL_MAP = {
    2160: "4K (2160p)", 1440: "1440p (2K)", 1080: "1080p (Full HD)",
    720:  "720p (HD)",  480:  "480p",        360:  "360p",
    240:  "240p",       144:  "144p",
}
AUDIO_CODEC_MAP = {
    "mp3": "mp3", "m4a": "aac", "aac": "aac",
    "wav": "wav", "flac": "flac", "opus": "opus",
}

# ─────────────────────────────────────────────────────────────────────────────
#  Thread-safe stores
# ─────────────────────────────────────────────────────────────────────────────
progress_store: dict[str, dict]           = {}
cancel_store:   dict[str, threading.Event] = {}
sse_queues:     dict[str, queue.Queue]    = {}
store_lock = threading.Lock()
sse_lock   = threading.Lock()
dl_sem     = threading.Semaphore(3)        # max 3 concurrent downloads


class DownloadCancelled(Exception):
    pass


# ─────────────────────────────────────────────────────────────────────────────
#  Helpers
# ─────────────────────────────────────────────────────────────────────────────
def fmt_size(b) -> str:
    if not b:
        return ""
    for u in ("B", "KB", "MB", "GB"):
        if b < 1024:
            return f"{b:.1f} {u}"
        b /= 1024
    return f"{b:.1f} TB"


def parse_time(t: str) -> float:
    t = t.strip()
    p = t.split(":")
    if len(p) == 3:
        return int(p[0]) * 3600 + int(p[1]) * 60 + float(p[2])
    if len(p) == 2:
        return int(p[0]) * 60 + float(p[1])
    return float(t)


def build_video_fmt(quality: str) -> str:
    if quality == "best":
        return ("bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo+bestaudio/best")
    h = quality
    return (f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
            f"bestvideo[height<={h}]+bestaudio/"
            f"best[height<={h}]/bestvideo+bestaudio/best")


def build_render_fmt(native_heights: list, target_h: int) -> str:
    above = [h for h in native_heights if h > target_h]
    src   = min(above) if above else (min(native_heights) if native_heights else None)
    if src:
        return (f"bestvideo[height<={src}][ext=mp4]+bestaudio[ext=m4a]/"
                f"bestvideo[height<={src}]+bestaudio/"
                f"best[height<={src}]/bestvideo+bestaudio/best")
    return "bestvideo+bestaudio/best"


def _push_sse(client_id: str, state: dict):
    with sse_lock:
        q = sse_queues.get(client_id)
        if q:
            try:
                q.put_nowait(state)
            except queue.Full:
                pass


def _estimate_size(fmts: list, target_h: int) -> int | None:
    """Estimate combined video+audio size for a given max height."""
    # Best video stream at or below target height
    v = next(
        (f for f in sorted(fmts, key=lambda x: x.get("height") or 0, reverse=True)
         if (f.get("height") or 0) <= target_h
         and f.get("vcodec") not in (None, "none")
         and f.get("acodec") in (None, "none", "")),
        None
    )
    if not v:  # fall back to combined stream
        v = next(
            (f for f in sorted(fmts, key=lambda x: x.get("height") or 0, reverse=True)
             if (f.get("height") or 0) <= target_h
             and f.get("vcodec") not in (None, "none")),
            None
        )
    a = next(
        (f for f in sorted(fmts, key=lambda x: x.get("abr") or 0, reverse=True)
         if f.get("acodec") not in (None, "none")
         and f.get("vcodec") in (None, "none", "")),
        None
    )
    vs = (v.get("filesize") or v.get("filesize_approx") or 0) if v else 0
    as_ = (a.get("filesize") or a.get("filesize_approx") or 0) if a else 0
    total = vs + as_
    return total if total else None


def _save_history(entry: dict):
    try:
        hist = json.loads(HISTORY_FILE.read_text(encoding="utf-8")) \
               if HISTORY_FILE.exists() else []
        hist = [e for e in hist if e.get("filename") != entry.get("filename")]
        hist.insert(0, entry)
        HISTORY_FILE.write_text(
            json.dumps(hist[:500], ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────────────────────
#  Route: index.html (with cache-busting)
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/")
def index():
    hp   = Path(app.static_folder) / "index.html"
    html = hp.read_text(encoding="utf-8")
    ts_js  = int((Path(app.static_folder) / "script.js").stat().st_mtime)
    ts_css = int((Path(app.static_folder) / "style.css").stat().st_mtime)
    html = html.replace('href="style.css"', f'href="style.css?v={ts_css}"')
    html = html.replace('src="script.js"',  f'src="script.js?v={ts_js}"')
    resp = make_response(html)
    resp.headers.update({
        "Content-Type":  "text/html; charset=utf-8",
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache", "Expires": "0",
    })
    return resp


# ─────────────────────────────────────────────────────────────────────────────
#  Route: POST /api/video-info
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/video-info", methods=["POST"])
def video_info():
    data = request.get_json(silent=True) or {}
    url  = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "No URL provided"}), 400

    # ── Step 1: flat probe (fast, detects playlists) ──────────────────────────
    try:
        with yt_dlp.YoutubeDL({
            "quiet": True, "no_warnings": True, "skip_download": True,
            "nocheckcertificate": True, "geo_bypass": True,
            "extract_flat": "in_playlist", "ignoreerrors": True,
        }) as ydl:
            probe = ydl.extract_info(url, download=False)

        if probe and probe.get("_type") == "playlist":
            entries = []
            for e in (probe.get("entries") or []):
                if not e:
                    continue
                # Best thumbnail from list or single field
                thumb = ""
                thumbs = e.get("thumbnails") or []
                if thumbs:
                    thumb = thumbs[-1].get("url", "")
                elif e.get("thumbnail"):
                    thumb = e["thumbnail"]

                entries.append({
                    "id":        e.get("id", ""),
                    "title":     e.get("title") or "Unknown",
                    "url":       e.get("url") or e.get("webpage_url", ""),
                    "thumbnail": thumb,
                    "duration":  e.get("duration"),
                    "uploader":  e.get("uploader") or e.get("channel") or "",
                })
            return jsonify({
                "is_playlist":     True,
                "playlist_title":  probe.get("title", "Playlist"),
                "playlist_count":  len(entries),
                "entries":         entries,
            })
    except Exception:
        pass   # fall through to single-video extraction

    # ── Step 2: Full info for single video ────────────────────────────────────
    try:
        with yt_dlp.YoutubeDL({
            "quiet": True, "no_warnings": True, "skip_download": True,
            "nocheckcertificate": True, "geo_bypass": True,
        }) as ydl:
            info = ydl.extract_info(url, download=False)

        fmts = info.get("formats", [])

        # -- Native video heights --
        native_h: set[int] = set()
        for f in fmts:
            h  = f.get("height")
            vc = f.get("vcodec") or "none"
            if h and isinstance(h, (int, float)) and vc != "none":
                native_h.add(int(h))
        sorted_h = sorted(native_h, reverse=True)

        # -- Build quality options --
        quality_options = []
        for h in sorted_h:
            sz = _estimate_size(fmts, h)
            quality_options.append({
                "value":       str(h),
                "height":      h,
                "is_rendered": False,
                "label":       LABEL_MAP.get(h, f"{h}p") + (f" · ~{fmt_size(sz)}" if sz else ""),
            })
        for mh in MANDATORY_LOW:
            if mh not in native_h:
                quality_options.append({
                    "value":       str(mh),
                    "height":      mh,
                    "is_rendered": True,
                    "label":       LABEL_MAP.get(mh, f"{mh}p") + " (Requires Rendering)",
                })
        quality_options.sort(key=lambda x: x["height"], reverse=True)

        best_sz = _estimate_size(fmts, 9999)

        # -- Native audio formats --
        seen_af: dict = {}
        for f in fmts:
            ac  = f.get("acodec") or "none"
            vc  = f.get("vcodec") or "none"
            ext = (f.get("ext") or "").lower()
            abr = f.get("abr") or 0
            if ac != "none" and vc in ("none", "") and ext and abr > 0:
                key = (ext, int(abr))
                if key not in seen_af:
                    sz = f.get("filesize") or f.get("filesize_approx") or 0
                    seen_af[key] = {
                        "ext": ext, "abr": int(abr),
                        "format_id": f.get("format_id", ""),
                        "size_str":  fmt_size(sz),
                        "label":     f"{ext.upper()} {int(abr)}kbps"
                                     + (f" · ~{fmt_size(sz)}" if sz else ""),
                    }
        audio_formats = sorted(seen_af.values(), key=lambda x: (-x["abr"], x["ext"]))

        # -- Subtitle availability --
        has_subs = bool(info.get("subtitles") or info.get("automatic_captions"))

        return jsonify({
            "is_playlist":    False,
            "title":          info.get("title", "Unknown Title"),
            "uploader":       info.get("uploader") or info.get("channel") or "Unknown",
            "duration":       info.get("duration"),
            "thumbnail":      info.get("thumbnail") or "",
            "qualities":      quality_options,
            "native_heights": sorted_h,
            "audio_formats":  audio_formats,
            "best_size_str":  f" · ~{fmt_size(best_sz)}" if best_sz else "",
            "platform":       info.get("extractor_key", ""),
            "has_subs":       has_subs,
        })

    except yt_dlp.utils.DownloadError as e:
        return jsonify({"error": str(e)}), 422
    except Exception:
        return jsonify({"error": traceback.format_exc()}), 500


# ─────────────────────────────────────────────────────────────────────────────
#  Route: POST /api/download  (single video)
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/download", methods=["POST"])
def start_download():
    d = request.get_json(silent=True) or {}

    url            = (d.get("url") or "").strip()
    client_id      = (d.get("client_id") or "").strip()
    media_type     = d.get("format", "mp4").lower()
    quality        = d.get("quality", "best")
    is_rendered    = bool(d.get("is_rendered", False))
    native_heights = d.get("native_heights", [])
    range_type     = d.get("range_type", "full")
    start_time     = (d.get("start_time") or "").strip()
    end_time       = (d.get("end_time") or "").strip()
    download_subs  = bool(d.get("download_subs", False))
    meta_title     = d.get("title", "")
    meta_thumb     = d.get("thumbnail", "")
    meta_platform  = d.get("platform", "")
    meta_uploader  = d.get("uploader", "")

    if not url:       return jsonify({"error": "No URL provided"}), 400
    if not client_id: return jsonify({"error": "No client_id"}), 400

    if range_type != "custom":
        start_time = end_time = ""

    cancel_ev = threading.Event()
    with store_lock:
        progress_store[client_id] = {
            "status": "starting", "percent": 0,
            "speed": "", "eta": "", "filename": None, "error": None,
            "_meta": {
                "title": meta_title, "thumbnail": meta_thumb,
                "platform": meta_platform, "uploader": meta_uploader,
            },
        }
        cancel_store[client_id] = cancel_ev

    threading.Thread(
        target=_download_worker,
        args=(client_id, url, media_type, quality, is_rendered,
              native_heights, range_type, start_time, end_time,
              download_subs, meta_title, meta_thumb,
              meta_platform, meta_uploader, cancel_ev),
        daemon=True,
    ).start()

    return jsonify({"status": "started", "client_id": client_id})


# ─────────────────────────────────────────────────────────────────────────────
#  Route: POST /api/batch-download  (playlist batch)
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/batch-download", methods=["POST"])
def batch_download():
    d      = request.get_json(silent=True) or {}
    items  = d.get("items", [])           # [{url, title, thumbnail, uploader}]
    shared = d.get("shared_options", {})  # {format, quality, download_subs}

    results = []
    for item in items:
        url       = (item.get("url") or "").strip()
        client_id = item.get("client_id") or f"batch_{time.time_ns()}"
        if not url:
            continue

        cancel_ev = threading.Event()
        with store_lock:
            progress_store[client_id] = {
                "status": "queued", "percent": 0,
                "speed": "", "eta": "", "filename": None, "error": None,
                "_meta": {
                    "title":     item.get("title", ""),
                    "thumbnail": item.get("thumbnail", ""),
                    "platform":  shared.get("platform", ""),
                    "uploader":  item.get("uploader", ""),
                },
            }
            cancel_store[client_id] = cancel_ev

        threading.Thread(
            target=_batch_item_worker,
            args=(client_id, url, shared, item, cancel_ev),
            daemon=True,
        ).start()

        results.append({
            "client_id": client_id,
            "url":       url,
            "title":     item.get("title", ""),
            "thumbnail": item.get("thumbnail", ""),
        })

    return jsonify({"items": results})


# ─────────────────────────────────────────────────────────────────────────────
#  Route: POST /api/cancel
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/cancel", methods=["POST"])
def cancel_download():
    d   = request.get_json(silent=True) or {}
    cid = (d.get("client_id") or "").strip()
    with store_lock:
        ev = cancel_store.get(cid)
        if ev:
            ev.set()
    return jsonify({"ok": True})


# ─────────────────────────────────────────────────────────────────────────────
#  Route: GET /api/events  — Server-Sent Events (replaces polling)
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/events")
def sse_events():
    client_id = request.args.get("client_id", "").strip()
    if not client_id:
        abort(400)

    def generate():
        q = queue.Queue(maxsize=200)
        with sse_lock:
            sse_queues[client_id] = q

        # Send current state immediately so client gets progress if it missed any
        with store_lock:
            cur = {k: v for k, v in (progress_store.get(client_id) or {}).items()
                   if k != "_meta"}
        if cur:
            yield f"data: {json.dumps(cur)}\n\n"

        try:
            while True:
                try:
                    msg = q.get(timeout=20)           # 20 s heartbeat cycle
                    yield f"data: {json.dumps(msg)}\n\n"
                    if msg.get("status") in ("complete", "error", "cancelled"):
                        break
                except queue.Empty:
                    yield ": heartbeat\n\n"           # keep connection alive
        except GeneratorExit:
            pass
        finally:
            with sse_lock:
                sse_queues.pop(client_id, None)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control":    "no-cache",
            "X-Accel-Buffering": "no",
            "Connection":       "keep-alive",
        },
    )


# ─────────────────────────────────────────────────────────────────────────────
#  Route: GET /api/progress  (fallback polling – kept for dev convenience)
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/progress")
def get_progress():
    cid = request.args.get("client_id", "").strip()
    if not cid:
        return jsonify({"error": "No client_id"}), 400
    with store_lock:
        entry = dict(progress_store.get(cid) or {})
    if not entry:
        return jsonify({"error": "Unknown client_id"}), 404
    entry.pop("_meta", None)
    return jsonify(entry)


@app.route("/api/progress", methods=["DELETE"])
def clear_progress():
    cid = request.args.get("client_id", "").strip()
    with store_lock:
        progress_store.pop(cid, None)
        cancel_store.pop(cid, None)
    with sse_lock:
        sse_queues.pop(cid, None)
    return jsonify({"ok": True})


# ─────────────────────────────────────────────────────────────────────────────
#  Route: GET /api/download-file
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/download-file")
def download_file_route():
    cid = request.args.get("client_id", "").strip()
    if not cid:
        abort(400)
    with store_lock:
        entry = progress_store.get(cid)
    if not entry or entry.get("status") != "complete":
        abort(404)
    fp = entry.get("filename")
    if not fp or not Path(fp).exists():
        abort(404)
    return send_file(fp, as_attachment=True, download_name=Path(fp).name)


# ─────────────────────────────────────────────────────────────────────────────
#  History routes
# ─────────────────────────────────────────────────────────────────────────────
@app.route("/api/history")
def get_history():
    try:
        hist = (json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
                if HISTORY_FILE.exists() else [])
        # Filter out deleted files
        valid = [e for e in hist if Path(e.get("filepath", "x")).exists()]
        return jsonify(valid)
    except Exception as ex:
        return jsonify({"error": str(ex)}), 500


@app.route("/api/history-file", methods=["DELETE"])
def delete_history_file():
    name = Path(request.args.get("name", "")).name   # strip path traversal
    path = DOWNLOAD_DIR / name
    if not path.exists() or not path.is_file():
        return jsonify({"error": "File not found"}), 404
    try:
        path.unlink()
        if HISTORY_FILE.exists():
            hist = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            hist = [e for e in hist if e.get("filename") != name]
            HISTORY_FILE.write_text(
                json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return jsonify({"ok": True})
    except Exception as ex:
        return jsonify({"error": str(ex)}), 500


@app.route("/api/serve-file")
def serve_file_route():
    """Stream a file inline for browser preview (audio/video player)."""
    name = Path(request.args.get("name", "")).name
    path = DOWNLOAD_DIR / name
    if not path.exists() or not path.is_file():
        abort(404)
    return send_file(path, as_attachment=False)


# ─────────────────────────────────────────────────────────────────────────────
#  Batch item worker (runs under semaphore to limit concurrency)
# ─────────────────────────────────────────────────────────────────────────────
def _batch_item_worker(client_id, url, shared_opts, item, cancel_ev):
    with dl_sem:
        _download_worker(
            client_id      = client_id,
            url            = url,
            media_type     = shared_opts.get("format", "mp4").lower(),
            quality        = shared_opts.get("quality", "best"),
            is_rendered    = False,
            native_heights = shared_opts.get("native_heights", []),
            range_type     = "full",
            start_time     = "",
            end_time       = "",
            download_subs  = shared_opts.get("download_subs", False),
            meta_title     = item.get("title", ""),
            meta_thumb     = item.get("thumbnail", ""),
            meta_platform  = shared_opts.get("platform", ""),
            meta_uploader  = item.get("uploader", ""),
            cancel_event   = cancel_ev,
        )


# ─────────────────────────────────────────────────────────────────────────────
#  Core download worker
# ─────────────────────────────────────────────────────────────────────────────
def _download_worker(
    client_id, url, media_type, quality, is_rendered,
    native_heights, range_type, start_time, end_time,
    download_subs, meta_title, meta_thumb, meta_platform,
    meta_uploader, cancel_event,
):
    # ── helpers ──
    def _update(patch: dict):
        full = {}
        with store_lock:
            if client_id in progress_store:
                progress_store[client_id].update(patch)
                full = {k: v for k, v in progress_store[client_id].items()
                        if k != "_meta"}
        if full:
            _push_sse(client_id, full)

    def _chk():
        if cancel_event.is_set():
            raise DownloadCancelled()

    # ── progress hooks ──
    def prog_hook(d):
        _chk()
        if d["status"] == "downloading":
            pct   = float(re.sub(r"[^\d.]", "", d.get("_percent_str", "0") or "0") or 0)
            spd   = d.get("speed") or 0
            eta   = d.get("eta")
            _update({
                "status":  "downloading",
                "percent": pct,
                "speed":   f"{spd/1_048_576:.1f} MB/s" if spd else "",
                "eta":     f"{int(eta//60)}m {int(eta%60)}s" if eta is not None else "",
            })
        elif d["status"] == "finished":
            _update({"percent": 100, "speed": "", "eta": ""})

    def pp_hook(d):
        _chk()
        if d.get("status") == "started":
            _update({"status": "processing", "percent": 100, "speed": "", "eta": ""})

    _update({"status": "downloading"})
    dl_start = time.time()

    # ── choose format string ──
    is_audio = media_type in AUDIO_CODEC_MAP
    if is_rendered:
        fmt = build_render_fmt(sorted(native_heights, reverse=True), int(quality))
    elif is_audio:
        fmt = "bestaudio/best"
    else:
        fmt = build_video_fmt(quality)

    out_tmpl = str(DOWNLOAD_DIR / "%(title).80s [%(id)s].%(ext)s")

    ydl_opts: dict = {
        "format":              fmt,
        "outtmpl":             out_tmpl,
        "progress_hooks":      [prog_hook],
        "postprocessor_hooks": [pp_hook],
        "quiet":               True,
        "no_warnings":         True,
        "nocheckcertificate":  True,
        "geo_bypass":          True,
        "merge_output_format": "mp4" if not is_audio else None,
    }

    # ── audio postprocessors (MP3 CBR fix + metadata embedding) ──
    if is_audio:
        codec   = AUDIO_CODEC_MAP[media_type]
        bitrate = quality if (quality and quality.isdigit()) else "192"
        pps = [
            {
                "key":              "FFmpegExtractAudio",
                "preferredcodec":   codec,
                "preferredquality": bitrate,
            },
        ]
        # Embed thumbnail as album art for MP3/M4A
        if media_type in ("mp3", "m4a"):
            pps += [
                {"key": "EmbedThumbnail"},
                {"key": "FFmpegMetadata", "add_metadata": True},
            ]
            ydl_opts["writethumbnail"] = True
        ydl_opts["postprocessors"] = pps

        # Force exact CBR bitrate (fixes "preferredquality" being treated as VBR)
        if codec == "mp3":
            ydl_opts["postprocessor_args"] = {
                "ffmpegextractaudio": ["-b:a", f"{bitrate}k", "-ar", "44100"]
            }

    # ── subtitle options ──
    if download_subs:
        ydl_opts.update({
            "writesubtitles":    True,
            "writeautomaticsub": True,
            "subtitleslangs":    ["en", "en-US", "en-GB"],
            "subtitlesformat":   "srt/vtt/best",
        })
        sub_pp = {"key": "FFmpegSubtitlesConvertor", "format": "srt"}
        ydl_opts["postprocessors"] = (ydl_opts.get("postprocessors") or []) + [sub_pp]

    # ── clip range ──
    if range_type == "custom" and start_time and end_time:
        try:
            s, e = parse_time(start_time), parse_time(end_time)
            if e <= s:
                _update({"status": "error", "error": "End time must be after start time."})
                return
            ydl_opts["download_ranges"]         = yt_dlp.utils.download_range_func(None, [(s, e)])
            ydl_opts["force_keyframes_at_cuts"]  = True
        except AttributeError:
            # Older yt-dlp – fall back to external downloader args
            try:
                s, e = parse_time(start_time), parse_time(end_time)
                ydl_opts["external_downloader"] = "ffmpeg"
                ydl_opts["external_downloader_args"] = {
                    "ffmpeg_i": ["-ss", str(s), "-t", str(e - s)]
                }
            except Exception as ex:
                _update({"status": "error", "error": f"Clip error: {ex}"}); return
        except Exception as ex:
            _update({"status": "error", "error": f"Clip error: {ex}"}); return

    # ── run yt-dlp ──
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                _update({"status": "error", "error": "yt-dlp returned no info"})
                return

            # Locate the output file
            expected = Path(ydl.prepare_filename(info))
            candidates = [
                expected,
                expected.with_suffix(".mp4"),
                expected.with_suffix(".mp3"),
                expected.with_suffix(".mkv"),
                expected.with_suffix(".webm"),
                expected.with_suffix(".m4a"),
                expected.with_suffix(".wav"),
                expected.with_suffix(".flac"),
                expected.with_suffix(".opus"),
            ]
            found = next((str(c) for c in candidates if c.exists()), None)
            if not found:
                newest = sorted(
                    (f for f in DOWNLOAD_DIR.iterdir()
                     if f.is_file()
                     and f.stat().st_mtime >= dl_start
                     and f.name not in (".history.json",)),
                    key=lambda f: f.stat().st_mtime, reverse=True,
                )
                if newest:
                    found = str(newest[0])

            if not found:
                _update({"status": "error", "error": "Cannot locate output file."})
                return

            # ── FFmpeg scale-down for rendered qualities ──
            if is_rendered and not is_audio:
                _update({"status": "rendering", "percent": 100, "speed": "", "eta": ""})
                _chk()
                src = Path(found)
                dst = src.parent / (src.stem + f"_{quality}p_rendered.mp4")
                cmd = [
                    "ffmpeg", "-y", "-i", str(src),
                    "-vf", f"scale=-2:{quality}",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "23",
                    "-c:a", "aac", "-b:a", "128k", str(dst),
                ]
                try:
                    subprocess.run(cmd, capture_output=True, check=True)
                    try: src.unlink()
                    except Exception: pass
                    found = str(dst)
                except subprocess.CalledProcessError as ex:
                    _update({"status": "error",
                             "error": f"FFmpeg render failed:\n"
                                      + ex.stderr.decode(errors="replace")[-600:]})
                    return
                except FileNotFoundError:
                    _update({"status": "error",
                             "error": "FFmpeg not found – please add it to PATH."})
                    return

            # ── Save to history ──
            fp = Path(found)
            _save_history({
                "filename":  fp.name,
                "filepath":  str(fp),
                "title":     meta_title or (info.get("title") or ""),
                "thumbnail": meta_thumb or (info.get("thumbnail") or ""),
                "platform":  meta_platform or (info.get("extractor_key") or ""),
                "uploader":  meta_uploader or (info.get("uploader") or ""),
                "format":    media_type,
                "quality":   quality,
                "size_bytes": fp.stat().st_size,
                "size_str":   fmt_size(fp.stat().st_size),
                "timestamp":  time.time(),
                "date_str":   time.strftime("%Y-%m-%d %H:%M"),
            })

            _update({"status": "complete", "filename": str(fp)})

    except DownloadCancelled:
        _update({"status": "cancelled", "error": "Download cancelled by user."})
    except yt_dlp.utils.DownloadError as e:
        _update({"status": "error", "error": str(e)})
    except Exception:
        _update({"status": "error", "error": traceback.format_exc()})
    finally:
        with store_lock:
            cancel_store.pop(client_id, None)


# ─────────────────────────────────────────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("\n[*] VidGrab Pro running at http://127.0.0.1:5000\n")
    app.run(debug=True, host="127.0.0.1", port=5000, threaded=True)
