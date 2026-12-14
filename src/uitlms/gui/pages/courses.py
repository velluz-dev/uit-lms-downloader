"""Courses tab: semester filter, search and per-course include/exclude."""

import html
import json
import tkinter as tk
from tkinter import simpledialog

from ...constants import APP_NAME, SITES
from ...naming import note_new_semesters, semester_allowed
from ..table import Column, DataTable
from ..widgets import Button, Card, Checkbox, TextInput, popup_menu

HINT_CODE = "1st digit of the code: CST-4105 = Semester 4"
HINT_TIME = "Worked out from upload dates · right-click a course to change it"


class CoursesPage(tk.Frame):
    def __init__(self, parent, app):
        self.app, th = app, app.theme
        c = th.c
        super().__init__(parent, bg=c["bg"])
        card = Card(self, th, padding=(24, 20))
        card.pack(fill="both", expand=True)
        b = card.body

        head = tk.Frame(b, bg=c["card"])
        head.pack(fill="x")
        tk.Label(head, text="Courses to sync", font=th.font("h2"), bg=c["card"],
                 fg=c["text"]).pack(side="left")
        self.count = tk.Label(head, text="", font=th.font("small"), bg=c["card"], fg=c["muted"])
        self.count.pack(side="right")
        tk.Label(b, text="Tick the semesters you want. Click a row's box to include or exclude a "
                 "single course. New courses are included automatically.", font=th.font("small"),
                 bg=c["card"], fg=c["muted"], anchor="w", justify="left").pack(
            fill="x", pady=(th.px(3), th.px(14)))

        semrow = tk.Frame(b, bg=c["card"])
        semrow.pack(fill="x", pady=(0, th.px(14)))
        tk.Label(semrow, text="Semesters", font=th.font("body_sb"), bg=c["card"],
                 fg=c["text"]).pack(side="left", padx=(0, th.px(14)))
        self.sem_box = tk.Frame(semrow, bg=c["card"])
        self.sem_box.pack(side="left")
        self.sem_hint = tk.Label(semrow, text=HINT_CODE, font=th.font("small"), bg=c["card"],
                                 fg=c["faint"])
        self.sem_hint.pack(side="right")
        self.sem_vars, self.sem_checks = {}, {}

        bar = tk.Frame(b, bg=c["card"])
        bar.pack(fill="x", pady=(0, th.px(12)))
        self.btn_reload = Button(bar, th, "Reload courses", lambda: app.in_thread(app.load_courses),
                                 icon="sync")
        self.btn_reload.pack(side="left")
        Button(bar, th, "Include all", lambda: self.set_all(True)).pack(side="left",
                                                                        padx=(th.px(8), 0))
        Button(bar, th, "Exclude all", lambda: self.set_all(False)).pack(side="left",
                                                                         padx=(th.px(8), 0))
        self.search_var = tk.StringVar()
        TextInput(bar, th, self.search_var, width_chars=26, icon="search",
                  placeholder="Search code or name").pack(side="right")
        self.search_var.trace_add("write", lambda *a: self.paint())

        tk.Label(b, text="Skipped rows belong to a semester you unticked or a course you excluded.",
                 font=th.font("small"), bg=c["card"], fg=c["muted"]).pack(side="bottom", anchor="w",
                                                                          pady=(th.px(10), 0))
        self.table = DataTable(
            b, th,
            [Column("sync", "Sync", 64, align="center", kind="check"),
             Column("sem", "Semester", 110, kind="muted"), Column("site", "Site", 120, kind="muted"),
             Column("code", "Code", 180), Column("name", "Course", 360, stretch=True,
                                                  kind="text_pill")],
            selectmode="extended", on_cell_click=self._cell_click, on_right_click=self.course_menu,
            on_double=lambda rid: self.toggle(rid),
            empty=("book", "No courses yet", "Log in, then click Reload courses."))
        self.table.pack(fill="both", expand=True)
        self.set_courses(app.state["courses"])

    # ---------------------------------------------------------------- data
    def set_courses(self, rows):
        self.app.state["courses"] = list(rows)
        cfg = self.app.cfg
        seen = json.dumps(cfg.get("semesters_seen"), sort_keys=True)
        for site in sorted({s for s, _ in rows}):
            sems = {self._sem(s, c) for s, c in rows if s == site}
            for sem in note_new_semesters(cfg, site, sems):
                self.app.log(f"New semester {sem} found, added to sync.")
        if json.dumps(cfg["semesters_seen"], sort_keys=True) != seen:
            self.app.save_cfg()
        self.sem_hint.configure(text=HINT_TIME if self.app.layout() >= 3 else HINT_CODE)
        self._build_semesters(rows)
        self.paint()

    def _sem(self, site, crs):
        return self.app.semester_of(site, crs)

    def _sem_text(self, sem):
        if sem:
            return f"Semester {sem}"
        return "Not sorted yet" if self.app.layout() >= 3 else "Other"

    def _build_semesters(self, rows):
        th = self.app.theme
        for w in self.sem_box.winfo_children():
            w.destroy()
        self.sem_vars.clear()
        self.sem_checks.clear()
        counts = {}
        for site, crs in rows:
            k = self._sem(site, crs)
            if k is None and self.app.layout() >= 3:
                continue                     # gets its semester on the next sync
            counts[k if k is not None else "other"] = counts.get(k if k is not None else "other", 0) + 1
        keys = sorted(k for k in counts if k != "other") + (["other"] if "other" in counts else [])
        for k in keys:
            v = tk.BooleanVar(value=semester_allowed(self.app.cfg, None if k == "other" else k))
            name = "Other" if k == "other" else f"Semester {k}"
            cb = Checkbox(self.sem_box, th, f"{name} · {counts[k]}", v, command=self.save_semesters)
            cb.pack(side="left", padx=(0, th.px(16)))
            self.sem_vars[k], self.sem_checks[k] = v, cb

    def _excluded(self, site):
        return set(map(str, self.app.cfg["excluded_courses"].get(site, [])))

    def paint(self):
        cfg, q = self.app.cfg, self.search_var.get().strip().lower()
        rows, n_sync = [], 0
        courses = sorted(self.app.state["courses"],
                         key=lambda sc: (self._sem(*sc) or 99, sc[1].get("shortname", "")))
        for site, crs in courses:
            sem = self._sem(site, crs)
            excluded = str(crs["id"]) in self._excluded(site)
            skipped = excluded or not semester_allowed(cfg, sem)
            n_sync += not skipped
            code, name = crs.get("shortname", ""), html.unescape(crs.get("fullname", ""))
            if q and q not in code.lower() and q not in name.lower():
                continue
            rows.append({"id": f"{site}:{crs['id']}", "sync": not excluded,
                         "sem": self._sem_text(sem),
                         "site": SITES[site]["label"], "code": code,
                         "name": (name, "Skipped" if skipped else None, "neutral"),
                         "muted": skipped})
        self.table.set_rows(rows)
        total = len(self.app.state["courses"])
        self.count.configure(text=f"{n_sync} of {total} courses will sync" if total else "")

    # ---------------------------------------------------------------- actions
    def save_semesters(self):
        chosen = [k for k, v in self.sem_vars.items() if v.get()]
        self.app.cfg["semesters"] = [] if len(chosen) == len(self.sem_vars) else chosen
        self.app.save_cfg()
        self.paint()

    def _set(self, rid, include):
        site, cid = rid.split(":", 1)
        ex = self._excluded(site)
        if include:
            ex.discard(cid)
        else:
            ex.add(cid)
        self.app.cfg["excluded_courses"][site] = sorted(ex)

    def toggle(self, rid):
        site, cid = rid.split(":", 1)
        self._set(rid, cid in self._excluded(site))
        self.app.save_cfg()
        self.paint()

    def _cell_click(self, rid, col):
        if col == "sync":
            self.toggle(rid)
            return True
        return False

    def set_all(self, include):
        for r in self.table.rows:           # the rows shown (respects the search box)
            self._set(r["id"], include)
        self.app.save_cfg()
        self.paint()

    def course_menu(self, rid, x, y):
        """Right-click a course: set its semester by hand (layout 3)."""
        found = [(s, c) for s, c in self.app.state["courses"] if f"{s}:{c['id']}" == rid]
        if not found:
            return
        site, crs = found[0]
        if self.app.layout() < 3:
            items = [("Reorganize your folder first", None)]
        elif self.app.state["busy"]:
            items = [("Wait until the sync finishes", None)]
        else:
            def pick():
                n = self.ask_semester(crs.get("shortname") or crs.get("fullname"),
                                      self._sem(site, crs))
                if n:
                    self.app.set_semester(site, crs, n)
            items = [("Set semester…", pick)]
        popup_menu(self.table.body, self.app.theme, items, x, y)

    def ask_semester(self, name, current):
        return simpledialog.askinteger(
            APP_NAME, f"Which of your semesters was {name}?\n\nIts files move to that "
            "Semester folder. Your choice is kept on every sync.", parent=self.app.win,
            initialvalue=current or 1, minvalue=1, maxvalue=20)

    def apply_busy(self, on):
        self.btn_reload.set_enabled(not on)
