"""Queue tab: files that wait for the user's OK before downloading."""

import re
import tkinter as tk
from tkinter import messagebox

from ...constants import APP_NAME
from ...naming import course_dir_name, fmt_size
from ...notifications import _plural
from ..dashboard import friendly_date
from ..table import Column, DataTable
from ..widgets import Button, Card, Pill

CHOICE = {None: ("Ask later", "neutral"), "yes": ("Download", "success"), "no": ("Skip", "warning")}
CYCLE = {None: "yes", "yes": "no", "no": None}
LEGEND = (("yes", "get it on this PC"),
          ("no", "don't download it (you can change this here later)"),
          (None, "keep it here and decide another time"))


def short_reason(reason: str) -> str:
    """"reference book (23.0 MB)" -> "Reference book" (the size has its own column);
    "program file (.exe) that can run on your PC" -> "Program file (.exe)"."""
    r = re.sub(r"\s*\(\s*[\d.,]+\s*[KMGT]?B\s*\)\s*$", "", reason or "").strip()
    r = re.sub(r"\s+that\s.*$", "", r)
    return r[:1].upper() + r[1:]


class QueuePage(tk.Frame):
    def __init__(self, parent, app):
        self.app, th = app, app.theme
        c = th.c
        super().__init__(parent, bg=c["bg"])
        card = Card(self, th, padding=(24, 20, 24, 18))
        card.pack(fill="both", expand=True)
        b = card.body

        head = tk.Frame(b, bg=c["card"])
        head.pack(fill="x")
        tk.Label(head, text="Files waiting for your OK", font=th.font("h2"), bg=c["card"],
                 fg=c["text"]).pack(side="left")
        self.count = tk.Label(head, text="", font=th.font("small"), bg=c["card"], fg=c["muted"])
        self.count.pack(side="right")
        intro = tk.Label(b, font=th.font("small"), bg=c["card"], fg=c["muted"], anchor="w",
                         justify="left",
                         text="These files weren't downloaded automatically: program files (.exe…), "
                              "reference books, big zips and very large files. Choose what to do with "
                              "each one, then click Save choices.")
        intro.pack(fill="x", pady=(th.px(3), th.px(10)))
        intro.bind("<Configure>", lambda e: intro.configure(wraplength=max(200, e.width - 4)))

        # ---- what each choice means
        legend = tk.Frame(b, bg=c["card"])
        legend.pack(fill="x", pady=(0, th.px(6)))
        for i, (d, what) in enumerate(LEGEND):
            text, tone = CHOICE[d]
            Pill(legend, th, text, tone).pack(side="left", padx=(0 if i == 0 else th.px(18), th.px(6)))
            tk.Label(legend, text=what, font=th.font("small"), bg=c["card"],
                     fg=c["text"]).pack(side="left")
        tk.Label(b, text="Click a file's choice to change it. To change many at once, select rows "
                 "(Ctrl+click, Shift+click or Ctrl+A) and use the buttons below.",
                 font=th.font("small"), bg=c["card"], fg=c["muted"], anchor="w").pack(
            fill="x", pady=(0, th.px(12)))

        # ---- bottom action bar
        bar = tk.Frame(b, bg=c["card"])
        bar.pack(side="bottom", fill="x")
        tk.Frame(b, bg=c["border"], height=th.px(1)).pack(side="bottom", fill="x",
                                                          pady=(th.px(12), th.px(14)))
        self.bulk = []
        for i, d in enumerate(("yes", "no", None)):
            btn = Button(bar, th, CHOICE[d][0], lambda d=d: self.choose(d))
            btn.pack(side="left", padx=(0 if i == 0 else th.px(8), 0))
            self.bulk.append(btn)
        self.btn_save = Button(bar, th, "Save choices", self.save, variant="primary",
                               icon="check", height=38)
        self.btn_save.pack(side="right")
        self.unsaved = tk.Label(bar, text="", font=th.font("small_sb"), bg=c["card"],
                                fg=c["warning_fg"])
        self.unsaved.pack(side="right", padx=(0, th.px(14)))

        self.table = DataTable(
            b, th,
            [Column("choice", "Choice", 112, kind="pill"),
             Column("file", "File", 240, stretch=True, kind="file"),
             Column("reason", "Why it asks", 160, kind="muted"),
             Column("source", "Source", 240, stretch=True, kind="muted"),
             Column("up", "Uploaded", 112, align="e", kind="num"),
             Column("size", "Size", 88, align="e", kind="num")],
            selectmode="extended", on_double=self.cycle, on_cell_click=self._cell_click,
            on_select=self._refresh_bar,
            empty=("inbox", "Nothing waiting", "Files that need your OK will show up here."))
        self.table.pack(fill="both", expand=True)
        self.data: list = []             # App.waiting: "saved" is each row's decision as stored
        self._busy = False
        if app.waiting_loaded:
            self.apply(app.waiting)
        else:
            self._refresh_bar()

    # ---------------------------------------------------------------- data
    def apply(self, rows):
        """Show these rows. The ones that were selected stay selected."""
        picked = {(r["site"], r["key"]) for r in map(self.data.__getitem__, self.table.selected_ids())}
        self.data = rows
        out = []
        for r in rows:
            r.setdefault("saved", r["decision"])
        for i, r in enumerate(rows):
            src = " › ".join(x for x in (course_dir_name(r["course"]), r["week"], r["module"]) if x)
            out.append({"id": i, "choice": CHOICE[r["decision"]], "file": self._file(i),
                        "reason": short_reason(r["reason"]), "source": src,
                        "up": friendly_date(r["time_created"] or r["time_modified"]),
                        "size": fmt_size(r["size"])})
        self.table.set_rows(out)
        if picked:
            self.table.select(i for i, r in enumerate(rows) if (r["site"], r["key"]) in picked)
        total = sum(r["size"] or 0 for r in rows)
        self.count.configure(text=f"{len(rows)} files  ·  {fmt_size(total)}" if rows else "")
        self._refresh_bar()

    def _file(self, i):
        changed = self.data[i]["decision"] != self.data[i]["saved"]
        return (self.data[i]["filename"], "Not saved" if changed else None, "info")

    def _changed(self) -> list:
        return [i for i, r in enumerate(self.data) if r["decision"] != r["saved"]]

    def _refresh_bar(self):
        n_sel, n_all = len(self.table.selected_ids()), len(self.table.rows)
        for btn, d in zip(self.bulk, ("yes", "no", None)):
            word = CHOICE[d][0]
            if n_sel:
                btn.set_text(f"{word} for selected ({n_sel})" if d is None else
                             f"{word} selected ({n_sel})")
            else:
                btn.set_text(f"{word} for all {n_all}" if d is None else f"{word} all {n_all}")
            btn.set_enabled(bool(n_all))
        n = len(self._changed())
        self.unsaved.configure(text=f"{_plural(n, 'change')} not saved" if n else "")
        self.btn_save.set_enabled(bool(n) and not self._busy)

    # ---------------------------------------------------------------- actions
    def _set(self, ids, decision):
        for i in ids:
            self.data[i]["decision"] = decision
        wanted = set(ids)
        for r in self.table.rows:
            if r["id"] in wanted:
                r["choice"], r["file"] = CHOICE[decision], self._file(r["id"])
        self.table.redraw()
        self._refresh_bar()

    def choose(self, decision):
        """Bulk buttons: the selected rows, or every row when none is selected."""
        self._set(self.table.selected_ids() or [r["id"] for r in self.table.rows], decision)

    def cycle(self, rid):
        self._set([rid], CYCLE[self.data[rid]["decision"]])

    def _cell_click(self, rid, col):
        if col == "choice":
            self.cycle(rid)
            return True
        return False

    def choices(self):
        return [(r["site"], r["key"], r["decision"]) for r in self.data]

    def save(self):
        changed = self._changed()
        if not changed:
            return
        get = [i for i in changed if self.data[i]["decision"] == "yes"]
        skip = [i for i in changed if self.data[i]["decision"] == "no"]
        later = sum(1 for r in self.data if r["decision"] is None)
        lines = []
        if get:
            size = fmt_size(sum(self.data[i]["size"] or 0 for i in get))
            lines.append(f"•  Download {_plural(len(get), 'file')} now ({size})")
        if skip:
            lines.append(f"•  Skip {_plural(len(skip), 'file')}. You can change this here later.")
        if later:
            lines.append(f"•  {_plural(later, 'file')} {'stays' if later == 1 else 'stay'} "
                         "in the queue for later")
        if not messagebox.askyesno(APP_NAME, "Save your choices?\n\n" + "\n".join(lines),
                                   parent=self.app.win):
            return
        self.table.select(())
        self.app.save_decisions(self.choices())

    def apply_busy(self, on):
        self._busy = on
        self._refresh_bar()
