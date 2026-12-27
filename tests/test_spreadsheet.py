"""Automated unit & PySide6 GUI tests for HyperSheets Grid workspace & spreadsheet engine."""

from __future__ import annotations

import json
import os
import sys
import pytest
from PySide6.QtCore import QAbstractItemModel, Qt
from PySide6.QtWidgets import QApplication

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
    compute_autofill_values,
    evaluate_conditional_rules,
    extract_chart_series,
    get_validation_choices,
    build_pivot_summary,
    compute_pivot_summary,
    evaluate_sparkline_series,
    parse_table_text,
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
    assert win.tab_host.active_key() == "spreadsheet"

    ws = win.spreadsheet_workspace
    assert isinstance(ws.table.model(), QAbstractItemModel)
    assert ws.frozen_top_table.model() is ws.table.model()
    assert ws.frozen_left_table.model() is ws.table.model()
    assert ws.frozen_corner_table.model() is ws.table.model()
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
    ws.table.select_range(0, 1, 2, 1, True)
    ws._apply_bg_color("#FFF2CC")
    ws._apply_fg_color("#111111")
    ws._apply_borders("outer", "thin")
    ws.toggle_merge_selection()
    qapp.processEvents()
    assert ws.table.rowSpan(0, 1) == 3

    # Cut / Copy / Paste TSV roundtrip
    ws.table.setCurrentCell(0, 0)
    ws.table.select_range(0, 0, 1, 0, True)
    ws.copy_selection()
    copied_tsv = qapp.clipboard().text() or ws._internal_clip_tsv
    assert parse_tsv_text(copied_tsv) == [["10"], ["25"]]
    ws.table.setCurrentCell(0, 3)
    ws.paste_at_cursor()
    qapp.processEvents()
    assert ws.table.cell_value_at(0, 3) == "10"
    assert ws.table.cell_value_at(1, 3) == "25"

    # Cut removes source values cleanly while preserving pasted destination
    ws.table.setCurrentCell(0, 3)
    ws.table.select_range(0, 3, 1, 3, True)
    ws.cut_selection()
    qapp.processEvents()
    assert ws.table.cell_value_at(0, 3) == ""
    ws.table.setCurrentCell(0, 6)
    ws.paste_at_cursor()
    qapp.processEvents()
    assert ws.table.cell_value_at(0, 6) == "10"
    assert ws.table.cell_value_at(1, 6) == "25"

    # Fill Down check (with relative & $absolute ref formula)
    ws._on_cell_edited(0, 4, "=A1+$A$1")
    ws.table.setCurrentCell(0, 4)
    ws.table.select_range(0, 4, 2, 4, True)
    ws.fill_down_selection()
    qapp.processEvents()
    assert ws.table.cell_value_at(0, 4) == "20"
    assert ws.table.cell_value_at(1, 4) == "35"  # =A2+$A$1 -> 25 + 10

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


