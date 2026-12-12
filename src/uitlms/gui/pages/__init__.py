"""One class per tab. Each is a tk.Frame built as Page(parent, app)."""

from .courses import CoursesPage
from .home import HomePage
from .queue import QueuePage
from .settings import SettingsPage

__all__ = ["HomePage", "CoursesPage", "QueuePage", "SettingsPage"]
