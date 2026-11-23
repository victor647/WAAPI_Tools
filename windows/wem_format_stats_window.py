import os
from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHeaderView,
    QMessageBox,
    QTableWidgetItem,
    QWidget,
)

from libraries.base_dialog import BaseDialog
from libraries.multi_thread.progress_bar import ProgressBar
from libraries.table_view.table_csv_export import export_table_widget_csv
from libraries.table_view.table_context_menu import (
    CellCapability,
    ColumnSpec,
    TableContextMenu,
)
from data import user_config
from libraries.utils.log_utils import Logger
from libraries.utils.wwise import wem_utils
from ui.WemFormatStats_ui import Ui_WemFormatStats


WINDOW_SETTINGS_KEY = "wem_format_stats"
SCAN_BATCH_SIZE = 100
COLUMN_CONTENT_PADDING = 12

COL_FILENAME = 0
COL_SIZE = 1
COL_CODEC = 2
COL_CHANNELS = 3
COL_SAMPLE_RATE = 4
COL_BITRATE = 5
COL_DURATION = 6
COL_MODIFIED_TIME = 7

DEFAULT_COLUMN_WIDTHS = [
    300, 100, 110, 70, 110, 110, 100, 150,
]


class NumericTableItem(QTableWidgetItem):

    def __init__(self, text: str, sort_value):
        super().__init__(text)
        self.sort_value = sort_value

    def __lt__(self, other):
        if isinstance(other, NumericTableItem):
            return self.sort_value < other.sort_value
        return super().__lt__(other)


class WemScanWorker(QThread):
    total_ready = Signal(int)
    progress = Signal(int, int, str)
    batch_ready = Signal(object)
    scan_finished = Signal(int, bool)
    failed = Signal(str)

    def __init__(self, folder: Path, parent=None):
        super().__init__(parent)
        self.__folder = folder

    def run(self):
        files: list[Path] = []
        cancelled = False
        try:
            for root, _dirs, names in os.walk(self.__folder, followlinks=False):
                if self.isInterruptionRequested():
                    cancelled = True
                    break
                for name in names:
                    if self.isInterruptionRequested():
                        cancelled = True
                        break
                    if name.casefold().endswith(".wem"):
                        path = Path(root) / name
                        if path.is_file():
                            files.append(path)
                if cancelled:
                    break
        except OSError as exc:
            self.failed.emit(str(exc))
            return
        if cancelled:
            self.scan_finished.emit(0, True)
            return

        files.sort(key=lambda path: str(path).casefold())
        total = len(files)
        self.total_ready.emit(total)
        batch: list[wem_utils.WemInfo] = []
        processed = 0
        try:
            for index, path in enumerate(files, 1):
                if self.isInterruptionRequested():
                    cancelled = True
                    break
                batch.append(wem_utils.read_wem_info(path))
                processed = index
                if len(batch) >= SCAN_BATCH_SIZE:
                    self.batch_ready.emit(batch)
                    batch = []
                self.progress.emit(index, total, path.name)
            if batch:
                self.batch_ready.emit(batch)
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.scan_finished.emit(processed, cancelled)


