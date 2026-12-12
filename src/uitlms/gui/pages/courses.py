"""Courses tab: semester filter, search and per-course include/exclude."""

import html
import tkinter as tk

from ...constants import SITES
from ...naming import course_semester, note_new_semesters, semester_allowed
from ..table import Column, DataTable
from ..widgets import Button, Card, Checkbox, TextInput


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
        tk.Label(semrow, text="1st digit of the code: CST-4105 = Semester 4", font=th.font("small"),
                 bg=c["card"], fg=c["faint"]).pack(side="right")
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
            selectmode="extended", on_cell_click=self._cell_click,
            on_double=lambda rid: self.toggle(rid),
            empty=("book", "No courses yet", "Log in, then click Reload courses."))
        self.table.pack(fill="both", expand=True)
        self.set_courses(app.state["courses"])

    # ---------------------------------------------------------------- data
    def set_courses(self, rows):
        self.app.state["courses"] = list(rows)
        cfg = self.app.cfg
        seen = list(cfg.get("semesters_seen") or [])
        for sem in note_new_semesters(cfg, {course_semester(c) for _, c in rows}):
            self.app.log(f"New semester {sem} found, added to sync.")
        if cfg["semesters_seen"] != seen:
            self.app.save_cfg()
        self._build_semesters(rows)
        self.paint()

    def _build_semesters(self, rows):
        th = self.app.theme
        for w in self.sem_box.winfo_children():
            w.destroy()
        self.sem_vars.clear()
        self.sem_checks.clear()
        counts = {}
        for _, crs in rows:
            k = course_semester(crs)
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
                         key=lambda sc: (course_semester(sc[1]) or 99, sc[1].get("shortname", "")))
        for site, crs in courses:
            sem = course_semester(crs)
            excluded = str(crs["id"]) in self._excluded(site)
            skipped = excluded or not semester_allowed(cfg, sem)
            n_sync += not skipped
            code, name = crs.get("shortname", ""), html.unescape(crs.get("fullname", ""))
            if q and q not in code.lower() and q not in name.lower():
                continue
            rows.append({"id": f"{site}:{crs['id']}", "sync": not excluded,
                         "sem": f"Semester {sem}" if sem else "Other",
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
        shown = {k for k in self.sem_vars if isinstance(k, int)}
        self.app.cfg["semesters_seen"] = sorted(set(self.app.cfg.get("semesters_seen") or []) | shown)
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

    def apply_busy(self, on):
        self.btn_reload.set_enabled(not on)
