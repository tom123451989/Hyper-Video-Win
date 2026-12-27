"""HyperSheets Grid — Full-Featured Fluent Spreadsheet Workspace for Hyper Set Tools.

Features Google-Sheets-inspired rich grid editing with formulas, formatting, cell fills/text colors,
borders, cell merging, copy/cut/paste (TSV + internal styled clipboard), multi-step Undo/Redo,
sort/filter, find & replace, Auto-Sum functions, multiple sheets per workbook, SQLite WAL
workbook library (create/open/save/rename/duplicate/delete), and .xlsx / .csv / .tsv / .json / HTML / PDF I/O.
"""

from __future__ import annotations

import copy
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import (
    QAbstractTableModel,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QPolygon,
    QPolygonF,
    QShortcut,
    QTextDocument,
)
try:
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter
    HAS_QT_PRINT = True
except ImportError:
    QPrintDialog = None  # type: ignore[assignment]
    QPrinter = None  # type: ignore[assignment]
    HAS_QT_PRINT = False
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStyledItemDelegate,
    QStyle,
    QStyleOptionViewItem,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTableWidgetSelectionRange,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from core.database import JobDatabase
from core.spreadsheet_engine import (
    DEFAULT_COLS,
    DEFAULT_ROWS,
    MAX_UNDO_STEPS,
    SETTING_KEY_ACTIVE_WORKBOOK,
    _try_float,
    active_sheet,
    add_sheet,
    build_pivot_summary,
    clean_hex_color,
    col_index_to_label,
    compute_autofill_values,
    compute_selection_stats,
    create_sample_reference_workbook,
    create_starter_workbook,
    delete_col,
    delete_row,
    delete_sheet,
    delete_workbook_from_db,
    duplicate_sheet,
    duplicate_workbook_in_db,
    evaluate_conditional_rules,
    evaluate_sheet,
    evaluate_sparkline_series,
    export_sheet_to_csv,
    export_workbook_to_json,
    export_workbook_to_xlsx,
    extract_chart_series,
    extract_sheet_rows,
    find_matching_cells,
    format_cell_ref,
    get_validation_choices,
    import_csv_to_workbook,
    import_json_to_workbook,
    import_xlsx_to_workbook,
    insert_col,
    insert_row,
    list_workbooks_from_db,
    load_workbook_from_db,
    merge_range,
    next_pivot_sheet_name,
    normalize_cell,
    normalize_named_ranges,
    parse_cell_ref,
    parse_range_ref,
    parse_table_text,
    parse_tsv_text,
    range_to_tsv,
    render_sheet_to_html,
    rename_sheet,
    save_workbook_to_db,
    shift_formula_refs,
    sort_sheet_rows,
    unmerge_overlapping,
    write_rows_to_sheet,
)
from gui.components import get_current_theme
from gui.theme import is_dark_theme
from gui.web_host import create_compat_chrome_proxies, sync_compat_theme_widgets


ROLE_RAW = Qt.UserRole + 1
ROLE_STYLE = Qt.UserRole + 2
ROLE_NUMERIC = Qt.UserRole + 3
ROLE_FREEZE = Qt.UserRole + 4
ROLE_COND_STYLE = Qt.UserRole + 5
ROLE_VALIDATION = Qt.UserRole + 6
ROLE_SPARKLINE = Qt.UserRole + 7

PALETTE_COLORS: List[List[str]] = [
    ["#000000", "#434343", "#666666", "#999999", "#CCCCCC", "#FFFFFF"],
    ["#980000", "#CC0000", "#E06666", "#F4CCCC", "#EA9999", "#E69138"],
    ["#B45F06", "#E69138", "#F9CB9C", "#FCE5CD", "#FFF2CC", "#F1C232"],
    ["#38761D", "#6AA84F", "#93C47D", "#B6D7A8", "#D9EAD3", "#00B050"],
    ["#1155CC", "#3C78D8", "#6D9EEB", "#A4C2F4", "#C9DAF8", "#00B0F0"],
    ["#351C75", "#674EA7", "#8E7CC3", "#B4A7D6", "#EAD1DC", "#FF7F00"],
]


def _is_light_hex(hex_color: str) -> bool:
    c = QColor(hex_color)
    if not c.isValid():
        return True
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return lum >= 145


class ColorGridMenu(QMenu):
    """Popup swatch grid with preset colors, custom color picker, and reset option."""

    color_picked = Signal(str)

    def __init__(self, reset_label: str = "Reset / Default", parent: Optional[QWidget] = None):
        super().__init__(parent)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        grid = QGridLayout()
        grid.setSpacing(4)
        for r_idx, row_cols in enumerate(PALETTE_COLORS):
            for c_idx, hx in enumerate(row_cols):
                btn = QPushButton("")
                btn.setFixedSize(22, 22)
                btn.setToolTip(hx)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {hx}; border: 1px solid #888888; border-radius: 3px; min-width: 22px; padding: 0px; }}"
                    f"QPushButton:hover {{ border: 2px solid #0078D4; }}"
                )
                btn.clicked.connect(lambda _=False, col=hx: self._choose(col))
                grid.addWidget(btn, r_idx, c_idx)
        layout.addLayout(grid)

        btn_custom = QPushButton("Custom Color...")
        btn_custom.setCursor(Qt.PointingHandCursor)
        btn_custom.clicked.connect(self._pick_custom)
        layout.addWidget(btn_custom)

        btn_reset = QPushButton(reset_label)
        btn_reset.setCursor(Qt.PointingHandCursor)
        btn_reset.clicked.connect(lambda: self._choose(""))
        layout.addWidget(btn_reset)

        act = QWidgetAction(self)
        act.setDefaultWidget(container)
        self.addAction(act)

    def _choose(self, hx: str) -> None:
        self.color_picked.emit(hx)
        self.close()

    def _pick_custom(self) -> None:
        self.close()
        col = QColorDialog.getColor(QColor("#FFF2CC"), self.parentWidget(), "Select Cell Color")
        if col.isValid():
            self.color_picked.emit(col.name().upper())


class HyperSheetTableModel(QAbstractTableModel):
    """Sparse QAbstractTableModel backed directly by HyperSheets sheet dicts and evaluation cache."""

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._sheet: Dict[str, Any] = {}
        self._cells: Dict[str, Dict[str, Any]] = {}
        self._evaluated: Dict[str, Dict[str, Any]] = {}
        self._cond_rules: List[Dict[str, Any]] = []
        self._validations: Dict[str, Any] = {}
        self._row_count: int = DEFAULT_ROWS
        self._col_count: int = DEFAULT_COLS
        self._col_labels: List[str] = [col_index_to_label(c) for c in range(DEFAULT_COLS)]
        self._cond_cache: Dict[Tuple[int, int], Dict[str, str]] = {}
        self._val_cache: Dict[Tuple[int, int], List[str]] = {}

    def _cell_ref(self, row: int, col: int) -> str:
        if 0 <= col < len(self._col_labels):
            return f"{self._col_labels[col]}{row + 1}"
        return format_cell_ref(row, col)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else self._row_count

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else self._col_count

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole) -> Any:
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            if 0 <= section < len(self._col_labels):
                return self._col_labels[section]
            return col_index_to_label(section)
        return str(section + 1)

    def flags(self, index: QModelIndex) -> Qt.ItemFlags:
        if not index.isValid():
            return Qt.NoItemFlags
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None
        if role not in (
            Qt.DisplayRole,
            Qt.EditRole,
            Qt.ToolTipRole,
            ROLE_RAW,
            ROLE_STYLE,
            ROLE_NUMERIC,
            ROLE_COND_STYLE,
            ROLE_VALIDATION,
            ROLE_SPARKLINE,
        ):
            return None
        r, c = index.row(), index.column()
        if r < 0 or c < 0 or r >= self._row_count or c >= self._col_count:
            return None

        ref = self._cell_ref(r, c)
        if role == ROLE_STYLE:
            return self._cells.get(ref, {})
        if role in (ROLE_RAW, Qt.EditRole):
            cdata = self._cells.get(ref)
            return str(cdata.get("raw") or "") if cdata else ""
        if role == Qt.DisplayRole:
            ev = self._evaluated.get(ref)
            if ev is not None:
                return ev.get("display", "")
            cdata = self._cells.get(ref)
            return str(cdata.get("raw") or "") if cdata else ""
        if role == ROLE_NUMERIC:
            ev = self._evaluated.get(ref)
            return ev.get("numeric") if ev is not None else None
        if role == ROLE_COND_STYLE:
            if not self._cond_rules:
                return {}
            cached = self._cond_cache.get((r, c))
            if cached is None:
                cached = evaluate_conditional_rules(self._cond_rules, self._evaluated.get(ref, {}), r, c)
                self._cond_cache[(r, c)] = cached
            return cached
        if role == ROLE_VALIDATION:
            if not self._validations:
                return []
            cached_v = self._val_cache.get((r, c))
            if cached_v is None:
                cached_v = get_validation_choices(self._sheet, r, c)
                self._val_cache[(r, c)] = cached_v
            return cached_v
        if role == ROLE_SPARKLINE:
            ev = self._evaluated.get(ref)
            if ev is not None:
                sp = ev.get("sparkline") or ev.get("value")
                if isinstance(sp, dict) and sp.get("__sparkline__"):
                    return sp
            return None
        if role == Qt.ToolTipRole:
            ev = self._evaluated.get(ref)
            if ev and ev.get("error"):
                return f"Formula error: {ev['error']}"
            cdata = self._cells.get(ref)
            raw = str(cdata.get("raw") or "") if cdata else ""
            return raw if raw.startswith("=") else ""
        return None

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.EditRole) -> bool:
        if not index.isValid() or role not in (Qt.EditRole, ROLE_RAW):
            return False
        r, c = index.row(), index.column()
        if r < 0 or c < 0 or r >= self._row_count or c >= self._col_count:
            return False
        ref = self._cell_ref(r, c)
        new_raw = "" if value is None else str(value)
        cell = dict(self._cells.get(ref, {}))
        if new_raw == "":
            cell.pop("raw", None)
        else:
            cell["raw"] = new_raw
        nc = normalize_cell(cell)
        if nc:
            self._cells[ref] = nc
        else:
            self._cells.pop(ref, None)
        self._evaluated.pop(ref, None)
        if new_raw and not new_raw.startswith("="):
            num_fmt = (nc or {}).get("numFmt", "auto")
            num = _try_float(new_raw) if num_fmt != "text" else None
            self._evaluated[ref] = {"display": new_raw, "numeric": num, "error": ""}
        self._cond_cache.pop((r, c), None)
        self.dataChanged.emit(index, index)
        return True

    def sync_sheet(
        self,
        sheet: Dict[str, Any],
        evaluated: Dict[str, Dict[str, Any]],
        force_reset: bool = False,
        changed_box: Optional[Tuple[int, int, int, int]] = None,
    ) -> bool:
        """Synchronize model with backing sheet dict; returns True if full model reset occurred."""
        rc = max(10, int(sheet.get("rowCount") or DEFAULT_ROWS))
        cc = max(5, int(sheet.get("colCount") or DEFAULT_COLS))
        needs_reset = force_reset or (sheet is not self._sheet) or (rc != self._row_count) or (cc != self._col_count)

        if needs_reset:
            self.beginResetModel()
            self._sheet = sheet
            self._cells = sheet.setdefault("cells", {})
            self._evaluated = evaluated
            self._cond_rules = sheet.get("condRules") or []
            self._validations = sheet.get("validations") or {}
            if cc != self._col_count or len(self._col_labels) != cc:
                self._col_labels = [col_index_to_label(c) for c in range(cc)]
            self._row_count = rc
            self._col_count = cc
            self._cond_cache.clear()
            self._val_cache.clear()
            self.endResetModel()
            return True

        self._cells = sheet.setdefault("cells", {})
        self._evaluated = evaluated
        self._cond_rules = sheet.get("condRules") or []
        self._validations = sheet.get("validations") or {}
        self._cond_cache.clear()
        self._val_cache.clear()
        if changed_box is not None:
            t, l, b, r = changed_box
            t = max(0, min(t, rc - 1))
            b = max(t, min(b, rc - 1))
            l = max(0, min(l, cc - 1))
            r = max(l, min(r, cc - 1))
            self.dataChanged.emit(self.index(t, l), self.index(b, r))
        else:
            self.dataChanged.emit(self.index(0, 0), self.index(rc - 1, cc - 1))
        return False

    def notify_range_changed(self, top: int, left: int, bottom: int, right: int) -> None:
        if self._row_count <= 0 or self._col_count <= 0:
            return
        self._cond_cache.clear()
        self._val_cache.clear()
        t = max(0, min(top, self._row_count - 1))
        b = max(t, min(bottom, self._row_count - 1))
        l = max(0, min(left, self._col_count - 1))
        r = max(l, min(right, self._col_count - 1))
        self.dataChanged.emit(self.index(t, l), self.index(b, r))

    def set_cells_batch(
        self,
        updates: Dict[str, Optional[Dict[str, Any]]],
        evaluated: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> None:
        """Apply sparse cell updates in one batch and emit a single coalesced dataChanged signal."""
        if not updates:
            return
        min_r, min_c = self._row_count, self._col_count
        max_r, max_c = -1, -1
        for ref, val in updates.items():
            if val is None:
                self._cells.pop(ref, None)
            else:
                nc = normalize_cell(val)
                if nc:
                    self._cells[ref] = nc
                else:
                    self._cells.pop(ref, None)
            rc_pos = parse_cell_ref(ref)
            if rc_pos:
                rr, cc = rc_pos
                min_r = min(min_r, rr)
                min_c = min(min_c, cc)
                max_r = max(max_r, rr)
                max_c = max(max_c, cc)
        if evaluated is not None:
            self._evaluated = evaluated
        self._cond_cache.clear()
        self._val_cache.clear()
        if max_r >= min_r and max_c >= min_c:
            self.notify_range_changed(min_r, min_c, max_r, max_c)


class HyperSheetDelegate(QStyledItemDelegate):
    """Custom high-contrast cell renderer and formula-aware inline editor."""

    rawEdited = Signal(int, int, str)

    def __init__(self, table: Optional[QTableView] = None):
        super().__init__(table)
        self.zoom = 100
        self.show_gridlines = True
        self.dark_theme = True
        self.freeze_rows = 0
        self.freeze_cols = 0

    def createEditor(self, parent: QWidget, option: QStyleOptionViewItem, index) -> QWidget:
        choices = index.data(ROLE_VALIDATION)
        if isinstance(choices, (list, tuple)) and choices:
            combo = QComboBox(parent)
            combo.setEditable(True)
            combo.setObjectName("SheetCellInlineDropdown")
            for ch in choices:
                combo.addItem(str(ch))
            return combo
        editor = QLineEdit(parent)
        editor.setObjectName("SheetCellInlineEditor")
        editor.setFrame(False)
        return editor

    def setEditorData(self, editor: QWidget, index) -> None:
        raw = index.data(ROLE_RAW)
        text = str(raw) if raw is not None else str(index.data(Qt.DisplayRole) or "")
        if isinstance(editor, QComboBox):
            editor.setCurrentText(text)
            if editor.lineEdit():
                editor.lineEdit().selectAll()
        elif isinstance(editor, QLineEdit):
            editor.setText(text)
            editor.selectAll()

    def setModelData(self, editor: QWidget, model, index) -> None:
        if isinstance(editor, QComboBox):
            self.rawEdited.emit(index.row(), index.column(), editor.currentText())
        elif isinstance(editor, QLineEdit):
            self.rawEdited.emit(index.row(), index.column(), editor.text())

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        rect: QRect = option.rect
        style_dict: Dict[str, Any] = index.data(ROLE_STYLE) or {}
        cond_dict: Dict[str, Any] = index.data(ROLE_COND_STYLE) or {}
        val_choices = index.data(ROLE_VALIDATION)
        has_validation = isinstance(val_choices, (list, tuple)) and bool(val_choices)
        is_selected = bool(option.state & QStyle.State_Selected)

        bg_hex = clean_hex_color(cond_dict.get("bg") or style_dict.get("bg"))
        fg_hex = clean_hex_color(cond_dict.get("fg") or style_dict.get("fg"))

        # 1. Background fill (theme default or explicit cell fill)
        if bg_hex:
            painter.fillRect(rect, QColor(bg_hex))
        else:
            base_bg = QColor("#1E2026" if self.dark_theme else "#FFFFFF")
            painter.fillRect(rect, base_bg)

        if is_selected:
            sel_overlay = QColor(58, 160, 255, 72 if bg_hex else 58)
            painter.fillRect(rect, sel_overlay)

        # 2. Cell Content (Text / Sparkline / Validation indicator)
        self._paint_cell_content(painter, option, index, rect, style_dict, bg_hex, fg_hex, has_validation)

        # 3. Default Gridlines + Explicit Cell Borders
        if self.show_gridlines:
            grid_pen = QPen(QColor("#2F333D" if self.dark_theme else "#E1E4E8"), 1)
            painter.setPen(grid_pen)
            painter.drawLine(rect.topRight(), rect.bottomRight())
            painter.drawLine(rect.bottomLeft(), rect.bottomRight())

        bcol = QColor(clean_hex_color(style_dict.get("borderColor") or "#555555") or "#555555")
        for side_key, p1, p2 in (
            ("borderTop", rect.topLeft(), rect.topRight()),
            ("borderBottom", rect.bottomLeft(), rect.bottomRight()),
            ("borderLeft", rect.topLeft(), rect.bottomLeft()),
            ("borderRight", rect.topRight(), rect.bottomRight()),
        ):
            st = style_dict.get(side_key)
            if st:
                width = 2 if st in ("medium", "thick") else 1
                pen_style = Qt.DashLine if st == "dashed" else (Qt.DotLine if st == "dotted" else Qt.SolidLine)
                painter.setPen(QPen(bcol, width, pen_style))
                painter.drawLine(p1, p2)

        # 4. Freeze divider line visual cue
        if self.freeze_rows > 0 and index.row() == self.freeze_rows - 1:
            painter.setPen(QPen(QColor("#0078D4" if not self.dark_theme else "#56B6FF"), 2))
            painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        if self.freeze_cols > 0 and index.column() == self.freeze_cols - 1:
            painter.setPen(QPen(QColor("#0078D4" if not self.dark_theme else "#56B6FF"), 2))
            painter.drawLine(rect.topRight(), rect.bottomRight())

        if is_selected and option.widget is not None:
            cur_idx = option.widget.currentIndex() if hasattr(option.widget, "currentIndex") else QModelIndex()
            if cur_idx.isValid() and cur_idx.row() == index.row() and cur_idx.column() == index.column():
                painter.setPen(QPen(QColor("#0067B8" if not self.dark_theme else "#60CDFF"), 2))
                painter.drawRect(rect.adjusted(1, 1, -1, -1))

        painter.restore()

    def _paint_cell_content(
        self,
        painter: QPainter,
        _option: QStyleOptionViewItem,
        index,
        rect: QRect,
        style_dict: Dict[str, Any],
        bg_hex: str,
        fg_hex: str,
        has_validation: bool,
    ) -> None:
        text = str(index.data(Qt.DisplayRole) or "")
        if text:
            font = QFont(style_dict.get("fontFamily", "Segoe UI"))
            pt = int(style_dict.get("fontSize") or 10)
            scaled_pt = max(6, int(round(pt * (self.zoom / 100.0))))
            font.setPointSize(scaled_pt)
            font.setBold(bool(style_dict.get("bold", False)))
            font.setItalic(bool(style_dict.get("italic", False)))
            font.setUnderline(bool(style_dict.get("underline", False)))
            font.setStrikeOut(bool(style_dict.get("strike", False)))
            painter.setFont(font)

            if fg_hex:
                text_color = QColor(fg_hex)
            elif bg_hex:
                text_color = QColor("#111111" if _is_light_hex(bg_hex) else "#F5F5F5")
            else:
                text_color = QColor("#F0F2F5" if self.dark_theme else "#111111")
            painter.setPen(text_color)

            ha = style_dict.get("hAlign", "auto")
            if ha == "center":
                h_flag = Qt.AlignHCenter
            elif ha == "right":
                h_flag = Qt.AlignRight
            elif ha == "left":
                h_flag = Qt.AlignLeft
            else:
                h_flag = Qt.AlignRight if index.data(ROLE_NUMERIC) is not None else Qt.AlignLeft

            va = style_dict.get("vAlign", "middle")
            v_flag = Qt.AlignTop if va == "top" else (Qt.AlignBottom if va == "bottom" else Qt.AlignVCenter)

            flags = h_flag | v_flag
            if style_dict.get("wrap", False):
                flags |= Qt.TextWordWrap
            pad_right = -14 if has_validation else -5
            pad_rect = rect.adjusted(5, 2, pad_right, -2)
            painter.drawText(pad_rect, flags, text)

        if has_validation and rect.width() >= 16:
            tri_color = QColor("#60CDFF" if self.dark_theme else "#0078D4")
            painter.setPen(Qt.NoPen)
            painter.setBrush(tri_color)
            cx = rect.right() - 8
            cy = rect.center().y()
            painter.drawPolygon(QPolygon([QPoint(cx - 3, cy - 2), QPoint(cx + 3, cy - 2), QPoint(cx, cy + 2)]))


class SparklineDelegate(HyperSheetDelegate):
    """Delegate painting crisp QPainter line/bar micro-charts for `=SPARKLINE(...)` cells."""

    def _paint_cell_content(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index,
        rect: QRect,
        style_dict: Dict[str, Any],
        bg_hex: str,
        fg_hex: str,
        has_validation: bool,
    ) -> None:
        raw = str(index.data(ROLE_RAW) or index.data(Qt.EditRole) or "")
        spark_data = index.data(ROLE_SPARKLINE)
        is_spark = raw.strip().upper().startswith("=SPARKLINE(") or (
            isinstance(spark_data, dict) and bool(spark_data.get("__sparkline__"))
        )
        if not is_spark:
            super()._paint_cell_content(painter, option, index, rect, style_dict, bg_hex, fg_hex, has_validation)
            return

        values: List[float] = []
        mode = "line"
        if isinstance(spark_data, dict) and spark_data.get("__sparkline__"):
            values = [float(v) for v in (spark_data.get("values") or [])]
            mode = str(spark_data.get("mode") or "line").lower()
        else:
            model = index.model()
            sheet = getattr(model, "_sheet", None)
            if isinstance(sheet, dict):
                values, mode = evaluate_sparkline_series(sheet, raw)

        plot = rect.adjusted(5, 4, -5, -4)
        if plot.width() < 6 or plot.height() < 4:
            return

        accent = QColor(fg_hex) if fg_hex else QColor("#60CDFF" if self.dark_theme else "#0078D4")
        neg_col = QColor("#EA5455")
        painter.setRenderHint(QPainter.Antialiasing, True)

        if not values:
            painter.setPen(QPen(QColor("#777E8D"), 1, Qt.DashLine))
            cy = plot.center().y()
            painter.drawLine(plot.left(), cy, plot.right(), cy)
            return

        lo = min(values)
        hi = max(values)
        n = len(values)

        if mode == "bar":
            min_v = min(0.0, lo)
            max_v = max(0.0, hi)
            span = max_v - min_v
            gap = 2.0 if plot.width() >= n * 5 else 1.0
            slot_w = max(2.0, (plot.width() - gap * max(0, n - 1)) / max(1, n))
            zero_y = (
                plot.bottom()
                if abs(span) < 1e-12
                else plot.bottom() - ((0.0 - min_v) / span) * plot.height()
            )
            painter.setPen(Qt.NoPen)
            for i, v in enumerate(values):
                bx = plot.left() + i * (slot_w + gap)
                if abs(span) < 1e-12:
                    bh = max(2.0, plot.height() * 0.5) if v > 0 else 2.0
                    by = plot.bottom() - bh
                else:
                    vy = plot.bottom() - ((v - min_v) / span) * plot.height()
                    by = min(vy, zero_y)
                    bh = max(2.0, abs(vy - zero_y))
                painter.setBrush(neg_col if v < 0 else accent)
                painter.drawRoundedRect(QRectF(bx, by, slot_w, bh), 1.0, 1.0)
            return

        # Line sparkline with subtle translucent area fill
        span = hi - lo
        pts: List[QPointF] = []
        for i, v in enumerate(values):
            px = float(plot.center().x()) if n == 1 else plot.left() + (i / (n - 1)) * plot.width()
            py = float(plot.center().y()) if abs(span) < 1e-12 else plot.bottom() - ((v - lo) / span) * plot.height()
            pts.append(QPointF(px, py))

        if len(pts) >= 2:
            fill_col = QColor(accent)
            fill_col.setAlpha(44)
            area_pts = [QPointF(pts[0].x(), float(plot.bottom()))] + pts + [QPointF(pts[-1].x(), float(plot.bottom()))]
            painter.setPen(Qt.NoPen)
            painter.setBrush(fill_col)
            painter.drawPolygon(QPolygonF(area_pts))

            painter.setPen(QPen(accent, 1.6))
            painter.drawPolyline(QPolygonF(pts))

        painter.setPen(Qt.NoPen)
        painter.setBrush(accent)
        painter.drawEllipse(pts[-1], 2.2, 2.2)


SpreadsheetDelegate = SparklineDelegate


class SheetChartDialog(QDialog):
    """Lightweight QPainter Bar / Line / Pie chart studio dialog (PNG export supported)."""

    CHART_PALETTE = ("#3AA0FF", "#28C76F", "#FF9F43", "#EA5455", "#9E7BFF", "#00CFE8", "#FF6B8B", "#FFC107")

    def __init__(self, series_data: Dict[str, Any], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("HyperSheets Chart Studio")
        self.resize(680, 460)
        self.series_data = series_data or {"labels": [], "series": []}
        self.chart_type = "bar"

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Chart Type:"))
        self.combo_type = QComboBox()
        self.combo_type.addItem("📊 Bar Chart", "bar")
        self.combo_type.addItem("📈 Line Chart", "line")
        self.combo_type.addItem("🥧 Pie Chart", "pie")
        self.combo_type.currentIndexChanged.connect(lambda _i: self.set_chart_type(self.combo_type.currentData() or "bar"))
        ctrl.addWidget(self.combo_type)

        self.edit_title = QLineEdit("Data Summary Chart")
        self.edit_title.textChanged.connect(lambda _t: self._redraw())
        ctrl.addWidget(self.edit_title, 1)

        btn_png = QPushButton("💾 Export PNG...")
        btn_png.clicked.connect(self._export_png)
        ctrl.addWidget(btn_png)
        lay.addLayout(ctrl)

        self.canvas_lbl = QLabel()
        self.canvas_lbl.setMinimumSize(620, 340)
        self.canvas_lbl.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.canvas_lbl, 1)

        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        lay.addWidget(btn_close, 0, Qt.AlignRight)
        self._redraw()

    def set_chart_type(self, kind: str) -> None:
        self.chart_type = (kind or "bar").lower()
        idx = self.combo_type.findData(self.chart_type)
        if idx >= 0 and self.combo_type.currentIndex() != idx:
            self.combo_type.blockSignals(True)
            self.combo_type.setCurrentIndex(idx)
            self.combo_type.blockSignals(False)
        self._redraw()

    def _render_pixmap(self, w: int = 640, h: int = 340) -> QPixmap:
        pix = QPixmap(w, h)
        dark = is_dark_theme(get_current_theme())
        pix.fill(QColor("#1B1E26" if dark else "#FFFFFF"))
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)

        fg = QColor("#EAEFF7" if dark else "#1F242D")
        grid_c = QColor("#303644" if dark else "#E1E6EE")

        p.setPen(fg)
        p.setFont(QFont("Segoe UI", 12, QFont.Bold))
        p.drawText(QRect(12, 8, w - 24, 28), Qt.AlignCenter, self.edit_title.text().strip() or "Chart")

        labels = list(self.series_data.get("labels") or [])
        series = list(self.series_data.get("series") or [])
        if not labels or not series:
            p.setFont(QFont("Segoe UI", 10))
            p.drawText(QRect(20, 50, w - 40, h - 80), Qt.AlignCenter, "Select a table range with labels + numeric column(s) first.")
            p.end()
            return pix

        plot = QRect(56, 46, w - 84, h - 96)
        all_vals = [v for _, vals in series for v in vals]
        max_v = max(1e-9, max(all_vals) if all_vals else 1.0)
        min_v = min(0.0, min(all_vals) if all_vals else 0.0)
        span = max(1e-9, max_v - min_v)

        if self.chart_type == "pie":
            vals = series[0][1]
            tot = sum(max(0.0, v) for v in vals)
            if tot <= 0:
                tot = 1.0
            side = min(plot.width(), plot.height()) - 20
            pie_rect = QRect(plot.left() + 20, plot.top() + 10, side, side)
            angle16 = 0
            for idx, v in enumerate(vals):
                span16 = int(round((max(0.0, v) / tot) * 360 * 16))
                col = QColor(self.CHART_PALETTE[idx % len(self.CHART_PALETTE)])
                p.setBrush(col)
                p.setPen(QPen(QColor("#111111" if dark else "#FFFFFF"), 1))
                p.drawPie(pie_rect, angle16, span16)
                angle16 += span16
            # Legend on right
            lx = pie_rect.right() + 22
            ly = plot.top() + 14
            p.setFont(QFont("Segoe UI", 9))
            for idx, (lbl, v) in enumerate(zip(labels[:10], vals[:10])):
                col = QColor(self.CHART_PALETTE[idx % len(self.CHART_PALETTE)])
                p.fillRect(lx, ly, 12, 12, col)
                p.setPen(fg)
                p.drawText(lx + 18, ly + 11, f"{lbl}: {v:g}")
                ly += 20
        else:
            # Draw Y gridlines + axes
            p.setPen(grid_c)
            p.setFont(QFont("Segoe UI", 8))
            for g in range(5):
                frac = g / 4.0
                gy = int(plot.bottom() - frac * plot.height())
                p.drawLine(plot.left(), gy, plot.right(), gy)
                p.setPen(fg)
                val_g = min_v + frac * span
                p.drawText(4, gy + 4, f"{val_g:.4g}")
                p.setPen(grid_c)
            p.drawRect(plot)

            n_cats = max(1, len(labels))
            n_ser = max(1, len(series))
            cat_w = plot.width() / float(n_cats)

            if self.chart_type == "bar":
                bar_w = max(4.0, (cat_w * 0.72) / n_ser)
                for s_idx, (_sname, vals) in enumerate(series):
                    col = QColor(self.CHART_PALETTE[s_idx % len(self.CHART_PALETTE)])
                    p.setBrush(col)
                    p.setPen(Qt.NoPen)
                    for i, v in enumerate(vals):
                        bx = plot.left() + i * cat_w + cat_w * 0.14 + s_idx * bar_w
                        bh = ((v - min_v) / span) * plot.height()
                        p.drawRect(int(bx), int(plot.bottom() - bh), max(3, int(bar_w - 2)), max(1, int(bh)))
            else:
                for s_idx, (_sname, vals) in enumerate(series):
                    col = QColor(self.CHART_PALETTE[s_idx % len(self.CHART_PALETTE)])
                    p.setPen(QPen(col, 2.5))
                    pts: List[Tuple[int, int]] = []
                    for i, v in enumerate(vals):
                        px = int(plot.left() + (i + 0.5) * cat_w)
                        py = int(plot.bottom() - ((v - min_v) / span) * plot.height())
                        pts.append((px, py))
                    for k in range(len(pts) - 1):
                        p.drawLine(pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1])
                    p.setBrush(col)
                    for px, py in pts:
                        p.drawEllipse(px - 3, py - 3, 6, 6)

            p.setPen(fg)
            p.setFont(QFont("Segoe UI", 8))
            for i, lbl in enumerate(labels):
                lx = int(plot.left() + i * cat_w)
                p.drawText(QRect(lx, plot.bottom() + 4, max(20, int(cat_w)), 20), Qt.AlignCenter, lbl[:10])

        p.end()
        return pix

    def _redraw(self) -> None:
        self.canvas_lbl.setPixmap(self._render_pixmap())

    def _export_png(self) -> None:
        p, _ = QFileDialog.getSaveFileName(self, "Export Chart Image", "chart.png", "PNG Image (*.png)")
        if p:
            self._render_pixmap(900, 500).save(p, "PNG")