class WemFormatStatsWindow(BaseDialog, Ui_WemFormatStats):

    def __init__(self, parent: QWidget = None):
        super().__init__(parent)
        self.setupUi(self)
        self.__worker: WemScanWorker | None = None
        self.__progress_bar: ProgressBar | None = None
        self.__scanning = False
        self.__closing = False
        self.__scanned_count = 0
        self.__total_size = 0
        self.__codec_counts: dict[str, int] = {}
        self.__folder_text = ""
        self.__scan_summary = ""
        self.__context_menu = TableContextMenu(
            self.tblWems,
            {
                column: ColumnSpec(CellCapability.TEXT)
                for column in range(self.tblWems.columnCount())
            },
            self.cell_payload,
        )
        self.__context_menu.install()
        self.setup_triggers()
        self.setup_columns()
        self.load_user_settings()
        self.update_selection_summary()

    def setup_triggers(self):
        self.btnChooseFolder.clicked.connect(self.choose_folder)
        self.btnScan.clicked.connect(self.start_scan)
        self.btnExportCsv.clicked.connect(self.export_csv)
        self.iptFolder.editingFinished.connect(self.on_folder_edited)
        self.tblWems.itemSelectionChanged.connect(self.update_selection_summary)

    def setup_columns(self):
        header = self.tblWems.horizontalHeader()
        header.setStretchLastSection(False)
        for column in range(self.tblWems.columnCount()):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)

    def cell_payload(self, row: int, column: int) -> str:
        item = self.tblWems.item(row, column)
        return item.text() if item is not None else ""

    def load_user_settings(self):
        settings = user_config.get_window_settings(WINDOW_SETTINGS_KEY)
        self.iptFolder.setText(str(settings.get("folder", "") or ""))
        self.__folder_text = self.iptFolder.text().strip()
        widths = settings.get("column_widths")
        if isinstance(widths, list) and len(widths) == self.tblWems.columnCount():
            for column, width in enumerate(widths):
                if isinstance(width, (int, float)) and width > 0:
                    self.tblWems.setColumnWidth(column, int(width))
        else:
            for column, width in enumerate(DEFAULT_COLUMN_WIDTHS):
                self.tblWems.setColumnWidth(column, width)

    def save_user_settings(self):
        user_config.set_window_settings(WINDOW_SETTINGS_KEY, {
            "folder": self.iptFolder.text().strip(),
            "column_widths": [
                self.tblWems.columnWidth(column)
                for column in range(self.tblWems.columnCount())
            ],
        })

    def choose_folder(self):
        if self.__scanning:
            return
        start_dir = self.iptFolder.text().strip() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "选择 WEM 文件夹", start_dir)
        if not folder:
            return
        self.iptFolder.setText(folder)
        self.__folder_text = folder
        self.save_user_settings()

    def on_folder_edited(self):
        if self.__scanning:
            return
        folder = self.iptFolder.text().strip()
        if folder == self.__folder_text:
            return
        self.__folder_text = folder
        self.save_user_settings()

    def set_controls_enabled(self, enabled: bool):
        self.iptFolder.setEnabled(enabled)
        self.btnChooseFolder.setEnabled(enabled)
        self.btnScan.setEnabled(enabled)

    def export_csv(self):
        export_table_widget_csv(self.tblWems, self, "WEM_Format_Stats")

    def start_scan(self):
        if self.__scanning:
            return
        folder_text = self.iptFolder.text().strip()
        folder = Path(folder_text)
        if not folder_text or not folder.is_dir():
            QMessageBox.warning(
                self, "WEM 格式统计",
                f"请选择有效的 WEM 文件夹：\n{folder_text or '-'}",
            )
            return
        self.__folder_text = folder_text
        self.save_user_settings()
        self.__closing = False
        self.__scanning = True
        self.__scanned_count = 0
        self.__total_size = 0
        self.__codec_counts = {}
        self.__scan_summary = ""
        self.tblWems.setSortingEnabled(False)
        self.tblWems.setRowCount(0)
        self.update_selection_summary()
        self.set_controls_enabled(False)
        Logger().info(f"开始统计 WEM 格式：{folder}")

        self.__worker = WemScanWorker(folder, self)
        self.__worker.total_ready.connect(self.on_total_ready)
        self.__worker.progress.connect(self.on_progress)
        self.__worker.batch_ready.connect(self.on_batch_ready)
        self.__worker.scan_finished.connect(self.on_scan_finished)
        self.__worker.failed.connect(self.on_scan_failed)
        self.__worker.finished.connect(self.on_worker_finished)
        self.__worker.start()

    def on_total_ready(self, total: int):
        if self.__closing:
            return
        if total <= 0:
            self.close_progress_bar()
            return
        self.close_progress_bar()
        self.__progress_bar = ProgressBar(total, "统计 WEM 格式", None)
        self.__progress_bar.show()
        self.__progress_bar.raise_()
        self.__progress_bar.activateWindow()

    def on_progress(self, processed: int, total: int, name: str):
        if self.__closing or self.__progress_bar is None:
            return
        self.__progress_bar.update_progress(processed, f"正在读取 {name}")

    def on_batch_ready(self, batch):
        if self.__closing:
            return
        self.tblWems.setUpdatesEnabled(False)
        try:
            for info in batch:
                self.append_wem_row(info)
        finally:
            self.tblWems.setUpdatesEnabled(True)

    def append_wem_row(self, info: wem_utils.WemInfo):
        row = self.tblWems.rowCount()
        self.tblWems.insertRow(row)
        self.__scanned_count += 1
        self.__total_size += info.size_bytes or 0
        codec_key = (
            info.codec
            if info.format_tag is not None and info.codec and info.codec != "-"
            else "未识别"
        )
        self.__codec_counts[codec_key] = (
            self.__codec_counts.get(codec_key, 0) + 1
        )
        full_path = str(info.path)
        self.set_text_item(row, COL_FILENAME, info.path.name, full_path)
        self.set_numeric_item(
            row, COL_SIZE,
            wem_utils.format_file_size(info.size_bytes),
            info.size_bytes if info.size_bytes is not None else -1,
            full_path,
        )
        self.set_text_item(row, COL_CODEC, info.codec or "-")
        self.set_numeric_item(
            row, COL_CHANNELS, self.number_text(info.channels),
            info.channels if info.channels is not None else -1,
        )
        self.set_numeric_item(
            row, COL_SAMPLE_RATE,
            f"{info.sample_rate} Hz" if info.sample_rate else "-",
            info.sample_rate if info.sample_rate is not None else -1,
        )
        bitrate = info.bitrate_kbps
        self.set_numeric_item(
            row, COL_BITRATE,
            f"{bitrate:.1f} kbps" if bitrate is not None else "-",
            bitrate if bitrate is not None else -1,
        )
        self.set_numeric_item(
            row, COL_DURATION,
            wem_utils.format_duration(info.duration_seconds),
            info.duration_seconds if info.duration_seconds is not None else -1,
        )
        self.set_numeric_item(
            row, COL_MODIFIED_TIME,
            wem_utils.format_modified_time(info.modified_time),
            info.modified_time.timestamp() if info.modified_time is not None else -1,
        )

    def update_selection_summary(self):
        selected_rows = {
            index.row()
            for index in self.tblWems.selectionModel().selectedRows()
        }
        if not selected_rows:
            self.statusbar.showMessage(self.__scan_summary or "未选择文件")
            return

        total_size = 0
        total_duration = 0.0
        duration_count = 0
        for row in selected_rows:
            size_item = self.tblWems.item(row, COL_SIZE)
            size_value = getattr(size_item, "sort_value", 0)
            if isinstance(size_value, (int, float)) and size_value >= 0:
                total_size += size_value

            duration_item = self.tblWems.item(row, COL_DURATION)
            duration_value = getattr(duration_item, "sort_value", -1)
            if isinstance(duration_value, (int, float)) and duration_value >= 0:
                total_duration += duration_value
                duration_count += 1

        duration_text = (
            wem_utils.format_duration(total_duration) if duration_count else "-"
        )
        selection_text = (
            f"已选择 {len(selected_rows)} 个文件 | "
            f"总大小 {wem_utils.format_file_size(total_size)} | "
            f"总时长 {duration_text}"
        )
        if self.__scan_summary:
            selection_text += f" | {self.__scan_summary}"
        self.statusbar.showMessage(selection_text)

    @staticmethod
    def number_text(value) -> str:
        return str(value) if value is not None else "-"

    def set_text_item(self, row: int, column: int, text: str, tooltip: str = ""):
        item = QTableWidgetItem(text)
        item.setToolTip(tooltip)
        self.tblWems.setItem(row, column, item)

    def set_numeric_item(
        self, row: int, column: int, text: str,
        sort_value, tooltip: str = "",
    ):
        item = NumericTableItem(text, sort_value)
        item.setToolTip(tooltip)
        item.setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.tblWems.setItem(row, column, item)

    def on_scan_finished(self, count: int, cancelled: bool):
        if self.__closing:
            self.close_progress_bar()
            return
        self.close_progress_bar()
        self.__scanning = False
        self.set_controls_enabled(True)
        self.tblWems.setSortingEnabled(True)
        self.__scan_summary = self.build_summary(cancelled)
        self.update_selection_summary()
        self.fit_window_to_table()
        if not cancelled:
            self.save_user_settings()
        if cancelled:
            Logger().warning(f"WEM 格式统计已取消，已扫描 {count} 个")
        else:
            Logger().info(
                f"WEM 格式统计完成：{self.__scanned_count} 个，"
                f"合计 {wem_utils.format_file_size(self.__total_size)}"
            )

    def on_scan_failed(self, message: str):
        if self.__closing:
            self.close_progress_bar()
            return
        self.close_progress_bar()
        self.__scanning = False
        self.set_controls_enabled(True)
        self.tblWems.setSortingEnabled(True)
        self.__scan_summary = f"统计失败：{message}"
        self.update_selection_summary()
        Logger().error(f"WEM 格式统计失败：{message}")
        QMessageBox.critical(self, "WEM 格式统计", f"统计失败：\n{message}")

    def fit_window_to_table(self):
        if self.tblWems.rowCount() == 0:
            return
        self.tblWems.resizeColumnsToContents()
        for column in range(self.tblWems.columnCount()):
            self.tblWems.setColumnWidth(
                column,
                self.tblWems.columnWidth(column) + COLUMN_CONTENT_PADDING,
            )

        columns_width = sum(
            self.tblWems.columnWidth(column)
            for column in range(self.tblWems.columnCount())
        )
        scroll_bar_width = (
            self.tblWems.verticalScrollBar().sizeHint().width()
            if self.tblWems.verticalScrollBar().isVisible() else 0
        )
        table_width = (
            columns_width
            + self.tblWems.frameWidth() * 2
            + scroll_bar_width
        )
        margins = self.layout().contentsMargins()
        target_width = table_width + margins.left() + margins.right()

        screen = self.screen()
        if screen is not None:
            available_width = screen.availableGeometry().width() - 80
            target_width = min(target_width, available_width)
        target_width = max(target_width, self.minimumSizeHint().width())
        self.resize(target_width, self.height())

    def on_worker_finished(self):
        if self.sender() is self.__worker:
            self.__worker = None

    def build_summary(self, cancelled: bool) -> str:
        if self.__scanned_count == 0:
            return "已取消，未扫描到 .wem 文件" if cancelled else "未找到 .wem 文件"
        codec_text = "，".join(
            f"{codec} {count}"
            for codec, count in sorted(
                self.__codec_counts.items(),
                key=lambda item: (-item[1], item[0].casefold()),
            )
        )
        summary = (
            f"共 {self.__scanned_count} 个 WEM，"
            f"合计 {wem_utils.format_file_size(self.__total_size)}；"
            f"格式分布：{codec_text}"
        )
        if cancelled:
            summary = "已取消；" + summary
        return summary

    def close_progress_bar(self):
        if self.__progress_bar is None:
            return
        self.__progress_bar.processor = None
        self.__progress_bar.close()
        self.__progress_bar = None

    def stop_scan(self):
        worker = self.__worker
        if worker is not None:
            worker.requestInterruption()
            if worker.isRunning():
                worker.wait()
        self.close_progress_bar()
        self.__worker = None
        self.__scanning = False

    def closeEvent(self, event):
        self.save_user_settings()
        self.__closing = True
        self.stop_scan()
        super().closeEvent(event)

    def reject(self):
        self.save_user_settings()
        self.__closing = True
        self.stop_scan()
        super().reject()
