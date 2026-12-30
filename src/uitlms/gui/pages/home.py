"""Home tab: sync card, queue banner, 7-day metrics, recent uploads and deadlines."""

import time
import tkinter as tk
import webbrowser

from ...constants import SITES
from ...notifications import _plural, _short_course
from ..dashboard import _upload_time, friendly_date, friendly_when
from ..table import Column, DataTable
from ..widgets import Banner, Button, Card, FitLabel, Link, ProgressBar, ScrollFrame, popup_menu

METRICS = ["Lectures", "Tutorials", "Assignments", "Tests"]
TYPES = ["Lectures", "Tutorials", "Assignments", "Tests", "Reference Books", "Others"]
MISSED = {"offline": "didn't answer", "login": "needs you to log in", "error": "had a problem"}


class HomePage(tk.Frame):
    def __init__(self, parent, app):
        self.app, th = app, app.theme
        c = th.c
        super().__init__(parent, bg=c["bg"])
        gap = th.px(14)
        self.scroll = ScrollFrame(self, th, fill=True)
        self.scroll.pack(fill="both", expand=True)
        page = self.scroll.body

        # ---- sync card
        sync = Card(page, th, padding=(24, 20))
        sync.pack(fill="x")
        b = sync.body
        b.columnconfigure(2, weight=1)
        self.btn_sync = Button(b, th, "Sync now", app.sync_now, variant="primary", icon="sync",
                               height=40, min_width=132)
        self.btn_sync.grid(row=0, column=0, sticky="w")
        self.btn_stop = Button(b, th, "Stop", app.stop_sync, height=40, min_width=84)
        self.btn_stop.grid(row=0, column=1, sticky="w", padx=(th.px(10), 0))
        self.btn_stop.set_enabled(False)
        info = tk.Frame(b, bg=c["card"])
        info.grid(row=0, column=2, sticky="we", padx=(th.px(20), th.px(16)))
        self.status = FitLabel(info, th, app.status_text, font_role="body_sb")
        self.status.pack(fill="x")
        self.last = FitLabel(info, th, "", font_role="small", color_key="muted")
        self.last.pack(fill="x", pady=(th.px(3), 0))
        links = tk.Frame(b, bg=c["card"])
        links.grid(row=0, column=3, sticky="e")
        Link(links, th, "Open in browser", lambda: app.open_path(app.root_dir() / "index.html"),
             icon="open").pack(side="left", padx=(0, th.px(18)))
        Link(links, th, "Open folder", lambda: app.open_path(app.root_dir()),
             icon="folder").pack(side="left")
        self.prog = ProgressBar(b, th)
        self.prog.grid(row=1, column=0, columnspan=4, sticky="we", pady=(th.px(18), 0))

        # ---- why the last check failed (shown until one is good)
        self.problem_var = tk.StringVar()
        self.problem_banner = Banner(page, th, self.problem_var, "Try again", app.fix_problem)

        # ---- queue banner (shown only when files are waiting)
        self.banner_var = tk.StringVar()
        self.banner = Banner(page, th, self.banner_var, "Review in Queue",
                             lambda: app.select_tab("queue"))
        self._sync_card = sync

        # ---- one-time move into the new folder layout
        self.layout_var = tk.StringVar()
        self.layout_banner = Banner(page, th, self.layout_var, "Reorganize", app.reorganize,
                                    tone="info", icon="folder",
                                    secondary=("Not now", self.hide_layout_banner))

        # ---- a newer version on GitHub (exe only)
        self.update_var = tk.StringVar()
        self.update_banner = Banner(page, th, self.update_var, "Update now", app.update_now,
                                    tone="info", icon="sync",
                                    secondary=("Later", app.update_later))

        # ---- metric cards
        self.metrics = tk.Frame(page, bg=c["bg"])
        self.metrics.pack(fill="x", pady=(gap, 0))
        self.metric_vars, self.metric_cards = {}, {}
        for i, cat in enumerate(METRICS):
            self.metrics.columnconfigure(i, weight=1, uniform="m")
            card = Card(self.metrics, th, padding=(20, 16))
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else gap, 0))
            v = tk.StringVar(value="0")
            tk.Label(card.body, textvariable=v, font=th.font("metric"), bg=c["card"],
                     fg=th.cat[cat]).pack(anchor="w")
            tk.Label(card.body, text=cat, font=th.font("body_sb"), bg=c["card"],
                     fg=c["text"]).pack(anchor="w", pady=(th.px(2), 0))
            tk.Label(card.body, text="Last 7 days", font=th.font("small"), bg=c["card"],
                     fg=c["muted"]).pack(anchor="w", pady=(th.px(1), 0))
            self._clickable(card, lambda e, k=cat: self.set_filter(k), cat)
            self.metric_vars[cat], self.metric_cards[cat] = v, card

        # ---- footer and activity log
        foot = tk.Frame(page, bg=c["bg"])
        foot.pack(side="bottom", fill="x", pady=(th.px(12), 0))
        self.log_link = Link(foot, th, "Show activity log", self.toggle_log, bg_key="bg")
        self.log_link.pack(side="left")
        tk.Label(foot, text="Double-click a file to open it  ·  Double-click a deadline to open it "
                 "on the LMS", font=th.font("small"), bg=c["bg"], fg=c["muted"]).pack(side="right")
        self.logcard = Card(page, th, padding=(16, 12))
        self.logbox = tk.Text(self.logcard.body, height=7, wrap="word", relief="flat", bd=0,
                              highlightthickness=0, bg=c["card"], fg=c["muted"],
                              insertbackground=c["text"], font=th.font("mono"))
        self.logbox.pack(fill="both", expand=True)

        # ---- recent uploads and deadlines
        lower = tk.Frame(page, bg=c["bg"])
        lower.pack(fill="both", expand=True, pady=(gap, 0))
        lower.columnconfigure(0, weight=1, uniform="l")
        lower.columnconfigure(1, weight=1, uniform="l")
        lower.rowconfigure(0, weight=1)
        rcard = Card(lower, th, padding=(20, 16, 20, 14))
        rcard.grid(row=0, column=0, sticky="nsew", padx=(0, gap // 2))
        dcard = Card(lower, th, padding=(20, 16, 20, 14))
        dcard.grid(row=0, column=1, sticky="nsew", padx=(gap // 2, 0))

        rhead = tk.Frame(rcard.body, bg=c["card"])
        rhead.pack(fill="x", pady=(0, th.px(6)))
        self.recent_title = tk.Label(rhead, text="Recent uploads", font=th.font("h2"),
                                     bg=c["card"], fg=c["text"])
        self.recent_title.pack(side="left")
        self.clear_filter = Link(rhead, th, "Show all types", lambda: self.set_filter(None),
                                 font_role="small_sb")
        Link(rcard.body, th, "View all uploads  →",
             lambda: app.open_path(app.root_dir() / "index.html"),
             font_role="small_sb").pack(side="bottom", anchor="w", pady=(th.px(10), 0))
        self.recent = DataTable(
            rcard.body, th,
            [Column("type", "Type", 116, kind="dot"), Column("course", "Course", 150, stretch=True, kind="muted"),
             Column("file", "File", 220, stretch=True, kind="file"),
             Column("up", "Uploaded", 104, align="e", kind="num")],
            on_double=self.open_recent, on_right_click=self.type_menu,
            empty=("doc", "No files yet", "Click Sync now to download your courses."))
        self.recent.pack(fill="both", expand=True)

        tk.Label(dcard.body, text="Upcoming deadlines", font=th.font("h2"), bg=c["card"],
                 fg=c["text"]).pack(anchor="w", pady=(0, th.px(6)))
        self.deadlines = DataTable(
            dcard.body, th,
            [Column("when", "When", 150), Column("what", "What", 240, stretch=True,
                                                  kind="text_pill")],
            on_double=self.open_deadline,
            empty=("calendar", "No upcoming deadlines", "You're all caught up!"))
        self.deadlines.pack(fill="both", expand=True)
        self._recent_map, self._deadline_urls = {}, {}
        self._paint_filter()

    # ---------------------------------------------------------------- helpers
    def _clickable(self, card, fn, cat):
        th = self.app.theme

        def hover(on):
            if self.app.state["filter"] != cat:
                card.set_border(th.c["border_strong"] if on else th.c["border"])

        def walk(w):
            w.configure(cursor="hand2")
            w.bind("<Button-1>", fn)
            w.bind("<Enter>", lambda e: hover(True), add="+")
            w.bind("<Leave>", lambda e: hover(False), add="+")
            for ch in w.winfo_children():
                walk(ch)
        walk(card)

    def _paint_filter(self):
        th, flt = self.app.theme, self.app.state["filter"]
        for cat, card in self.metric_cards.items():
            card.set_border(th.c["accent"] if cat == flt else th.c["border"])
        self.recent_title.configure(text=f"Recent uploads  ·  {flt}" if flt else "Recent uploads")
        if flt:
            self.clear_filter.pack(side="right")
        else:
            self.clear_filter.pack_forget()

    def set_filter(self, cat):
        st = self.app.state
        st["filter"] = None if (cat is None or st["filter"] == cat) else cat
        self._paint_filter()
        if self.app.last_dash is not None:
            self._fill_recent(self.app.last_dash["recent"])

    def toggle_log(self):
        if self.logcard.winfo_ismapped():
            self.logcard.pack_forget()
            self.log_link.label.configure(text="Show activity log")
        else:
            self.logcard.pack(side="bottom", fill="x", pady=(self.app.theme.px(12), 0))
            self.log_link.label.configure(text="Hide activity log")
            self.logbox.see("end")

    # ---------------------------------------------------------------- app hooks
    def apply_busy(self, on):
        self.btn_sync.set_enabled(not on)
        self.btn_sync.set_text("Syncing…" if on else "Sync now")
        self.btn_stop.set_enabled(on)
        if not on:
            self.prog.reset()

    def append_log(self, line):
        self.logbox.insert("end", line + "\n")
        if int(self.logbox.index("end-1c").split(".")[0]) > 3000:
            self.logbox.delete("1.0", "1000.0")
        self.logbox.see("end")

    def set_status(self, text):
        self.status.set(text)

    def set_progress(self, done, total):
        self.prog.set(done, total)

    def apply(self, d):
        cfg = self.app.cfg
        for cat, v in self.metric_vars.items():
            v.set(str(d["week"].get(cat, 0)))
        self._paint_filter()
        self._fill_recent(d["recent"])
        self._fill_deadlines(d["deadlines"])
        if d["last"]:
            when, cnt = d["last"]
            parts = [f"Last sync {friendly_date(when)}",
                     f"{cnt.get('new', 0)} new, {cnt.get('updated', 0)} updated"
                     + (f", {cnt['failed']} failed" if cnt.get("failed") else "")]
            parts += [f"{SITES[site]['label']} {MISSED[kind]}" for site, kind, _ in d.get("missed", ())]
            if cfg.get("auto_sync"):
                parts.append(f"auto-sync daily at {cfg.get('auto_time')}")
            self.last.set("  ·  ".join(parts))
        else:
            self.last.set("Not synced yet")
        self._show_problem(d)
        n = d["waiting"]
        if n:
            self.banner_var.set(f"{_plural(n, 'file')} waiting for your OK "
                                "(exe, reference book or big zip)")
            self._show(self.banner)
        else:
            self.banner.pack_forget()

    def _show(self, banner):
        """Show a bar under the sync card; the one about a failed check stays on top."""
        first = self.problem_banner
        under = first if banner is not first and first.winfo_manager() else self._sync_card
        banner.pack(fill="x", pady=(self.app.theme.px(14), 0), after=under)

    def _show_problem(self, d):
        p = d.get("problem")
        if not p:
            self.problem_banner.pack_forget()
            return
        site, action = SITES[p["site"]]["label"], "Try again"
        if p["kind"] == "offline":
            text = f"Couldn't reach {site}."
            if d["last"]:
                text += f" Last good check: {friendly_date(d['last'][0])}."
            if self.app.keeps_trying(d):
                text += " The app keeps trying by itself."
        elif p["kind"] == "login":
            text, action = (f"{site} needs you to log in again. New files aren't downloading "
                            "until you do."), "Log in"
        else:
            why = " ".join(p["text"].split())
            text = ("The last check stopped with an error: "
                    + (why if len(why) <= 80 else why[:79] + "…"))
        self.problem_var.set(text)
        self.problem_banner.link.label.configure(text=action + "  →")
        self._show(self.problem_banner)

    def _fill_recent(self, recent):
        th, flt = self.app.theme, self.app.state["filter"]
        rows, self._recent_map = [], {}
        for i, r in enumerate(recent):
            if flt and r["category"] != flt:
                continue
            pending = r["status"] == "pending"
            rows.append({"id": i,
                         "type": (r["category"], th.cat.get(r["category"], th.cat["Others"])),
                         "course": _short_course(r["course"]),
                         "file": (r["filename"], "Queued" if pending else None, "warning"),
                         "up": friendly_date(_upload_time(r))})
            self._recent_map[i] = r
        self.recent.set_rows(rows)

    def _fill_deadlines(self, deadlines):
        th, now = self.app.theme, time.time()
        rows, self._deadline_urls = [], {}
        for i, x in enumerate(deadlines):
            row = {"id": i, "when": friendly_when(x["t"]),
                   "what": (f'{_short_course(x["course"])}  ·  {x["name"]}', x["kind"],
                            "info" if x["kind"] == "Assignment" else "violet")}
            if x["t"] < now:
                row["muted"] = True
            elif x["t"] - now < 3 * 86400:
                row["colors"] = {"when": th.c["danger_fg"]}
            rows.append(row)
            self._deadline_urls[i] = x["url"]
        self.deadlines.set_rows(rows)

    def open_recent(self, rid):
        r = self._recent_map.get(rid)
        if not r:
            return
        if r["status"] == "pending":
            self.app.select_tab("queue")
        elif r["rel_path"]:
            self.app.open_path(self.app.root_dir() / r["rel_path"])

    def show_layout_banner(self, n):
        self.layout_var.set(f"New folder layout: move your {_plural(n, 'file')} into "
                            "UIT_lms / Archive > Semester > course folders?")
        self._show(self.layout_banner)

    def hide_layout_banner(self):
        self.layout_banner.pack_forget()

    def show_update_banner(self, version):
        self.update_var.set(f"Version {version} is available.")
        self._show(self.update_banner)

    def hide_update_banner(self):
        self.update_banner.pack_forget()

    def type_menu(self, rid, x, y):
        """Right-click on a recent file: move it to another type folder."""
        r = self._recent_map.get(rid)
        if not r or not r["rel_path"]:
            return
        if int(self.app.cfg.get("layout") or 1) < 2:
            items = [("Reorganize your folder first", None)]
        elif self.app.state["busy"]:
            items = [("Wait until the sync finishes", None)]
        else:
            items = [(t, (lambda t=t: self.app.set_type(r["site"], r["key"], t)), t == r["category"])
                     for t in TYPES]
        popup_menu(self.recent.body, self.app.theme, items, x, y)

    def open_deadline(self, rid):
        url = self._deadline_urls.get(rid)
        if url:
            webbrowser.open(url)