def test_v240_formulas_autofill_condformat_validation_freeze_charts(qapp, tmp_path):
    from gui.tab_spreadsheet import ROLE_COND_STYLE, ROLE_STYLE, SheetChartDialog
    from PySide6.QtWidgets import QComboBox, QStyleOptionViewItem

    # 1. VLOOKUP + Auto-Fill engine
    wb = create_starter_workbook("v2.4.0 Sheet")
    sh = active_sheet(wb)
    sh["cells"] = {
        "A1": {"raw": "SKU-1"}, "B1": {"raw": "Widget"}, "C1": {"raw": "150"},
        "A2": {"raw": "SKU-2"}, "B2": {"raw": "Gadget"}, "C2": {"raw": "275"},
        "E1": {"raw": '=VLOOKUP("SKU-2", A1:C2, 2, FALSE)'},
        "E2": {"raw": '=VLOOKUP("MISSING", A1:C2, 3, FALSE)'},
    }
    ev = evaluate_sheet(wb, sh["id"])
    assert ev["E1"]["display"] == "Gadget"
    assert ev["E2"]["error"] == "#N/A"

    assert compute_autofill_values([{"raw": "10"}, {"raw": "20"}], 3, "row") == ["30", "40", "50"]
    assert compute_autofill_values([{"raw": "2026-12-01"}], 2, "row") == ["2026-12-02", "2026-12-03"]
    assert compute_autofill_values([{"raw": "Task 1"}], 2, "row") == ["Task 2", "Task 3"]
    assert compute_autofill_values([{"raw": "=A1+$B$1"}], 2, "row") == ["=A2+$B$1", "=A3+$B$1"]

    # 2. Conditional Formatting rule evaluation never mutates raw cell styles
    rules = [{"range": "C1:C2", "op": ">", "value": "200", "bg": "#DFF6DD", "fg": "#107C41"}]
    assert evaluate_conditional_rules(rules, ev["C1"], 0, 2) == {}
    assert evaluate_conditional_rules(rules, ev["C2"], 1, 2) == {"bg": "#DFF6DD", "fg": "#107C41"}

    # 3. Validation + Chart series + Workspace GUI integration
    db_path = str(tmp_path / "sheets_v240.db")
    win = MainWindow(db_path=db_path)
    win.show()
    win.switch_app("spreadsheet")
    ws = win.spreadsheet_workspace
    ws._on_cell_edited(0, 0, "Month")
    ws._on_cell_edited(0, 1, "Sales")
    ws._on_cell_edited(1, 0, "Jan")
    ws._on_cell_edited(1, 1, "120")
    ws._on_cell_edited(2, 0, "Feb")
    ws._on_cell_edited(2, 1, "260")

    sh_gui = active_sheet(ws.workbook)
    sh_gui["condRules"] = [{"range": "B2:B3", "op": ">", "value": "200", "bg": "#FCE5CD", "fg": "#B45F06"}]
    sh_gui["validations"] = {"C2:C3": ["Open", "Closed", "Hold"]}
    ws._set_freeze(1, 1)
    qapp.processEvents()

    assert ws.table.item(2, 1).data(ROLE_COND_STYLE) == {"bg": "#FCE5CD", "fg": "#B45F06"}
    assert (ws.table.item(2, 1).data(ROLE_STYLE) or {}).get("bg", "") == ""
    assert get_validation_choices(sh_gui, 1, 2) == ["Open", "Closed", "Hold"]
    assert ws.frozen_top_table.isVisible() is True
    assert ws.frozen_left_table.isVisible() is True
    # Duplicate Row 1 must not stay visible below frozen_top_table!
    assert ws.table.isRowHidden(0) is True
    assert ws.table.isColumnHidden(0) is True

    # Delegate creates QComboBox editor for validated cell
    ed = ws.delegate.createEditor(ws.table, QStyleOptionViewItem(), ws.table.model().index(1, 2))
    assert isinstance(ed, QComboBox)

    # Auto-fill drag handle execution on grid
    ws.table.setCurrentCell(1, 1)
    ws.table.select_range(1, 1, 2, 1, True)
    ws.autofill_drag_to(3, 1)
    qapp.processEvents()
    assert ws.table.cell_value_at(3, 1) == "400"

    # Chart series extraction & SheetChartDialog rendering
    series = extract_chart_series(sh_gui, ws.evaluated, 0, 0, 3, 1)
    assert len(series["labels"]) >= 2 and len(series["series"]) >= 1
    chart_dlg = SheetChartDialog(series, parent=ws)
    for kind in ("bar", "line", "pie"):
        chart_dlg.set_chart_type(kind)
        qapp.processEvents()
    chart_dlg.close()

    ws.save_now()
    win.close()

    # Reopen and verify freeze, condRules, validations persisted in SQLite WAL
    win2 = MainWindow(db_path=db_path)
    sh2 = active_sheet(win2.spreadsheet_workspace.workbook)
    assert sh2.get("freezeRows") == 1 and sh2.get("freezeCols") == 1
    assert len(sh2.get("condRules", [])) == 1
    assert get_validation_choices(sh2, 1, 2) == ["Open", "Closed", "Hold"]
    win2.close()


