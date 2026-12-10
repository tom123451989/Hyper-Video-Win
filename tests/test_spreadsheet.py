"""Automated unit & PySide6 GUI tests for HyperSheets Grid workspace & spreadsheet engine."""

from __future__ import annotations

import json
import os
import sys
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTableWidgetSelectionRange

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from core.database import JobDatabase
from core.spreadsheet_engine import (
    active_sheet,
    add_sheet,
    col_index_to_label,
    col_label_to_index,
    compute_selection_stats,
    create_sample_reference_workbook,
    create_starter_workbook,
    delete_col,
    delete_row,
    delete_sheet,
    delete_workbook_from_db,
    duplicate_sheet,
    duplicate_workbook_in_db,
    evaluate_sheet,
    export_sheet_to_csv,
    export_workbook_to_json,
    export_workbook_to_xlsx,
    find_matching_cells,
    import_csv_to_workbook,
    import_json_to_workbook,
    import_xlsx_to_workbook,
    insert_col,
    insert_row,
    list_workbooks_from_db,
    load_workbook_from_db,
    merge_range,
    parse_tsv_text,
    range_to_tsv,
    render_sheet_to_html,
    rename_sheet,
    save_workbook_to_db,
    sort_sheet_rows,
)
from gui.main_window import MainWindow


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


def test_column_label_conversions():
    assert col_index_to_label(0) == "A"
    assert col_index_to_label(25) == "Z"
    assert col_index_to_label(26) == "AA"
    assert col_index_to_label(701) == "ZZ"
    assert col_label_to_index("A") == 0
    assert col_label_to_index("Z") == 25
    assert col_label_to_index("aa") == 26
    assert col_label_to_index("ZZ") == 701


def test_formula_engine_evaluation_cross_sheet_and_errors():
    wb = create_starter_workbook("Formula Test")
    s1 = active_sheet(wb)
    s2 = add_sheet(wb, "Rates")
    wb["activeSheetId"] = s1["id"]

    s2["cells"]["A1"] = {"raw": "100"}
    s1["cells"] = {
        "A1": {"raw": "10"},
        "A2": {"raw": "20"},
        "A3": {"raw": "30"},
        "A4": {"raw": "Bytedance"},
        "A5": {"raw": "Bytedance"},
        "B1": {"raw": "=SUM(A1:A3)", "numFmt": "currency_inr"},
        "B2": {"raw": "=AVERAGE(A1:A3)"},
        "B3": {"raw": "=IF(B1>50, \"Pass\", \"Fail\")"},
        "B4": {"raw": "=COUNTIF(A4:A5, \"Bytedance\")"},
        "B5": {"raw": "=SUMIF(A4:A5, \"Bytedance\", A1:A2)"},
        "B6": {"raw": "=A1*2 + Rates!A1"},
        "B7": {"raw": "=2^3 + ROUND(SQRT(16), 0)"},
        "C1": {"raw": "=10/0"},
        "C2": {"raw": "=IFERROR(C1, 999)"},
        "C3": {"raw": "=C4"},
        "C4": {"raw": "=C3"},
        "C5": {"raw": "=UNKNOWN_FN(1)"},
        "D1": {"raw": "=CONCAT(A4, \"-\", B4)"},
    }

    ev = evaluate_sheet(wb, s1["id"])
    assert ev["B1"]["numeric"] == 60.0
    assert ev["B1"]["display"] == "₹60.00"
    assert ev["B2"]["numeric"] == 20.0
    assert ev["B3"]["display"] == "Pass"
    assert ev["B4"]["numeric"] == 2.0
    assert ev["B5"]["numeric"] == 30.0
    assert ev["B6"]["numeric"] == 120.0
    assert ev["B7"]["numeric"] == 12.0
    assert ev["C1"]["error"] == "#DIV/0!"
    assert ev["C2"]["numeric"] == 999.0
    assert ev["C3"]["error"] == "#CYCLE!"
    assert ev["C5"]["error"] == "#NAME?"
    assert ev["D1"]["display"] == "Bytedance-2"

    stats = compute_selection_stats(ev, ["A1", "A2", "A3"])
    assert stats["numericCount"] == 3
    assert stats["sum"] == 60.0
    assert stats["avg"] == 20.0
    assert stats["max"] == 30.0


