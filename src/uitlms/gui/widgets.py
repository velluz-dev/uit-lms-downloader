"""Hand-drawn Tkinter components: cards, buttons, inputs, pills, tabs, popups.

Everything is plain `tk` + `Canvas`, so colours, corners and spacing follow the
theme tokens exactly in light and dark mode. Rounded corners are small
anti-aliased images, so edges stay smooth at any display scaling.
"""

import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, Optional

from .theme import ICONS, Theme, mix

ELLIPSIS = "…"


# --------------------------------------------------------------------- helpers
def ellipsize(text: str, measure: Callable[[str], int], width: int) -> str:
    """Longest prefix of `text` that fits in `width` with an ellipsis, or the
    whole text if it fits. Returns "" when not even the ellipsis fits."""
    if measure(text) <= width:
        return text
    if measure(ELLIPSIS) > width:
        return ""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if measure(text[:mid].rstrip() + ELLIPSIS) <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ELLIPSIS


def format_tag(filename: str) -> str:
    name = filename.rsplit("/", 1)[-1]
    if "." not in name.strip(".") or name.endswith("."):
        return ""
    ext = name.rsplit(".", 1)[-1]
    return ext[:4].upper() if ext.isalnum() else ""


def font_obj(widget, font: tuple) -> tkfont.Font:
    root = widget._root()
    cache = root.__dict__.setdefault("_font_cache", {})
    f = cache.get(font)
    if f is None:
        f = cache[font] = tkfont.Font(root=root, font=font)
    return f


def measure(widget, font: tuple, text: str) -> int:
    return font_obj(widget, font).measure(text)


def _rgb(c):
    return [int(c[i:i + 2], 16) for i in (1, 3, 5)]


def _corner_images(widget, r, fill, border, outer, bw):
    """Four anti-aliased quarter-circle images (tl, tr, bl, br)."""
    root = widget._root()
    cache = root.__dict__.setdefault("_round_cache", {})
    key = (r, fill, border, outer, bw)
    if key in cache:
        return cache[key]
    F, B, O = _rgb(fill), _rgb(border), _rgb(outer)
    n = 4                                        # 4x4 supersampling
    grid = []
    for j in range(r):
        row = []
        for i in range(r):
            co = ci = 0
            for sj in range(n):
                for si in range(n):
                    dx = r - (i + (si + 0.5) / n)
                    dy = r - (j + (sj + 0.5) / n)
                    d = (dx * dx + dy * dy) ** 0.5
                    co += d <= r
                    ci += d <= r - bw
            co /= n * n
            ci /= n * n
            px = [round(O[k] * (1 - co) + B[k] * (co - ci) + F[k] * ci) for k in range(3)]
            row.append("#%02x%02x%02x" % tuple(px))
        grid.append(row)

    def image(rows):
        img = tk.PhotoImage(master=root, width=r, height=r)
        img.put(" ".join("{" + " ".join(rw) + "}" for rw in rows))
        return img

    tl = grid
    tr = [list(reversed(rw)) for rw in grid]
    bl = list(reversed(grid))
    br = [list(reversed(rw)) for rw in bl]
    imgs = tuple(image(g) for g in (tl, tr, bl, br))
    cache[key] = imgs
    return imgs


def draw_round(canvas, x1, y1, x2, y2, r, fill, border=None, outer=None, bw=1, tags=()):
    """Rounded rectangle with an optional `bw`-pixel border on a canvas."""
    border = border or fill
    outer = outer or canvas.cget("bg")
    x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
    r = max(0, min(int(r), (x2 - x1) // 2, (y2 - y1) // 2))
    if border == fill:
        bw = 0
    if r < 1:
        canvas.create_rectangle(x1, y1, x2, y2, fill=fill, width=0, tags=tags)
    else:
        tl, tr, bl, br = _corner_images(canvas, r, fill, border, outer, bw)
        canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, width=0, tags=tags)
        canvas.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, width=0, tags=tags)
        for img, x, y in ((tl, x1, y1), (tr, x2 - r, y1), (bl, x1, y2 - r), (br, x2 - r, y2 - r)):
            canvas.create_image(x, y, image=img, anchor="nw", tags=tags)
    if bw:
        for box in ((x1 + r, y1, x2 - r, y1 + bw), (x1 + r, y2 - bw, x2 - r, y2),
                    (x1, y1 + r, x1 + bw, y2 - r), (x2 - bw, y1 + r, x2, y2 - r)):
            canvas.create_rectangle(*box, fill=border, width=0, tags=tags)


