# UIT LMS Downloader

**Publisher: Hein Thu Aung, UIT Student**

A small desktop app that runs only on your laptop. It downloads your **lectures, assignments, tutorials and tests** from **lms.uit.edu.mm** (and **lms-archive.uit.edu.mm**), sorts them into folders, and sends a Windows notification when new ones are uploaded:

```
UIT-LMS/
├── UIT_lms/                ← lms.uit.edu.mm
│   └── Semester 5/         ← your own semester, worked out from upload dates
│       ├── CST-3115/
│       │   ├── Lecture/Chapter 3 Search/Lecture 3.pdf
│       │   ├── Tuto/Tutorial 2.pdf
│       │   ├── Assignment/Assignment 1 - Search agents/assignment1.pdf
│       │   ├── Test/Midterm 2026.pdf
│       │   ├── Ref_book/AIMA 4th edition.pdf   ← only after you say yes
│       │   └── other/
│       └── CST-3201/
├── Archive/                ← lms-archive.uit.edu.mm: your earlier semesters
│   ├── Semester 1/ … Semester 4/
└── index.html              ← upload times, assignment due dates, quiz times, reference-book sources
```

## Setup (Windows, one time)

**Easiest:** download **UIT-LMS-Downloader.exe** from the latest
[release](https://github.com/velluz-dev/uit-lms-downloader/releases/latest) and double-click it.
Nothing else is needed.

**Updates:** once a day the exe asks GitHub whether a newer version is out. If there is one, the
Home tab offers **Update now**: the app downloads the new exe, checks it against the release's
`SHA256SUMS.txt`, replaces itself and restarts. Nothing about you is sent, and you can turn the
check off in **Settings → About**.

To build it yourself instead:

1. Install Python 3.10 or newer from python.org. During setup, tick **"Add python.exe to PATH"**.
2. Put this folder anywhere, for example `C:\Users\<you>\SCRAPE\uitlms`.
3. Open the **scripts** folder and double-click **build-exe.bat**. It takes about a minute and creates **UIT LMS Downloader.exe** in the main project folder.
4. Double-click **UIT LMS Downloader.exe**. You can move it anywhere, pin it to the taskbar, or right-click it → *Send to → Desktop (create shortcut)*. Once it's built, the .exe doesn't need Python.

If you'd rather not build the .exe, **scripts\run.bat** runs the same app straight from Python.

Windows SmartScreen may warn that the .exe is "unrecognized", because it isn't signed. Click *More info → Run anyway*.

## Using it

The app uses the **UIT logo colours** (teal on calm slate and white), stays sharp at any Windows display scaling, and follows Windows' light or dark mode. You can change this under Settings → Appearance. It has four tabs:

- **First start:** a login window opens. Enter your LMS username (the same one you use on lms.uit.edu.mm, e.g. `b12-yourname`) and password, keep **Remember password** ticked, and click **Log in**. To get old semesters, use **Accounts ▾ → LMS Archive: log in**.
- **Home:**
  - **Sync now** downloads everything new. The line next to it shows the file being downloaded.
  - A **yellow bar** appears when the last check didn't work, and says why (see [Daily sync](#daily-sync)).
  - **Open in browser** opens the full index page, and **Open folder** opens your download folder.
  - Cards show how many **Lectures / Tutorials / Assignments / Tests** were uploaded in the **last 7 days**. Click a card to filter.
  - **Recent uploads**: double-click a file to open it. **View all uploads** opens the full list.
  - **Upcoming deadlines**: assignments and quizzes, with red meaning due within 3 days. Double-click one to open it on the LMS.
  - **Semester ▾** (top right) shows a single semester.
  - **Show activity log** displays the details.
- **Courses:** tick the **semesters** you want. A course's semester is *your* semester when you took it, worked out from when its files were uploaded (see [Semesters](#semesters)). Unticked semesters are greyed out and skipped. When a new semester shows up (say Semester 6), it is ticked and synced automatically. Click a course's ☑ box to include or exclude just that course. Right-click a course → **Set semester…** if the app got it wrong.
- **Queue:** big zips, .exe files and reference books waiting for your OK, with where each came from. Click a file's choice to switch it between **Download**, **Skip** and **Ask later**, then click **Save choices** (see below).
- **Settings:**
  - Accounts
  - Download folder (default `Documents\UIT-LMS`)
  - Automatic sync: once a day, and when you open the app (see [Daily sync](#daily-sync))
  - Notifications, with **Send test notification**
  - Size limits for asking
  - Appearance
  - Semesters: the semester you're in now, and the semesters the app found (which courses, roughly when)
  - About

## Daily sync

Under **Settings → Automatic sync**, tick **Sync every day at**, type a time such as `20:00` and
click **Save schedule**. Windows then starts a check every day, even when the app is closed:

- **No internet yet?** It waits and keeps trying until the LMS answers, then syncs once. While it
  waits, it only asks whether the site is there.
- **On battery?** It runs anyway, and unplugging the charger doesn't stop it.
- **Laptop asleep or off at that time?** Windows starts the check after you turn it on again,
  about 10 minutes later.

Opening the app also looks for new files if the last check is more than an hour old. To turn that
off, untick **Check for new files when I open the app**. Your very first sync is always yours to
start.

When a check doesn't work, **Home** shows a yellow bar:

| It says | What to do |
|---|---|
| Couldn't reach UIT LMS | Nothing: the app keeps trying while it's open. **Try again** checks right away |
| UIT LMS needs you to log in again | Click **Log in**. New files aren't downloading until you do |
| The last check stopped with an error | Click **Try again**. **Show activity log** says more |

**Last sync** always means the last check that worked.

Two syncs never run at the same time. If you click **Sync now** while the daily one is working,
yours starts right after it.

If you move or rename the .exe, open it once from its new place, so the daily sync finds it.

## How your password is protected

- When you click **Log in**, the password goes **only** to `https://lms.uit.edu.mm/login/token.php`, the same login the official Moodle mobile app uses. The box clears right away.
- Moodle returns a **token**, which is stored in **Windows Credential Manager** (*Windows Credentials → uitlms-downloader*).
- **Remember password** (ticked by default) also saves the password, **encrypted with Windows DPAPI**, the same protection Edge and Chrome use for saved passwords:
  - The encryption key is tied to **your Windows account on this PC**. Copied to another computer, or opened under another Windows user, the file can't be decrypted.
  - It's kept at `%LOCALAPPDATA%\uitlms\password-lms.dpapi`, a local folder that's never synced to OneDrive or other PCs. The password never appears in plain text in any file, log or config.
  - It's used only when the token expires, to log in again automatically so the daily auto-sync keeps working without you.
  - If the LMS rejects it (for example after you change your password), the app **deletes it immediately** and asks you to log in again, so it never retries a wrong password and risks locking your account.
  - Like browser-saved passwords, DPAPI doesn't protect against malware running as your own Windows user. For maximum safety, untick *Remember password*; you'll then have to type it again whenever the token expires.
- **Log out of this site** deletes both the token and the remembered password.
- The app talks only to the two UIT LMS sites, and to GitHub to look for a newer version (you can turn that off). Download links never include the token when they're saved or displayed.

## How overlaps are handled

| Situation | What happens |
|---|---|
| Same content already in your folder (any name, even a copy you downloaded by hand) | Not downloaded again. `index.html` shows "Duplicate: same as …" |
| The same file is posted in two courses | Kept once. The second one is listed as a duplicate |
| A teacher re-uploads a changed file | The new version replaces your copy. Marked "Updated by teacher" |
| Nothing changed since the last sync | Not downloaded again (it checks the LMS's size and timestamp first) |
| A file is bigger than 300 MB (e.g. lecture videos) | Asks you first (see below) |

Duplicates are detected by content (SHA-256 hash), not by name.

## Files it asks about before downloading

These are **never** downloaded automatically:

| File | Why |
|---|---|
| `.exe`, `.msi`, `.bat`, `.jar`, `.apk` and other program files | They can run code on your PC |
| Reference books (names with *reference, textbook, book, ebook*) | Usually big, and you may already have them |
| zip / rar / 7z bigger than **30 MB** (e.g. tutorial starter code, lecture-video zips) | Big downloads |
| Any file bigger than **300 MB** | Big downloads |

After a sync you started, the app switches to the **Queue** tab. It shows each file's **source** (course › week › LMS activity), upload time, size and why it's asking. For each file, pick:

- **Download**: get it on this PC.
- **Skip**: don't download it. You can change this in the Queue later.
- **Ask later**: keep it in the Queue and decide another time.

Click a file's choice to change it. To change many at once, select rows (Ctrl+click, Shift+click or Ctrl+A) and use the buttons at the bottom; with nothing selected they say "… all" and change every row. Changed rows are marked **Not saved** until you click **Save choices**, which first shows what will happen (how many files download and how big they are, how many are skipped, how many stay for later) and asks you to confirm. The app remembers each choice, so it won't ask about the same file again.

With daily auto-sync, these files wait, and a notification tells you how many need your OK.

## Notifications

After each sync (including the daily auto-sync), Windows shows:

- **Tutorials get their own notification**, e.g. *"New tutorial on UIT LMS (1) — CST-4105: tuto2.pdf"*.
- A second notification summarizes the rest, e.g. *"1 lecture · 1 new assignment · 1 new test/quiz"*, plus how many files are waiting for your OK.

If nothing appears, check *Windows Settings → System → Notifications* and make sure Focus / Do not disturb is off. Notifications appear under **Windows PowerShell** in that list.

## Upload times

- `index.html` lists, for every file, the time it was **uploaded** and **last changed** on the LMS. You can sort, search and filter by Lectures / Tutorials / Assignments.
- Each downloaded file's **Date modified** in Explorer is set to its LMS upload time, so sorting by date in Explorer works too.
- The **Assignments** table shows open and due dates, with **Due soon** highlighted when a deadline is less than 3 days away.
- The **Tests & quizzes** table shows Moodle quiz open and close times and the time limit.
- The **Reference books & links** table lists every web link teachers posted (reference books first), with the course and week it came from.

## Where files go

Every file is saved as **`Site\Semester N\Course\Type\Topic\file`**:

- **Site** is `UIT_lms` (lms.uit.edu.mm) or `Archive` (the LMS Archive).
- **Semester** is your own semester number (see below), or `Other` if it isn't known yet.
- **Course** is just the course code, e.g. `CST-3115`. A course without a code uses its
  short name. Each course has one folder per site, and it doesn't change between syncs.
- **Type** is `Lecture`, `Tuto`, `Assignment`, `Test`, `Ref_book` or `other`. (The app,
  `index.html` and the filters still call them Lectures, Tutorials, and so on.)
- **Topic** is the LMS section name ("07 Relations"). It is left out when the section name
  only repeats the type, like "02 Tutorials" or "Lecture Slides".
- A teacher's **Moodle folder** keeps its own folder inside the type folder.
- Paths stay under 235 characters: a long topic is shortened first, then the Moodle folder
  name, then the file name. The course folder is never shortened.

## Semesters

The first digit of a course code is the **year**, not your semester: CST-3115 is a year-3
course, but for you it's Semester 5. And teachers reuse course pages every year. So the app
works out each course's semester from **when its files were uploaded**:

- A course's time is when most of its recent files were uploaded. A single file uploaded long
  after the rest, or old files left on a reused page, don't count. If the LMS gives the course
  a later start date, that wins.
- UIT's year has two terms: one starts on **1 November** (runs to about March) and one on
  **1 June** (runs to about September). Every term is one semester, so a course's term says
  how many semesters after your first one it is. A term with no courses saved still counts.
- Your Semester 1 is the November term found from, in this order: your *I'm in semester*
  setting; a year/term tag in the course names (`2026-2027-T1-Y3-…` is Year 3, Term 1 =
  Semester 5); when your LMS account was first used; your oldest course.
- Once a course has a semester, it keeps it, and new courses are counted from it.
- On the very first sync the app reads every course on both sites first, so it can number
  them all together. That sync takes a little longer.

To correct it:

- **Settings → Semesters → I'm in semester**: type your current semester and click **Save**.
  Every course is renumbered to match, and its folder moves.
- **Courses tab → right-click a course → Set semester…** fixes one course. Your choice always
  wins, and its files move right away.

## How files are sorted into Lectures / Assignments / Tutorials / Tests

The app reads the **first pages** of each PDF, PowerPoint and Word file on your laptop
(nothing is sent anywhere) and decides in this order:

1. Files attached to an LMS assignment → **Assignments**
2. What the file says: a title line like *Tutorial 2* or *Midterm Examination*, or a long book
   with an ISBN → **Reference Books**
3. Short file names: *T1, Lab3, HW2, A1, Q1, L5, Lec5, Lect 4-3, Ch3*
4. A type word in the file name, then the LMS activity name (keywords below)
5. A section named after one type, like "02 Tutorials"
6. Answer and solution files → **Tutorials**
7. Slide decks, and PDFs inside a topic section → **Lectures**
8. Anything else → **Others**

When the app isn't sure about a file, it gives it the type most files in the same section
have. Keywords for step 4:

- **Assignments**: *assignment, homework, hw, project*
- **Tests**: *test, quiz, exam, midterm, mock, past paper, question paper*
- **Tutorials**: *tutorial, tuto, tut, lab, exercise, practical, worksheet, practice*
- **Reference Books**: *reference, textbook, book, ebook* (always asks first)
- **Lectures**: *lecture, lec, chapter, ch, slide, notes, lesson, unit*

To change the keywords, edit `categories` in `%APPDATA%\uitlms\config.json`.

## Fixing a wrong type

On **Home**, right-click a file in **Recent uploads** and pick the right type. The file moves to
that folder at once, and the app remembers your choice, so later syncs never move it back.

## Moving files saved by an older version

If you used the app before this update, a blue bar on **Home** asks: *"New folder layout: move
your N files into UIT_lms / Archive > Semester > course folders?"* Click **Reorganize** (or
**Not now**; until you say yes, new files keep going into the old folders).

- It works out every course's semester from what's already in its database, then moves files
  only inside your download folder. Files you added yourself are never touched, nothing is
  deleted. Empty folders left in a course's old folder are removed, including ones that
  never held a file (for example from videos you declined); a folder with anything in it stays.
- Every move is written to `UIT-LMS\.uitlms\reorganize-log.txt`.
- A file that's open in another program is skipped and moved next time.
- You can stop it any time and click **Reorganize** again later to finish.
- Your semester ticks on the Courses tab start over afterwards, because the old numbers came
  from course codes and meant something else.

## Files the app creates

- `%APPDATA%\uitlms\config.json`: settings (no password, no token)
- `%APPDATA%\uitlms\auto-sync.log`: what the daily sync did
- `UIT-LMS\.uitlms\state.db`: hidden database of what's been downloaded (deleting it makes the next sync re-check everything)
- `UIT-LMS\.uitlms\sync-log.txt`: history of every sync
- `UIT-LMS\.uitlms\sync.lock`: an empty file that keeps two syncs from running at the same time
- `UIT-LMS\.uitlms\reorganize-log.txt`: every file moved to the new folders

## Command line (optional)

```
python main.py             # open the window
python main.py --sync      # sync in the console using the saved login
python main.py --auto      # what the daily sync runs: waits for the LMS, then syncs once
```

## For developers

```
uit-lms-downloader/
├── main.py                 launcher (the .exe and the daily task start here)
├── src/uitlms/             the app, one module per job
│   ├── gui/                desktop window
│   └── assets/             theme and icon, bundled into the .exe
├── tests/                  pytest tests
├── scripts/                build-exe.bat, run.bat
├── packaging/              Windows file details for the .exe
├── tools/                  theme and icon generators
└── docs/                   architecture notes
```

```
pip install -e ".[dev]"     # install the app (as the `uitlms` command) and pytest
python -m pytest            # run the tests
```

How the parts fit together: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

To publish a release, set the same version in `pyproject.toml`, `src/uitlms/constants.py` and
`packaging/version_info.txt`, then push a tag such as `v1.0.1`. The **Release** workflow runs
the tests, builds the .exe and the Python packages, and attaches them to a GitHub release.

## If login fails

- **"Wrong LMS username or password"**: use the same login you use on the LMS website.
- **"The LMS refused app logins"**: UIT has turned off the mobile-app login. On the LMS website, open *Profile → Preferences → Security keys*. If a *Moodle mobile web service* key is listed, copy it and use **Use token instead**.

Use this only for your own account and courses. It downloads at a normal pace, one file at a time.

## License

MIT License, © 2026 Hein Thu Aung. You may use, change and share this app freely, as long as the copyright notice and the [LICENSE](LICENSE) text stay with it. It comes with no warranty.

---

UIT LMS Downloader · Published by **Hein Thu Aung**, UIT Student.
