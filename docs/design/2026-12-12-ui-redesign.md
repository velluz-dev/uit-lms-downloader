# UI redesign (Tkinter, hand-drawn components)

## Intent

Make the desktop window look like a modern, clean student utility: crisp on high-DPI
laptops, calm slate-and-white surfaces, teal for the main actions, and tables that read
well. It should be spacious enough to scan, but dense enough for someone with 50 queued
files and 40 courses. Every current feature keeps working.

## Goals

- Sharp text and icons at any Windows display scaling (the window is blurry at 200% today).
- The visual system from the brief: background `#F1F5F9`, cards `#FFFFFF` / `#F8FAFC`,
  1px `#E2E8F0` borders, 10–12px corners, primary teal `#0F766E` (hover `#115E59`),
  semantic badges, Segoe UI (Variable) with tabular figures.
- A dark theme from the same tokens, plus "Same as Windows".
- The four screens laid out as in the brief (Home, Courses, Queue, Settings), including:
  a course search box, semester counts, a "Skipped" indicator, pill badges for queue
  choices, a format tag on each file, clean "…" truncation with hover detail, a bottom
  action bar on the Queue, and a two-column Settings grid with an About card.
- The window code is split into small classes and files instead of one 1,100-line function.

## Non-goals

- No new runtime dependencies. It stays standard-library Tkinter, so the `.exe` stays small.
- No changes to the sync engine, logins, storage or the generated `index.html`.
- No new features beyond the brief (no sorting by column, no drag and drop).

## Anti-goals (a failure even if it works)

- Any existing behaviour lost: sync and stop, queue decisions, course exclusions, semester
  filters, login/logout, token login, daily schedule, notifications, theme switching,
  activity log, double-click actions.
- Boxy double borders, words clipped mid-way, or controls cut off at 100%–200% scaling.
- The window freezing while it reads the database or talks to the LMS.

## Approach

Considered:

- **A. Web-based window** (pywebview + HTML/CSS). The brief could be matched exactly, but it
  adds a dependency and a WebView2 requirement. *Rejected by the user.*
- **B. Tkinter with hand-drawn components.** *Chosen.* Plain `tk` widgets and `Canvas`
  drawing replace the Sun Valley ttk theme, so every pixel, colour and corner is ours.
- C. CustomTkinter. It has rounded widgets but no table widget, so the tables (the hardest
  part of the brief) would still be ttk Treeview. Rejected.

## Design

### Platform layer
- Declare the process DPI-aware (system-aware, value 1) before Tk starts. Compute
  `scale = fpixels("1i") / 96` and multiply every pixel size (padding, radii, row height,
  window size) by it. Fonts use points, so they scale by themselves. System-aware (not
  per-monitor) so the window keeps a sensible size when moved to a 100% monitor.
- Keep the dark title bar call (DWM) and the app icon.

### Theme (`gui/theme.py`)
- Token dictionaries for light and dark: `bg, card, card_alt, border, border_strong, text,
  muted, faint, accent, accent_hover, accent_text, on_accent`, semantic
  `info/success/warning/danger/violet` (each with fg + soft bg + border), and the category
  colours (Lectures blue, Tutorials green, Assignments amber, Tests violet, Reference
  Books gold, Others slate).
- Fonts: "Segoe UI Variable Text" (fallback "Segoe UI"); Display for the title and metric
  numbers; Semibold weights; "Segoe Fluent Icons" for icons; Cascadia Mono for the log.
- Changing the theme rebuilds the window contents from state, so no widget has to repaint
  itself.

### Components (`gui/widgets.py`)
All drawn on `Canvas` or with plain `tk` widgets, so they look the same in both themes:
- `Card`: a rounded rectangle with a 1px border. Children sit on the card colour.
- `Button`: primary, secondary and ghost variants, an optional icon, and hover, pressed,
  disabled and focus states.
- `Checkbox`: a rounded square with a check glyph, clickable label, space key.
- `Dropdown`: a button showing the value and a chevron. It opens a themed popup list,
  not the native menu, which ignores dark colours on Windows.
- `TextInput`: an Entry inside a rounded border that turns accent on focus. Optional
  leading icon (search) and placeholder.
