"""Canvas-drawn data table: clean header, row lines only, pills, tags, ellipsis."""

import tkinter as tk
from dataclasses import dataclass
from typing import Callable, Optional

from .theme import Theme
from .widgets import (
    EmptyState,
    Tooltip,
    _install_wheel,
    draw_pill,
    draw_round,
    ellipsize,
    format_tag,
    measure,
    pill_size,
)


@dataclass
class Column:
    key: str
    title: str
    width: int
    stretch: bool = False
    align: str = "w"
    kind: str = "text"      # text | muted | num | dot | pill | check | file | text_pill


class SelectionModel:
    def __init__(self, mode: str = "browse"):
        self.mode = mode
        self.selected: set = set()
        self.anchor: Optional[int] = None

    def click(self, i: int, ctrl: bool = False, shift: bool = False):
        if self.mode != "extended" or not (ctrl or shift):
            self.selected = {i}
            self.anchor = i
        elif shift and self.anchor is not None:
            lo, hi = sorted((self.anchor, i))
            self.selected = set(range(lo, hi + 1))
        else:
            self.selected ^= {i}
            self.anchor = i

    def select_all(self, n: int):
        if self.mode == "extended":
            self.selected = set(range(n))

    def reset(self):
        self.selected = set()
        self.anchor = None


