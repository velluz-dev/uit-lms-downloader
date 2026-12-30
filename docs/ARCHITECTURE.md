# Architecture

UIT LMS Downloader is a single-user desktop app. It talks to the UIT Moodle sites
through Moodle's mobile web-service API, saves course files into a local folder,
and keeps track of what it has downloaded in a SQLite database next to those files.
It runs on the user's own computer only: it has no server and sends no telemetry.
The exe also asks GitHub once a day for the latest release and, when the student agrees,
replaces itself with the verified new exe (`updater.py`).

## Layers

Each module has one job. Imports only point downward in this diagram, so lower
layers never depend on the window or the sync engine.

```mermaid
flowchart TD
    main["main.py (launcher)"] --> cli
    cli --> gui_app["gui/app.py"]
    cli --> autosync
    cli --> sync
    gui_app --> gui_dash["gui/dashboard.py"]
    gui_app --> autosync
    autosync --> sync
    gui_app --> sync
    gui_app --> pending
    gui_app --> scheduler
    gui_app --> updater
    gui_app --> reorganize
    reorganize --> classify
    reorganize --> db
    sync --> classify
    classify --> reader
    classify --> layout
    sync --> layout
    layout --> naming
    sync --> moodle
    updater --> moodle
    sync --> index_page
    sync --> notifications
    sync --> lock
    gui_app --> lock
    sync --> runs
    autosync --> runs
    index_page --> runs
    gui_dash --> runs
    pending --> index_page
    moodle --> credentials
    sync --> db
    pending --> db
    gui_dash --> db
    moodle --> config
    credentials --> config
    index_page --> naming
    sync --> naming
    lock --> constants
    config --> constants
    db --> constants
```

| Layer | Modules | What they do |
|---|---|---|
| Entry | `main.py`, `cli.py`, `__main__.py` | Parse `--sync` / `--auto`, otherwise open the window |
| Interface | `gui/app.py`, `gui/pages/`, `gui/login.py`, `gui/table.py`, `gui/widgets.py`, `gui/theme.py`, `gui/dashboard.py` | Tkinter window: `App` (state, threads, actions), one class per tab, hand-drawn components and data table, design tokens and DPI scaling, dashboard queries |
| Application | `sync.py`, `autosync.py`, `reorganize.py`, `pending.py`, `scheduler.py`, `notifications.py`, `index_page.py` | Sync engine, the patient daily check and when a check is due, one-time move of old downloads into the new folders, approval queue, the task in Windows Task Scheduler, toasts, `index.html` |
| Sorting | `classify.py`, `reader.py`, `layout.py`, `semesters.py` | Pick a file's type offline (content, short names, keywords, section, majority); read the first pages of PDF / PowerPoint / Word; work out each course's semester from upload dates; build `UIT_lms|Archive/Semester N/CODE/Type/Topic/file` paths under the Windows length limit |
| Integration | `moodle.py`, `credentials.py` | HTTPS calls to Moodle; tokens in the OS keychain; DPAPI-encrypted password |
| Storage | `db.py`, `runs.py`, `lock.py`, `config.py` | SQLite state per download folder; how each check went; one sync or move at a time per folder; settings in `%APPDATA%\uitlms\config.json` |
| Foundation | `constants.py`, `paths.py`, `naming.py` | Names, sites, file types; bundled asset paths; folder naming and categories |

## How a sync runs

`Syncer.run()` in `sync.py` does the same thing whether the window, `--sync` or the
daily `--auto` task started it. It holds the folder's lock (`lock.py`) from start to end. If
something else holds it, a sync the student started waits for its turn; one the app started by
itself steps aside.

1. **Index local files.** Hash what's already in the download folder, so files the
   user downloaded by hand are recognised as duplicates.
2. **Log in.** For each site with a saved login, `moodle.connect()` loads the token from
   the keychain. If the token has expired and a password is remembered, it logs in
   again and saves the new token.
3. **Collect.** Read enrolled courses (`core_enrol_get_users_courses`) on every site. In
   layout 3, `_plan_terms()` then gives each course without a stored semester one, from its
   files' upload times and UIT's November/June terms (`semesters.py`), and remembers when
   the account was first used (`core_user_get_users_by_field`, `accounts` table); on the very
   first sync that means reading every course on both sites before numbering them together.
   Then drop courses
   excluded by semester or by hand, and read each course's contents, assignments and
   quizzes (`core_course_get_contents`, `mod_assign_get_assignments`,
   `mod_quiz_get_quizzes_by_courses`).
4. **Decide each file.** Programs, big archives and reference books go to the approval
   queue (`asks` table) instead of being downloaded. Everything else gets a folder:
   `layout.course_dir3()` gives `UIT_lms/Semester N/CODE` (layout 2: `Semester N/CODE Name`), and after download
   `classify.classify()` reads the first pages (`reader.read_doc()`) and picks Lectures /
   Tutorials / Assignments / Tests / Reference Books / Others. Unsure files follow the
   majority of their section (`apply_majority()`), a type the user picked with right-click
   always wins, and `layout.target_rel()` builds the path. The choice is stored in the
   `sorting` table. Downloads from older versions (setting `layout` = 1 or 2) keep their old
   paths until the user runs **Reorganize**, which `reorganize.py` does in two steps:
   `plan_moves()` (numbers the semesters, reuses stored sort decisions, otherwise
   read-only) and `apply_moves()` (move, update the database file by file, log to
   `reorganize-log.txt`). The same two steps move a course after its semester is changed.
5. **Download.** Each file is written to `.uitlms/tmp/*.part`, hashed, then moved into
   place. A file whose hash already exists is recorded as a duplicate and not saved
   twice. One failed file never stops the sync.