def tone_colors(theme: Theme, tone: str):
    c = theme.c
    return c[f"{tone}_fg"], c[f"{tone}_bg"], c[f"{tone}_border"]


# --------------------------------------------------------------------- surfaces
def _install_wheel(root):
    """Route the mouse wheel to the scrolling widget under the pointer (Windows sends it to focus)."""
    if getattr(root, "_wheel_installed", False):
        return
    root._wheel_installed = True

    def on_wheel(e):
        try:
            w = root.winfo_containing(e.x_root, e.y_root)
        except (KeyError, tk.TclError):
            return
        while w is not None:
            target = getattr(w, "_wheel_target", None)
            if target is not None:
                target.scroll_by(-e.delta / 120 * 3)
                return "break"
            w = w.master
    root.bind_all("<MouseWheel>", on_wheel, add="+")



class ScrollFrame(tk.Frame):
    """Vertical scrolling area for pages taller than the window. Put children in `.body`.

    A slim scrollbar appears on the right only when the content doesn't fit.
    """

    def __init__(self, parent, theme: Theme, bg_key="bg", fill=False):
        self.theme = theme
        self._fill = fill               # stretch the body to the visible height when it fits
        self._bg = theme.c[bg_key]
        super().__init__(parent, bg=self._bg, highlightthickness=0, bd=0)
        self.canvas = tk.Canvas(self, bg=self._bg, highlightthickness=0, bd=0,
                                yscrollincrement=theme.px(20))
        self.bar = tk.Canvas(self, bg=self._bg, width=theme.px(10), highlightthickness=0, bd=0)
        self.body = tk.Frame(self.canvas, bg=self._bg, highlightthickness=0, bd=0)
        self._win = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.canvas.pack(side="left", fill="both", expand=True)
        self._bar_shown = False
        self._grab = None
        self._wheel_target = self
        _install_wheel(self._root())
        self.body.bind("<Configure>", lambda e: self._sync())
        self.canvas.bind("<Configure>", self._on_canvas)
        self.bar.bind("<Configure>", lambda e: self._draw_bar())
        self.bar.bind("<Button-1>", self._bar_press)
        self.bar.bind("<B1-Motion>", self._bar_drag)

    # sizes
    def _content_h(self):
        return self.body.winfo_reqheight()

    def _body_h(self):
        return max(self._content_h(), self._view_h()) if self._fill else self._content_h()

    def _view_h(self):
        return max(1, self.canvas.winfo_height())

    def _fits(self):
        return self._content_h() <= self._view_h()

    def _on_canvas(self, e):
        self.canvas.itemconfigure(self._win, width=e.width)
        self._sync()

    def _sync(self):
        h = self._body_h()
        if self._fill and self.canvas.itemcget(self._win, "height") != str(h):
            self.canvas.itemconfigure(self._win, height=h)
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), h))
        need = not self._fits()
        if need != self._bar_shown:
            self._bar_shown = need
            if need:
                self.bar.pack(side="right", fill="y", padx=(self.theme.px(4), 0),
                              before=self.canvas)
            else:
                self.bar.pack_forget()
        if not need:
            self.canvas.yview_moveto(0)
        self._draw_bar()

    # scrolling
    def yview_moveto(self, fraction: float):
        self.canvas.yview_moveto(0 if self._fits() else fraction)
        self._draw_bar()

    def scroll_by(self, rows: float):
        if self._fits() or not rows:
            return
        step = int(rows) or (1 if rows > 0 else -1)
        self.canvas.yview_scroll(step, "units")
        self._draw_bar()

    # scrollbar
    def _thumb(self):
        top, bottom = self.canvas.yview()
        H = max(1, self.bar.winfo_height())
        return int(top * H), max(int(top * H) + self.theme.px(32), int(bottom * H)), H

    def _draw_bar(self):
        b = self.bar
        b.delete("all")
        if not self._bar_shown:
            return
        y1, y2, H = self._thumb()
        y2 = min(y2, H)
        tw = self.theme.px(6)
        x = (b.winfo_width() - tw) // 2
        draw_round(b, x, y1 + self.theme.px(2), x + tw, y2 - self.theme.px(2), tw // 2,
                   self.theme.c["scroll"], self.theme.c["scroll"], self._bg)

    def _bar_press(self, e):
        y1, y2, H = self._thumb()
        if y1 <= e.y <= y2:
            self._grab = e.y - y1
        else:
            self._grab = (y2 - y1) // 2
            self._bar_drag(e)

    def _bar_drag(self, e):
        if self._grab is None:
            return
        H = max(1, self.bar.winfo_height())
        self.yview_moveto(max(0.0, (e.y - self._grab) / H))


