import hashlib
import json
import sys

import pytest

from uitlms.config import DEFAULT_CONFIG
from uitlms.db import open_db
from uitlms.sync import Syncer

NEW_COURSE = "Semester 4/CST-4104 Artificial Intelligence"
OLD_COURSE = "LMS Archive/CST-4104 Artificial Intelligence - 2026S2D - CST-4104 Artificial Intelligence"


class FakeMoodle:
    base = "https://lms.example"

    def __init__(self, data=b"v1"):
        self.data = data

    def download(self, url, tmp):
        tmp.write_bytes(self.data)
        return hashlib.sha256(self.data).hexdigest()


def make(tmp_path, layout):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["root"] = str(tmp_path / "UIT-LMS")
    cfg["layout"] = layout
    cfg["notify"] = False
    s = Syncer(cfg, log=lambda m: None)
    s.root.mkdir(parents=True)
    db = open_db(s.root)
    s._build_hash_index(db)
    tmpdir = s.root / ".uitlms" / "tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    return s, db, tmpdir


def item(course, **kw):
    it = {"site": "archive", "key": "mod:56373:/AI.pdf", "course": course, "category": "Lectures",
          "week": "02 Tutorials", "sub": [], "module": "AI Note", "filename": "AI.pdf",
          "url": "https://lms.example/AI.pdf", "size": 2, "tc": 1765500000, "tm": 1765500000}
    it.update(kw)
    return it


def test_new_file_lands_in_new_layout(tmp_path):
    s, db, tmpdir = make(tmp_path, 2)
    s._process(FakeMoodle(), db, item(NEW_COURSE), tmpdir)
    rel = NEW_COURSE + "/Tutorials/AI.pdf"
    assert (s.root / rel).read_bytes() == b"v1"
    row = db.execute("SELECT category, rel_path FROM files").fetchone()
    assert (row["category"], row["rel_path"]) == ("Tutorials", rel)
    srt = db.execute("SELECT category, source, sure, sub FROM sorting").fetchone()
    assert (srt["category"], srt["source"], srt["sure"], json.loads(srt["sub"])) == \
        ("Tutorials", "section", 1, [])


def test_layout1_unchanged(tmp_path):
    s, db, tmpdir = make(tmp_path, 1)
    s._process(FakeMoodle(), db, item(OLD_COURSE), tmpdir)
    assert (s.root / OLD_COURSE / "Lectures" / "02 Tutorials" / "AI.pdf").exists()
    assert db.execute("SELECT count(*) FROM sorting").fetchone()[0] == 0


def test_unsure_file_follows_section_majority(tmp_path):
    s, db, tmpdir = make(tmp_path, 2)
    for i in (1, 2):
        s._process(FakeMoodle(f"t{i}".encode()), db,
                   item(NEW_COURSE, key=f"mod:{i}:/Tutorial_{i}.pdf", filename=f"Tutorial_{i}.pdf",
                        module=f"Tutorial {i}", week="07 Relations"), tmpdir)
    s._process(FakeMoodle(b"odd"), db, item(NEW_COURSE, key="mod:9:/data.csv", filename="data.csv",
                                            module="data", week="07 Relations"), tmpdir)
    assert (s.root / NEW_COURSE / "Tutorials" / "07 Relations" / "data.csv").exists()


def test_manual_type_survives_update(tmp_path):
    s, db, tmpdir = make(tmp_path, 2)
    s._process(FakeMoodle(b"v1"), db, item(NEW_COURSE), tmpdir)
    old, new = NEW_COURSE + "/Tutorials/AI.pdf", NEW_COURSE + "/Lectures/AI.pdf"
    (s.root / new).parent.mkdir(parents=True)
    (s.root / old).rename(s.root / new)
    db.execute("UPDATE files SET rel_path=?, category='Lectures'", (new,))
    db.execute("UPDATE sorting SET category='Lectures', source='you'")
    db.commit()
    s._build_hash_index(db)
    s._process(FakeMoodle(b"v2"), db, item(NEW_COURSE, tm=1765600000, size=3), tmpdir)
    assert (s.root / new).read_bytes() == b"v2"
    assert db.execute("SELECT rel_path FROM files").fetchone()[0] == new


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file locks")
def test_file_open_in_another_program_does_not_stop_the_sync(tmp_path):
    """PowerPoint keeps '~$name.pptx' locked while a lecture is open."""
    import _winapi
    s, db, _ = make(tmp_path, 3)
    locked, other = s.root / "~$DSLec1.pptx", s.root / "zz mine.pdf"
    locked.write_bytes(b"owner")
    other.write_bytes(b"mine")
    handle = _winapi.CreateFile(str(locked), _winapi.GENERIC_READ, 0, 0,
                                _winapi.OPEN_EXISTING, 0, 0)      # 0 = share with nobody
    try:
        with pytest.raises(PermissionError):
            locked.read_bytes()
        s._build_hash_index(db)
    finally:
        _winapi.CloseHandle(handle)
    assert s.hash_index == {hashlib.sha256(b"mine").hexdigest(): "zz mine.pdf"}
    assert [r[0] for r in db.execute("SELECT rel_path FROM local_hashes")] == ["zz mine.pdf"]