6. **Finish.** Record the run, rebuild `index.html`, append to `sync-log.txt`, and show
   a Windows notification summarising what's new.

The window runs syncs on a worker thread and passes progress and log lines back to
the Tk main loop through a `queue.Queue`.

### When a site can't be read

`moodle.py` raises `SiteUnreachable` when a site can't be used right now: no connection, a
timeout, a certificate that doesn't fit, a server error, maintenance, or an answer that isn't
JSON (such as a Wi-Fi login page). After any other failure the sync asks the site one more
question. If it still answers, only that course or file is skipped; if not, the sync stops there
and keeps what it has. While the main site is away, a check the app started by itself doesn't read
the other site either, because it will be tried again.

A check is **good** when the main site was read to the end: UIT LMS, or LMS Archive for a student
who only uses that one. `runs.py` stores that as `ok`, with a list of `[site, kind, text]`
problems. The kinds are `offline`, `login` (the student has to log in again) and `error`. Home's
yellow bar shows the newest check that wasn't good, and "Last sync" the newest one that was.

## How the daily check waits

A laptop that has just woken up is often offline for a minute. So `autosync.run_daily()`
(`--auto`) doesn't give up:

1. Nothing to do if a check has finished since the time it was due. One that failed as `offline`
   doesn't count.
2. Ask whether the main site answers (`moodle.reachable()`, one small request). If it doesn't,
   record the failure once and wait: every 15 seconds for 3 minutes, then 1, 2 and 5 minutes, then
   every 10. After the laptop has slept, the short waits start again.
3. When it answers, sync once. If the connection is lost halfway, go back to waiting.
4. Stop after 22 hours of waiting, when the student turns the daily sync off, or when the exe was
   updated or moved meanwhile: it loads some of its code late, from its own file. For the same
   reason **Update now** waits until a running sync has finished.

`scheduler.py` makes the task from XML, because `schtasks /SC DAILY` can't set what a laptop needs.
The task may start and stay running on battery, starts late when the time was missed, and starts
again every 4 hours for the rest of the day, in case the laptop was restarted while a check was
waiting. A check that's already done ends at once. The exe makes the task again when it opens if
an older version made it, or if the exe it points to is gone (setting `auto_task`).

The window looks for new files when it opens (`App.open_check`) if the last check is over an hour
old or was `offline`, and while the LMS is away it tries again with the same waits. It never does
the very first sync by itself. Every 30 seconds it also looks whether the daily check has finished,
and then refreshes Home and the Queue.

## Data the app keeps

| Where | What |
|---|---|
| Windows Credential Manager (`uitlms-downloader`) | Moodle token per site |
| `%LOCALAPPDATA%\uitlms\password-<site>.dpapi` | Optional remembered password, DPAPI-encrypted for this Windows user |
| `%APPDATA%\uitlms\config.json` | Settings: folder, semesters, size limits, categories, folder layout version, what the daily task was made with |
| `%APPDATA%\uitlms\auto-sync.log` | What the daily check did |
| `<download folder>\.uitlms\state.db` | Tables `files`, `local_hashes`, `assignments`, `tests`, `links`, `asks`, `runs` (each check: what it found, whether it was good, and problems), `courses` (LMS names and start date per course), `sorting` (each file's type, why, and whether the app was sure), `course_terms` (each course's semester, and whether the app or the user set it), `course_dirs` (layout 2 course folders) |
| `<download folder>\.uitlms\sync.lock` | Locked while something syncs or moves files; Windows frees it if the app crashes |
| `<download folder>\.uitlms\reorganize-log.txt` | Every file the one-time reorganize moved |
| `<download folder>\index.html` | Generated overview page |

## Security choices

- Only HTTPS URLs are accepted (`moodle._check_https`); certificates are verified
  against the Windows certificate store through `truststore`.
- The password is sent only to `/login/token.php` and is never logged or written in
  plain text. Tokens are stripped from any URL that gets saved or shown (`clean_url`), and
  network errors never repeat the address they were for.
- Executable and script file types (`EXEC_EXTS`) are never downloaded without the
  user's OK.
- `subprocess` calls use argument lists, never `shell=True`.

## Packaging

`scripts/build-exe.bat` runs PyInstaller on `main.py` with `--paths src` and bundles
`src/uitlms/assets/` as `assets/`. `paths.resource_dir()` finds the assets both in a
source checkout and inside the one-file `.exe`. The daily scheduled task runs the
`.exe` with `--auto`, or `pythonw main.py --auto` when the app runs from Python.

## Tests

`python -m pytest` runs the tests in `tests/`: naming and category rules, notification
text, the index page, the approval queue round trip, and a check that the assets are
where the app expects them. `tests/gui/` builds the real window against a temporary
folder: every tab, theme switching during a sync, the queue choices, course filters, the
login form, and a check that no button is cut off at 100% and 200% scaling.

Syncs, the daily check and the window's own checks run against a small fake Moodle on 127.0.0.1
(`tests/fake_lms.py`). It can hang up, answer 503, show a maintenance or Wi-Fi login page, expire
the login or fail on one course or file. Nothing in the tests contacts the real sites.

To try the app by hand without the real LMS, run `python tests/fake_lms.py 8123` and start the app
with these variables set:

- `UITLMS_URL_LMS` and `UITLMS_URL_ARCHIVE`: `http://127.0.0.1:8123`
- `UITLMS_HOME` and `UITLMS_SECRET_DIR`: an empty folder, for settings and logins
- `UITLMS_TASK`: another name for the daily task, so your real one isn't touched
