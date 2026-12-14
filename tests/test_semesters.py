from datetime import datetime

import pytest

from uitlms.semesters import (
    DAY,
    active_time,
    assign_semesters,
    course_key,
    course_name,
    latest_semester,
    shift_semesters,
    tag_semester,
    term_index,
    timeline,
)


def ts(y, m, d=15):
    return int(datetime(y, m, d, 12).timestamp())


T0 = ts(2023, 11)            # mid-November 2023
NOW = T0 + 30 * DAY


def around(t, n, spread=20):
    """n upload times spread over `spread` days ending at t."""
    return [t - i * spread * DAY // max(n - 1, 1) for i in range(n)]


# ---------------------------------------------------------------- active time
def test_stray_late_upload_does_not_decide():
    times = around(T0, 10) + [T0 + 300 * DAY]          # one file re-uploaded a year later
    assert abs(active_time(times) - (T0 - 10 * DAY)) <= DAY


def test_old_reused_files_do_not_decide():
    old = around(T0 - 365 * DAY, 8)                     # last year's files on a reused page
    new = around(T0, 6)                                 # this term's new lectures
    assert abs(active_time(old + new) - (T0 - 10 * DAY)) <= DAY


def test_small_course_uses_its_latest_file():
    assert active_time([T0 - 300 * DAY, T0]) == T0      # 1 of 2 files is >= 25%


def test_quarter_of_files_is_enough():
    times = around(T0 - 200 * DAY, 6) + [T0, T0 - DAY]  # 2 of 8 files = 25%
    assert T0 - DAY <= active_time(times) <= T0


def test_startdate_wins_when_later():
    assert active_time(around(T0 - 365 * DAY, 5), startdate=T0) == T0
    assert active_time(around(T0, 5), startdate=T0 - 365 * DAY) == T0 - 10 * DAY


def test_no_files_uses_startdate_else_now():
    assert active_time([], startdate=T0) == T0
    assert active_time([0, None], now=NOW) == NOW


def test_scattered_files_fall_back_to_median():
    times = [T0 - i * 200 * DAY for i in range(7)]      # every file on its own
    assert active_time(times) == sorted(times)[3]


# ---------------------------------------------------------------- the UIT calendar
@pytest.mark.parametrize("a,b,same", [
    ((2024, 11, 1), (2025, 3, 31), True),     # Semester 1: 1 Nov to about March
    ((2024, 11, 1), (2025, 4, 30), True),     # ... running over into April
    ((2025, 4, 30), (2025, 5, 1), False),     # next one starts 1 June (May: getting ready)
    ((2025, 6, 1), (2025, 9, 30), True),
    ((2025, 6, 1), (2025, 10, 20), True),     # ... running over into October
    ((2025, 10, 20), (2025, 10, 21), False),  # late October: next November's term
])
def test_term_index_follows_uit_calendar(a, b, same):
    assert (term_index(ts(*a)) == term_index(ts(*b))) is same


def test_terms_are_consecutive():
    idx = [term_index(ts(*d)) for d in ((2024, 12), (2025, 7), (2025, 12), (2026, 7), (2026, 12))]
    assert idx == list(range(idx[0], idx[0] + 5))
    assert idx[0] % 2 == 0                               # November terms are even


@pytest.mark.parametrize("texts,sem", [
    (("2026-2027-T1-Y3-KE-CS-3115", "CS-3115 Analysis of Algorithms"), 5),
    (("2027-2028-T2-Y4-SE-CST-4201",), 8),
    (("Y2-T2 Networking",), 4),
    (("2026-2027-T1-Y1-CST-1101",), 1),
    (("CST-4104 Artificial Intelligence - 2026S2D",), None),
    (("CST-2101-SEM-II-D", "CST-1201-D"), None),
])
def test_tag_semester(texts, sem):
    assert tag_semester(*texts) == sem


# ---------------------------------------------------------------- assigning
MINE = {  # Semesters 1-4 on the archive, Semester 5 on the new LMS
    "archive:CST-1201": ts(2025, 1, 20), "archive:CST-1401": ts(2025, 2, 5),
    "archive:CST-2101": ts(2025, 7, 10), "archive:CST-2402": ts(2025, 9, 1),
    "archive:CST-3102": ts(2025, 12, 10), "archive:CST-3304": ts(2026, 2, 1),
    "archive:CST-4104": ts(2026, 7, 28), "archive:CST-4405": ts(2026, 8, 11),
    "lms:CS-3115": ts(2026, 12, 11), "lms:CS-3112": ts(2026, 11, 20),
}
LMS_ONLY = {k: v for k, v in MINE.items() if k.startswith("lms:")}
NOW_DEC26 = ts(2026, 12, 14)


def sems(got, *keys):
    return [got[k] for k in keys]


def test_my_courses_from_both_sites():
    got = assign_semesters(MINE, now=NOW_DEC26)
    assert sems(got, "archive:CST-1201", "archive:CST-2402", "archive:CST-3304",
                "archive:CST-4104", "lms:CS-3115", "lms:CS-3112") == [1, 2, 3, 4, 5, 5]


def test_year_term_tag_places_lms_only_student():
    got = assign_semesters(LMS_ONLY, now=NOW_DEC26, tags={"lms:CS-3115": 5})
    assert got == {"lms:CS-3115": 5, "lms:CS-3112": 5}


def test_account_start_places_lms_only_student():
    got = assign_semesters(LMS_ONLY, now=NOW_DEC26, account_start=ts(2024, 10, 28))
    assert got == {"lms:CS-3115": 5, "lms:CS-3112": 5}
    # An account made in the June term still starts at the next November: Semester 1.
    got = assign_semesters(LMS_ONLY, now=NOW_DEC26, account_start=ts(2024, 7, 1))
    assert got["lms:CS-3115"] == 5


def test_first_year_student():
    first = {"lms:CST-1101": ts(2026, 12, 1), "lms:CST-1201": ts(2026, 11, 20)}
    assert set(assign_semesters(first, now=NOW_DEC26, account_start=ts(2026, 10, 30)).values()) == {1}
    assert set(assign_semesters(first, now=NOW_DEC26).values()) == {1}


def test_earliest_course_in_june_term_is_semester_2():
    got = assign_semesters({"a": ts(2025, 7, 1), "b": ts(2025, 12, 1)}, now=NOW_DEC26)
    assert got == {"a": 2, "b": 3}


def test_a_term_without_courses_still_counts():
    got = assign_semesters({"a": ts(2025, 1, 10), "b": ts(2025, 12, 10)}, now=NOW_DEC26)
    assert got == {"a": 1, "b": 3}                       # nothing seen in June 2025: still Sem 2


def test_current_semester_setting_wins():
    got = assign_semesters(LMS_ONLY, current=5, now=NOW_DEC26, account_start=ts(2026, 10, 1))
    assert got == {"lms:CS-3115": 5, "lms:CS-3112": 5}
    got = assign_semesters({"x": ts(2026, 7, 1)}, current=5, now=NOW_DEC26)
    assert got == {"x": 4}


def test_evidence_order():
    one = {"lms:CS-3115": ts(2026, 12, 1)}
    assert assign_semesters(one, now=NOW_DEC26, tags={"lms:CS-3115": 5},
                            account_start=ts(2026, 11, 1)) == {"lms:CS-3115": 5}   # tag > account
    assert assign_semesters(one, now=NOW_DEC26, account_start=ts(2025, 11, 1),
                            current=4) == {"lms:CS-3115": 4}                         # setting > all


def test_new_courses_follow_stored_ones():
    known = {"lms:CS-3115": (ts(2026, 12, 1), 5, "time")}
    got = assign_semesters({"n1": ts(2027, 1, 10), "n2": ts(2027, 7, 1), "n3": ts(2027, 12, 1),
                            "old": ts(2025, 12, 1)}, known, now=ts(2028, 1, 1))
    assert got == {"n1": 5, "n2": 6, "n3": 7, "old": 3}


def test_hand_set_course_is_not_used_to_count():
    known = {"lms:CS-3115": (ts(2026, 12, 1), 2, "you")}
    got = assign_semesters({"lms:CS-3112": ts(2026, 11, 20)}, known, now=NOW_DEC26,
                           tags={"lms:CS-3112": 5})
    assert got == {"lms:CS-3112": 5}


def test_known_courses_keep_their_semester():
    known = {"lms:CS-3115": (T0, 2, "time")}
    assert assign_semesters({"lms:CS-3115": T0 + 400 * DAY}, known, now=NOW) == {}


def test_courses_without_dates_do_not_set_semester_1():
    acts = dict(MINE, **{"archive:EMPTY": NOW_DEC26})     # no files, no start date: "now"
    got = assign_semesters(acts, now=NOW_DEC26, weak={"archive:EMPTY"})
    assert got["archive:CST-1201"] == 1 and got["archive:EMPTY"] == 5


def test_never_below_one():
    got = assign_semesters({"x": ts(2024, 1, 1), "y": ts(2026, 12, 1)}, now=NOW_DEC26,
                           tags={"y": 1})
    assert got == {"x": 1, "y": 1}


# ---------------------------------------------------------------- manual fixes
def test_shift_moves_only_time_courses():
    terms = {"a": (T0, 5, "time"), "b": (T0 - 182 * DAY, 4, "time"), "c": (T0, 3, "you"),
             "d": (T0 - 728 * DAY, 1, "time")}
    assert shift_semesters(terms, -1) == {"a": 4, "b": 3, "d": 1}
    assert shift_semesters(terms, 2) == {"a": 7, "b": 6, "d": 3}
    assert shift_semesters(terms, 0) == {}


def test_latest_semester_is_the_latest_time_course():
    terms = {"a": (T0, 5, "time"), "b": (T0 - 182 * DAY, 4, "time"), "c": (T0 + DAY, 9, "you")}
    assert latest_semester(terms) == 5
    assert latest_semester({}) is None


def test_timeline_groups_by_semester():
    terms = {"lms:CST-3115": (T0, 5, "time"), "lms:CST-3201": (T0 - 12 * DAY, 5, "time"),
             "archive:CST-2402": (T0 - 182 * DAY, 4, "you")}
    assert timeline(terms) == [(4, ["CST-2402"], T0 - 182 * DAY, T0 - 182 * DAY),
                               (5, ["CST-3115", "CST-3201"], T0 - 12 * DAY, T0)]


# ---------------------------------------------------------------- course keys
@pytest.mark.parametrize("texts,key", [
    (("CST-3115-Sec-D", "CST-3115 Software Engineering"), "lms:CST-3115"),
    (("English", "English for Communication"), "lms:English for Communication"),
    (("UIT_lms/Semester 5/CST-3115",), "lms:CST-3115"),
    (("UIT_lms/Semester 5/English for Communication",), "lms:English for Communication"),
    (("2026-2027-T1-Y3-KE-CS-3115 - CS-3115 Analysis of Algorithms",), "lms:CS-3115"),
])
def test_course_key(texts, key):
    assert course_key("lms", *texts) == key
    assert course_name(key) == key.split(":", 1)[1]
