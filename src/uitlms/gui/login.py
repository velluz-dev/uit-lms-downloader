"""Log-in dialog: username/password (or a pasted token) for UIT LMS or the archive."""

import threading
import tkinter as tk
from tkinter import simpledialog

from ..config import site_url
from ..constants import APP_NAME
from ..credentials import (
    delete_password,
    load_login,
    password_store_supported,
    save_login,
    save_password,
)
from ..moodle import Moodle, fetch_token
from .widgets import Button, Checkbox, TextInput

SITE_CHOICES = (("lms", "UIT LMS (this year)"), ("archive", "LMS Archive (old semesters)"))


class LoginDialog(tk.Toplevel):
    def __init__(self, app, site="lms"):
        super().__init__(app.win)
        self.app, th = app, app.theme
        c = th.c
        self.title("Log in")
        self.transient(app.win)
        self.resizable(False, False)
        self.configure(bg=c["card"])
        frm = tk.Frame(self, bg=c["card"], padx=th.px(28), pady=th.px(24))
        frm.pack(fill="both", expand=True)

        tk.Label(frm, text="Log in to UIT LMS", font=th.font("title"), bg=c["card"],
                 fg=c["text"]).pack(anchor="w")
        tk.Label(frm, text="Use the same username and password as on lms.uit.edu.mm",
                 font=th.font("small"), bg=c["card"], fg=c["muted"]).pack(anchor="w",
                                                                         pady=(th.px(2), th.px(16)))

        # ---- site choice (segmented)
        self.site_var = tk.StringVar(value=site)
        seg = tk.Frame(frm, bg=c["card"])
        seg.pack(anchor="w", pady=(0, th.px(16)))
        self._seg = {}
        for key, label in SITE_CHOICES:
            b = Button(seg, th, label, lambda k=key: self._pick_site(k), height=32)
            b.pack(side="left", padx=(0, th.px(8)))
            self._seg[key] = b
        self._pick_site(site)

        def field(label):
            tk.Label(frm, text=label, font=th.font("body_sb"), bg=c["card"], fg=c["text"]).pack(
                anchor="w", pady=(0, th.px(5)))

        field("Username")
        self.user_var = tk.StringVar(value=(load_login(site) or {}).get("username", ""))
        ue = TextInput(frm, th, self.user_var, width_chars=40)
        ue.pack(fill="x", pady=(0, th.px(14)))
        field("Password")
        prow = tk.Frame(frm, bg=c["card"])
        prow.pack(fill="x", pady=(0, th.px(14)))
        self.pw = TextInput(prow, th, tk.StringVar(), show="•")
        self.pw.pack(side="left", fill="x", expand=True)
        self.show_var = tk.BooleanVar(value=False)
        Checkbox(prow, th, "Show", self.show_var,
                 command=lambda: self.pw.entry.configure(show="" if self.show_var.get() else "•")
                 ).pack(side="left", padx=(th.px(12), 0))

        self.remember_var = tk.BooleanVar(value=password_store_supported())
        rem = Checkbox(frm, th, "Remember password on this PC (encrypted)", self.remember_var)
        rem.pack(anchor="w")
        tk.Label(frm, text="Encrypted with Windows DPAPI: only your Windows account on this PC can "
                 "read it. Lets daily sync log in again when the session expires.",
                 font=th.font("small"), bg=c["card"], fg=c["muted"], justify="left",
                 wraplength=th.px(430)).pack(anchor="w", pady=(th.px(4), th.px(8)))
        self.err_var = tk.StringVar()
        tk.Label(frm, textvariable=self.err_var, font=th.font("small_sb"), bg=c["card"],
                 fg=c["danger_fg"], justify="left", wraplength=th.px(430)).pack(anchor="w")

        bar = tk.Frame(frm, bg=c["card"])
        bar.pack(fill="x", pady=(th.px(16), 0))
        self.btn_tok = Button(bar, th, "Use a token instead", self.use_token, variant="ghost")
        self.btn_tok.pack(side="left")
        self.btn_go = Button(bar, th, "Log in", self.go, variant="primary", min_width=104)
        self.btn_go.pack(side="right")
        Button(bar, th, "Cancel", self.destroy).pack(side="right", padx=(0, th.px(8)))

        self.pw.entry.bind("<Return>", lambda e: self.go())
        ue.entry.bind("<Return>", lambda e: self.pw.entry.focus_set())
        self.bind("<Escape>", lambda e: self.destroy())
        self.update_idletasks()
        x = app.win.winfo_rootx() + (app.win.winfo_width() - self.winfo_width()) // 2
        y = app.win.winfo_rooty() + (app.win.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        app.dark_title_bar(self)
        try:
            self.grab_set()
        except tk.TclError:
            pass
        (self.pw.entry if self.user_var.get() else ue.entry).focus_set()

    def _pick_site(self, key):
        self.site_var.set(key)
        for k, b in self._seg.items():
            b.variant = "primary" if k == key else "secondary"
            b._draw()

    def _finish(self, site, info):
        if self.winfo_exists():
            self.destroy()
        self.app.on_logged_in(site, info)

    def _fail(self, msg):
        if self.winfo_exists():
            self.err_var.set(msg)
            self.btn_go.set_enabled(True)
            self.btn_tok.set_enabled(True)

    def go(self, token=None):
        s = self.site_var.get()
        username = self.user_var.get().strip()
        password = self.pw.entry.get()
        self.pw.entry.delete(0, "end")
        if token is None and (not username or not password):
            self.err_var.set("Enter your username and password.")
            return
        remember = bool(self.remember_var.get()) and token is None
        self.err_var.set("Logging in…")
        self.btn_go.set_enabled(False)
        self.btn_tok.set_enabled(False)
        q = self.app.q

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
                q.put(("call", lambda: self._finish(s, info)))
            except Exception as ex:
                q.put(("call", lambda m=str(ex): self._fail(m)))
        threading.Thread(target=work, daemon=True).start()

    def use_token(self):
        tok = simpledialog.askstring(APP_NAME, "Paste your Moodle mobile web-service token:",
                                     show="•", parent=self)
        if tok and tok.strip():
            self.go(token=tok.strip())