def test_collect_records_courses(tmp_path):
    s, db, tmpdir = make(tmp_path, 2)

    class M(FakeMoodle):
        def call(self, fn, **kw):
            return {"core_course_get_contents": [{"section": 2, "name": "Tutorials", "modules": []}],
                    "mod_assign_get_assignments": {"courses": []},
                    "mod_quiz_get_quizzes_by_courses": {"quizzes": []}}[fn]
    course = {"id": 7, "shortname": "CST-4104 Artificial Intelligence - 2026S2D",
              "fullname": "CST-4104 Artificial Intelligence"}
    s._collect(M(), "archive", [course], db)
    row = db.execute("SELECT * FROM courses").fetchone()
    assert (row["site"], row["id"], row["shortname"]) == ("archive", 7, course["shortname"])
    from uitlms.naming import course_folder
    assert row["folder"] == "LMS Archive/" + course_folder(course)


def test_sync_adds_new_semester(tmp_path, monkeypatch):
    import uitlms.sync as syncmod
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg.update(root=str(tmp_path / "UIT-LMS"), notify=False, semesters=[4], semesters_seen={"lms": [1, 2, 3, 4]})
    saved, logs, collected = [], [], []

    class M:
        def call(self, fn, **kw):
            return [{"id": 1, "shortname": "CST-4104", "fullname": "CST-4104 AI"},
                    {"id": 2, "shortname": "CST-5101", "fullname": "CST-5101 Compilers"}]

    monkeypatch.setattr(syncmod, "connect", lambda site, log: (M(), {"userid": 7}))
    monkeypatch.setattr(syncmod, "save_config", lambda c: saved.append(list(c["semesters"])))
    monkeypatch.setattr(Syncer, "_collect", lambda self, m, site, courses, db: collected.extend(
        c["shortname"] for c in courses) or [])
    Syncer(cfg, log=logs.append).run(sites=["lms"])
    assert cfg["semesters"] == [4, 5]
    assert saved and saved[0] == [4, 5]
    assert "CST-5101" in collected
    assert any("New semester 5 found" in m for m in logs)


def test_collect_uses_stored_course_folder(tmp_path):
    s, db, _ = make(tmp_path, 2)
    db.execute("INSERT INTO course_dirs VALUES('CST-2602', 'Semester 2/CST-2602 Myanmar Literature and Language')")

    class M:
        base = "https://lms.example"

        def call(self, fn, **kw):
            if fn == "core_course_get_contents":
                return [{"name": "01 Prose", "modules": [{"id": 5, "modname": "resource", "name": "Ch 1",
                         "contents": [{"type": "file", "fileurl": "u", "filename": "ch1.pptx"}]}]}]
            return {}

    course = {"id": 3, "shortname": "CST-2602", "fullname": "CST-2602 Myanmar Literature and Language (Social Communication)"}
    items = s._collect(M(), "lms", [course], db)
    assert items and items[0]["course"] == "Semester 2/CST-2602 Myanmar Literature and Language"


def _docx(title):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml",
                   '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f"<w:body><w:p><w:r><w:t>{title}</w:t></w:r></w:p></w:body></w:document>")
    return buf.getvalue()


def test_update_that_changes_type_cleans_up(tmp_path):
    s, db, tmpdir = make(tmp_path, 2)
    it = dict(key="mod:4:/handout.docx", filename="handout.docx", module="handout", week="07 Relations")
    s._process(FakeMoodle(_docx("Relations handout")), db, item(NEW_COURSE, **it), tmpdir)
    old = db.execute("SELECT rel_path FROM files").fetchone()[0]
    assert old == NEW_COURSE + "/Others/07 Relations/handout.docx"
    db.execute("INSERT INTO files(site, key, course, category, status, dup_of) "
               "VALUES('archive', 'mod:5:/copy.docx', ?, 'Others', 'duplicate', ?)", (NEW_COURSE, old))
    db.commit()
    s._process(FakeMoodle(_docx("Tutorial 3")), db, item(NEW_COURSE, tm=1765600000, size=9, **it), tmpdir)
    new = NEW_COURSE + "/Tutorials/07 Relations/handout.docx"
    assert (s.root / new).exists()
    assert not (s.root / NEW_COURSE / "Others").exists()          # emptied folder removed
    assert db.execute("SELECT dup_of FROM files WHERE key='mod:5:/copy.docx'").fetchone()[0] == new
