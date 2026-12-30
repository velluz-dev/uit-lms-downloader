import pytest

from uitlms.moodle import (Moodle, MoodleError, SiteUnreachable, _net_error, fetch_token,
                           reachable, requests)


def test_reachable_only_while_it_answers(lms):
    assert reachable("lms")
    for mode in ("drop", "busy"):
        lms.mode = mode
        assert not reachable("lms")
    lms.mode = "up"
    assert reachable("lms")
    assert set(lms.seen) == {"/login/token.php"}          # it only asks, it never logs in


@pytest.mark.parametrize("mode, says", [("drop", "Can't reach 127.0.0.1"),
                                        ("busy", "HTTP 503"),
                                        ("maintenance", "maintenance"),
                                        ("page", "web page")])
def test_site_that_cant_be_used(lms, mode, says):
    lms.mode = mode
    with pytest.raises(SiteUnreachable, match=says):
        Moodle(lms.url, "T").call("core_webservice_get_site_info")


def test_login_during_maintenance_says_so(lms):
    lms.mode = "maintenance"
    with pytest.raises(SiteUnreachable, match="maintenance"):
        fetch_token(lms.url, "b12-student", "pw")


def test_expired_token_is_not_unreachable(lms):
    lms.expired = True
    with pytest.raises(MoodleError) as e:
        Moodle(lms.url, "T").call("core_webservice_get_site_info")
    assert e.value.code == "invalidtoken"


def test_errors_never_show_the_token(lms, tmp_path):
    """A file's address carries the login token, so no error may repeat it."""
    m = Moodle(lms.url, "SECRET")
    lms.bad_files.add("bad.pdf")

    def fail(url):
        with pytest.raises(Exception) as e:
            m.download(url, tmp_path / "f")
        return e.value
    errors = [fail(f"{lms.url}/pluginfile.php/31/bad.pdf"), fail(f"{lms.url}/nowhere"), fail("")]
    lms.mode = "drop"
    errors.append(fail(f"{lms.url}/pluginfile.php/31/a.pdf"))
    assert "SECRET" not in " ".join(map(str, errors))
    assert [isinstance(e, SiteUnreachable) for e in errors] == [True, False, False, True]


def test_certificate_problem_keeps_its_hint():
    e = _net_error("https://lms.uit.edu.mm", requests.exceptions.SSLError("bad"))
    assert isinstance(e, SiteUnreachable) and "certificate of lms.uit.edu.mm" in str(e)