class NamedRangesDialog(QDialog):
    """Manager dialog for adding, editing, and deleting workbook Named Ranges (`Name -> Range`)."""

    def __init__(
        self,
        named_ranges: Optional[Dict[str, str]] = None,
        default_range: str = "A1:A5",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Named Ranges Manager")
        self.resize(520, 380)
        self.named_ranges: Dict[str, str] = normalize_named_ranges(named_ranges or {})

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(8)

        hint = QLabel("Define uppercase aliases (e.g. SALES -> A1:A5) usable in formulas like =SUM(Sales) or =SPARKLINE(Sales).")
        hint.setWordWrap(True)
        hint.setObjectName("CardSub")
        lay.addWidget(hint)

        self.table_ranges = QTableWidget(0, 2)
        self.table_ranges.setHorizontalHeaderLabels(["Name", "Range Reference"])
        self.table_ranges.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_ranges.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_ranges.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_ranges.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_ranges.itemSelectionChanged.connect(self._on_row_selected)
        lay.addWidget(self.table_ranges, 1)

        form_row = QHBoxLayout()
        form_row.setSpacing(8)
        self.edit_name = QLineEdit()
        self.edit_name.setPlaceholderText("Name (e.g. SALES)")
        self.edit_range = QLineEdit(default_range)
        self.edit_range.setPlaceholderText("Range (e.g. A1:B5 or Sheet2!A1:A5)")
        self.btn_add_update = QPushButton("Add / Update")
        self.btn_add_update.setObjectName("PrimaryBtn")
        self.btn_add_update.clicked.connect(self._on_add_or_update)
        form_row.addWidget(self.edit_name, 1)
        form_row.addWidget(self.edit_range, 1)
        form_row.addWidget(self.btn_add_update)
        lay.addLayout(form_row)

        self.lbl_error = QLabel("")
        self.lbl_error.setStyleSheet("color: #EA5455; font-size: 11px;")
        lay.addWidget(self.lbl_error)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_delete = QPushButton("Delete Selected")
        self.btn_delete.setObjectName("DangerBtn")
        self.btn_delete.clicked.connect(self._on_delete)
        btn_row.addWidget(self.btn_delete)
        btn_row.addStretch()
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton("Save && Recalculate")
        self.btn_save.setObjectName("PrimaryBtn")
        self.btn_save.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_save)
        lay.addLayout(btn_row)

        self._refresh_table()

    def _refresh_table(self) -> None:
        self.table_ranges.setRowCount(len(self.named_ranges))
        for r_idx, (name, rng) in enumerate(sorted(self.named_ranges.items())):
            self.table_ranges.setItem(r_idx, 0, QTableWidgetItem(name))
            self.table_ranges.setItem(r_idx, 1, QTableWidgetItem(rng))

    def _on_row_selected(self) -> None:
        r = self.table_ranges.currentRow()
        if r < 0:
            return
        n_item = self.table_ranges.item(r, 0)
        r_item = self.table_ranges.item(r, 1)
        if n_item and r_item:
            self.edit_name.setText(n_item.text())
            self.edit_range.setText(r_item.text())
            self.lbl_error.setText("")

    def _on_add_or_update(self) -> None:
        raw_name = self.edit_name.text().strip().upper().replace(" ", "_")
        raw_rng = self.edit_range.text().strip()
        if not raw_name or not normalize_named_ranges({raw_name: raw_rng}):
            self.lbl_error.setText("Enter a valid identifier (e.g. SALES, not a cell ref like A1).")
            return
        check_part = raw_rng.split("!", 1)[-1].strip()
        if parse_range_ref(check_part) is None:
            self.lbl_error.setText("Enter a valid range reference (e.g. A1:B5 or Sheet2!A1:A5).")
            return
        self.lbl_error.setText("")
        self.named_ranges[raw_name] = raw_rng
        self._refresh_table()

    def _on_delete(self) -> None:
        r = self.table_ranges.currentRow()
        if r < 0:
            return
        n_item = self.table_ranges.item(r, 0)
        if n_item:
            self.named_ranges.pop(n_item.text(), None)
            self._refresh_table()


class PivotSummaryDialog(QDialog):
    """Quick Pivot Summary dialog producing a live preview and creating a `Pivot_N` sheet."""

    def __init__(self, rows: List[List[Any]], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Quick Pivot Summary")
        self.resize(520, 420)
        self._rows = rows or []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(8)

        ctrl = QGridLayout()
        ctrl.setSpacing(8)
        headers = self._rows[0] if self._rows else []
        col_count = max((len(r) for r in self._rows), default=0)

        self.combo_group_col = QComboBox()
        self.combo_val_col = QComboBox()
        for ci in range(col_count):
            hdr = str(headers[ci]).strip() if ci < len(headers) and str(headers[ci] or "").strip() else f"Col {col_index_to_label(ci)}"
            lbl = f"{col_index_to_label(ci)}: {hdr}"
            self.combo_group_col.addItem(lbl, ci)
            self.combo_val_col.addItem(lbl, ci)
        if col_count >= 2:
            self.combo_val_col.setCurrentIndex(1)

        self.combo_agg = QComboBox()
        for agg in ("SUM", "AVG", "COUNT", "MIN", "MAX", "MEDIAN"):
            self.combo_agg.addItem(agg, agg)

        self.combo_target = QComboBox()
        self.combo_target.addItem("New Pivot Sheet", "new_sheet")
        self.combo_target.addItem("Insert at Current Cursor", "cursor")

        self.chk_grand_total = QCheckBox("Include Grand Total")

        ctrl.addWidget(QLabel("Group By Column:"), 0, 0)
        ctrl.addWidget(self.combo_group_col, 0, 1)
        ctrl.addWidget(QLabel("Value Column:"), 1, 0)
        ctrl.addWidget(self.combo_val_col, 1, 1)
        ctrl.addWidget(QLabel("Aggregation:"), 2, 0)
        ctrl.addWidget(self.combo_agg, 2, 1)
        ctrl.addWidget(QLabel("Target:"), 3, 0)
        ctrl.addWidget(self.combo_target, 3, 1)
        ctrl.addWidget(self.chk_grand_total, 4, 0, 1, 2)
        lay.addLayout(ctrl)

        self.table_preview = QTableWidget(0, 2)
        self.table_preview.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table_preview.setEditTriggers(QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.table_preview, 1)

        for cb in (self.combo_group_col, self.combo_val_col, self.combo_agg):
            cb.currentIndexChanged.connect(self._update_preview)
        self.chk_grand_total.toggled.connect(self._update_preview)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch()
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_create = QPushButton("Create Pivot Sheet")
        self.btn_create.setObjectName("PrimaryBtn")
        self.btn_create.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_create)
        lay.addLayout(btn_row)

        self._update_preview()

    def selected_options(self) -> Tuple[int, int, str]:
        g = int(self.combo_group_col.currentData() or 0)
        v = int(self.combo_val_col.currentData() or 0)
        agg = str(self.combo_agg.currentData() or "SUM")
        return g, v, agg

    def _update_preview(self) -> None:
        if not self._rows:
            self.table_preview.setRowCount(0)
            return
        g, v, agg = self.selected_options()
        summary = build_pivot_summary(
            self._rows,
            g,
            v,
            agg,
            include_total=self.chk_grand_total.isChecked(),
        )
        if not summary:
            self.table_preview.setRowCount(0)
            return
        self.table_preview.setHorizontalHeaderLabels([str(summary[0][0]), str(summary[0][1])])
        body = summary[1:]
        self.table_preview.setRowCount(len(body))
        for r_idx, row in enumerate(body):
            self.table_preview.setItem(r_idx, 0, QTableWidgetItem(str(row[0])))
            val = row[1]
            txt = str(int(round(val))) if isinstance(val, float) and abs(val - round(val)) < 1e-11 else f"{val:g}" if isinstance(val, float) else str(val)
            self.table_preview.setItem(r_idx, 1, QTableWidgetItem(txt))


