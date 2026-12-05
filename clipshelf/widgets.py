"""Dark theme and the few custom widgets the app needs (rounded buttons, chips, progress bars)."""
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

BG = "#0f0f0f"          # window
SURFACE = "#1c1c1c"     # cards
SURFACE2 = "#272727"    # inputs, secondary buttons
HOVER2 = "#3a3a3a"
BORDER = "#3d3d3d"
TEXT = "#f1f1f1"
MUTED = "#aaaaaa"
FAINT = "#717171"
ACCENT = "#ff5a1f"
ACCENT_HOVER = "#ff7a45"
ACCENT_TEXT = "#ffffff"
GOOD = "#2fbf71"
BAD = "#ff5c5c"

SCALE = 1.0
FONT = "Segoe UI"
FONT_BOLD = "Segoe UI Semibold"


def S(x):
    return int(round(x * SCALE))


def setup(root):
    """Pick fonts, set DPI scale and dark ttk styles. Call once after creating the Tk root."""
    global SCALE, FONT, FONT_BOLD
    try:
        SCALE = max(1.0, root.winfo_fpixels("1i") / 96.0)
    except tk.TclError:
        SCALE = 1.0
    fams = set(tkfont.families(root))
    if "Segoe UI" not in fams:
        for f in ("Inter", "Roboto", "Noto Sans", "DejaVu Sans", "Helvetica"):
            if f in fams:
                FONT = FONT_BOLD = f
                break
    elif "Segoe UI Semibold" not in fams:
        FONT_BOLD = "Segoe UI"
    root.configure(bg=BG)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
        try:
            tkfont.nametofont(name).configure(family=FONT, size=10)
        except tk.TclError:
            pass
    root.option_add("*Font", (FONT, 10))
    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except tk.TclError:
        pass
    st.configure(".", background=BG, foreground=TEXT, fieldbackground=SURFACE2, bordercolor=BORDER,
                 lightcolor=SURFACE2, darkcolor=SURFACE2, troughcolor=BG, focuscolor=ACCENT)
    st.configure("Vertical.TScrollbar", background=SURFACE2, troughcolor=BG, bordercolor=BG, arrowcolor=MUTED,
                 lightcolor=SURFACE2, darkcolor=SURFACE2, gripcount=0, arrowsize=S(12))
    st.map("Vertical.TScrollbar", background=[("active", HOVER2)])
    st.configure("TCombobox", fieldbackground=SURFACE2, background=SURFACE2, foreground=TEXT, arrowcolor=TEXT,
                 bordercolor=BORDER, lightcolor=SURFACE2, darkcolor=SURFACE2, padding=S(6),
                 selectbackground=SURFACE2, selectforeground=TEXT)
    st.map("TCombobox", fieldbackground=[("readonly", SURFACE2)], foreground=[("readonly", TEXT)],
           background=[("active", HOVER2)])
    root.option_add("*TCombobox*Listbox.background", SURFACE2)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))


def font(size=10, bold=False):
    return (FONT_BOLD if bold else FONT, size) + (("bold",) if bold and FONT_BOLD == FONT else ())


def label(parent, text="", size=10, bold=False, fg=TEXT, bg=None, **kw):
    return tk.Label(parent, text=text, font=font(size, bold), fg=fg, bg=bg or parent["bg"], **kw)


def round_rect(c, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, splinesteps=24, **kw)