def test_v5_named_ranges_sparkline_pivot_and_table_parse(tmp_path):
    from core.spreadsheet_engine import normalize_workbook

    # 1. Backwards-compatible default when absent from legacy workbook JSON
    legacy_wb = normalize_workbook({"id": "legacy1", "name": "Legacy", "sheets": []})
    assert legacy_wb["named_ranges"] == {}

    wb = create_starter_workbook("v5 Analytics")
    assert wb["named_ranges"] == {}
    s1 = active_sheet(wb)
    s2 = add_sheet(wb, "Rates")
    wb["activeSheetId"] = s1["id"]

    s2["cells"] = {"A1": {"raw": "100"}, "A2": {"raw": "200"}}
    s1["cells"] = {
        "A1": {"raw": "10"},
        "A2": {"raw": "25"},
        "A3": {"raw": "15"},
        "A4": {"raw": "50"},
        "B1": {"raw": "2"},
        "C1": {"raw": "=SUM(SALES)"},
        "C2": {"raw": "=AVERAGE(Sales)"},
        "C3": {"raw": "=MAX(sales)"},
        "C4": {"raw": "=SUM(rates_col) + tax"},
        "D1": {"raw": "=SPARKLINE(A1:A4)"},
        "D2": {"raw": '=SPARKLINE(Sales, "bar")'},
    }
    wb["named_ranges"] = {
        "SALES": "A1:A4",
        "Rates_Col": "Rates!A1:A2",
        "TAX": "B1",
    }

    ev = evaluate_sheet(wb, s1["id"])
    assert ev["C1"]["numeric"] == 100.0
    assert ev["C2"]["numeric"] == 25.0
    assert ev["C3"]["numeric"] == 50.0
    assert ev["C4"]["numeric"] == 302.0

    # Sparkline cell evaluation & helper
    assert ev["D1"]["error"] is None
    assert ev["D1"]["value"] == {"__sparkline__": True, "values": [10.0, 25.0, 15.0, 50.0], "mode": "line"}
    assert ev["D2"]["value"] == {"__sparkline__": True, "values": [10.0, 25.0, 15.0, 50.0], "mode": "bar"}
    assert evaluate_sparkline_series(s1, "=SPARKLINE(A1:A4)") == ([10.0, 25.0, 15.0, 50.0], "line")
    assert evaluate_sparkline_series(s1, '=SPARKLINE(A1:A4, "bar")') == ([10.0, 25.0, 15.0, 50.0], "bar")
    assert evaluate_sparkline_series(wb, '=SPARKLINE(Sales, "bar")') == ([10.0, 25.0, 15.0, 50.0], "bar")

    # SQLite & JSON roundtrip of named_ranges
    raw_json = export_workbook_to_json(wb)
    wb_json = import_json_to_workbook(raw_json)
    assert wb_json["named_ranges"]["SALES"] == "A1:A4"
    assert wb_json["named_ranges"]["RATES_COL"] == "Rates!A1:A2"

    db_file = str(tmp_path / "v5_sheets.db")
    db = JobDatabase(db_file)
    save_workbook_to_db(db, wb, set_active=True)
    reloaded = load_workbook_from_db(db, wb["id"])
    assert reloaded["named_ranges"]["SALES"] == "A1:A4"
    db.close()

    # 2. Pivot summary aggregations
    rows = [
        ["Region", "Revenue"],
        ["West", "120"],
        ["East", "80"],
        ["West", "30"],
        ["North", "200"],
        ["East", "20"],
    ]
    assert build_pivot_summary(rows, 0, 1, "SUM") == [
        ["Region", "SUM(Revenue)"],
        ["East", 100.0],
        ["North", 200.0],
        ["West", 150.0],
    ]
    assert build_pivot_summary(rows, 0, 1, "AVG") == [
        ["Region", "AVG(Revenue)"],
        ["East", 50.0],
        ["North", 200.0],
        ["West", 75.0],
    ]
    assert build_pivot_summary(rows, 0, 1, "COUNT") == [
        ["Region", "COUNT(Revenue)"],
        ["East", 2],
        ["North", 1],
        ["West", 2],
    ]
    assert build_pivot_summary(rows, 0, 1, "MIN") == [
        ["Region", "MIN(Revenue)"],
        ["East", 20.0],
        ["North", 200.0],
        ["West", 30.0],
    ]
    assert build_pivot_summary(rows, 0, 1, "MAX") == [
        ["Region", "MAX(Revenue)"],
        ["East", 80.0],
        ["North", 200.0],
        ["West", 120.0],
    ]

    # 3. CSV / TSV / Markdown pipe table parser
    md_table = (
        "| Item | Qty | Price |\n"
        "| :--- | ---: | ---: |\n"
        "| Apple | 3 | 1.50 |\n"
        "| Banana | 5 | 0.90 |\n"
    )
    assert parse_table_text(md_table) == [
        ["Item", "Qty", "Price"],
        ["Apple", "3", "1.50"],
        ["Banana", "5", "0.90"],
    ]
    assert parse_table_text("A,B\n1,2\n") == [["A", "B"], ["1", "2"]]
    assert parse_table_text("A\tB\n1\t2\n") == [["A", "B"], ["1", "2"]]


