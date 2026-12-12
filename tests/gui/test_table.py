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
def table():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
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
    yield t
    root.destroy()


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