class Card(tk.Frame):
    """Rounded, bordered surface. Put children in `.body`."""

    def __init__(self, parent, theme: Theme, padding=20, bg_key="card", outer_key="bg",
                 border_key="border", radius=12):
        self.theme = theme
        self._fill = theme.c[bg_key]
        self._border = theme.c[border_key]
        self._outer = theme.c[outer_key]
        self._radius = theme.px(radius)
        super().__init__(parent, bg=self._outer, highlightthickness=0, bd=0)
        self._canvas = tk.Canvas(self, bg=self._outer, highlightthickness=0, bd=0)
        self._canvas.place(x=0, y=0, relwidth=1, relheight=1)
        pad = padding if isinstance(padding, (tuple, list)) else (padding,) * 4
        l, t, r, b = (theme.px(p) for p in (pad * 2)[:4]) if len(pad) == 2 else (theme.px(p) for p in pad)
        self.body = tk.Frame(self, bg=self._fill, highlightthickness=0, bd=0)
        self.body.pack(fill="both", expand=True, padx=(l, r), pady=(t, b))
        self.bind("<Configure>", self._redraw)

    def set_border(self, color: str):
        self._border = color
        self._redraw()

    def _redraw(self, _e=None):
        cv = self._canvas
        cv.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w > 2 and h > 2:
            draw_round(cv, 0, 0, w, h, self._radius, self._fill, self._border, self._outer,
                       bw=self.theme.px(1))


class FitLabel(tk.Label):
    """One-line label that ends in "…" instead of growing past its space."""

    def __init__(self, parent, theme: Theme, text="", font_role="body", color_key="text",
                 bg_key="card"):
        self.theme, self._role = theme, font_role
        self._full = text
        super().__init__(parent, text=text, font=theme.font(font_role), bg=theme.c[bg_key],
                         fg=theme.c[color_key], anchor="w", width=1)
        self.bind("<Configure>", lambda e: self._fit())

    def set(self, text: str):
        self._full = text
        self._fit()

    def get(self) -> str:
        return self._full

    def _fit(self):
        w = self.winfo_width()
        font = self.theme.font(self._role)
        text = self._full if w <= 1 else ellipsize(self._full, lambda s: measure(self, font, s), w - 2)
        self.configure(text=text)


class EmptyState(tk.Frame):
    def __init__(self, parent, theme: Theme, icon, title, subtitle, bg_key="card"):
        bg = theme.c[bg_key]
        super().__init__(parent, bg=bg)
        if theme.has_icons:
            tk.Label(self, text=ICONS.get(icon, ""), font=theme.icon_font(24), bg=bg,
                     fg=theme.c["faint"]).pack(pady=(0, theme.px(8)))
        tk.Label(self, text=title, font=theme.font("body_sb"), bg=bg, fg=theme.c["text"]).pack()
        if subtitle:
            tk.Label(self, text=subtitle, font=theme.font("small"), bg=bg,
                     fg=theme.c["muted"]).pack(pady=(theme.px(2), 0))


