"""The desktop window: state, worker threads and actions. Pages live in gui/pages/."""

import json
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import messagebox

from ..autosync import check_due, note_offline, wait_time
from ..config import DEFAULT_CONFIG, load_config, save_config
from ..constants import APP_NAME, APP_VERSION, SITES, STATE_DIR
from ..db import load_terms, open_db, save_term
from ..credentials import delete_login, delete_password, keyring_ok, load_login, load_password
from ..index_page import write_index
from ..layout import target_rel
from ..lock import SyncBusy, sync_lock
from ..moodle import connect, has_login, reachable
from ..naming import course_semester, unique_path
from ..notifications import notify
from ..paths import resource_dir
from ..pending import list_waiting, set_decisions
from ..reorganize import _prune, apply_moves, finish_layout, needs_reorganize, plan_moves
from ..scheduler import schedule_daily, task_mark, task_outdated, unschedule_daily, valid_time
from ..semesters import course_key, current_semester, latest_semester, shift_semesters
from ..sync import Syncer
from ..updater import (RELEASES_PAGE, UpdateError, cleanup_old, download_update, folder_writable,
                       is_newer, latest_release, relaunch, swap_in)
from .dashboard import dashboard_data, newest_check
from .theme import ICONS, Theme, enable_dpi_awareness, resolve_mode
from .widgets import Dropdown, MenuButton, Tabs

LOG_PREFIXES = ("+ ", "~ ", "= ", "? ", "! ", "- ")
FROZEN = getattr(sys, "frozen", False)      # running as the .exe: only then it updates itself
DAY = 86400
WATCH = 30                                  # seconds between looks at what the daily check did


def _exe() -> Path:
    return Path(sys.executable)