def test_structural_merges_shift_sort_and_search():
    wb = create_sample_reference_workbook()
    sh = active_sheet(wb)
    ev = evaluate_sheet(wb, sh["id"])
    # Merged range B3:B5 (0-based r=2, c=1, span 3x1) exists
    assert [2, 1, 3, 1] in sh["merges"]
    # Formula totals evaluate cleanly across 23 sample members
    tot_hits = find_matching_cells(sh, ev, "Total Listed")
    assert len(tot_hits) == 1
    tot_r = tot_hits[0][0]
    assert ev[f"C{tot_r + 1}"]["numeric"] == 23.0

    # Insert row above row index 2 shifts merge [2, 1, 3, 1] -> [3, 1, 3, 1] and summary formula!
    insert_row(sh, 2)
    assert [3, 1, 3, 1] in sh["merges"]
    ev_after = evaluate_sheet(wb, sh["id"])
    assert ev_after[f"C{tot_r + 2}"]["numeric"] == 23.0

    delete_row(sh, 2)
    assert [2, 1, 3, 1] in sh["merges"]

    # Insert/delete col
    insert_col(sh, 0)
    assert [2, 2, 3, 1] in sh["merges"]
    delete_col(sh, 0)
    assert [2, 1, 3, 1] in sh["merges"]

    # Sort numeric test sheet
    wb_sort = create_starter_workbook("Sort Test")
    s_sort = active_sheet(wb_sort)
    s_sort["cells"] = {
        "A1": {"raw": "Beta"}, "B1": {"raw": "30"},
        "A2": {"raw": "Alpha"}, "B2": {"raw": "5"},
        "A3": {"raw": "Gamma"}, "B3": {"raw": "100"},
    }
    sort_sheet_rows(s_sort, 0, 0, 2, 1, sort_col=1, ascending=True)
    assert s_sort["cells"]["A1"]["raw"] == "Alpha"
    assert s_sort["cells"]["B3"]["raw"] == "100"
    sort_sheet_rows(s_sort, 0, 0, 2, 1, sort_col=0, ascending=False)
    assert s_sort["cells"]["A1"]["raw"] == "Gamma"


def test_sqlite_persistence_and_xlsx_csv_json_html_roundtrip(tmp_path):
    db_file = str(tmp_path / "sheets_persist.db")
    db = JobDatabase(db_file)

    wb = create_sample_reference_workbook("Client Love List")
    sh = active_sheet(wb)
    sh["freezeRows"] = 2
    save_workbook_to_db(db, wb, set_active=True)

    wb2 = create_starter_workbook("Budget Sheet")
    save_workbook_to_db(db, wb2, set_active=False)

    listed = list_workbooks_from_db(db)
    assert len(listed) == 2

    reloaded = load_workbook_from_db(db, wb["id"])
    assert reloaded["name"] == "Client Love List"
    assert active_sheet(reloaded)["freezeRows"] == 2
    assert len(active_sheet(reloaded)["merges"]) >= 6

    # Duplicate & Delete in DB
    dup = duplicate_workbook_in_db(db, reloaded)
    assert dup["id"] != reloaded["id"]
    assert "(Copy)" in dup["name"]
    delete_workbook_from_db(db, dup["id"])
    assert len(list_workbooks_from_db(db)) == 2
    db.close()

    # Export & Re-import Excel (.xlsx) preserving merges, colors, borders, freeze panes & formulas
    xlsx_path = str(tmp_path / "export_test.xlsx")
    export_workbook_to_xlsx(reloaded, xlsx_path)
    assert os.path.isfile(xlsx_path)
    imported_xl = import_xlsx_to_workbook(xlsx_path)
    ish = active_sheet(imported_xl)
    assert ish["freezeRows"] == 2
    assert ish["cells"]["A2"]["bg"] == "#B6D7A8"
    assert ish["cells"]["A2"]["bold"] is True
    assert [2, 1, 3, 1] in ish["merges"]
    assert any(c.get("raw", "").startswith("=SUM(") for c in ish["cells"].values())

    # Export CSV / TSV / JSON / HTML
    ev = evaluate_sheet(reloaded, sh["id"])
    csv_path = str(tmp_path / "export_test.csv")
    tsv_path = str(tmp_path / "export_test.tsv")
    export_sheet_to_csv(sh, ev, csv_path, ",")
    export_sheet_to_csv(sh, ev, tsv_path, "\t")
    csv_wb = import_csv_to_workbook(csv_path)
    assert csv_wb["sheets"][0]["cells"]["B2"]["raw"] == "Group"

    raw_json = export_workbook_to_json(reloaded)
    json_wb = import_json_to_workbook(raw_json)
    assert json_wb["name"] == "Client Love List"

    html_out = render_sheet_to_html(reloaded, sh["id"], ev)
    assert 'rowspan="3"' in html_out
    assert "#FFF2CC" in html_out


