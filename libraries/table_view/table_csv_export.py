from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
    QTableView,
    QTableWidget,
    QWidget,
)

from libraries.utils import io_utils
from libraries.utils.log_utils import Logger


def collect_table_widget_rows(table: QTableWidget) -> tuple[list[str], list[list[str]]]:
    columns = [
        column for column in range(table.columnCount())
        if not table.isColumnHidden(column)
    ]
    headers = []
    for column in columns:
        header_item = table.horizontalHeaderItem(column)
        headers.append(header_item.text() if header_item is not None else "")
    rows = []
    for row in range(table.rowCount()):
        if table.isRowHidden(row):
            continue
        row_values = []
        for column in columns:
            item = table.item(row, column)
            row_values.append(item.text() if item is not None else "")
        rows.append(row_values)
    return headers, rows


def collect_table_view_rows(table: QTableView) -> tuple[list[str], list[list[str]]]:
    model = table.model()
    if model is None:
        return [], []
    columns = [
        column for column in range(model.columnCount())
        if not table.isColumnHidden(column)
    ]
    headers = [
        str(model.headerData(
            column,
            Qt.Orientation.Horizontal,
            Qt.ItemDataRole.DisplayRole,
        ) or "")
        for column in columns
    ]
    rows = []
    for row in range(model.rowCount()):
        if table.isRowHidden(row):
            continue
        row_values = []
        for column in columns:
            value = model.data(
                model.index(row, column),
                Qt.ItemDataRole.DisplayRole,
            )
            row_values.append("" if value is None else str(value))
        rows.append(row_values)
    return headers, rows


def export_table_widget_csv(
    table: QTableWidget,
    parent: QWidget,
    default_name: str,
) -> bool:
    headers, rows = collect_table_widget_rows(table)
    return _export_rows_csv(headers, rows, parent, default_name)


def export_table_view_csv(
    table: QTableView,
    parent: QWidget,
    default_name: str,
) -> bool:
    headers, rows = collect_table_view_rows(table)
    return _export_rows_csv(headers, rows, parent, default_name)


def _export_rows_csv(
    headers: list[str],
    rows: list[list[str]],
    parent: QWidget,
    default_name: str,
) -> bool:
    if not rows:
        QMessageBox.warning(parent, "导出 CSV", "表格为空，暂无可导出的内容。")
        return False
    default_path = f"{default_name}_{datetime.now():%Y%m%d_%H%M%S}.csv"
    file_path, _selected_filter = QFileDialog.getSaveFileName(
        parent,
        "导出 CSV",
        default_path,
        "CSV 文件 (*.csv);;所有文件 (*.*)",
    )
    if not file_path:
        return False
    if not file_path.casefold().endswith(".csv"):
        file_path += ".csv"
    if not io_utils.export_to_csv_path([headers, *rows], file_path):
        QMessageBox.critical(parent, "导出 CSV", f"写入文件失败：\n{file_path}")
        return False
    Logger().info(f"表格已导出为 CSV：{file_path}")
    return True
