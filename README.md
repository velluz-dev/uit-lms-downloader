# UIT LMS Downloader

**Version 1.0.0 · Publisher: Hein Thu Aung (), UIT Student**

A small desktop app that runs only on your laptop. It downloads your **lectures, assignments, tutorials and tests** from **lms.uit.edu.mm** (and **lms-archive.uit.edu.mm**), sorts them into folders, and sends a Windows notification when new ones are uploaded:

```
UIT-LMS/
├── Semester 4/
│   ├── CST-4104 Artificial Intelligence/
│   │   ├── Lectures/Chapter 3 Search/Lecture 3.pdf
│   │   ├── Tutorials/Tutorial 2.pdf
│   │   ├── Assignments/Assignment 1 - Search agents/assignment1.pdf
│   │   ├── Tests/Midterm 2026.pdf
│   │   └── Reference Books/AIMA 4th edition.pdf   ← only after you say yes
│   └── CST-4105 Enterprise Applications Development using Java/
├── Semester 3/             ← old semesters (from LMS Archive) sit next to the new ones
├── Other courses/          ← codes without a semester digit, e.g. E-1101
└── index.html              ← upload times, assignment due dates, quiz times, reference-book sources
```

## Setup (Windows, one time)

1. Install Python 3.10 or newer from python.org. During setup, tick **"Add python.exe to PATH"**.
2. Put this folder anywhere, for example `C:\Users\<you>\SCRAPE\uitlms`.
3. Open the **scripts** folder and double-click **build-exe.bat**. It takes about a minute and creates **UIT LMS Downloader.exe** in the main project folder.
4. Double-click **UIT LMS Downloader.exe**. You can move it anywhere, pin it to the taskbar, or right-click it → *Send to → Desktop (create shortcut)*. Once it's built, the .exe doesn't need Python.

If you'd rather not build the .exe, **scripts\run.bat** runs the same app straight from Python.

Windows SmartScreen may warn that the .exe is "unrecognized", because you built it yourself and it isn't signed. Click *More info → Run anyway*.

## Using it

The app uses the **UIT logo colours** (teal on calm slate and white), stays sharp at any Windows display scaling, and follows Windows' light or dark mode. You can change this under Settings → Appearance. It has four tabs:

- **First start:** a login window opens. Enter your LMS username (the same one you use on lms.uit.edu.mm, e.g. `b12-yourname`) and password, keep **Remember password** ticked, and click **Log in**. To get old semesters, use **Accounts ▾ → LMS Archive: log in**.
- **Home:**
  - **Sync now** downloads everything new. The line next to it shows the file being downloaded.
  - **Open in browser** opens the full index page, and **Open folder** opens your download folder.
  - Cards show how many **Lectures / Tutorials / Assignments / Tests** were uploaded in the **last 7 days**. Click a card to filter.
  - **Recent uploads**: double-click a file to open it. **View all uploads** opens the full list.
  - **Upcoming deadlines**: assignments and quizzes, with red meaning due within 3 days. Double-click one to open it on the LMS.
  - **Semester ▾** (top right) shows a single semester.
  - **Show activity log** displays the details.
- **Courses:** tick the **semesters** you want. The semester is the first digit of the course code: CST-**1**401 = Semester 1, CS-**1**024 = Semester 1, CST-**4**105 = Semester 4. Other codes (e.g. E-1101) count as **Other**. Unticked semesters are greyed out and skipped. When a new semester shows up on the LMS (say Semester 5), it is ticked and synced automatically. Click a course's ☑ box to include or exclude just that course.
- **Queue:** big zips, .exe files and reference books waiting for your OK, with where each came from. Select rows, click **Download** or **Skip**, then **Save & download**.
- **Settings:**
  - Accounts
  - Download folder (default `Documents\UIT-LMS`)
  - Automatic daily sync. This creates a Windows Task Scheduler task. If you move the .exe, click **Save schedule** again.
  - Notifications, with **Send test notification**
  - Size limits for asking
  - Appearance
  - About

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
- The app never contacts anything except the two UIT LMS sites. Download links never include the token when they're saved or displayed.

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

After a sync, the app switches to the **Queue** tab. It shows each file's **source** (course › week › LMS activity), upload time, size and why it's asking. Double-click a row to switch it between **Download / Skip / Ask later**, then click **Save & download**. The app remembers each choice, so it won't ask about the same file again. To change your mind later, open the **Queue** tab.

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

Every file is saved as **`Semester N\Course\Type\Topic\file`**:

- **Semester** comes from the course code (CST-**4**104 → Semester 4). Courses from
  lms.uit.edu.mm and the LMS Archive share the same semester folders.
- **Course** is the short code and name, e.g. `CST-4104 Artificial Intelligence`, even when the
  LMS name is longer or has tags like `2026S2D` or `SEM-II`.
- **Type** is one of Lectures, Tutorials, Assignments, Tests, Reference Books, Others.
- **Topic** is the LMS section name ("07 Relations"). It is left out when the section name
  only repeats the type, like "02 Tutorials" or "Lecture Slides".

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

If you used the app before this update, a blue bar on **Home** offers to move your existing files into the
new folders. Click **Reorganize** (or **Not now**). It moves files only inside your download
folder, never deletes anything, and writes every move to `UIT-LMS\.uitlms\reorganize-log.txt`.
You can stop it any time and click **Reorganize** again later to finish.

## Files the app creates

- `%APPDATA%\uitlms\config.json`: settings (no password, no token)
- `%APPDATA%\uitlms\auto-sync.log`: what the daily task did
- `UIT-LMS\.uitlms\state.db`: hidden database of what's been downloaded (deleting it makes the next sync re-check everything)
- `UIT-LMS\.uitlms\sync-log.txt`: history of every sync
- `UIT-LMS\.uitlms\reorganize-log.txt`: every file moved to the new folders

## Command line (optional)

```
python main.py             # open the window
python main.py --sync      # sync in the console using the saved login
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

## If login fails

- **"Wrong LMS username or password"**: use the same login you use on the LMS website.
- **"The LMS refused app logins"**: UIT has turned off the mobile-app login. On the LMS website, open *Profile → Preferences → Security keys*. If a *Moodle mobile web service* key is listed, copy it and use **Use token instead**.

Use this only for your own account and courses. It downloads at a normal pace, one file at a time.

## License

MIT License, © 2026 Hein Thu Aung. You may use, change and share this app freely, as long as the copyright notice and the [LICENSE](LICENSE) text stay with it. It comes with no warranty.

---

UIT LMS Downloader 1.0.0 · Published by **Hein Thu Aung ()**, UIT Student.