class Button(tk.Canvas):
    """A rounded button. kind: primary (accent), secondary (grey), ghost (text only),
    chip (selectable option), outline (accent border)."""

    def __init__(self, parent, text, command=None, kind="secondary", size=10, width=None, height=None,
                 sub=None, padx=18, selected=False, radius=None, bold=True):
        self.bgc = parent["bg"]
        self.text, self.sub, self.kind, self.command = text, sub, kind, command
        self.size, self.bold = size, bold
        self._f = tkfont.Font(family=FONT_BOLD if bold else FONT, size=size,
                              weight="bold" if bold and FONT_BOLD == FONT else "normal")
        self._fs = tkfont.Font(family=FONT, size=max(8, size - 2))
        tw = self._f.measure(text)
        if sub:
            tw = max(tw, self._fs.measure(sub))
        w = width or tw + S(padx) * 2
        h = height or (S(size * 2.2 + 12) if not sub else S(size * 2.2 + 30))
        super().__init__(parent, width=w, height=h, bg=self.bgc, highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self.radius = radius if radius is not None else (h // 2 if kind in ("primary", "outline") and not sub
                                                         else S(10))
        self.selected, self.disabled, self.hover = selected, False, False
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Return>", self._click)
        self.bind("<space>", self._click)
        self.draw()

    def _colors(self):
        k = self.kind
        if self.disabled:
            if k == "primary":
                return "#5a2a18", "#9a8a84", None
            return SURFACE2, FAINT, None
        if k == "primary":
            return (ACCENT_HOVER if self.hover else ACCENT), ACCENT_TEXT, None
        if k == "outline":
            return (SURFACE2 if self.hover else self.bgc), TEXT, ACCENT
        if k == "ghost":
            return (SURFACE2 if self.hover else self.bgc), (TEXT if self.hover else MUTED), None
        if k == "chip":
            if self.selected:
                return ("#3a2016" if not self.hover else "#4a281b"), TEXT, ACCENT
            return (HOVER2 if self.hover else SURFACE2), TEXT, None
        return (HOVER2 if self.hover else SURFACE2), TEXT, None

    def draw(self):
        self.delete("all")
        w, h = int(self["width"]), int(self["height"])
        w, h = max(w, self.winfo_width()) if self.winfo_ismapped() else w, h
        fill, fg, border = self._colors()
        lw = S(2) if border else 0
        round_rect(self, lw, lw, w - lw, h - lw, self.radius, fill=fill, outline=border or fill, width=lw)
        if self.sub:
            self.create_text(w // 2, h // 2 - S(9), text=self.text, fill=fg, font=self._f)
            self.create_text(w // 2, h // 2 + S(11), text=self.sub, fill=MUTED if not self.disabled else FAINT,
                             font=self._fs)
        else:
            self.create_text(w // 2, h // 2, text=self.text, fill=fg, font=self._f)

    def _set_hover(self, v):
        self.hover = v
        self.draw()

    def _click(self, e=None):
        if self.disabled or not self.command:
            return
        if e is not None and getattr(e, "type", None) == tk.EventType.ButtonRelease:
            if not (0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height()):
                return
        self.command()

    def set_enabled(self, on):
        self.disabled = not on
        self.configure(cursor="hand2" if on else "arrow")
        self.draw()

    def set_selected(self, on):
        self.selected = on
        self.draw()

    def set_text(self, text, sub=None):
        self.text = text
        if sub is not None:
            self.sub = sub
        self.draw()


class ChipGroup(tk.Frame):
    """A row of chips where exactly one is selected. options: [(key, label, sub_or_None)]."""

    def __init__(self, parent, options, value, on_change=None, size=11, width=None, height=None):
        super().__init__(parent, bg=parent["bg"])
        self.on_change, self.value, self.chips = on_change, value, {}
        for key, text, sub in options:
            b = Button(self, text, kind="chip", size=size, sub=sub, width=width, height=height,
                       selected=(key == value), command=lambda k=key: self.set(k))
            b.pack(side="left", padx=(0, S(10)))
            self.chips[key] = b

    def set(self, key, notify=True):
        if key not in self.chips or self.chips[key].disabled:
            return
        self.value = key
        for k, b in self.chips.items():
            b.set_selected(k == key)
        if notify and self.on_change:
            self.on_change(key)

    def enable(self, key, on):
        if key in self.chips:
            self.chips[key].set_enabled(on)


class ProgressBar(tk.Canvas):
    def __init__(self, parent, height=8, width=300):
        super().__init__(parent, height=S(height), width=S(width), bg=parent["bg"], highlightthickness=0, bd=0)
        self.value, self.color = 0.0, ACCENT
        self.bind("<Configure>", lambda e: self.draw())

    def set(self, value, color=None):
        self.value = max(0.0, min(1.0, value))
        if color:
            self.color = color
        self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width() or int(self["width"]), int(self["height"])
        round_rect(self, 0, 0, w, h, h / 2, fill=SURFACE2, outline=SURFACE2)
        if self.value > 0:
            round_rect(self, 0, 0, max(h, w * self.value), h, h / 2, fill=self.color, outline=self.color)


class Entry(tk.Frame):
    """A big rounded-looking text box with a placeholder."""

    def __init__(self, parent, placeholder="", size=13):
        super().__init__(parent, bg=SURFACE2, highlightthickness=S(1), highlightbackground=BORDER,
                         highlightcolor=ACCENT)
        self.var = tk.StringVar()
        self.e = tk.Entry(self, textvariable=self.var, bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
                          relief="flat", font=font(size), highlightthickness=0, bd=0,
                          selectbackground=ACCENT, selectforeground="#ffffff")
        self.e.pack(fill="x", padx=S(14), pady=S(12))
        self.placeholder = placeholder
        self._ph = False
        self.e.bind("<FocusIn>", self._focus_in)
        self.e.bind("<FocusOut>", self._focus_out)
        self.e.bind("<FocusIn>", lambda e: self.configure(highlightbackground=ACCENT), add=True)
        self.e.bind("<FocusOut>", lambda e: self.configure(highlightbackground=BORDER), add=True)
        self._focus_out()

    def _focus_in(self, e=None):
        if self._ph:
            self._ph = False
            self.var.set("")
            self.e.configure(fg=TEXT)

    def _focus_out(self, e=None):
        if not self.var.get():
            self._ph = True
            self.var.set(self.placeholder)
            self.e.configure(fg=FAINT)

    def get(self):
        return "" if self._ph else self.var.get().strip()

    def set(self, text):
        self._ph = False
        self.e.configure(fg=TEXT)
        self.var.set(text)


class ScrollFrame(tk.Frame):
    """A vertically scrolling area; put widgets into .inner."""

    def __init__(self, parent, bg=BG):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.sb.pack(side="right", fill="y")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.bind_all("<MouseWheel>", self._wheel, add=True)
        self.bind_all("<Button-4>", lambda e: self._scroll(-3), add=True)
        self.bind_all("<Button-5>", lambda e: self._scroll(3), add=True)

    def _over_me(self):
        try:
            w = self.winfo_containing(*self.winfo_pointerxy())
        except (tk.TclError, KeyError):
            return False
        while w is not None:
            if w is self:
                return True
            w = w.master
        return False

    def _wheel(self, e):
        self._scroll(-1 * (e.delta // 120 or (1 if e.delta > 0 else -1)) * 3)

    def _scroll(self, n):
        if self.winfo_exists() and self.winfo_ismapped() and self._over_me():
            if self.inner.winfo_height() > self.canvas.winfo_height():
                self.canvas.yview_scroll(n, "units")


def dark_text(parent, height=6, size=10):
    """A read-only dark text box with its own scrollbar. Returns (frame, text)."""
    f = tk.Frame(parent, bg=SURFACE2)
    t = tk.Text(f, height=height, wrap="word", bg=SURFACE2, fg=MUTED, relief="flat", bd=0,
                font=font(size), padx=S(12), pady=S(10), highlightthickness=0, insertbackground=TEXT,
                selectbackground=ACCENT, selectforeground="#ffffff")
    sb = ttk.Scrollbar(f, orient="vertical", command=t.yview)
    t.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    t.pack(side="left", fill="both", expand=True)
    return f, t


def set_text(t, text, editable=False):
    t.configure(state="normal")
    t.delete("1.0", "end")
    t.insert("1.0", text)
    if not editable:
        t.configure(state="disabled")


def fmt_duration(sec):
    sec = int(sec or 0)
    if not sec:
        return ""
    h, m, s = sec // 3600, sec // 60 % 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_count(n):
    if not n:
        return ""
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= div:
            v = n / div
            return f"{v:.1f}".rstrip("0").rstrip(".") + suf
    return str(n)


def is_windows():
    return sys.platform == "win32"
