"""Settings and app folders. Everything lives in local files; nothing is sent anywhere."""
import json
import os
import sys
import threading
from pathlib import Path

from . import APP_ID


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    d = base / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def tools_dir() -> Path:
    d = data_dir() / "tools"
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_folder() -> str:
    for name in ("Downloads", "Videos"):
        p = Path.home() / name
        if p.is_dir():
            return str(p)
    return str(Path.home())


COOKIE_BROWSERS = ["(none)", "chrome", "edge", "firefox", "brave", "opera", "vivaldi", "chromium"]

DEFAULTS = {
    "last_folder": "",
    "cookies_browser": "(none)",
    "last_ytdlp_update": 0,
    "kind": "video",
    "video_format": "mp4",
    "audio_format": "wav",
    "resolution": "best",
    "mp3_bitrate": "320",
    "parallel": 2,
}


class Settings:
    def __init__(self):
        self._file = data_dir() / "settings.json"
        self._lock = threading.Lock()
        self._d = dict(DEFAULTS)
        try:
            self._d.update(json.loads(self._file.read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def __getitem__(self, k):
        return self._d.get(k, DEFAULTS.get(k))

    def __setitem__(self, k, v):
        with self._lock:
            self._d[k] = v
            try:
                tmp = self._file.with_suffix(".tmp")
                tmp.write_text(json.dumps(self._d, indent=1), "utf-8")
                os.replace(tmp, self._file)
            except OSError:
                pass

    @property
    def folder(self):
        f = self["last_folder"]
        return f if f and os.path.isdir(f) else default_folder()