def test_v5_spreadsheet_gui_sparkline_named_ranges_pivot_import(qapp, tmp_path):
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtWidgets import QStyleOptionViewItem
    from gui.tab_spreadsheet import (
        NamedRangesDialog,
        PivotSummaryDialog,
        SparklineDelegate,
        TableImportDialog,
    )

    db_path = str(tmp_path / "gui_v5_sheets.db")
    win = MainWindow(db_path=db_path)
    win.switch_app("spreadsheet")
    ws = win.spreadsheet_workspace
    qapp.processEvents()

    # 1. SparklineDelegate installed on table & paints line/bar charts cleanly
    assert isinstance(ws.table.itemDelegate(), SparklineDelegate)
    assert ws.btn_named_ranges is not None
    assert ws.btn_pivot is not None
    assert ws.btn_import_table is not None

    # 2. Import Markdown pipe table into active sheet
    md_text = (
        "| Dept | Spend |\n"
        "| --- | --- |\n"
        "| Ops | 40 |\n"
        "| Eng | 100 |\n"
        "| Ops | 60 |\n"
    )
    ws.table.setCurrentCell(0, 0)
    ws.import_table_text(md_text, target_mode="a1")
    qapp.processEvents()
    assert ws.table.cell_value_at(0, 0) == "Dept"
    assert ws.table.cell_value_at(1, 0) == "Ops"
    assert ws.table.cell_value_at(2, 1) == "100"

    # 3. Named Ranges manager + formula recalculation
    ws._on_cell_edited(0, 2, "=SUM(SPEND)")
    qapp.processEvents()
    assert ws.table.cell_value_at(0, 2) == "#NAME?"

    nr_dlg = NamedRangesDialog(ws.workbook.get("named_ranges", {}), default_range="B2:B4", parent=ws)
    nr_dlg.edit_name.setText("Spend")
    nr_dlg.edit_range.setText("B2:B4")
    nr_dlg._on_add_or_update()
    assert nr_dlg.named_ranges == {"SPEND": "B2:B4"}
    nr_dlg.accept()
    ws.apply_named_ranges(nr_dlg.named_ranges)
    qapp.processEvents()
    assert ws.table.cell_value_at(0, 2) == "200"

    # 4. Sparkline cells + QPainter rendering
    ws._on_cell_edited(1, 2, "=SPARKLINE(SPEND)")
    ws._on_cell_edited(2, 2, '=SPARKLINE(SPEND, "bar")')
    qapp.processEvents()
    for row_idx in (1, 2):
        pm = QPixmap(120, 32)
        pm.fill(Qt.transparent)
        painter = QPainter(pm)
        opt = QStyleOptionViewItem()
        opt.rect = QRect(0, 0, 120, 32)
        ws.delegate.paint(painter, opt, ws.model.index(row_idx, 2))
        painter.end()
        assert not pm.toImage().isNull()

    # 5. Pivot Summary creates Pivot_1 sheet tab with sorted aggregation
    piv_dlg = PivotSummaryDialog([["Dept", "Spend"], ["Ops", "40"], ["Eng", "100"], ["Ops", "60"]], parent=ws)
    assert piv_dlg.combo_group_col.count() == 2
    ws.create_pivot_sheet(group_col=0, val_col=1, agg="SUM")
    qapp.processEvents()
    assert len(ws.workbook["sheets"]) == 2
    piv_sh = active_sheet(ws.workbook)
    assert piv_sh["name"] == "Pivot_1"
    assert piv_sh["cells"]["A1"]["raw"] == "Dept"
    assert piv_sh["cells"]["A2"]["raw"] == "Eng"
    assert piv_sh["cells"]["B2"]["raw"] == "100"
    assert piv_sh["cells"]["A3"]["raw"] == "Ops"
    assert piv_sh["cells"]["B3"]["raw"] == "100"

    # 6. Import into new sheet via TableImportDialog
    imp_dlg = TableImportDialog(parent=ws)
    imp_dlg.edit_text.setPlainText("Name,Score\nAlice,95\nBob,88\n")
    idx_new = imp_dlg.combo_target.findData("new_sheet")
    imp_dlg.combo_target.setCurrentIndex(idx_new)
    ws.import_table_text(imp_dlg.edit_text.toPlainText(), target_mode="new_sheet", sheet_name="Scores")
    qapp.processEvents()
    assert len(ws.workbook["sheets"]) == 3
    assert active_sheet(ws.workbook)["name"] == "Scores"
    assert active_sheet(ws.workbook)["cells"]["B2"]["raw"] == "95"

    win.close()