class App:
    def __init__(self, autostart: bool = True, root=None):
        self.cfg = load_config()
        self.q = queue.Queue()
        self.stop = threading.Event()
        self.state = {"busy": False, "filter": None, "sem_view": None, "courses": [],
                      "tab": "home"}
        self.log_lines: list = []
        self.status_text = "Ready"
        self.progress = (0, 0)
        self.last_dash = None
        self.waiting: list = []          # rows from list_waiting plus "saved", the decision as
        self.waiting_loaded = False      # stored; the Queue page edits "decision" in place
        self._approved = None            # note for a sync to start when the running one ends
        self._busy_jobs = 0              # worker jobs running; busy while any is
        self.layout_pending = 0          # files waiting for the one-time folder move
        self.update_release = None       # newest release found this run (updater.Release)
        self.terms = {}                  # layout 3: course key -> (active, semester, source)
        self._tries = 0                  # looks at a site that doesn't answer, so far
        self._probing = False            # one of them is under way
        self._retry_job = self._watch_job = None
        self._watched = time.time()
        self._owns_root = root is None
        self.win = root if root is not None else tk.Tk()
        self.win.title(APP_NAME)
        self.families = set(tkfont.families(self.win))
        self.scale = self.win.winfo_fpixels("1i") / 96
        self.theme = Theme(resolve_mode(self.cfg.get("theme", "system")), self.scale, self.families)
        th = self.theme
        self.win.geometry(f"{th.px(1180)}x{th.px(820)}")
        self.win.minsize(th.px(1000), th.px(620))
        self._set_icon()
        self.frame = None
        self.pages = {}
        self.build()
        self._pump_job = self.win.after(80, self.pump)
        if autostart:
            self.start()

    # ================================================================ building
    def _set_icon(self):
        try:
            self._icon = tk.PhotoImage(master=self.win, file=str(resource_dir() / "app_icon.png"))
            self.win.iconphoto(True, self._icon)
        except Exception:
            pass

    def dark_title_bar(self, w=None):
        """Windows 10/11: make the title bar match the theme."""
        if os.name != "nt":
            return
        w = w or self.win
        try:
            import ctypes
            w.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(w.winfo_id())
            val = ctypes.c_int(1 if self.theme.mode == "dark" else 0)
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val),
                                                              ctypes.sizeof(val)) == 0:
                    break
        except Exception:
            pass

    def build(self):
        from .pages import CoursesPage, HomePage, QueuePage, SettingsPage
        th, c = self.theme, self.theme.c
        self.win.configure(bg=c["bg"])
        self.frame = tk.Frame(self.win, bg=c["bg"])
        self.frame.pack(fill="both", expand=True)
        side = th.px(28)

        # ---- header
        header = tk.Frame(self.frame, bg=c["bg"])
        header.pack(fill="x", padx=side, pady=(th.px(20), th.px(4)))
        mark = tk.Canvas(header, width=th.px(30), height=th.px(30), bg=c["bg"],
                         highlightthickness=0, bd=0)
        mark.pack(side="left", padx=(0, th.px(12)))
        s = th.px(30)
        mark.create_polygon(s / 2, 1, s - 1, s / 2, s / 2, s - 1, 1, s / 2, fill=c["accent"],
                            outline="")
        silver = "#F1F5F9"
        mark.create_rectangle(s * 0.44, s * 0.24, s * 0.56, s * 0.54, fill=silver, outline="")
        mark.create_polygon(s * 0.31, s * 0.50, s * 0.69, s * 0.50, s * 0.5, s * 0.70,
                            fill=silver, outline="")
        tk.Label(header, text=APP_NAME, font=th.font("title"), bg=c["bg"], fg=c["text"]).pack(
            side="left")
        self.acct_btn = MenuButton(header, th, "Accounts", self.account_items)
        self.acct_btn.pack(side="right")
        self.acct_label = tk.Label(header, text="", font=th.font("body"), bg=c["bg"],
                                   fg=c["muted"])
        self.acct_label.pack(side="right", padx=(0, th.px(12)))
        if th.has_icons:
            tk.Label(header, text=ICONS["user"], font=th.icon_font(11), bg=c["bg"],
                     fg=c["muted"]).pack(side="right", padx=(0, th.px(6)))

        # ---- tab row
        tabrow = tk.Frame(self.frame, bg=c["bg"])
        tabrow.pack(fill="x", padx=side - th.px(12), pady=(th.px(6), 0))
        self.tabs = Tabs(tabrow, th, self.select_tab)
        for key, text in (("home", "Home"), ("courses", "Courses"), ("queue", "Queue"),
                          ("settings", "Settings")):
            self.tabs.add(key, text)
        self.tabs.pack(side="left")
        self.sem_var = tk.StringVar(value=self._sem_label(self.state["sem_view"]))
        self.sem_drop = Dropdown(tabrow, th, self.sem_var, ["All semesters"],
                                 command=self.on_sem_view, width_chars=15)
        self.sem_drop.pack(side="right", padx=(0, th.px(12)))
        tk.Label(tabrow, text="Semester", font=th.font("body"), bg=c["bg"], fg=c["muted"]).pack(
            side="right", padx=(0, th.px(8)))
        tk.Frame(self.frame, bg=c["border"], height=th.px(1)).pack(fill="x", padx=side)

        # ---- pages
        self.content = tk.Frame(self.frame, bg=c["bg"])
        self.content.pack(fill="both", expand=True, padx=side, pady=(th.px(16), th.px(20)))
        self.pages = {"home": HomePage(self.content, self), "courses": CoursesPage(self.content, self),
                      "queue": QueuePage(self.content, self),
                      "settings": SettingsPage(self.content, self)}
        self.dark_title_bar()

    def rebuild(self):
        tab = self.state["tab"]
        self.frame.destroy()
        self.build()
        self.set_busy(self.state["busy"])
        self.select_tab(tab)
        self.refresh_accounts()
        home = self.pages["home"]
        for line in self.log_lines[-400:]:
            home.append_log(line)
        home.set_status(self.status_text)
        home.set_progress(*self.progress)
        if self.last_dash is not None:
            self.apply_dashboard(self.last_dash)
        self.pages["courses"].set_courses(self.state["courses"])
        if self.waiting_loaded:
            self.pages["queue"].apply(self.waiting)
        if self.layout_pending:
            home.show_layout_banner(self.layout_pending)
        self._show_update_if_due()

    def close(self):
        for job in (self._pump_job, self._watch_job, self._retry_job):
            try:
                if job is not None:
                    self.win.after_cancel(job)
            except (tk.TclError, ValueError):
                pass
        if self._owns_root:
            self.win.destroy()
        elif self.frame is not None:
            self.frame.destroy()

    def run(self):
        self.win.mainloop()

    def start(self):
        if not keyring_ok():
            self.log("Warning: no secure keychain available, logins can't be saved.")
        self.refresh_accounts()
        self.select_tab("home")
        self.refresh_dashboard()
        self.refresh_layout()
        self.refresh_terms()
        self.reload_waiting()
        if any(has_login(s) for s in SITES):
            self.in_thread(self.open_check)
        else:
            self.win.after(400, lambda: self.open_login("lms"))
        self.start_updates()
        self.start_schedule()
        self._watch()

    # ================================================================ checks by itself
    def open_check(self, just_logged_in=False):
        """Worker, when the window opens or after logging in: read the course list, and look
        for new files if a check is due. If the LMS doesn't answer Home says so, and _retry
        comes back here."""
        site = self._main_site()
        due = bool(site) and check_due(self.root_dir(), self.cfg, just_logged_in)
        if due:
            self.log("Checking for new files…")
        if due and not reachable(site):
            self.log(note_offline(self.root_dir(), site))
            self.q.put(("call", self.refresh_dashboard))
            return
        self.load_courses()
        if due:
            self._sync_work(quiet=True)

    @staticmethod
    def _main_site():
        """The site a check is about (see runs.py), or None when not logged in anywhere."""
        return next((s for s in SITES if has_login(s)), None)

    def _plan_retry(self):
        """While the LMS is away: look again now and then, waiting like the daily check."""
        if self.last_dash is None or not self.keeps_trying(self.last_dash):
            self._tries = 0
            self._cancel_retry()
        elif self._retry_job is None and not self._probing:
            self._retry_job = self.win.after(int(wait_time(self._tries) * 1000), self._retry)

    def _cancel_retry(self):
        if self._retry_job is not None:
            self.win.after_cancel(self._retry_job)
            self._retry_job = None

    def _retry(self):
        self._retry_job = None
        if self.state["busy"]:
            self._plan_retry()
            return
        self._probing = True

        def look():
            site = self._main_site()
            return bool(site) and reachable(site)
        self.bg(look, self._tried)

    def _tried(self, answers):
        self._probing = False
        self._tries += 1                    # until a check is good: in maintenance it answers too
        if answers is True and not self.state["busy"]:
            self.stop.clear()
            self.in_thread(self.open_check)
        else:
            self._plan_retry()

    def _watch(self):
        """Now and then: has the laptop just woken up? Has the daily check finished?"""
        now = time.time()
        if now - self._watched > 3 * WATCH:             # it slept: the LMS may be back soon
            self._tries = 0
            self._cancel_retry()
            self._plan_retry()
        self._watched = now
        if self.last_dash is not None and not self.state["busy"]:
            root = self.root_dir()
            self.bg(lambda: newest_check(root), self._notice)
        self._watch_job = self.win.after(int(WATCH * 1000), self._watch)

    def _notice(self, stamp):
        """Another program's check has finished: show what it did."""
        if isinstance(stamp, Exception) or self.state["busy"] or stamp == self.last_dash.get("stamp"):
            return
        self.refresh_dashboard()
        self.refresh_terms()
        self.reload_waiting()

    def start_schedule(self):
        """Exe only: make the daily task again if an older version made it, or for an exe that
        has been moved or renamed since."""
        if not (FROZEN and self.cfg.get("auto_sync") and task_outdated(self.cfg)):
            return
        hhmm = self.cfg.get("auto_time")

        def done(res):
            if isinstance(res, Exception):               # tried again next time
                self.log(f"Couldn't update the daily sync in Task Scheduler: {res}")
                return
            self.cfg["auto_task"] = task_mark()
            self.save_cfg()
            self.log("Updated the daily sync in Task Scheduler.")
        self.bg(lambda: schedule_daily(hhmm), done)

    # ================================================================ updates
    def start_updates(self):
        """Exe only: tidy up after an update, check GitHub at most once a day (quietly, in
        the background) and show the banner if a newer version is known."""
        if not FROZEN:
            return
        cleanup_old(_exe())
        now = int(time.time())
        if self.cfg.get("check_updates", True) and now - int(self.cfg.get("update_checked") or 0) >= DAY:
            self.cfg["update_checked"] = now
            self.save_cfg()
            self.bg(latest_release, self._apply_update_check)
        self._show_update_if_due()

    def _apply_update_check(self, rel):
        if rel is None or isinstance(rel, Exception):
            return
        self.update_release = rel
        self.cfg["update_latest"] = rel.version
        self.save_cfg()
        self._show_update_if_due()

    def _show_update_if_due(self):
        home = self.pages.get("home")
        if home is None:
            return
        latest = self.cfg.get("update_latest") or ""
        if (FROZEN and self.cfg.get("check_updates", True) and is_newer(latest, APP_VERSION)
                and time.time() >= int(self.cfg.get("update_snooze") or 0)):
            home.show_update_banner(latest)
        else:
            home.hide_update_banner()

    def update_later(self):
        self.cfg["update_snooze"] = int(time.time()) + DAY
        self.save_cfg()
        self._show_update_if_due()

    def update_now(self):
        if self.state["busy"]:
            self.log("Wait for the sync to finish, then update.")
            return
        exe = _exe()
        if not folder_writable(exe.parent):         # e.g. under Program Files: do it by hand
            webbrowser.open(RELEASES_PAGE)
            return
        self.stop.clear()

        def work():
            self.q.put(("call", lambda: self.pages["home"].set_status("Downloading update…")))
            rel = self.update_release or latest_release()
            if rel is None:
                self.log("Couldn't reach GitHub. Try again later.")
                return
            try:
                new = download_update(rel, exe, progress=lambda d, t: self.q.put(("prog", (d, t))))
            except UpdateError as e:
                self.q.put(("call", lambda e=e: self._update_failed(e)))
                return
            root = self.root_dir()
            try:                            # a running check still loads code from the old exe
                if (root / STATE_DIR).exists():
                    with sync_lock(root, self._say_waiting, self.stop):
                        pass
            except SyncBusy:
                new.unlink(missing_ok=True)
                self.log("Stopped. The app wasn't updated.")
                return
            self.q.put(("call", lambda: self._finish_update(exe, new)))
        self.in_thread(work)

    def _update_failed(self, error):
        self.log(f"Update failed: {error}")
        messagebox.showinfo(APP_NAME, str(error), parent=self.win)

    def _finish_update(self, exe, new):
        try:
            swap_in(exe, new)
        except UpdateError as e:
            self._update_failed(e)
            return
        relaunch(exe)
        self.close()

    # ================================================================ navigation
    def select_tab(self, key):
        for p in self.pages.values():
            p.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        self.state["tab"] = key
        self.tabs.select(key)
        page = self.pages[key]
        if hasattr(page, "on_show"):
            page.on_show()

    @staticmethod
    def _sem_label(v):
        return "All semesters" if v is None else ("Other courses" if v == "other" else f"Semester {v}")

    def on_sem_view(self):
        v = self.sem_var.get()
        self.state["sem_view"] = None if v == "All semesters" else (
            "other" if v == "Other courses" else int(v.split()[-1]))
        self.refresh_dashboard()

    def set_theme(self, pref: str):
        self.cfg["theme"] = pref
        save_config(self.cfg)
        self.theme = Theme(resolve_mode(pref), self.scale, self.families)
        self.rebuild()

    # ================================================================ helpers
    def root_dir(self) -> Path:
        return Path(self.cfg["root"]).expanduser()

    def open_path(self, p):
        p = Path(p)
        if not p.exists():
            messagebox.showinfo(APP_NAME, "Nothing there yet. Click Sync now first.", parent=self.win)
            return
        if os.name == "nt":
            os.startfile(str(p))  # noqa
        elif sys.platform == "darwin":
            subprocess.run(["open", str(p)])
        else:
            subprocess.run(["xdg-open", str(p)])

    def log(self, msg):
        self.q.put(("log", msg))

    def bg(self, query, apply):
        """Run a slow read off the UI thread, then apply the result on it."""
        def run():
            try:
                res = query()
            except Exception as ex:
                res = ex
            self.q.put(("call", lambda: apply(res)))
        threading.Thread(target=run, daemon=True).start()

    def in_thread(self, fn):
        def wrapper():
            self.q.put(("busy", True))
            try:
                fn()
            except Exception as ex:
                self.log(f"Error: {ex}")
                if os.environ.get("UITLMS_DEBUG"):
                    self.log(traceback.format_exc())
            finally:
                self.q.put(("busy", False))
        threading.Thread(target=wrapper, daemon=True).start()

    def set_busy(self, on: bool):
        self.state["busy"] = on
        if not on:
            self.progress = (0, 0)
        for p in self.pages.values():
            if hasattr(p, "apply_busy"):
                p.apply_busy(on)

    def pump(self):
        n = 0
        try:
            while n < 400:                 # stay responsive even when the log is busy
                kind, val = self.q.get_nowait()
                n += 1
                if kind == "log":
                    self._on_log(val)
                elif kind == "prog":
                    self.progress = val
                    self.pages["home"].set_progress(*val)
                elif kind == "busy":
                    self._busy_jobs = max(0, self._busy_jobs + (1 if val else -1))
                    self.set_busy(self._busy_jobs > 0)
                    if self._approved and not self._busy_jobs:
                        note, self._approved = self._approved, None
                        self.sync_now(note)
                elif kind == "courses":
                    self.state["courses"] = val
                    self.pages["courses"].set_courses(val)
                elif kind == "call":
                    val()
        except queue.Empty:
            pass
        self._pump_job = self.win.after(80, self.pump)

    def _on_log(self, msg):
        self.log_lines.append(msg)
        if len(self.log_lines) > 3000:
            del self.log_lines[:1000]
        home = self.pages["home"]
        home.append_log(msg)
        line = msg.strip()
        if line:
            self.status_text = line[2:].strip() if line[:2] in LOG_PREFIXES else line
            home.set_status(self.status_text)

    # ================================================================ data
    def refresh_dashboard(self):
        root, sem = self.root_dir(), self.state["sem_view"]
        self.bg(lambda: dashboard_data(root, sem), self.apply_dashboard)

    def apply_dashboard(self, d):
        if isinstance(d, Exception):
            self.pages["home"].set_status(f"Couldn't read the download folder: {d}")
            return
        self.last_dash = d
        sems = sorted(x for x in d["semesters"] if x != "other")
        self.sem_drop.set_values(["All semesters"] + [f"Semester {x}" for x in sems]
                                 + (["Other courses"] if "other" in d["semesters"] else []))
        n = d["waiting"]
        self.tabs.set_text("queue", f"Queue ({n})" if n else "Queue")
        self.pages["home"].apply(d)
        self._plan_retry()

    def keeps_trying(self, d) -> bool:
        """Does the window look for the LMS again by itself? Not before the first good check,
        and not for a student who turned checking on opening off."""
        p = d.get("problem")
        return bool(p and p["kind"] == "offline" and d["last"] and self.cfg.get("sync_on_open", True))

    def fix_problem(self):
        """The link on Home's yellow bar."""
        p = (self.last_dash or {}).get("problem")
        if p and p["kind"] == "login":
            self.open_login(p["site"])
        else:
            self.sync_now()

    def layout(self) -> int:
        return int(self.cfg.get("layout") or 1)

    def refresh_terms(self):
        """Reload each course's semester (layout 3) for the Courses and Settings tabs."""
        root = self.root_dir()

        def query():
            if not (root / STATE_DIR / "state.db").exists():
                return {}
            db = open_db(root)
            try:
                return load_terms(db)
            finally:
                db.close()
        self.bg(query, self._apply_terms)

    def _apply_terms(self, terms):
        if isinstance(terms, Exception):
            return
        self.terms = terms
        self.pages["courses"].set_courses(self.state["courses"])

    def semester_of(self, site, crs):
        """A course's semester for the Courses tab: worked out from upload dates in layout 3
        (None until the first sync has seen it), else the code's first digit."""
        if self.layout() >= 3:
            got = self.terms.get(course_key(site, crs.get("shortname"), crs.get("fullname")))
            return got[1] if got else None
        return course_semester(crs)

    def reload_waiting(self):
        root = self.root_dir()
        self.bg(lambda: list_waiting(root), self._apply_waiting)

    def _apply_waiting(self, rows):
        """Show the queue as stored, with the student's unsaved choices on top."""
        if isinstance(rows, Exception):
            return
        unsaved = {(r["site"], r["key"]): r["decision"] for r in self.waiting
                   if r["decision"] != r["saved"]}
        rows = [dict(r, saved=r["decision"],
                     decision=unsaved.get((r["site"], r["key"]), r["decision"])) for r in rows]
        if self.waiting_loaded and rows == self.waiting:
            return
        self.waiting, self.waiting_loaded = rows, True
        self.pages["queue"].apply(rows)

    def save_decisions(self, choices):
        """choices: [(site, key, 'yes'|'no'|None)] from the Queue page."""
        if not choices:
            return
        root = self.root_dir()

        def done(n_yes):
            self.reload_waiting()
            if isinstance(n_yes, int) and n_yes:
                self.select_tab("home")
                self.sync_now(note=f"Downloading {n_yes} approved file(s)…")
            else:
                self.refresh_dashboard()
        self.bg(lambda: set_decisions(root, choices), done)

    def save_cfg(self):
        save_config(self.cfg)

    def save_settings(self):
        page = self.pages.get("settings")
        if page is not None and hasattr(page, "commit"):
            page.commit()
        self.cfg["root"] = (self.cfg.get("root") or "").strip() or DEFAULT_CONFIG["root"]
        save_config(self.cfg)

    # ================================================================ accounts
    def _logins(self):
        out = []
        for s in SITES:
            lg = load_login(s)
            remembered = load_password(s) is not None
            if lg or remembered:
                out.append((s, (lg or {}).get("username") or "saved login", remembered))
        return out

    def account_text(self) -> str:
        names = self._logins()
        if not names:
            return "Not logged in"
        _, who, _ = names[0]
        site = SITES[names[0][0]]["label"]
        return f"{who}  ·  {site}" + (f" (+{len(names) - 1})" if len(names) > 1 else "")

    def account_items(self) -> list:
        logged = {s: who for s, who, _ in self._logins()}
        items = []
        for s in SITES:
            if s in logged:
                items.append((f"{SITES[s]['label']}: log out ({logged[s]})",
                              lambda s=s: self.logout(s)))
            else:
                items.append((f"{SITES[s]['label']}: log in…", lambda s=s: self.open_login(s)))
        items.append(None)
        items.append(("Settings", lambda: self.select_tab("settings")))
        return items

    def refresh_accounts(self):
        self.acct_label.configure(text=self.account_text())
        page = self.pages.get("settings")
        if page is not None and hasattr(page, "refresh_accounts"):
            page.refresh_accounts()

    def login_status(self, site):
        """(text, logged_in) for the Settings account rows."""
        lg = load_login(site)
        remembered = load_password(site) is not None
        if lg or remembered:
            who = (lg or {}).get("username") or "saved login"
            return f"Logged in as {who}" + ("  ·  password remembered" if remembered else ""), True
        return "Not logged in", False

    def logout(self, site):
        if not messagebox.askyesno(APP_NAME, f"Log out of {SITES[site]['label']}?\n\n"
                                   "This deletes the saved token and remembered password.",
                                   parent=self.win):
            return
        delete_login(site)
        delete_password(site)
        self.log(f"Logged out of {SITES[site]['label']}.")
        self.refresh_accounts()
        self.in_thread(self.load_courses)

    def open_login(self, site="lms"):
        from .login import LoginDialog
        LoginDialog(self, site)

    def on_logged_in(self, site, info):
        self.log(f"Logged in to {SITES[site]['label']} as "
                 f"{info.get('fullname') or info.get('username')}.")
        self.refresh_accounts()
        if not self.state["busy"]:
            self.stop.clear()
        self.in_thread(lambda: self.open_check(just_logged_in=True))

    # ================================================================ actions
    def load_courses(self):
        rows = []
        for s in SITES:
            if not has_login(s):
                continue
            try:
                conn = connect(s, self.log)
                if not conn:
                    continue
                m, info = conn
                cs = m.call("core_enrol_get_users_courses", userid=info["userid"])
                rows += [(s, c) for c in cs]
                self.log(f"{SITES[s]['label']}: {len(cs)} course(s).")
            except Exception as e:
                self.log(f"{SITES[s]['label']}: {e}")
        self.q.put(("courses", rows))
        self.q.put(("call", self.refresh_accounts))

    def _say_waiting(self):
        self.log("Waiting for the background check to finish…")

    def sync_now(self, note=None):
        if self.state["busy"]:
            self._approved = note or self._approved
            return
        if not any(has_login(s) for s in SITES):
            self.open_login("lms")
            return
        self.save_settings()
        self.stop.clear()
        if note:
            self.log(note)
        self.in_thread(self._sync_work)

    def _sync_work(self, quiet=False):
        """Worker: one check for new files. If the folder is taken, one the student asked for
        waits its turn; a quiet one, started by the window itself, steps aside. A quiet one
        never takes the student to another tab."""
        sy = Syncer(self.cfg, log=self.log, progress=lambda d, t: self.q.put(("prog", (d, t))),
                    stop_flag=self.stop)

        def after():
            self.refresh_dashboard()
            self.refresh_accounts()
            self.refresh_terms()
            self.reload_waiting()
            if sy.new_pending and not quiet:
                self.select_tab("queue")
        try:
            sy.run(on_wait=None if quiet else self._say_waiting)
            left = needs_reorganize(self.root_dir(), {"layout": 1}) if sy.layout >= 3 else 0
            if left:                        # old-layout files: ask again, never move silently
                self.q.put(("call", lambda: self._apply_layout(left)))
        except SyncBusy:
            self.log("Another sync is running already." if quiet else "Stopped.")
        finally:
            self.q.put(("call", after))

    # ================================================================ folder layout
    def refresh_layout(self):
        """Offer the one-time move into UIT_lms / Archive > Semester > course folders."""
        if self.layout() >= 3:
            return
        root, cfg = self.root_dir(), dict(self.cfg)
        self.bg(lambda: needs_reorganize(root, cfg), self._apply_layout)

    def _apply_layout(self, n):
        if isinstance(n, Exception):
            return
        if not n:                       # nothing downloaded yet: start in the new layout
            if self.layout() < 3:
                finish_layout(self.cfg)
                self.save_cfg()
            return
        self.layout_pending = n
        self.pages["home"].show_layout_banner(n)

    def _move_files(self, root):
        """Worker thread: sort and move files still in the old layout. None if stopped
        before anything moved."""
        db = open_db(root)
        try:
            with sync_lock(root, self._say_waiting, self.stop):
                self.q.put(("call", lambda: self.pages["home"].set_status("Sorting your files…")))
                prog = lambda d, t: self.q.put(("prog", (d, t)))       # noqa: E731
                moves = plan_moves(root, db, self.cfg, progress=prog, stop=self.stop, only_old=True)
                if self.stop.is_set():
                    return None
                self.log(f"Moving {len(moves)} file(s) into the new folders…")
                counts = apply_moves(root, db, moves, self.log, progress=prog, stop=self.stop)
                write_index(root, db)
                return counts
        except SyncBusy:
            return None
        finally:
            db.close()

    def reorganize(self):
        if self.state["busy"]:
            messagebox.showinfo(APP_NAME, "Wait for the sync to finish, then reorganize.",
                                parent=self.win)
            return
        self.pages["home"].hide_layout_banner()
        self.layout_pending = 0
        self.stop.clear()
        root = self.root_dir()

        def work():
            counts = self._move_files(root)

            def after():
                if counts is None or self.stop.is_set():
                    self.log("Stopped. Files not moved yet stay where they were.")
                    self.refresh_layout()
                    return
                finish_layout(self.cfg)
                self.save_cfg()
                self._log_moved(counts)
                self.refresh_dashboard()
                self.refresh_terms()
                self.reload_waiting()
            self.q.put(("call", after))
        self.in_thread(work)

    def _log_moved(self, counts):
        msg = f"Done: {counts['moved']} file(s) moved into the new folders."
        if counts["skipped"]:
            msg += (f" {counts['skipped']} were open in another program and will be "
                    "moved after the next sync.")
        self.log(msg)

    def _relayout(self, change, note):
        """Worker: change(db) updates semesters, then every file whose folder changed moves.
        Stored sort decisions are reused, so files aren't read again."""
        root = self.root_dir()
        self.stop.clear()

        def work():
            db = open_db(root)
            try:
                with sync_lock(root, self._say_waiting, self.stop):
                    change(db)
                    db.commit()
                    if self.layout() >= 3:
                        self.log(note)
                        moves = plan_moves(root, db, self.cfg, only_old=False, stop=self.stop)
                        counts = apply_moves(root, db, moves, self.log,
                                             progress=lambda d, t: self.q.put(("prog", (d, t))),
                                             stop=self.stop)
                        write_index(root, db)
                        self._log_moved(counts)
            except SyncBusy:
                self.log("Stopped. Nothing was changed.")
            finally:
                db.close()

            def after():
                self.refresh_terms()
                self.refresh_dashboard()
            self.q.put(("call", after))
        self.in_thread(work)

    def set_semester(self, site, crs, semester: int):
        """The student's own semester for a course: it always wins, and its files move."""
        if self.state["busy"]:
            self.log("Wait until the sync finishes, then try again.")
            return
        ck = course_key(site, crs.get("shortname"), crs.get("fullname"))
        old = self.terms.get(ck)
        active = old[0] if old else int(crs.get("startdate") or 0) or None

        def change(db):
            save_term(db, ck, active, int(semester), "you")
        self._relayout(change, f"Moving {ck.split(':', 1)[1]} to Semester {semester}…")

    def set_current_semester(self, n):
        """Settings: the semester the student is in now. Changing it shifts every course
        numbered from upload dates by the same amount; courses set by hand stay."""
        if self.state["busy"]:
            self.log("Wait until the sync finishes, then try again.")
            return
        if not n:
            self.cfg["current_semester"] = None
            self.save_cfg()
            return

        def change(db):                     # reads the old number only now: a double click shifts once
            terms = load_terms(db)
            old = current_semester(self.cfg) or latest_semester(terms)
            for ck, sem in shift_semesters(terms, int(n) - old if old else 0).items():
                save_term(db, ck, terms[ck][0], sem, "time")
            db.commit()
            self.cfg["current_semester"] = int(n)
            self.save_cfg()
        self._relayout(change, f"Current semester is now {n}: renumbering semesters…")

    def set_type(self, site, key, category):
        """Move one file to another type folder and remember the student's choice."""
        if self.state["busy"]:
            self.log("Wait until the sync finishes, then try again.")
            return
        root = self.root_dir()

        def work():
            with sync_lock(root, self._say_waiting):
                return move()

        def move():
            db = open_db(root)
            try:
                r = db.execute("SELECT course, week, rel_path, sha256 FROM files "
                               "WHERE site=? AND key=?", (site, key)).fetchone()
                if not r or not r["rel_path"] or not (root / r["rel_path"]).exists():
                    return None
                got = db.execute("SELECT sub FROM sorting WHERE site=? AND key=?",
                                 (site, key)).fetchone()
                sub = json.loads(got["sub"]) if got and got["sub"] else []
                old = root / r["rel_path"]
                want = root / target_rel(r["course"], category, r["week"] or "", sub, old.name,
                                         len(str(root)), layout=self.layout())
                rel = r["rel_path"]
                if want != old:
                    want = unique_path(want)
                    want.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.replace(old, want)
                    except OSError:
                        _prune(root, want.parent)
                        raise
                    rel = want.relative_to(root).as_posix()
                try:
                    db.execute("UPDATE files SET rel_path=?, category=? WHERE site=? AND key=?",
                               (rel, category, site, key))
                    db.execute("UPDATE files SET dup_of=? WHERE dup_of=?", (rel, r["rel_path"]))
                    db.execute("UPDATE OR REPLACE local_hashes SET rel_path=? WHERE rel_path=?",
                               (rel, r["rel_path"]))
                    db.execute("INSERT OR REPLACE INTO sorting VALUES(?,?,?,?,?,?,?)",
                               (site, key, category, "you", 1, r["sha256"],
                                json.dumps(sub, ensure_ascii=False)))
                    db.commit()
                except Exception:            # keep disk and database in step
                    db.rollback()
                    if rel != r["rel_path"]:
                        os.replace(root / rel, old)
                        _prune(root, (root / rel).parent)
                    raise
                write_index(root, db)
                if rel != r["rel_path"]:
                    _prune(root, old.parent)
                return rel
            finally:
                db.close()

        def done(rel):
            if isinstance(rel, Exception):
                messagebox.showerror(APP_NAME, f"Couldn't move the file: {rel}", parent=self.win)
                return
            if rel:
                self.log(f"Moved to {category}: {rel}")
            self.refresh_dashboard()
        self.bg(work, done)

    def stop_sync(self):
        self.stop.set()
        self._approved = None

    def apply_schedule(self, enabled: bool, hhmm: str):
        hhmm = hhmm.strip()
        try:
            msg = schedule_daily(hhmm) if enabled else unschedule_daily()    # says if the time is bad
            self.cfg.update(auto_sync=enabled, auto_task=task_mark() if enabled else {})
            if valid_time(hhmm):
                self.cfg["auto_time"] = hhmm
            self.save_settings()
            self.log(msg)
            messagebox.showinfo(APP_NAME, msg, parent=self.win)
            self.refresh_dashboard()
        except Exception as ex:
            messagebox.showerror(APP_NAME, str(ex), parent=self.win)

    def test_notification(self):
        self.save_settings()
        try:
            if notify("UIT LMS Downloader", "Notifications are working.",
                      "You'll see one like this when new tutorials are uploaded."):
                messagebox.showinfo(APP_NAME, "Test notification sent.\n\nIf nothing appeared, check "
                                    "Windows Settings › System › Notifications (and Do not disturb).",
                                    parent=self.win)
            else:
                messagebox.showinfo(APP_NAME, "Notifications are only available on Windows.",
                                    parent=self.win)
        except Exception as ex:
            messagebox.showerror(APP_NAME, f"Couldn't show a notification:\n{ex}", parent=self.win)


def run_gui():
    enable_dpi_awareness()
    App().run()
