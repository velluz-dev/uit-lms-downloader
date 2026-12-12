import json

import pytest

import uitlms.config as config


def test_save_config_is_atomic(tmp_path, monkeypatch):
    monkeypatch.setenv("UITLMS_HOME", str(tmp_path))
    config.save_config({"a": 1})
    p = config.config_path()
    assert json.loads(p.read_text(encoding="utf-8")) == {"a": 1}
    assert [x.name for x in p.parent.iterdir()] == ["config.json"]

    def boom(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(config.os, "replace", boom)
    with pytest.raises(OSError):
        config.save_config({"a": 2})
    assert json.loads(p.read_text(encoding="utf-8")) == {"a": 1}      # old settings intact
