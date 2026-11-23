from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QStyle, QTableWidgetItem, QWidget

from libraries.base_dialog import BaseDialog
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
class EventMediaDetailWindow(BaseDialog, Ui_EventMediaDetail):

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
        wav_total = 0
        wem_total = 0
        missing_wav = 0
        missing_wem = 0
        self.tblMediaDetails.setUpdatesEnabled(False)
        try:
            self.tblMediaDetails.setRowCount(len(self.__entry.media_files))
            for row, media_file in enumerate(self.__entry.media_files):
                wav_path = self.resolve_original_path(media_file.original_path)
                wav_size = self.file_size(wav_path)
                wem_size = media_file.size_bytes
                if wem_size is None:
                    wem_size = self.file_size(self.resolve_wem_path(media_file))
                if wav_size is None:
                    missing_wav += 1
                else:
                    wav_total += wav_size
                if wem_size is None:
                    missing_wem += 1
                else:
                    wem_total += wem_size
                self.set_cell(
                    row,
                    COL_SHORT_NAME,
                    media_file.original_path or "-",
                    str(wav_path) if wav_path is not None else media_file.original_path,
                )
                self.set_cell(
                    row,
                    COL_PATH,
                    media_file.packed_path or "-",
                    media_file.packed_path,
                )
                self.set_cell(
                    row,
                    COL_WAV_SIZE,
                    self.size_text(wav_size),
                )
                self.set_cell(
                    row,
                    COL_WEM_SIZE,
                    self.size_text(wem_size),
                )
        finally:
            self.tblMediaDetails.setUpdatesEnabled(True)

        summary = (
            f"Media {len(self.__entry.media_files)} 个；"
            f"WAV 合计 {wem_utils.format_file_size(wav_total)}；"
            f"WEM 合计 {wem_utils.format_file_size(wem_total)}"
        )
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

    @staticmethod
    def file_size(path: Path | None) -> int | None:
        if path is None:
            return None
        try:
            return path.stat().st_size
        except OSError:
            return None

    def resolve_original_path(self, original_path: str) -> Path | None:
        if not original_path:
            return None
        path = Path(original_path)
        if path.is_absolute() and path.is_file():
            return path
        relative_path = self.relative_original_path(original_path)
        originals_roots = []
        if waapi_utils.is_connected():
            try:
                originals_roots.append(Path(project_utils.get_originals_folder()))
            except Exception:
                pass
        if self.__result.project_root:
            originals_roots.append(Path(self.__result.project_root) / "Originals")
        candidates = []
        for originals_root in originals_roots:
            candidates.extend([
                originals_root / "SFX" / relative_path,
                originals_root / relative_path,
            ])
        project_root = Path(self.__result.project_root) if self.__result.project_root else None
        if project_root is not None:
            candidates.append(project_root / relative_path)
        if self.__xml_path:
            xml_dir = Path(self.__xml_path).parent
            candidates.extend([
                xml_dir / relative_path,
                xml_dir / "Originals" / "SFX" / relative_path,
            ])
        for candidate in dict.fromkeys(candidates):
            if candidate.is_file():
                return candidate
        return None

    @staticmethod
    def relative_original_path(original_path: str) -> Path:
        text = original_path.replace("\\", "/").lstrip("/")
        lowered = text.casefold()
        for prefix in ("originals/sfx/", "originals/", "sfx/"):
            if lowered.startswith(prefix):
                text = text[len(prefix):]
                break
        return Path(text)

    def resolve_wem_path(
        self, media_file: soundbank_info_utils.EventMediaFile
    ) -> Path | None:
        if not media_file.packed_path:
            return None
        path = Path(media_file.packed_path)
        if path.is_absolute():
            return path if path.is_file() else None
        roots = []
        if self.__result.soundbanks_root:
            roots.append(Path(self.__result.soundbanks_root))
        if self.__xml_path:
            roots.append(Path(self.__xml_path).parent)
        if self.__result.external_sources_output_root:
            roots.append(Path(self.__result.external_sources_output_root))
        if self.__result.project_root and self.__result.platform:
            roots.append(
                Path(self.__result.project_root)
                / "GeneratedSoundBanks"
                / self.__result.platform
            )
        for root in dict.fromkeys(roots):
            candidate = root / path
            if candidate.is_file():
                return candidate
        return None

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
