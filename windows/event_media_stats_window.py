from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHeaderView,
    QMessageBox,
    QTableWidgetItem,
    QWidget,
)

from data import user_config
from libraries.base_dialog import BaseDialog
from libraries.multi_thread.progress_bar import ProgressBar
from libraries.table_view.table_csv_export import export_table_widget_csv
from libraries.table_view.table_cell_data import CellSeverity
from libraries.table_view.table_context_menu import (
    CellCapability,
    CellPayload,
    ColumnSpec,
    TableContextMenu,
)
from libraries.table_view.table_severity_delegate import SeverityTableDelegate
from libraries.utils.log_utils import Logger
from libraries.utils.wwise import soundbank_info_utils, wem_utils
from ui.EventMediaStats_ui import Ui_EventMediaStats
from windows.event_media_detail_window import EventMediaDetailWindow


WINDOW_SETTINGS_KEY = "event_media_stats"
DEFAULT_MIN_MEDIA_COUNT = 10
DEFAULT_MIN_MEDIA_SIZE_KB = 500.0

COL_EVENT = 0
COL_MEDIA_COUNT = 1
COL_TOTAL_SIZE = 2

DEFAULT_COLUMN_WIDTHS = [560, 110, 140]


class NumericTableItem(QTableWidgetItem):

    def __init__(self, text: str, sort_value):
        super().__init__(text)
        self.sort_value = sort_value

    def __lt__(self, other):
        if isinstance(other, NumericTableItem):
            return self.sort_value < other.sort_value
        return super().__lt__(other)


class EventMediaWorker(QThread):
    total_ready = Signal(int)
    parse_progress = Signal(int, int)
    size_total_ready = Signal(int)
    size_progress = Signal(int, int)
    parsed = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        xml_path: str,
        name_filter: str,
        count_enabled: bool,
        count_threshold: int,
        size_enabled: bool,
        size_threshold_bytes: int,
        parent=None,
    ):
        super().__init__(parent)
        self.__xml_path = xml_path
        self.__name_filter = name_filter
        self.__count_enabled = count_enabled
        self.__count_threshold = count_threshold
        self.__size_enabled = size_enabled
        self.__size_threshold_bytes = size_threshold_bytes
        self.__total = 0

    def run(self):
        try:
            self.__total = soundbank_info_utils.count_soundbanks(self.__xml_path)
            self.total_ready.emit(self.__total)
            if self.isInterruptionRequested():
                self.cancelled.emit()
                return

            result = soundbank_info_utils.find_event_media(
                self.__xml_path,
                self.__name_filter,
                progress_callback=self.__on_parse_progress,
                cancel_check=self.isInterruptionRequested,
            )
            if self.isInterruptionRequested():
                self.cancelled.emit()
                return

            # 只启用数量筛选时，可以先排除不达标的 Event，减少后续 wem 大小读取
            if self.__count_enabled and not self.__size_enabled:
                result.events = [
                    entry for entry in result.events
                    if entry.media_count > self.__count_threshold
                ]
                self.__recount(result)

            size_total = result.media_file_count
            self.size_total_ready.emit(size_total)
            if size_total:
                soundbank_info_utils.fill_event_media_sizes(
                    result,
                    self.__xml_path,
                    progress_callback=self.size_progress.emit,
                    cancel_check=self.isInterruptionRequested,
                )
            if self.isInterruptionRequested():
                self.cancelled.emit()
                return
            if self.__count_enabled or self.__size_enabled:
                result.events = [
                    entry for entry in result.events
                    if self.__passes_threshold(entry)
                ]
                self.__recount(result)
            self.parsed.emit(result)
        except InterruptedError:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))

    def __on_parse_progress(self, processed: int):
        self.parse_progress.emit(processed, self.__total)

    def __passes_threshold(
        self, entry: soundbank_info_utils.EventMediaEntry
    ) -> bool:
        count_hit = (
            self.__count_enabled
            and entry.media_count > self.__count_threshold
        )
        size_hit = (
            self.__size_enabled
            and entry.total_size_bytes > self.__size_threshold_bytes
        )
        return count_hit or size_hit

    @staticmethod
    def __recount(result: soundbank_info_utils.EventMediaResult):
        result.soundbank_count = len(result.events)
        result.media_file_count = sum(
            entry.media_count for entry in result.events
        )
        result.missing_size_count = sum(
            entry.missing_size_count for entry in result.events
        )


