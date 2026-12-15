# In-app updates

## Why

Students download `UIT-LMS-Downloader.exe` once and keep running it. Fixes and new
features only reach them if they go back to the releases page, so most stay on old
versions. The app should notice a new release and update itself in one click.

## Goals

- When a newer release exists on GitHub, the Home tab says so and offers **Update now**.
- **Update now** downloads the new exe, checks it, replaces the running exe under the
  same name and in the same folder, and restarts as the new version.
- The daily scheduled sync keeps working after an update (it points at the exe's path).
- A student can turn the check off.

## Non-goals

- Silent updates. The student always clicks.
- Showing release notes in the app.
- Updating the Python/pip install (only the exe updates itself).
- A "Check now" button.

## Anti-goals (a failure even if it works)

- Replacing the exe with a file that isn't the published one. The download must match
  the release's `SHA256SUMS.txt`, or nothing is replaced.
- Leaving the student without a working exe if something fails halfway.
- Slowing the window down, or nagging: no message when offline or GitHub doesn't answer.
- Sending anything about the student: the request carries no personal data.

## Approaches considered

| | How | Trade-off |
|---|---|---|
| **A. Ask, then update itself (chosen)** | Daily check, banner with Update now / Later, verified download, swap, restart | One click keeps nearly everyone current; a bad release can still be pulled before most people update |
| B. Update silently | Download and swap without asking, at start or during the night sync | Everyone current, but a bad release reaches everyone unseen; swapping during an unattended sync is the riskiest moment |
| C. Banner links to the releases page | No self-replacing | Simplest, but many students won't bother, which defeats the purpose |

The student picked A.

## Design

### Checking

- Only the exe checks (`sys.frozen`); running from Python never does. The `--sync` and
  `--auto` command-line runs never check.
- On window start, if **Check for updates** is on and the last check was 24 hours or
  more ago, a background thread asks
  `https://api.github.com/repos/velluz-dev/uit-lms-downloader/releases/latest`
  (drafts and pre-releases are excluded by that endpoint). User-Agent:
  `uit-lms-downloader/<version>`. Timeout about 10 seconds.
- The time of the attempt is saved whether it worked or not, so a failing network
  isn't retried on every start. Errors are silent.
- The release counts as newer when its tag (`v1.0.7`) compares higher, number by
  number, than `APP_VERSION`. The latest version found is saved, so the banner can
  show again on later starts without another check.

### Banner

- Home tab, same style as the existing reorganize banner (info tone):
  `Version 1.0.7 is available.   Later   Update now →`
- **Later** hides it for 24 hours (saved, so restarting doesn't bring it back early).
- It doesn't show while the saved latest version isn't newer than the running one.

### Update now

1. If a sync or file move is running: log "Wait for the sync to finish, then update."
   and do nothing.
2. If the exe's folder can't be written to: open the release page in the browser
   instead, so the student can download it by hand.
3. Otherwise, in the background with the usual progress bar and status text
   ("Downloading update…"): download `UIT-LMS-Downloader.exe` from the release to
   `<exe name>.new` next to the running exe, download `SHA256SUMS.txt`, and compare.
   On mismatch or any error, delete the `.new` file, tell the student the update
   failed and why, and keep everything as it was.
4. Swap: rename the running exe to `<exe name>.old` (Windows allows renaming a running
   exe), rename `.new` to the original name. If the second rename fails, rename `.old`
   back.
5. Start the new exe (with `PYINSTALLER_RESET_ENVIRONMENT=1` so it doesn't reuse the
   old process's unpacked files) and close this window.
6. On every start, the app deletes a leftover `<exe name>.old`; if it is still locked,
   it tries again next time.

### Settings

- About card: a **Check for updates** checkbox, on by default (`check_updates` in the
  config).
- About text becomes: "Runs only on this PC. Talks only to lms.uit.edu.mm,
  lms-archive.uit.edu.mm, and GitHub to check for updates." The README line about
  which sites the app talks to changes the same way.

### Config keys

`check_updates` (bool, default true), `update_checked` (time of the last attempt),
`update_latest` (newest version seen, e.g. "1.0.7"), `update_snooze` (time until which
Later hides the banner).

## Left to the builder

Module layout (a new `updater.py` below the GUI), exact wording of error messages,
and how the download reports progress.
