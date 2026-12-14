# Layout 3: site folders and semesters from upload dates

Date: 2026-12-14 · Builds on [2026-12-12-folder-layout-and-sorting.md](2026-12-12-folder-layout-and-sorting.md)

## Why

Layout 2 put every course under `Semester N`, where N was the course code's first digit. That digit is the **year**: CST-3115 is a year-3 course, but it is the student's Semester 5. Teachers also reuse course pages across years and keep adding lectures, so a page's oldest files say little about when the student took it.

## Layout

```
<root>/UIT_lms|Archive/Semester N|Other/<CODE or short name>/Lecture|Tuto|Assignment|Test|Ref_book|other/[topic]/[Moodle folder]/file
```

- Folder names for types exist only in paths (`layout.TYPE_DIRS`). The database, `classify.py`, `index.html` and the filters keep Lectures, Tutorials and so on.
- `config.json` `"layout": 3`. Layouts 1 and 2 still sync as before until the student accepts the move.
- The topic/Moodle-folder rules, the 235-character limit and `target_rel()`'s shortening order are unchanged.

## Semesters (`semesters.py`, pure)

- **Course key:** `<site>:<code>`, or `<site>:<short name>` for a course without a code. A course has one folder per site.
- **Active time:**
  - Start from the latest upload (`time_created`, else `time_modified`) and take the files within 150 days before it.
  - The run counts if it has at least 3 files or at least 25% of the course's files. Otherwise the latest file is a stray: drop it and retry.
  - Take the run's median, then `max(median, Moodle startdate)`.
- **Terms (UIT calendar):** odd semesters start on 1 November and run to about March; even ones start on 1 June and run to about September. `term_index(t)` numbers them in order: 2·year for the term starting in November of that year (from 21 October, for pages opened early), 2·(year−1)+1 for June (1 May – 20 October), and January–April belong to the previous November. A term with no saved course still counts, so a student who skipped nothing never gets a gap filled in by guesswork.
- **Numbering:** semester = `term_index(active) − first + 1`, never below 1. `first` is the term of the student's Semester 1, from the first of these that exists:
  1. A stored automatic course (`source='time'`): `term_index(active) − (semester − 1)`. So stored numbers never change and new courses count on from them.
  2. `current_semester`: the term we're in now is that semester.
  3. Year/term tags in course names (`T1-Y3`, `Y3-T1` → 2·(Y−1)+T): each tagged course votes for `term_index(active) − (tag − 1)`; the most votes win (ties: the earlier term).
  4. The account's first use (Moodle `firstaccess`, the earliest across sites, stored in `accounts(site, firstaccess)`), rounded up to a November term.
  5. The earliest course that has files or a start date, rounded down to a November term.
  6. Now.
- **Stability:** `course_terms(ckey, active, semester, source)` stores every result. A stored course never changes.
- **Manual fixes:** `source='you'` from Courses → Set semester…. Changing Settings → I'm in semester shifts every `'time'` course by the difference. Both then re-plan and move files.

## Sync

`Syncer.run` first lists the courses on every site. In layout 3, `_plan_terms` then reads the contents of each course with no stored semester. On the very first sync that is every course on both sites. It assigns all of them in one batch and saves them, and only then filters by semester and builds items, links, assignments and tests, with their course folders already known. Each course's contents are fetched once per sync.

## Moving existing files

`plan_moves(target=3)`:

- Assigns terms from the database (`assign_terms_from_db`: file times plus `courses.startdate`).
- Maps courses by `(site, course string)`.
- Parses layout 1, 2 and 3 paths to recover the Moodle folders.
- Reuses a stored sort decision when its sha256 matches, so a semester fix or a renumber re-reads nothing.

`apply_moves` is unchanged apart from renaming course strings per site. `reorganize.finish_layout()` sets layout 3 and resets `semesters` and `semesters_seen` once.

## Calls made by the builder

- A course with no files and no start date ("now") is never used to find Semester 1, so an empty course can't shift every number; it is placed in the term we're in now.
- `firstaccess` is asked for once per site; a site that refuses is skipped. It is rounded *up* to a November term (a student whose account opened in October starts in November), the earliest course *down* (a June course with nothing earlier means the student started the November before).
- If no run of files qualifies at all (every file isolated), the median of all upload times is used.
- A course whose contents couldn't be read gets a semester for that sync only and is retried next time.
- The 1→2 move (`target=2`) is kept and its tests still run against it. The app always moves to layout 3.
- Before a new course's first sync, the Courses tab shows it as "Not sorted yet".

Checked on a copy of the real database: the archive's 25 courses fall into Semesters 1–4 (the November 2024, June 2025, November 2025 and June 2026 terms), and the current LMS course into Semester 5, with or without `current_semester = 5`.
