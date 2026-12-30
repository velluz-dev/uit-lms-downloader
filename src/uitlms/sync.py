"""Sync engine: walks every course and downloads new files."""

import html
import json
import os
import shutil
import threading
import time
from pathlib import Path

from .classify import Decision, apply_majority, classify
from .constants import ARCHIVE_EXTS, EXEC_EXTS, INDEX_FILES, SITES, STATE_DIR
from .config import save_config
from .db import (account_start, course_title, load_terms, open_db, save_account, save_term,
                 stable_course_dir)
from .index_page import write_index
from .layout import course_dir3, target_rel
from .lock import sync_lock
from .moodle import Moodle, MoodleError, SiteUnreachable, clean_url, connect, has_login
from .naming import (
    categorize,
    course_folder,
    course_semester,
    note_new_semesters,
    prune_empty,
    fmt_size,
    fmt_time,
    safe_name,
    semester_allowed,
    sha256_file,
    unique_path,
    week_folder,
)
from .notifications import notify_summary
from .reorganize import apply_moves, plan_renames
from .reader import read_doc
from .runs import record_run
from . import semesters
from .semesters import (active_time, assign_semesters, course_key, course_name,
                        current_semester, tag_semester)


def _upload_times(sections) -> list:
    return [f.get("timecreated") or f.get("timemodified") or 0
            for sec in sections or [] for mod in sec.get("modules", []) or []
            for f in mod.get("contents") or [] if f.get("type") == "file"]


def _words(ex: Exception) -> str:
    return str(ex) or type(ex).__name__


