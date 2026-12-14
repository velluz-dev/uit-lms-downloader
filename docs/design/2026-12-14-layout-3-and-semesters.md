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
- **Terms:** all courses on both sites sorted by active time. A gap of more than 75 days starts a new term.
- **Numbering:**
  - Without a current semester, terms are 1..n.
  - With `current_semester` set, the latest term gets that number. If that term is more than about 6 months old, the number drops by `round(age / 182 days)`. Earlier terms count down from there.
  - A number never goes below 1.
- **Stability:** `course_terms(ckey, active, semester, source)` stores every result. A stored course never changes, so its `active` time stays fixed as the reference for its neighbours.
- **A new course**, in this order:
  - It joins the nearest stored course within 75 days.
  - If it is later than every stored course: latest + `max(1, round(gap / 182 days))`.
  - If it is earlier than every stored course: earliest − 1.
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

- A course with no files and no start date ("now") doesn't form a term of its own in a batch. It is placed afterwards by the new-course rule, so an empty old course can't push every number up by one.
- A new course that falls between two stored terms, with no course within 75 days, counts half-years from the nearest course.
- If no run of files qualifies at all (every file isolated), the median of all upload times is used.
- A course whose contents couldn't be read gets a semester for that sync only and is retried next time.
- The 1→2 move (`target=2`) is kept and its tests still run against it. The app always moves to layout 3.
- Before a new course's first sync, the Courses tab shows it as "Not sorted yet".

Checked on a copy of the real database: the archive's 25 courses fall into Semesters 1–4 (Jan 2025, Jul 2025, Dec 2025, Jul 2026), and the current LMS course into Semester 5, with or without `current_semester = 5`.
