"""Design tokens, fonts and DPI scaling for the desktop window."""

import os

PALETTES = {
    "light": {
        "bg": "#F1F5F9", "card": "#FFFFFF", "card_alt": "#F8FAFC",
        "border": "#E2E8F0", "border_strong": "#CBD5E1",
        "text": "#0F172A", "muted": "#64748B", "faint": "#94A3B8",
        "accent": "#0F766E", "accent_hover": "#115E59", "accent_soft": "#E6F4F2",
        "on_accent": "#FFFFFF",
        "row_hover": "#F8FAFC", "row_selected": "#ECF7F5",
        "scroll": "#CBD5E1", "focus": "#14B8A6",
        "info_fg": "#1D4ED8", "info_bg": "#EFF6FF", "info_border": "#BFDBFE",
        "success_fg": "#047857", "success_bg": "#ECFDF5", "success_border": "#A7F3D0",
        "warning_fg": "#B45309", "warning_bg": "#FFFBEB", "warning_border": "#FDE68A",
        "danger_fg": "#B91C1C", "danger_bg": "#FEF2F2", "danger_border": "#FECACA",
        "neutral_fg": "#475569", "neutral_bg": "#F1F5F9", "neutral_border": "#E2E8F0",
        "violet_fg": "#6D28D9", "violet_bg": "#F5F3FF", "violet_border": "#DDD6FE",
    },
    "dark": {
        "bg": "#0B1220", "card": "#111A2B", "card_alt": "#152033",
        "border": "#22304A", "border_strong": "#33425E",
        "text": "#E2E8F0", "muted": "#94A3B8", "faint": "#64748B",
        "accent": "#14B8A6", "accent_hover": "#2DD4BF", "accent_soft": "#0F2E2E",
        "on_accent": "#042F2E",
        "row_hover": "#152033", "row_selected": "#12302F",
        "scroll": "#33425E", "focus": "#2DD4BF",
        "info_fg": "#93C5FD", "info_bg": "#13233F", "info_border": "#1E3A66",
        "success_fg": "#6EE7B7", "success_bg": "#0D2A22", "success_border": "#14503D",
        "warning_fg": "#FCD34D", "warning_bg": "#2A2110", "warning_border": "#5A4314",
        "danger_fg": "#FCA5A5", "danger_bg": "#2D1517", "danger_border": "#5C2125",
        "neutral_fg": "#CBD5E1", "neutral_bg": "#1B2638", "neutral_border": "#2A3850",
        "violet_fg": "#C4B5FD", "violet_bg": "#1F1A3A", "violet_border": "#3B2F6E",
    },
}

CATEGORY = {
    "light": {"Lectures": "#2563EB", "Tutorials": "#059669", "Assignments": "#D97706",
              "Tests": "#7C3AED", "Reference Books": "#A16207", "Others": "#64748B"},
    "dark": {"Lectures": "#60A5FA", "Tutorials": "#34D399", "Assignments": "#FBBF24",
             "Tests": "#A78BFA", "Reference Books": "#FACC15", "Others": "#94A3B8"},
}

# Segoe Fluent Icons code points (also in Segoe MDL2 Assets).
ICONS = {
    "sync": "", "stop": "", "open": "", "folder": "",
    "warn": "", "calendar": "", "doc": "", "search": "",
    "chevron": "", "check": "", "close": "", "user": "",
    "settings": "", "inbox": "", "book": "",
}

# role -> (size in points, typeface, semibold)
_ROLES = {
    "title": (15, "display", True), "h2": (11.5, "text", True), "body": (10, "text", False),
    "body_sb": (10, "text", True), "small": (9, "text", False), "small_sb": (9, "text", True),
    "caps": (8.5, "text", True), "metric": (22, "display", True), "tab": (10.5, "text", False),
    "tab_active": (10.5, "text", True), "mono": (9, "mono", False),
}


def enable_dpi_awareness() -> None:
    """Ask Windows for real pixels so text is sharp at 125%-200% scaling."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)   # system DPI aware
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def resolve_mode(pref: str) -> str:
    if pref in ("light", "dark"):
        return pref
    from .dashboard import _system_theme
    return _system_theme()


def mix(c1: str, c2: str, t: float) -> str:
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


class Theme:
    def __init__(self, mode: str, scale: float, families: set):
        self.mode = mode if mode in PALETTES else "light"
        self.scale = scale
        self.c = PALETTES[self.mode]
        self.cat = CATEGORY[self.mode]
        f = set(families)

        def pick(*names):
            return next((n for n in names if n in f), None)

        text = pick("Segoe UI Variable Text", "Segoe UI") or "TkDefaultFont"
        display = pick("Segoe UI Variable Display", "Segoe UI Variable Text", "Segoe UI") or text
        self._faces = {
            "text": (text, pick("Segoe UI Variable Text Semibold", "Segoe UI Semibold")),
            "display": (display, pick("Segoe UI Variable Display Semib", "Segoe UI Semibold")),
            "mono": (pick("Cascadia Mono", "Consolas") or "TkFixedFont", None),
        }
        self._icon = pick("Segoe Fluent Icons", "Segoe MDL2 Assets")
        self.has_icons = self._icon is not None

    def px(self, n: float) -> int:
        if n <= 0:
            return 0
        return max(1, round(n * self.scale))

    def _size(self, points: float) -> int:
        """Tk wants whole numbers; a negative size is in pixels, so half points work."""
        return -max(1, round(points * 96 / 72 * self.scale))

    def font(self, role: str) -> tuple:
        size, face, bold = _ROLES[role]
        regular, semibold = self._faces[face]
        if bold:
            return (semibold, self._size(size)) if semibold else (regular, self._size(size), "bold")
        return (regular, self._size(size))

    def icon_font(self, size: float = 11) -> tuple:
        return (self._icon or self._faces["text"][0], self._size(size))
