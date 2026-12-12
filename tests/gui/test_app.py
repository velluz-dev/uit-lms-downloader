import json

import pytest

from uitlms.config import DEFAULT_CONFIG
import uitlms.gui.app as appmod


@pytest.fixture
def app(host, tmp_path, monkeypatch):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["root"] = str(tmp_path / "UIT-LMS")
    cfg["theme"] = "light"
    monkeypatch.setenv("UITLMS_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(appmod, "load_config", lambda: cfg)
    monkeypatch.setattr(appmod, "save_config", lambda c: None)
    monkeypatch.setattr(appmod, "has_login", lambda s: False)
    monkeypatch.setattr(appmod, "load_login", lambda s: None)
    monkeypatch.setattr(appmod, "load_password", lambda s: None)
    a = appmod.App(autostart=False, root=host)
    host.update()
    yield a
    a.close()


def test_app_builds_without_logins(app):
    for key in ("home", "courses", "queue", "settings"):
        app.select_tab(key)
        app.win.update()
        assert app.state["tab"] == key
    assert app.account_text() == "Not logged in"


def test_theme_switch_keeps_busy_state(app):
    app.set_busy(True)
    app.set_theme("dark")
    app.win.update()
    home = app.pages["home"]
    assert app.theme.mode == "dark"
    assert not home.btn_sync.enabled
    assert home.btn_stop.enabled
    app.set_busy(False)
    assert app.pages["home"].btn_sync.enabled
