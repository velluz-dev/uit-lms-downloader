"""Queue tab: files that wait for the user's OK before downloading."""

import re
import tkinter as tk

from ...naming import fmt_size
from ..dashboard import friendly_date
from ..table import Column, DataTable
from ..widgets import Button, Card

CHOICE = {None: ("Ask later", "neutral"), "yes": ("Download", "success"), "no": ("Skip", "warning")}
CYCLE = {None: "yes", "yes": "no", "no": None}


def short_reason(reason: str) -> str:
    """"reference book (23.0 MB)" -> "Reference book" (the size has its own column)."""
    r = re.sub(r"\s*\([^)]*\)\s*$", "", reason or "").strip()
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
                         text="Program files (.exe…), reference books, big zips and very large files "
                              "aren't downloaded automatically. Choose Download or Skip, then save. "
                              "Your choice is remembered.")
        intro.pack(fill="x", pady=(th.px(3), th.px(14)))
        intro.bind("<Configure>", lambda e: intro.configure(wraplength=max(200, e.width - 4)))

        # ---- bottom action bar
        bar = tk.Frame(b, bg=c["card"])
        bar.pack(side="bottom", fill="x")
        tk.Frame(b, bg=c["border"], height=th.px(1)).pack(side="bottom", fill="x",
                                                          pady=(th.px(12), th.px(14)))
        Button(bar, th, "Download", lambda: self.choose("yes")).pack(side="left")
        Button(bar, th, "Skip", lambda: self.choose("no")).pack(side="left", padx=(th.px(8), 0))
        Button(bar, th, "Ask later", lambda: self.choose(None)).pack(side="left",
                                                                     padx=(th.px(8), 0))
        tk.Label(bar, text="Applies to selected rows, or all rows if none are selected",
                 font=th.font("small"), bg=c["card"], fg=c["muted"]).pack(side="left",
                                                                          padx=(th.px(14), 0))
        self.btn_save = Button(bar, th, "Save & download", self.save, variant="primary",
                               icon="check", height=38)
        self.btn_save.pack(side="right")

        self.table = DataTable(
            b, th,
            [Column("choice", "Choice", 112, kind="pill"),
             Column("file", "File", 240, stretch=True, kind="file"),
             Column("reason", "Why it asks", 150, kind="muted"),
             Column("source", "Source", 250, stretch=True, kind="muted"),
             Column("up", "Uploaded", 112, align="e", kind="num"),
             Column("size", "Size", 88, align="e", kind="num")],
            selectmode="extended", on_double=self.cycle,
            empty=("inbox", "Nothing waiting", "Files that need your OK will show up here."))
        self.table.pack(fill="both", expand=True)
        self.data: list = []
        if app.waiting_loaded:
            self.apply(app.waiting)

    def apply(self, rows):
        self.data = rows
        out = []
        for i, r in enumerate(rows):
            src = " › ".join(x for x in (r["course"].split("/")[-1], r["week"], r["module"]) if x)
            out.append({"id": i, "choice": CHOICE[r["decision"]],
                        "file": (r["filename"], None, None), "reason": short_reason(r["reason"]),
                        "source": src,
                        "up": friendly_date(r["time_created"] or r["time_modified"]),
                        "size": fmt_size(r["size"])})
        self.table.set_rows(out)
        total = sum(r["size"] or 0 for r in rows)
        self.count.configure(text=f"{len(rows)} files  ·  {fmt_size(total)}" if rows else "")

    def choose(self, decision):
        ids = self.table.selected_ids() or [r["id"] for r in self.table.rows]
        for i in ids:
            self.data[i]["decision"] = decision
            self.table.update_row(i, choice=CHOICE[decision])

    def cycle(self, rid):
        self.table.selection.click(rid)
        self.choose(CYCLE[self.data[rid]["decision"]])

    def choices(self):
        return [(r["site"], r["key"], r["decision"]) for r in self.data]

    def save(self):
        self.app.save_decisions(self.choices())

    def apply_busy(self, on):
        self.btn_save.set_enabled(not on)