# --------------------------------------------------------------------- controls
class Button(tk.Canvas):
    def __init__(self, parent, theme: Theme, text, command=None, variant="secondary", icon=None,
                 bg_key="card", min_width=0, height=34):
        self.theme, self.variant, self.command = theme, variant, command
        self.icon = ICONS.get(icon) if (icon and theme.has_icons) else None
        self.text = text
        self.enabled = True
        self._hover = self._down = self._focus = False
        self._outer = theme.c[bg_key]
        self._h = theme.px(height)
        self._min_w = theme.px(min_width)
        super().__init__(parent, bg=self._outer, highlightthickness=0, bd=0, height=self._h,
                         cursor="hand2", takefocus=1)
        self._resize()
        for seq, fn in (("<Enter>", lambda e: self._set(hover=True)),
                        ("<Leave>", lambda e: self._set(hover=False, down=False)),
                        ("<ButtonPress-1>", lambda e: self._set(down=True)),
                        ("<ButtonRelease-1>", self._release),
                        ("<FocusIn>", lambda e: self._set(focus=True)),
                        ("<FocusOut>", lambda e: self._set(focus=False)),
                        ("<space>", lambda e: self.invoke()), ("<Return>", lambda e: self.invoke()),
                        ("<Configure>", lambda e: self._draw())):
            self.bind(seq, fn)

    def _resize(self):
        th = self.theme
        w = measure(self, th.font("body_sb"), self.text) + th.px(32)
        if self.icon:
            w += measure(self, th.icon_font(11), self.icon) + th.px(8)
        self.configure(width=max(w, self._min_w))
        self._draw()

    def _set(self, **kw):
        for k, v in kw.items():
            setattr(self, "_" + k, v)
        self._draw()

    def _release(self, e):
        inside = 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height()
        was = self._down
        self._set(down=False)
        if was and inside:
            self.invoke()

    def invoke(self):
        if self.enabled and self.command:
            self.command()

    def set_enabled(self, on: bool):
        self.enabled = bool(on)
        self.configure(cursor="hand2" if on else "arrow")
        self._draw()

    def set_text(self, text: str):
        self.text = text
        self._resize()

    def _colors(self):
        c = self.theme.c
        if not self.enabled:
            return c["card_alt"], c["border"], c["faint"]
        if self.variant == "primary":
            fill = c["accent_hover"] if (self._hover or self._down) else c["accent"]
            return fill, fill, c["on_accent"]
        if self.variant == "ghost":
            fill = c["accent_soft"] if self._hover else self._outer
            return fill, fill, c["accent"]
        fill = (mix(c["card_alt"], c["border"], 0.5) if self._down else
                c["card_alt"] if self._hover else c["card"])
        return fill, (c["border_strong"] if self._hover else c["border"]), c["text"]

    def _draw(self):
        self.delete("all")
        w, h = int(self.cget("width")), self._h
        fill, border, fg = self._colors()
        if self._focus and self.enabled:
            border = self.theme.c["focus"]
        draw_round(self, 0, 0, w, h, self.theme.px(8), fill, border, self._outer,
                   bw=self.theme.px(1))
        th = self.theme
        tw = measure(self, th.font("body_sb"), self.text)
        if self.icon:
            iw = measure(self, th.icon_font(11), self.icon)
            x = (w - (iw + th.px(8) + tw)) // 2
            self.create_text(x, h // 2, text=self.icon, font=th.icon_font(11), fill=fg, anchor="w")
            self.create_text(x + iw + th.px(8), h // 2, text=self.text, font=th.font("body_sb"),
                             fill=fg, anchor="w")
        else:
            self.create_text(w // 2, h // 2, text=self.text, font=th.font("body_sb"), fill=fg)


class Link(tk.Frame):
    def __init__(self, parent, theme: Theme, text, command, icon=None, bg_key="card",
                 color_key="accent", font_role="body_sb"):
        bg = theme.c[bg_key]
        super().__init__(parent, bg=bg, cursor="hand2")
        self.theme, self.command = theme, command
        self._fg = theme.c[color_key]
        self._labels = []
        if icon and theme.has_icons:
            lab = tk.Label(self, text=ICONS[icon], font=theme.icon_font(11), bg=bg, fg=self._fg,
                           cursor="hand2")
            lab.pack(side="left", padx=(0, theme.px(6)))
            self._labels.append(lab)
        self.label = tk.Label(self, text=text, font=theme.font(font_role), bg=bg, fg=self._fg,
                              cursor="hand2")
        self.label.pack(side="left")
        self._labels.append(self.label)
        hover = mix(self._fg, theme.c["text"], 0.35)
        for w in [self] + self._labels:
            w.bind("<Button-1>", lambda e: self.command())
            w.bind("<Enter>", lambda e: [x.configure(fg=hover) for x in self._labels])
            w.bind("<Leave>", lambda e: [x.configure(fg=self._fg) for x in self._labels])


class Checkbox(tk.Frame):
    def __init__(self, parent, theme: Theme, text, variable: tk.BooleanVar, command=None,
                 bg_key="card"):
        self.theme, self.var, self.command = theme, variable, command
        self._bg = theme.c[bg_key]
        super().__init__(parent, bg=self._bg, cursor="hand2", takefocus=1)
        s = theme.px(18)
        self._box = tk.Canvas(self, width=s, height=s, bg=self._bg, highlightthickness=0, bd=0,
                              cursor="hand2")
        self._box.pack(side="left")
        self.label = tk.Label(self, text=text, font=theme.font("body"), bg=self._bg,
                              fg=theme.c["text"], cursor="hand2")
        self.label.pack(side="left", padx=(theme.px(8), 0))
        self._hover = False
        for w in (self, self._box, self.label):
            w.bind("<Button-1>", lambda e: self.toggle())
            w.bind("<Enter>", lambda e: self._set_hover(True))
            w.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<space>", lambda e: self.toggle())
        self._trace = variable.trace_add("write", lambda *a: self._draw())
        self.bind("<Destroy>", self._untrace, add="+")
        self._draw()

    def _untrace(self, e):
        if e.widget is self:
            try:
                self.var.trace_remove("write", self._trace)
            except tk.TclError:
                pass

    def _set_hover(self, on):
        self._hover = on
        self._draw()

    def toggle(self):
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def _draw(self):
        cv, th, c = self._box, self.theme, self.theme.c
        cv.delete("all")
        s = th.px(18)
        on = bool(self.var.get())
        if on:
            fill = c["accent_hover"] if self._hover else c["accent"]
            draw_round(cv, 0, 0, s, s, th.px(5), fill, fill, self._bg)
            cv.create_line(s * 0.27, s * 0.52, s * 0.44, s * 0.69, s * 0.74, s * 0.34,
                           fill=c["on_accent"], width=max(2, th.px(2)), capstyle="round",
                           joinstyle="round")
        else:
            border = c["accent"] if self._hover else c["border_strong"]
            draw_round(cv, 0, 0, s, s, th.px(5), c["card"], border, self._bg, bw=th.px(1.5))


def pill_size(theme: Theme, text: str, widget) -> tuple:
    return (measure(widget, theme.font("small_sb"), text) + theme.px(16), theme.px(22))


def draw_pill(canvas, theme: Theme, x, y, text, tone, outer=None, anchor="w") -> int:
    """Draw a pill with its left edge at x, vertically centred on y. Returns width."""
    fg, bg, border = tone_colors(theme, tone)
    w, h = pill_size(theme, text, canvas)
    if anchor == "e":
        x -= w
    top = int(y - h / 2)
    draw_round(canvas, x, top, x + w, top + h, h // 2, bg, border, outer, bw=theme.px(1))
    canvas.create_text(x + w // 2, top + h // 2, text=text, font=theme.font("small_sb"), fill=fg)
    return w


class Pill(tk.Canvas):
    def __init__(self, parent, theme: Theme, text, tone, bg_key="card"):
        bg = theme.c[bg_key]
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0)
        self.theme, self._bg = theme, bg
        self.set(text, tone)

    def set(self, text, tone):
        w, h = pill_size(self.theme, text, self)
        self.configure(width=w, height=h)
        self.delete("all")
        draw_pill(self, self.theme, 0, h / 2, text, tone, self._bg)


class Banner(tk.Frame):
    def __init__(self, parent, theme: Theme, textvariable, action_text, action, tone="warning",
                 icon="warn", bg_key="bg", secondary=None):
        fg, bg, border = tone_colors(theme, tone)
        outer = theme.c[bg_key]
        super().__init__(parent, bg=outer)
        self.theme = theme
        self._cv = tk.Canvas(self, bg=outer, highlightthickness=0, bd=0)
        self._cv.place(x=0, y=0, relwidth=1, relheight=1)
        body = tk.Frame(self, bg=bg)
        body.pack(fill="x", padx=theme.px(16), pady=theme.px(11))
        if theme.has_icons:
            tk.Label(body, text=ICONS[icon], font=theme.icon_font(12), bg=bg, fg=fg).pack(
                side="left", padx=(0, theme.px(10)))
        self.link = None
        if action_text:
            self.link = link = Link(body, theme, action_text + "  →", action, bg_key=bg_key,
                                    color_key="accent")
            for w in [link] + link._labels:
                w.configure(bg=bg)
            link.pack(side="right")
        if secondary:                                    # (text, command), e.g. "Not now"
            other = Link(body, theme, secondary[0], secondary[1], bg_key=bg_key, color_key="muted")
            for w in [other] + other._labels:
                w.configure(bg=bg)
            other.pack(side="right", padx=(0, theme.px(18)))
        self.label = FitLabel(body, theme, textvariable.get(), font_role="body_sb")
        self.label.configure(bg=bg, fg=fg)
        self.label.pack(side="left", fill="x", expand=True)      # last: the links always have room
        textvariable.trace_add("write", lambda *_: self.label.set(textvariable.get()))
        self._colors = (bg, border, outer)
        self.bind("<Configure>", self._redraw)

    def _redraw(self, _e=None):
        self._cv.delete("all")
        bg, border, outer = self._colors
        w, h = self.winfo_width(), self.winfo_height()
        if w > 2 and h > 2:
            draw_round(self._cv, 0, 0, w, h, self.theme.px(10), bg, border, outer,
                       bw=self.theme.px(1))


class ProgressBar(tk.Canvas):
    def __init__(self, parent, theme: Theme, bg_key="card", height=4):
        self.theme = theme
        self._bg = theme.c[bg_key]
        super().__init__(parent, bg=self._bg, highlightthickness=0, bd=0, height=theme.px(height))
        self._frac = 0.0
        self.bind("<Configure>", lambda e: self._draw())

    def set(self, done: int, total: int):
        self._frac = 0.0 if total <= 0 else max(0.0, min(1.0, done / total))
        self._draw()

    def reset(self):
        self.set(0, 0)

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), int(self.cget("height"))
        if w < 4:
            return
        c = self.theme.c
        draw_round(self, 0, 0, w, h, h // 2, c["border"], c["border"], self._bg)
        if self._frac > 0:
            draw_round(self, 0, 0, max(h, int(w * self._frac)), h, h // 2, c["accent"],
                       c["accent"], c["border"])


class TextInput(tk.Frame):
    def __init__(self, parent, theme: Theme, textvariable, width_chars=None, icon=None,
                 placeholder="", show="", bg_key="card"):
        c = theme.c
        self.theme = theme
        self._outer = c[bg_key]
        super().__init__(parent, bg=self._outer)
        self._cv = tk.Canvas(self, bg=self._outer, highlightthickness=0, bd=0)
        self._cv.place(x=0, y=0, relwidth=1, relheight=1)
        inner = tk.Frame(self, bg=c["card"])
        inner.pack(fill="both", expand=True, padx=theme.px(10), pady=theme.px(7))
        if icon and theme.has_icons:
            tk.Label(inner, text=ICONS[icon], font=theme.icon_font(10), bg=c["card"],
                     fg=c["faint"]).pack(side="left", padx=(0, theme.px(8)))
        kw = {"width": width_chars} if width_chars else {}
        self.entry = tk.Entry(inner, textvariable=textvariable, show=show, relief="flat", bd=0,
                              highlightthickness=0, bg=c["card"], fg=c["text"],
                              insertbackground=c["text"], disabledbackground=c["card_alt"],
                              selectbackground=c["accent_soft"], selectforeground=c["text"],
                              font=theme.font("body"), **kw)
        self.entry.pack(side="left", fill="x", expand=True)
        self._focus = False
        self._var = textvariable
        self._ph = None
        if placeholder:
            self._ph = tk.Label(inner, text=placeholder, font=theme.font("body"), bg=c["card"],
                                fg=c["faint"], cursor="xterm")
            self._ph.bind("<Button-1>", lambda e: self.entry.focus_set())
            self._trace = textvariable.trace_add("write", lambda *a: self._update_ph())
            self.entry.bind("<Destroy>", lambda e: self._untrace(), add="+")
        self.entry.bind("<FocusIn>", lambda e: self._set_focus(True), add="+")
        self.entry.bind("<FocusOut>", lambda e: self._set_focus(False), add="+")
        self.bind("<Configure>", lambda e: self._redraw())
        self._update_ph()

    def _untrace(self):
        try:
            self._var.trace_remove("write", self._trace)
        except tk.TclError:
            pass

    def _update_ph(self):
        if not self._ph:
            return
        if self._var.get() or self._focus:
            self._ph.place_forget()
        else:
            self._ph.place(in_=self.entry, x=0, rely=0.5, anchor="w")

    def _set_focus(self, on):
        self._focus = on
        self._update_ph()
        self._redraw()

    def _redraw(self):
        self._cv.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w > 2 and h > 2:
            c = self.theme.c
            border = c["focus"] if self._focus else c["border_strong"]
            draw_round(self._cv, 0, 0, w, h, self.theme.px(8), c["card"], border, self._outer,
                       bw=self.theme.px(1))


# --------------------------------------------------------------------- popups
class _Popup(tk.Toplevel):
    """Borderless themed list below an anchor widget."""

    def __init__(self, anchor, theme: Theme, items, min_width=0, at=None):
        super().__init__(anchor)
        c = theme.c
        self.theme = theme
        self.overrideredirect(True)
        self.configure(bg=c["border_strong"])
        box = tk.Frame(self, bg=c["card"], padx=theme.px(4), pady=theme.px(4))
        box.pack(fill="both", expand=True, padx=1, pady=1)
        for it in items:
            if it is None:
                tk.Frame(box, bg=c["border"], height=1).pack(fill="x", pady=theme.px(4))
                continue
            label, cb, checked = (tuple(it) + (False,))[:3]
            row = tk.Frame(box, bg=c["card"], cursor="hand2")
            row.pack(fill="x")
            mark = tk.Label(row, text=(ICONS["check"] if checked and theme.has_icons else
                                       ("✓" if checked else "")),
                            font=theme.icon_font(9) if theme.has_icons else theme.font("body"),
                            width=2, bg=c["card"], fg=c["accent"])
            mark.pack(side="left", padx=(theme.px(4), 0))
            lab = tk.Label(row, text=label, font=theme.font("body"), bg=c["card"],
                           fg=c["text"] if cb else c["faint"], anchor="w", padx=theme.px(6),
                           pady=theme.px(6))
            lab.pack(side="left", fill="x", expand=True)
            parts = (row, mark, lab)
            if cb is None:                               # a disabled, informational item
                row.configure(cursor="arrow")
                continue

            def enter(_e, ps=parts):
                for p in ps:
                    p.configure(bg=c["row_selected"])

            def leave(_e, ps=parts):
                for p in ps:
                    p.configure(bg=c["card"])

            def pick(_e, f=cb):
                self.close()
                f()
            for p in parts:
                p.bind("<Enter>", enter)
                p.bind("<Leave>", leave)
                p.bind("<ButtonRelease-1>", pick)
        self.update_idletasks()
        w = max(self.winfo_reqwidth(), min_width)
        if at is not None:                                # a context menu at the pointer
            x, y = at
            x = min(x, anchor.winfo_vrootx() + anchor.winfo_screenwidth() - w)
            y = min(y, anchor.winfo_vrooty() + anchor.winfo_screenheight() - self.winfo_reqheight())
        else:
            x = anchor.winfo_rootx()
            y = anchor.winfo_rooty() + anchor.winfo_height() + theme.px(4)
            right = anchor.winfo_rootx() + anchor.winfo_width()
            if x + w > anchor.winfo_screenwidth():
                x = right - w
        self.geometry(f"{w}x{self.winfo_reqheight()}+{x}+{y}")
        self.bind("<Escape>", lambda e: self.close())
        self.bind("<ButtonPress-1>", self._outside, add="+")
        self.focus_set()
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _outside(self, e):
        x, y = e.x_root, e.y_root
        if not (self.winfo_rootx() <= x < self.winfo_rootx() + self.winfo_width()
                and self.winfo_rooty() <= y < self.winfo_rooty() + self.winfo_height()):
            self.close()

    def close(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


def popup_menu(anchor, theme: Theme, items, x, y):
    """Right-click menu at screen point (x, y). items: (label, command or None, checked)."""
    return _Popup(anchor, theme, items, at=(x, y))


class _DropBase(tk.Canvas):
    def __init__(self, parent, theme: Theme, text, bg_key, width_px=None, variant="secondary"):
        self.theme = theme
        self._outer = theme.c[bg_key]
        self._text = text
        self._hover = False
        self._width_px = width_px
        self.variant = variant
        super().__init__(parent, bg=self._outer, highlightthickness=0, bd=0, height=theme.px(34),
                         cursor="hand2", takefocus=1)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", lambda e: self.open())
        self.bind("<space>", lambda e: self.open())
        self.bind("<Configure>", lambda e: self._draw())
        self._resize()

    def _resize(self):
        th = self.theme
        w = self._width_px or (measure(self, th.font("body"), self._text) + th.px(48))
        self.configure(width=w)
        self._draw()

    def _set_hover(self, on):
        self._hover = on
        self._draw()

    def _draw(self):
        self.delete("all")
        th, c = self.theme, self.theme.c
        w, h = int(self.cget("width")), int(self.cget("height"))
        fill = c["card_alt"] if self._hover else c["card"]
        border = c["border_strong"] if self._hover else c["border"]
        draw_round(self, 0, 0, w, h, th.px(8), fill, border, self._outer, bw=th.px(1))
        room = w - th.px(40)
        self.create_text(th.px(12), h // 2, anchor="w", font=th.font("body"), fill=c["text"],
                         text=ellipsize(self._text, lambda s: measure(self, th.font("body"), s), room))
        chev = ICONS["chevron"] if th.has_icons else "▾"
        self.create_text(w - th.px(14), h // 2, text=chev, fill=c["muted"],
                         font=th.icon_font(8) if th.has_icons else th.font("small"))

    def items(self):
        return []

    def open(self):
        _Popup(self, self.theme, self.items(), min_width=int(self.cget("width")))


class Dropdown(_DropBase):
    def __init__(self, parent, theme: Theme, variable: tk.StringVar, values, command=None,
                 width_chars=16, bg_key="bg"):
        self.var, self.values, self.command = variable, list(values), command
        width = measure(parent, theme.font("body"), "0" * width_chars) + theme.px(48)
        super().__init__(parent, theme, variable.get(), bg_key, width_px=width)
        self._trace = variable.trace_add("write", lambda *a: self._sync())
        self.bind("<Destroy>", self._untrace, add="+")

    def _untrace(self, e):
        if e.widget is self:
            try:
                self.var.trace_remove("write", self._trace)
            except tk.TclError:
                pass

    def _sync(self):
        self._text = self.var.get()
        self._draw()

    def set_values(self, values):
        self.values = list(values)

    def items(self):
        cur = self.var.get()

        def choose(v):
            self.var.set(v)
            if self.command:
                self.command()
        return [(v, lambda v=v: choose(v), v == cur) for v in self.values]


class MenuButton(_DropBase):
    def __init__(self, parent, theme: Theme, text, items: Callable, bg_key="bg"):
        self._items_fn = items
        super().__init__(parent, theme, text, bg_key)

    def items(self):
        return self._items_fn()


# --------------------------------------------------------------------- tabs / tooltip
class Tabs(tk.Frame):
    def __init__(self, parent, theme: Theme, on_select: Callable[[str], None], bg_key="bg"):
        self.theme = theme
        self._bg = theme.c[bg_key]
        super().__init__(parent, bg=self._bg)
        self.on_select = on_select
        self.current: Optional[str] = None
        self._tabs = {}

    def add(self, key, text):
        th, c = self.theme, self.theme.c
        col = tk.Frame(self, bg=self._bg, cursor="hand2")
        col.pack(side="left", padx=(0, th.px(4)))
        lab = tk.Label(col, text=text, font=th.font("tab"), bg=self._bg, fg=c["muted"],
                       padx=th.px(12), pady=th.px(8), cursor="hand2")
        lab.pack()
        bar = tk.Frame(col, height=th.px(2.5), bg=self._bg)
        bar.pack(fill="x", padx=th.px(10))
        for w in (col, lab):
            w.bind("<Button-1>", lambda e, k=key: self.on_select(k))
            w.bind("<Enter>", lambda e, k=key: self._hover(k, True))
            w.bind("<Leave>", lambda e, k=key: self._hover(k, False))
        self._tabs[key] = (lab, bar)

    def _hover(self, key, on):
        if key != self.current:
            self._tabs[key][0].configure(fg=self.theme.c["text"] if on else self.theme.c["muted"])

    def select(self, key):
        self.current = key
        c = self.theme.c
        for k, (lab, bar) in self._tabs.items():
            sel = k == key
            lab.configure(font=self.theme.font("tab_active" if sel else "tab"),
                          fg=c["text"] if sel else c["muted"])
            bar.configure(bg=c["accent"] if sel else self._bg)

    def set_text(self, key, text):
        self._tabs[key][0].configure(text=text)


class Tooltip:
    def __init__(self, root, theme: Theme):
        self.theme = theme
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        c = theme.c
        self.win.configure(bg=c["text"])
        self.label = tk.Label(self.win, bg=c["text"], fg=c["card"], font=theme.font("small"),
                              justify="left", wraplength=theme.px(460), padx=theme.px(9),
                              pady=theme.px(5))
        self.label.pack()

    def show(self, x_root, y_root, text):
        self.label.configure(text=text)
        self.win.geometry(f"+{x_root + self.theme.px(12)}+{y_root + self.theme.px(16)}")
        self.win.deiconify()
        self.win.lift()

    def hide(self):
        try:
            self.win.withdraw()
        except tk.TclError:
            pass
