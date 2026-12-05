"""Talking to yt-dlp: read a link's info, build the download command, follow its progress."""
import json
import re
import urllib.parse

from . import tools

VIDEO_FORMATS = {  # key: (label, description)
    "mp4": ("MP4", "Plays everywhere. Best choice for most people."),
    "mkv": ("MKV", "Original quality streams, nothing converted."),
    "webm": ("WebM", "Web format (VP9/AV1), smaller files."),
    "mov": ("MOV", "For Apple devices and video editors."),
}
AUDIO_FORMATS = {
    "wav": ("WAV", "Uncompressed. Best for editing and music software."),
    "mp3": ("MP3", "Small and plays on anything."),
    "aac": ("AAC", "Good quality, small files (.m4a). Great for Apple devices."),
}
RESOLUTIONS = [("best", "Best"), ("2160", "4K"), ("1440", "1440p"), ("1080", "1080p"), ("720", "720p"),
               ("480", "480p"), ("360", "360p")]
MP3_BITRATES = ["320", "256", "192", "128"]

_URL = re.compile(r"https?://[^\s<>\"']+", re.I)


def find_links(text):
    """Every http(s) link in pasted text, in order, without duplicates."""
    out = []
    for m in _URL.finditer(text or ""):
        u = m.group(0).rstrip(").,;]")
        if u not in out:
            out.append(u)
    return out


def site_of(url):
    host = urllib.parse.urlparse(url).netloc.lower()
    for key, name in (("youtu", "YouTube"), ("instagram", "Instagram"), ("tiktok", "TikTok")):
        if key in host:
            return name
    return host.replace("www.", "") or "link"


def is_playlist_link(url):
    """A YouTube playlist link without a specific video in it."""
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    return "list" in q and "v" not in q and "youtu" in url


def common_args(settings):
    args = ["--no-warnings", *tools.js_runtime_args()]
    b = settings["cookies_browser"]
    if b and b != "(none)":
        args += ["--cookies-from-browser", b]
    return args


class LinkError(Exception):
    pass


def friendly_error(text, url=""):
    """Turn yt-dlp's error output into something a person can act on."""
    t = text or ""
    low = t.lower()
    site = site_of(url) if url else "The site"
    if "sign in to confirm" in low or "not a bot" in low:
        return ("YouTube wants to check you're not a bot. Open Settings (top right), choose the browser "
                "you use YouTube in under 'Use my browser's login', and try again.")
    if ("login" in low or "cookies" in low or "log in" in low or "rate-limit" in low) and \
            ("instagram" in low or site == "Instagram"):
        return ("Instagram needs you to be logged in. Open Settings (top right), pick the browser you're "
                "logged into Instagram with under 'Use my browser's login', then try again.")
    if "private" in low:
        return f"This {site} post is private. If you can see it when logged in, set 'Use my browser's login' in Settings."
    if "unsupported url" in low:
        return "That link isn't a video page this app can read. Copy the link from the video's Share button."
    if "video unavailable" in low or "not available" in low or "removed" in low:
        return "That video isn't available (it may be removed, private or blocked in your country)."
    if "age" in low and ("restrict" in low or "confirm your age" in low):
        return "This video is age-restricted. Set 'Use my browser's login' in Settings (logged into YouTube), then retry."
    if "http error 403" in low:
        return (f"{site} refused the download (this happens now and then). Try again in a minute. If it keeps "
                "happening, open Settings and click 'Update download tools'.")
    if "unable to download webpage" in low or "getaddrinfo" in low or "timed out" in low:
        return "Couldn't reach the site. Check your internet connection and try again."
    lines = [l for l in t.splitlines() if l.startswith("ERROR")]
    msg = (lines[-1] if lines else (t.strip().splitlines() or ["Unknown error"])[-1])
    return re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?([\w-]+:\s*)?", "", msg)[:400]


def fetch_info(url, settings):
    """Title, uploader, description, thumbnail and available resolutions of a link."""
    exe = tools.find("yt-dlp")
    if not exe:
        raise LinkError("The download tools aren't installed yet.")
    args = [exe, "-J", "--skip-download", *common_args(settings)]
    if is_playlist_link(url):
        args += ["--flat-playlist", "--yes-playlist"]
    else:
        args += ["--no-playlist"]
    r = tools.run(args + [url], timeout=120)
    if r.returncode != 0 or not r.stdout.strip():
        raise LinkError(friendly_error(r.stderr or r.stdout, url))
    d = json.loads(r.stdout)
    if d.get("_type") == "playlist":
        entries = [e for e in d.get("entries") or [] if e]
        thumbs = d.get("thumbnails") or (entries[0].get("thumbnails") if entries else None) or []
        return {"url": url, "playlist": True, "count": len(entries), "title": d.get("title") or "Playlist",
                "uploader": d.get("uploader") or d.get("channel") or "", "duration": 0,
                "description": d.get("description") or "", "thumbnail": _best_thumb(thumbs, d.get("thumbnail")),
                "max_res": 2160, "site": site_of(url)}
    heights = [min(f.get("width") or 10 ** 5, f.get("height") or 0) for f in d.get("formats") or []
               if f.get("vcodec") not in (None, "none") and f.get("height")]
    if not heights and d.get("height"):
        heights = [min(d.get("width") or 10 ** 5, d["height"])]
    return {"url": d.get("webpage_url") or url, "playlist": False, "count": 1,
            "title": d.get("title") or d.get("fulltitle") or "Untitled",
            "uploader": d.get("uploader") or d.get("channel") or d.get("creator") or "",
            "duration": d.get("duration") or 0, "description": d.get("description") or "",
            "thumbnail": _best_thumb(d.get("thumbnails") or [], d.get("thumbnail")),
            "max_res": max(heights) if heights else 0, "has_video": bool(heights), "site": site_of(url),
            "views": d.get("view_count"), "date": d.get("upload_date") or ""}


