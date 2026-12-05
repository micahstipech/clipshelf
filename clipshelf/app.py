"""Clip Shelf: paste a link, pick a format, download. A friendly window around yt-dlp."""
import io
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from . import APP_NAME, VERSION, media, net, tools
from . import widgets as W
from .config import COOKIE_BROWSERS, Settings
from .jobs import CANCELLED, DONE, FAILED, RUNNING, WAITING, Job, Manager

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:  # thumbnails are optional
    Image = None

HERE = Path(__file__).parent
WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(s, maxlen=150):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s or "")).strip()
    s = re.sub(r"\s+", " ", s).rstrip(". ")
    if s.upper() in WIN_RESERVED:
        s = "_" + s
    return s[:maxlen].rstrip(". ") or "download"


def open_path(p):
    try:
        if sys.platform == "win32":
            os.startfile(p)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", p])
        else:
            subprocess.Popen(["xdg-open", p])
    except OSError:
        pass


def reveal(p):
    if sys.platform == "win32" and os.path.isfile(p):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
    else:
        open_path(p if os.path.isdir(p) else os.path.dirname(p))


def thumb_image(url, w, h, radius=12):
    """Download a thumbnail and fit it into w x h with rounded corners (PIL image), or None."""
    if not url or Image is None:
        return None
    try:
        im = Image.open(io.BytesIO(net.get(url, timeout=20, retries=2))).convert("RGB")
    except Exception:
        return None
    im.thumbnail((w, h), Image.LANCZOS)
    canvas = Image.new("RGB", (w, h), W.SURFACE2)
    canvas.paste(im, ((w - im.width) // 2, (h - im.height) // 2))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    out = Image.new("RGB", (w, h), W.SURFACE)
    out.paste(canvas, (0, 0), mask)
    return out


class Thumb(tk.Canvas):
    """A thumbnail box with a placeholder until the picture arrives."""

    def __init__(self, parent, app, w, h):
        super().__init__(parent, width=w, height=h, bg=parent["bg"], highlightthickness=0, bd=0)
        self.app, self.w, self.h, self._img, self._url = app, w, h, None, None
        self.placeholder()

    def placeholder(self, text=""):
        self.delete("all")
        W.round_rect(self, 0, 0, self.w, self.h, W.S(12), fill=W.SURFACE2, outline=W.SURFACE2)
        cx, cy, r = self.w // 2, self.h // 2, min(self.w, self.h) // 6
        self.create_polygon(cx - r * 0.6, cy - r, cx - r * 0.6, cy + r, cx + r, cy, fill=W.FAINT, outline="")
        if text:
            self.create_text(cx, self.h - W.S(16), text=text, fill=W.FAINT, font=W.font(9))

    def load(self, url):
        self._url = url
        self.placeholder()
        if not url:
            return

        def work():
            im = thumb_image(url, self.w, self.h, W.S(12))
            if im is not None:
                self.app.call(lambda: self._show(url, im))
        threading.Thread(target=work, daemon=True).start()

    def _show(self, url, im):
        if url != self._url or not self.winfo_exists():
            return
        self._img = ImageTk.PhotoImage(im)
        self.delete("all")
        self.create_image(0, 0, image=self._img, anchor="nw")


# ====================================================================== pages
class Page(tk.Frame):
    def __init__(self, app):
        super().__init__(app.body, bg=W.BG)
        self.app = app

    def on_show(self):
        pass

    def on_change(self):
        """Called when downloads change."""


def column(parent, width=820):
    """A centred column at most `width` pixels wide (grows with its content, so it also works when scrolled)."""
    outer = tk.Frame(parent, bg=parent["bg"])
    inner = tk.Frame(outer, bg=parent["bg"])
    inner.pack(fill="both", expand=True, padx=W.S(24))

    def resize(e):
        pad = max(W.S(24), (e.width - W.S(width)) // 2)
        if int(inner.pack_info().get("padx", 0)) != pad:
            inner.pack_configure(padx=pad)
    outer.bind("<Configure>", resize)
    return outer, inner


class LinkPage(Page):
    """Step 1: paste a link, see what it is."""

    def __init__(self, app):
        super().__init__(app)
        outer, col = column(self, 860)
        outer.pack(fill="both", expand=True)
        self.col = col
        W.label(col, "Download a video or its audio", 22, True).pack(anchor="w", pady=(W.S(34), W.S(4)))
        W.label(col, "Paste a link from YouTube, Instagram or TikTok.", 12, fg=W.MUTED).pack(anchor="w")
        row = tk.Frame(col, bg=W.BG)
        row.pack(fill="x", pady=(W.S(18), W.S(6)))
        self.paste_btn = W.Button(row, "Paste", self.paste, kind="primary", size=12, padx=26)
        self.paste_btn.pack(side="right", padx=(W.S(10), 0))
        self.entry = W.Entry(row, "https://www.youtube.com/watch?v=...", size=13)
        self.entry.pack(side="left", fill="x", expand=True)
        self.after_idle(lambda: (self.paste_btn.configure(height=self.entry.winfo_reqheight()),
                                 self.paste_btn.draw()))
        self.entry.e.bind("<Return>", lambda e: self.load(force=True))
        self.entry.var.trace_add("write", lambda *a: self._typed())
        self.hint = W.label(col, "Tip: copy the link from the video's Share button. Got lots of links? "
                                 "Use Batch download (top right).", 10, fg=W.FAINT)
        self.hint.pack(anchor="w")

        self.card = tk.Frame(col, bg=W.SURFACE)
        self.state = tk.Frame(self.card, bg=W.SURFACE)
        self.info = None
        self._loaded_url = None
        self._job = 0
        self._after = None

    # -------------------------------------------------------------- input
    def paste(self):
        try:
            text = self.app.root.clipboard_get()
        except tk.TclError:
            text = ""
        links = media.find_links(text)
        if not links:
            self.show_error("There's no link on your clipboard. Copy the video's link first, then click Paste.")
            return
        self.entry.set(links[0] if len(links) == 1 else text.strip())
        self.load(force=True)

    def _typed(self):
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(450, self.load)

    def load(self, force=False):
        self._after = None
        text = self.entry.get()
        links = media.find_links(text)
        if len(links) > 1:
            self.show_many(links)
            return
        if not links:
            if force and text:
                self.show_error("That doesn't look like a link. It should start with https://")
            elif not text:
                self.clear()
            return
        url = links[0]
        if url == self._loaded_url and not force:
            return
        self._loaded_url = url
        self._job += 1
        job = self._job
        self.show_loading(url)
        app = self.app

        def work():
            app.manager.ready.wait()
            try:
                info = media.fetch_info(url, app.settings)
                app.call(lambda: job == self._job and self.show_info(info))
            except Exception as e:  # noqa
                msg = str(e) or "Couldn't read that link."
                app.call(lambda: job == self._job and self.show_error(msg, retry=True))
        threading.Thread(target=work, daemon=True).start()

    # -------------------------------------------------------------- states
    def _card(self):
        for w in self.state.winfo_children():
            w.destroy()
        if not self.card.winfo_ismapped():
            self.card.pack(fill="x", pady=(W.S(22), 0))
            self.state.pack(fill="both", expand=True, padx=W.S(20), pady=W.S(20))
        return self.state

    def clear(self):
        self.info = None
        self._loaded_url = None
        self._job += 1
        self.card.pack_forget()

    def show_loading(self, url):
        self.info = None
        s = self._card()
        row = tk.Frame(s, bg=W.SURFACE)
        row.pack(fill="x")
        Thumb(row, self.app, W.S(320), W.S(180)).pack(side="left")
        right = tk.Frame(row, bg=W.SURFACE)
        right.pack(side="left", fill="both", expand=True, padx=(W.S(20), 0))
        W.label(right, f"Looking up this {media.site_of(url)} link...", 13, True).pack(anchor="w")
        W.label(right, url, 10, fg=W.FAINT, wraplength=W.S(380), justify="left").pack(anchor="w", pady=(W.S(6), 0))
        bar = W.ProgressBar(right, 6, 300)
        bar.pack(anchor="w", fill="x", pady=(W.S(18), 0))
        self._spin(bar, 0)

    def _spin(self, bar, step):
        if not bar.winfo_exists() or self.info is not None:
            return
        bar.set(((step % 40) + 1) / 40)
        self.after(60, lambda: self._spin(bar, step + 1))

    def show_error(self, msg, retry=False):
        self.info = None
        s = self._card()
        W.label(s, "Couldn't use that link", 13, True, fg=W.BAD).pack(anchor="w")
        W.label(s, msg, 11, fg=W.TEXT, wraplength=W.S(760), justify="left").pack(anchor="w", pady=(W.S(6), 0))
        if retry:
            row = tk.Frame(s, bg=W.SURFACE)
            row.pack(anchor="w", pady=(W.S(14), 0))
            W.Button(row, "Try again", lambda: self.load(force=True), size=10).pack(side="left")
            W.Button(row, "Settings", self.app.open_settings, kind="ghost", size=10).pack(side="left",
                                                                                         padx=W.S(8))

    def show_many(self, links):
        self.info = None
        self._loaded_url = None
        s = self._card()
        W.label(s, f"You pasted {len(links)} links", 13, True).pack(anchor="w")
        W.label(s, "To download several videos at once, use Batch download.", 11, fg=W.MUTED).pack(
            anchor="w", pady=(W.S(4), W.S(14)))
        W.Button(s, f"Batch download {len(links)} links", lambda: self.app.open_batch("\n".join(links)),
                 kind="primary", size=11).pack(anchor="w")

    def show_info(self, info):
        self.info = info
        s = self._card()
        top = tk.Frame(s, bg=W.SURFACE)
        top.pack(fill="x")
        th = Thumb(top, self.app, W.S(320), W.S(180))
        th.pack(side="left", anchor="n")
        th.load(info.get("thumbnail"))
        right = tk.Frame(top, bg=W.SURFACE)
        right.pack(side="left", fill="both", expand=True, padx=(W.S(20), 0))
        tag = info["site"] + ("  ·  Playlist" if info["playlist"] else "")
        W.label(right, tag.upper(), 9, True, fg=W.ACCENT).pack(anchor="w")
        W.label(right, info["title"], 15, True, wraplength=W.S(440), justify="left").pack(anchor="w",
                                                                                        pady=(W.S(2), W.S(6)))
        bits = [info.get("uploader") or ""]
        if info["playlist"]:
            bits.append(f"{info['count']} videos")
        else:
            bits += [W.fmt_duration(info.get("duration")),
                     (W.fmt_count(info.get("views")) + " views") if info.get("views") else ""]
            d = info.get("date") or ""
            if len(d) == 8:
                bits.append(f"{d[:4]}-{d[4:6]}-{d[6:]}")
            if info.get("max_res"):
                bits.append({2160: "up to 4K"}.get(info["max_res"], f"up to {info['max_res']}p")
                            if info["max_res"] < 2000 else "up to 4K")
            elif not info.get("has_video"):
                bits.append("audio only")
        W.label(right, "   ·   ".join(b for b in bits if b), 10, fg=W.MUTED, wraplength=W.S(440),
                justify="left").pack(anchor="w")
        if info.get("description"):
            box, t = W.dark_text(s, height=5)
            box.pack(fill="x", pady=(W.S(16), 0))
            W.set_text(t, info["description"].strip())
        bottom = tk.Frame(s, bg=W.SURFACE)
        bottom.pack(fill="x", pady=(W.S(16), 0))
        W.label(bottom, "Is this the right one?", 11, fg=W.MUTED).pack(side="left")
        W.Button(bottom, "Next: choose format  →", lambda: self.app.show_format({"mode": "single", "info": info}),
                 kind="primary", size=12, padx=26).pack(side="right")
        W.Button(bottom, "Clear", lambda: (self.entry.set(""), self.clear(), self.entry._focus_out()),
                 kind="ghost", size=10).pack(side="right", padx=W.S(10))


class FormatPage(Page):
    """Step 2: video or audio, which format, which quality. Then choose where to save."""

    def __init__(self, app, ctx):
        super().__init__(app)
        self.ctx = ctx
        self.kind = "video"
        self.fmt = {"video": "mp4", "audio": "wav"}
        self.res = "best"
        self.bitrate = "320"
        sf = W.ScrollFrame(self)
        sf.pack(fill="both", expand=True)
        outer, col = column(sf.inner, 860)
        outer.pack(fill="both", expand=True)
        self.col = col
        self.sf = sf

        nav = tk.Frame(col, bg=W.BG)
        nav.pack(fill="x", pady=(W.S(18), 0))
        W.Button(nav, "←  Back", app.go_home if ctx["mode"] == "single" else app.go_home, kind="ghost",
                 size=10).pack(side="left")

        # what's being downloaded
        summ = tk.Frame(col, bg=W.SURFACE)
        summ.pack(fill="x", pady=(W.S(10), W.S(6)))
        inner = tk.Frame(summ, bg=W.SURFACE)
        inner.pack(fill="x", padx=W.S(16), pady=W.S(14))
        if ctx["mode"] == "single":
            info = ctx["info"]
            th = Thumb(inner, app, W.S(160), W.S(90))
            th.pack(side="left")
            th.load(info.get("thumbnail"))
            t = tk.Frame(inner, bg=W.SURFACE)
            t.pack(side="left", fill="x", expand=True, padx=(W.S(16), 0))
            W.label(t, info["title"], 13, True, wraplength=W.S(560), justify="left").pack(anchor="w")
            sub = info.get("uploader") or ""
            if info["playlist"]:
                sub += f"   ·   all {info['count']} videos in this playlist"
            elif info.get("duration"):
                sub += "   ·   " + W.fmt_duration(info["duration"])
            W.label(t, sub.strip(" ·"), 10, fg=W.MUTED).pack(anchor="w", pady=(W.S(4), 0))
        else:
            links = ctx["links"]
            W.label(inner, f"Batch: {len(links)} link{'s' if len(links) != 1 else ''}", 13, True).pack(anchor="w")
            show = "\n".join(links[:3]) + (f"\n...and {len(links) - 3} more" if len(links) > 3 else "")
            W.label(inner, show, 9, fg=W.MUTED, justify="left").pack(anchor="w", pady=(W.S(4), 0))

        # step 1
        self._heading("1", "Video or audio?")
        self.kind_chips = W.ChipGroup(col, [("video", "Video", "Picture and sound"),
                                            ("audio", "Audio only", "Just the sound")],
                                      "video", self.set_kind, size=13, width=W.S(230))
        self.kind_chips.pack(anchor="w")
        # step 2
        self._heading("2", "Format")
        self.fmt_box = tk.Frame(col, bg=W.BG)
        self.fmt_box.pack(fill="x")
        # step 3
        self.q_head = self._heading("3", "Quality")
        self.q_box = tk.Frame(col, bg=W.BG)
        self.q_box.pack(fill="x")

        bottom = tk.Frame(col, bg=W.BG)
        bottom.pack(fill="x", pady=(W.S(30), W.S(30)))
        n = len(ctx["links"]) if ctx["mode"] == "batch" else 0
        text = f"Download {n} file{'s' if n != 1 else ''}" if n else "Download"
        self.go = W.Button(bottom, text, self.download, kind="primary", size=13, padx=34)
        self.go.pack(side="right")
        self.where = W.label(bottom, "You'll choose where to save next.", 10, fg=W.FAINT)
        self.where.pack(side="right", padx=W.S(14))
        self.set_kind("video")
        if ctx["mode"] == "single" and not ctx["info"]["playlist"] and ctx["info"].get("has_video") is False:
            self.kind_chips.set("audio")
            self.kind_chips.enable("video", False)

    def _heading(self, n, text):
        h = tk.Frame(self.col, bg=W.BG)
        h.pack(fill="x", pady=(W.S(24), W.S(10)))
        c = tk.Canvas(h, width=W.S(26), height=W.S(26), bg=W.BG, highlightthickness=0)
        c.create_oval(1, 1, W.S(25), W.S(25), fill=W.ACCENT, outline="")
        c.create_text(W.S(13), W.S(13), text=n, fill="#ffffff", font=W.font(10, True))
        c.pack(side="left")
        W.label(h, text, 14, True).pack(side="left", padx=(W.S(10), 0))
        return h

    def set_kind(self, kind):
        self.kind = kind
        for w in self.fmt_box.winfo_children():
            w.destroy()
        table = media.VIDEO_FORMATS if kind == "video" else media.AUDIO_FORMATS
        short = {"mp4": "Plays everywhere", "mkv": "Original quality", "webm": "Smaller files",
                 "mov": "Apple & editing", "wav": "Best quality", "mp3": "Small, plays anywhere",
                 "aac": "Small, great quality"}
        g = W.ChipGroup(self.fmt_box, [(k, v[0], short[k]) for k, v in table.items()], self.fmt[kind],
                        self.set_fmt, size=12, width=W.S(170))
        g.pack(anchor="w")
        self.fmt_desc = W.label(self.fmt_box, "", 10, fg=W.MUTED)
        self.fmt_desc.pack(anchor="w", pady=(W.S(8), 0))
        self.set_fmt(self.fmt[kind])

    def set_fmt(self, fmt):
        self.fmt[self.kind] = fmt
        table = media.VIDEO_FORMATS if self.kind == "video" else media.AUDIO_FORMATS
        self.fmt_desc.configure(text=table[fmt][1])
        self._quality()

    def _quality(self):
        for w in self.q_box.winfo_children():
            w.destroy()
        head = self.q_head.winfo_children()[1]
        if self.kind == "video":
            head.configure(text="Resolution")
            single = self.ctx["mode"] == "single" and not self.ctx["info"]["playlist"]
            max_res = self.ctx["info"].get("max_res") if single else 0
            opts = [(k, l, {"best": "Highest", "2160": "Ultra HD", "1440": "Quad HD", "1080": "Full HD",
                            "720": "HD", "480": "SD", "360": "Small"}[k]) for k, l in media.RESOLUTIONS]
            g = W.ChipGroup(self.q_box, opts, self.res, self._set_res, size=11, width=W.S(98))
            g.pack(anchor="w")
            allowed = {k for k, _ in media.available_resolutions(max_res)}
            for k, _, _ in opts:
                g.enable(k, k in allowed)
            if self.res not in allowed:
                g.set("best")
            if single and max_res:
                top = "4K" if max_res >= 2000 else f"{max_res}p"
                note = f"This video goes up to {top}. Best gets the highest available."
            else:
                note = "If a video isn't available in that size, the next size down is used."
            if self.fmt["video"] in ("mp4", "mov") and self.res in ("best", "2160", "1440"):
                note += ("  Above 1080p, YouTube only has VP9/AV1 video; it's saved in an MP4/MOV file, "
                         "which plays in modern players.")
            W.label(self.q_box, note, 10, fg=W.MUTED, wraplength=W.S(780), justify="left").pack(
                anchor="w", pady=(W.S(8), 0))
        elif self.fmt["audio"] == "mp3":
            head.configure(text="Quality")
            g = W.ChipGroup(self.q_box, [(b, f"{b} kbps", {"320": "Best", "256": "Great", "192": "Good",
                                                           "128": "Smallest"}[b]) for b in media.MP3_BITRATES],
                            self.bitrate, lambda b: setattr(self, "bitrate", b), size=11, width=W.S(120))
            g.pack(anchor="w")
        else:
            head.configure(text="Quality")
            W.label(self.q_box, "Keeps the full quality of the original. Nothing to choose here.", 11,
                    fg=W.MUTED).pack(anchor="w")

    def _set_res(self, r):
        self.res = r
        self._quality()

    def options(self):
        return {"kind": self.kind, "video_format": self.fmt["video"], "audio_format": self.fmt["audio"],
                "resolution": self.res, "mp3_bitrate": self.bitrate}

    def download(self):
        app, s, opts = self.app, self.app.settings, self.options()
        ext = media.extension(opts)
        if self.ctx["mode"] == "single" and not self.ctx["info"]["playlist"]:
            info = self.ctx["info"]
            label = (media.VIDEO_FORMATS if opts["kind"] == "video" else media.AUDIO_FORMATS)[
                opts["video_format"] if opts["kind"] == "video" else opts["audio_format"]][0]
            path = filedialog.asksaveasfilename(
                parent=app.root, title="Save as", initialdir=s.folder, initialfile=f"{safe_name(info['title'])}.{ext}",
                defaultextension=f".{ext}", filetypes=[(f"{label} file", f"*.{ext}")])
            if not path:
                return
            path = str(Path(path).with_suffix("")) if path.lower().endswith(f".{ext}") else path
            s["last_folder"] = str(Path(path).parent)
            out = path.replace("%", "%%") + ".%(ext)s"
            opts["_force"] = True  # you already agreed to replace an existing file in the Save dialog
            job = app.manager.add(Job(info["url"], opts, out, info["title"], info.get("thumbnail")))
            app.show_progress(job)
            return
        folder = filedialog.askdirectory(parent=app.root, title="Choose a folder to save the downloads in",
                                         initialdir=s.folder, mustexist=False)
        if not folder:
            return
        s["last_folder"] = folder
        template = os.path.join(folder.replace("%", "%%"), "%(title).150B.%(ext)s")
        if self.ctx["mode"] == "single":  # a whole playlist
            info = self.ctx["info"]
            ptemplate = os.path.join(folder.replace("%", "%%"), safe_name(info["title"]).replace("%", "%%"),
                                     "%(playlist_index)03d - %(title).140B.%(ext)s")
            job = app.manager.add(Job(info["url"], opts, ptemplate, info["title"], info.get("thumbnail"),
                                      playlist=True))
            app.show_progress(job)
            return
        for url in self.ctx["links"]:
            app.manager.add(Job(url, opts, template, playlist=media.is_playlist_link(url)))
        app.show_downloads(note=f"Started {len(self.ctx['links'])} downloads into {folder}. They run in the "
                                f"background, so you can keep using the app.")


class ProgressPage(Page):
    """One download's progress, then what to do with the file."""

    def __init__(self, app, job):
        super().__init__(app)
        self.job = job
        outer, col = column(self, 760)
        outer.pack(fill="both", expand=True)
        self.col = col
        self.th = Thumb(col, app, W.S(384), W.S(216))
        self.th.pack(pady=(W.S(36), W.S(16)))
        self.th.load(job.thumbnail)
        self.title = W.label(col, job.title, 16, True, wraplength=W.S(700), justify="center")
        self.title.pack()
        o = job.opts
        if o["kind"] == "video":
            res = dict(media.RESOLUTIONS).get(o["resolution"], "Best")
            what = f"{media.VIDEO_FORMATS[o['video_format']][0]} video  ·  {res if res != 'Best' else 'best quality'}"
        else:
            what = f"{media.AUDIO_FORMATS[o['audio_format']][0]} audio"
            if o["audio_format"] == "mp3":
                what += f"  ·  {o['mp3_bitrate']} kbps"
        W.label(col, what, 10, fg=W.MUTED).pack(pady=(W.S(4), W.S(22)))
        self.bar = W.ProgressBar(col, 10, 600)
        self.bar.pack(fill="x")
        self.status = W.label(col, "", 11, fg=W.TEXT)
        self.status.pack(pady=(W.S(12), 0))
        self.detail = W.label(col, "", 10, fg=W.MUTED, wraplength=W.S(700), justify="center")
        self.detail.pack(pady=(W.S(4), 0))
        self.buttons = tk.Frame(col, bg=W.BG)
        self.buttons.pack(pady=(W.S(24), 0))
        self._state = None
        self.on_change()

    def _btns(self, *specs):
        for w in self.buttons.winfo_children():
            w.destroy()
        for text, cmd, kind in specs:
            W.Button(self.buttons, text, cmd, kind=kind, size=11, padx=22).pack(side="left", padx=W.S(6))

    def on_change(self):
        j = self.job
        if self.title.cget("text") != j.title:
            self.title.configure(text=j.title)
        if j.status in (WAITING, RUNNING):
            self.bar.set(j.progress, W.ACCENT)
            bits = [j.stage]
            if j.item:
                bits.insert(0, f"Video {j.item}")
            if j.status == RUNNING and j.progress > 0:
                bits.append(f"{int(j.progress * 100)}%")
            if j.speed:
                bits.append(j.speed)
            if j.eta:
                bits.append(f"{j.eta} left")
            self.status.configure(text="   ·   ".join(bits), fg=W.TEXT)
            self.detail.configure(text=("Waiting for other downloads to finish first." if j.status == WAITING
                                        else "You can keep using the app. This continues under Downloads."))
            if self._state != "run":
                self._state = "run"
                self._btns(("Cancel", lambda: self.app.manager.cancel(j), "secondary"))
        elif j.status == DONE:
            self.bar.set(1.0, W.GOOD)
            self.status.configure(text="Saved!", fg=W.GOOD)
            where = j.files[-1] if len(j.files) == 1 else f"{len(j.files)} files in {j.folder}"
            self.detail.configure(text=where if j.stage == "Done" else f"{j.stage}\n{where}")
            if self._state != "done":
                self._state = "done"
                if len(j.files) == 1:
                    self._btns(("Open", lambda: open_path(j.files[-1]), "secondary"),
                               ("Show in folder", lambda: reveal(j.files[-1]), "secondary"),
                               ("Download another", self.app.go_home_clear, "primary"))
                else:
                    self._btns(("Open folder", lambda: open_path(j.folder), "secondary"),
                               ("Download another", self.app.go_home_clear, "primary"))
        else:
            self.bar.set(max(j.progress, 0.02), W.BAD if j.status == FAILED else W.FAINT)
            self.status.configure(text="Download failed" if j.status == FAILED else "Cancelled",
                                  fg=W.BAD if j.status == FAILED else W.MUTED)
            self.detail.configure(text=j.error if j.status == FAILED else "Nothing was saved.")
            if self._state != j.status:
                self._state = j.status
                self._btns(("Back", self.app.go_home, "secondary"),
                           ("Settings", self.app.open_settings, "secondary"),
                           ("Try again", lambda: self.app.manager.retry(j), "primary"))


class JobRow(tk.Frame):
    def __init__(self, parent, app, job):
        super().__init__(parent, bg=W.SURFACE)
        self.app, self.job, self._state = app, job, None
        body = tk.Frame(self, bg=W.SURFACE)
        body.pack(fill="x", padx=W.S(16), pady=W.S(12))
        self.btns = tk.Frame(body, bg=W.SURFACE)
        self.btns.pack(side="right", padx=(W.S(12), 0))
        left = tk.Frame(body, bg=W.SURFACE)
        left.pack(side="left", fill="x", expand=True)
        self.title = W.label(left, "", 11, True, anchor="w")
        self.title.pack(fill="x")
        self.sub = W.label(left, "", 9, fg=W.MUTED, anchor="w", justify="left")
        self.sub.pack(fill="x", pady=(W.S(2), W.S(6)))
        self.bar = W.ProgressBar(left, 6, 400)
        self.bar.pack(fill="x")
        self.update_row()

    def _btns(self, *specs):
        for w in self.btns.winfo_children():
            w.destroy()
        for text, cmd, kind in specs:
            W.Button(self.btns, text, cmd, kind=kind, size=9, padx=14).pack(side="left", padx=(W.S(6), 0))

    def update_row(self):
        j, m = self.job, self.app.manager
        t = j.title if len(j.title) <= 90 else j.title[:87] + "..."
        self.title.configure(text=t)
        o = j.opts
        fmt = (o["video_format"] if o["kind"] == "video" else
               {"aac": "m4a"}.get(o["audio_format"], o["audio_format"])).upper()
        if j.status == RUNNING:
            bits = [fmt, (f"Video {j.item}" if j.item else ""), j.stage, f"{int(j.progress * 100)}%",
                    j.speed, f"{j.eta} left" if j.eta else ""]
            self.sub.configure(text="   ·   ".join(b for b in bits if b), fg=W.MUTED)
            self.bar.set(j.progress, W.ACCENT)
        elif j.status == WAITING:
            self.sub.configure(text=f"{fmt}   ·   Waiting", fg=W.MUTED)
            self.bar.set(0)
        elif j.status == DONE:
            where = os.path.basename(j.files[-1]) if len(j.files) == 1 else f"{len(j.files)} files"
            self.sub.configure(text=f"{fmt}   ·   Saved: {where}", fg=W.GOOD)
            self.bar.set(1.0, W.GOOD)
        elif j.status == FAILED:
            self.sub.configure(text=j.error, fg=W.BAD)
            self.bar.set(max(j.progress, 0.02), W.BAD)
        else:
            self.sub.configure(text=f"{fmt}   ·   Cancelled", fg=W.FAINT)
            self.bar.set(0)
        self.sub.configure(wraplength=max(200, self.title.winfo_width() or W.S(560)))
        if self._state == j.status:
            return
        self._state = j.status
        if j.status in (RUNNING, WAITING):
            self._btns(("Cancel", lambda: m.cancel(j), "secondary"))
        elif j.status == DONE:
            if len(j.files) == 1:
                self._btns(("Open", lambda: open_path(j.files[-1]), "secondary"),
                           ("Show in folder", lambda: reveal(j.files[-1]), "secondary"),
                           ("Remove", lambda: m.remove(j), "ghost"))
            else:
                self._btns(("Open folder", lambda: open_path(j.folder), "secondary"), ("Remove", lambda: m.remove(j), "ghost"))
        else:
            self._btns(("Retry", lambda: m.retry(j), "primary"), ("Remove", lambda: m.remove(j), "ghost"))


class DownloadsPage(Page):
    def __init__(self, app):
        super().__init__(app)
        outer, col = column(self, 900)
        outer.pack(fill="both", expand=True)
        head = tk.Frame(col, bg=W.BG)
        head.pack(fill="x", pady=(W.S(26), W.S(4)))
        W.label(head, "Downloads", 20, True).pack(side="left")
        W.Button(head, "Clear finished", app.manager.clear_finished, kind="ghost", size=10).pack(side="right")
        W.Button(head, "+  New download", app.go_home_clear, kind="secondary", size=10).pack(side="right",
                                                                                          padx=W.S(8))
        self.note = W.label(col, "", 10, fg=W.MUTED, wraplength=W.S(860), justify="left")
        self.note.pack(anchor="w")
        self.list = W.ScrollFrame(col)
        self.list.pack(fill="both", expand=True, pady=(W.S(12), W.S(16)))
        col.bind("<Configure>", lambda e: None)
        self.rows = {}
        self.empty = None
        self._version = -1

    def place_column(self):
        pass

    def on_show(self):
        self._version = -1
        self.on_change()

    def on_change(self):
        m = self.app.manager
        with m.lock:
            jobs = list(m.jobs)
        ids = [j.id for j in jobs]
        if list(self.rows) != ids:
            for jid, row in list(self.rows.items()):
                if jid not in ids:
                    row.destroy()
                    del self.rows[jid]
            for j in jobs:
                if j.id not in self.rows:
                    self.rows[j.id] = JobRow(self.list.inner, self.app, j)
            for j in jobs:
                self.rows[j.id].pack_forget()
            for j in jobs:
                self.rows[j.id].pack(fill="x", pady=(0, W.S(10)))
        for j in jobs:
            self.rows[j.id].update_row()
        if not jobs and not self.empty:
            self.empty = W.label(self.list.inner, "Nothing here yet.\n\nPaste a link on the home page, or use "
                                                  "Batch download (top right) for lots of links.", 12,
                                 fg=W.MUTED, justify="center")
            self.empty.pack(pady=W.S(60))
        elif jobs and self.empty:
            self.empty.destroy()
            self.empty = None


class SetupPage(Page):
    """First run: fetch yt-dlp, ffmpeg and deno."""

    def __init__(self, app):
        super().__init__(app)
        outer, col = column(self, 640)
        outer.pack(fill="both", expand=True)
        W.label(col, "Getting ready", 22, True).pack(pady=(W.S(90), W.S(6)))
        self.msg = W.label(col, "Downloading the free tools that do the work (one time only, about 250 MB):\n"
                                "yt-dlp, FFmpeg and Deno, from their official GitHub pages.", 11, fg=W.MUTED,
                           justify="center")
        self.msg.pack()
        self.bar = W.ProgressBar(col, 10, 500)
        self.bar.pack(fill="x", pady=(W.S(30), W.S(10)))
        self.status = W.label(col, "", 10, fg=W.TEXT)
        self.status.pack()
        self.retry = W.Button(col, "Try again", app.install_tools, kind="primary", size=11)

    def progress(self, text, frac):
        self.status.configure(text=text, fg=W.TEXT)
        self.bar.set(frac)

    def failed(self, err):
        self.status.configure(text=f"Couldn't download the tools: {err}\nCheck your internet connection.",
                              fg=W.BAD)
        self.retry.pack(pady=W.S(16))


# ====================================================================== dialogs
class Dialog(tk.Toplevel):
    def __init__(self, app, title, w, h):
        super().__init__(app.root, bg=W.BG)
        self.app = app
        self.title(title)
        self.transient(app.root)
        self.geometry(f"{W.S(w)}x{W.S(h)}+{app.root.winfo_rootx() + W.S(80)}+{app.root.winfo_rooty() + W.S(60)}")
        self.minsize(W.S(min(w, 480)), W.S(min(h, 360)))
        self.bind("<Escape>", lambda e: self.destroy())
        app.dark_titlebar(self)
        self.body = tk.Frame(self, bg=W.BG)
        self.body.pack(fill="both", expand=True, padx=W.S(24), pady=W.S(20))


class BatchDialog(Dialog):
    def __init__(self, app, text=""):
        super().__init__(app, "Batch download", 720, 560)
        b = self.body
        W.label(b, "Batch download", 18, True).pack(anchor="w")
        W.label(b, "Paste links, one per line. YouTube, Instagram and TikTok all work, and so do YouTube "
                   "playlist links.", 10, fg=W.MUTED, wraplength=W.S(660), justify="left").pack(anchor="w",
                                                                                          pady=(W.S(4), W.S(12)))
        bottom = tk.Frame(b, bg=W.BG)
        bottom.pack(side="bottom", fill="x", pady=(W.S(14), 0))
        self.go = W.Button(bottom, "Continue  →", self.ok, kind="primary", size=12, padx=26)
        self.go.pack(side="right")
        W.Button(bottom, "Cancel", self.destroy, kind="ghost", size=11).pack(side="right", padx=W.S(8))
        W.Button(bottom, "Paste", self.paste, kind="secondary", size=10).pack(side="left")
        self.count = W.label(bottom, "", 11, fg=W.MUTED)
        self.count.pack(side="left", padx=W.S(12))
        box, self.text = W.dark_text(b, height=12, size=11)
        self.text.configure(fg=W.TEXT, state="normal", undo=True)
        box.pack(fill="both", expand=True)
        if not text:
            try:
                clip = app.root.clipboard_get()
                if media.find_links(clip):
                    text = clip
            except tk.TclError:
                pass
        if text:
            self.text.insert("1.0", text.strip() + "\n")
        self.text.bind("<<Modified>>", self._changed)
        self.text.focus_set()
        self._changed()

    def paste(self):
        try:
            clip = self.app.root.clipboard_get()
        except tk.TclError:
            return
        cur = self.text.get("1.0", "end").strip()
        self.text.insert("end", ("\n" if cur else "") + clip.strip() + "\n")
        self._changed()

    def _changed(self, e=None):
        self.text.edit_modified(False)
        n = len(media.find_links(self.text.get("1.0", "end")))
        self.count.configure(text=f"{n} link{'s' if n != 1 else ''} found" if n else "No links yet")
        self.go.set_enabled(n > 0)

    def ok(self):
        links = media.find_links(self.text.get("1.0", "end"))
        if links:
            self.destroy()
            self.app.show_format({"mode": "batch", "links": links})


class SettingsDialog(Dialog):
    def __init__(self, app):
        super().__init__(app, "Settings", 640, 560)
        b, s = self.body, app.settings
        W.label(b, "Settings", 18, True).pack(anchor="w", pady=(0, W.S(16)))

        W.label(b, "Use my browser's login", 12, True).pack(anchor="w")
        W.label(b, "Needed for Instagram, private or age-restricted videos, and when YouTube asks to check you're "
                   "not a bot. Pick the browser you're logged in with. Tip: close Chrome or Edge before "
                   "downloading, because they lock their login data while open.", 10, fg=W.MUTED,
                wraplength=W.S(580), justify="left").pack(anchor="w", pady=(W.S(2), W.S(8)))
        self.cookies = tk.StringVar(value=s["cookies_browser"] or "(none)")
        cb = ttk.Combobox(b, textvariable=self.cookies, values=COOKIE_BROWSERS, state="readonly", width=18,
                          font=W.font(11))
        cb.pack(anchor="w")
        cb.bind("<<ComboboxSelected>>", lambda e: s.__setitem__("cookies_browser", self.cookies.get()))

        W.label(b, "Downloads at the same time", 12, True).pack(anchor="w", pady=(W.S(24), W.S(8)))
        W.ChipGroup(b, [(str(n), str(n), None) for n in (1, 2, 3, 4)], str(s["parallel"] or 2),
                    lambda v: s.__setitem__("parallel", int(v)), size=11, width=W.S(56)).pack(anchor="w")

        W.label(b, "Download tools", 12, True).pack(anchor="w", pady=(W.S(24), W.S(4)))
        self.ver = W.label(b, "yt-dlp version: checking...", 10, fg=W.MUTED)
        self.ver.pack(anchor="w")
        row = tk.Frame(b, bg=W.BG)
        row.pack(anchor="w", pady=(W.S(8), 0))
        self.upd = W.Button(row, "Update download tools", self.update_tools, size=10)
        self.upd.pack(side="left")
        W.label(row, "Sites change often; updating fixes most download errors.", 10, fg=W.FAINT).pack(
            side="left", padx=W.S(10))
        W.label(b, f"{APP_NAME} {VERSION}  ·  uses yt-dlp, FFmpeg and Deno", 9, fg=W.FAINT).pack(
            side="bottom", anchor="w")
        W.Button(b, "Done", self.destroy, kind="primary", size=11, padx=26).pack(side="bottom", anchor="e")
        threading.Thread(target=lambda: app.call(lambda: self.winfo_exists() and self.ver.configure(
            text=f"yt-dlp version: {tools.ytdlp_version()}")), daemon=True).start()

    def update_tools(self):
        self.upd.set_enabled(False)
        self.ver.configure(text="Updating...")
        app = self.app

        def work():
            try:
                msg = tools.update_ytdlp(app.settings, force=True) or "Up to date"
            except Exception as e:  # noqa
                msg = f"Update failed: {e}"
            v = tools.ytdlp_version()
            app.call(lambda: self.winfo_exists() and (self.ver.configure(text=f"yt-dlp version: {v}   ({msg})"),
                                                      self.upd.set_enabled(True)))
        threading.Thread(target=work, daemon=True).start()


# ====================================================================== app
class App:
    def __init__(self, root):
        self.root = root
        W.setup(root)
        self.settings = Settings()
        self.manager = Manager(self.settings)
        self._calls = queue.Queue()
        root.title(APP_NAME)
        root.geometry(f"{W.S(1040)}x{W.S(760)}")
        root.minsize(W.S(820), W.S(600))
        self._set_icon()
        self.dark_titlebar(root)

        self._header()
        self.body = tk.Frame(root, bg=W.BG)
        self.body.pack(fill="both", expand=True)
        self.link_page = LinkPage(self)
        self.downloads_page = DownloadsPage(self)
        self.page = None
        self._version = -1
        self.show(self.link_page)
        root.bind("<Control-v>", self._ctrl_v, add=True)
        root.bind("<Control-b>", lambda e: self.open_batch())
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self._poll)
        self.install_tools()

    # ------------------------------------------------------------ chrome
    def _set_icon(self):
        try:
            self._icon = tk.PhotoImage(file=str(HERE / "icon.png"))
            self.root.iconphoto(True, self._icon)
        except tk.TclError:
            pass

    def dark_titlebar(self, win):
        if sys.platform != "win32":
            return
        try:
            import ctypes
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
            v = ctypes.c_int(1)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (newer, older builds)
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v)) == 0:
                    break
        except Exception:
            pass

    def _header(self):
        h = tk.Frame(self.root, bg=W.BG)
        h.pack(fill="x")
        inner = tk.Frame(h, bg=W.BG)
        inner.pack(fill="x", padx=W.S(20), pady=(W.S(14), W.S(12)))
        logo = tk.Frame(inner, bg=W.BG, cursor="hand2")
        logo.pack(side="left")
        c = tk.Canvas(logo, width=W.S(34), height=W.S(34), bg=W.BG, highlightthickness=0, cursor="hand2")
        W.round_rect(c, 0, 0, W.S(34), W.S(34), W.S(9), fill=W.ACCENT, outline=W.ACCENT)
        a = W.S(17)
        c.create_line(a, W.S(8), a, W.S(21), fill="#ffffff", width=W.S(3), capstyle="round")
        c.create_line(W.S(11), W.S(16), a, W.S(22), W.S(23), W.S(16), fill="#ffffff", width=W.S(3),
                      capstyle="round", joinstyle="round")
        c.create_line(W.S(9), W.S(27), W.S(25), W.S(27), fill="#ffffff", width=W.S(3), capstyle="round")
        c.pack(side="left")
        t = W.label(logo, APP_NAME, 15, True, cursor="hand2")
        t.pack(side="left", padx=(W.S(10), 0))
        for w in (logo, c, t):
            w.bind("<Button-1>", lambda e: self.go_home())
        self.batch_btn = W.Button(inner, "Batch download", self.open_batch, kind="outline", size=10, padx=18)
        self.batch_btn.pack(side="right")
        self.dl_btn = W.Button(inner, "Downloads", self.show_downloads, kind="secondary", size=10, padx=18,
                               width=W.S(150))
        self.dl_btn.pack(side="right", padx=W.S(10))
        W.Button(inner, "Settings", self.open_settings, kind="ghost", size=10, padx=14).pack(side="right")
        tk.Frame(self.root, bg=W.SURFACE2, height=1).pack(fill="x")

    def _update_header(self):
        n = len(self.manager.active())
        self.dl_btn.set_text(f"Downloads  ({n})" if n else "Downloads")

    # ------------------------------------------------------------ navigation
    def show(self, page):
        if self.page is page:
            return
        if self.page is not None:
            self.page.pack_forget()
            if self.page not in (self.link_page, self.downloads_page):
                self.page.destroy()
        self.page = page
        page.pack(fill="both", expand=True)
        page.on_show()

    def go_home(self):
        self.show(self.link_page)

    def go_home_clear(self):
        lp = self.link_page
        lp.entry.set("")
        lp.clear()
        lp.entry._focus_out()
        self.show(lp)

    def show_format(self, ctx):
        self.show(FormatPage(self, ctx))

    def show_progress(self, job):
        self.show(ProgressPage(self, job))

    def show_downloads(self, note=""):
        self.downloads_page.note.configure(text=note)
        self.show(self.downloads_page)

    def open_batch(self, text=""):
        BatchDialog(self, text)

    def open_settings(self):
        SettingsDialog(self)

    def _ctrl_v(self, e):
        # Ctrl+V anywhere on the home page (outside a text box) pastes into the link box
        if self.page is self.link_page and not isinstance(e.widget, (tk.Entry, tk.Text)):
            self.link_page.paste()

    # ------------------------------------------------------------ threads
    def call(self, fn):
        self._calls.put(fn)

    def _poll(self):
        try:
            while True:
                fn = self._calls.get_nowait()
                try:
                    fn()
                except tk.TclError:
                    pass
        except queue.Empty:
            pass
        v = self.manager.version
        if v != self._version:
            self._version = v
            self._update_header()
            if self.page is not None:
                try:
                    self.page.on_change()
                except tk.TclError:
                    pass
        self.root.after(150, self._poll)

    # ------------------------------------------------------------ tools
    def install_tools(self):
        missing = tools.missing()
        if not missing:
            self.manager.ready.set()
            threading.Thread(target=self._daily_update, daemon=True).start()
            return
        if sys.platform != "win32":
            self.link_page.show_error("Install yt-dlp and ffmpeg (and deno or node) to use this app: "
                                      + ", ".join(missing) + " not found.")
            return
        sp = SetupPage(self)
        self.show(sp)

        def work():
            try:
                tools.install(missing, lambda t, f: self.call(lambda: sp.progress(t, f)))
                self.manager.ready.set()
                self.call(lambda: self.show(self.link_page))
            except Exception as e:  # noqa
                msg = str(e)
                self.call(lambda: sp.failed(msg))
        threading.Thread(target=work, daemon=True).start()

    def _daily_update(self):
        try:
            tools.update_ytdlp(self.settings)
        except Exception:
            pass

    def on_close(self):
        active = self.manager.active()
        if active:
            from tkinter import messagebox
            if not messagebox.askyesno(APP_NAME, f"{len(active)} download(s) are still running. Stop them and "
                                                 "close?", parent=self.root):
                return
            for j in active:
                self.manager.cancel(j)
        self.root.destroy()


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ClipShelf.App")
        except Exception:
            pass
    root = tk.Tk()
    App(root)
    root.mainloop()