def test_spreadsheet_gui_integration_clipboard_undo_merge_and_themes(qapp, tmp_path):
    db_path = str(tmp_path / "gui_sheets.db")
    win = MainWindow(db_path=db_path)

    # 1. Launch HyperSheets Grid from 6th Welcome card
    assert win.welcome_screen.btn_open_spreadsheet is not None
    win.welcome_screen.btn_open_spreadsheet.click()
    qapp.processEvents()
    assert win.app_stack.currentIndex() == 6

    ws = win.spreadsheet_workspace
    ws.table.setCurrentCell(0, 0)
    ws._on_cell_edited(0, 0, "10")
    ws._on_cell_edited(1, 0, "25")
    ws._on_cell_edited(2, 0, "=SUM(A1:A2)")
    qapp.processEvents()
    assert ws.table.item(2, 0).text() == "35"

    # Undo & Redo
    ws.undo()
    qapp.processEvents()
    assert ws.table.item(2, 0).text() == ""
    ws.redo()
    qapp.processEvents()
    assert ws.table.item(2, 0).text() == "35"

    # Style, Fill, Borders, Merge (also proves multi-cell selection persists across toolbar actions!)
    ws.table.setCurrentCell(0, 1)
    ws.table.setRangeSelected(QTableWidgetSelectionRange(0, 1, 2, 1), True)
    ws._apply_bg_color("#FFF2CC")
    ws._apply_fg_color("#111111")
    ws._apply_borders("outer", "thin")
    ws.toggle_merge_selection()
    qapp.processEvents()
    assert ws.table.rowSpan(0, 1) == 3

    # Cut / Copy / Paste TSV roundtrip
    ws.table.setCurrentCell(0, 0)
    ws.table.setRangeSelected(QTableWidgetSelectionRange(0, 0, 1, 0), True)
    ws.copy_selection()
    copied_tsv = qapp.clipboard().text() or ws._internal_clip_tsv
    assert parse_tsv_text(copied_tsv) == [["10"], ["25"]]
    ws.table.setCurrentCell(0, 3)
    ws.paste_at_cursor()
    qapp.processEvents()
    assert ws.table.item(0, 3).text() == "10"
    assert ws.table.item(1, 3).text() == "25"

    # Cut removes source values cleanly while preserving pasted destination
    ws.table.setCurrentCell(0, 3)
    ws.table.setRangeSelected(QTableWidgetSelectionRange(0, 3, 1, 3), True)
    ws.cut_selection()
    qapp.processEvents()
    assert ws.table.item(0, 3).text() == ""
    ws.table.setCurrentCell(0, 6)
    ws.paste_at_cursor()
    qapp.processEvents()
    assert ws.table.item(0, 6).text() == "10"
    assert ws.table.item(1, 6).text() == "25"

    # Fill Down check (with relative & $absolute ref formula)
    ws._on_cell_edited(0, 4, "=A1+$A$1")
    ws.table.setCurrentCell(0, 4)
    ws.table.setRangeSelected(QTableWidgetSelectionRange(0, 4, 2, 4), True)
    ws.fill_down_selection()
    qapp.processEvents()
    assert ws.table.item(0, 4).text() == "20"
    assert ws.table.item(1, 4).text() == "35"  # =A2+$A$1 -> 25 + 10

    # Find & Replace All
    ws.edit_find_q.setText("25")
    ws.edit_replace_q.setText("50")
    ws._replace_all()
    qapp.processEvents()
    assert ws.table.item(1, 0).text() == "50"
    assert ws.table.item(2, 0).text() == "60"  # =SUM(A1:A2) updates automatically!

    # Load Sample Reference Template, Add Sheet, Theme switches
    ws._on_load_sample_template()
    qapp.processEvents()
    assert "Bytedance" in range_to_tsv(active_sheet(ws.workbook), ws.evaluated, 0, 0, 5, 2)
    ws._on_add_sheet()
    assert len(ws.workbook["sheets"]) == 2
    rename_sheet(ws.workbook, ws.workbook["sheets"][1]["id"], "Summary")
    assert ws.workbook["sheets"][1]["name"] == "Summary"
    delete_sheet(ws.workbook, ws.workbook["sheets"][1]["id"])
    assert len(ws.workbook["sheets"]) == 1

    for theme_name in ("light", "neumorphism", "dark", "liquid_glass"):
        win.set_theme(theme_name)
        qapp.processEvents()

    # Save & Verify persistence across MainWindow restarts
    ws.save_now()
    saved_name = ws.workbook["name"]
    win.close()

    win2 = MainWindow(db_path=db_path)
    assert win2.spreadsheet_workspace.workbook["name"] == saved_name
    assert win2.spreadsheet_workspace.table.rowSpan(2, 1) == 3  # Bytedance merge preserved!
    win2.close()
