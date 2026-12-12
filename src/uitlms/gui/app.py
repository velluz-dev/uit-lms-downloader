"""The desktop window (Tkinter)."""

import html
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from ..config import DEFAULT_CONFIG, load_config, save_config, site_url
from ..constants import (
    APP_NAME,
    APP_VERSION,
    PUBLISHER,
    PUBLISHER_ROLE,
    SITES,
    UIT_SILVER,
    UIT_TEAL,
    UIT_TEAL_LIGHT,
)
from ..credentials import (
    delete_login,
    delete_password,
    keyring_ok,
    load_login,
    load_password,
    password_store_supported,
    save_login,
    save_password,
)
from ..gui.dashboard import (
    _system_theme,
    _upload_time,
    dashboard_data,
    friendly_date,
    friendly_when,
)
from ..moodle import Moodle, connect, fetch_token, has_login
from ..naming import course_semester, fmt_size, semester_allowed
from ..notifications import _plural, _short_course, notify
from ..paths import resource_dir
from ..pending import list_waiting, set_decisions
from ..scheduler import schedule_daily, unschedule_daily
from ..sync import Syncer


def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    import tkinter.font as tkfont
    import webbrowser

    cfg = load_config()
    q = queue.Queue()
    stop = threading.Event()
    state = {"busy": False, "filter": None, "waiting_rows": {}, "sem_view": None, "courses": [],
             "tab": "home", "dash_dirty": True, "wait_dirty": True, "mode": "light"}

    win = tk.Tk()
    win.title(APP_NAME)
    win.geometry("1180x820")
    win.minsize(1000, 700)

    # ------------------------------------------------------------ theme
    def resolve_mode():
        m = cfg.get("theme", "system")
        return _system_theme() if m == "system" else m

    def apply_theme():
        """UIT-teal copy of the Sun Valley (Windows 11) theme, bundled in uit_theme/."""
        state["mode"] = resolve_mode()
        try:
            if not getattr(win, "_uit_theme", False):
                win.tk.call("source", str(resource_dir() / "uit_theme" / "sv.tcl"))
                win._uit_theme = True
            ttk.Style().theme_use(f"sun-valley-{state['mode']}")
            return True
        except Exception:
            try:
                ttk.Style().theme_use("vista" if os.name == "nt" else "clam")
            except tk.TclError:
                pass
            return False

    def dark_title_bar(w):
        """Windows 10/11: make the title bar match dark mode."""
        if os.name != "nt":
            return
        try:
            import ctypes
            w.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(w.winfo_id())
            val = ctypes.c_int(1 if state["mode"] == "dark" else 0)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old)
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val),
                                                              ctypes.sizeof(val)) == 0:
                    break
        except Exception:
            pass

    has_sv = apply_theme()
    fams = set(tkfont.families())
    family = "Segoe UI" if "Segoe UI" in fams else tkfont.nametofont("TkDefaultFont").actual("family")
    semibold = "Segoe UI Semibold" if "Segoe UI Semibold" in fams else family
    ICON_FONT = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), None)
    ICONS = {"open": "", "folder": "", "calendar": "", "doc": "",
             "warn": ""} if ICON_FONT else \
            {"open": "↗", "folder": "▤", "calendar": "▦", "doc": "▢", "warn": "!"}
    CAT_DARK = {"Lectures": "#4c9aff", "Tutorials": "#3fb950", "Assignments": "#f0883e",
                "Tests": "#bc8cff", "Reference Books": "#d4a72c", "Others": "#9a9a9a"}
    CAT_LIGHT = {"Lectures": "#0b5cad", "Tutorials": "#1a7f37", "Assignments": "#bc4c00",
                 "Tests": "#8250df", "Reference Books": "#8a6100", "Others": "#6e6e6e"}

    def cat_colors():
        return CAT_DARK if state["mode"] == "dark" else CAT_LIGHT

    stl = ttk.Style()

    def palette():
        dark = state["mode"] == "dark"
        return {"bg": "#1c1c1c" if dark else "#fafafa",
                "fg": "#fafafa" if dark else "#1c1c1c",
                "muted": "#9d9d9d" if dark else "#6e6e6e",
                "accent": UIT_TEAL_LIGHT if dark else UIT_TEAL,
                "warn": "#f0a04b" if dark else "#c05621",
                "red": "#ff7b72" if dark else "#cf222e"}

    def define_styles():
        P = palette()
        stl.configure("Title.TLabel", font=(semibold, 20))
        stl.configure("H2.TLabel", font=(semibold, 12))
        stl.configure("Muted.TLabel", foreground=P["muted"])
        stl.configure("Small.TLabel", foreground=P["muted"], font=(family, 9))
        stl.configure("Num.TLabel", font=(semibold, 26))
        stl.configure("Tab.TLabel", font=(family, 11), foreground=P["muted"])
        stl.configure("TabSel.TLabel", font=(semibold, 11), foreground=P["fg"])
        stl.configure("Link.TLabel", foreground=P["accent"])
        stl.configure("Warn.TLabel", foreground=P["warn"], font=(semibold, 10))
        stl.configure("Err.TLabel", foreground=P["red"])
        stl.configure("Empty.TLabel", font=(semibold, 12))
        stl.configure("Icon.TLabel", font=(ICON_FONT or family, 12))
        stl.configure("BigIcon.TLabel", font=(ICON_FONT or family, 30), foreground=P["muted"])
        stl.configure("Treeview", rowheight=31)

    define_styles()
    # Sun Valley ignores foreground colours set on derived label styles, so labels
    # are coloured individually from their style name (and again on theme change).
    ROLE = {"Muted.TLabel": "muted", "Small.TLabel": "muted", "Tab.TLabel": "muted",
            "TabSel.TLabel": "fg", "Link.TLabel": "accent", "Warn.TLabel": "warn",
            "Err.TLabel": "red", "BigIcon.TLabel": "muted"}

    def recolor(w=None):
        P = palette()
        for ch in (w or win).winfo_children():
            if isinstance(ch, ttk.Label):
                role = ROLE.get(str(ch.cget("style")))
                if role:
                    ch.configure(foreground=P[role])
            recolor(ch)

    ACCENT = "Accent.TButton" if has_sv else "TButton"
    CARD = "Card.TFrame" if has_sv else "TFrame"

    def root_dir() -> Path:
        return Path(cfg["root"]).expanduser()

    def open_path(p):
        p = Path(p)
        if not p.exists():
            messagebox.showinfo(APP_NAME, "Nothing there yet. Click Sync now first.")
            return
        if os.name == "nt":
            os.startfile(str(p))  # noqa
        elif sys.platform == "darwin":
            subprocess.run(["open", str(p)])
        else:
            subprocess.run(["xdg-open", str(p)])

    def link(parent, text, cmd, icon=None, style="TLabel"):
        f = ttk.Frame(parent, cursor="hand2")
        parts = []
        if icon:
            parts.append(ttk.Label(f, text=ICONS[icon], style="Icon.TLabel", cursor="hand2"))
        parts.append(ttk.Label(f, text=text, style=style, cursor="hand2"))
        for i, w in enumerate(parts):
            w.pack(side="left", padx=(0, 7) if i == 0 and icon else 0)
        for w in [f] + parts:
            w.bind("<Button-1>", lambda e: cmd())
        return f

    # ------------------------------------------------------------ header
    header = ttk.Frame(win, padding=(32, 22, 32, 6))
    header.pack(fill="x")
    mark = tk.Canvas(header, width=30, height=30, highlightthickness=0, bd=0)
    mark.pack(side="left", padx=(0, 12))
    mark.create_polygon(15, 1, 29, 15, 15, 29, 1, 15, fill=UIT_TEAL, outline="")
    mark.create_rectangle(13, 7, 17, 16, fill=UIT_SILVER, outline="")
    mark.create_polygon(9, 15, 21, 15, 15, 21, fill=UIT_SILVER, outline="")
    ttk.Label(header, text=APP_NAME, style="Title.TLabel").pack(side="left")
    acct_menu = tk.Menu(win, tearoff=False)
    btn_acct = ttk.Menubutton(header, text="Accounts", menu=acct_menu)
    btn_acct.pack(side="right", ipadx=6, ipady=3)
    acct_var = tk.StringVar()
    ttk.Label(header, textvariable=acct_var).pack(side="right", padx=16)

    # ------------------------------------------------------------ tab bar
    tabrow = ttk.Frame(win, padding=(32, 4, 32, 0))
    tabrow.pack(fill="x")
    tabbar = ttk.Frame(tabrow)
    tabbar.pack(side="left")
    sem_view_var = tk.StringVar(value="All semesters")
    sem_view = ttk.Combobox(tabrow, textvariable=sem_view_var, state="readonly", width=16,
                            values=["All semesters"])
    sem_view.pack(side="right")
    ttk.Label(tabrow, text="Semester", style="Muted.TLabel").pack(side="right", padx=8)

    content = ttk.Frame(win, padding=(32, 14, 32, 18))
    content.pack(fill="both", expand=True)
    pages, tabs = {}, {}

    def add_tab(key, text):
        pages[key] = ttk.Frame(content)
        col = ttk.Frame(tabbar)
        col.pack(side="left", padx=(0, 4))
        lbl = ttk.Label(col, text=text, style="Tab.TLabel", padding=(14, 6, 14, 8), cursor="hand2")
        lbl.pack()
        bar = tk.Frame(col, height=3, bd=0, highlightthickness=0)
        bar.pack(fill="x", padx=10)
        lbl.bind("<Button-1>", lambda e: select_tab(key))
        tabs[key] = (lbl, bar)
        return pages[key]

    def paint_tabs():
        P = palette()
        for k, (lbl, bar) in tabs.items():
            sel = k == state["tab"]
            lbl.configure(style="TabSel.TLabel" if sel else "Tab.TLabel",
                          foreground=P["fg"] if sel else P["muted"])
            bar.configure(bg=P["accent"] if sel else P["bg"])

    def select_tab(key):
        for f in pages.values():
            f.pack_forget()
        pages[key].pack(fill="both", expand=True)
        state["tab"] = key
        paint_tabs()
        if key == "home" and state["dash_dirty"]:
            refresh_dashboard()
        elif key == "queue" and state["wait_dirty"]:
            reload_waiting()

    home = add_tab("home", "Home")
    tab_courses = add_tab("courses", "Courses")
    tab_queue = add_tab("queue", "Queue")
    tab_set = add_tab("settings", "Settings")

    # ================================================================ HOME
    sync_card = ttk.Frame(home, style=CARD, padding=(26, 22, 26, 22))
    sync_card.pack(fill="x")
    sync_card.columnconfigure(2, weight=1)
    btn_sync = ttk.Button(sync_card, text="Sync now", style=ACCENT, width=12)
    btn_sync.grid(row=0, column=0, sticky="w", ipady=9)
    btn_stop = ttk.Button(sync_card, text="Stop", width=8)
    btn_stop.grid(row=0, column=1, padx=(10, 0), sticky="w", ipady=9)
    btn_stop.state(["disabled"])
    sinfo = ttk.Frame(sync_card)
    sinfo.grid(row=0, column=2, sticky="we", padx=(22, 10))
    status_var = tk.StringVar(value="Ready")
    last_var = tk.StringVar()
    status_lbl = ttk.Label(sinfo, textvariable=status_var)
    status_lbl.pack(anchor="w")
    ttk.Label(sinfo, textvariable=last_var, style="Muted.TLabel").pack(anchor="w", pady=(3, 0))
    link(sync_card, "Open in browser", lambda: open_path(root_dir() / "index.html"),
         icon="open").grid(row=0, column=3, padx=(10, 22))
    link(sync_card, "Open folder", lambda: open_path(root_dir()), icon="folder").grid(row=0, column=4)
    prog = ttk.Progressbar(sync_card, mode="determinate")
    prog.grid(row=1, column=0, columnspan=3, sticky="we", pady=(18, 0))

    def _shorten_status(_e=None):
        status_lbl.configure(wraplength=max(200, sinfo.winfo_width() - 10))
    sinfo.bind("<Configure>", _shorten_status)

    banner = ttk.Frame(home, style=CARD, padding=(20, 12))
    banner_var = tk.StringVar()
    ttk.Label(banner, text=ICONS["warn"], style="Icon.TLabel", foreground="#f0a04b").pack(side="left", padx=(0, 10))
    ttk.Label(banner, textvariable=banner_var, style="Warn.TLabel").pack(side="left")
    link(banner, "Review in Queue", lambda: select_tab("queue"), style="Link.TLabel").pack(side="right")

    cards = ttk.Frame(home)
    cards.pack(fill="x", pady=(14, 14))
    card_vars, num_labels = {}, {}

    def set_filter(cat):
        state["filter"] = None if state["filter"] == cat else cat
        refresh_dashboard()

    for i, cat in enumerate(["Lectures", "Tutorials", "Assignments", "Tests"]):
        f = ttk.Frame(cards, style=CARD, padding=(26, 20, 26, 18))
        f.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 14, 0))
        cards.columnconfigure(i, weight=1)
        v = tk.StringVar(value="0")
        n = ttk.Label(f, textvariable=v, style="Num.TLabel")
        num_labels[cat] = n
        n.pack(anchor="w")
        t = ttk.Label(f, text=cat)
        t.pack(anchor="w", pady=(2, 6))
        sub = ttk.Label(f, text="Last 7 days", style="Small.TLabel")
        sub.pack(anchor="w")
        for w in (f, n, t, sub):
            w.bind("<Button-1>", lambda e, c=cat: set_filter(c))
            w.configure(cursor="hand2")
        card_vars[cat] = v

    foot = ttk.Frame(home)
    foot.pack(side="bottom", fill="x", pady=(10, 0))
    log_link_var = tk.StringVar(value="Show activity log")
    ttk.Label(foot, text="Double-click a file to open it  •  Double-click a deadline to open it on the LMS",
              style="Muted.TLabel").pack(side="right")
    loglink = ttk.Label(foot, textvariable=log_link_var, style="Link.TLabel", cursor="hand2")
    loglink.pack(side="left")
    logcard = ttk.Frame(home, style=CARD, padding=10)
    logbox = tk.Text(logcard, height=7, wrap="word", relief="flat", borderwidth=0,
                     font=("Consolas", 9) if os.name == "nt" else None)
    lsb = ttk.Scrollbar(logcard, orient="vertical", command=logbox.yview)
    logbox.configure(yscrollcommand=lsb.set)
    logbox.pack(side="left", fill="both", expand=True)
    lsb.pack(side="left", fill="y")

    def toggle_log(_e=None):
        if logcard.winfo_ismapped():
            logcard.pack_forget()
            log_link_var.set("Show activity log")
        else:
            logcard.pack(side="bottom", fill="x", pady=(10, 0), after=foot)
            log_link_var.set("Hide activity log")
    loglink.bind("<Button-1>", toggle_log)

    lower = ttk.Frame(home)
    lower.pack(fill="both", expand=True)
    lower.columnconfigure(0, weight=1, uniform="half")
    lower.columnconfigure(1, weight=1, uniform="half")
    lower.rowconfigure(0, weight=1)

    rcard = ttk.Frame(lower, style=CARD, padding=(22, 18, 22, 16))
    rcard.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
    dcard = ttk.Frame(lower, style=CARD, padding=(22, 18, 22, 16))
    dcard.grid(row=0, column=1, sticky="nsew", padx=(7, 0))

    recent_title = tk.StringVar(value="Recent uploads")
    rhead = ttk.Frame(rcard)
    rhead.pack(fill="x", pady=(0, 8))
    ttk.Label(rhead, textvariable=recent_title, style="H2.TLabel").pack(side="left")
    clear_filter = link(rhead, "Show all types", lambda: set_filter(state["filter"]), style="Link.TLabel")
    link(rcard, "View all uploads", lambda: open_path(root_dir() / "index.html"),
         style="Link.TLabel").pack(side="bottom", anchor="w", pady=(10, 0))
    rbox = ttk.Frame(rcard)
    rbox.pack(fill="both", expand=True)
    rt = ttk.Treeview(rbox, columns=("type", "course", "file", "up"), show="headings", selectmode="browse")
    for c, w, t in (("type", 105, "Type"), ("course", 85, "Course"), ("file", 200, "File"),
                    ("up", 100, "Uploaded")):
        rt.heading(c, text=t, anchor="w")
        rt.column(c, width=w, anchor="w", stretch=(c == "file"))
    rsb = ttk.Scrollbar(rbox, orient="vertical", command=rt.yview)
    rt.configure(yscrollcommand=rsb.set)
    rt.pack(side="left", fill="both", expand=True)
    rsb.pack(side="left", fill="y")

    ttk.Label(dcard, text="Upcoming deadlines", style="H2.TLabel").pack(anchor="w", pady=(0, 8))
    dbox = ttk.Frame(dcard)
    dbox.pack(fill="both", expand=True)
    dt = ttk.Treeview(dbox, columns=("when", "what"), show="headings", selectmode="browse")
    dt.heading("when", text="When", anchor="w")
    dt.heading("what", text="What", anchor="w")
    dt.column("when", width=150, anchor="w", stretch=False)
    dt.column("what", width=220, anchor="w")
    dsb = ttk.Scrollbar(dbox, orient="vertical", command=dt.yview)
    dt.configure(yscrollcommand=dsb.set)
    dt.pack(side="left", fill="both", expand=True)
    dsb.pack(side="left", fill="y")

    def empty_state(parent, icon, title, subtitle):
        f = ttk.Frame(parent)
        ttk.Label(f, text=ICONS[icon], style="BigIcon.TLabel").pack(pady=(0, 10))
        ttk.Label(f, text=title, style="Empty.TLabel").pack()
        ttk.Label(f, text=subtitle, style="Muted.TLabel").pack(pady=(4, 0))
        return f

    d_empty = empty_state(dbox, "calendar", "No upcoming deadlines", "You're all caught up!")
    r_empty = empty_state(rbox, "doc", "No files yet", "Click Sync now to download your courses.")

    def paint_tags():
        P = palette()
        for cat, col in cat_colors().items():
            rt.tag_configure(cat, foreground=col)
            if cat in num_labels:
                num_labels[cat].configure(foreground=col)
        rt.tag_configure("pending", foreground=P["warn"])
        dt.tag_configure("soon", foreground=P["red"])
        dt.tag_configure("closed", foreground=P["muted"])
    paint_tags()

    recent_keys, deadline_urls = {}, {}

    # ---- background DB reads so the window never freezes
    def bg(query, apply):
        def run():
            try:
                res = query()
            except Exception as ex:
                res = ex
            q.put(("call", lambda: apply(res)))
        threading.Thread(target=run, daemon=True).start()

    def refresh_dashboard():
        state["dash_dirty"] = False
        root, sem = root_dir(), state["sem_view"]
        bg(lambda: dashboard_data(root, sem), apply_dashboard)

    def apply_dashboard(d):
        if isinstance(d, Exception):
            status_var.set(f"Couldn't read the download folder: {d}")
            return
        for cat, v in card_vars.items():
            v.set(str(d["week"].get(cat, 0)))
        sems = sorted(x for x in d["semesters"] if x != "other")
        sem_view.configure(values=["All semesters"] + [f"Semester {x}" for x in sems]
                           + (["Other courses"] if "other" in d["semesters"] else []))
        flt = state["filter"]
        recent_title.set(f"Recent uploads · {flt}" if flt else "Recent uploads")
        if flt:
            clear_filter.pack(side="right")
        else:
            clear_filter.pack_forget()
        rt.delete(*rt.get_children())
        recent_keys.clear()
        for r in d["recent"]:
            if flt and r["category"] != flt:
                continue
            name = r["filename"] + ("   (waiting in Queue)" if r["status"] == "pending" else "")
            iid = rt.insert("", "end", values=(r["category"], _short_course(r["course"]), name,
                                               friendly_date(_upload_time(r))),
                            tags=("pending" if r["status"] == "pending" else r["category"],))
            recent_keys[iid] = r
        if rt.get_children():
            r_empty.place_forget()
        else:
            r_empty.place(relx=0.5, rely=0.55, anchor="center")
        dt.delete(*dt.get_children())
        deadline_urls.clear()
        now = time.time()
        for x in d["deadlines"]:
            tag = "closed" if x["t"] < now else ("soon" if x["t"] - now < 3 * 86400 else "")
            iid = dt.insert("", "end", values=(friendly_when(x["t"]),
                                               f'{x["kind"]}: {_short_course(x["course"])} · {x["name"]}'),
                            tags=(tag,))
            deadline_urls[iid] = x["url"]
        if dt.get_children():
            d_empty.place_forget()
        else:
            d_empty.place(relx=0.5, rely=0.55, anchor="center")
        if d["last"]:
            when, c = d["last"]
            last_var.set(f"Last sync {friendly_date(when)}  ·  {c.get('new', 0)} new, "
                         f"{c.get('updated', 0)} updated"
                         + (f"  ·  auto-sync daily at {cfg.get('auto_time')}" if cfg.get("auto_sync") else ""))
        else:
            last_var.set("Not synced yet")
        n = d["waiting"]
        tabs["queue"][0].configure(text=f"Queue ({n})" if n else "Queue")
        if n:
            banner_var.set(f"{_plural(n, 'file')} waiting for your OK (exe, reference book or big zip)")
            banner.pack(fill="x", pady=(14, 0), after=sync_card)
        else:
            banner.pack_forget()

    def on_sem_view(_e=None):
        v = sem_view_var.get()
        state["sem_view"] = None if v == "All semesters" else ("other" if v == "Other courses"
                                                               else int(v.split()[-1]))
        refresh_dashboard()
    sem_view.bind("<<ComboboxSelected>>", on_sem_view)

    def open_recent(_e=None):
        sel = rt.selection()
        r = recent_keys.get(sel[0]) if sel else None
        if not r:
            return
        if r["status"] == "pending":
            select_tab("queue")
        elif r["rel_path"]:
            open_path(root_dir() / r["rel_path"])

    def open_deadline(_e=None):
        sel = dt.selection()
        if sel and deadline_urls.get(sel[0]):
            webbrowser.open(deadline_urls[sel[0]])

    rt.bind("<Double-1>", open_recent)
    rt.bind("<Return>", open_recent)
    dt.bind("<Double-1>", open_deadline)

    # ================================================================ COURSES
    ccard = ttk.Frame(tab_courses, style=CARD, padding=(24, 20))
    ccard.pack(fill="both", expand=True)
    ttk.Label(ccard, text="Courses to sync", style="H2.TLabel").pack(anchor="w")
    ttk.Label(ccard, style="Muted.TLabel",
              text="Tick the semesters you want. Click a row's box to include or exclude a single course. "
                   "New courses are included automatically.").pack(anchor="w", pady=(3, 12))
    semf = ttk.Frame(ccard)
    semf.pack(fill="x", pady=(0, 12))
    ttk.Label(semf, text="Semesters:").pack(side="left")
    sem_boxes = ttk.Frame(semf)
    sem_boxes.pack(side="left", padx=10)
    ttk.Label(semf, style="Muted.TLabel", text="(1st digit of the code: CST-4105 = Sem 4)").pack(side="left")
    sem_vars = {}

    cbar = ttk.Frame(ccard)
    cbar.pack(fill="x", pady=(0, 10))
    btn_reload = ttk.Button(cbar, text="Reload courses")
    btn_reload.pack(side="left")
    ctree = ttk.Treeview(ccard, columns=("sync", "sem", "site", "code", "name"), show="headings")
    for c, w, t in (("sync", 60, "Sync"), ("sem", 100, "Semester"), ("site", 110, "Site"),
                    ("code", 150, "Code"), ("name", 480, "Course")):
        ctree.heading(c, text=t, anchor="center" if c == "sync" else "w")
        ctree.column(c, width=w, anchor="center" if c == "sync" else "w", stretch=(c == "name"))
    ctree.pack(fill="both", expand=True)
    ctree.tag_configure("semoff", foreground="#8a8a8a")
    ttk.Label(ccard, style="Muted.TLabel",
              text="Grey rows belong to a semester you unticked; they're skipped.").pack(anchor="w", pady=(8, 0))
    ON, OFF = "☑", "☐"

    def paint_courses():
        ctree.delete(*ctree.get_children())
        for site, c in sorted(state["courses"], key=lambda sc: (course_semester(sc[1]) or 99,
                                                                sc[1].get("shortname", ""))):
            ex = set(map(str, cfg["excluded_courses"].get(site, [])))
            sem = course_semester(c)
            ctree.insert("", "end", iid=f"{site}:{c['id']}", values=(
                OFF if str(c["id"]) in ex else ON, f"Semester {sem}" if sem else "Other",
                SITES[site]["label"], c.get("shortname", ""), html.unescape(c.get("fullname", ""))),
                tags=(() if semester_allowed(cfg, sem) else ("semoff",)))

    def save_semesters():
        chosen = [k for k, v in sem_vars.items() if v.get()]
        cfg["semesters"] = [] if len(chosen) == len(sem_vars) else chosen
        save_config(cfg)
        paint_courses()

    def build_semester_boxes():
        for w in sem_boxes.winfo_children():
            w.destroy()
        sem_vars.clear()
        found = {course_semester(c) for _, c in state["courses"]}
        keys = sorted(x for x in found if x is not None) + (["other"] if None in found else [])
        for k in keys:
            v = tk.BooleanVar(value=semester_allowed(cfg, None if k == "other" else k))
            sem_vars[k] = v
            ttk.Checkbutton(sem_boxes, text=("Other" if k == "other" else f"Semester {k}"),
                            variable=v, command=save_semesters).pack(side="left", padx=(0, 12))

    def set_course(iid, include):
        site, cid = iid.split(":", 1)
        ex = set(map(str, cfg["excluded_courses"].setdefault(site, [])))
        ex.discard(cid) if include else ex.add(cid)
        cfg["excluded_courses"][site] = sorted(ex)
        ctree.set(iid, "sync", ON if include else OFF)

    def toggle_course(iid):
        if iid:
            set_course(iid, ctree.set(iid, "sync") != ON)
            save_config(cfg)

    def on_course_click(e):
        iid = ctree.identify_row(e.y)
        if iid and ctree.identify_column(e.x) == "#1":
            toggle_course(iid)
            return "break"

    def all_courses(flag):
        for iid in ctree.get_children():
            set_course(iid, flag)
        save_config(cfg)

    ctree.bind("<Button-1>", on_course_click)
    ctree.bind("<Double-1>", lambda e: toggle_course(ctree.identify_row(e.y)))
    ctree.bind("<space>", lambda e: [toggle_course(i) for i in ctree.selection()])
    ttk.Button(cbar, text="Include all", command=lambda: all_courses(True)).pack(side="left", padx=8)
    ttk.Button(cbar, text="Exclude all", command=lambda: all_courses(False)).pack(side="left")

    # ================================================================ QUEUE
    qcard = ttk.Frame(tab_queue, style=CARD, padding=(24, 20))
    qcard.pack(fill="both", expand=True)
    ttk.Label(qcard, text="Files waiting for your OK", style="H2.TLabel").pack(anchor="w")
    ttk.Label(qcard, style="Muted.TLabel", wraplength=1000, justify="left",
              text="Program files (.exe…), reference books, big zips and very large files aren't downloaded "
                   "automatically. Select rows, choose Download or Skip, then Save. Your choice is remembered."
              ).pack(anchor="w", pady=(3, 12))
    wbar = ttk.Frame(qcard)
    wbar.pack(side="bottom", fill="x", pady=(12, 0))
    wbox = ttk.Frame(qcard)
    wbox.pack(fill="both", expand=True)
    wtree = ttk.Treeview(wbox, columns=("choice", "file", "reason", "source", "up", "size"),
                         show="headings", selectmode="extended")
    for c, w, t in (("choice", 95, "Choice"), ("file", 220, "File"), ("reason", 230, "Why it asks"),
                    ("source", 320, "Source (course › week › activity)"), ("up", 110, "Uploaded"),
                    ("size", 75, "Size")):
        wtree.heading(c, text=t, anchor="w")
        wtree.column(c, width=w, anchor="w", stretch=(c in ("file", "source")))
    wtree.pack(fill="both", expand=True)
    wtree.tag_configure("yes", foreground="#3fb950")
    wtree.tag_configure("no", foreground="#8a8a8a")
    w_empty = empty_state(wbox, "doc", "Nothing waiting", "Files that need your OK will show up here.")
    LABEL = {None: "Ask later", "yes": "Download", "no": "Skip"}

    def reload_waiting():
        state["wait_dirty"] = False
        root = root_dir()
        bg(lambda: list_waiting(root), apply_waiting)

    def apply_waiting(rows):
        if isinstance(rows, Exception):
            return
        wtree.delete(*wtree.get_children())
        state["waiting_rows"].clear()
        for r in rows:
            src = " › ".join(x for x in (r["course"].split("/")[-1], r["week"], r["module"]) if x)
            iid = wtree.insert("", "end", values=(
                LABEL[r["decision"]], r["filename"], r["reason"], src,
                friendly_date(r["time_created"] or r["time_modified"]), fmt_size(r["size"])),
                tags=(r["decision"] or "",))
            state["waiting_rows"][iid] = [r["site"], r["key"], r["decision"]]
        if rows:
            w_empty.place_forget()
        else:
            w_empty.place(relx=0.5, rely=0.5, anchor="center")

    def choose(d):
        for iid in (wtree.selection() or wtree.get_children()):
            state["waiting_rows"][iid][2] = d
            wtree.set(iid, "choice", LABEL[d])
            wtree.item(iid, tags=(d or "",))

    def cycle_choice(e):
        iid = wtree.identify_row(e.y)
        if iid:
            wtree.selection_set(iid)
            choose({None: "yes", "yes": "no", "no": None}[state["waiting_rows"][iid][2]])

    wtree.bind("<Double-1>", cycle_choice)
    ttk.Button(wbar, text="Download", command=lambda: choose("yes")).pack(side="left")
    ttk.Button(wbar, text="Skip", command=lambda: choose("no")).pack(side="left", padx=8)
    ttk.Button(wbar, text="Ask later", command=lambda: choose(None)).pack(side="left")
    ttk.Label(wbar, text="Applies to the selected rows (or all rows if none are selected)",
              style="Muted.TLabel").pack(side="left", padx=12)
    btn_wsave = ttk.Button(wbar, text="Save & download", style=ACCENT)
    btn_wsave.pack(side="right", ipady=4)

    def save_waiting():
        if not state["waiting_rows"]:
            return
        root, choices = root_dir(), [tuple(v) for v in state["waiting_rows"].values()]

        def done(n_yes):
            state["wait_dirty"] = state["dash_dirty"] = True
            reload_waiting()
            if isinstance(n_yes, int) and n_yes:
                select_tab("home")
                sync_now(note=f"Downloading {n_yes} approved file(s)…")
            else:
                refresh_dashboard()
        bg(lambda: set_decisions(root, choices), done)

    btn_wsave["command"] = save_waiting

    # ================================================================ SETTINGS
    sgrid = ttk.Frame(tab_set)
    sgrid.pack(fill="both", expand=True)
    sgrid.columnconfigure(0, weight=1, uniform="s")
    sgrid.columnconfigure(1, weight=1, uniform="s")

    def section(r, c, title, colspan=1):
        f = ttk.Frame(sgrid, style=CARD, padding=(22, 16))
        f.grid(row=r, column=c, columnspan=colspan, sticky="nsew",
               padx=(0 if c == 0 else 7, 0 if c + colspan == 2 else 7), pady=(0, 14))
        ttk.Label(f, text=title, style="H2.TLabel").pack(anchor="w", pady=(0, 10))
        return f

    acc_box = section(0, 0, "Accounts")
    acc_rows = {}
    for s in SITES:
        row = ttk.Frame(acc_box)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=SITES[s]["label"], width=13).pack(side="left")
        v = tk.StringVar()
        ttk.Label(row, textvariable=v, style="Muted.TLabel").pack(side="left", fill="x", expand=True)
        b = ttk.Button(row, width=9)
        b.pack(side="right")
        acc_rows[s] = (v, b)

    fbox = section(0, 1, "Download folder")
    root_var = tk.StringVar(value=cfg["root"])
    ttk.Entry(fbox, textvariable=root_var).pack(fill="x")
    fb = ttk.Frame(fbox)
    fb.pack(fill="x", pady=(8, 0))

    def browse():
        d = filedialog.askdirectory(initialdir=root_var.get() or str(Path.home()))
        if d:
            root_var.set(str(Path(d)))
            cfg["root"] = root_var.get()
            save_config(cfg)
            state["dash_dirty"] = state["wait_dirty"] = True
            refresh_dashboard()

    ttk.Button(fb, text="Change…", command=browse).pack(side="left")
    ttk.Button(fb, text="Open", command=lambda: open_path(root_dir())).pack(side="left", padx=8)

    sbox = section(1, 0, "Automatic sync")
    auto_var = tk.BooleanVar(value=cfg.get("auto_sync", False))
    time_var = tk.StringVar(value=cfg.get("auto_time", "20:00"))
    sr = ttk.Frame(sbox)
    sr.pack(fill="x")
    ttk.Checkbutton(sr, text="Sync every day at", variable=auto_var).pack(side="left")
    ttk.Entry(sr, textvariable=time_var, width=7).pack(side="left", padx=6)
    ttk.Label(sr, text="(24-hour)", style="Muted.TLabel").pack(side="left")
    btn_apply = ttk.Button(sbox, text="Save schedule")
    btn_apply.pack(anchor="w", pady=(10, 0))

    nbox = section(1, 1, "Notifications")
    notify_var = tk.BooleanVar(value=cfg.get("notify", True))
    zip_var = tk.StringVar(value=f'{cfg.get("ask_zip_mb", 30):g}')
    big_var = tk.StringVar(value=f'{cfg.get("max_file_mb", 300):g}')

    def save_settings(*_):
        cfg["notify"] = bool(notify_var.get())
        for key, var in (("ask_zip_mb", zip_var), ("max_file_mb", big_var)):
            try:
                cfg[key] = max(0.0, float(var.get()))
            except ValueError:
                pass
        cfg["root"] = root_var.get().strip() or DEFAULT_CONFIG["root"]
        save_config(cfg)

    ttk.Checkbutton(nbox, text="Notify me about new lectures, tutorials, assignments and tests",
                    variable=notify_var, command=save_settings).pack(anchor="w")
    btn_test = ttk.Button(nbox, text="Send test notification")
    btn_test.pack(anchor="w", pady=(10, 0))

    abox = section(2, 0, "Ask before downloading")
    ag = ttk.Frame(abox)
    ag.pack(fill="x")
    ttk.Label(ag, text="Zip / rar files bigger than").grid(row=0, column=0, sticky="w")
    e1 = ttk.Entry(ag, textvariable=zip_var, width=7)
    e1.grid(row=0, column=1, padx=6)
    ttk.Label(ag, text="MB").grid(row=0, column=2, sticky="w")
    ttk.Label(ag, text="Any file bigger than").grid(row=1, column=0, sticky="w", pady=(6, 0))
    e2 = ttk.Entry(ag, textvariable=big_var, width=7)
    e2.grid(row=1, column=1, padx=6, pady=(6, 0))
    ttk.Label(ag, text="MB").grid(row=1, column=2, sticky="w", pady=(6, 0))
    ttk.Label(abox, text="Program files (.exe, .msi, .bat…) and reference books always ask.",
              style="Muted.TLabel").pack(anchor="w", pady=(8, 0))
    for ent in (e1, e2):
        ent.bind("<FocusOut>", save_settings)
        ent.bind("<Return>", save_settings)

    tbox = section(2, 1, "Appearance")
    theme_var = tk.StringVar(value={"system": "Same as Windows", "light": "Light", "dark": "Dark"}
                             .get(cfg.get("theme", "system"), "Same as Windows"))
    tcombo = ttk.Combobox(tbox, textvariable=theme_var, state="readonly", width=18,
                          values=["Same as Windows", "Light", "Dark"])
    tcombo.pack(anchor="w")

    about = section(3, 0, "About", colspan=2)
    ttk.Label(about, text=f"{APP_NAME} {APP_VERSION}  ·  Publisher: {PUBLISHER}, {PUBLISHER_ROLE}").pack(anchor="w")
    ttk.Label(about, style="Muted.TLabel",
              text="Runs only on this PC. Talks only to lms.uit.edu.mm and lms-archive.uit.edu.mm.").pack(anchor="w", pady=(3, 0))

    def style_text():
        P = palette()
        logbox.configure(bg=P["bg"], fg=P["fg"], insertbackground=P["fg"])
        mark.configure(bg=P["bg"])

    def change_theme(_e=None):
        cfg["theme"] = {"Same as Windows": "system", "Light": "light", "Dark": "dark"}[theme_var.get()]
        save_config(cfg)
        apply_theme()
        define_styles()
        paint_tabs()
        paint_tags()
        style_text()
        recolor()
        dark_title_bar(win)

    tcombo.bind("<<ComboboxSelected>>", change_theme)

    # ================================================================ queue & threads
    def log(msg):
        q.put(("log", msg))

    def set_busy(on):
        state["busy"] = on
        for b in (btn_sync, btn_reload, btn_wsave):
            b.state(["disabled"] if on else ["!disabled"])
        for _, b in acc_rows.values():
            b.state(["disabled"] if on else ["!disabled"])
        btn_stop.state(["!disabled"] if on else ["disabled"])
        if not on:
            prog["value"] = 0

    def pump():
        n = 0
        try:
            while n < 400:                  # stay responsive even when the log is busy
                kind, val = q.get_nowait()
                n += 1
                if kind == "log":
                    logbox.insert("end", val + "\n")
                    if int(logbox.index("end-1c").split(".")[0]) > 3000:
                        logbox.delete("1.0", "1000.0")
                    logbox.see("end")
                    line = val.strip()
                    if line:
                        status_var.set(line[2:].strip() if line[:2] in ("+ ", "~ ", "= ", "? ", "! ", "- ")
                                       else line)
                elif kind == "prog":
                    done, total = val
                    prog["maximum"] = max(total, 1)
                    prog["value"] = done
                elif kind == "busy":
                    set_busy(val)
                elif kind == "courses":
                    state["courses"] = val
                    build_semester_boxes()
                    paint_courses()
                elif kind == "call":
                    val()
        except queue.Empty:
            pass
        win.after(80, pump)

    def in_thread(fn):
        def wrapper():
            q.put(("busy", True))
            try:
                fn()
            except Exception as ex:
                log(f"Error: {ex}")
                if os.environ.get("UITLMS_DEBUG"):
                    log(traceback.format_exc())
            finally:
                q.put(("busy", False))
        threading.Thread(target=wrapper, daemon=True).start()

    # ================================================================ accounts
    def refresh_accounts():
        names = []
        acct_menu.delete(0, "end")
        for s, (v, b) in acc_rows.items():
            lg = load_login(s)
            remembered = load_password(s) is not None
            if lg or remembered:
                who = (lg or {}).get("username") or "saved login"
                v.set(f"Logged in as {who}" + ("  ·  password remembered" if remembered else ""))
                b.configure(text="Log out", command=lambda s=s: logout(s))
                acct_menu.add_command(label=f"{SITES[s]['label']}: log out ({who})",
                                      command=lambda s=s: logout(s))
                names.append((who, SITES[s]["label"]))
            else:
                v.set("Not logged in")
                b.configure(text="Log in", command=lambda s=s: open_login(s))
                acct_menu.add_command(label=f"{SITES[s]['label']}: log in…",
                                      command=lambda s=s: open_login(s))
        acct_menu.add_separator()
        acct_menu.add_command(label="Settings", command=lambda: select_tab("settings"))
        if names:
            who, site = names[0]
            acct_var.set(f"{who}  •  {site}" + (f" (+{len(names) - 1})" if len(names) > 1 else ""))
        else:
            acct_var.set("Not logged in")

    def logout(site):
        if not messagebox.askyesno(APP_NAME, f"Log out of {SITES[site]['label']}?\n\n"
                                   "This deletes the saved token and remembered password."):
            return
        delete_login(site)
        delete_password(site)
        log(f"Logged out of {SITES[site]['label']}.")
        refresh_accounts()
        in_thread(load_courses)

    def open_login(site="lms"):
        dlg = tk.Toplevel(win)
        dlg.title("Log in")
        dlg.transient(win)
        dlg.resizable(False, False)
        frm = ttk.Frame(dlg, padding=28)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Log in to UIT LMS", style="Title.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(frm, text="Use the same username and password as on lms.uit.edu.mm",
                  style="Muted.TLabel").grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 16))
        site_var = tk.StringVar(value=site)
        sf = ttk.Frame(frm)
        sf.grid(row=2, column=0, columnspan=3, sticky="w", pady=(0, 12))
        ttk.Radiobutton(sf, text="UIT LMS (this year)", value="lms", variable=site_var).pack(side="left")
        ttk.Radiobutton(sf, text="LMS Archive (old semesters)", value="archive",
                        variable=site_var).pack(side="left", padx=14)
        ttk.Label(frm, text="Username").grid(row=3, column=0, sticky="w")
        user_var = tk.StringVar(value=(load_login(site) or {}).get("username", ""))
        ue = ttk.Entry(frm, textvariable=user_var, width=38)
        ue.grid(row=4, column=0, columnspan=3, sticky="we", pady=(3, 12))
        ttk.Label(frm, text="Password").grid(row=5, column=0, sticky="w")
        pe = ttk.Entry(frm, show="•", width=30)
        pe.grid(row=6, column=0, columnspan=2, sticky="we", pady=(3, 12))
        show = tk.BooleanVar(value=False)
        ttk.Checkbutton(frm, text="Show", variable=show,
                        command=lambda: pe.configure(show="" if show.get() else "•")).grid(
            row=6, column=2, sticky="w", padx=(8, 0))
        remember_var = tk.BooleanVar(value=password_store_supported())
        cb = ttk.Checkbutton(frm, text="Remember password on this PC (encrypted)", variable=remember_var)
        cb.grid(row=7, column=0, columnspan=3, sticky="w")
        if not password_store_supported():
            cb.state(["disabled"])
        ttk.Label(frm, style="Muted.TLabel", wraplength=400, justify="left",
                  text="Encrypted with Windows DPAPI: only your Windows account on this PC can read it. "
                       "Lets daily sync log in again when the session expires.").grid(
            row=8, column=0, columnspan=3, sticky="w", pady=(3, 10))
        err_var = tk.StringVar()
        ttk.Label(frm, textvariable=err_var, style="Err.TLabel", wraplength=400).grid(
            row=9, column=0, columnspan=3, sticky="w")
        bf = ttk.Frame(frm)
        bf.grid(row=10, column=0, columnspan=3, sticky="we", pady=(14, 0))
        btn_tok = ttk.Button(bf, text="Use a token instead")
        btn_tok.pack(side="left")
        btn_go = ttk.Button(bf, text="Log in", style=ACCENT, width=12)
        btn_go.pack(side="right", ipady=3)
        ttk.Button(bf, text="Cancel", command=dlg.destroy).pack(side="right", padx=8)

        def finish(s, info):
            if dlg.winfo_exists():
                dlg.destroy()
            log(f"Logged in to {SITES[s]['label']} as {info.get('fullname') or info.get('username')}.")
            refresh_accounts()
            in_thread(load_courses)

        def fail(msg):
            if dlg.winfo_exists():
                err_var.set(msg)
                btn_go.state(["!disabled"])
                btn_tok.state(["!disabled"])

        def go(token=None):
            s = site_var.get()
            username = user_var.get().strip()
            password = pe.get()
            pe.delete(0, "end")
            if token is None and (not username or not password):
                err_var.set("Enter your username and password.")
                return
            remember = bool(remember_var.get()) and token is None
            err_var.set("Logging in…")
            btn_go.state(["disabled"])
            btn_tok.state(["disabled"])

            def work():
                nonlocal password
                try:
                    base = site_url(s)
                    try:
                        tok = token or fetch_token(base, username, password)
                        if remember:
                            save_password(s, username, password)
                        elif token is None:
                            delete_password(s)
                    finally:
                        password = None
                    info = Moodle(base, tok).call("core_webservice_get_site_info")
                    save_login(s, {"token": tok, "username": info.get("username") or username,
                                   "fullname": info.get("fullname", "")})
                    q.put(("call", lambda: finish(s, info)))
                except Exception as ex:
                    q.put(("call", lambda m=str(ex): fail(m)))
            threading.Thread(target=work, daemon=True).start()

        def use_token():
            tok = simpledialog.askstring(APP_NAME, "Paste your Moodle mobile web-service token:",
                                         show="•", parent=dlg)
            if tok and tok.strip():
                go(token=tok.strip())

        btn_go["command"] = go
        btn_tok["command"] = use_token
        pe.bind("<Return>", lambda e: go())
        ue.bind("<Return>", lambda e: pe.focus_set())
        dlg.update_idletasks()
        x = win.winfo_rootx() + (win.winfo_width() - dlg.winfo_width()) // 2
        y = win.winfo_rooty() + (win.winfo_height() - dlg.winfo_height()) // 3
        dlg.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        recolor(dlg)
        dark_title_bar(dlg)
        dlg.grab_set()
        (pe if user_var.get() else ue).focus_set()

    # ================================================================ actions
    def load_courses():
        rows = []
        for s in SITES:
            if not has_login(s):
                continue
            try:
                conn = connect(s, log)
                if not conn:
                    continue
                m, info = conn
                cs = m.call("core_enrol_get_users_courses", userid=info["userid"])
                rows += [(s, c) for c in cs]
                log(f"{SITES[s]['label']}: {len(cs)} course(s).")
            except Exception as e:
                log(f"{SITES[s]['label']}: {e}")
        q.put(("courses", rows))
        q.put(("call", refresh_accounts))

    def sync_now(note=None):
        if state["busy"]:
            return
        if not any(has_login(s) for s in SITES):
            open_login("lms")
            return
        save_settings()
        stop.clear()
        if note:
            log(note)

        def work():
            sy = Syncer(cfg, log=log, progress=lambda d, t: q.put(("prog", (d, t))), stop_flag=stop)
            sy.run()

            def after():
                state["dash_dirty"] = state["wait_dirty"] = True
                refresh_dashboard()
                refresh_accounts()
                if sy.new_pending:
                    select_tab("queue")
                elif state["tab"] == "queue":
                    reload_waiting()
            q.put(("call", after))
        in_thread(work)

    def apply_auto():
        try:
            cfg["auto_time"] = time_var.get().strip()
            if auto_var.get():
                msg = schedule_daily(cfg["auto_time"])
                cfg["auto_sync"] = True
            else:
                msg = unschedule_daily()
                cfg["auto_sync"] = False
            save_settings()
            log(msg)
            messagebox.showinfo(APP_NAME, msg)
            state["dash_dirty"] = True
        except Exception as ex:
            messagebox.showerror(APP_NAME, str(ex))

    def test_notification():
        save_settings()
        try:
            if notify("UIT LMS Downloader", "Notifications are working.",
                      "You'll see one like this when new tutorials are uploaded."):
                messagebox.showinfo(APP_NAME, "Test notification sent.\n\nIf nothing appeared, check Windows "
                                    "Settings › System › Notifications (and Do not disturb).")
            else:
                messagebox.showinfo(APP_NAME, "Notifications are only available on Windows.")
        except Exception as ex:
            messagebox.showerror(APP_NAME, f"Couldn't show a notification:\n{ex}")

    btn_sync["command"] = sync_now
    btn_stop["command"] = stop.set
    btn_reload["command"] = lambda: in_thread(load_courses)
    btn_apply["command"] = apply_auto
    btn_test["command"] = test_notification

    # ================================================================ start
    try:
        _icon = tk.PhotoImage(file=str(resource_dir() / "app_icon.png"))
        win.iconphoto(True, _icon)
        win._icon = _icon
    except Exception:
        pass
    style_text()
    recolor()
    dark_title_bar(win)
    if not keyring_ok():
        log("Warning: no secure keychain available, logins can't be saved.")
    refresh_accounts()
    select_tab("home")
    reload_waiting()
    if any(has_login(s) for s in SITES):
        in_thread(load_courses)
    else:
        win.after(400, lambda: open_login("lms"))
    win.after(80, pump)
    win.mainloop()
