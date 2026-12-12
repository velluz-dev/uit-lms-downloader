"""Settings tab (placeholder until the full page lands)."""

import tkinter as tk


class SettingsPage(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=app.theme.c["bg"])
        self.app = app

    def refresh_accounts(self):
        pass
