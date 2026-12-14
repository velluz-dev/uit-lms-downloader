"""Settings tab: two-column grid of cards plus an About card."""

import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

from ...constants import APP_NAME, APP_VERSION, PUBLISHER, PUBLISHER_ROLE, SITES
from ...semesters import course_name, current_semester, timeline
from ..widgets import Button, Card, Checkbox, Dropdown, FitLabel, ScrollFrame, TextInput

THEMES = {"system": "Same as Windows", "light": "Light", "dark": "Dark"}


class SettingsPage(tk.Frame):
    def __init__(self, parent, app):
        self.app, th = app, app.theme
        c, cfg = th.c, app.cfg
        super().__init__(parent, bg=c["bg"])
        self.scroll = ScrollFrame(self, th)
        self.scroll.pack(fill="both", expand=True)
        grid = self.scroll.body
        grid.columnconfigure(0, weight=1, uniform="s")
        grid.columnconfigure(1, weight=1, uniform="s")
        gap = th.px(14)

        def section(r, col, title, colspan=1):
            card = Card(grid, th, padding=(22, 18))
            card.grid(row=r, column=col, columnspan=colspan, sticky="nsew",
                      padx=(0 if col == 0 else gap // 2, 0 if col + colspan == 2 else gap // 2),
                      pady=(0, gap))
            tk.Label(card.body, text=title, font=th.font("h2"), bg=c["card"], fg=c["text"]).pack(
                anchor="w", pady=(0, th.px(12)))
            self.cards.append(card)
            return card.body

        self.cards = []

        def row(parent, pady=0):
            f = tk.Frame(parent, bg=c["card"])
            f.pack(fill="x", pady=pady)
            return f

        # ---- accounts
        acc = section(0, 0, "Accounts")
        self.acc_rows = {}
        for s in SITES:
            r = row(acc, (0, th.px(8)))
            r.columnconfigure(1, weight=1)
            tk.Label(r, text=SITES[s]["label"], font=th.font("body_sb"), bg=c["card"],
                     fg=c["text"], width=12, anchor="w").grid(row=0, column=0, sticky="w")
            status = FitLabel(r, th, "", font_role="small", color_key="muted")
            status.grid(row=0, column=1, sticky="we", padx=(th.px(6), th.px(12)))
            btn = Button(r, th, "Log in", min_width=88)
            btn.grid(row=0, column=2, sticky="e")
            self.acc_rows[s] = (status, btn)

        # ---- download folder
        fold = section(0, 1, "Download folder")
        self.root_var = tk.StringVar(value=cfg["root"])
        TextInput(fold, th, self.root_var, icon="folder").pack(fill="x")
        fb = row(fold, (th.px(10), 0))
        Button(fb, th, "Change…", self.browse).pack(side="left")
        Button(fb, th, "Open", lambda: app.open_path(app.root_dir())).pack(side="left",
                                                                           padx=(th.px(8), 0))

        # ---- automatic sync
        auto = section(1, 0, "Automatic sync")
        self.auto_var = tk.BooleanVar(value=cfg.get("auto_sync", False))
        self.time_var = tk.StringVar(value=cfg.get("auto_time", "20:00"))
        ar = row(auto)
        Checkbox(ar, th, "Sync every day at", self.auto_var).pack(side="left")
        TextInput(ar, th, self.time_var, width_chars=6).pack(side="left", padx=(th.px(10), th.px(8)))
        tk.Label(ar, text="24-hour", font=th.font("small"), bg=c["card"], fg=c["muted"]).pack(
            side="left")
        Button(auto, th, "Save schedule",
               lambda: app.apply_schedule(bool(self.auto_var.get()), self.time_var.get())).pack(
            anchor="w", pady=(th.px(12), 0))

        # ---- notifications
        note = section(1, 1, "Notifications")
        self.notify_var = tk.BooleanVar(value=cfg.get("notify", True))
        Checkbox(note, th, "Notify me about new lectures, tutorials, assignments and tests",
                 self.notify_var, command=self._save).pack(anchor="w")
        Button(note, th, "Send test notification", app.test_notification).pack(
            anchor="w", pady=(th.px(12), 0))

        # ---- size limits
        ask = section(2, 0, "Ask before downloading")
        self.zip_var = tk.StringVar(value=f'{cfg.get("ask_zip_mb", 30):g}')
        self.big_var = tk.StringVar(value=f'{cfg.get("max_file_mb", 300):g}')
        limits = row(ask)
        for i, (label, var) in enumerate((("Zip / rar files bigger than", self.zip_var),
                                          ("Any file bigger than", self.big_var))):
            tk.Label(limits, text=label, font=th.font("body"), bg=c["card"], fg=c["text"]).grid(
                row=i, column=0, sticky="w", pady=(0 if i == 0 else th.px(8), 0))
            ti = TextInput(limits, th, var, width_chars=6)
            ti.grid(row=i, column=1, padx=(th.px(12), th.px(8)), pady=(0 if i == 0 else th.px(8), 0))
            ti.entry.bind("<FocusOut>", lambda e: self._save(), add="+")
            ti.entry.bind("<Return>", lambda e: self._save(), add="+")
            tk.Label(limits, text="MB", font=th.font("body"), bg=c["card"], fg=c["muted"]).grid(
                row=i, column=2, sticky="w", pady=(0 if i == 0 else th.px(8), 0))
        tk.Label(ask, text="Program files (.exe, .msi, .bat…) and reference books always ask.",
                 font=th.font("small"), bg=c["card"], fg=c["muted"]).pack(anchor="w",
                                                                          pady=(th.px(10), 0))

        # ---- appearance
        look = section(2, 1, "Appearance")
        self.theme_var = tk.StringVar(value=THEMES.get(cfg.get("theme", "system"),
                                                       "Same as Windows"))
        Dropdown(look, th, self.theme_var, list(THEMES.values()), command=self._theme,
                 width_chars=16, bg_key="card").pack(anchor="w")
        tk.Label(look, text="Light and dark both use the UIT teal accent.", font=th.font("small"),
                 bg=c["card"], fg=c["muted"]).pack(anchor="w", pady=(th.px(10), 0))

        # ---- semesters (layout 3: worked out from upload dates)
        sems = section(3, 0, "Semesters", colspan=2)
        sr = row(sems)
        tk.Label(sr, text="I'm in semester", font=th.font("body"), bg=c["card"],
                 fg=c["text"]).pack(side="left")
        cur = cfg.get("current_semester")
        self.cur_var = tk.StringVar(value=str(cur) if cur else "")
        ti = TextInput(sr, th, self.cur_var, width_chars=4)
        ti.pack(side="left", padx=(th.px(10), th.px(8)))
        ti.entry.bind("<Return>", lambda e: self._save_current(), add="+")
        Button(sr, th, "Save", self._save_current).pack(side="left")
        tk.Label(sems, text="Each course's semester comes from when its files were uploaded. "
                 "Changing the number here renumbers them all and moves their folders. "
                 "To fix one course, right-click it in the Courses tab.", font=th.font("small"),
                 bg=c["card"], fg=c["muted"], anchor="w", justify="left", wraplength=th.px(820)).pack(
            fill="x", pady=(th.px(10), th.px(8)))
        self.timeline_box = tk.Frame(sems, bg=c["card"])
        self.timeline_box.pack(fill="x")
        self.timeline_rows = []

        # ---- about
        about = section(4, 0, "About", colspan=2)
        self.about_card = self.cards[-1]
        tk.Label(about, text=f"{APP_NAME} {APP_VERSION}  ·  Publisher: {PUBLISHER}, {PUBLISHER_ROLE}  ·  MIT License",
                 font=th.font("body"), bg=c["card"], fg=c["text"]).pack(anchor="w")
        tk.Label(about, text="Runs only on this PC. Talks only to lms.uit.edu.mm and "
                 "lms-archive.uit.edu.mm.", font=th.font("small"), bg=c["card"],
                 fg=c["muted"]).pack(anchor="w", pady=(th.px(3), 0))
        self.refresh_accounts()
        self.show_timeline(app.terms)

    # ---------------------------------------------------------------- app hooks
    def refresh_accounts(self):
        for s, (status, btn) in self.acc_rows.items():
            text, logged_in = self.app.login_status(s)
            status.set(text)
            if logged_in:
                btn.set_text("Log out")
                btn.command = lambda s=s: self.app.logout(s)
            else:
                btn.set_text("Log in")
                btn.command = lambda s=s: self.app.open_login(s)

    def apply_busy(self, on):
        for _, btn in self.acc_rows.values():
            btn.set_enabled(not on)

    def commit(self):
        cfg = self.app.cfg
        cfg["notify"] = bool(self.notify_var.get())
        for key, var in (("ask_zip_mb", self.zip_var), ("max_file_mb", self.big_var)):
            try:
                cfg[key] = max(0.0, float(var.get()))
            except ValueError:
                pass
        cfg["root"] = self.root_var.get().strip() or cfg["root"]

    def show_timeline(self, terms):
        """terms: {course key: (time, semester, source)} -> one line per semester."""
        th, c = self.app.theme, self.app.theme.c
        for w in self.timeline_box.winfo_children():
            w.destroy()
        by_hand = {course_name(k) for k, v in terms.items() if v[2] == "you"}
        self.timeline_rows = []
        for sem, names, first, last in timeline(terms):
            when = f"{datetime.fromtimestamp(first):%b %Y}"
            if f"{datetime.fromtimestamp(last):%b %Y}" != when:
                when += f" – {datetime.fromtimestamp(last):%b %Y}"
            shown = [n + (" (you)" if n in by_hand else "") for n in names]
            text = (f"Semester {sem}" if sem else "Other") + f"  ·  {when}  ·  {', '.join(shown)}"
            self.timeline_rows.append(text)
            FitLabel(self.timeline_box, th, text, font_role="small", color_key="muted").pack(
                fill="x", pady=(0, th.px(2)))
        if not terms:
            text = ("Semesters are worked out on the next sync." if self.app.layout() >= 3 else
                    "Semesters come from course codes until you reorganize your folder.")
            tk.Label(self.timeline_box, text=text, font=th.font("small"), bg=c["card"],
                     fg=c["muted"]).pack(anchor="w")

    # ---------------------------------------------------------------- actions
    def _save_current(self):
        v = self.cur_var.get().strip()
        if v and not (v.isdigit() and 1 <= int(v) <= 20):
            messagebox.showinfo(APP_NAME, "Enter your semester as a number from 1 to 20, "
                                "or leave it empty.", parent=self.app.win)
            return
        n = int(v) if v else None
        if n != current_semester(self.app.cfg):
            self.app.set_current_semester(n)

    def _save(self):
        self.commit()
        self.app.save_cfg()

    def browse(self):
        d = filedialog.askdirectory(initialdir=self.root_var.get() or str(Path.home()),
                                    parent=self.app.win)
        if d:
            self.root_var.set(str(Path(d)))
            self._save()
            self.app.refresh_dashboard()
            self.app.reload_waiting()

    def _theme(self):
        pref = {v: k for k, v in THEMES.items()}[self.theme_var.get()]
        self.app.win.after_idle(lambda: self.app.set_theme(pref))