def test_v7_xlookup_ifs_pivot_and_undo_redo(qapp, tmp_path):
    from gui.tab_spreadsheet import PivotSummaryDialog

    # 1. XLOOKUP, IFS, VLOOKUP/TEXTJOIN polish & cross-sheet circular reference
    wb = create_starter_workbook("v7 Engine Test")
    s1 = active_sheet(wb)
    s2 = add_sheet(wb, "Rates")
    wb["activeSheetId"] = s1["id"]

    s2["cells"] = {
        "A1": {"raw": "USD"}, "B1": {"raw": "84"},
        "A2": {"raw": "EUR"}, "B2": {"raw": "91"},
        "A3": {"raw": "JPY"}, "B3": {"raw": "0.55"},
        "C1": {"raw": f"={s1['name']}!H1 + 1"},
    }
    s1["cells"] = {
        # Vertical lookup table
        "A1": {"raw": "10"}, "B1": {"raw": "Alpha"},
        "A2": {"raw": "20"}, "B2": {"raw": "Beta"},
        "A3": {"raw": "20"}, "B3": {"raw": "Beta-Last"},
        "A4": {"raw": "35"}, "B4": {"raw": "Gamma"},
        # Horizontal row vectors
        "C1": {"raw": "Q1"}, "D1": {"raw": "Q2"}, "E1": {"raw": "Q3"},
        "C2": {"raw": "100"}, "D2": {"raw": "250"}, "E2": {"raw": "400"},
        # XLOOKUP checks
        "F1": {"raw": '=XLOOKUP(20, A1:A4, B1:B4)'},                      # exact first match -> Beta
        "F2": {"raw": '=XLOOKUP(999, A1:A4, B1:B4, "Missing")'},         # if_not_found
        "F3": {"raw": '=XLOOKUP(999, A1:A4, B1:B4)'},                    # default #N/A
        "F4": {"raw": '=XLOOKUP(25, A1:A4, B1:B4, "No", -1)'},           # match_mode=-1 -> next smaller (20 -> Beta)
        "F5": {"raw": '=XLOOKUP(25, A1:A4, B1:B4, "No", 1)'},            # match_mode=1 -> next larger (35 -> Gamma)
        "F6": {"raw": '=XLOOKUP("Gam*", B1:B4, A1:A4, 0, 2)'},            # wildcard match_mode=2 -> 35
        "F7": {"raw": '=XLOOKUP("?eta", B1:B4, A1:A4, 0, 2)'},           # single-char wildcard ? -> 20
        "F8": {"raw": '=XLOOKUP(20, A1:A4, B1:B4, "No", 0, -1)'},        # reverse search_mode=-1 -> Beta-Last
        "F9": {"raw": '=XLOOKUP("Q2", C1:E1, C2:E2)'},                   # horizontal row vectors -> 250
        "F10": {"raw": '=XLOOKUP("EUR", Rates!A1:A3, Rates!B1:B3)'},     # cross-sheet lookup -> 91
        "F11": {"raw": '=XLOOKUP(10, A1:B2, B1:B2)'},                    # 2D non-1D -> #VALUE!
        "F12": {"raw": '=XLOOKUP(10, A1:A4, B1:B3)'},                    # length mismatch -> #VALUE!
        # IFS checks (including short-circuit on untaken 1/0 branches)
        "G1": {"raw": '=IFS(FALSE, 1/0, 2>1, "Second", TRUE, 1/0)'},     # short-circuits both untaken branches -> Second
        "G2": {"raw": '=IFS(1>5, "No", 2>9, "Nope")'},                   # no match -> #N/A
        "G3": {"raw": '=IFS(TRUE, "A", FALSE)'},                         # odd args -> #VALUE!
        "G4": {"raw": '=IFS(TRUE)'},                                     # <2 args -> #VALUE!
        # VLOOKUP / TEXTJOIN polish
        "A5": {"raw": ""}, "B5": {"raw": "BlankRow"},
        "A6": {"raw": "Zeta"}, "B6": {"raw": "99"},
        "G5": {"raw": '=VLOOKUP(0, A1:B4, 2, FALSE)'},                   # 0 must not match blank -> #N/A
        "G6": {"raw": '=TEXTJOIN("-", FALSE, "a", "", "b")'},             # keep empty -> a--b
        "G7": {"raw": '=TEXTJOIN("-", TRUE, "a", "", "b")'},              # ignore empty -> a-b
        "G8": {"raw": '=TEXTJOIN("-", TRUE)'},                           # <3 args -> #VALUE!
        "G9": {"raw": '=VLOOKUP("Alpha", A5:B6, 2, TRUE)'},              # approx must skip blank key -> #N/A
        # Cross-sheet circular reference
        "H1": {"raw": "=Rates!C1"},
    }

    ev = evaluate_sheet(wb, s1["id"])
    assert ev["F1"]["display"] == "Beta"
    assert ev["F2"]["display"] == "Missing"
    assert ev["F3"]["error"] == "#N/A"
    assert ev["F4"]["display"] == "Beta"
    assert ev["F5"]["display"] == "Gamma"
    assert ev["F6"]["numeric"] == 35.0
    assert ev["F7"]["numeric"] == 20.0
    assert ev["F8"]["display"] == "Beta-Last"
    assert ev["F9"]["numeric"] == 250.0
    assert ev["F10"]["numeric"] == 91.0
    assert ev["F11"]["error"] == "#VALUE!"
    assert ev["F12"]["error"] == "#VALUE!"

    assert ev["G1"]["display"] == "Second"
    assert ev["G2"]["error"] == "#N/A"
    assert ev["G3"]["error"] == "#VALUE!"
    assert ev["G4"]["error"] == "#VALUE!"

    assert ev["G5"]["error"] == "#N/A"
    assert ev["G6"]["display"] == "a--b"
    assert ev["G7"]["display"] == "a-b"
    assert ev["G8"]["error"] == "#VALUE!"
    assert ev["G9"]["error"] == "#N/A"
    assert ev["H1"]["error"] == "#CYCLE!"

    # 2. Pivot summary across SUM, AVG, COUNT, MIN, MAX, MEDIAN + include_total=True
    piv_rows = [
        ["Region", "Revenue"],
        ["West", "10"],
        ["East", "80"],
        ["West", "20"],
        ["West", "90"],
        ["North", "200"],
        ["East", "20"],
    ]
    assert compute_pivot_summary is build_pivot_summary
    assert compute_pivot_summary(piv_rows, 0, 1, "SUM", include_total=True) == [
        ["Region", "SUM(Revenue)"],
        ["East", 100.0],
        ["North", 200.0],
        ["West", 120.0],
        ["Grand Total", 420.0],
    ]
    assert compute_pivot_summary(piv_rows, 0, 1, "AVG", include_total=True) == [
        ["Region", "AVG(Revenue)"],
        ["East", 50.0],
        ["North", 200.0],
        ["West", 40.0],
        ["Grand Total", 70.0],
    ]
    assert compute_pivot_summary(piv_rows, 0, 1, "COUNT", include_total=True) == [
        ["Region", "COUNT(Revenue)"],
        ["East", 2],
        ["North", 1],
        ["West", 3],
        ["Grand Total", 6],
    ]
    assert compute_pivot_summary(piv_rows, 0, 1, "MIN", include_total=True) == [
        ["Region", "MIN(Revenue)"],
        ["East", 20.0],
        ["North", 200.0],
        ["West", 10.0],
        ["Grand Total", 10.0],
    ]
    assert compute_pivot_summary(piv_rows, 0, 1, "MAX", include_total=True) == [
        ["Region", "MAX(Revenue)"],
        ["East", 80.0],
        ["North", 200.0],
        ["West", 90.0],
        ["Grand Total", 200.0],
    ]
    assert compute_pivot_summary(piv_rows, 0, 1, "MEDIAN", include_total=True) == [
        ["Region", "MEDIAN(Revenue)"],
        ["East", 50.0],
        ["North", 200.0],
        ["West", 20.0],
        ["Grand Total", 50.0],
    ]

    # 3. GUI PivotSummaryDialog (MEDIAN + Grand Total + Target) & Labeled Multi-Step Undo/Redo
    db_path = str(tmp_path / "gui_v7_sheets.db")
    win = MainWindow(db_path=db_path)
    win.switch_app("spreadsheet")
    ws = win.spreadsheet_workspace
    qapp.processEvents()

    assert ws.btn_undo.isEnabled() is False
    assert ws.btn_redo.isEnabled() is False

    # Seed small table for pivot & autofill
    ws.import_table_text("Dept,Spend\nOps,10\nEng,100\nOps,30\nOps,50\n", target_mode="a1")
    ws.undo_stack.clear()
    ws.redo_stack.clear()
    ws._undo_labels.clear()
    ws._redo_labels.clear()
    ws._sync_undo_redo_buttons()

    # Step 1: Cell Edit
    ws.table.setCurrentCell(1, 2)
    ws._on_cell_edited(1, 2, "Task 1")
    qapp.processEvents()
    assert ws.btn_undo.isEnabled() is True
    assert "(1)" in ws.btn_undo.toolTip()
    assert "Edit" in ws.btn_undo.toolTip()

    # Step 2: Auto-Fill drag down
    ws.table.setCurrentCell(1, 2)
    ws.table.select_range(1, 2, 1, 2, True)
    ws.autofill_drag_to(3, 2)
    qapp.processEvents()
    assert ws.table.cell_value_at(3, 2) == "Task 3"
    assert "(2)" in ws.btn_undo.toolTip()
    assert "Auto-Fill" in ws.btn_undo.toolTip()

    # Verify PivotSummaryDialog exposes MEDIAN, chk_grand_total, combo_target & live preview
    dlg = PivotSummaryDialog(
        [["Dept", "Spend"], ["Ops", "10"], ["Eng", "100"], ["Ops", "30"], ["Ops", "50"]],
        parent=ws,
    )
    med_idx = dlg.combo_agg.findData("MEDIAN")
    assert med_idx >= 0
    dlg.combo_agg.setCurrentIndex(med_idx)
    dlg.chk_grand_total.setChecked(True)
    cur_target_idx = dlg.combo_target.findData("cursor")
    assert cur_target_idx >= 0
    dlg.combo_target.setCurrentIndex(cur_target_idx)
    qapp.processEvents()
    assert dlg.table_preview.rowCount() == 3  # Eng, Ops, Grand Total
    assert dlg.table_preview.item(2, 0).text() == "Grand Total"
    dlg.close()

    # Step 3: Insert Pivot at cursor (E1) with MEDIAN + Grand Total
    ws.table.setCurrentCell(0, 4)
    ws.create_pivot_sheet(
        group_col=0,
        val_col=1,
        agg="MEDIAN",
        rows=[["Dept", "Spend"], ["Ops", "10"], ["Eng", "100"], ["Ops", "30"], ["Ops", "50"]],
        include_total=True,
        target_mode="cursor",
    )
    qapp.processEvents()
    assert ws.table.cell_value_at(0, 4) == "Dept"
    assert ws.table.cell_value_at(2, 4) == "Ops"
    assert ws.table.cell_value_at(2, 5) == "30"
    assert ws.table.cell_value_at(3, 4) == "Grand Total"
    assert ws.table.cell_value_at(3, 5) == "40"
    assert "(3)" in ws.btn_undo.toolTip()
    assert "Pivot" in ws.btn_undo.toolTip()

    # Full 3-step Undo -> verifies exact restoration & Redo labels/tooltips
    ws.undo()  # undo Pivot Insert
    qapp.processEvents()
    assert ws.table.cell_value_at(0, 4) == ""
    assert ws.table.cell_value_at(3, 2) == "Task 3"
    assert ws.btn_redo.isEnabled() is True
    assert "(1)" in ws.btn_redo.toolTip()
    assert "Pivot" in ws.btn_redo.toolTip()

    ws.undo()  # undo Auto-Fill
    qapp.processEvents()
    assert ws.table.cell_value_at(3, 2) == ""
    assert ws.table.cell_value_at(1, 2) == "Task 1"
    assert "(2)" in ws.btn_redo.toolTip()
    assert "Auto-Fill" in ws.btn_redo.toolTip()

    ws.undo()  # undo Cell Edit
    qapp.processEvents()
    assert ws.table.cell_value_at(1, 2) == ""
    assert ws.btn_undo.isEnabled() is False
    assert "(3)" in ws.btn_redo.toolTip()

    # Full 3-step Redo -> restores all 3 states cleanly
    ws.redo()
    ws.redo()
    ws.redo()
    qapp.processEvents()
    assert ws.table.cell_value_at(1, 2) == "Task 1"
    assert ws.table.cell_value_at(3, 2) == "Task 3"
    assert ws.table.cell_value_at(2, 5) == "30"
    assert ws.table.cell_value_at(3, 5) == "40"
    assert ws.btn_redo.isEnabled() is False
    assert "(3)" in ws.btn_undo.toolTip()

    # Loading an external file clears both undo/redo stacks, labels, and button states
    ws.undo()
    qapp.processEvents()
    assert len(ws.undo_stack) == 2 and len(ws.redo_stack) == 1
    ext_csv = tmp_path / "ext_reset.csv"
    ext_csv.write_text("ColA,ColB\n1,2\n", encoding="utf-8")
    ws.open_file(str(ext_csv))
    qapp.processEvents()
    assert ws.undo_stack == []
    assert ws.redo_stack == []
    assert ws._undo_labels == []
    assert ws._redo_labels == []
    assert ws.btn_undo.isEnabled() is False
    assert ws.btn_redo.isEnabled() is False
    assert ws.btn_undo.toolTip() == "Undo (Ctrl+Z)"
    assert ws.btn_redo.toolTip() == "Redo (Ctrl+Y)"

    win.close()

