import pytest

from uitlms.semesters import (
    DAY,
    active_time,
    assign_semesters,
    course_key,
    course_name,
    latest_semester,
    number_terms,
    shift_semesters,
    split_terms,
    timeline,
)

T0 = 1_700_000_000          # mid-November 2023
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


# ---------------------------------------------------------------- terms
def test_split_terms_on_gaps_over_75_days():
    acts = {"a": T0, "b": T0 + 75 * DAY, "c": T0 + 151 * DAY, "d": T0 - 400 * DAY}
    assert split_terms(acts) == [["d"], ["a", "b"], ["c"]]
    assert split_terms({}) == []


def test_number_terms_from_one():
    assert number_terms([T0 - 600 * DAY, T0 - 400 * DAY, T0], now=NOW) == [1, 2, 3]


def test_number_terms_with_current_semester():
    assert number_terms([T0 - 400 * DAY, T0 - 200 * DAY, T0], current=5, now=NOW) == [3, 4, 5]


def test_number_terms_old_latest_term_counts_back():
    # Latest term ended a year ago: current semester 5 means that term was semester 3.
    assert number_terms([T0 - 200 * DAY, T0], current=5, now=T0 + 365 * DAY) == [2, 3]
    assert number_terms([T0], current=5, now=T0 + 150 * DAY) == [5]   # under ~6 months: no change


def test_number_terms_never_below_one():
    assert number_terms([T0 - 600 * DAY, T0 - 400 * DAY, T0 - 200 * DAY, T0], current=2,
                        now=NOW) == [1, 1, 1, 2]


# ---------------------------------------------------------------- assigning
def five_terms():
    """Archive: 4 terms half a year apart; current LMS: 1 term."""
    acts = {}
    for i, codes in enumerate([("CST-1101", "CST-1201"), ("CST-1301", "CST-1401"),
                               ("CST-2101", "CST-2202"), ("CST-2302", "CST-2402")]):
        for j, code in enumerate(codes):
            acts[f"archive:{code}"] = T0 - (4 - i) * 182 * DAY + j * 9 * DAY
    acts["lms:CST-3115"] = T0
    acts["lms:CST-3201"] = T0 - 12 * DAY
    return acts


def test_first_batch_numbers_terms_across_sites():
    got = assign_semesters(five_terms(), {}, now=NOW)
    assert got["archive:CST-1101"] == got["archive:CST-1201"] == 1
    assert got["archive:CST-2402"] == 4
    assert got["lms:CST-3115"] == got["lms:CST-3201"] == 5


def test_first_batch_with_current_semester():
    got = assign_semesters(five_terms(), {}, current=6, now=NOW)
    assert got["lms:CST-3115"] == 6 and got["archive:CST-1101"] == 2


def test_new_course_joins_nearest_term():
    known = {"lms:CST-3115": (T0, 5), "archive:CST-2402": (T0 - 182 * DAY, 4)}
    got = assign_semesters({"lms:CST-3999": T0 + 40 * DAY}, known, now=NOW)
    assert got == {"lms:CST-3999": 5}


def test_new_later_courses_start_next_semester_together():
    known = {"lms:CST-3115": (T0, 5)}
    got = assign_semesters({"lms:CST-3301": T0 + 200 * DAY, "lms:CST-3302": T0 + 230 * DAY,
                            "lms:CST-4101": T0 + 560 * DAY}, known, now=T0 + 600 * DAY)
    assert got["lms:CST-3301"] == got["lms:CST-3302"] == 6
    assert got["lms:CST-4101"] == 8                     # a year later: two semesters on


def test_new_earlier_course_goes_one_back_but_not_below_one():
    known = {"lms:CST-3115": (T0, 5), "archive:CST-1101": (T0 - 728 * DAY, 1)}
    got = assign_semesters({"archive:CST-2999": T0 - 300 * DAY,
                            "archive:CST-0001": T0 - 1000 * DAY}, known, now=NOW)
    assert got["archive:CST-0001"] == 1
    # Between two known courses, none within 75 days: count half-years from the nearest one.
    assert got["archive:CST-2999"] == 3


def test_known_courses_keep_their_semester():
    known = {"lms:CST-3115": (T0, 2)}                    # set by hand, say
    assert assign_semesters({"lms:CST-3115": T0 + 400 * DAY}, known, now=NOW) == {}


def test_courses_without_any_dates_do_not_make_a_term():
    acts = five_terms()
    acts["archive:EMPTY"] = NOW                          # no files, no start date: "now"
    got = assign_semesters(acts, {}, now=NOW, weak={"archive:EMPTY"})
    assert got["lms:CST-3115"] == 5
    assert got["archive:EMPTY"] == 5                     # placed next to the nearest term


def test_only_weak_courses_still_get_a_semester():
    assert assign_semesters({"lms:X": NOW}, {}, now=NOW, weak={"lms:X"}) == {"lms:X": 1}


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
])
def test_course_key(texts, key):
    assert course_key("lms", *texts) == key
    assert course_name(key) == key.split(":", 1)[1]