class DataTable(tk.Frame):
    def __init__(self, parent, theme: Theme, columns, selectmode="browse",
                 on_double: Optional[Callable] = None, on_cell_click: Optional[Callable] = None,
                 empty=("doc", "No data", ""), bg_key="card", min_rows=3,
                 on_right_click: Optional[Callable] = None,
                 on_select: Optional[Callable] = None):
        self.theme = theme
        self._bg = theme.c[bg_key]
        super().__init__(parent, bg=self._bg)
        self.columns = list(columns)
        self.rows: list = []
        self.selection = SelectionModel(selectmode)
        self.on_double, self.on_cell_click = on_double, on_cell_click
        self.on_right_click = on_right_click
        self.on_select = on_select or (lambda: None)     # called when the selection changes
        self.rh, self.hh = theme.px(38), theme.px(32)
        self.pad = theme.px(12)
        self._top = 0
        self._hover: Optional[int] = None
        self._trunc: dict = {}
        self._fit_cache: dict = {}      # (text, font, width) -> shown text
        self._measure_cache: dict = {}  # (font, text) -> px
        self._tip_job = None
        self._tip_cell = None
        self._drag = None

        self.header = tk.Canvas(self, bg=self._bg, height=self.hh, highlightthickness=0, bd=0)
        self.header.pack(fill="x")
        self.body = tk.Canvas(self, bg=self._bg, highlightthickness=0, bd=0, takefocus=1,
                              height=self.rh * min_rows)
        self.body.pack(fill="both", expand=True)
        self.body._wheel_target = self
        _install_wheel(self._root())
        self.tooltip = Tooltip(self, theme)
        self._empty = None
        self.set_empty(*empty)

        b = self.body
        b.bind("<Configure>", lambda e: self.redraw())
        self.header.bind("<Configure>", lambda e: self._draw_header())
        b.bind("<Button-1>", self._on_click)
        b.bind("<Double-1>", self._on_double)
        b.bind("<Button-3>", self._on_right)
        b.bind("<Motion>", self._on_motion)
        b.bind("<Leave>", self._on_leave)
        b.bind("<B1-Motion>", self._on_drag)
        b.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag", None))
        for key, fn in (("<Up>", lambda e: self._move(-1)), ("<Down>", lambda e: self._move(1)),
                        ("<Return>", lambda e: self._activate()), ("<space>", self._space),
                        ("<Control-a>", self._select_all), ("<Prior>", lambda e: self._move(-10)),
                        ("<Next>", lambda e: self._move(10))):
            b.bind(key, fn)

    # ---------------------------------------------------------------- data
    def set_rows(self, rows):
        self.rows = list(rows)
        self.selection.reset()
        self._hover = None
        self._clamp()
        self._update_empty()
        self.redraw()
        self.on_select()

    def update_row(self, row_id, **values):
        self.update_rows([row_id], **values)

    def update_rows(self, row_ids, **values):
        """Set the same values on many rows, then redraw once."""
        wanted = set(row_ids)
        for r in self.rows:
            if r["id"] in wanted:
                r.update(values)
        self.redraw()

    def selected_ids(self) -> list:
        return [self.rows[i]["id"] for i in sorted(self.selection.selected) if i < len(self.rows)]

    def select(self, row_ids):
        wanted = set(row_ids)
        self.selection.selected = {i for i, r in enumerate(self.rows) if r["id"] in wanted}
        self.redraw()
        self.on_select()

    def set_empty(self, icon, title, subtitle):
        if self._empty is not None:
            self._empty.destroy()
        self._empty = EmptyState(self.body, self.theme, icon, title, subtitle, bg_key="card")
        self._empty.configure(bg=self._bg)
        self._update_empty()

    def _update_empty(self):
        if self.rows:
            self._empty.place_forget()
        else:
            self._empty.place(relx=0.5, rely=0.45, anchor="center")

    # ---------------------------------------------------------------- geometry
    def _widths(self, total):
        th = self.theme
        widths = [th.px(c.width) for c in self.columns]
        stretch = [i for i, c in enumerate(self.columns) if c.stretch]
        spare = total - sum(widths)
        if spare >= 0:
            if stretch:
                for i in stretch:
                    widths[i] += spare // len(stretch)
            return widths
        # Too narrow: shrink stretch columns first (down to 80px), then everything.
        floor = th.px(80)
        give = sum(max(0, widths[i] - floor) for i in stretch)
        if give:
            take = min(give, -spare)
            for i in stretch:
                widths[i] -= int(take * max(0, widths[i] - floor) / give)
        over = sum(widths) - total
        if over > 0:
            k = total / sum(widths)
            widths = [max(1, int(w * k)) for w in widths]
        return widths

    def _avail(self):
        return max(1, self.body.winfo_width() - self.theme.px(12))   # room for the scrollbar

    def _content_h(self):
        return len(self.rows) * self.rh

    def _clamp(self):
        view = max(1, self.body.winfo_height())
        self._top = max(0, min(self._top, self._content_h() - view))

    def scroll_by(self, rows: float):
        self._top += int(rows * self.rh / 3 * 2)
        self._clamp()
        self.tooltip.hide()
        self.redraw()

    def _index_at(self, y) -> Optional[int]:
        i = int((y + self._top) // self.rh)
        return i if 0 <= i < len(self.rows) else None

    def _column_at(self, x) -> Optional[str]:
        acc = 0
        for col, w in zip(self.columns, self._widths(self._avail())):
            if acc <= x < acc + w:
                return col.key
            acc += w
        return None

    # ---------------------------------------------------------------- drawing
    def _draw_header(self):
        h, th, c = self.header, self.theme, self.theme.c
        h.delete("all")
        W = self.header.winfo_width()
        x = 0
        for col, w in zip(self.columns, self._widths(max(1, W - th.px(12)))):
            title = col.title.upper()
            if col.align == "e":
                h.create_text(x + w - self.pad, self.hh // 2, text=title, anchor="e",
                              font=th.font("caps"), fill=c["muted"])
            elif col.align == "center":
                h.create_text(x + w // 2, self.hh // 2, text=title, font=th.font("caps"),
                              fill=c["muted"])
            else:
                h.create_text(x + self.pad, self.hh // 2, text=title, anchor="w",
                              font=th.font("caps"), fill=c["muted"])
            x += w
        h.create_rectangle(0, self.hh - th.px(1), W, self.hh, fill=c["border"], width=0)

    def redraw(self):
        b, th, c = self.body, self.theme, self.theme.c
        b.delete("all")
        self._trunc.clear()
        W, H = b.winfo_width(), b.winfo_height()
        if W < 4 or H < 4:
            return
        widths = self._widths(self._avail())
        for i in self._visible(H):
            self._draw_row(i, W, widths)
        self._draw_scrollbar(W, H)

    def _visible(self, H):
        first = self._top // self.rh
        return range(first, min(len(self.rows), (self._top + H) // self.rh + 1))

    def _paint_rows(self, indices):
        """Redraw only these rows (hover changes), leaving the rest of the canvas alone."""
        b = self.body
        W, H = b.winfo_width(), b.winfo_height()
        if W < 4 or H < 4:
            return
        widths = self._widths(self._avail())
        shown = self._visible(H)
        for i in indices:
            if i is None or i not in shown:
                continue
            b.delete(f"r{i}")
            for key in [k for k in self._trunc if k[0] == i]:
                del self._trunc[key]
            self._draw_row(i, W, widths)

    def _draw_row(self, i, W, widths):
        b, th, c = self.body, self.theme, self.theme.c
        b.addtag_all("drawn")
        row = self.rows[i]
        y = i * self.rh - self._top
        sel = i in self.selection.selected
        bg = c["row_selected"] if sel else (c["row_hover"] if i == self._hover else self._bg)
        b.create_rectangle(0, y, W - th.px(12), y + self.rh, fill=bg, width=0)
        if sel:
            b.create_rectangle(0, y + th.px(6), th.px(3), y + self.rh - th.px(6),
                               fill=c["accent"], width=0)
        x = 0
        for col, w in zip(self.columns, widths):
            self._draw_cell(i, row, col, x, y, w, bg)
            x += w
        line = th.px(1)
        b.create_rectangle(0, y + self.rh - line, W - th.px(12), y + self.rh,
                           fill=c["border"], width=0)
        b.addtag_withtag(f"r{i}", "!drawn")
        b.dtag("all", "drawn")

    def _text_color(self, row, col):
        c = self.theme.c
        if row.get("muted"):
            return c["faint"]
        override = row.get("colors", {}).get(col.key)
        if override:
            return override
        return c["muted"] if col.kind in ("muted",) else c["text"]

    def _measure(self, font, text):
        k = (font, text)
        v = self._measure_cache.get(k)
        if v is None:
            if len(self._measure_cache) > 20000:
                self._measure_cache.clear()
            v = self._measure_cache[k] = measure(self.body, font, text)
        return v

    def _fit(self, i, key, text, font, width):
        k = (text, font, width)
        out = self._fit_cache.get(k)
        if out is None:
            if len(self._fit_cache) > 5000:
                self._fit_cache.clear()
            out = self._fit_cache[k] = ellipsize(text, lambda s: self._measure(font, s), width)
        if out != text:
            self._trunc[(i, key)] = text
        return out

    def _draw_cell(self, i, row, col, x, y, w, bg):
        b, th, c = self.body, self.theme, self.theme.c
        val = row.get(col.key)
        cy = y + self.rh // 2
        inner = w - 2 * self.pad
        font = th.font("body")
        fg = self._text_color(row, col)
        kind = col.kind
        if val is None or inner <= 0:
            return
        if kind in ("text", "muted", "num"):
            text = self._fit(i, col.key, str(val), font, inner)
            if col.align == "e" or kind == "num":
                b.create_text(x + w - self.pad, cy, text=text, anchor="e", font=font, fill=fg)
            else:
                b.create_text(x + self.pad, cy, text=text, anchor="w", font=font, fill=fg)
        elif kind == "dot":
            text, color = val
            r = th.px(4)
            dot = c["faint"] if row.get("muted") else color
            b.create_oval(x + self.pad, cy - r, x + self.pad + 2 * r, cy + r, fill=dot, width=0)
            b.create_text(x + self.pad + 2 * r + th.px(8), cy, anchor="w", font=font, fill=fg,
                          text=self._fit(i, col.key, text, font, inner - 2 * r - th.px(8)))
        elif kind == "pill":
            text, tone = val
            draw_pill(b, th, x + self.pad, cy, text, tone, outer=bg)
        elif kind == "check":
            self._draw_check(x + w // 2, cy, bool(val), bg, row.get("muted"))
        elif kind in ("file", "text_pill"):
            name, pill_text, tone = val
            left = x + self.pad
            room = inner
            if pill_text:
                pw, _ = pill_size(th, pill_text, b)
                if room - pw - th.px(8) < th.px(90):     # not enough room: the name wins
                    pill_text = None
                else:
                    room -= pw + th.px(8)
            if kind == "file":
                tag = format_tag(name)
                if tag:
                    tf = th.font("caps")
                    tw = self._measure(tf, tag) + th.px(10)
                    th_ = th.px(18)
                    draw_round(b, left, cy - th_ // 2, left + tw, cy + th_ // 2, th.px(4),
                               c["neutral_bg"], c["neutral_border"], bg, bw=th.px(1))
                    b.create_text(left + tw // 2, cy, text=tag, font=tf, fill=c["muted"])
                    left += tw + th.px(8)
                    room -= tw + th.px(8)
            text = self._fit(i, col.key, name, font, max(0, room))
            b.create_text(left, cy, text=text, anchor="w", font=font, fill=fg)
            if pill_text:
                tx = left + self._measure(font, text) + th.px(8)
                draw_pill(b, th, tx, cy, pill_text, tone or "neutral", outer=bg)

    def _draw_check(self, cx, cy, on, bg, muted):
        b, th, c = self.body, self.theme, self.theme.c
        s = th.px(18)
        x, y = cx - s // 2, cy - s // 2
        if on:
            fill = c["faint"] if muted else c["accent"]
            draw_round(b, x, y, x + s, y + s, th.px(5), fill, fill, bg)
            b.create_line(x + s * 0.27, y + s * 0.52, x + s * 0.44, y + s * 0.69, x + s * 0.74,
                          y + s * 0.34, fill=c["on_accent"] if not muted else c["card"],
                          width=max(2, th.px(2)), capstyle="round", joinstyle="round")
        else:
            draw_round(b, x, y, x + s, y + s, th.px(5), c["card"], c["border_strong"], bg,
                       bw=th.px(1.5))

    def _draw_scrollbar(self, W, H):
        total = self._content_h()
        if total <= H:
            self._thumb = None
            return
        th, c = self.theme, self.theme.c
        tw = th.px(6)
        th_h = max(th.px(32), int(H * H / total))
        y = int((H - th_h) * self._top / max(1, total - H))
        x = W - th.px(9)
        draw_round(self.body, x, y + th.px(2), x + tw, y + th_h - th.px(2), tw // 2, c["scroll"],
                   c["scroll"], self._bg)
        self._thumb = (x - th.px(3), y, W, y + th_h)

    # ---------------------------------------------------------------- events
    def _on_click(self, e):
        self.body.focus_set()
        t = getattr(self, "_thumb", None)
        if t and t[0] <= e.x <= t[2]:
            self._drag = (e.y, self._top)
            return
        i = self._index_at(e.y)
        if i is None:
            return
        col = self._column_at(e.x)
        if self.on_cell_click and col and self.on_cell_click(self.rows[i]["id"], col):
            return
        self.selection.click(i, ctrl=bool(e.state & 0x4), shift=bool(e.state & 0x1))
        self.redraw()
        self.on_select()

    def _on_drag(self, e):
        if not self._drag:
            return
        y0, top0 = self._drag
        H = max(1, self.body.winfo_height())
        total = self._content_h()
        self._top = top0 + int((e.y - y0) * total / H)
        self._clamp()
        self.redraw()

    def _on_double(self, e):
        i = self._index_at(e.y)
        if i is not None and self.on_double:
            self.on_double(self.rows[i]["id"])

    def _on_right(self, e):
        i = self._index_at(e.y)
        if i is None or not self.on_right_click:
            return
        if i not in self.selection.selected:
            self.selection.click(i)
            self.redraw()
            self.on_select()
        self.on_right_click(self.rows[i]["id"], e.x_root, e.y_root)

    def _on_motion(self, e):
        i = self._index_at(e.y)
        if i != self._hover:
            old, self._hover = self._hover, i
            self._paint_rows((old, i))
        cell = (i, self._column_at(e.x))
        if cell != self._tip_cell:
            self._tip_cell = cell
            self.tooltip.hide()
            if self._tip_job:
                self.after_cancel(self._tip_job)
                self._tip_job = None
            if cell in self._trunc:
                text = self._trunc[cell]
                self._tip_job = self.after(500, lambda: self.tooltip.show(
                    self.winfo_pointerx(), self.winfo_pointery(), text))

    def _on_leave(self, _e):
        old, self._hover = self._hover, None
        self._tip_cell = None
        if self._tip_job:
            self.after_cancel(self._tip_job)
            self._tip_job = None
        self.tooltip.hide()
        self._paint_rows((old,))

    def _move(self, d):
        if not self.rows:
            return "break"
        cur = max(self.selection.selected) if self.selection.selected else -1
        i = max(0, min(len(self.rows) - 1, cur + d))
        self.selection.click(i)
        y = i * self.rh
        H = self.body.winfo_height()
        if y < self._top:
            self._top = y
        elif y + self.rh > self._top + H:
            self._top = y + self.rh - H
        self._clamp()
        self.redraw()
        self.on_select()
        return "break"

    def _activate(self):
        ids = self.selected_ids()
        if ids and self.on_double:
            self.on_double(ids[0])
        return "break"

    def _space(self, _e):
        check = next((c.key for c in self.columns if c.kind == "check"), None)
        if self.on_cell_click and check:
            for rid in self.selected_ids():
                self.on_cell_click(rid, check)
        return "break"

    def _select_all(self, _e):
        self.selection.select_all(len(self.rows))
        self.redraw()
        self.on_select()
        return "break"
