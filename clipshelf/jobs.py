"""Background downloads: a list of jobs run by a couple of worker threads."""
import itertools
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import media, tools

WAITING, RUNNING, DONE, FAILED, CANCELLED = "Waiting", "Downloading", "Done", "Failed", "Cancelled"
_ids = itertools.count(1)


class Job:
    def __init__(self, url, opts, output, title="", thumbnail=None, playlist=False):
        self.id = next(_ids)
        self.url, self.opts, self.output = url, dict(opts), output
        self.title = title or url
        self.thumbnail = thumbnail
        self.playlist = playlist
        self.status, self.stage, self.progress = WAITING, "Waiting to start", 0.0
        self.speed = self.eta = ""
        self.files, self.error = [], ""
        self.item = ""  # "3 of 20" for playlists
        self.proc, self.cancelled = None, False
        self.started = 0.0

    @property
    def finished(self):
        return self.status in (DONE, FAILED, CANCELLED)

    @property
    def folder(self):
        if self.files:
            return str(Path(self.files[-1]).parent)
        return str(Path(self.output).parent)


class Manager:
    def __init__(self, settings):
        self.settings = settings
        self.jobs = []
        self.lock = threading.RLock()
        self.cv = threading.Condition(self.lock)
        self.version = 0  # bumped on every change, so the UI knows when to redraw
        self.ready = threading.Event()  # set once the tools are installed
        self._workers = 0

    def _changed(self):
        self.version += 1

    def add(self, job):
        with self.cv:
            self.jobs.append(job)
            self._changed()
            want = max(1, int(self.settings["parallel"] or 2))
            while self._workers < want:
                self._workers += 1
                threading.Thread(target=self._worker, daemon=True).start()
            self.cv.notify_all()
        return job

    def active(self):
        with self.lock:
            return [j for j in self.jobs if not j.finished]

    def cancel(self, job):
        job.cancelled = True
        with self.lock:
            if job.status == WAITING:
                job.status, job.stage = CANCELLED, "Cancelled"
                self._changed()
        p = job.proc
        if p and p.poll() is None:
            _kill_tree(p)

    def retry(self, job):
        with self.cv:
            if job.status in (FAILED, CANCELLED):
                job.status, job.stage, job.progress, job.error = WAITING, "Waiting to start", 0.0, ""
                job.cancelled, job.speed, job.eta, job.files = False, "", "", []
                if job in self.jobs:
                    self.jobs.remove(job)
                self.jobs.append(job)
                self._changed()
                self.cv.notify_all()

    def remove(self, job):
        with self.lock:
            if job in self.jobs and job.finished:
                self.jobs.remove(job)
                self._changed()

    def clear_finished(self):
        with self.lock:
            self.jobs = [j for j in self.jobs if not j.finished]
            self._changed()

    # ------------------------------------------------------------ worker
    def _next(self):
        with self.cv:
            while True:
                if self.ready.is_set():
                    for j in self.jobs:
                        if j.status == WAITING:
                            j.status, j.stage, j.started = RUNNING, "Starting", time.time()
                            self._changed()
                            return j
                self.cv.wait(1.0)

    def _worker(self):
        while True:
            job = self._next()
            try:
                self._run(job)
            except Exception as e:  # noqa
                job.status, job.error = FAILED, str(e) or type(e).__name__
            finally:
                job.proc = None
                if job.cancelled and job.status != DONE:
                    job.status, job.stage = CANCELLED, "Cancelled"
                    self._cleanup(job)
                elif job.status == FAILED:
                    job.stage = "Failed"
                    self._cleanup(job)
                self._changed()

    def _run(self, job):
        args = media.download_args(job.opts, job.output, self.settings, playlist=job.playlist)
        if job.opts.get("_force"):
            args.insert(1, "--force-overwrites")
        args.insert(1, "--print")
        args.insert(2, "before_dl:TITLE|%(playlist_index|)s|%(n_entries|)s|%(title)s")
        Path(job.output).parent.mkdir(parents=True, exist_ok=True)
        job.stage = "Starting"
        p = tools.popen(args + [job.url])
        job.proc = p
        tail, streams = [], []
        is_audio = job.opts["kind"] == "audio"
        for raw in p.stdout:
            line = raw.strip()
            if job.cancelled:
                _kill_tree(p)
                break
            if line.startswith("TITLE|"):
                _, idx, n, title = (line.split("|", 3) + ["", "", ""])[:4]
                if job.playlist and idx and n:
                    job.item = f"{idx} of {n}"
                    job.progress = 0.0
                    streams = []
                if job.title == job.url:  # batch links: we only learn the name now
                    job.title = f"Playlist ({n} videos)" if job.playlist and n else (title or job.title)
                if job.playlist and title:
                    job.current = title
                self._changed()
                continue
            r = media.parse_line(line)
            if r is None:
                if line:
                    tail = (tail + [line])[-25:]
                continue
            if r[0] == "progress":
                _, pct, speed, eta, stream = r
                if not streams or streams[-1] != stream:
                    streams.append(stream)
                job.speed, job.eta = speed, eta
                if is_audio:
                    job.stage, job.progress = "Downloading audio", pct * 0.9
                elif stream == "video":
                    job.stage, job.progress = "Downloading video", pct * 0.85
                elif stream == "audio":
                    job.stage = "Downloading audio"
                    job.progress = (0.85 if "video" in streams else 0) + pct * (0.1 if "video" in streams else 0.95)
                else:
                    job.stage, job.progress = "Downloading", pct * 0.95
                self._changed()
            elif r[0] == "post":
                name = media.POST_NAMES.get(r[1].replace("FFmpeg", "")) or media.POST_NAMES.get(r[1])
                if name and r[2] == "started":
                    job.stage, job.speed, job.eta = name, "", ""
                    job.progress = max(job.progress, 0.96)
                    self._changed()
            elif r[0] == "file":
                job.files.append(r[1])
                self._changed()
            elif r[0] == "error":
                tail = (tail + [line])[-25:]
        rc = p.wait()
        if job.cancelled:
            return
        if rc == 0 and job.files:
            job.status, job.stage, job.progress, job.speed, job.eta = DONE, "Done", 1.0, "", ""
        elif job.files and job.playlist:
            job.status, job.progress = DONE, 1.0
            job.stage = f"Done. {len(job.files)} saved, some couldn't be downloaded"
        else:
            job.status = FAILED
            job.error = media.friendly_error("\n".join(tail), job.url)

    def _cleanup(self, job):
        """Remove half-downloaded leftovers of this job: only yt-dlp's temporary files
        (.part, .ytdl, .f137.mp4-style pieces) that were created after the job started."""
        import re
        folder = Path(job.output).parent
        stem = Path(job.output).name.split("%(")[0]
        if not stem or job.playlist:
            return  # batch file names aren't known in advance; leftovers there just resume on retry
        temp = re.compile(r"(\.part|\.ytdl|\.temp|\.part-Frag\d+|\.f\d+(-\d+)?\.(mp4|webm|m4a|mkv|mov)(\.part)?)$")
        try:
            for f in folder.iterdir():
                try:
                    if not f.is_file() or f.stat().st_mtime < job.started - 1:
                        continue
                except OSError:
                    continue
                name = f.name
                if not name.startswith(stem):
                    continue
                if temp.search(name) or ".temp." in name or \
                        f.suffix.lower() in (".webp", ".jpg", ".png"):  # leftover thumbnail
                    try:
                        f.unlink()
                    except OSError:
                        pass
        except OSError:
            pass


def _kill_tree(p):
    """Stop yt-dlp and the ffmpeg it may have started."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True,
                           creationflags=tools.NO_WINDOW)
        else:
            p.kill()
    except OSError:
        pass
