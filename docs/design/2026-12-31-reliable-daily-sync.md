# A daily sync you can trust

## Why

On one laptop the daily sync worked on 5 of the 14 days from 17 to 30 December 2026:

- **4 days failed.** The task started 5 to 12 seconds after the laptop woke up, but by
  Windows' own log the internet came back only after 17 to 61 seconds. The app tried once,
  gave up and recorded "0 new", so Home looked like a quiet day.
- **5 days never started.** The laptop was on battery (3 days) or asleep (2 days).
  `schtasks /SC DAILY` makes a task that doesn't start on battery, stops when the charger
  is unplugged, and doesn't make up for a missed start.

Every student's task is made the same way, so theirs fail the same way.

## Goals

- The day's check happens as soon as the laptop is awake and online, on battery too.
- When the LMS couldn't be read, the app says so. It never shows up as "0 new".
- Opening the app checks for new files.
- Two syncs, or a sync and a folder move, never work on the same folder at once.
- Students who already have the daily sync get all this by updating the app.

## Non-goals

The new look (1.1), notifications under the app's own name (1.2), waking a sleeping laptop,
more than one background check a day, allowing only one window.

## Anti-goals (a failure even if it works)

- Bothering the LMS: while it waits, the app only asks whether the site answers.
- Slowing the laptop down with an exe that starts every few minutes.
- Nagging: no notification for a day without internet.
- Downloads that start by themselves for a student who has never synced, or who turned the
  checks off.

## Approaches considered

| | How | Trade-off |
|---|---|---|
| **A. One patient check (chosen)** | The task starts one process that waits for the LMS, then syncs once. A repeat every 4 hours covers a restart while it was waiting | Quiet on good days. While offline, one idle process stays in memory |
| B. Start the exe every few minutes | Each start tries once | Simplest, but the one-file exe unpacks itself on every start, all day, even after a good check |
| C. Start when Windows reports a network | "Network connected" event as the trigger | The event fires many times a day, and before the internet really works |

## Design

### Is the LMS there?

- `moodle.reachable(site)` sends one short request (the real sites answer it with 141 bytes in
  about half a second). Any answer below status 500 counts.
- `SiteUnreachable` is raised when the site can't be used right now: no connection, a
  timeout, a certificate that doesn't fit (Wi-Fi login pages), a server error (5xx),
  maintenance, or an answer that isn't JSON. The existing messages stay.
- A failed download no longer repeats the file's address in the log, because that address
  carries the login token.

### What a sync records

- The **main site** is UIT LMS, or LMS Archive for a student who only uses that one.
- A check is **complete** when the main site was read to the end. The run's summary gets
  `ok` (complete or not) and `problems`, a list of `[site, kind, text]`:

  | Kind | Meaning | Tried again |
  |---|---|---|
  | `offline` | the site couldn't be used | as soon as it answers |
  | `login` | the login expired and no password is remembered | after logging in |
  | `error` | anything else | at the next check |

- While the main site is away, a check the app started doesn't read the other one either, or
  every new try would read all of LMS Archive again. **Sync now** still gets what there is.
- If no site could be read, the sync logs why instead of "Done: 0 new", and leaves
  `index.html` alone. Failures in a row share one row in `runs`.
- If the connection is lost halfway, files already saved are kept and announced, the sync
  stops, and the check counts as `offline`. One course or file that fails while the site still
  answers doesn't stop anything: the rest is synced and the check is complete, as before.
- A sync the student stopped counts as complete, so it isn't restarted behind their back.
- Older rows have no `ok`. One that counted nothing is ignored, because nothing was read.

### The daily check (`--auto`, `autosync.py`)

1. If the check due since the last scheduled time is done, exit without writing to the log.
   Done means: a sync finished since then, unless it failed as `offline`.
2. Ask whether the main site answers. If not, record the failure once and wait: every
   15 seconds for the first 3 minutes, then 1, 2, 5 and from then on every 10 minutes. After
   the laptop slept, the short waits start over.
3. When it answers, sync. If the connection is lost, go back to waiting.
4. Stop after 22 hours of waiting (time asleep doesn't count), when the student turns the
   daily sync off, or when the exe was updated or moved meanwhile. An exe loads some of its code
   late, from its own file, so an old one must not go on. For the same reason an update waits
   until a running sync has finished.

Settings are read again before every try. An expired login shows one notification a day.
Started by hand while the daily sync is off, `--auto` checks every time, as before.

Replayed against the four failed mornings with slower and faster networks, these waits worked
in 95 of 96 cases.

### The scheduled task

- Made from XML (`schtasks /Create /XML`), which a normal account may do. Same name, same
  time, once a day, plus: may start and keep running on battery, starts late if the time was
  missed, repeats every 4 hours for 16 hours, never two at once, never wakes the laptop.
- The exe remakes the task when it opens if an older version made it, or if the exe the task
  points to is no longer there (moved or renamed). If that exe still exists, another copy
  opened from a USB stick or a download folder leaves the task alone. What was registered last
  is kept in the setting `auto_task`. Running from Python never remakes it by itself.

### The window

- **On opening:** checks for new files if the last attempt is over an hour old or was
  `offline`. Never as the very first sync. It doesn't switch tabs. Settings gets
  **Check for new files when I open the app** (`sync_on_open`, on by default).
- **When the last check failed**, Home shows a yellow bar until one is complete:
  - `offline`: "Couldn't reach UIT LMS. Last good check: Today 14:00. The app keeps trying by
    itself." While the window is open it does, with the same waits as the daily check, which
    grow until a check is good (in maintenance the site answers, but can't be used). With
    **Try again** for a student who doesn't want to wait, or who turned the check off.
  - `login`: "UIT LMS needs you to log in again. New files aren't downloading until you do."
    with **Log in**.
  - `error`: "The last check stopped with an error: …" with the reason, and **Try again**.
- **Last sync** always means the last complete check. It also says how many files failed, and
  when LMS Archive didn't answer.
- When the daily check finishes while the window is open, Home and Queue update by themselves.
  Choices in the Queue that aren't saved yet stay as they are.

### One sync at a time

- A sync holds a lock on `.uitlms/sync.lock` in the download folder. Windows frees it if the
  app is closed or crashes. Moving files (Reorganize, a changed semester or type) uses the
  same lock.
- If it's taken, a sync or move the student started waits for its turn and says so. A check the
  app started by itself steps aside, because the other one is already doing the work.

## Left to the builder

Module layout, how the window notices a finished background check, and log wording.
