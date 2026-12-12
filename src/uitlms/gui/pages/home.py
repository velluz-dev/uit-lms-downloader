"""Home tab (placeholder until the full page lands)."""

import tkinter as tk

from ..widgets import Button


class HomePage(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=app.theme.c["bg"])
        self.app = app
        self.btn_sync = Button(self, app.theme, "Sync now", app.sync_now, variant="primary",
                               bg_key="bg")
        self.btn_sync.pack(anchor="w")
        self.btn_stop = Button(self, app.theme, "Stop", app.stop_sync, bg_key="bg")
        self.btn_stop.pack(anchor="w")
        self.btn_stop.set_enabled(False)

    def apply_busy(self, on):
        self.btn_sync.set_enabled(not on)
        self.btn_stop.set_enabled(on)

    def apply(self, data):
        pass

    def append_log(self, line):
        pass

    def set_status(self, text):
        pass

    def set_progress(self, done, total):
        pass
