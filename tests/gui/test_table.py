import tkinter as tk

import pytest

from uitlms.gui.table import Column, DataTable, SelectionModel
from uitlms.gui.theme import Theme


def test_selection_browse_single():
    s = SelectionModel("browse")
    s.click(1)
    s.click(3, ctrl=True)
    assert s.selected == {3}


def test_selection_ctrl_toggles():
    s = SelectionModel("extended")
    s.click(1)
    s.click(3, ctrl=True)
    s.click(1, ctrl=True)
    assert s.selected == {3}


def test_selection_shift_range():
    s = SelectionModel("extended")
    s.click(2)
    s.click(5, shift=True)
    assert s.selected == {2, 3, 4, 5}


def test_select_all():
    s = SelectionModel("extended")
    s.select_all(4)
    assert s.selected == {0, 1, 2, 3}


@pytest.fixture
def table(host):
    root = host
    th = Theme("light", 1.0, {"Segoe UI"})
    cols = [Column("choice", "Choice", 90, kind="pill"),
            Column("file", "File", 200, stretch=True, kind="file"),
            Column("size", "Size", 70, align="e", kind="num")]
    t = DataTable(root, th, cols, selectmode="extended")
    t.pack(fill="both", expand=True)
    rows = [{"id": f"r{i}", "choice": ("Ask later", "neutral"), "file": (f"f{i}.pdf", None, None),
             "size": f"{i} MB"} for i in range(5)]
    t.set_rows(rows)
    root.update()
    return t


def test_set_rows_resets_selection(table):
    table.selection.click(3)
    assert table.selected_ids() == ["r3"]
    table.set_rows([{"id": "a", "choice": ("Skip", "warning"), "file": ("a.zip", None, None),
                     "size": "1 MB"},
                    {"id": "b", "choice": ("Skip", "warning"), "file": ("b.zip", None, None),
                     "size": "2 MB"}])
    assert table.selected_ids() == []


def test_update_row_changes_value(table):
    table.update_row("r2", choice=("Download", "success"))
    assert table.rows[2]["choice"] == ("Download", "success")


def test_columns_shrink_to_fit_narrow_width(table):
    widths = table._widths(200)
    assert sum(widths) <= 200
    assert all(w > 0 for w in widths)


@pytest.fixture
def shown(table):
    """The table in a visible window, so it has a real size and draws its rows."""
    top = table.winfo_toplevel()
    top.deiconify()
    top.geometry("600x400")
    for _ in range(5):
        top.update()
    assert table.body.find_withtag("r0")
    yield table
    top.withdraw()


def test_hover_repaints_rows_without_full_redraw(shown, monkeypatch):
    table = shown
    from types import SimpleNamespace
    draws = []
    monkeypatch.setattr(table, "redraw", lambda: draws.append(1))
    table._on_motion(SimpleNamespace(x=20, y=table.rh * 2 + 5))
    table._on_motion(SimpleNamespace(x=20, y=table.rh * 3 + 5))
    assert draws == []
    hover = table.theme.c["row_hover"]
    fills = {table.body.itemcget(i, "fill") for i in table.body.find_withtag("r3")
             if table.body.type(i) == "rectangle"}
    assert hover in fills
    old = {table.body.itemcget(i, "fill") for i in table.body.find_withtag("r2")
           if table.body.type(i) == "rectangle"}
    assert hover not in old


def test_redraw_reuses_text_measurements(shown, monkeypatch):
    import uitlms.gui.table as tmod
    table = shown
    long = "အခန်း ၁ - မိတ်ဆက် " * 20
    table.set_rows([{"id": i, "choice": ("Skip", "warning"), "file": (f"{long}{i}.pdf", None, None),
                     "size": "1 MB"} for i in range(5)])
    table.update()
    calls = []
    real = tmod.measure
    monkeypatch.setattr(tmod, "measure", lambda w, f, s: calls.append(s) or real(w, f, s))
    table.redraw()
    assert table.body.find_withtag("r4")
    assert calls == []


def test_right_click_reports_row(shown):
    from types import SimpleNamespace
    got = []
    shown.on_right_click = lambda rid, x, y: got.append((rid, x, y))
    shown._on_right(SimpleNamespace(x=20, y=shown.rh * 2 + 5, x_root=100, y_root=200))
    assert got == [("r2", 100, 200)]
    assert shown.selected_ids() == ["r2"]