class EventMediaStatsWindow(BaseDialog, Ui_EventMediaStats):

    def __init__(self, parent: QWidget = None):
        super().__init__(parent)
        self.setupUi(self)
        self.__worker: EventMediaWorker | None = None
        self.__progress_bar: ProgressBar | None = None
        self.__closing = False
        self.__controls_enabled = True
        self.__path_text = ""
        self.__result: soundbank_info_utils.EventMediaResult | None = None
        self.__context_menu = TableContextMenu(
            self.tblEvents,
            {
                COL_EVENT: ColumnSpec(
                    CellCapability.TEXT | CellCapability.EVENT_NAME
                ),
                COL_MEDIA_COUNT: ColumnSpec(CellCapability.TEXT),
                COL_TOTAL_SIZE: ColumnSpec(CellCapability.TEXT),
            },
            self.cell_payload,
            self.add_detail_action,
        )
        self.__context_menu.install()
        self.tblEvents.setItemDelegate(SeverityTableDelegate(self.tblEvents))
        self.setup_columns()
        self.load_user_settings()
        self.setup_triggers()
        self.update_threshold_enabled()

    def setup_triggers(self):
        self.btnChooseFile.clicked.connect(self.choose_file)
        self.btnAnalyze.clicked.connect(self.start_analysis)
        self.btnExportCsv.clicked.connect(self.export_csv)
        self.iptSoundBanksInfoPath.editingFinished.connect(self.on_path_edited)
        self.iptFilter.returnPressed.connect(self.start_analysis)
        self.tblEvents.itemDoubleClicked.connect(self.open_detail_for_item)
        self.cbxMinMediaCount.toggled.connect(
            lambda _checked: self.update_threshold_enabled()
        )
        self.cbxMinMediaSize.toggled.connect(
            lambda _checked: self.update_threshold_enabled()
        )

    def setup_columns(self):
        header = self.tblEvents.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(COL_EVENT, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(
            COL_MEDIA_COUNT, QHeaderView.ResizeMode.Interactive
        )
        header.setSectionResizeMode(
            COL_TOTAL_SIZE, QHeaderView.ResizeMode.Interactive
        )

    def cell_payload(self, row: int, column: int) -> CellPayload:
        item = self.tblEvents.item(row, column)
        text = item.text() if item is not None else ""
        if column == COL_EVENT:
            return CellPayload(text=text, event_name=text)
        return CellPayload(text=text)

    def add_detail_action(self, menu, item, _payload):
        entry = self.entry_for_row(item.row())
        if entry is not None:
            menu.addAction("查看详情", lambda: self.open_detail(entry))

    def open_detail_for_item(self, item):
        entry = self.entry_for_row(item.row())
        if entry is not None:
            self.open_detail(entry)

    def entry_for_row(
        self, row: int
    ) -> soundbank_info_utils.EventMediaEntry | None:
        item = self.tblEvents.item(row, COL_EVENT)
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def open_detail(self, entry: soundbank_info_utils.EventMediaEntry):
        if self.__result is None:
            return
        EventMediaDetailWindow(
            entry,
            self.__result,
            self.iptSoundBanksInfoPath.text().strip(),
            self,
        ).show()

    def load_user_settings(self):
        settings = user_config.get_window_settings(WINDOW_SETTINGS_KEY)
        path = str(settings.get("last_file", "") or "")
        self.iptSoundBanksInfoPath.setText(path)
        self.__path_text = path.strip()
        self.iptFilter.setText(str(settings.get("filter", "") or ""))
        self.cbxMinMediaCount.setChecked(
            bool(settings.get("min_media_count_enabled", True))
        )
        self.spbMinMediaCount.setValue(
            max(1, int(settings.get(
                "min_media_count", DEFAULT_MIN_MEDIA_COUNT
            )))
        )
        self.cbxMinMediaSize.setChecked(
            bool(settings.get("min_media_size_enabled", True))
        )
        self.spbMinMediaSize.setValue(
            max(1.0, float(settings.get(
                "min_media_size_kb", DEFAULT_MIN_MEDIA_SIZE_KB
            )))
        )
        widths = settings.get("column_widths")
        if isinstance(widths, list) and len(widths) == self.tblEvents.columnCount():
            for column, width in enumerate(widths):
                if isinstance(width, (int, float)) and width > 0:
                    self.tblEvents.setColumnWidth(column, int(width))
        else:
            for column, width in enumerate(DEFAULT_COLUMN_WIDTHS):
                self.tblEvents.setColumnWidth(column, width)
        self.update_platform_label(self.__path_text)

    def save_user_settings(self):
        user_config.set_window_settings(WINDOW_SETTINGS_KEY, {
            "last_file": self.iptSoundBanksInfoPath.text().strip(),
            "filter": self.iptFilter.text(),
            "min_media_count_enabled": self.cbxMinMediaCount.isChecked(),
            "min_media_count": self.spbMinMediaCount.value(),
            "min_media_size_enabled": self.cbxMinMediaSize.isChecked(),
            "min_media_size_kb": self.spbMinMediaSize.value(),
            "column_widths": [
                self.tblEvents.columnWidth(column)
                for column in range(self.tblEvents.columnCount())
            ],
        })

    def update_platform_label(self, xml_path: str):
        platform = ""
        if xml_path and Path(xml_path).is_file():
            platform = soundbank_info_utils.read_soundbanks_info_platform(xml_path)
        self.lblPlatform.setText(f"平台：{platform or '-'}")

    def choose_file(self):
        if self.__scanning():
            return
        start_path = self.iptSoundBanksInfoPath.text().strip()
        start_dir = str(Path(start_path).parent) if start_path else ""
        file_path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "选择 SoundBanksInfo.xml",
            start_dir,
            "SoundBanksInfo.xml (SoundbanksInfo.xml SoundBanksInfo.xml);;"
            "XML 文件 (*.xml);;所有文件 (*.*)",
        )
        if not file_path:
            return
        self.iptSoundBanksInfoPath.setText(file_path)
        self.__path_text = file_path.strip()
        self.save_user_settings()
        self.update_platform_label(self.__path_text)

    def on_path_edited(self):
        if self.__scanning():
            return
        path_text = self.iptSoundBanksInfoPath.text().strip()
        if path_text == self.__path_text:
            return
        self.__path_text = path_text
        self.__result = None
        self.save_user_settings()
        self.update_platform_label(path_text)

    def start_analysis(self):
        if self.__scanning():
            return
        path_text = self.iptSoundBanksInfoPath.text().strip()
        if not path_text or not Path(path_text).is_file():
            QMessageBox.warning(
                self,
                "EventMedia 映射统计",
                f"请选择有效的 SoundBanksInfo.xml：\n{path_text or '-'}",
            )
            return

        self.__path_text = path_text
        self.save_user_settings()
        self.__closing = False
        self.tblEvents.setSortingEnabled(False)
        self.tblEvents.setRowCount(0)
        self.set_controls_enabled(False)
        self.update_platform_label(path_text)
        Logger().info(
            f"开始统计 EventMedia 映射：{path_text}；"
            f"筛选：{self.iptFilter.text().strip() or '全部'}"
        )

        self.__worker = EventMediaWorker(
            path_text,
            self.iptFilter.text().strip(),
            self.cbxMinMediaCount.isChecked(),
            self.spbMinMediaCount.value(),
            self.cbxMinMediaSize.isChecked(),
            int(self.spbMinMediaSize.value() * 1024),
            self,
        )
        self.__worker.total_ready.connect(self.on_total_ready)
        self.__worker.parse_progress.connect(self.on_parse_progress)
        self.__worker.size_total_ready.connect(self.on_size_total_ready)
        self.__worker.size_progress.connect(self.on_size_progress)
        self.__worker.parsed.connect(self.on_parsed)
        self.__worker.failed.connect(self.on_failed)
        self.__worker.cancelled.connect(self.on_cancelled)
        self.__worker.finished.connect(self.on_worker_finished)
        self.__worker.start()

    def set_controls_enabled(self, enabled: bool):
        self.__controls_enabled = enabled
        self.iptSoundBanksInfoPath.setEnabled(enabled)
        self.btnChooseFile.setEnabled(enabled)
        self.btnAnalyze.setEnabled(enabled)
        self.iptFilter.setEnabled(enabled)
        self.cbxMinMediaCount.setEnabled(enabled)
        self.cbxMinMediaSize.setEnabled(enabled)
        self.update_threshold_enabled()

    def export_csv(self):
        export_table_widget_csv(self.tblEvents, self, "EventMedia_Stats")

    def update_threshold_enabled(self):
        self.spbMinMediaCount.setEnabled(
            self.__controls_enabled and self.cbxMinMediaCount.isChecked()
        )
        self.spbMinMediaSize.setEnabled(
            self.__controls_enabled and self.cbxMinMediaSize.isChecked()
        )

    def on_total_ready(self, total: int):
        if self.__closing:
            return
        if total <= 0:
            self.close_progress_bar()
            return
        self.ensure_progress_bar(total, "解析 SoundBanksInfo.xml")
        self.__progress_bar.update_progress(0, "解析 SoundBank")

    def on_parse_progress(self, processed: int, total: int):
        if self.__closing or total <= 0:
            return
        self.ensure_progress_bar(total, "解析 SoundBanksInfo.xml")
        self.__progress_bar.update_progress(processed, "解析 SoundBank")

    def on_size_total_ready(self, total: int):
        if self.__closing:
            return
        if total <= 0:
            self.close_progress_bar()
            return
        self.ensure_progress_bar(total, "读取媒体大小")
        self.__progress_bar.update_progress(0, "读取媒体大小")

    def on_size_progress(self, processed: int, total: int):
        if self.__closing or total <= 0:
            return
        self.ensure_progress_bar(total, "读取媒体大小")
        self.__progress_bar.update_progress(processed, "读取媒体大小")

    def ensure_progress_bar(self, total: int, title: str):
        if (self.__progress_bar is None
                or self.__progress_bar.total_count != total
                or self.__progress_bar.windowTitle() != title):
            self.close_progress_bar()
            self.__progress_bar = ProgressBar(total, title, None)
            self.__progress_bar.show()
            self.__progress_bar.raise_()
            self.__progress_bar.activateWindow()

    def on_parsed(self, result: soundbank_info_utils.EventMediaResult):
        if self.__closing:
            self.close_progress_bar()
            return
        self.close_progress_bar()
        self.__result = result
        self.populate_table(result.events)
        self.tblEvents.setSortingEnabled(True)
        self.set_controls_enabled(True)
        self.lblPlatform.setText(f"平台：{result.platform or '-'}")
        Logger().info(
            f"EventMedia 映射统计完成：{len(result.events)} 个 Event，"
            f"{result.media_file_count} 个 Media"
        )

    def populate_table(self, entries: list[soundbank_info_utils.EventMediaEntry]):
        self.tblEvents.setUpdatesEnabled(False)
        try:
            self.tblEvents.setRowCount(len(entries))
            for row, entry in enumerate(entries):
                event_item = QTableWidgetItem(entry.event_name)
                event_item.setData(Qt.ItemDataRole.UserRole, entry)
                event_item.setToolTip(
                    f"{entry.bank_path}\n"
                    f"语言：{entry.language or '-'}\n"
                    f"Bank ID：{entry.event_id or '-'}"
                )
                self.tblEvents.setItem(row, COL_EVENT, event_item)
                count_item = NumericTableItem(
                    str(entry.media_count), entry.media_count
                )
                count_item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                count_severity = self.threshold_severity(
                    entry.media_count,
                    self.cbxMinMediaCount.isChecked(),
                    self.spbMinMediaCount.value(),
                )
                if count_severity is not None:
                    count_item.setData(
                        Qt.ItemDataRole.BackgroundRole, count_severity
                    )
                self.tblEvents.setItem(row, COL_MEDIA_COUNT, count_item)
                all_missing = (
                    entry.media_count > 0
                    and entry.missing_size_count == entry.media_count
                )
                size_text = (
                    "-" if all_missing
                    else wem_utils.format_file_size(entry.total_size_bytes)
                )
                size_item = NumericTableItem(
                    size_text,
                    -1 if all_missing else entry.total_size_bytes,
                )
                size_item.setTextAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                size_severity = self.threshold_severity(
                    entry.total_size_bytes,
                    self.cbxMinMediaSize.isChecked(),
                    int(self.spbMinMediaSize.value() * 1024),
                )
                if size_severity is not None:
                    size_item.setData(
                        Qt.ItemDataRole.BackgroundRole, size_severity
                    )
                self.tblEvents.setItem(row, COL_TOTAL_SIZE, size_item)
        finally:
            self.tblEvents.setUpdatesEnabled(True)

    @staticmethod
    def threshold_severity(value: int, enabled: bool, threshold: int):
        if not enabled or value <= threshold:
            return None
        if value > threshold * 2:
            return CellSeverity.Danger
        return CellSeverity.Warning

    def on_failed(self, message: str):
        if self.__closing:
            self.close_progress_bar()
            return
        self.close_progress_bar()
        self.tblEvents.setSortingEnabled(True)
        self.set_controls_enabled(True)
        Logger().error(f"EventMedia 映射统计失败：{message}")
        QMessageBox.critical(
            self, "EventMedia 映射统计", f"统计失败：\n{message}"
        )

    def on_cancelled(self):
        self.close_progress_bar()
        if self.__closing:
            return
        self.tblEvents.setSortingEnabled(True)
        self.set_controls_enabled(True)

    def on_worker_finished(self):
        if self.sender() is self.__worker:
            self.__worker = None

    def __scanning(self) -> bool:
        return self.__worker is not None and self.__worker.isRunning()

    def close_progress_bar(self):
        if self.__progress_bar is None:
            return
        self.__progress_bar.processor = None
        self.__progress_bar.close()
        self.__progress_bar = None

    def stop_worker(self):
        worker = self.__worker
        if worker is not None:
            worker.requestInterruption()
            if worker.isRunning():
                worker.wait()
        self.close_progress_bar()
        self.__worker = None

    def closeEvent(self, event):
        self.save_user_settings()
        self.__closing = True
        self.stop_worker()
        super().closeEvent(event)

    def reject(self):
        self.save_user_settings()
        self.__closing = True
        self.stop_worker()
        super().reject()