- `Pill`: a small rounded badge (fg, soft bg).
- `Banner`: a tinted rounded strip with an icon, text and an action link.
- `ProgressBar`: a thin rounded track with a teal fill.
- `Tabs`: text tabs with a 2px teal indicator under the active one.
- `Tooltip`: a delayed hover popup, used for truncated table cells.

### Data table (`gui/table.py`)
One `DataTable` used for Recent uploads, Deadlines, Courses and Queue:
- Canvas-drawn header (muted small caps, a single bottom divider, no boxed headings) and
  rows (row lines only, hover tint, selection tint with accent bar).
- Draws only the visible rows. Smooth mouse-wheel scrolling with a thin themed scrollbar.
- Column spec: key, title, width, stretch, align, and a cell renderer. Renderers: text
  (with ellipsis by measured width), muted text, coloured dot + text, pill, checkbox, file
  name + format tag, and file name + trailing pill.
- Selection: single or extended (Ctrl/Shift click, Ctrl+A), keyboard up/down/Enter/space,
  double-click callback, per-column click callback (the Sync checkbox).
- A tooltip shows the full text when a truncated cell is hovered.
- An empty-state overlay (icon, title, subtitle).

### Screens (`gui/pages/*.py`)
- **Header**: app mark + title on the left. On the right, the account status
  ("b12-heinthuaung · UIT LMS (+1)") and an Accounts dropdown (log in/out per site,
  Settings).
- **Tab row**: Home · Courses · Queue (48) · Settings on the left, the Semester dropdown on
  the right.
- **Home**: sync card ([Sync now] [Stop], a status line and a muted last-sync line, Open in
  browser / Open folder on the right, a thin progress bar along the bottom); amber banner
  "48 files waiting for your OK …" with "Review in Queue"; 4 metric cards (coloured
  tabular count, label, "Last 7 days"; hover lifts the border; the active filter shows an
  accent border); Recent uploads (Type dot, Course, File + format tag, Uploaded; "View all
  uploads"; "Show all types" when filtered; queued files show a "Queued" pill) and
  Upcoming deadlines (When, red if within 3 days and muted if closed; What with a kind
  pill), each with an empty state; footer with "Show activity log" and hints.
- **Courses**: card with title + helper, semester checkboxes with counts ("Semester 1 · 6"),
  Reload / Include all / Exclude all, and a search box (filters by code or name). Table:
  Sync checkbox, Semester, Site, Code, Course. Skipped rows (unticked semester or
  excluded course) are muted with a "Skipped" pill. Footer note.
- **Queue**: card with title + explanation and the table: Choice pill (Ask later = neutral,
  Download = teal/green, Skip = slate), File (ellipsis + tooltip), Why it asks, Source
  (course › week › activity, ellipsis + tooltip), Uploaded, Size (right-aligned, tabular).
  Bottom action bar: Download · Skip · Ask later, a helper note, and a primary
  "Save & download" on the right. Double-click cycles the choice.
- **Settings**: two-column grid of cards (Accounts, Download folder, Automatic sync,
  Notifications, Ask before downloading, Appearance) and a full-width About card. Account
  rows give the status text the space and keep the Log out button its natural width, so it
  is never cut off.
- **Login dialog**: same components (site choice, username, password with show toggle,
  remember checkbox + explanation, error line, "Use a token instead", Cancel, Log in).

### Structure
```
gui/
  app.py        App: window, state, thread queue/pump, actions (sync, login, accounts)
  theme.py      tokens, fonts, DPI scale
  widgets.py    Card, Button, Checkbox, Dropdown, TextInput, Pill, Banner, ProgressBar, Tabs, Tooltip
  table.py      DataTable
  login.py      login dialog
  dashboard.py  (existing) data queries and date formatting
  pages/home.py, courses.py, queue.py, settings.py
```

## Testing
- Unit tests for pure helpers: text ellipsis, format tag, colour mixing, table selection
  logic (click, Ctrl, Shift, select-all) and filtering.
- A smoke test that builds the window against a temporary app home and download folder
  (no logins, login dialog suppressed), switches every tab and both themes, then closes it.
- Screenshot review of all four screens in light and dark mode at 200%, compared with the
  brief, before handing over. A rebuilt `.exe` is checked to launch.

## Left to the builder
Exact spacing values, icon glyph choices, hover timing, the scrollbar look, and how the
log panel opens (inline expanding card below the lower section, as today).
