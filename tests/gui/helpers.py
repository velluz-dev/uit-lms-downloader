"""Shared by the window tests."""

import time

from uitlms.db import open_db, save_term
from uitlms.runs import record_run


def pump_until(app, cond, seconds=30.0):
    """Run the window until cond() holds. Returns as soon as it does; the long limit is
    for slow machines (CI runners scanning every new file), not a wait."""
    end = time.time() + seconds
    while time.time() < end and not cond():
        app.win.update()
        time.sleep(0.02)
    return cond()


def terms_world(app):
    """Layout 3 on disk: CST-3115 in Semester 5 (worked out), CST-2402 in Semester 4 (by hand)."""
    app.cfg["layout"] = 3
    root = app.root_dir()
    db = open_db(root)
    for site, code, sem, src, t in (("lms", "CST-3115", 5, "time", 1_765_000_000),
                                    ("archive", "CST-2402", 4, "you", 1_750_000_000),
                                    ("archive", "CST-1101", 1, "time", 1_700_000_000)):
        course = f"{'UIT_lms' if site == 'lms' else 'Archive'}/Semester {sem}/{code}"
        rel = f"{course}/Lecture/{code}.pdf"
        (root / rel).parent.mkdir(parents=True)
        (root / rel).write_bytes(code.encode())
        db.execute("INSERT INTO files(site, key, course, category, week, module, filename, rel_path,"
                   " status, sha256, time_created) VALUES(?,?,?,'Lectures','00 General','',?,?,'new',?,?)",
                   (site, f"k-{code}", course, f"{code}.pdf", rel, code, t))
        db.execute("INSERT INTO sorting VALUES(?,?,'Lectures','name',1,?,'[]')", (site, f"k-{code}", code))
        save_term(db, f"{site}:{code}", t, sem, src)
    db.commit()
    db.close()
    return root


def one_file(app):
    """One lecture on disk and in the database."""
    root = app.root_dir()
    course = "Semester 4/CST-4104 Artificial Intelligence"
    old = f"{course}/Lectures/AI.pdf"
    (root / old).parent.mkdir(parents=True)
    (root / old).write_bytes(b"ai")
    db = open_db(root)
    db.execute("INSERT INTO files(site, key, course, category, week, module, filename, rel_path, status,"
               " sha256) VALUES('lms','k1',?,'Lectures','02 Tutorials','AI Note','AI.pdf',?,'new','h')",
               (course, old))
    db.commit()
    db.close()
    return root, course, old


def record(app, ago=0, problems=(), **counts):
    """Store a check, so many seconds ago, the way the daily check in the background would."""
    db = open_db(app.root_dir())
    record_run(db, 0, counts, problems=problems, ok=not problems)
    db.execute("UPDATE runs SET finished=? WHERE id=(SELECT MAX(id) FROM runs)", (int(time.time()) - ago,))
    db.commit()
    db.close()


def ask_for(app, *names):
    """Files that wait for the student's OK in the Queue."""
    db = open_db(app.root_dir())
    for n in names:
        db.execute("INSERT INTO files(site, key, course, category, week, module, filename, status, size)"
                   " VALUES('lms',?,'CST-3115','Lectures','','',?,'pending',10)", (n, n))
        db.execute("INSERT INTO asks(site, key, reason) VALUES('lms',?,'large file')", (n,))
    db.commit()
    db.close()
