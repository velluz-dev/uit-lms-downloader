# Cleaner download folder and smarter file sorting

Date: 2026-12-12 · Status: draft for approval

## Why

After a few semesters the download folder is hard to use:

- **One course ends up in several folders.** When a path got too long, the course name was shortened for that one file only, so each shortened version became a new folder. CST-1401 has 3 folders; CST-1301 and CST-2303 have 2 each.
- **Course folder names are long and repeat themselves**, e.g. `CST-4104 Artificial Intelligence - 2026S2D - CST-4104 Artificial Intelligence`. Each year adds a different suffix (`-D`, `-SEM-II-D`, `-Sec-D`, `2026S2D`).
- **There's no semester level.** All 25 courses sit in one flat list under `LMS Archive`.
- **Folder names repeat:** `Tutorials\02 Tutorials`, `Assignments\03 Assignments`.
- **Files land in the wrong type.** Only names are used to sort. `AI.pdf` is in the course's "02 Tutorials" section, but its Moodle title "AI Note" contains "note", so it was filed under Lectures.

The student browses by type: "I need Tutorial 3". The folder should make that one obvious click path, and every file should be in the right type.

## Goals

1. Layout: `Semester N \ <CODE> <Course name> \ <Type> \ [topic] \ file`.
2. Each course has exactly one folder, with a short, clean name that doesn't change between syncs.
3. Sort files by what's inside them (title page, first slides), with the name-based rules as a fallback.
4. Everything runs on the student's PC, free, with no account or key. The same app works for every student it's shared with.
5. When the app still gets a type wrong, the student can fix it in two clicks, and the fix is remembered.
6. Move the files already downloaded (948 known files, 877 on disk) into the new layout once. Nothing is downloaded again and nothing is lost.

## Non-goals

- Renaming files. Teachers' file names stay as they are; only folders change.
- Reading zips, videos, Packet Tracer files (.pka/.pkt) or images. They keep name-based sorting.
- Text recognition (OCR) for scanned PDFs.
- Sorting by week as the main structure. The layout is by type, as the student chose.
- AI services. The student chose the free, offline version, so it works for everyone they share the app with.

## Anti-goals (a failure even if it "works")

- Losing, overwriting or duplicating a file during the move. Deleting anything the app didn't download.
- Sending any file or its text anywhere. Sorting is entirely offline.
- Needing an API key, or the internet beyond the LMS, for the app to work.
- A sync becoming noticeably slower. Reading a file's first pages must stay far below the download time.
- Moving files every sync because a name keeps changing.

## The new layout

```
UIT-LMS\
  Semester 4\
    CST-4104 Artificial Intelligence\
      Lectures\          4104-AI-Lecture1.pdf …
        Prolog Materials (SW, note)\   color.pl …     <- a Moodle folder keeps its own folder
      Tutorials\         Tutorial_1.pdf, AI.pdf …
      Assignments\       Assignment_1-2.pdf …
      Tests\
      Reference Books\
      Others\
  Semester 1\
    CST-1401 Digital Fundamentals of Computer Systems\
      Lectures\
        05 Logic Simplification with Boolean Algebra\   <- a real topic section stays
  Other courses\          <- courses without a CST/CT/CS-nnnn code
  index.html
```

Rules:

- **Semester folder** comes from the course code's first digit, as the semester filter already does (`semester_of`). Courses without a code go to `Other courses`. The current site and the archive share one tree. A course taken on both sites merges into one folder, and duplicate files are already skipped by their content.
- **Course folder** is `<CODE> <Name>`:
  - Strip section and year tags (`-D`, `-SEM-II-D`, `-Sec-D`, `2026S2D`, `Sec A` …), the repeated code, underscores used as spaces, and fragments cut off by earlier truncation (e.g. a trailing ` - 202`).
  - Cap the name at about 60 characters, cutting at a word.
  - Compute it once per course, so a course never splits again.
  - Examples: `CST-4104 Artificial Intelligence`, `CST-3304 Database Management Systems`, `CST-2101 Programming in C++ (Cornerstone Project)`.
- **Type folder:** Lectures, Tutorials, Assignments, Tests, Reference Books, Others. These are the existing categories.
- **Section folder inside a type folder** is kept only when it adds something:
  - Dropped when the section name just repeats a type word (`02 Tutorials`, `03 Assignments`, `02 Lectures`, `04 Exercises`, `Labs` …), or when it is `00 General`.
  - Kept when it is a real topic (`05 Logic Simplification with Boolean Algebra`) or a week (`Week 03`).
