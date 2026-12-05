"""Locates (and on Windows, fetches) the helper programs: yt-dlp, ffmpeg, deno.

yt-dlp does the downloading; it needs a JavaScript runtime (deno) for YouTube and
ffmpeg to merge video + audio and convert formats. They're downloaded once from
their official GitHub releases into the app's data folder, and yt-dlp updates
itself daily because the sites change often.
"""
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from . import net
from .config import tools_dir

IS_WIN = sys.platform == "win32"
EXE = ".exe" if IS_WIN else ""

SOURCES = {
    "yt-dlp": ("https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe", None),
    "deno": ("https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip",
             ["deno.exe"]),
    "ffmpeg": ("https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
               ["ffmpeg.exe", "ffprobe.exe"]),
}

NO_WINDOW = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW: no console flashes


def find(name) -> str | None:
    local = tools_dir() / (name + EXE)
    if local.exists():
        return str(local)
    return shutil.which(name)


def missing():
    return [n for n in ("yt-dlp", "ffmpeg", "deno") if not find(n)
            and not (n == "deno" and not IS_WIN and shutil.which("node"))]


def env():
    """Environment for child processes: our tools folder first on PATH."""
    e = dict(os.environ)
    e["PATH"] = str(tools_dir()) + os.pathsep + e.get("PATH", "")
    e["PYTHONIOENCODING"] = "utf-8"
    return e


def js_runtime_args():
    if find("deno"):
        return []  # yt-dlp finds deno on PATH by default
    if shutil.which("node"):
        return ["--js-runtimes", "node"]
    return []


def install(names, progress=None):
    """Download the named tools. progress(text, fraction)."""
    td = tools_dir()
    for name in names:
        url, members = SOURCES[name]
        def cb(done, total, name=name):
            if progress:
                mb = done / 1e6
                txt = f"Downloading {name}: {mb:.0f} MB" + (f" of {total/1e6:.0f} MB" if total else "")
                progress(txt, done / total if total else 0)
        if members is None:
            net.download(url, td / (name + ".exe"), cb)
            continue
        zpath = td / (name + ".zip")
        net.download(url, zpath, cb)
        if progress:
            progress(f"Unpacking {name}...", 1.0)
        with zipfile.ZipFile(zpath) as z:
            for info in z.infolist():
                base = info.filename.rsplit("/", 1)[-1]
                if base in members:
                    with z.open(info) as src, open(td / base, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        zpath.unlink(missing_ok=True)


def run(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env(), creationflags=NO_WINDOW, **kw)


def popen(args, **kw):
    return subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", env=env(),
                            creationflags=NO_WINDOW, bufsize=1, **kw)


def update_ytdlp(settings, force=False):
    """Self-update yt-dlp at most once a day. Returns message or None."""
    exe = find("yt-dlp")
    if not exe:
        return None
    if not force and time.time() - (settings["last_ytdlp_update"] or 0) < 86400:
        return None
    if not exe.startswith(str(tools_dir())):
        return None  # not ours to update (system install)
    r = run([exe, "-U"], timeout=180)
    settings["last_ytdlp_update"] = time.time()
    lines = [l for l in (r.stdout or "").splitlines() if l.strip()]
    return lines[-1] if lines else None


def ytdlp_version():
    exe = find("yt-dlp")
    if not exe:
        return "not installed"
    try:
        return run([exe, "--version"], timeout=30).stdout.strip()
    except Exception as e:  # noqa
        return f"error: {e}"
