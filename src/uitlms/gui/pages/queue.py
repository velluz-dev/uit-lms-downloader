"""Queue tab (placeholder until the full page lands)."""

import tkinter as tk


class QueuePage(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=app.theme.c["bg"])
        self.app = app

    def apply(self, rows):
        pass