def _best_thumb(thumbs, fallback=None):
    good = [t for t in thumbs if t.get("url") and not t["url"].endswith(".webp")] or \
           [t for t in thumbs if t.get("url")]
    if not good:
        return fallback
    good.sort(key=lambda t: ((t.get("width") or 0) <= 1280, t.get("width") or 0, t.get("preference") or 0))
    return good[-1]["url"]


def available_resolutions(max_res):
    """Resolution choices for a video whose largest size is max_res (0 = unknown: offer them all)."""
    out = []
    for key, label in RESOLUTIONS:
        if key == "best" or not max_res or int(key) <= max_res or (int(key) == 2160 and max_res >= 2000):
            out.append((key, label))
    return out


def extension(opts):
    if opts["kind"] == "audio":
        return {"wav": "wav", "mp3": "mp3", "aac": "m4a"}[opts["audio_format"]]
    return opts["video_format"]


def download_args(opts, output_template, settings, playlist=False):
    """The yt-dlp command line for these choices."""
    exe = tools.find("yt-dlp")
    args = [exe, *common_args(settings), "--newline", "--progress", "--no-mtime", "--windows-filenames",
            "--progress-template", "download:PROG|%(progress._percent_str)s|%(progress._speed_str)s|"
                                   "%(progress._eta_str)s|%(info.vcodec)s|%(info.acodec)s|%(progress.status)s",
            "--progress-template", "postprocess:POST|%(progress.postprocessor)s|%(progress.status)s",
            "--print", "after_move:FILE|%(filepath)s", "--no-simulate",
            "-o", output_template]
    ff = tools.find("ffmpeg")
    if ff:
        from pathlib import Path
        args += ["--ffmpeg-location", str(Path(ff).parent)]
    args += ["--yes-playlist"] if playlist else ["--no-playlist"]
    if opts["kind"] == "audio":
        fmt = opts["audio_format"]
        args += ["-f", "ba/b", "-x", "--embed-metadata"]
        if fmt == "wav":
            args += ["--audio-format", "wav"]
        elif fmt == "mp3":
            args += ["--audio-format", "mp3", "--audio-quality", f"{opts.get('mp3_bitrate') or 320}K",
                     "--embed-thumbnail", "--convert-thumbnails", "jpg"]
        else:
            args += ["--audio-format", "m4a", "--embed-thumbnail", "--convert-thumbnails", "jpg"]
        return args
    res = opts.get("resolution") or "best"
    cap = "" if res == "best" else f":{res}"
    fmt = opts["video_format"]
    sort = {"mp4": f"res{cap},vcodec:h264,acodec:aac", "mov": f"res{cap},vcodec:h264,acodec:aac",
            "webm": f"res{cap},vcodec:vp9,acodec:opus", "mkv": f"res{cap}"}[fmt]
    args += ["-f", "bv*+ba/b", "-S", sort, "--embed-metadata"]
    if fmt == "mov":
        args += ["--merge-output-format", "mp4", "--remux-video", "mov"]
    else:
        args += ["--merge-output-format", fmt, "--remux-video", fmt]
    return args


def parse_line(line):
    """One line of yt-dlp output -> ('progress', pct, speed, eta, stream) | ('post', name) | ('file', path) |
    ('error', text) | None."""
    if line.startswith("PROG|"):
        parts = (line.split("|") + [""] * 8)[1:8]
        pct, speed, eta, vcodec, acodec, status = [p.strip() for p in parts[:6]]
        try:
            p = float(pct.rstrip("%")) / 100
        except ValueError:
            p = 1.0 if status == "finished" else 0.0
        stream = "audio" if vcodec in ("none", "") and acodec not in ("none", "") else "video"
        if vcodec not in ("none", "") and acodec not in ("none", ""):
            stream = "both"
        return ("progress", p, "" if "Unknown" in speed or speed == "NA" else speed,
                "" if "Unknown" in eta or eta == "NA" else eta, stream)
    if line.startswith("POST|"):
        parts = (line.split("|") + ["", ""])[1:3]
        return ("post", parts[0].strip(), parts[1].strip())
    if line.startswith("FILE|"):
        return ("file", line[5:].strip())
    if line.startswith("ERROR"):
        return ("error", line)
    return None


POST_NAMES = {"Merger": "Joining video and audio", "ExtractAudio": "Converting audio",
              "VideoRemuxer": "Finishing the file", "VideoConvertor": "Converting video",
              "EmbedThumbnail": "Adding cover art", "FFmpegMetadata": "Adding details",
              "Metadata": "Adding details", "FixupM3u8": "Fixing up", "MoveFiles": "Saving"}