class TableImportDialog(QDialog):
    """Dialog to import CSV/TSV files or pasted Markdown/pipe tables into active or new sheet."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Import CSV / TSV / Markdown Table")
        self.resize(560, 440)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.btn_load_file = QPushButton("Load File (.csv / .tsv / .md)...")
        self.btn_load_file.clicked.connect(self._on_load_file)
        self.combo_delimiter = QComboBox()
        self.combo_delimiter.addItem("Auto-detect (CSV / TSV / Markdown |)", None)
        self.combo_delimiter.addItem("Comma (CSV)", ",")
        self.combo_delimiter.addItem("Tab (TSV)", "\t")
        self.combo_delimiter.addItem("Markdown / Pipe (|)", "|")
        self.combo_delimiter.currentIndexChanged.connect(self._update_preview)
        top_row.addWidget(self.btn_load_file)
        top_row.addWidget(self.combo_delimiter, 1)
        lay.addLayout(top_row)

        self.edit_text = QPlainTextEdit()
        self.edit_text.setPlaceholderText(
            "Paste CSV, TSV, or Markdown pipe table here...\n"
            "Example:\n"
            "| Name | Role | Score |\n"
            "| --- | --- | ---: |\n"
            "| Alice | Dev | 95 |"
        )
        self.edit_text.textChanged.connect(self._update_preview)
        lay.addWidget(self.edit_text, 1)

        dest_row = QHBoxLayout()
        dest_row.setSpacing(8)
        dest_row.addWidget(QLabel("Import Into:"))
        self.combo_target = QComboBox()
        self.combo_target.addItem("Active Sheet (at cursor)", "cursor")
        self.combo_target.addItem("Active Sheet (from A1)", "a1")
        self.combo_target.addItem("New Sheet", "new_sheet")
        self.combo_target.currentIndexChanged.connect(self._on_target_changed)
        self.edit_sheet_name = QLineEdit("Imported Table")
        self.edit_sheet_name.setEnabled(False)
        dest_row.addWidget(self.combo_target, 1)
        dest_row.addWidget(self.edit_sheet_name, 1)
        lay.addLayout(dest_row)

        self.lbl_preview = QLabel("Detected: 0 rows × 0 cols")
        self.lbl_preview.setObjectName("CardSub")
        lay.addWidget(self.lbl_preview)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch()
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_import = QPushButton("Import Table")
        self.btn_import.setObjectName("PrimaryBtn")
        self.btn_import.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_import)
        lay.addLayout(btn_row)

    def _on_target_changed(self) -> None:
        is_new = self.combo_target.currentData() == "new_sheet"
        self.edit_sheet_name.setEnabled(is_new)

    def _on_load_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load Table File",
            "",
            "Table Files (*.csv *.tsv *.md *.txt);;All Files (*)",
        )
        if not path:
            return
        with open(path, "r", encoding="utf-8-sig") as f:
            self.edit_text.setPlainText(f.read())
        stem = os.path.splitext(os.path.basename(path))[0]
        if stem:
            self.edit_sheet_name.setText(stem[:40])

    def _update_preview(self) -> None:
        delim = self.combo_delimiter.currentData()
        rows = parse_table_text(self.edit_text.toPlainText(), delimiter=delim)
        cols = max((len(r) for r in rows), default=0)
        self.lbl_preview.setText(f"Detected: {len(rows)} rows × {cols} cols")


class _CellViewProxy:
    """Transient lightweight cell accessor returned on demand by SpreadsheetTableView.item(r, c)."""

    __slots__ = ("_model", "_row", "_col")

    def __init__(self, model: HyperSheetTableModel, row: int, col: int):
        self._model = model
        self._row = row
        self._col = col

    def text(self) -> str:
        val = self._model.data(self._model.index(self._row, self._col), Qt.DisplayRole)
        return "" if val is None else str(val)

    def data(self, role: int = Qt.DisplayRole) -> Any:
        return self._model.data(self._model.index(self._row, self._col), role)

    def setData(self, role: int, value: Any) -> None:
        self._model.setData(self._model.index(self._row, self._col), value, role)


class SpreadsheetTableView(QTableView):
    """Virtualized QTableView grid supporting direct typing, clipboard, Fill Down/Right, Auto-Fill handle & context menu."""

    copyRequested = Signal()
    cutRequested = Signal()
    pasteRequested = Signal()
    deleteRequested = Signal()
    fillDownRequested = Signal()
    fillRightRequested = Signal()
    autofillDragged = Signal(int, int)
    contextActionRequested = Signal(str)
    currentCellChanged = Signal(int, int, int, int)
    itemSelectionChanged = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._dragging_autofill = False
        self._autofill_target: Optional[Tuple[int, int]] = None
        self._wired_sm: Optional[QItemSelectionModel] = None

    def setModel(self, model) -> None:
        super().setModel(model)
        self._wire_selection_model()

    def setSelectionModel(self, selectionModel) -> None:
        super().setSelectionModel(selectionModel)
        self._wire_selection_model()

    def _wire_selection_model(self) -> None:
        sm = self.selectionModel()
        if sm is self._wired_sm:
            return
        if self._wired_sm is not None:
            try:
                self._wired_sm.currentChanged.disconnect(self._on_sm_current_changed)
                self._wired_sm.selectionChanged.disconnect(self._on_sm_selection_changed)
            except Exception:
                pass
        self._wired_sm = sm
        if sm is not None:
            sm.currentChanged.connect(self._on_sm_current_changed)
            sm.selectionChanged.connect(self._on_sm_selection_changed)

    def _on_sm_current_changed(self, current: QModelIndex, previous: QModelIndex) -> None:
        self.currentCellChanged.emit(
            current.row() if current.isValid() else -1,
            current.column() if current.isValid() else -1,
            previous.row() if previous.isValid() else -1,
            previous.column() if previous.isValid() else -1,
        )

    def _on_sm_selection_changed(self, *_args) -> None:
        self.itemSelectionChanged.emit()

    # Compatibility helpers matching QTableWidget ergonomics
    def rowCount(self) -> int:
        m = self.model()
        return m.rowCount() if m is not None else 0

    def columnCount(self) -> int:
        m = self.model()
        return m.columnCount() if m is not None else 0

    def currentRow(self) -> int:
        idx = self.currentIndex()
        return idx.row() if idx.isValid() else -1

    def currentColumn(self) -> int:
        idx = self.currentIndex()
        return idx.column() if idx.isValid() else -1

    def setCurrentCell(self, row: int, col: int) -> None:
        m = self.model()
        sm = self.selectionModel()
        if m is None or sm is None:
            return
        rc, cc = m.rowCount(), m.columnCount()
        if rc <= 0 or cc <= 0:
            return
        r = max(0, min(int(row), rc - 1))
        c = max(0, min(int(col), cc - 1))
        sm.setCurrentIndex(m.index(r, c), QItemSelectionModel.ClearAndSelect)

    def select_range(self, top: int, left: int, bottom: int, right: int, select: bool = True) -> None:
        m = self.model()
        sm = self.selectionModel()
        if m is None or sm is None or m.rowCount() <= 0 or m.columnCount() <= 0:
            return
        t = max(0, min(int(top), m.rowCount() - 1))
        b = max(0, min(int(bottom), m.rowCount() - 1))
        l = max(0, min(int(left), m.columnCount() - 1))
        r = max(0, min(int(right), m.columnCount() - 1))
        if b < t or r < l:
            return
        sel = QItemSelection(m.index(t, l), m.index(b, r))
        sm.select(sel, QItemSelectionModel.Select if select else QItemSelectionModel.Deselect)

    def setRangeSelected(self, cell_range: QTableWidgetSelectionRange, select: bool) -> None:
        self.select_range(
            cell_range.topRow(),
            cell_range.leftColumn(),
            cell_range.bottomRow(),
            cell_range.rightColumn(),
            select=select,
        )

    def selectedRanges(self) -> List[QTableWidgetSelectionRange]:
        sm = self.selectionModel()
        if sm is None:
            return []
        return [
            QTableWidgetSelectionRange(sr.top(), sr.left(), sr.bottom(), sr.right())
            for sr in sm.selection()
        ]

    def cell_value_at(self, row: int, col: int) -> str:
        m = self.model()
        if m is None or row < 0 or col < 0 or row >= m.rowCount() or col >= m.columnCount():
            return ""
        val = m.data(m.index(row, col), Qt.DisplayRole)
        return "" if val is None else str(val)

    def cell_raw_at(self, row: int, col: int) -> str:
        m = self.model()
        if m is None or row < 0 or col < 0 or row >= m.rowCount() or col >= m.columnCount():
            return ""
        val = m.data(m.index(row, col), ROLE_RAW)
        return "" if val is None else str(val)

    def item(self, row: int, col: int) -> Optional[_CellViewProxy]:
        m = self.model()
        if not isinstance(m, HyperSheetTableModel):
            return None
        if row < 0 or col < 0 or row >= m.rowCount() or col >= m.columnCount():
            return None
        return _CellViewProxy(m, row, col)

    def _selection_corner_rect(self) -> Optional[QRect]:
        m = self.model()
        if m is None:
            return None
        rngs = self.selectedRanges()
        if not rngs:
            r, c = self.currentRow(), self.currentColumn()
            if r < 0 or c < 0:
                return None
            br_idx = m.index(r, c)
        else:
            b = max(rng.bottomRow() for rng in rngs)
            r_col = max(rng.rightColumn() for rng in rngs)
            br_idx = m.index(b, r_col)
        vrect = self.visualRect(br_idx)
        if not vrect.isValid():
            return None
        return QRect(vrect.right() - 6, vrect.bottom() - 6, 8, 8)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        hrect = self._selection_corner_rect()
        if hrect is not None:
            p = QPainter(self.viewport())
            p.fillRect(hrect, QColor("#0078D4"))
            p.setPen(QColor("#FFFFFF"))
            p.drawRect(hrect)
            p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            hrect = self._selection_corner_rect()
            if hrect is not None and hrect.adjusted(-3, -3, 3, 3).contains(event.pos()):
                self._dragging_autofill = True
                self._autofill_target = None
                self.setCursor(Qt.CrossCursor)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging_autofill:
            idx = self.indexAt(event.pos())
            if idx.isValid():
                self._autofill_target = (idx.row(), idx.column())
            event.accept()
            return
        hrect = self._selection_corner_rect()
        if hrect is not None and hrect.adjusted(-3, -3, 3, 3).contains(event.pos()):
            self.setCursor(Qt.CrossCursor)
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging_autofill:
            self._dragging_autofill = False
            self.unsetCursor()
            tgt = self._autofill_target
            self._autofill_target = None
            if tgt is not None:
                self.autofillDragged.emit(tgt[0], tgt[1])
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        mods = event.modifiers()

        if mods & Qt.ControlModifier:
            if key == Qt.Key_C:
                self.copyRequested.emit()
                event.accept()
                return
            if key == Qt.Key_X:
                self.cutRequested.emit()
                event.accept()
                return
            if key == Qt.Key_V:
                self.pasteRequested.emit()
                event.accept()
                return
            if key == Qt.Key_D:
                self.fillDownRequested.emit()
                event.accept()
                return
            if key == Qt.Key_R:
                self.fillRightRequested.emit()
                event.accept()
                return

        if key in (Qt.Key_Delete, Qt.Key_Backspace) and self.state() != QAbstractItemView.EditingState:
            if key == Qt.Key_Backspace and len(self.selectedRanges()) <= 1:
                rngs = self.selectedRanges()
                if rngs and rngs[0].rowCount() == 1 and rngs[0].columnCount() == 1:
                    idx = self.currentIndex()
                    if idx.isValid():
                        self.edit(idx)
                        if self.state() == QAbstractItemView.EditingState:
                            ed = self.focusWidget()
                            if isinstance(ed, QLineEdit):
                                ed.clear()
                            elif isinstance(ed, QComboBox):
                                ed.setCurrentText("")
                        event.accept()
                        return
            self.deleteRequested.emit()
            event.accept()
            return

        if key in (Qt.Key_Return, Qt.Key_Enter) and self.state() != QAbstractItemView.EditingState:
            r, c = self.currentRow(), self.currentColumn()
            self.setCurrentCell(min(max(0, self.rowCount() - 1), max(0, r + 1)), max(0, c))
            event.accept()
            return

        super().keyPressEvent(event)

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        actions = [
            ("✂ Cut\tCtrl+X", "cut"),
            ("📋 Copy\tCtrl+C", "copy"),
            ("📌 Paste\tCtrl+V", "paste"),
            ("📄 Paste Values Only", "paste_values"),
            ("---", ""),
            ("➕ Insert Row Above", "insert_row_above"),
            ("➕ Insert Row Below", "insert_row_below"),
            ("🗑 Delete Selected Row(s)", "delete_row"),
            ("➕ Insert Column Left", "insert_col_left"),
            ("➕ Insert Column Right", "insert_col_right"),
            ("🗑 Delete Selected Column(s)", "delete_col"),
            ("---", ""),
            ("⊟ Merge / Unmerge Cells", "merge_toggle"),
            ("↔ Auto-Fit Column Width", "autofit_col"),
            ("🧊 Freeze Up To Current Cell", "freeze_here"),
            ("🔓 Unfreeze All", "unfreeze"),
            ("---", ""),
            ("🧹 Clear Cell Values", "clear_values"),
            ("🎨 Clear Cell Formatting", "clear_format"),
        ]
        for label, key in actions:
            if label == "---":
                menu.addSeparator()
            else:
                act = menu.addAction(label)
                act.triggered.connect(lambda _=False, k=key: self.contextActionRequested.emit(k))
        menu.exec(event.globalPos())


SpreadsheetTableWidget = SpreadsheetTableView


class SpreadsheetWorkspace(QWidget):
    """Complete Desktop Spreadsheet Workspace with SQLite WAL workbook storage."""

    switch_home_requested = Signal()
    theme_toggle_requested = Signal()
    theme_selected = Signal(str)
    about_requested = Signal()

    def __init__(self, db: Optional[JobDatabase] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self.workbook: Dict[str, Any] = load_workbook_from_db(self.db)
        self.evaluated: Dict[str, Dict[str, Any]] = {}
        self.undo_stack: List[Dict[str, Any]] = []
        self.redo_stack: List[Dict[str, Any]] = []
        self._undo_labels: List[str] = []
        self._redo_labels: List[str] = []
        self._internal_clip_tsv: str = ""
        self._internal_clip_cells: Optional[Dict[str, Any]] = None
        self._is_loading_ui = False
        self._disposed = False
        self._find_hits: List[Tuple[int, int]] = []
        self._find_cursor = -1

        self._applied_merges: Optional[List[Tuple[int, int, int, int]]] = None
        self._applied_layout_sig: Optional[Tuple[Any, ...]] = None
        self._applied_tabs_sig: Optional[Tuple[Any, ...]] = None
        self._applied_filter_cc: int = -1
        self._custom_row_heights: set[int] = set()
        self._prev_fr: int = 0
        self._prev_fc: int = 0
        self._frozen_pane_sig: Optional[Tuple[Any, ...]] = None

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(200)
        self._save_timer.timeout.connect(self.save_now)

        self._build_ui()
        self._sync_undo_redo_buttons()
        self.update_theme_ui(get_current_theme())
        self._reload_workbook_selector()
        self._render_sheet_to_grid()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self.btn_home, self.combo_theme, self.btn_theme_toggle = create_compat_chrome_proxies(
            self,
            self._go_home,
            self.theme_selected.emit,
            self.theme_toggle_requested.emit,
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        main_panel = QWidget()
        main_panel.setObjectName("SheetMainPanel")
        m_layout = QVBoxLayout(main_panel)
        m_layout.setContentsMargins(8, 6, 8, 6)
        m_layout.setSpacing(5)

        # Row A1: Compact Inline Workbook & File Toolbar
        wb_bar = QHBoxLayout()
        wb_bar.setSpacing(5)

        self.combo_workbooks = QComboBox()
        self.combo_workbooks.setMinimumWidth(140)
        self.combo_workbooks.setMaximumWidth(210)
        self.combo_workbooks.setToolTip("Switch Saved Workbook (SQLite DB)")
        self.combo_workbooks.currentIndexChanged.connect(self._on_workbook_selected)
        wb_bar.addWidget(self.combo_workbooks)

        self.edit_wb_name = QLineEdit()
        self.edit_wb_name.setPlaceholderText("Workbook name...")
        self.edit_wb_name.setMinimumWidth(120)
        self.edit_wb_name.setMaximumWidth(190)
        self.edit_wb_name.setStyleSheet("font-weight: 700; font-size: 12.5px;")
        self.edit_wb_name.editingFinished.connect(self._on_workbook_name_edited)
        wb_bar.addWidget(self.edit_wb_name)

        self.btn_new_wb = self._tb_btn("＋ New", "New Blank Workbook", self._on_new_workbook)
        self.btn_dup_wb = self._tb_btn("Dup", "Duplicate Workbook", self._on_duplicate_workbook)
        self.btn_del_wb = self._tb_btn("Del", "Delete Workbook from DB", self._on_delete_workbook)
        self.btn_del_wb.setObjectName("DangerBtn")

        self.btn_save_db = self._tb_btn("💾 Save", "Save to DB (Ctrl+S)", self.save_now)
        self.btn_open_file = self._tb_btn("📂 Open", "Open .xlsx / .csv / .tsv / .json", self.open_external_file)
        self.btn_export_file = self._tb_btn("📤 Export", "Save As / Export...", self.save_as_external_file)
        self.btn_sample_template = self._tb_btn(
            "📋 Sample",
            "Create a sample grouped table with merges, colors & live formulas",
            self._on_load_sample_template,
        )

        for w in (
            self.btn_new_wb,
            self.btn_dup_wb,
            self.btn_del_wb,
            self.btn_save_db,
            self.btn_open_file,
            self.btn_export_file,
            self.btn_sample_template,
        ):
            wb_bar.addWidget(w)

        wb_bar.addStretch()
        self.lbl_save_status = QLabel("Saved in DB")
        self.lbl_save_status.setObjectName("CardSub")
        self.lbl_save_status.setStyleSheet("font-size: 11px; font-weight: 600;")
        wb_bar.addWidget(self.lbl_save_status)

        m_layout.addLayout(wb_bar)

        # Row A2: Menus (File, Edit, View, Insert, Format, Data) + Inline Selection Stats
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)

        self._add_menu_button(top_bar, "File", self._build_file_menu)
        self._add_menu_button(top_bar, "Edit", self._build_edit_menu)
        self._add_menu_button(top_bar, "View", self._build_view_menu)
        self._add_menu_button(top_bar, "Insert", self._build_insert_menu)
        self._add_menu_button(top_bar, "Format", self._build_format_menu)
        self._add_menu_button(top_bar, "Data", self._build_data_menu)
        self._add_menu_button(top_bar, "Tools", self._build_tools_menu)

        self.btn_named_ranges = self._tb_btn("🏷️ Names", "Manage Named Ranges (Name -> Range)", self._open_named_ranges_dialog)
        self.btn_pivot = self._tb_btn("📊 Pivot", "Create Quick Pivot Summary Sheet", self._open_pivot_dialog)
        self.btn_import_table = self._tb_btn("📥 CSV/Table", "Import CSV / TSV / Markdown Pipe Table", self._open_table_import_dialog)
        for w in (self.btn_named_ranges, self.btn_pivot, self.btn_import_table):
            top_bar.addWidget(w)

        top_bar.addStretch()
        self.lbl_sidebar_stats = QLabel("Count: 0 • Sum: 0")
        self.lbl_sidebar_stats.setStyleSheet("color: #60CDFF; font-size: 11px; padding: 2px 8px; font-weight: 600;")
        top_bar.addWidget(self.lbl_sidebar_stats)

        m_layout.addLayout(top_bar)

        # Row B: Rich Formatting & Spreadsheet Toolbar
        tb_frame = QFrame()
        tb_frame.setObjectName("NestedOptionsFrame")
        tb_v = QVBoxLayout(tb_frame)
        tb_v.setContentsMargins(6, 5, 6, 5)
        tb_v.setSpacing(4)

        tb_r1 = QHBoxLayout()
        tb_r1.setSpacing(4)

        self.btn_undo = self._tb_btn("↶", "Undo (Ctrl+Z)", self.undo)
        self.btn_redo = self._tb_btn("↷", "Redo (Ctrl+Y)", self.redo)
        self.btn_cut = self._tb_btn("✂", "Cut (Ctrl+X)", self.cut_selection)
        self.btn_copy = self._tb_btn("📋", "Copy (Ctrl+C)", self.copy_selection)
        self.btn_paste = self._tb_btn("📌", "Paste (Ctrl+V)", self.paste_at_cursor)
        self.btn_print = self._tb_btn("🖨", "Print / Export PDF", self.print_or_pdf)

        self.combo_zoom = QComboBox()
        for zp in (75, 90, 100, 115, 125, 150, 175):
            self.combo_zoom.addItem(f"{zp}%", zp)
        self.combo_zoom.setCurrentIndex(2)
        self.combo_zoom.setFixedWidth(72)
        self.combo_zoom.currentIndexChanged.connect(self._on_zoom_changed)

        self.btn_curr = self._tb_btn("₹", "Format Currency (₹)", lambda: self._apply_number_format("currency_inr"))
        self.btn_pct = self._tb_btn("%", "Format Percent (%)", lambda: self._apply_number_format("percent"))
        self.btn_dec_less = self._tb_btn(".0←", "Decrease Decimals", lambda: self._step_decimals(-1))
        self.btn_dec_more = self._tb_btn(".00→", "Increase Decimals", lambda: self._step_decimals(+1))

        self.combo_num_fmt = QComboBox()
        for label, key in (
            ("Auto", "auto"),
            ("Plain Text", "text"),
            ("Number (1,234.56)", "number"),
            ("Integer", "integer"),
            ("Currency ₹", "currency_inr"),
            ("Currency $", "currency_usd"),
            ("Percent %", "percent"),
        ):
            self.combo_num_fmt.addItem(label, key)
        self.combo_num_fmt.setFixedWidth(120)
        self.combo_num_fmt.activated.connect(self._on_num_fmt_selected)

        self.combo_font = QComboBox()
        for fname in ("Segoe UI", "Arial", "Calibri", "Consolas", "Times New Roman", "Verdana"):
            self.combo_font.addItem(fname, fname)
        self.combo_font.setFixedWidth(108)
        self.combo_font.activated.connect(self._on_font_family_selected)

        self.btn_font_down = self._tb_btn("−", "Decrease Font Size", lambda: self._step_font_size(-1))
        self.spin_font_size = QSpinBox()
        self.spin_font_size.setRange(6, 48)
        self.spin_font_size.setValue(10)
        self.spin_font_size.setFixedWidth(44)
        self.spin_font_size.setAlignment(Qt.AlignCenter)
        self.spin_font_size.setStyleSheet(
            "QSpinBox { padding: 2px 4px; font-weight: 700; font-size: 12px; } "
            "QSpinBox::up-button, QSpinBox::down-button { width: 0px; border: none; }"
        )
        self.spin_font_size.valueChanged.connect(self._on_font_size_changed)
        self.btn_font_up = self._tb_btn("+", "Increase Font Size", lambda: self._step_font_size(+1))

        for w in (
            self.btn_undo, self.btn_redo, self.btn_cut, self.btn_copy, self.btn_paste, self.btn_print,
            self.combo_zoom, self.btn_curr, self.btn_pct, self.btn_dec_less, self.btn_dec_more,
            self.combo_num_fmt, self.combo_font, self.btn_font_down, self.spin_font_size, self.btn_font_up,
        ):
            tb_r1.addWidget(w)
        tb_r1.addStretch()
        tb_v.addLayout(tb_r1)

        # Second toolbar row: Text formatting, Colors, Borders, Merge, Alignment, Sort, Filter, Auto-Sum
        tb_r2 = QHBoxLayout()
        tb_r2.setSpacing(4)

        self.btn_bold = self._tb_btn("B", "Bold (Ctrl+B)", lambda: self._toggle_cell_flag("bold"), checkable=True, bold=True)
        self.btn_italic = self._tb_btn("I", "Italic (Ctrl+I)", lambda: self._toggle_cell_flag("italic"), checkable=True, italic=True)
        self.btn_underline = self._tb_btn("U", "Underline (Ctrl+U)", lambda: self._toggle_cell_flag("underline"), checkable=True, underline=True)
        self.btn_strike = self._tb_btn("S", "Strikethrough", lambda: self._toggle_cell_flag("strike"), checkable=True, strike=True)

        self.btn_fg_color = QToolButton()
        self.btn_fg_color.setText("A▾")
        self.btn_fg_color.setToolTip("Text Color")
        self.btn_fg_color.setPopupMode(QToolButton.InstantPopup)
        self.fg_menu = ColorGridMenu("Reset Default Text Color", self)
        self.fg_menu.color_picked.connect(self._apply_fg_color)
        self.btn_fg_color.setMenu(self.fg_menu)

        self.btn_bg_color = QToolButton()
        self.btn_bg_color.setText("🪣▾")
        self.btn_bg_color.setToolTip("Fill / Background Color")
        self.btn_bg_color.setPopupMode(QToolButton.InstantPopup)
        self.bg_menu = ColorGridMenu("Reset / Clear Fill", self)
        self.bg_menu.color_picked.connect(self._apply_bg_color)
        self.btn_bg_color.setMenu(self.bg_menu)

        self.btn_borders = QToolButton()
        self.btn_borders.setText("⊞ Borders▾")
        self.btn_borders.setToolTip("Cell Borders")
        self.btn_borders.setPopupMode(QToolButton.InstantPopup)
        self.btn_borders.setMenu(self._build_borders_menu())

        self.btn_merge = self._tb_btn("⊟ Merge", "Merge or Unmerge Selected Range", self.toggle_merge_selection)

        self.btn_align_l = self._tb_btn("⫷", "Align Left", lambda: self._apply_h_align("left"))
        self.btn_align_c = self._tb_btn("⫸", "Align Center", lambda: self._apply_h_align("center"))
        self.btn_align_r = self._tb_btn("⫹", "Align Right", lambda: self._apply_h_align("right"))
        self.btn_valign = QToolButton()
        self.btn_valign.setText("⇕▾")
        self.btn_valign.setToolTip("Vertical Alignment (Top / Middle / Bottom)")
        self.btn_valign.setPopupMode(QToolButton.InstantPopup)
        vm = QMenu(self)
        vm.addAction("Top", lambda: self._apply_v_align("top"))
        vm.addAction("Middle", lambda: self._apply_v_align("middle"))
        vm.addAction("Bottom", lambda: self._apply_v_align("bottom"))
        self.btn_valign.setMenu(vm)

        self.btn_wrap = self._tb_btn("↩ Wrap", "Wrap Text in Cell", lambda: self._toggle_cell_flag("wrap"), checkable=True)
        self.btn_sort_asc = self._tb_btn("A↓Z", "Sort Selected Range A -> Z", lambda: self._sort_selection(True))
        self.btn_sort_desc = self._tb_btn("Z↓A", "Sort Selected Range Z -> A", lambda: self._sort_selection(False))
        self.btn_find = self._tb_btn("🔍 Find", "Find & Replace (Ctrl+F)", self._toggle_find_bar)
        self.btn_filter = self._tb_btn("⧖ Filter", "Filter Rows", self._toggle_filter_bar)

        self.btn_autosum = QToolButton()
        self.btn_autosum.setText("Σ Functions▾")
        self.btn_autosum.setToolTip("Insert Formula (=SUM, =AVERAGE, =COUNT, =MIN, =MAX, =IF)")
        self.btn_autosum.setPopupMode(QToolButton.InstantPopup)
        self.btn_autosum.setMenu(self._build_functions_menu())

        for w in (
            self.btn_bold, self.btn_italic, self.btn_underline, self.btn_strike,
            self.btn_fg_color, self.btn_bg_color, self.btn_borders, self.btn_merge,
            self.btn_align_l, self.btn_align_c, self.btn_align_r, self.btn_valign,
            self.btn_wrap, self.btn_sort_asc, self.btn_sort_desc,
            self.btn_find, self.btn_filter, self.btn_autosum,
        ):
            tb_r2.addWidget(w)
        tb_r2.addStretch()
        tb_v.addLayout(tb_r2)

        m_layout.addWidget(tb_frame)

        # Row C: Name Box + Formula Bar (fx)
        fx_row = QHBoxLayout()
        fx_row.setSpacing(6)
        self.edit_name_box = QLineEdit("A1")
        self.edit_name_box.setFixedWidth(92)
        self.edit_name_box.setAlignment(Qt.AlignCenter)
        self.edit_name_box.setToolTip("Active Cell / Range Address (Type e.g. B5 or A1:C10 & press Enter)")
        self.edit_name_box.setStyleSheet("font-weight: 700;")
        self.edit_name_box.returnPressed.connect(self._on_name_box_jump)
        fx_row.addWidget(self.edit_name_box)

        lbl_fx = QLabel("fx")
        lbl_fx.setStyleSheet("font-style: italic; font-weight: 800; font-size: 13px; padding: 0px 4px;")
        fx_row.addWidget(lbl_fx)

        self.edit_formula = QLineEdit()
        self.edit_formula.setPlaceholderText("Enter value or formula (e.g. =SUM(C3:C10), =AVERAGE(B2:B8), =IF(A1>10,\"High\",\"Low\"))")
        self.edit_formula.returnPressed.connect(self._on_formula_bar_commit)
        fx_row.addWidget(self.edit_formula, 1)

        m_layout.addLayout(fx_row)

        # Collapsible Find & Replace Bar
        self.find_bar = QFrame()
        self.find_bar.setObjectName("NestedOptionsFrame")
        self.find_bar.setVisible(False)
        fb_l = QHBoxLayout(self.find_bar)
        fb_l.setContentsMargins(8, 4, 8, 4)
        fb_l.setSpacing(6)
        self.edit_find_q = QLineEdit()
        self.edit_find_q.setPlaceholderText("Find text...")
        self.edit_find_q.returnPressed.connect(lambda: self._run_find(forward=True))
        self.edit_replace_q = QLineEdit()
        self.edit_replace_q.setPlaceholderText("Replace with...")
        self.chk_find_case = QCheckBox("Case")
        btn_find_prev = QPushButton("↑ Prev")
        btn_find_prev.clicked.connect(lambda: self._run_find(forward=False))
        btn_find_next = QPushButton("↓ Next")
        btn_find_next.clicked.connect(lambda: self._run_find(forward=True))
        btn_rep_one = QPushButton("Replace")
        btn_rep_one.clicked.connect(self._replace_current)
        btn_rep_all = QPushButton("Replace All")
        btn_rep_all.clicked.connect(self._replace_all)
        self.lbl_find_status = QLabel("")
        self.lbl_find_status.setObjectName("CardSub")
        btn_close_find = QPushButton("✕")
        btn_close_find.setFixedWidth(28)
        btn_close_find.clicked.connect(lambda: self.find_bar.setVisible(False))
        for w in (
            QLabel("Find:"), self.edit_find_q, QLabel("Replace:"), self.edit_replace_q,
            self.chk_find_case, btn_find_prev, btn_find_next, btn_rep_one, btn_rep_all,
            self.lbl_find_status, btn_close_find,
        ):
            fb_l.addWidget(w)
        m_layout.addWidget(self.find_bar)

        # Collapsible Row Filter Bar
        self.filter_bar = QFrame()
        self.filter_bar.setObjectName("NestedOptionsFrame")
        self.filter_bar.setVisible(False)
        fl_l = QHBoxLayout(self.filter_bar)
        fl_l.setContentsMargins(8, 4, 8, 4)
        fl_l.setSpacing(6)
        self.combo_filter_col = QComboBox()
        self.edit_filter_q = QLineEdit()
        self.edit_filter_q.setPlaceholderText("Show rows matching text...")
        self.edit_filter_q.returnPressed.connect(self._apply_row_filter)
        self.spin_filter_header = QSpinBox()
        self.spin_filter_header.setRange(0, 20)
        self.spin_filter_header.setValue(1)
        self.spin_filter_header.setPrefix("Keep top rows: ")
        btn_apply_flt = QPushButton("Apply Filter")
        btn_apply_flt.setObjectName("PrimaryBtn")
        btn_apply_flt.clicked.connect(self._apply_row_filter)
        btn_clr_flt = QPushButton("Clear Filter")
        btn_clr_flt.clicked.connect(self._clear_row_filter)
        btn_close_flt = QPushButton("✕")
        btn_close_flt.setFixedWidth(28)
        btn_close_flt.clicked.connect(lambda: self.filter_bar.setVisible(False))
        for w in (
            QLabel("Filter Column:"), self.combo_filter_col, self.edit_filter_q,
            self.spin_filter_header, btn_apply_flt, btn_clr_flt, btn_close_flt,
        ):
            fl_l.addWidget(w)
        fl_l.addStretch()
        m_layout.addWidget(self.filter_bar)

        # Row D: Core Spreadsheet Grid + 4-Quadrant Synced Frozen Panes sharing ONE HyperSheetTableModel
        grid_container = QWidget()
        grid_g = QGridLayout(grid_container)
        grid_g.setContentsMargins(0, 0, 0, 0)
        grid_g.setSpacing(0)

        self.model = HyperSheetTableModel(self)

        def _make_frozen_pane(obj_name: str) -> QTableView:
            t = QTableView()
            t.setObjectName(obj_name)
            t.setModel(self.model)
            t.setSelectionMode(QAbstractItemView.ContiguousSelection)
            t.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
            t.setWordWrap(True)
            t.horizontalHeader().setSectionsMovable(False)
            t.verticalHeader().setFixedWidth(44)
            t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            t.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            t.setVisible(False)
            return t

        self.frozen_corner_table = _make_frozen_pane("FrozenCornerGrid")
        self.frozen_top_table = _make_frozen_pane("FrozenTopGrid")
        self.frozen_left_table = _make_frozen_pane("FrozenLeftGrid")

        grid_g.addWidget(self.frozen_corner_table, 0, 0)
        grid_g.addWidget(self.frozen_top_table, 0, 1)
        grid_g.addWidget(self.frozen_left_table, 1, 0)

        self.table = SpreadsheetTableView()
        self.table.setObjectName("SpreadsheetGrid")
        self.table.setModel(self.model)
        self.table.setSelectionMode(QAbstractItemView.ContiguousSelection)
        self.table.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed
        )
        self.table.setWordWrap(True)
        self.table.horizontalHeader().setDefaultSectionSize(110)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.verticalHeader().setFixedWidth(44)
        self.table.horizontalHeader().setSectionsMovable(False)
        grid_g.addWidget(self.table, 1, 1)
        grid_g.setRowStretch(1, 1)
        grid_g.setColumnStretch(1, 1)

        self.delegate = SparklineDelegate(self.table)
        self.delegate.rawEdited.connect(self._on_cell_edited)
        for gt in (self.table, self.frozen_corner_table, self.frozen_top_table, self.frozen_left_table):
            gt.setItemDelegate(self.delegate)

        self.table.horizontalScrollBar().valueChanged.connect(
            self.frozen_top_table.horizontalScrollBar().setValue
        )
        self.table.verticalScrollBar().valueChanged.connect(
            self.frozen_left_table.verticalScrollBar().setValue
        )
        self.frozen_top_table.clicked.connect(lambda idx: self.table.setCurrentCell(idx.row(), idx.column()))
        self.frozen_left_table.clicked.connect(lambda idx: self.table.setCurrentCell(idx.row(), idx.column()))
        self.frozen_corner_table.clicked.connect(lambda idx: self.table.setCurrentCell(idx.row(), idx.column()))

        self.table.currentCellChanged.connect(self._on_current_cell_changed)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        m_layout.addLayout(grid_g) if False else None
        self.grid_container = grid_container
        self.inline_chart_card = QFrame(grid_container)
        self.inline_chart_card.setObjectName("Card")
        self.inline_chart_card.setFixedSize(330, 210)
        self.inline_chart_card.setVisible(False)
        _ic_l = QVBoxLayout(self.inline_chart_card)
        _ic_l.setContentsMargins(8, 6, 8, 6)
        _ic_l.setSpacing(4)
        _ic_hdr = QHBoxLayout()
        _ic_hdr.addWidget(QLabel("📊 Inline Chart Overlay"))
        _ic_hdr.addStretch()
        _ic_close = QPushButton("✕")
        _ic_close.setFixedSize(22, 22)
        _ic_close.clicked.connect(lambda: self.inline_chart_card.setVisible(False))
        _ic_hdr.addWidget(_ic_close)
        _ic_l.addLayout(_ic_hdr)
        self.lbl_inline_chart = QLabel()
        self.lbl_inline_chart.setAlignment(Qt.AlignCenter)
        _ic_l.addWidget(self.lbl_inline_chart, 1)
        grid_g.addWidget(self.inline_chart_card, 1, 1, Qt.AlignBottom | Qt.AlignRight)

        self.table.horizontalHeader().sectionResized.connect(self._on_col_resized)
        self.table.horizontalHeader().sectionDoubleClicked.connect(self._autofit_column_index)
        self.table.verticalHeader().sectionResized.connect(self._on_row_resized)

        self.table.copyRequested.connect(self.copy_selection)
        self.table.cutRequested.connect(self.cut_selection)
        self.table.pasteRequested.connect(self.paste_at_cursor)
        self.table.deleteRequested.connect(self._clear_selected_values)
        self.table.fillDownRequested.connect(self.fill_down_selection)
        self.table.fillRightRequested.connect(self.fill_right_selection)
        self.table.autofillDragged.connect(self.autofill_drag_to)
        self.table.contextActionRequested.connect(self._handle_context_action)
        m_layout.addWidget(grid_container, 1)

        # Row E: Sheet Tabs + Live Status Footer
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(6)

        self.btn_add_sheet = QPushButton("＋")
        self.btn_add_sheet.setFixedSize(32, 26)
        self.btn_add_sheet.setStyleSheet("padding: 1px 4px; font-size: 14px; font-weight: 700;")
        self.btn_add_sheet.setToolTip("Add New Sheet")
        self.btn_add_sheet.setCursor(Qt.PointingHandCursor)
        self.btn_add_sheet.clicked.connect(self._on_add_sheet)
        bottom_bar.addWidget(self.btn_add_sheet)

        self.sheet_tabs_scroll = QScrollArea()
        self.sheet_tabs_scroll.setObjectName("SheetTabsScroll")
        self.sheet_tabs_scroll.setWidgetResizable(True)
        self.sheet_tabs_scroll.setFixedHeight(32)
        self.sheet_tabs_scroll.setFrameShape(QFrame.NoFrame)
        self.sheet_tabs_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sheet_tabs_scroll.viewport().setObjectName("SheetTabsHost")
        self.sheet_tabs_scroll.setStyleSheet(
            "QScrollArea#SheetTabsScroll { background: transparent; border: none; } "
            "QWidget#SheetTabsHost { background: transparent; }"
        )
        tabs_host = QWidget()
        tabs_host.setObjectName("SheetTabsHost")
        self.sheet_tabs_layout = QHBoxLayout(tabs_host)
        self.sheet_tabs_layout.setContentsMargins(0, 0, 0, 0)
        self.sheet_tabs_layout.setSpacing(4)
        self.sheet_tabs_layout.addStretch()
        self.sheet_tabs_scroll.setWidget(tabs_host)
        bottom_bar.addWidget(self.sheet_tabs_scroll, 1)

        self.lbl_selection_summary = QLabel("Ready • 100R × 26C")
        self.lbl_selection_summary.setObjectName("CardSub")
        self.lbl_selection_summary.setStyleSheet("font-size: 11px; font-weight: 600;")
        bottom_bar.addWidget(self.lbl_selection_summary)

        m_layout.addLayout(bottom_bar)
        root.addWidget(main_panel, 1)

        # Shortcuts scoped cleanly to SpreadsheetWorkspace
        for seq, slot in (
            ("Ctrl+Z", self.undo),
            ("Ctrl+Y", self.redo),
            ("Ctrl+Shift+Z", self.redo),
            ("Ctrl+S", self.save_now),
            ("Ctrl+B", lambda: self._toggle_cell_flag("bold")),
            ("Ctrl+I", lambda: self._toggle_cell_flag("italic")),
            ("Ctrl+U", lambda: self._toggle_cell_flag("underline")),
            ("Ctrl+F", self._toggle_find_bar),
            ("Ctrl+H", self._toggle_find_bar),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(slot)

    # ------------------------------------------------------------------
    # Toolbar & Menu Builders
    # ------------------------------------------------------------------

    def _tb_btn(
        self,
        text: str,
        tip: str,
        slot: Callable,
        checkable: bool = False,
        bold: bool = False,
        italic: bool = False,
        underline: bool = False,
        strike: bool = False,
    ) -> QPushButton:
        b = QPushButton(text)
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        b.setCheckable(checkable)
        b.setMinimumHeight(26)
        b.setStyleSheet("padding: 2px 6px; font-size: 12.5px; min-width: 22px;")
        f = b.font()
        f.setBold(bold)
        f.setItalic(italic)
        f.setUnderline(underline)
        f.setStrikeOut(strike)
        b.setFont(f)
        b.clicked.connect(slot)
        return b

    def _add_menu_button(self, layout: QHBoxLayout, label: str, builder: Callable[[], QMenu]) -> None:
        btn = QToolButton()
        btn.setText(f"{label} ▾")
        btn.setPopupMode(QToolButton.InstantPopup)
        btn.setMenu(builder())
        btn.setCursor(Qt.PointingHandCursor)
        layout.addWidget(btn)

    def _build_file_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("📄 New Blank Spreadsheet", self._on_new_workbook)
        m.addAction("📋 New Grouped Directory Sample", self._on_load_sample_template)
        m.addAction("📑 Duplicate Current Workbook", self._on_duplicate_workbook)
        m.addSeparator()
        m.addAction("📂 Open File (.xlsx / .csv / .tsv / .json)...", self.open_external_file)
        m.addAction("💾 Save Workbook to DB (Ctrl+S)", self.save_now)
        m.addAction("📤 Save As / Export...", self.save_as_external_file)
        m.addSeparator()
        m.addAction("🖨 Print / Save PDF...", self.print_or_pdf)
        return m

    def _build_edit_menu(self) -> QMenu:
        m = QMenu(self)
        u_lbl = f" {self._undo_labels[-1]}" if (self.undo_stack and self._undo_labels) else ""
        r_lbl = f" {self._redo_labels[-1]}" if (self.redo_stack and self._redo_labels) else ""
        act_u = m.addAction(f"↶ Undo{u_lbl}\tCtrl+Z", self.undo)
        act_u.setEnabled(bool(self.undo_stack))
        act_r = m.addAction(f"↷ Redo{r_lbl}\tCtrl+Y", self.redo)
        act_r.setEnabled(bool(self.redo_stack))
        m.addSeparator()
        m.addAction("✂ Cut\tCtrl+X", self.cut_selection)
        m.addAction("📋 Copy\tCtrl+C", self.copy_selection)
        m.addAction("📌 Paste\tCtrl+V", self.paste_at_cursor)
        m.addAction("📄 Paste Values Only", lambda: self.paste_at_cursor(values_only=True))
        m.addSeparator()
        m.addAction("⬇ Fill Down\tCtrl+D", self.fill_down_selection)
        m.addAction("➡ Fill Right\tCtrl+R", self.fill_right_selection)
        m.addSeparator()
        m.addAction("🔍 Find & Replace\tCtrl+F", self._toggle_find_bar)
        m.addAction("🧹 Clear Values\tDel", self._clear_selected_values)
        m.addAction("🎨 Clear Formatting", self._clear_selected_formatting)
        return m

    def _build_view_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("▦ Toggle Gridlines", self._toggle_gridlines)
        m.addSeparator()
        m.addAction("🧊 Freeze Top Row (Row 1)", lambda: self._set_freeze(1, 0))
        m.addAction("🧊 Freeze First Column (Col A)", lambda: self._set_freeze(0, 1))
        m.addAction("🧊 Freeze Up To Current Cell", self._freeze_at_current)
        m.addAction("🔓 Unfreeze All Panes", lambda: self._set_freeze(0, 0))
        m.addSeparator()
        m.addAction("➕ Append 50 More Rows", self._append_rows)
        m.addAction("➕ Append 10 More Columns", self._append_cols)
        return m

    def _build_insert_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("➕ Insert Row Above", lambda: self._insert_row_rel(0))
        m.addAction("➕ Insert Row Below", lambda: self._insert_row_rel(1))
        m.addAction("🗑 Delete Selected Row(s)", self._delete_selected_rows)
        m.addSeparator()
        m.addAction("➕ Insert Column Left", lambda: self._insert_col_rel(0))
        m.addAction("➕ Insert Column Right", lambda: self._insert_col_rel(1))
        m.addAction("🗑 Delete Selected Column(s)", self._delete_selected_cols)
        m.addSeparator()
        m.addAction("📊 Insert Chart from Selection...", self._open_chart_dialog)
        m.addAction("📌 Toggle Floating Inline Chart", self._toggle_inline_chart_overlay)
        m.addAction("📈 Insert Sparkline from Selection", self._insert_sparkline_formula)
        m.addSeparator()
        m.addAction("📄 Add New Sheet", self._on_add_sheet)
        return m

    def _build_format_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("⊟ Merge / Unmerge Cells", self.toggle_merge_selection)
        m.addAction("↔ Auto-Fit Selected Columns", self._autofit_selected_columns)
        m.addAction("✨ Conditional Formatting Rules...", self._open_cond_format_dialog)
        m.addSeparator()
        m.addAction("Auto Format", lambda: self._apply_number_format("auto"))
        m.addAction("Plain Text", lambda: self._apply_number_format("text"))
        m.addAction("Number (1,234.56)", lambda: self._apply_number_format("number"))
        m.addAction("Integer (1,235)", lambda: self._apply_number_format("integer"))
        m.addAction("Currency (₹)", lambda: self._apply_number_format("currency_inr"))
        m.addAction("Currency ($)", lambda: self._apply_number_format("currency_usd"))
        m.addAction("Percent (%)", lambda: self._apply_number_format("percent"))
        m.addSeparator()
        m.addAction("🎨 Clear Cell Formatting", self._clear_selected_formatting)
        return m

    def _build_data_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("A↓Z Sort Selected Range Ascending", lambda: self._sort_selection(True))
        m.addAction("Z↓A Sort Selected Range Descending", lambda: self._sort_selection(False))
        m.addSeparator()
        m.addAction("📋 Dropdown Data Validation...", self._open_validation_dialog)
        m.addAction("🏷️ Named Ranges Manager...", self._open_named_ranges_dialog)
        m.addAction("📊 Quick Pivot Summary...", self._open_pivot_dialog)
        m.addAction("📥 Import CSV / Markdown Table...", self._open_table_import_dialog)
        m.addAction("⧖ Toggle Filter Bar", self._toggle_filter_bar)
        m.addAction("🧼 Trim Whitespace in Selection", self._trim_selection)
        m.addAction("🧹 Clear Filter", self._clear_row_filter)
        return m

    def _build_tools_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("🏷️ Named Ranges Manager...", self._open_named_ranges_dialog)
        m.addAction("📊 Quick Pivot Summary...", self._open_pivot_dialog)
        m.addAction("📥 Import CSV / Markdown Table...", self._open_table_import_dialog)
        m.addSeparator()
        m.addAction("📈 Insert =SPARKLINE(...) Formula", self._insert_sparkline_formula)
        return m

    def _build_borders_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction("▦ All Borders", lambda: self._apply_borders("all", "thin"))
        m.addAction("⬜ Outer Box Border", lambda: self._apply_borders("outer", "thin"))
        m.addAction("⬛ Thick Outer Box Border", lambda: self._apply_borders("outer", "medium"))
        m.addAction("▔ Top Border", lambda: self._apply_borders("top", "thin"))
        m.addAction("▁ Bottom Border", lambda: self._apply_borders("bottom", "thin"))
        m.addAction("▏ Left Border", lambda: self._apply_borders("left", "thin"))
        m.addAction("▕ Right Border", lambda: self._apply_borders("right", "thin"))
        m.addSeparator()
        m.addAction("🚫 Clear Borders", lambda: self._apply_borders("clear", ""))
        m.addAction("🎨 Choose Border Color...", self._pick_border_color)
        return m

    def _build_functions_menu(self) -> QMenu:
        m = QMenu(self)
        for fn in ("SUM", "AVERAGE", "COUNT", "COUNTA", "MIN", "MAX", "MEDIAN"):
            m.addAction(f"={fn}(...)", lambda _=False, f=fn: self._insert_quick_function(f))
        m.addSeparator()
        m.addAction("=IF(A1>0, \"Yes\", \"No\")", lambda: self._insert_template_formula('=IF(A1>0, "Yes", "No")'))
        m.addAction("=VLOOKUP(E1, A1:C10, 2, FALSE)", lambda: self._insert_template_formula("=VLOOKUP(E1, A1:C10, 2, FALSE)"))
        m.addAction("=CONCAT(A1, \" \", B1)", lambda: self._insert_template_formula('=CONCAT(A1, " ", B1)'))
        m.addAction("=SPARKLINE(A1:A5)", lambda: self._insert_template_formula("=SPARKLINE(A1:A5)"))
        m.addAction('=SPARKLINE(A1:A5, "bar")', lambda: self._insert_template_formula('=SPARKLINE(A1:A5, "bar")'))
        m.addAction("=TODAY()", lambda: self._insert_template_formula("=TODAY()"))
        return m

    # ------------------------------------------------------------------
    # Undo / Redo & Grid Rendering
    # ------------------------------------------------------------------

    def _sync_undo_redo_buttons(self) -> None:
        u_n = len(self.undo_stack)
        r_n = len(self.redo_stack)
        if hasattr(self, "btn_undo"):
            self.btn_undo.setEnabled(u_n > 0)
            if u_n > 0:
                u_lbl = self._undo_labels[-1] if self._undo_labels else "Edit"
                self.btn_undo.setToolTip(f"Undo {u_lbl} ({u_n})")
            else:
                self.btn_undo.setToolTip("Undo (Ctrl+Z)")
        if hasattr(self, "btn_redo"):
            self.btn_redo.setEnabled(r_n > 0)
            if r_n > 0:
                r_lbl = self._redo_labels[-1] if self._redo_labels else "Edit"
                self.btn_redo.setToolTip(f"Redo {r_lbl} ({r_n})")
            else:
                self.btn_redo.setToolTip("Redo (Ctrl+Y)")

    def _clear_undo_history(self) -> None:
        self.undo_stack.clear()
        self.redo_stack.clear()
        self._undo_labels.clear()
        self._redo_labels.clear()
        self._sync_undo_redo_buttons()

    def _pop_last_undo(self) -> None:
        if self.undo_stack:
            self.undo_stack.pop()
        if self._undo_labels:
            self._undo_labels.pop()
        self._sync_undo_redo_buttons()

    def _push_undo(self, label: str = "Edit") -> None:
        lbl = (label or "Edit").strip() or "Edit"
        self.undo_stack.append(copy.deepcopy(self.workbook))
        self._undo_labels.append(lbl)
        if len(self.undo_stack) > MAX_UNDO_STEPS:
            self.undo_stack.pop(0)
            if self._undo_labels:
                self._undo_labels.pop(0)
        self.redo_stack.clear()
        self._redo_labels.clear()
        self._sync_undo_redo_buttons()

    def undo(self) -> None:
        if not self.undo_stack:
            return
        lbl = self._undo_labels.pop() if self._undo_labels else "Edit"
        self.redo_stack.append(copy.deepcopy(self.workbook))
        self._redo_labels.append(lbl)
        self.workbook = self.undo_stack.pop()
        self._render_sheet_to_grid()
        self._sync_undo_redo_buttons()
        self.schedule_save()

    def redo(self) -> None:
        if not self.redo_stack:
            return
        lbl = self._redo_labels.pop() if self._redo_labels else "Edit"
        self.undo_stack.append(copy.deepcopy(self.workbook))
        self._undo_labels.append(lbl)
        self.workbook = self.redo_stack.pop()
        self._render_sheet_to_grid()
        self._sync_undo_redo_buttons()
        self.schedule_save()

    def _selected_box(self) -> Tuple[int, int, int, int]:
        rngs = self.table.selectedRanges()
        if rngs:
            return (
                min(rng.topRow() for rng in rngs),
                min(rng.leftColumn() for rng in rngs),
                max(rng.bottomRow() for rng in rngs),
                max(rng.rightColumn() for rng in rngs),
            )
        r = max(0, self.table.currentRow())
        c = max(0, self.table.currentColumn())
        return r, c, r, c

    def _selected_refs(self) -> List[str]:
        top, left, bottom, right = self._selected_box()
        col_labels = [col_index_to_label(c) for c in range(left, right + 1)]
        return [f"{lbl}{r + 1}" for r in range(top, bottom + 1) for lbl in col_labels]

    def _render_sheet_to_grid(self, preserve_cursor: bool = True) -> None:
        sh = active_sheet(self.workbook)
        cur_r = max(0, self.table.currentRow()) if preserve_cursor else 0
        cur_c = max(0, self.table.currentColumn()) if preserve_cursor else 0
        saved_ranges = (
            [(sr.topRow(), sr.leftColumn(), sr.bottomRow(), sr.rightColumn()) for sr in self.table.selectedRanges()]
            if preserve_cursor
            else []
        )

        self.evaluated = evaluate_sheet(self.workbook, sh["id"])
        rc = max(10, int(sh.get("rowCount") or DEFAULT_ROWS))
        cc = max(5, int(sh.get("colCount") or DEFAULT_COLS))

        self._is_loading_ui = True
        self.table.setUpdatesEnabled(False)
        try:
            wb_name = self.workbook.get("name", "Untitled Spreadsheet")
            if self.edit_wb_name.text() != wb_name:
                self.edit_wb_name.setText(wb_name)
            self.delegate.zoom = int(sh.get("zoom") or 100)
            self.delegate.show_gridlines = sh.get("showGridlines") is not False
            self.delegate.freeze_rows = int(sh.get("freezeRows") or 0)
            self.delegate.freeze_cols = int(sh.get("freezeCols") or 0)

            z_idx = self.combo_zoom.findData(self.delegate.zoom)
            if z_idx >= 0 and self.combo_zoom.currentIndex() != z_idx:
                self.combo_zoom.setCurrentIndex(z_idx)

            did_reset = self.model.sync_sheet(sh, self.evaluated)

            merges_list = [
                (int(r0), int(c0), int(rs), int(cs))
                for r0, c0, rs, cs in sh.get("merges", [])
                if r0 + rs <= rc and c0 + cs <= cc and (rs > 1 or cs > 1)
            ]
            if did_reset or merges_list != self._applied_merges:
                self.table.clearSpans()
                for r0, c0, rs, cs in merges_list:
                    self.table.setSpan(r0, c0, rs, cs)
                self._applied_merges = merges_list

            default_w = max(60, int(round(110 * (self.delegate.zoom / 100.0))))
            default_h = max(20, int(round(24 * (self.delegate.zoom / 100.0))))
            col_widths = sh.get("colWidths") or {}
            row_heights = sh.get("rowHeights") or {}
            layout_sig = (
                sh["id"],
                rc,
                cc,
                default_w,
                default_h,
                tuple(sorted(col_widths.items())),
                tuple(sorted(row_heights.items())),
            )
            if did_reset or layout_sig != self._applied_layout_sig:
                self.table.horizontalHeader().setDefaultSectionSize(default_w)
                self.table.verticalHeader().setDefaultSectionSize(default_h)
                for c in range(cc):
                    w = int(col_widths.get(str(c), default_w))
                    self.table.setColumnWidth(c, w)
                new_custom_rows: set[int] = set()
                for r_key, h_val in row_heights.items():
                    try:
                        r_idx = int(r_key)
                    except (TypeError, ValueError):
                        continue
                    if 0 <= r_idx < rc:
                        self.table.setRowHeight(r_idx, int(h_val))
                        new_custom_rows.add(r_idx)
                for old_r in self._custom_row_heights - new_custom_rows:
                    if 0 <= old_r < rc:
                        self.table.setRowHeight(old_r, default_h)
                self._custom_row_heights = new_custom_rows
                self._applied_layout_sig = layout_sig

            self._sync_frozen_top_overlay(sh, rc, cc, default_w, default_h, force=did_reset)
            if hasattr(self, "inline_chart_card") and self.inline_chart_card.isVisible():
                self._refresh_inline_chart_overlay()

            if did_reset or not preserve_cursor:
                self.table.setCurrentCell(min(cur_r, rc - 1), min(cur_c, cc - 1))
                if saved_ranges:
                    self.table.clearSelection()
                    for t0, l0, b0, r0 in saved_ranges:
                        t1, b1 = min(t0, rc - 1), min(b0, rc - 1)
                        l1, r1 = min(l0, cc - 1), min(r0, cc - 1)
                        if t1 <= b1 and l1 <= r1:
                            self.table.select_range(t1, l1, b1, r1, True)

            tabs_sig = (
                sh["id"],
                tuple((s["id"], s["name"]) for s in self.workbook["sheets"]),
            )
            if tabs_sig != self._applied_tabs_sig:
                self._rebuild_sheet_tabs()
                self._applied_tabs_sig = tabs_sig
            if cc != self._applied_filter_cc:
                self._refresh_filter_columns(cc)
                self._applied_filter_cc = cc
        finally:
            self.table.setUpdatesEnabled(True)
            self._is_loading_ui = False

        self._sync_inspector_and_stats()

    def _rebuild_sheet_tabs(self) -> None:
        while self.sheet_tabs_layout.count() > 1:
            child = self.sheet_tabs_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        active_sid = active_sheet(self.workbook)["id"]
        for sh in self.workbook["sheets"]:
            sid = sh["id"]
            btn = QPushButton(sh["name"])
            btn.setCheckable(True)
            btn.setChecked(sid == active_sid)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setObjectName("PrimaryBtn" if sid == active_sid else "")
            btn.setStyleSheet("padding: 3px 12px; font-size: 12px; font-weight: 600;")
            btn.clicked.connect(lambda _=False, target=sid: self._switch_sheet(target))
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, b=btn, target=sid: self._show_sheet_tab_menu(b.mapToGlobal(pos), target)
            )
            self.sheet_tabs_layout.insertWidget(self.sheet_tabs_layout.count() - 1, btn)

    def _refresh_filter_columns(self, cc: int) -> None:
        cur = self.combo_filter_col.currentIndex()
        self.combo_filter_col.clear()
        self.combo_filter_col.addItem("All Columns", -1)
        for c in range(cc):
            self.combo_filter_col.addItem(f"Column {col_index_to_label(c)}", c)
        if 0 <= cur < self.combo_filter_col.count():
            self.combo_filter_col.setCurrentIndex(cur)

    # ------------------------------------------------------------------
    # Cell Edits, Formula Bar & Live Status
    # ------------------------------------------------------------------

    def _on_cell_edited(self, row: int, col: int, new_raw: str) -> None:
        if self._is_loading_ui:
            return
        sh = active_sheet(self.workbook)
        ref = format_cell_ref(row, col)
        old_raw = str((sh.get("cells", {}).get(ref, {}) or {}).get("raw") or "")
        if new_raw == old_raw:
            return

        self._push_undo("Cell Edit")
        cell = dict(sh.get("cells", {}).get(ref, {}))
        if new_raw == "":
            cell.pop("raw", None)
        else:
            cell["raw"] = new_raw
        nc = normalize_cell(cell)
        if nc:
            sh.setdefault("cells", {})[ref] = nc
        else:
            sh.get("cells", {}).pop(ref, None)

        self._render_sheet_to_grid()
        self.schedule_save()

    def _on_current_cell_changed(self, cur_r: int, cur_c: int, prev_r: int, prev_c: int) -> None:
        if self._is_loading_ui:
            return
        self._sync_inspector_and_stats()

    def _on_selection_changed(self) -> None:
        if self._is_loading_ui:
            return
        self._sync_inspector_and_stats()

    def _sync_inspector_and_stats(self) -> None:
        sh = active_sheet(self.workbook)
        r = max(0, self.table.currentRow())
        c = max(0, self.table.currentColumn())
        top, left, bottom, right = self._selected_box()
        if top == bottom and left == right:
            self.edit_name_box.setText(format_cell_ref(r, c))
        else:
            self.edit_name_box.setText(f"{format_cell_ref(top, left)}:{format_cell_ref(bottom, right)}")

        cur_ref = format_cell_ref(r, c)
        cdata = sh.get("cells", {}).get(cur_ref, {})
        self.edit_formula.setText(str(cdata.get("raw") or ""))

        self._is_loading_ui = True
        try:
            self.btn_bold.setChecked(bool(cdata.get("bold", False)))
            self.btn_italic.setChecked(bool(cdata.get("italic", False)))
            self.btn_underline.setChecked(bool(cdata.get("underline", False)))
            self.btn_strike.setChecked(bool(cdata.get("strike", False)))
            self.btn_wrap.setChecked(bool(cdata.get("wrap", False)))

            ff = cdata.get("fontFamily", "Segoe UI")
            fi = self.combo_font.findData(ff)
            if fi >= 0:
                self.combo_font.setCurrentIndex(fi)
            self.spin_font_size.setValue(int(cdata.get("fontSize") or 10))

            nf = cdata.get("numFmt", "auto")
            ni = self.combo_num_fmt.findData(nf)
            if ni >= 0:
                self.combo_num_fmt.setCurrentIndex(ni)
        finally:
            self._is_loading_ui = False

        stats = compute_selection_stats(self.evaluated, self._selected_refs())
        rc, cc = int(sh.get("rowCount") or DEFAULT_ROWS), int(sh.get("colCount") or DEFAULT_COLS)
        fr, fc = int(sh.get("freezeRows") or 0), int(sh.get("freezeCols") or 0)
        if stats["numericCount"] > 0:
            summary_txt = (
                f"Count: {stats['nonEmptyCount']}  •  Sum: {stats['sum']:g}  •  "
                f"Avg: {stats['avg']:.4g}  •  Min: {stats['min']:g}  •  Max: {stats['max']:g}"
            )
            self.lbl_sidebar_stats.setText(f"Count: {stats['nonEmptyCount']} • Sum: {stats['sum']:g} • Avg: {stats['avg']:.4g}")
        else:
            summary_txt = f"Selected: {stats['selectedCells']}  •  Non-empty: {stats['nonEmptyCount']}"
            self.lbl_sidebar_stats.setText(f"Selected: {stats['selectedCells']} • Active: {cur_ref}")
        freeze_tag = f"  •  Frozen: {fr}R/{fc}C" if (fr or fc) else ""
        self.lbl_selection_summary.setText(f"{summary_txt}  |  {rc}R × {cc}C{freeze_tag}")

    def _on_formula_bar_commit(self) -> None:
        r, c = max(0, self.table.currentRow()), max(0, self.table.currentColumn())
        self._on_cell_edited(r, c, self.edit_formula.text())
        self.table.setFocus()

    def _on_name_box_jump(self) -> None:
        rng = parse_range_ref(self.edit_name_box.text())
        if not rng:
            self._sync_inspector_and_stats()
            return
        t, l, b, r = rng
        sh = active_sheet(self.workbook)
        t = min(t, sh["rowCount"] - 1)
        b = min(b, sh["rowCount"] - 1)
        l = min(l, sh["colCount"] - 1)
        r = min(r, sh["colCount"] - 1)
        self.table.clearSelection()
        self.table.setCurrentCell(t, l)
        if b > t or r > l:
            self.table.select_range(t, l, b, r, True)
        self.table.setFocus()

    # ------------------------------------------------------------------
    # Style & Formatting Actions
    # ------------------------------------------------------------------

    def _update_selected_cells_style(
        self,
        updater: Callable[[Dict[str, Any], int, int], None],
        label: str = "Format",
    ) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        self._push_undo(label)
        cells = sh.setdefault("cells", {})
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                ref = format_cell_ref(r, c)
                cur = dict(cells.get(ref, {}))
                updater(cur, r, c)
                nc = normalize_cell(cur)
                if nc:
                    cells[ref] = nc
                else:
                    cells.pop(ref, None)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _toggle_cell_flag(self, flag_name: str) -> None:
        sh = active_sheet(self.workbook)
        r, c = max(0, self.table.currentRow()), max(0, self.table.currentColumn())
        cur_val = bool(sh.get("cells", {}).get(format_cell_ref(r, c), {}).get(flag_name, False))
        new_val = not cur_val
        self._update_selected_cells_style(lambda cell, _r, _c: cell.__setitem__(flag_name, new_val))

    def _on_font_family_selected(self) -> None:
        if self._is_loading_ui:
            return
        fname = self.combo_font.currentData() or "Segoe UI"
        self._update_selected_cells_style(lambda cell, _r, _c: cell.__setitem__("fontFamily", fname))

    def _on_font_size_changed(self, val: int) -> None:
        if self._is_loading_ui:
            return
        self._update_selected_cells_style(lambda cell, _r, _c: cell.__setitem__("fontSize", int(val)))

    def _step_font_size(self, delta: int) -> None:
        self.spin_font_size.setValue(max(6, min(48, self.spin_font_size.value() + delta)))

    def _apply_fg_color(self, hx: str) -> None:
        self._update_selected_cells_style(lambda cell, _r, _c: cell.__setitem__("fg", clean_hex_color(hx)))

    def _apply_bg_color(self, hx: str) -> None:
        self._update_selected_cells_style(lambda cell, _r, _c: cell.__setitem__("bg", clean_hex_color(hx)))

    def _apply_h_align(self, align: str) -> None:
        self._update_selected_cells_style(lambda cell, _r, _c: cell.__setitem__("hAlign", align))

    def _apply_v_align(self, align: str) -> None:
        self._update_selected_cells_style(lambda cell, _r, _c: cell.__setitem__("vAlign", align))

    def _on_num_fmt_selected(self) -> None:
        if self._is_loading_ui:
            return
        fmt = self.combo_num_fmt.currentData() or "auto"
        self._apply_number_format(fmt)

    def _apply_number_format(self, fmt: str) -> None:
        self._update_selected_cells_style(lambda cell, _r, _c: cell.__setitem__("numFmt", fmt))

    def _step_decimals(self, delta: int) -> None:
        sh = active_sheet(self.workbook)
        r, c = max(0, self.table.currentRow()), max(0, self.table.currentColumn())
        cur = sh.get("cells", {}).get(format_cell_ref(r, c), {}).get("decimals")
        base = 2 if cur is None else int(cur)
        new_d = max(0, min(8, base + delta))
        self._update_selected_cells_style(lambda cell, _r, _c: cell.__setitem__("decimals", new_d))

    def _apply_borders(self, mode: str, style: str) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        self._push_undo("Borders")
        cells = sh.setdefault("cells", {})
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                ref = format_cell_ref(r, c)
                cur = dict(cells.get(ref, {}))
                if mode == "clear":
                    for k in ("borderTop", "borderBottom", "borderLeft", "borderRight"):
                        cur.pop(k, None)
                elif mode == "all":
                    for k in ("borderTop", "borderBottom", "borderLeft", "borderRight"):
                        cur[k] = style
                elif mode == "outer":
                    if r == top:
                        cur["borderTop"] = style
                    if r == bottom:
                        cur["borderBottom"] = style
                    if c == left:
                        cur["borderLeft"] = style
                    if c == right:
                        cur["borderRight"] = style
                elif mode == "top" and r == top:
                    cur["borderTop"] = style
                elif mode == "bottom" and r == bottom:
                    cur["borderBottom"] = style
                elif mode == "left" and c == left:
                    cur["borderLeft"] = style
                elif mode == "right" and c == right:
                    cur["borderRight"] = style
                nc = normalize_cell(cur)
                if nc:
                    cells[ref] = nc
                else:
                    cells.pop(ref, None)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _pick_border_color(self) -> None:
        col = QColorDialog.getColor(QColor("#333333"), self, "Select Border Color")
        if col.isValid():
            hx = col.name().upper()
            self._update_selected_cells_style(lambda cell, _r, _c: cell.__setitem__("borderColor", hx))

    def toggle_merge_selection(self) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        before = copy.deepcopy(sh.get("merges", []))
        # Check if exact span or overlapping merge exists
        has_overlap = any(
            not (r + rs - 1 < top or r > bottom or c + cs - 1 < left or c > right)
            for r, c, rs, cs in before
        )
        exact_match = any(
            r == top and c == left and (r + rs - 1) == bottom and (c + cs - 1) == right
            for r, c, rs, cs in before
        )
        if exact_match or (top == bottom and left == right and has_overlap):
            self._push_undo("Unmerge")
            unmerge_overlapping(sh, top, left, bottom, right)
        elif top != bottom or left != right:
            self._push_undo("Merge")
            merge_range(sh, top, left, bottom, right)
        else:
            return
        self._render_sheet_to_grid()
        self.schedule_save()

    # ------------------------------------------------------------------
    # Clipboard, Fill, Structural Rows/Cols, Sort, Find, Filter, Auto-Sum
    # ------------------------------------------------------------------

    def copy_selection(self) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        tsv = range_to_tsv(sh, self.evaluated, top, left, bottom, right)
        cells_block: Dict[Tuple[int, int], Dict[str, Any]] = {}
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                cdata = sh.get("cells", {}).get(format_cell_ref(r, c))
                if cdata:
                    cells_block[(r - top, c - left)] = copy.deepcopy(cdata)
        self._internal_clip_tsv = tsv
        self._internal_clip_cells = {
            "rows": bottom - top + 1,
            "cols": right - left + 1,
            "cells": cells_block,
        }
        QApplication.clipboard().setText(tsv)

    def cut_selection(self) -> None:
        self.copy_selection()
        self._clear_selected_values()

    def paste_at_cursor(self, values_only: bool = False) -> None:
        clip_text = QApplication.clipboard().text()
        start_r = max(0, self.table.currentRow())
        start_c = max(0, self.table.currentColumn())
        sh = active_sheet(self.workbook)

        if (
            not values_only
            and self._internal_clip_cells is not None
            and (clip_text == self._internal_clip_tsv or (clip_text == "" and self._internal_clip_tsv != ""))
        ):
            self._push_undo("Paste")
            rows_n = self._internal_clip_cells["rows"]
            cols_n = self._internal_clip_cells["cols"]
            sh["rowCount"] = max(sh["rowCount"], start_r + rows_n)
            sh["colCount"] = max(sh["colCount"], start_c + cols_n)
            cells = sh.setdefault("cells", {})
            cblock = self._internal_clip_cells["cells"]
            for dr in range(rows_n):
                for dc in range(cols_n):
                    dest_ref = format_cell_ref(start_r + dr, start_c + dc)
                    if (dr, dc) in cblock:
                        cells[dest_ref] = copy.deepcopy(cblock[(dr, dc)])
                    else:
                        cells.pop(dest_ref, None)
            self._render_sheet_to_grid()
            self.schedule_save()
            return

        if not clip_text and self._internal_clip_tsv:
            clip_text = self._internal_clip_tsv
        grid = parse_tsv_text(clip_text)
        if not grid:
            return
        self._push_undo("Paste")
        max_cols = max((len(row) for row in grid), default=0)
        sh["rowCount"] = max(sh["rowCount"], start_r + len(grid))
        sh["colCount"] = max(sh["colCount"], start_c + max_cols)
        cells = sh.setdefault("cells", {})
        for dr, row_vals in enumerate(grid):
            for dc, val in enumerate(row_vals):
                dest_ref = format_cell_ref(start_r + dr, start_c + dc)
                cur = dict(cells.get(dest_ref, {}))
                if val == "":
                    cur.pop("raw", None)
                else:
                    cur["raw"] = val
                nc = normalize_cell(cur)
                if nc:
                    cells[dest_ref] = nc
                else:
                    cells.pop(dest_ref, None)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _clear_selected_values(self) -> None:
        self._update_selected_cells_style(lambda cell, _r, _c: cell.pop("raw", None), label="Clear Values")

    def _clear_selected_formatting(self) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        self._push_undo("Clear Format")
        cells = sh.setdefault("cells", {})
        for r in range(top, bottom + 1):
            for c in range(left, right + 1):
                ref = format_cell_ref(r, c)
                raw = (cells.get(ref, {}) or {}).get("raw")
                if raw:
                    cells[ref] = {"raw": raw}
                else:
                    cells.pop(ref, None)
        self._render_sheet_to_grid()
        self.schedule_save()

    def fill_down_selection(self) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        if bottom <= top:
            return
        self._push_undo("Fill Down")
        cells = sh.setdefault("cells", {})
        col_labels = [col_index_to_label(c) for c in range(left, right + 1)]
        for ci, c in enumerate(range(left, right + 1)):
            lbl = col_labels[ci]
            src = dict(cells.get(f"{lbl}{top + 1}", {}))
            raw = str(src.get("raw") or "")
            is_formula = raw.startswith("=")
            for r in range(top + 1, bottom + 1):
                dest_ref = f"{lbl}{r + 1}"
                if src:
                    cloned = dict(src)
                    if is_formula:
                        cloned["raw"] = shift_formula_refs(raw, "row", 0, r - top, respect_abs=True)
                    cells[dest_ref] = cloned
                else:
                    cells.pop(dest_ref, None)
        self._render_sheet_to_grid()
        self.schedule_save()

    def fill_right_selection(self) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        if right <= left:
            return
        self._push_undo("Fill Right")
        cells = sh.setdefault("cells", {})
        col_labels = [col_index_to_label(c) for c in range(left, right + 1)]
        for r in range(top, bottom + 1):
            src = dict(cells.get(f"{col_labels[0]}{r + 1}", {}))
            raw = str(src.get("raw") or "")
            is_formula = raw.startswith("=")
            for ci in range(1, len(col_labels)):
                dest_ref = f"{col_labels[ci]}{r + 1}"
                if src:
                    cloned = dict(src)
                    if is_formula:
                        cloned["raw"] = shift_formula_refs(raw, "col", 0, ci, respect_abs=True)
                    cells[dest_ref] = cloned
                else:
                    cells.pop(dest_ref, None)
        self._render_sheet_to_grid()
        self.schedule_save()

    def autofill_drag_to(self, target_row: int, target_col: int) -> None:
        """Drag-fill selection downward or rightward cleanly with smart series/formula progression."""
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        cells = sh.setdefault("cells", {})

        if target_row > bottom:
            count = target_row - bottom
            self._push_undo("Auto-Fill")
            for c in range(left, right + 1):
                seeds = [copy.deepcopy(cells.get(format_cell_ref(r, c), {})) for r in range(top, bottom + 1)]
                gen = compute_autofill_values(seeds, count, axis="row")
                base_style = copy.deepcopy(seeds[-1]) if seeds else {}
                base_style.pop("raw", None)
                for step_i, val_raw in enumerate(gen):
                    dest_ref = format_cell_ref(bottom + 1 + step_i, c)
                    nc_obj = dict(base_style)
                    if val_raw != "":
                        nc_obj["raw"] = val_raw
                    nc = normalize_cell(nc_obj)
                    if nc:
                        cells[dest_ref] = nc
                    else:
                        cells.pop(dest_ref, None)
            self._render_sheet_to_grid()
            self.schedule_save()
        elif target_col > right:
            count = target_col - right
            self._push_undo("Auto-Fill")
            for r in range(top, bottom + 1):
                seeds = [copy.deepcopy(cells.get(format_cell_ref(r, c), {})) for c in range(left, right + 1)]
                gen = compute_autofill_values(seeds, count, axis="col")
                base_style = copy.deepcopy(seeds[-1]) if seeds else {}
                base_style.pop("raw", None)
                for step_i, val_raw in enumerate(gen):
                    dest_ref = format_cell_ref(r, right + 1 + step_i)
                    nc_obj = dict(base_style)
                    if val_raw != "":
                        nc_obj["raw"] = val_raw
                    nc = normalize_cell(nc_obj)
                    if nc:
                        cells[dest_ref] = nc
                    else:
                        cells.pop(dest_ref, None)
            self._render_sheet_to_grid()
            self.schedule_save()

    def _sync_frozen_top_overlay(
        self,
        sh: Dict[str, Any],
        rc: int,
        cc: int,
        default_w: int,
        default_h: int,
        force: bool = False,
    ) -> None:
        fr = min(rc, max(0, int(sh.get("freezeRows") or 0)))
        fc = min(cc, max(0, int(sh.get("freezeCols") or 0)))

        col_widths = sh.get("colWidths") or {}
        row_heights = sh.get("rowHeights") or {}
        merges_sig = tuple(tuple(m) for m in sh.get("merges", []))
        pane_sig = (
            fr,
            fc,
            rc,
            cc,
            default_w,
            default_h,
            tuple(sorted(col_widths.items())),
            tuple(sorted(row_heights.items())),
            merges_sig,
        )
        if not force and pane_sig == self._frozen_pane_sig:
            return
        self._frozen_pane_sig = pane_sig

        # Hide frozen rows/cols inside main grid so Row 1 / Col A are never duplicated visually
        self.table.horizontalHeader().setVisible(fr == 0)
        self.table.verticalHeader().setVisible(fc == 0)
        row_limit = rc if force else min(rc, max(self._prev_fr, fr))
        col_limit = cc if force else min(cc, max(self._prev_fc, fc))
        for r in range(row_limit):
            self.table.setRowHidden(r, r < fr)
        for c in range(col_limit):
            self.table.setColumnHidden(c, c < fc)
        self._prev_fr = fr
        self._prev_fc = fc

        hdr_h = max(24, self.table.horizontalHeader().height() or 26)
        vhdr_w = self.table.verticalHeader().width() or 44

        frozen_rows_h = sum(int(row_heights.get(str(r), default_h)) for r in range(fr))
        frozen_cols_w = sum(int(col_widths.get(str(c), default_w)) for c in range(fc))

        # 1. Top Frozen Pane (shares self.model — zero item cloning)
        if fr > 0:
            self.frozen_top_table.clearSpans()
            self.frozen_top_table.horizontalHeader().setVisible(True)
            self.frozen_top_table.verticalHeader().setVisible(fc == 0)
            for r in range(rc):
                self.frozen_top_table.setRowHidden(r, r >= fr)
            for r in range(fr):
                self.frozen_top_table.setRowHeight(r, int(row_heights.get(str(r), default_h)))
            for c in range(cc):
                self.frozen_top_table.setColumnWidth(c, int(col_widths.get(str(c), default_w)))
                self.frozen_top_table.setColumnHidden(c, c < fc)
            for r0, c0, rs, cs in sh.get("merges", []):
                if r0 < fr and r0 + rs <= fr and c0 + cs <= cc and (rs > 1 or cs > 1):
                    self.frozen_top_table.setSpan(r0, c0, rs, cs)
            self.frozen_top_table.setFixedHeight(min(260, hdr_h + frozen_rows_h + 2))
            self.frozen_top_table.setVisible(True)
            self.frozen_top_table.horizontalScrollBar().setValue(self.table.horizontalScrollBar().value())
        else:
            self.frozen_top_table.setVisible(False)

        # 2. Left Frozen Pane (shares self.model — zero item cloning)
        if fc > 0:
            self.frozen_left_table.clearSpans()
            self.frozen_left_table.horizontalHeader().setVisible(fr == 0)
            self.frozen_left_table.verticalHeader().setVisible(True)
            self.frozen_left_table.verticalHeader().setDefaultSectionSize(default_h)
            for c in range(cc):
                self.frozen_left_table.setColumnHidden(c, c >= fc)
                if c < fc:
                    self.frozen_left_table.setColumnWidth(c, int(col_widths.get(str(c), default_w)))
            for r in range(rc):
                self.frozen_left_table.setRowHidden(r, r < fr)
            for r_key, h_val in row_heights.items():
                try:
                    r_idx = int(r_key)
                except (TypeError, ValueError):
                    continue
                if 0 <= r_idx < rc:
                    self.frozen_left_table.setRowHeight(r_idx, int(h_val))
            for r0, c0, rs, cs in sh.get("merges", []):
                if c0 < fc and c0 + cs <= fc and r0 + rs <= rc and (rs > 1 or cs > 1):
                    self.frozen_left_table.setSpan(r0, c0, rs, cs)
            self.frozen_left_table.setFixedWidth(min(360, vhdr_w + frozen_cols_w + 2))
            self.frozen_left_table.setVisible(True)
            self.frozen_left_table.verticalScrollBar().setValue(self.table.verticalScrollBar().value())
        else:
            self.frozen_left_table.setVisible(False)

        # 3. Top-Left Corner Intersection Pane (shares self.model — zero item cloning)
        if fr > 0 and fc > 0:
            self.frozen_corner_table.clearSpans()
            self.frozen_corner_table.horizontalHeader().setVisible(True)
            self.frozen_corner_table.verticalHeader().setVisible(True)
            for r in range(rc):
                self.frozen_corner_table.setRowHidden(r, r >= fr)
            for c in range(cc):
                self.frozen_corner_table.setColumnHidden(c, c >= fc)
            for c in range(fc):
                self.frozen_corner_table.setColumnWidth(c, int(col_widths.get(str(c), default_w)))
            for r in range(fr):
                self.frozen_corner_table.setRowHeight(r, int(row_heights.get(str(r), default_h)))
            for r0, c0, rs, cs in sh.get("merges", []):
                if r0 + rs <= fr and c0 + cs <= fc and (rs > 1 or cs > 1):
                    self.frozen_corner_table.setSpan(r0, c0, rs, cs)
            self.frozen_corner_table.setFixedWidth(self.frozen_left_table.width())
            self.frozen_corner_table.setFixedHeight(self.frozen_top_table.height())
            self.frozen_corner_table.setVisible(True)
        else:
            self.frozen_corner_table.setVisible(False)

    def _toggle_inline_chart_overlay(self) -> None:
        if not hasattr(self, "inline_chart_card"):
            return
        show = not self.inline_chart_card.isVisible()
        self.inline_chart_card.setVisible(show)
        if show:
            self._refresh_inline_chart_overlay()

    def _refresh_inline_chart_overlay(self) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        if top == bottom and left == right:
            max_r, max_c = 0, 0
            for ref in sh.get("cells", {}):
                rc = parse_cell_ref(ref)
                if rc:
                    max_r = max(max_r, rc[0])
                    max_c = max(max_c, rc[1])
            top, left, bottom, right = 0, 0, max_r, max_c
        series = extract_chart_series(sh, self.evaluated, top, left, bottom, right)
        helper = SheetChartDialog(series, parent=self)
        pix = helper._render_pixmap(310, 165)
        helper.close()
        self.lbl_inline_chart.setPixmap(pix)

    def _open_chart_dialog(self) -> None:
        top, left, bottom, right = self._selected_box()
        sh = active_sheet(self.workbook)
        if top == bottom and left == right:
            max_r, max_c = 0, 0
            for ref in sh.get("cells", {}):
                rc = parse_cell_ref(ref)
                if rc:
                    max_r = max(max_r, rc[0])
                    max_c = max(max_c, rc[1])
            top, left, bottom, right = 0, 0, max_r, max_c
        series = extract_chart_series(sh, self.evaluated, top, left, bottom, right)
        dlg = SheetChartDialog(series, parent=self)
        dlg.setStyleSheet(self.window().styleSheet() if self.window() else "")
        dlg.exec()

    def _open_cond_format_dialog(self) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        rng_str = f"{format_cell_ref(top, left)}:{format_cell_ref(bottom, right)}"
        op, ok = QInputDialog.getItem(
            self,
            "Conditional Formatting Rule",
            f"Target range: {rng_str}\nCondition operator (select 'clear' to remove rules on sheet):",
            [">", "<", ">=", "<=", "==", "!=", "contains", "not_empty", "color_scale", "clear_all"],
            0,
            False,
        )
        if not ok or not op:
            return
        if op == "clear_all":
            self._push_undo("Conditional Format")
            sh["condRules"] = []
            self._render_sheet_to_grid()
            self.schedule_save()
            return
        if op == "color_scale":
            nums: List[float] = []
            for rr in range(top, bottom + 1):
                for cc in range(left, right + 1):
                    v = self.evaluated.get(format_cell_ref(rr, cc), {}).get("numeric")
                    if v is not None:
                        nums.append(float(v))
            lo_v = min(nums) if nums else 0.0
            hi_v = max(nums) if nums else 100.0
            self._push_undo("Conditional Format")
            sh.setdefault("condRules", []).append({
                "range": rng_str,
                "op": "color_scale",
                "min_val": lo_v,
                "max_val": hi_v if hi_v > lo_v else lo_v + 100.0,
            })
            self._render_sheet_to_grid()
            self.schedule_save()
            return
        val = ""
        if op != "not_empty":
            val, ok_v = QInputDialog.getText(self, "Rule Threshold / Text", f"Compare cell {op}:")
            if not ok_v:
                return
        col = QColorDialog.getColor(QColor("#DFF6DD"), self, "Pick Highlight Fill Color")
        if not col.isValid():
            return
        bg_hex = col.name().upper()
        fg_hex = "#107C41" if _is_light_hex(bg_hex) else "#FFFFFF"
        self._push_undo("Conditional Format")
        sh.setdefault("condRules", []).append({
            "range": rng_str,
            "op": op,
            "value": val,
            "bg": bg_hex,
            "fg": fg_hex,
        })
        self._render_sheet_to_grid()
        self.schedule_save()

    def _open_validation_dialog(self) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        rng_str = f"{format_cell_ref(top, left)}:{format_cell_ref(bottom, right)}"
        existing = ", ".join(get_validation_choices(sh, top, left))
        raw, ok = QInputDialog.getText(
            self,
            "Dropdown Data Validation",
            f"Comma-separated dropdown choices for {rng_str} (leave blank to clear):",
            text=existing,
        )
        if not ok:
            return
        self._push_undo("Validation")
        vals = sh.setdefault("validations", {})
        choices = [x.strip() for x in raw.split(",") if x.strip()]
        if choices:
            vals[rng_str] = choices
        else:
            vals.pop(rng_str, None)
        self._render_sheet_to_grid()
        self.schedule_save()

    def apply_named_ranges(self, named_ranges: Dict[str, str]) -> None:
        """Update workbook named ranges, recalculate active sheet, and persist."""
        self._push_undo("Named Ranges")
        self.workbook["named_ranges"] = normalize_named_ranges(named_ranges)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _open_named_ranges_dialog(self) -> None:
        top, left, bottom, right = self._selected_box()
        default_rng = f"{format_cell_ref(top, left)}:{format_cell_ref(bottom, right)}"
        dlg = NamedRangesDialog(self.workbook.get("named_ranges", {}), default_range=default_rng, parent=self)
        dlg.setStyleSheet(self.window().styleSheet() if self.window() else "")
        if dlg.exec():
            self.apply_named_ranges(dlg.named_ranges)

    def _pivot_source_rows(self) -> List[List[Any]]:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        box = (top, left, bottom, right) if (bottom > top or right > left) else None
        return extract_sheet_rows(sh, self.evaluated, box=box)

    def create_pivot_sheet(
        self,
        group_col: int,
        val_col: int,
        agg: str = "SUM",
        rows: Optional[List[List[Any]]] = None,
        include_total: bool = False,
        target_mode: str = "new_sheet",
    ) -> Dict[str, Any]:
        """Build pivot summary from rows (or active sheet) into a new `Pivot_N` tab or at cursor."""
        src_rows = rows if rows is not None else self._pivot_source_rows()
        summary = build_pivot_summary(src_rows, group_col, val_col, agg, include_total=include_total)
        if target_mode == "cursor":
            self._push_undo("Pivot Insert")
            target_sh = active_sheet(self.workbook)
            start_r = max(0, self.table.currentRow())
            start_c = max(0, self.table.currentColumn())
            preserve_cursor = True
        else:
            self._push_undo("Pivot Sheet")
            target_sh = add_sheet(self.workbook, next_pivot_sheet_name(self.workbook))
            self.workbook["activeSheetId"] = target_sh["id"]
            start_r, start_c = 0, 0
            preserve_cursor = False

        write_rows_to_sheet(target_sh, summary, start_row=start_r, start_col=start_c, style_header=True)
        if include_total and len(summary) > 2:
            tot_r = start_r + len(summary) - 1
            cells = target_sh.setdefault("cells", {})
            for c_off in range(len(summary[-1])):
                ref = format_cell_ref(tot_r, start_c + c_off)
                if ref in cells:
                    cells[ref]["bold"] = True
        self._render_sheet_to_grid(preserve_cursor=preserve_cursor)
        self.schedule_save()
        return target_sh

    def _open_pivot_dialog(self) -> None:
        rows = self._pivot_source_rows()
        if len(rows) < 2:
            QMessageBox.information(
                self,
                "Quick Pivot Summary",
                "Add at least a header row and one data row (or select a table range) first.",
            )
            return
        dlg = PivotSummaryDialog(rows, parent=self)
        dlg.setStyleSheet(self.window().styleSheet() if self.window() else "")
        if dlg.exec():
            g, v, agg = dlg.selected_options()
            self.create_pivot_sheet(
                g,
                v,
                agg,
                rows=rows,
                include_total=dlg.chk_grand_total.isChecked(),
                target_mode=str(dlg.combo_target.currentData() or "new_sheet"),
            )

    def import_table_text(
        self,
        text: str,
        target_mode: str = "cursor",
        delimiter: Optional[str] = None,
        sheet_name: Optional[str] = None,
    ) -> int:
        """Parse CSV/TSV/Markdown pipe table text and write into active sheet or a new sheet."""
        rows = parse_table_text(text, delimiter=delimiter)
        if not rows:
            return 0
        self._push_undo("Import Table")
        if target_mode == "new_sheet":
            target_sh = add_sheet(self.workbook, (sheet_name or "").strip() or "Imported Table")
            start_r, start_c = 0, 0
            self.workbook["activeSheetId"] = target_sh["id"]
        elif target_mode == "a1":
            target_sh = active_sheet(self.workbook)
            start_r, start_c = 0, 0
        else:
            target_sh = active_sheet(self.workbook)
            start_r = max(0, self.table.currentRow())
            start_c = max(0, self.table.currentColumn())
        write_rows_to_sheet(target_sh, rows, start_row=start_r, start_col=start_c, style_header=False)
        self._render_sheet_to_grid(preserve_cursor=(target_mode != "new_sheet"))
        self.schedule_save()
        return len(rows)

    def _open_table_import_dialog(self) -> None:
        dlg = TableImportDialog(parent=self)
        dlg.setStyleSheet(self.window().styleSheet() if self.window() else "")
        if dlg.exec():
            text = dlg.edit_text.toPlainText()
            if not text.strip():
                return
            self.import_table_text(
                text,
                target_mode=str(dlg.combo_target.currentData() or "cursor"),
                delimiter=dlg.combo_delimiter.currentData(),
                sheet_name=dlg.edit_sheet_name.text(),
            )

    def _insert_sparkline_formula(self) -> None:
        self._insert_quick_function("SPARKLINE")

    def _insert_row_rel(self, offset: int) -> None:
        r = max(0, self.table.currentRow()) + offset
        self._push_undo("Insert Row")
        insert_row(active_sheet(self.workbook), r)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _delete_selected_rows(self) -> None:
        top, _, bottom, _ = self._selected_box()
        self._push_undo("Delete Row")
        sh = active_sheet(self.workbook)
        for _ in range(bottom - top + 1):
            delete_row(sh, top)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _insert_col_rel(self, offset: int) -> None:
        c = max(0, self.table.currentColumn()) + offset
        self._push_undo("Insert Column")
        insert_col(active_sheet(self.workbook), c)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _delete_selected_cols(self) -> None:
        _, left, _, right = self._selected_box()
        self._push_undo("Delete Column")
        sh = active_sheet(self.workbook)
        for _ in range(right - left + 1):
            delete_col(sh, left)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _sort_selection(self, ascending: bool) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        if top == bottom:
            # Auto-expand to all populated rows if single cell selected
            max_r = top
            max_c = left
            for ref in sh.get("cells", {}):
                rc = parse_cell_ref(ref)
                if rc and rc[0] >= top:
                    max_r = max(max_r, rc[0])
                    max_c = max(max_c, rc[1])
            bottom = max_r
            left = 0
            right = max_c
        sort_col = max(0, self.table.currentColumn())
        if bottom <= top:
            return
        self._push_undo("Sort")
        sort_sheet_rows(sh, top, left, bottom, right, sort_col, ascending=ascending, evaluated_map=self.evaluated)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _trim_selection(self) -> None:
        def _trim(cell: Dict[str, Any], _r: int, _c: int) -> None:
            raw = cell.get("raw")
            if raw and not str(raw).startswith("="):
                cell["raw"] = " ".join(str(raw).split())
        self._update_selected_cells_style(_trim)

    def _insert_quick_function(self, fn: str) -> None:
        sh = active_sheet(self.workbook)
        top, left, bottom, right = self._selected_box()
        if top == bottom and left == right:
            # Find contiguous non-empty numbers above cursor
            end_r = top - 1
            start_r = end_r
            while start_r >= 0 and format_cell_ref(start_r, left) in sh.get("cells", {}):
                start_r -= 1
            start_r += 1
            if end_r >= start_r:
                formula = f"={fn}({format_cell_ref(start_r, left)}:{format_cell_ref(end_r, left)})"
                self._on_cell_edited(top, left, formula)
            else:
                self.edit_formula.setText(f"={fn}()")
                self.edit_formula.setFocus()
                self.edit_formula.setCursorPosition(len(fn) + 2)
        else:
            formula = f"={fn}({format_cell_ref(top, left)}:{format_cell_ref(bottom, right)})"
            dest_r = min(sh["rowCount"] - 1, bottom + 1)
            self._on_cell_edited(dest_r, left, formula)

    def _insert_template_formula(self, formula: str) -> None:
        r, c = max(0, self.table.currentRow()), max(0, self.table.currentColumn())
        self._on_cell_edited(r, c, formula)

    def _toggle_find_bar(self) -> None:
        vis = not self.find_bar.isVisible()
        self.find_bar.setVisible(vis)
        if vis:
            self.edit_find_q.setFocus()
            self.edit_find_q.selectAll()

    def _run_find(self, forward: bool = True) -> None:
        sh = active_sheet(self.workbook)
        hits = find_matching_cells(sh, self.evaluated, self.edit_find_q.text(), self.chk_find_case.isChecked())
        self._find_hits = hits
        if not hits:
            self.lbl_find_status.setText("0 matches")
            return
        if forward:
            self._find_cursor = (self._find_cursor + 1) % len(hits)
        else:
            self._find_cursor = (self._find_cursor - 1) % len(hits)
        r, c = hits[self._find_cursor]
        self.table.setCurrentCell(r, c)
        self.lbl_find_status.setText(f"{self._find_cursor + 1} / {len(hits)}")

    def _replace_current(self) -> None:
        q = self.edit_find_q.text()
        rep = self.edit_replace_q.text()
        if not q:
            return
        r, c = max(0, self.table.currentRow()), max(0, self.table.currentColumn())
        sh = active_sheet(self.workbook)
        ref = format_cell_ref(r, c)
        raw = str((sh.get("cells", {}).get(ref, {}) or {}).get("raw") or "")
        if not raw:
            self._run_find(True)
            return
        new_raw = raw.replace(q, rep) if self.chk_find_case.isChecked() else self._ireplace(raw, q, rep)
        if new_raw != raw:
            self._on_cell_edited(r, c, new_raw)
        self._run_find(True)

    def _replace_all(self) -> None:
        q = self.edit_find_q.text()
        rep = self.edit_replace_q.text()
        if not q:
            return
        sh = active_sheet(self.workbook)
        self._push_undo("Replace All")
        count = 0
        case = self.chk_find_case.isChecked()
        for ref, cdata in list(sh.get("cells", {}).items()):
            raw = str(cdata.get("raw") or "")
            new_raw = raw.replace(q, rep) if case else self._ireplace(raw, q, rep)
            if new_raw != raw:
                cdata["raw"] = new_raw
                count += 1
        self._render_sheet_to_grid()
        self.schedule_save()
        self.lbl_find_status.setText(f"Replaced {count} cell(s)")

    @staticmethod
    def _ireplace(text: str, old: str, new: str) -> str:
        import re
        return re.sub(re.escape(old), lambda _m: new, text, flags=re.IGNORECASE)

    def _toggle_filter_bar(self) -> None:
        self.filter_bar.setVisible(not self.filter_bar.isVisible())
        if self.filter_bar.isVisible():
            self.edit_filter_q.setFocus()

    def _apply_row_filter(self) -> None:
        q = self.edit_filter_q.text().strip().lower()
        col_idx = self.combo_filter_col.currentData()
        keep_top = self.spin_filter_header.value()
        sh = active_sheet(self.workbook)
        cc = int(sh.get("colCount") or DEFAULT_COLS)
        rc = int(sh.get("rowCount") or DEFAULT_ROWS)
        fr = int(sh.get("freezeRows") or 0)
        for r in range(rc):
            if r < fr:
                self.table.setRowHidden(r, True)
                continue
            if not q or r < keep_top:
                self.table.setRowHidden(r, False)
                continue
            cols_to_check = range(cc) if (col_idx is None or col_idx < 0) else [int(col_idx)]
            matched = False
            for c in cols_to_check:
                ref = format_cell_ref(r, c)
                disp = str(self.evaluated.get(ref, {}).get("display") or "").lower()
                if q in disp:
                    matched = True
                    break
            self.table.setRowHidden(r, not matched)

    def _clear_row_filter(self) -> None:
        self.edit_filter_q.clear()
        fr = int(active_sheet(self.workbook).get("freezeRows") or 0)
        for r in range(self.table.rowCount()):
            self.table.setRowHidden(r, r < fr)

    def _handle_context_action(self, action_key: str) -> None:
        dispatch = {
            "cut": self.cut_selection,
            "copy": self.copy_selection,
            "paste": self.paste_at_cursor,
            "paste_values": lambda: self.paste_at_cursor(values_only=True),
            "insert_row_above": lambda: self._insert_row_rel(0),
            "insert_row_below": lambda: self._insert_row_rel(1),
            "delete_row": self._delete_selected_rows,
            "insert_col_left": lambda: self._insert_col_rel(0),
            "insert_col_right": lambda: self._insert_col_rel(1),
            "delete_col": self._delete_selected_cols,
            "merge_toggle": self.toggle_merge_selection,
            "autofit_col": self._autofit_selected_columns,
            "freeze_here": self._freeze_at_current,
            "unfreeze": lambda: self._set_freeze(0, 0),
            "clear_values": self._clear_selected_values,
            "clear_format": self._clear_selected_formatting,
        }
        fn = dispatch.get(action_key)
        if fn:
            fn()

    def _autofit_column_index(self, col: int) -> None:
        sh = active_sheet(self.workbook)
        fm = self.table.fontMetrics()
        self._push_undo("Auto-Fit Column")
        w = 70
        for r in range(sh["rowCount"]):
            disp = str(self.evaluated.get(format_cell_ref(r, col), {}).get("display") or "")
            if disp:
                w = max(w, min(520, fm.horizontalAdvance(disp) + 28))
        sh.setdefault("colWidths", {})[str(col)] = w
        self._render_sheet_to_grid()
        self.schedule_save()

    def _autofit_selected_columns(self) -> None:
        sh = active_sheet(self.workbook)
        _, left, _, right = self._selected_box()
        fm = self.table.fontMetrics()
        self._push_undo("Auto-Fit Column")
        for c in range(left, right + 1):
            w = 70
            for r in range(sh["rowCount"]):
                ref = format_cell_ref(r, c)
                disp = str(self.evaluated.get(ref, {}).get("display") or "")
                if disp:
                    w = max(w, min(520, fm.horizontalAdvance(disp) + 28))
            sh.setdefault("colWidths", {})[str(c)] = w
        self._render_sheet_to_grid()
        self.schedule_save()

    def _on_col_resized(self, col: int, _old: int, new_w: int) -> None:
        if self._is_loading_ui:
            return
        sh = active_sheet(self.workbook)
        w = max(28, min(900, int(new_w)))
        sh.setdefault("colWidths", {})[str(col)] = w
        fc = int(sh.get("freezeCols") or 0)
        if hasattr(self, "frozen_top_table") and self.frozen_top_table.isVisible():
            self.frozen_top_table.setColumnWidth(col, w)
        if hasattr(self, "frozen_left_table") and self.frozen_left_table.isVisible() and col < fc:
            self.frozen_left_table.setColumnWidth(col, w)
        if hasattr(self, "frozen_corner_table") and self.frozen_corner_table.isVisible() and col < fc:
            self.frozen_corner_table.setColumnWidth(col, w)
        self.schedule_save()

    def _on_row_resized(self, row: int, _old: int, new_h: int) -> None:
        if self._is_loading_ui:
            return
        sh = active_sheet(self.workbook)
        h = max(18, min(400, int(new_h)))
        sh.setdefault("rowHeights", {})[str(row)] = h
        self._custom_row_heights.add(row)
        if hasattr(self, "frozen_left_table") and self.frozen_left_table.isVisible():
            self.frozen_left_table.setRowHeight(row, h)
        self.schedule_save()

    def _toggle_gridlines(self) -> None:
        sh = active_sheet(self.workbook)
        sh["showGridlines"] = not sh.get("showGridlines", True)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _set_freeze(self, rows: int, cols: int) -> None:
        sh = active_sheet(self.workbook)
        sh["freezeRows"] = max(0, int(rows))
        sh["freezeCols"] = max(0, int(cols))
        self._render_sheet_to_grid()
        self.schedule_save()

    def _freeze_at_current(self) -> None:
        r = max(0, self.table.currentRow())
        c = max(0, self.table.currentColumn())
        self._set_freeze(r, c)

    def _append_rows(self) -> None:
        sh = active_sheet(self.workbook)
        sh["rowCount"] = int(sh.get("rowCount") or DEFAULT_ROWS) + 50
        self._render_sheet_to_grid()
        self.schedule_save()

    def _append_cols(self) -> None:
        sh = active_sheet(self.workbook)
        sh["colCount"] = min(256, int(sh.get("colCount") or DEFAULT_COLS) + 10)
        self._render_sheet_to_grid()
        self.schedule_save()

    def _on_zoom_changed(self) -> None:
        if self._is_loading_ui:
            return
        z = self.combo_zoom.currentData() or 100
        active_sheet(self.workbook)["zoom"] = int(z)
        self._render_sheet_to_grid()
        self.schedule_save()

    # ------------------------------------------------------------------
    # Sheet Tabs Management
    # ------------------------------------------------------------------

    def _switch_sheet(self, sheet_id: str) -> None:
        self.workbook["activeSheetId"] = sheet_id
        self._render_sheet_to_grid(preserve_cursor=False)
        self.schedule_save()

    def _on_add_sheet(self) -> None:
        self._push_undo("Add Sheet")
        add_sheet(self.workbook)
        self._render_sheet_to_grid(preserve_cursor=False)
        self.schedule_save()

    def _show_sheet_tab_menu(self, global_pos, sheet_id: str) -> None:
        m = QMenu(self)
        m.addAction("✏️ Rename Sheet...", lambda: self._on_rename_sheet(sheet_id))
        m.addAction("📑 Duplicate Sheet", lambda: self._on_duplicate_sheet(sheet_id))
        if len(self.workbook["sheets"]) > 1:
            m.addSeparator()
            m.addAction("🗑 Delete Sheet", lambda: self._on_delete_sheet(sheet_id))
        m.exec(global_pos)

    def _on_rename_sheet(self, sheet_id: str) -> None:
        sh = next((s for s in self.workbook["sheets"] if s["id"] == sheet_id), None)
        if not sh:
            return
        name, ok = QInputDialog.getText(self, "Rename Sheet", "Sheet name:", text=sh["name"])
        if not ok:
            return
        try:
            self._push_undo("Rename Sheet")
            rename_sheet(self.workbook, sheet_id, name)
            self._render_sheet_to_grid()
            self.schedule_save()
        except ValueError as exc:
            self._pop_last_undo()
            QMessageBox.warning(self, "Rename Sheet", str(exc))

    def _on_duplicate_sheet(self, sheet_id: str) -> None:
        self._push_undo("Duplicate Sheet")
        duplicate_sheet(self.workbook, sheet_id)
        self._render_sheet_to_grid(preserve_cursor=False)
        self.schedule_save()

    def _on_delete_sheet(self, sheet_id: str) -> None:
        try:
            self._push_undo("Delete Sheet")
            delete_sheet(self.workbook, sheet_id)
            self._render_sheet_to_grid(preserve_cursor=False)
            self.schedule_save()
        except ValueError as exc:
            self._pop_last_undo()
            QMessageBox.warning(self, "Delete Sheet", str(exc))

    # ------------------------------------------------------------------
    # SQLite DB Workbook Library & External Open/Save/Print
    # ------------------------------------------------------------------

    def schedule_save(self) -> None:
        if self._disposed:
            return
        self.lbl_save_status.setText("Saving...")
        if self.db is not None and self.workbook.get("id") and hasattr(self.db, "set_setting_debounced"):
            self.db.set_setting_debounced(SETTING_KEY_ACTIVE_WORKBOOK, self.workbook["id"], delay_ms=250)
        self._save_timer.start()

    def save_now(self) -> None:
        self.flush_state_to_db()
        self._reload_workbook_selector()

    def _reload_workbook_selector(self) -> None:
        items = list_workbooks_from_db(self.db)
        self._is_loading_ui = True
        try:
            self.combo_workbooks.clear()
            for item in items:
                self.combo_workbooks.addItem(item["name"], item["id"])
            idx = self.combo_workbooks.findData(self.workbook["id"])
            if idx >= 0:
                self.combo_workbooks.setCurrentIndex(idx)
            elif not items:
                self.combo_workbooks.addItem(self.workbook["name"], self.workbook["id"])
        finally:
            self._is_loading_ui = False

    def _on_workbook_selected(self, idx: int) -> None:
        if self._is_loading_ui or idx < 0:
            return
        wb_id = self.combo_workbooks.itemData(idx)
        self.open_workbook_by_id(wb_id)

    def open_workbook_by_id(self, wb_id: str) -> None:
        """Load a specific saved workbook from DB by ID (Command Palette / Recent Hub / selector)."""
        if not wb_id or wb_id == self.workbook.get("id"):
            return
        self._save_timer.stop()
        save_workbook_to_db(self.db, self.workbook, set_active=False)
        self.workbook = load_workbook_from_db(self.db, wb_id)
        self._clear_undo_history()
        self._reload_workbook_selector()
        self._render_sheet_to_grid(preserve_cursor=False)
        self.lbl_save_status.setText("Loaded from DB")

    def _on_workbook_name_edited(self) -> None:
        name = self.edit_wb_name.text().strip()
        if not name or name == self.workbook.get("name"):
            self.edit_wb_name.setText(self.workbook.get("name", "Untitled Spreadsheet"))
            return
        self.workbook["name"] = name
        self.save_now()

    def _on_new_workbook(self) -> None:
        name, ok = QInputDialog.getText(self, "New Spreadsheet", "Workbook name:", text="Untitled Spreadsheet")
        if not ok:
            return
        save_workbook_to_db(self.db, self.workbook, set_active=False)
        self.workbook = create_starter_workbook(name.strip() or "Untitled Spreadsheet")
        self._clear_undo_history()
        self.save_now()
        self._render_sheet_to_grid(preserve_cursor=False)

    def _on_load_sample_template(self) -> None:
        save_workbook_to_db(self.db, self.workbook, set_active=False)
        self.workbook = create_sample_reference_workbook()
        self._clear_undo_history()
        self.save_now()
        self._render_sheet_to_grid(preserve_cursor=False)

    def _on_duplicate_workbook(self) -> None:
        self.save_now()
        self.workbook = duplicate_workbook_in_db(self.db, self.workbook)
        self._clear_undo_history()
        self._reload_workbook_selector()
        self._render_sheet_to_grid(preserve_cursor=False)

    def _on_delete_workbook(self) -> None:
        ans = QMessageBox.question(
            self,
            "Delete Workbook",
            f"Delete \"{self.workbook.get('name')}\" from database?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        self.workbook = delete_workbook_from_db(self.db, self.workbook["id"])
        self._clear_undo_history()
        self._reload_workbook_selector()
        self._render_sheet_to_grid(preserve_cursor=False)

    def _load_external_workbook_path(self, path: str, show_error_dialog: bool = True) -> bool:
        try:
            low = path.lower()
            if low.endswith(".xlsx"):
                wb = import_xlsx_to_workbook(path)
            elif low.endswith(".json"):
                with open(path, "r", encoding="utf-8-sig") as f:
                    wb = import_json_to_workbook(f.read())
            else:
                wb = import_csv_to_workbook(path)
            save_workbook_to_db(self.db, self.workbook, set_active=False)
            self.workbook = wb
            self._clear_undo_history()
            self.save_now()
            self._render_sheet_to_grid(preserve_cursor=False)
            return True
        except Exception as exc:
            if show_error_dialog:
                QMessageBox.warning(self, "Open Failed", str(exc))
            return False

    def open_file(self, path: str) -> None:
        """Open a dropped .xlsx / .csv / .tsv / .json file without blocking dialogs."""
        if not path or not os.path.isfile(path):
            return
        self._load_external_workbook_path(path, show_error_dialog=False)

    def open_external_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Spreadsheet File",
            "",
            "Spreadsheets (*.xlsx *.csv *.tsv *.json);;Excel Workbook (*.xlsx);;CSV Files (*.csv *.tsv);;JSON Workbook (*.json)",
        )
        if not path:
            return
        self._load_external_workbook_path(path, show_error_dialog=True)

    def save_as_external_file(self) -> None:
        default_stem = self.workbook.get("name", "Spreadsheet").replace(" ", "_")
        path, sel_filter = QFileDialog.getSaveFileName(
            self,
            "Save / Export Spreadsheet",
            f"{default_stem}.xlsx",
            "Excel Workbook (*.xlsx);;CSV UTF-8 (*.csv);;Tab-Separated TSV (*.tsv);;JSON Workbook (*.json);;Styled HTML (*.html);;PDF Document (*.pdf)",
        )
        if not path:
            return
        try:
            low = path.lower()
            sh = active_sheet(self.workbook)
            if low.endswith(".xlsx") or "Excel" in sel_filter and "." not in os.path.basename(path):
                if not low.endswith(".xlsx"):
                    path += ".xlsx"
                export_workbook_to_xlsx(self.workbook, path)
            elif low.endswith(".csv"):
                export_sheet_to_csv(sh, self.evaluated, path, delimiter=",")
            elif low.endswith(".tsv"):
                export_sheet_to_csv(sh, self.evaluated, path, delimiter="\t")
            elif low.endswith(".json"):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(export_workbook_to_json(self.workbook))
            elif low.endswith(".html"):
                html_str = render_sheet_to_html(self.workbook, sh["id"], self.evaluated)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(html_str)
            elif low.endswith(".pdf"):
                self._export_pdf(path)
            else:
                export_workbook_to_xlsx(self.workbook, path + ".xlsx")
            self.lbl_save_status.setText(f"Exported: {os.path.basename(path)}")
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))

    def _export_pdf(self, path: str) -> None:
        if not HAS_QT_PRINT or QPrinter is None:
            raise RuntimeError("QtPrintSupport / CUPS print driver is not available on this system.")
        sh = active_sheet(self.workbook)
        html_str = render_sheet_to_html(self.workbook, sh["id"], self.evaluated)
        doc = QTextDocument()
        doc.setHtml(html_str)
        printer = QPrinter(QPrinter.HighResolution)
        printer.setOutputFormat(QPrinter.PdfFormat)
        printer.setOutputFileName(path)
        doc.print_(printer)

    def print_or_pdf(self) -> None:
        if not HAS_QT_PRINT or QPrinter is None or QPrintDialog is None:
            QMessageBox.information(
                self,
                "Print Unavailable",
                "QtPrintSupport / CUPS driver is unavailable on this system. Use Save As -> HTML or .xlsx instead.",
            )
            return
        sh = active_sheet(self.workbook)
        html_str = render_sheet_to_html(self.workbook, sh["id"], self.evaluated)
        printer = QPrinter(QPrinter.HighResolution)
        dlg = QPrintDialog(printer, self)
        if dlg.exec():
            doc = QTextDocument()
            doc.setHtml(html_str)
            doc.print_(printer)

    def _go_home(self) -> None:
        self.save_now()
        self.switch_home_requested.emit()

    def reload_from_db(self) -> None:
        curr_id = str(self.workbook.get("id") or "").strip()
        curr_sheet_id = str(self.workbook.get("activeSheetId") or "").strip()
        active_id = (
            (self.db.get_setting(SETTING_KEY_ACTIVE_WORKBOOK, "") or "").strip()
            if self.db is not None
            else ""
        )
        known_ids = (
            {m.get("id") for m in list_workbooks_from_db(self.db)}
            if self.db is not None
            else set()
        )
        curr_exists = bool(curr_id and curr_id in known_ids)

        # Do not silently discard unsaved pending edits in an open workbook.
        if self._save_timer.isActive():
            self._reload_workbook_selector()
            return

        # Keep user's open workbook if it still exists cleanly and differs from active DB setting.
        if curr_exists and active_id and curr_id != active_id:
            reloaded = load_workbook_from_db(self.db, curr_id, set_active=False)
        else:
            reloaded = load_workbook_from_db(self.db)

        same_workbook = str(reloaded.get("id") or "") == curr_id
        self._clear_undo_history()
        self.workbook = reloaded
        if same_workbook and curr_sheet_id:
            if any(sh.get("id") == curr_sheet_id for sh in self.workbook.get("sheets") or []):
                self.workbook["activeSheetId"] = curr_sheet_id
        self._reload_workbook_selector()
        self._render_sheet_to_grid(preserve_cursor=same_workbook)
        self.lbl_save_status.setText("Loaded from DB")

    def toggle_nav_rail(self) -> None:
        """Legacy no-op kept for backward compatibility (sidebar moved to StudioAppDock)."""
        pass

    def flush_state_to_db(self) -> None:
        """Synchronously flush workbook & pending debounced DB settings."""
        self._save_timer.stop()
        if self.db is not None:
            save_workbook_to_db(self.db, self.workbook, set_active=True)
            if hasattr(self.db, "flush_pending_settings"):
                self.db.flush_pending_settings()
        if hasattr(self, "lbl_save_status"):
            self.lbl_save_status.setText("Saved in DB")

    def dispose_workspace(self) -> None:
        """Stop timers and flush pending workbook state on workspace unmount/close."""
        if self._disposed:
            self._save_timer.stop()
            return
        self.flush_state_to_db()
        self._disposed = True

    def shutdown(self) -> None:
        self.dispose_workspace()

    def apply_theme(self, theme_name: str) -> None:
        self.update_theme_ui(theme_name)

    def update_theme_ui(self, theme_name: str) -> None:
        key = (theme_name or "dark").lower()
        dark = is_dark_theme(key)
        self.delegate.dark_theme = dark
        sync_compat_theme_widgets(self.combo_theme, self.btn_theme_toggle, key)

        accent = "#005A9E" if not dark else "#60CDFF"
        if hasattr(self, "lbl_sidebar_stats"):
            self.lbl_sidebar_stats.setStyleSheet(
                f"color: {accent}; font-size: 11px; padding: 2px 8px; font-weight: 600;"
            )
        if hasattr(self, "table"):
            self.table.viewport().update()
        for ft in ("frozen_top_table", "frozen_left_table", "frozen_corner_table"):
            obj = getattr(self, ft, None)
            if obj is not None and obj.isVisible():
                obj.viewport().update()