class Syncer:
    def __init__(self, cfg: dict, log=print, progress=None, stop_flag=None):
        self.cfg = cfg
        self.log = log
        self.progress = progress or (lambda done, total: None)
        self.stop_flag = stop_flag or threading.Event()
        self.root = Path(cfg["root"]).expanduser()
        self.layout = int(cfg.get("layout") or 1)
        self.layout2 = self.layout >= 2        # Semester/Course/Type folders (2 or 3)
        self._sections = {}                    # (site, course id) -> course contents, or None
        self.changes = []       # (kind, rel_path, note)
        self.counts = {"new": 0, "updated": 0, "duplicate": 0, "unchanged": 0,
                       "waiting": 0, "skipped": 0, "failed": 0}
        self.news = []          # (category, course, filename, "new"/"updated")
        self.events = []        # (kind, course, name, when) new assignments/tests/links
        self.new_pending = []   # files that newly need the user's OK
        self.ok = True          # the main site was read to the end
        self.problems = []      # [site, kind, text] of sites that weren't (see runs.py)
        self.by_itself = False  # started by the app, which will try again (see run)

    # ---- sites that can't be read ----------------------------------------
    def _problem(self, site, kind, text):
        self.problems.append([site, kind, text])
        if kind != "login":                 # connect() has already said that one
            self.log(f"{SITES[site]['label']}: {text}")

    @staticmethod
    def _still_there(m: Moodle) -> bool:
        """After a failure: does the site still do what it did when we connected?"""
        try:
            m.call("core_webservice_get_site_info")
            return True
        except Exception:
            return False

    def _call(self, m: Moodle, site: str, fn: str, **params):
        """A Moodle call that can fail on its own. One broken course or list is a MoodleError;
        SiteUnreachable gets out only when the whole site is gone."""
        try:
            return m.call(fn, **params)
        except SiteUnreachable as e:
            if self._still_there(m):
                raise MoodleError("failed", str(e)) from None
            e.site = site
            raise

    # ---- duplicate index -------------------------------------------------
    def _build_hash_index(self, db):
        self.hash_index = {}
        managed = set()
        for r in db.execute("SELECT rel_path, sha256 FROM files WHERE rel_path IS NOT NULL"):
            managed.add(r["rel_path"])
            if r["sha256"] and (self.root / r["rel_path"]).exists():
                self.hash_index.setdefault(r["sha256"], r["rel_path"])
        # Files already in the folder that this app didn't download
        # (e.g. downloaded by hand earlier).
        scanned = 0
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d != STATE_DIR]
            for fn in filenames:
                p = Path(dirpath) / fn
                rel = p.relative_to(self.root).as_posix()
                if rel in managed or rel in INDEX_FILES:
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                row = db.execute("SELECT sha256, size, mtime FROM local_hashes WHERE rel_path=?",
                                 (rel,)).fetchone()
                if row and row["size"] == st.st_size and abs(row["mtime"] - st.st_mtime) < 1:
                    h = row["sha256"]
                else:
                    try:
                        h = sha256_file(p)
                    except OSError:       # open in another program (PowerPoint's '~$' files)
                        continue
                    db.execute("INSERT OR REPLACE INTO local_hashes VALUES(?,?,?,?)",
                               (rel, h, st.st_size, st.st_mtime))
                    scanned += 1
                self.hash_index.setdefault(h, rel)
        db.commit()
        if scanned:
            self.log(f"Checked {scanned} file(s) already in your folder for duplicates.")

    # ---- collecting items from Moodle -----------------------------------
    @staticmethod
    def _save_course(db, site, c) -> str:
        """Remember the course (with its Moodle start date); returns its layout-1 folder."""
        cdir = course_folder(c)
        if SITES[site]["folder"]:
            cdir = f"{SITES[site]['folder']}/{cdir}"
        db.execute("INSERT OR REPLACE INTO courses(site, id, folder, shortname, fullname, startdate) "
                   "VALUES(?,?,?,?,?,?)", (site, c["id"], cdir, c.get("shortname"),
                                           c.get("fullname"), c.get("startdate") or None))
        return cdir

    def _sections_for(self, m: Moodle, site: str, c) -> list:
        """A course's contents, read from Moodle once per sync. None if it can't be read."""
        k = (site, c["id"])
        if k not in self._sections:
            try:
                self._sections[k] = self._call(m, site, "core_course_get_contents",
                                               courseid=c["id"])
            except MoodleError as e:
                self.log(f"  ! {c.get('shortname')}: can't read course ({e})")
                self._sections[k] = None
        return self._sections[k]

    def _save_account(self, db, site, m, info):
        """Remember when this account was first used: it tells which semester a new
        student is in. Asked once per site; a site that won't say is simply skipped."""
        if db.execute("SELECT 1 FROM accounts WHERE site=?", (site,)).fetchone():
            return
        try:
            users = m.call("core_user_get_users_by_field", field="id", values=[info["userid"]])
            first = users[0].get("firstaccess") if isinstance(users, list) and users else None
        except Exception:
            return
        if isinstance(first, int) and first > 0:
            save_account(db, site, first)
            db.commit()

    def _plan_terms(self, db, conns):
        """Layout 3: each listed course's (course key, semester). Courses seen before keep
        their stored semester; new ones are worked out from their files' upload times.
        On the very first sync every course on every site is read first, so all of them
        are numbered together. Returns None if stopped."""
        now = int(semesters.clock())
        known = load_terms(db)
        groups, tags = {}, {}
        for site, m, courses in conns:
            for c in courses:
                self._save_course(db, site, c)
                ck = course_key(site, c.get("shortname"), c.get("fullname"))
                groups.setdefault(ck, []).append((site, m, c))
                tag = tag_semester(c.get("shortname"), c.get("fullname"))
                if tag:
                    tags[ck] = tag
        db.commit()
        new = [k for k in groups if k not in known]
        if new:
            self.log("Working out your semesters from upload dates…" if not known else
                     f"Working out the semester of {len(new)} new course(s)…")
            actives, weak, read_ok = {}, set(), set()
            for k in new:
                times, starts, failed = [], [], False
                for site, m, c in groups[k]:
                    if self.stop_flag.is_set():
                        return None
                    secs = self._sections_for(m, site, c)
                    if secs is None:
                        failed = True
                        continue
                    times += _upload_times(secs)
                    if c.get("startdate"):
                        starts.append(int(c["startdate"]))
                start = max(starts) if starts else None
                actives[k] = active_time(times, start, now)
                if not any(times) and not start:
                    weak.add(k)
                if not failed:
                    read_ok.add(k)
            sems = assign_semesters(actives, known, current_semester(self.cfg), now, weak,
                                    tags, account_start(db))
            for k, sem in sems.items():
                known[k] = (actives[k], sem, "time")
                if k in read_ok:            # a course that couldn't be read is tried again
                    save_term(db, k, actives[k], sem, "time")
            db.commit()
            for sem in sorted(set(sems.values())):
                names = sorted(course_name(k) for k, s in sems.items() if s == sem)
                self.log(f"  Semester {sem}: {', '.join(names)}")
        return {(site, c["id"]): (k, known[k][1]) for k, lst in groups.items() for site, _, c in lst}

    def _collect(self, m: Moodle, site: str, courses: list, db, dirs=None) -> list:
        """dirs (layout 3): {course id: course folder}, worked out before anything is saved."""
        items = []
        cm_week = {}
        course_dir_by_id = {}
        for c in courses:
            if self.stop_flag.is_set():
                break
            cdir = self._save_course(db, site, c)
            if dirs is not None:
                cdir = dirs[c["id"]]
            elif self.layout2:
                cdir = stable_course_dir(db, c.get("shortname"), c.get("fullname"))
            course_dir_by_id[c["id"]] = cdir
            sections = self._sections_for(m, site, c)
            if sections is None:
                continue
            db.commit()
            n_before = len(items)
            for sec in sections:
                week = week_folder(sec)
                for mod in sec.get("modules", []) or []:
                    cm_week[mod.get("id")] = (week, sec.get("name") or "")
                    modname = mod.get("modname")
                    modtitle = html.unescape(mod.get("name") or "")
                    if modname == "url":
                        self._save_link(db, site, cdir, week, sec, mod, modtitle)
                        continue
                    if modname in ("assign", "label", "page", "book", "forum", "quiz",
                                   "lti", "h5pactivity", "scorm"):
                        continue
                    for f in mod.get("contents") or []:
                        if f.get("type") != "file" or not f.get("fileurl"):
                            continue
                        fname = f.get("filename") or "file"
                        fpath = (f.get("filepath") or "/").strip("/")
                        sub = []
                        if modname == "folder":
                            sub.append(safe_name(modtitle, 60))
                            sub += [safe_name(x, 60) for x in fpath.split("/") if x]
                        cat = categorize(self.cfg, fname, modtitle, sec.get("name"))
                        items.append({
                            "site": site,
                            "key": f"mod:{mod.get('id')}:{fpath}/{fname}",
                            "course": cdir, "category": cat, "week": week,
                            "sub": sub, "module": modtitle, "filename": fname,
                            "url": f["fileurl"], "size": f.get("filesize") or 0,
                            "tc": f.get("timecreated") or 0,
                            "tm": f.get("timemodified") or 0,
                        })
            self.log(f"  {c.get('shortname') or c.get('fullname')}: "
                     f"{len(items) - n_before} file(s) found")

        # Assignments: attachments + open/due dates
        ids = list(course_dir_by_id)
        if ids and not self.stop_flag.is_set():
            try:
                res = self._call(m, site, "mod_assign_get_assignments", courseids=ids)
                for c in res.get("courses", []):
                    cdir = course_dir_by_id.get(c.get("id"), "Course")
                    for a in c.get("assignments", []):
                        cmid = a.get("cmid")
                        aname = html.unescape(a.get("name") or "Assignment")
                        week, secname = cm_week.get(cmid, ("00 General", ""))
                        if not db.execute("SELECT 1 FROM assignments WHERE site=? AND cmid=?",
                                          (site, cmid)).fetchone():
                            self.events.append(("Assignments", cdir, aname, a.get("duedate") or 0))
                        db.execute(
                            "INSERT OR REPLACE INTO assignments VALUES(?,?,?,?,?,?,?,?)",
                            (site, cmid, cdir, aname, a.get("allowsubmissionsfromdate") or 0,
                             a.get("duedate") or 0, a.get("cutoffdate") or 0,
                             f"{m.base}/mod/assign/view.php?id={cmid}"))
                        for f in a.get("introattachments", []) or []:
                            fname = f.get("filename") or "file"
                            fpath = (f.get("filepath") or "/").strip("/")
                            items.append({
                                "site": site,
                                "key": f"assign:{cmid}:{fpath}/{fname}",
                                "course": cdir, "category": "Assignments", "week": week,
                                "sub": [safe_name(aname, 60)], "module": aname,
                                "filename": fname, "url": f.get("fileurl", ""),
                                "size": f.get("filesize") or 0,
                                "tc": f.get("timecreated") or 0,
                                "tm": f.get("timemodified") or 0,
                            })
                db.commit()
            except MoodleError as e:
                self.log(f"  ! Couldn't read assignments ({e})")
            # Tests / quizzes: open and close times
            try:
                res = self._call(m, site, "mod_quiz_get_quizzes_by_courses", courseids=ids)
                for qz in res.get("quizzes", []):
                    cmid = qz.get("coursemodule")
                    cdir = course_dir_by_id.get(qz.get("course"), "Course")
                    qname = html.unescape(qz.get("name") or "Quiz")
                    if not db.execute("SELECT 1 FROM tests WHERE site=? AND cmid=?",
                                      (site, cmid)).fetchone():
                        self.events.append(("Tests", cdir, qname, qz.get("timeclose") or 0))
                    db.execute("INSERT OR REPLACE INTO tests VALUES(?,?,?,?,?,?,?,?)",
                               (site, cmid, cdir, qname, qz.get("timeopen") or 0,
                                qz.get("timeclose") or 0, qz.get("timelimit") or 0,
                                f"{m.base}/mod/quiz/view.php?id={cmid}"))
                db.commit()
            except MoodleError as e:
                self.log(f"  ! Couldn't read tests/quizzes ({e})")
        return items

    def _save_link(self, db, site, cdir, week, sec, mod, modtitle):
        """Web links (often reference books): remember where they came from."""
        contents = mod.get("contents") or [{}]
        url = contents[0].get("fileurl") or mod.get("url") or ""
        if not url:
            return
        cat = categorize(self.cfg, modtitle, url.rsplit("/", 1)[-1], sec.get("name"))
        cmid = mod.get("id")
        if cat == "Reference Books" and not db.execute(
                "SELECT 1 FROM links WHERE site=? AND cmid=?", (site, cmid)).fetchone():
            self.events.append(("Reference Books", cdir, modtitle, 0))
        db.execute("INSERT OR REPLACE INTO links VALUES(?,?,?,?,?,?,?,?)",
                   (site, cmid, cdir, week, modtitle, cat, clean_url(url),
                    contents[0].get("timemodified") or 0))

    # ---- processing one file --------------------------------------------
    # Windows can't handle paths longer than 260 characters (Explorer, Office,
    # os.replace...). Keep every path under this, leaving room for " (2)".
    MAX_PATH_LEN = 235

    def _target(self, it) -> Path:
        course = it["course"].split("/")
        cat, week, sub = it["category"], it["week"], list(it["sub"])
        fname = safe_name(it["filename"], 120)

        def build(c, w, s, f):
            return self.root.joinpath(*c, cat, w, *s) / f

        p = build(course, week, sub, fname)
        if len(str(p)) <= self.MAX_PATH_LEN:
            return p                     # normal case: names unchanged
        # Too long: shorten step by step, keeping it readable.
        for lim in (45, 35, 25, 18):
            w = safe_name(week, lim)
            s = [safe_name(x, lim) for x in sub]
            c = course[:-1] + [safe_name(course[-1], max(lim, 30))]
            p = build(c, w, s, fname)
            if len(str(p)) <= self.MAX_PATH_LEN:
                return p
        if len(s) > 1:                   # collapse nested sub-folders into one
            s = [safe_name(" - ".join(sub), 25)]
            p = build(c, w, s, fname)
        over = len(str(p)) - self.MAX_PATH_LEN
        if over > 0:                     # finally, shorten the file name
            fname = safe_name(fname, max(len(fname) - over, 24))
            p = build(c, w, s, fname)
        return p

    def _process(self, m: Moodle, db, it, tmpdir: Path):
        row = db.execute("SELECT * FROM files WHERE site=? AND key=?",
                         (it["site"], it["key"])).fetchone()
        now = int(time.time())
        same_remote = row and row["time_modified"] == it["tm"] and row["size"] == it["size"]

        if same_remote:
            if row["status"] == "duplicate" and row["dup_of"] and (self.root / row["dup_of"]).exists():
                self.counts["unchanged"] += 1
                return
            if row["rel_path"] and (self.root / row["rel_path"]).exists():
                self.counts["unchanged"] += 1
                return

        reason = self._ask_reason(it)
        if reason:
            a = db.execute("SELECT decision FROM asks WHERE site=? AND key=?",
                           (it["site"], it["key"])).fetchone()
            decision = a["decision"] if a else None
            if decision == "no":
                if not row or row["status"] != "declined":
                    self._save(db, it, None, None, "declined", None, row, now)
                self.counts["skipped"] += 1
                return
            if decision != "yes":
                db.execute("INSERT OR REPLACE INTO asks VALUES(?,?,?,?,?)",
                           (it["site"], it["key"], reason, None, None))
                if not row or row["status"] != "pending":
                    self._save(db, it, None, None, "pending", None, row, now)
                    self.new_pending.append(it)
                    self.log(f"  ? needs your OK ({reason}): {it['filename']}")
                self.counts["waiting"] += 1
                return

        tmp = tmpdir / f"dl_{os.getpid()}_{threading.get_ident()}.part"
        try:
            digest = m.download(it["url"], tmp)
        except Exception as e:
            tmp.unlink(missing_ok=True)
            if isinstance(e, SiteUnreachable) and not self._still_there(m):
                raise                               # not this file's fault
            self.counts["failed"] += 1
            self.log(f"  ! failed: {it['filename']} ({e})")
            return

        # Teacher replaced a file we already have -> overwrite in place.
        if row and row["rel_path"] and (self.root / row["rel_path"]).exists():
            old = self.root / row["rel_path"]
            if self.layout2:
                it["category"] = row["category"]     # keep the sorted type, not the name guess
            if digest == row["sha256"]:
                tmp.unlink(missing_ok=True)
                self._touch(old, it)
                self._save(db, it, row["rel_path"], digest, row["status"], None, row, now,
                           changed=False)
                self.counts["unchanged"] += 1
                return
            os.replace(tmp, old)
            rel = row["rel_path"]
            if self.layout2:                          # new content: sort it again
                d = self._decide(db, it, old)
                it["category"] = d.category
                want = self._target2(it, d.category)
                if d.category != row["category"] and want != old:
                    want = unique_path(want)
                    want.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(old, want)
                    prune_empty(self.root, old.parent)
                    old, rel = want, want.relative_to(self.root).as_posix()
                    db.execute("UPDATE files SET dup_of=? WHERE dup_of=?", (rel, row["rel_path"]))
                self._remember(db, it, d, digest)
            self._touch(old, it)
            if self.hash_index.get(row["sha256"]) == row["rel_path"]:
                del self.hash_index[row["sha256"]]
            self.hash_index.setdefault(digest, rel)
            self._save(db, it, rel, digest, "updated", None, row, now)
            self.counts["updated"] += 1
            self.changes.append(("updated", rel, "teacher uploaded a new version"))
            self.news.append((it["category"], it["course"], it["filename"], "updated"))
            self.log(f"  ~ updated: {rel}")
            return

        # Exact duplicate of something already in the folder?
        existing = self.hash_index.get(digest)
        if existing and (self.root / existing).exists():
            tmp.unlink(missing_ok=True)
            self._save(db, it, None, digest, "duplicate", existing, row, now)
            self.counts["duplicate"] += 1
            would = self._target2(it, it["category"]) if self.layout2 else self._target(it)
            target_rel = would.relative_to(self.root).as_posix()
            self.changes.append(("duplicate", target_rel, f"same as {existing}"))
            self.log(f"  = duplicate skipped: {it['filename']}  (same as {existing})")
            return

        if self.layout2:
            d = self._decide(db, it, tmp)
            it["category"] = d.category
            target = unique_path(self._target2(it, d.category))
        else:
            target = unique_path(self._target(it))
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, target)
        self._touch(target, it)
        rel = target.relative_to(self.root).as_posix()
        self.hash_index[digest] = rel
        self._save(db, it, rel, digest, "new", None, row, now)
        if self.layout2:
            self._remember(db, it, d, digest)
        self.counts["new"] += 1
        self.changes.append(("new", rel, ""))
        self.news.append((it["category"], it["course"], it["filename"], "new"))
        self.log(f"  + {rel}")

    # ---- sorting (layout 2) ----------------------------------------------
    def _decide(self, db, it, path: Path) -> Decision:
        """The file's type: the student's own choice, else content and name rules,
        else the majority of the sure files in the same section."""
        got = db.execute("SELECT category, source FROM sorting WHERE site=? AND key=?",
                         (it["site"], it["key"])).fetchone()
        if got and got["source"] == "you":
            return Decision(got["category"], "you", True)
        doc = read_doc(path, suffix=Path(it["filename"]).suffix)
        d = classify(self.cfg, it["filename"], it["module"], it["week"], doc,
                     is_assign=it["key"].startswith("assign:"))
        if not d.sure:
            sibs = db.execute(
                "SELECT s.category FROM sorting s JOIN files f ON f.site=s.site AND f.key=s.key "
                "WHERE f.site=? AND f.course=? AND f.week=? AND s.sure=1 AND s.key<>?",
                (it["site"], it["course"], it["week"], it["key"])).fetchall()
            d = apply_majority([("s", Decision(r[0], "x", True)) for r in sibs] + [("s", d)])[-1]
        return d

    @staticmethod
    def _remember(db, it, d: Decision, digest):
        db.execute("INSERT OR REPLACE INTO sorting VALUES(?,?,?,?,?,?,?)",
                   (it["site"], it["key"], d.category, d.source, int(d.sure), digest,
                    json.dumps(list(it["sub"]), ensure_ascii=False)))
        db.commit()

    def _target2(self, it, category) -> Path:
        return self.root / target_rel(it["course"], category, it["week"], list(it["sub"]),
                                      it["filename"], len(str(self.root)), self.MAX_PATH_LEN,
                                      layout=self.layout)

    def _ask_reason(self, it):
        """Return why this file needs the user's OK before downloading, or None."""
        ext = Path(it["filename"]).suffix.lower()
        size = it["size"] or 0
        mb = 1024 * 1024
        if ext in EXEC_EXTS:
            return f"program file ({ext}) that can run on your PC"
        if it["category"] == "Reference Books":
            return f"reference book ({fmt_size(size)})"
        zip_mb = self.cfg.get("ask_zip_mb")
        if ext in ARCHIVE_EXTS and zip_mb is not None and size > float(zip_mb) * mb:
            return f"large {ext[1:]} file ({fmt_size(size)})"
        big = float(self.cfg.get("max_file_mb") or 0)
        if big and size > big * mb:
            return f"large file ({fmt_size(size)})"
        return None

    @staticmethod
    def _touch(p: Path, it):
        ts = it["tm"] or it["tc"]
        if ts:
            try:
                os.utime(p, (ts, ts))  # Explorer's "Date modified" = LMS upload time
            except OSError:
                pass

    @staticmethod
    def _save(db, it, rel, digest, status, dup_of, row, now, changed=True):
        first_seen = row["first_seen"] if row else now
        last_change = now if (changed or not row) else row["last_change"]
        db.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (it["site"], it["key"], it["course"], it["category"], it["week"],
                    it["module"], it["filename"], rel, it["size"], digest, it["tc"],
                    it["tm"], status, dup_of, first_seen, last_change, clean_url(it["url"])))
        db.commit()

    # ---- main entry ------------------------------------------------------
    def run(self, sites=None, on_wait=None) -> dict:
        """One check for new files; afterwards self.ok and self.problems say how it went.
        on_wait is for a sync the student started: if something else is working in the folder,
        it's called and the sync waits for its turn. Without it the app started the check by
        itself and will try again: it raises SyncBusy instead, and reads nothing else while
        the main site is away."""
        self.by_itself = on_wait is None
        self.root.mkdir(parents=True, exist_ok=True)
        db = open_db(self.root)
        try:
            with sync_lock(self.root, on_wait, self.stop_flag):
                return self._run(db, sites or [s for s in SITES if has_login(s)])
        finally:
            db.close()

    def _run(self, db, sites) -> dict:
        if not sites:
            self.log("Not logged in to any site yet.")
            return {"error": "not logged in"}
        started = int(time.time())
        main = sites[0]                             # the site a check is about (see runs.py)
        tmpdir = self.root / STATE_DIR / "tmp"
        tmpdir.mkdir(parents=True, exist_ok=True)
        try:
            read = self._sync(db, sites, tmpdir)
        except Exception as ex:
            self.ok = False
            db.rollback()                           # nothing half-read is kept
            try:
                record_run(db, started, self.counts, self.changes[:500],
                           [[main, "error", _words(ex)]] + self.problems, ok=False)
            except Exception:                       # e.g. a full disk: the error itself matters
                pass
            raise
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        if any(site == main for site, _, _ in self.problems):
            self.ok = False
        self.problems.sort(key=lambda p: p[0] != main)       # the reason first
        record_run(db, started, self.counts, self.changes[:500], self.problems, self.ok)
        if not self.ok and not read:
            site, _, text = self.problems[0]
            self.log(f"Couldn't check for new files. {SITES[site]['label']}: {text}")
        else:
            write_index(self.root, db)
            c = self.counts
            self.log(f"{'Done' if self.ok else 'Not finished'}: {c['new']} new, "
                     f"{c['updated']} updated, {c['duplicate']} duplicates skipped, "
                     f"{c['unchanged']} unchanged, {c['waiting']} waiting for your OK, "
                     f"{c['skipped']} skipped by you, {c['failed']} failed.")
            self._append_log(started)
        if self.cfg.get("notify", True):
            try:
                notify_summary(self)
            except Exception as ex:
                self.log(f"(Couldn't show notification: {ex})")
        return dict(self.counts)

    def _sync(self, db, sites, tmpdir) -> bool:
        """Read the sites and download what's new. False if no site could be read."""
        self._build_hash_index(db)
        conns = []                  # (site, Moodle, every course you're enrolled in)
        for site in sites:
            self.log(f"{SITES[site]['label']}: reading your courses…")
            try:
                conn = connect(site, self.log)
                if not conn:
                    self._problem(site, "login", "please log in again.")
                    continue
                m, info = conn
                courses = m.call("core_enrol_get_users_courses", userid=info["userid"])
            except Exception as e:
                away = isinstance(e, SiteUnreachable)
                self._problem(site, "offline" if away else "error", _words(e))
                if away and site == sites[0] and self.by_itself:
                    break
                continue
            if self.layout >= 3:
                self._save_account(db, site, m, info)
            conns.append((site, m, courses))
        if not conns:
            return False
        terms = {}
        if self.layout >= 3:        # semesters (and so course folders) before any item
            try:
                terms = self._plan_terms(db, conns)
            except SiteUnreachable as e:      # half the courses could be numbered wrong for good
                self._problem(e.site, "offline", str(e))
                self.ok = False
                return False
            if terms is None:
                self.log("Stopped.")
                conns = []
            else:
                self._rename_courses(db)
        all_items = []
        for site, m, courses in conns:
            try:
                all_items += [(m, it) for it in self._items(db, site, m, courses, terms)]
            except SiteUnreachable as e:
                self._problem(site, "offline", str(e))

        total, lost = len(all_items), set()
        self.log(f"Checking {total} file(s)…")
        for i, (m, it) in enumerate(all_items, 1):
            if self.stop_flag.is_set():
                self.log("Stopped.")
                break
            if it["site"] not in lost:
                try:
                    self._process(m, db, it, tmpdir)
                except SiteUnreachable as e:      # the rest of this site comes with the next check
                    lost.add(it["site"])
                    self._problem(it["site"], "offline", str(e))
                except Exception as ex:   # one bad file must not stop the sync
                    self.counts["failed"] += 1
                    self.log(f"  ! failed: {it['filename']} ({ex})")
                    for t in tmpdir.glob("*.part"):
                        t.unlink(missing_ok=True)
            self.progress(i, total)
        return True

    def _items(self, db, site, m, courses, terms) -> list:
        """Every file of a site's chosen courses."""
        if self.layout >= 3:
            sem_of = lambda c: terms[(site, c["id"])][1]   # noqa: E731
        else:
            sem_of = course_semester
        seen = json.dumps(self.cfg.get("semesters_seen"), sort_keys=True)
        new = note_new_semesters(self.cfg, site, {sem_of(c) for c in courses})
        for sem in new:
            self.log(f"New semester {sem} found, added to sync.")
        if json.dumps(self.cfg["semesters_seen"], sort_keys=True) != seen:
            try:
                save_config(self.cfg)
            except OSError as e:
                self.log(f"Could not save settings: {e}")
        excluded = set(map(str, self.cfg["excluded_courses"].get(site, [])))
        n_all = len(courses)
        courses = [c for c in courses if str(c["id"]) not in excluded
                   and semester_allowed(self.cfg, sem_of(c))]
        if self.cfg.get("semesters"):
            sems = ", ".join(str(x).title() for x in self.cfg["semesters"])
            self.log(f"  Semester filter ({sems}): syncing {len(courses)} of {n_all} course(s).")
        extra = {}
        if self.layout >= 3:
            extra["dirs"] = {c["id"]: course_dir3(
                site, course_title(db, terms[(site, c["id"])][0], c.get("shortname"),
                                   c.get("fullname")), terms[(site, c["id"])][1])
                for c in courses}
        return self._collect(m, site, courses, db, **extra)

    def _rename_courses(self, db):
        """Course folders named with the code alone get the course's name ('CST-3115' ->
        'CST-3115 Linear Algebra') before anything new is saved into them."""
        moves = plan_renames(self.root, db, self.cfg, stop=self.stop_flag)
        if not moves.courses or self.stop_flag.is_set():
            return
        self.log(f"Adding course names to {len(moves.courses)} course folder(s)…")
        c = apply_moves(self.root, db, moves, self.log, stop=self.stop_flag)
        self.log(f"  {c['moved']} file(s) moved." + (f" {c['skipped']} were open in another "
                 "program and stay where they are." if c["skipped"] else ""))

    def _append_log(self, started):
        try:
            with open(self.root / STATE_DIR / "sync-log.txt", "a", encoding="utf-8") as f:
                f.write(f"\n=== {fmt_time(started)} ===\n")
                f.write(json.dumps(self.counts) + "\n")
                for site, _, text in self.problems:
                    f.write(f"{'problem':9} {SITES[site]['label']}: {text}\n")
                for kind, rel, note in self.changes:
                    f.write(f"{kind:9} {rel}" + (f"  ({note})" if note else "") + "\n")
        except OSError:
            pass