- **Moodle folders** (a teacher's folder of files) keep one folder level, named after the folder. Deeper nesting collapses into that one level.
- **Path length:**
  - The 235-character limit still applies.
  - Shorten in this order: topic folder, then the Moodle folder name, then the file name.
  - The course folder is never shortened per file. It is already capped once per course.

## Sorting by content

Order for each downloaded file:

1. **Read the file** (new module `reader.py`):
   - PDF: text of the first 2 pages and the page count, using `pypdf`, a new pure-Python dependency.
   - PowerPoint (.pptx): text of the first 3 slides, read from the file's XML with the standard library.
   - Word (.docx): the first ~2,000 characters, the same way.
   - Anything else, an unreadable file, or a scanned PDF with no text: no content.
   - A file that fails to open must never stop the sync; it just has no content.
2. **Decide from the content** (new module `classify.py`):
   - Look for type words, the same keyword lists the app already uses, in the **title area**: the first few lines or the first slide's title. A match there is a strong signal.
   - Book signals ("ISBN", a table of contents, more than ~150 pages) mean Reference Books.
3. **Short-form file names** (new rules, checked before the existing name rules):
   - `T1`, `Tut2`, `Tute 3`, `Lab3`, `Ex 4`, `Exercise`, `Practical`, `Worksheet` mean Tutorials.
   - `A1`, `Assign`, `Asg`, `HW2` mean Assignments.
   - `Q1`, `Quiz`, `Mid`, `Midterm`, `Final`, `Test`, `Past paper` mean Tests.
   - `L1`, `Lec5`, `Lecture`, `Chapter 3`, `Ch3`, `Slides` mean Lectures.
   - Words are matched as whole tokens, so `AI.pdf` doesn't match "A1".
4. **Existing name rules:** file name, then Moodle title, then section name. But a section name that is a type word (`02 Tutorials`) now outranks a weak word in the Moodle title. Weak words are Lectures' generic ones: "note", "unit", "topic", "week", "chapter", "ch".
5. **Answer and solution files** (`Answer`, `Ans`, `Solution`, `Key`) take the type of the question file they belong to, e.g. "Tutorial I Answer" goes to Tutorials. With no match, they go to Tutorials.
6. **Section majority:** a file that is still unsure takes the type that most of the sure files in the same Moodle section have. Teachers usually put one kind of material in a section, so an unclear `AI.pdf` next to `Tutorial_1.pdf`…`Tutorial_3.pdf` becomes a tutorial.
7. **Last resort:** unsure slide decks (.pptx/.ppt) go to Lectures. Anything else goes to the old name-rules answer, or Others.

"Unsure" means no strong signal from the content (step 2), the short forms (step 3) or the file name, so the type would come only from a weak word or the "Others" fallback.

Each decision is stored with the file: the type, where it came from (`content`, `name`, `section`, `fallback` or `you`) and the file's content hash. A file is never re-read unless its content changes. When a teacher uploads a new version, it is sorted again, unless the student fixed the type by hand.

## Fixing a wrong type by hand

- In Home's **Recent uploads** table, right-clicking a file opens **Move to ▸ Lectures / Tutorials / Assignments / Tests / Reference Books / Others**.
- The file moves immediately, and the choice is stored as `you`. It always wins over automatic sorting, including after a teacher re-uploads.
- `index.html` keeps working because it reads paths from the database.

Files attached to a Moodle assignment stay in Assignments whatever their text says, because Moodle already says what they are.

The "ask before downloading" check for reference books still runs before download on name rules alone, since content can't be read before a file is downloaded. If reading the content later moves a file to Reference Books, it simply goes there.

## Moving the existing files (one time, repeatable)

- **When:** on the first sync after the update, Home shows a banner: "New folder layout: move your 877 files into Semester folders?", with **Reorganize** and **Not now**. Until the student says yes, new files keep going into the old layout, so nothing is half-moved. After yes, every later sync puts files straight into the new layout.
- **How:**
  - For every file the app tracks (the `files` table), compute its new path from the stored course, section, Moodle title and key.
  - Re-sort it by reading the local file (steps 1–7 above).
  - Move it with `os.replace` (same disk, instant, no copy), then update `rel_path`, `dup_of` references and `local_hashes`.
  - Empty folders left behind are removed. A folder that still has anything in it stays.
- **Safety:**
  - Files the student added by hand (not in the `files` table) are never touched.
  - A name clash at the destination gets ` (2)`, as today.
  - A locked file (open in PowerPoint, say) is skipped and retried next sync.
  - Every move is written to `.uitlms\reorganize-log.txt` (old path → new path).
  - The move runs in the background with progress in the sync card, and can be stopped. A stopped move leaves every file either fully at its old path or fully at its new one; the database is updated per file.
- **Remembering the choice:** `config.json` records `layout: 2` once the move is done. "Not now" shows the banner again on the next app start.
- **Repeatable:** the same step runs whenever a file's computed path differs from where it is, e.g. after a better sort decision. That's always one move per changed file, never a loop, because the paths are stable.

## What stays the same

Duplicate skipping, the "ask before downloading" queue, notifications, `index.html` and the Home dashboard all read `rel_path` and the category from the database, so they follow the move automatically. Notifications and the dashboard get the clean course name.

## Approaches considered

1. **Free reading on the PC only (chosen by the student):** offline, free and the same for everyone the app is shared with. Its weak spot, files whose title says nothing, is covered by the section majority rule and the fix-by-hand menu.
2. **An AI service (Claude) for unsure files:** sharper on odd files, but each student would need their own paid API key, and the file text leaves the PC. It was considered and dropped.

For the move: doing it automatically and silently was rejected, because the student should see 877 files moving coming. Leaving old files where they are was rejected, because the mess stays.

## Calls made by the builder (not decided by the student)

- One tree for both sites, grouped by semester. The site name disappears from paths.
- A section folder is dropped when it only repeats a type word, and kept for real topics and weeks.
- The move needs one click (a banner) instead of happening on its own.
- The short-form rules, the answer/solution rule, section majority and the slide-deck fallback.
- Fixing a type by hand from the Recent uploads table, remembered for good.
- `pypdf` is used for PDFs. PowerPoint and Word are read with the standard library.

## Left to the builder

- The exact tag-stripping patterns and the word cap. They must be covered by tests using all 25 real course names in the current database.
- The weak-word list and the title-area heuristics. They must be covered by tests using real files' first-page text (AI.pdf must come out as Tutorials).
- The exact short-form patterns. They must be covered by tests, including `AI.pdf` not matching `A1`.
- How the right-click menu looks, following the existing popup menus.
