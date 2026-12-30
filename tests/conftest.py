import pytest

from fake_lms import FakeLms


@pytest.fixture
def lms(monkeypatch):
    """The app talks to this fake site instead of lms.uit.edu.mm."""
    site = FakeLms()
    monkeypatch.setenv("UITLMS_URL_LMS", site.url)
    yield site
    site.close()
