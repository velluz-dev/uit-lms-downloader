from uitlms.gui.theme import CATEGORY, PALETTES, Theme, mix, resolve_mode


def test_light_tokens_match_brief():
    c = PALETTES["light"]
    assert (c["bg"], c["card"], c["card_alt"], c["border"], c["accent"], c["accent_hover"]) == \
        ("#F1F5F9", "#FFFFFF", "#F8FAFC", "#E2E8F0", "#0F766E", "#115E59")


def test_dark_has_same_keys_as_light():
    assert set(PALETTES["dark"]) == set(PALETTES["light"])
    assert set(CATEGORY["dark"]) == set(CATEGORY["light"])


def test_mix_endpoints_and_midpoint():
    assert mix("#000000", "#ffffff", 0) == "#000000"
    assert mix("#000000", "#ffffff", 1) == "#ffffff"
    assert mix("#000000", "#ffffff", 0.5) == "#808080"


def test_px_scales_and_never_zero():
    t = Theme("light", 2.0, set())
    assert t.px(10) == 20
    assert t.px(0.3) == 1
    assert t.px(0) == 0


def test_font_fallback_without_variable_fonts():
    t = Theme("light", 1.0, {"Segoe UI"})
    assert t.font("body")[0] == "Segoe UI"
    t2 = Theme("light", 1.0, {"Segoe UI", "Segoe UI Variable Text", "Segoe UI Variable Display"})
    assert t2.font("body")[0] == "Segoe UI Variable Text"
    assert t2.font("metric")[0] == "Segoe UI Variable Display"


def test_resolve_mode_passthrough():
    assert resolve_mode("light") == "light"
    assert resolve_mode("dark") == "dark"
    assert resolve_mode("system") in ("light", "dark")
