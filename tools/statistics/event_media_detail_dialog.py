from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QStyle, QTableWidgetItem, QWidget

from libraries.base_dialog import BaseDialog
from tools.statistics import event_media_detail_tool
from libraries.table_view.table_context_menu import (
    CellCapability,
    ColumnSpec,
    TableContextMenu,
)
from libraries.utils.wwise import project_utils, soundbank_info_utils, waapi_utils, wem_utils
from ui.EventMediaDetail_ui import Ui_EventMediaDetail


COL_SHORT_NAME = 0
COL_PATH = 1
COL_WAV_SIZE = 2
COL_WEM_SIZE = 3


# EventMedia 详情：逐条展示当前 Event Bank 引用的媒体及其 WAV/WEM 实际大小
class EventMediaDetailDialog(BaseDialog, Ui_EventMediaDetail):

    def __init__(
        self,
        entry: soundbank_info_utils.EventMediaEntry,
        result: soundbank_info_utils.EventMediaResult,
        xml_path: str,
        parent: QWidget = None,
    ):
        super().__init__(parent)
        self.setupUi(self)
        self.__entry = entry
        self.__result = result
        self.__xml_path = xml_path
        self.__context_menu = TableContextMenu(
            self.tblMediaDetails,
            {
                column: ColumnSpec(CellCapability.TEXT)
                for column in range(self.tblMediaDetails.columnCount())
            },
            self.cell_text,
        )
        self.__context_menu.install()
        self.populate()

    def populate(self):
        self.lblTitle.setText(f"Event：{self.__entry.event_name}")
        detail = event_media_detail_tool.build_detail_rows(self.__entry, self.__result, self.__xml_path)
        self.tblMediaDetails.setUpdatesEnabled(False)
        try:
            self.tblMediaDetails.setRowCount(len(detail["rows"]))
            for row, item in enumerate(detail["rows"]):
                self.set_cell(row, COL_SHORT_NAME, item["original_path"], item["original_tooltip"])
                self.set_cell(row, COL_PATH, item["packed_path"], item["packed_tooltip"])
                self.set_cell(row, COL_WAV_SIZE, self.size_text(item["wav_size"]))
                self.set_cell(row, COL_WEM_SIZE, self.size_text(item["wem_size"]))
        finally:
            self.tblMediaDetails.setUpdatesEnabled(True)

        summary = (
            f"Media {len(self.__entry.media_files)} 个；"
            f"WAV 合计 {wem_utils.format_file_size(detail['wav_total'])}；"
            f"WEM 合计 {wem_utils.format_file_size(detail['wem_total'])}"
        )
        missing_wav = detail["missing_wav"]
        missing_wem = detail["missing_wem"]
        if missing_wav:
            summary += f"；{missing_wav} 个 WAV 未找到"
        if missing_wem:
            summary += f"；{missing_wem} 个 WEM 未找到"
        if self.__entry.language:
            summary += f"；语言：{self.__entry.language}"
        if self.__entry.bank_path:
            summary += f"；Bank：{self.__entry.bank_path}"
        self.lblSummary.setText(summary)
        self.adjust_columns_and_window()

    def cell_text(self, row: int, column: int) -> str:
        item = self.tblMediaDetails.item(row, column)
        return item.text() if item is not None else ""

    def set_cell(self, row: int, column: int, text: str, tooltip: str = ""):
        item = QTableWidgetItem(text)
        item.setToolTip(tooltip)
        if column in (COL_WAV_SIZE, COL_WEM_SIZE):
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
        self.tblMediaDetails.setItem(row, column, item)

    @staticmethod
    def size_text(size: int | None) -> str:
        return "-" if size is None else wem_utils.format_file_size(size)

    def adjust_columns_and_window(self):
        header = self.tblMediaDetails.horizontalHeader()
        header.setStretchLastSection(False)
        self.tblMediaDetails.resizeColumnsToContents()
        for column in range(self.tblMediaDetails.columnCount()):
            self.tblMediaDetails.setColumnWidth(
                column,
                self.tblMediaDetails.columnWidth(column) + 12,
            )
        widths = [
            self.tblMediaDetails.columnWidth(column)
            for column in range(self.tblMediaDetails.columnCount())
        ]
        margins = self.layout().contentsMargins()
        scrollbar_width = self.style().pixelMetric(
            QStyle.PixelMetric.PM_ScrollBarExtent
        )
        target_width = (
            sum(widths)
            + self.tblMediaDetails.frameWidth() * 2
            + scrollbar_width
            + margins.left()
            + margins.right()
            + 12
        )
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            target_width = min(
                target_width,
                int(screen.availableGeometry().width() * 0.95),
            )
        self.resize(max(self.minimumWidth(), target_width), self.height())
