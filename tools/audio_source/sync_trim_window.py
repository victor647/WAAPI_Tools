from windows.base_analysis_dialog import BaseAnalysisDialog
from PySide6.QtWidgets import QTableWidgetItem

from libraries.table_view.table_context_menu import install_row_object_context
from libraries.table_view.table_path_item import create_path_item
from libraries.utils.qt_utils import resize_table_and_window
from libraries.utils.log_utils import Logger
from libraries.utils.wwise import audio_source_utils
from objects.wwise_object import WwiseObjectType
from tools.audio_source import sync_trim_tool
from ui.SyncTrim_ui import Ui_SyncTrim

# 表格列
COL_SOURCE_PATH = 0
COL_USAGE = 1
COL_OBJECT_PATH = 2
COL_TRIM_START = 3


# 查看并同步一批 AudioSource 的裁剪信息（TrimBegin/TrimEnd/Fade/Loop）
# GUI 层只负责界面；收集/记录裁剪信息、同步等数据逻辑都在 sync_trim_tool
class SyncTrimWindow(BaseAnalysisDialog, Ui_SyncTrim):

    def __init__(self):
        super().__init__()
        self.setupUi(self)
        self.__rows: list = []
        self.__sources: list = []
        self.tblTrimInfo.setColumnCount(9)
        self.tblTrimInfo.setHorizontalHeaderLabels(
            ['源文件路径', '使用次数', 'AudioSource路径', 'TrimBegin', 'TrimEnd', 'FadeIn', 'FadeOut',
             'LoopBegin', 'LoopEnd']
        )
        self.setup_triggers()
        self.refresh_sources()

    def setup_triggers(self):
        install_row_object_context(
            self.tblTrimInfo,
            self.objects_at_row,
            path_columns=(COL_SOURCE_PATH, COL_OBJECT_PATH),
            audio_path_resolver=self.audio_path_at_row,
            audio_columns=(COL_SOURCE_PATH,),
            extra_actions=self.add_extra_actions,
            default_action="select",
        )

    def objects_at_row(self, row: int) -> list:
        return [self.__sources[row]] if 0 <= row < len(self.__sources) else []

    def audio_path_at_row(self, row: int) -> str:
        sources = self.objects_at_row(row)
        return audio_source_utils.get_source_absolute_path(sources[0]) if sources else ""

    def add_extra_actions(self, menu, item, payload):
        menu.addAction('使用此版本', lambda: self.sync_from_row(item.row()))
        menu.addAction('重新查找引用对象', self.refresh_sources)

    # 打开 / 刷新：回读输入对象对应的 AudioSource 裁剪信息并重绘表格
    def refresh_sources(self):
        input_sources = self.collect_analysis_targets(WwiseObjectType.AudioSource, expand=True)
        if not input_sources:
            Logger().warning('同步裁剪：主窗口未勾选任何对象')
            self.__rows = []
            self.__sources = []
            self.tblTrimInfo.setRowCount(0)
            return
        result = sync_trim_tool.collect_sync_trim_rows([s.id for s in input_sources])
        for error in result.get('errors', []):
            Logger().warning(error)
        self.__rows = result.get('rows', [])
        self.__sources = result.get('sources', [])
        Logger().info(
            f"共 {len(self.__sources)} 个 AudioSource 使用 {result.get('input_file_count', 0)} 个源文件"
        )
        self.render_rows()

    def render_rows(self):
        self.tblTrimInfo.setRowCount(len(self.__rows))
        for index, row in enumerate(self.__rows):
            self.tblTrimInfo.setItem(index, COL_SOURCE_PATH, create_path_item(
                row.get('original_relative_path', '')))
            self.tblTrimInfo.setItem(index, COL_USAGE, QTableWidgetItem(str(row.get('usage', ''))))
            self.tblTrimInfo.setItem(index, COL_OBJECT_PATH, create_path_item(row.get('source_path', '')))
            for offset, key in enumerate(
                    ('trim_begin', 'trim_end', 'fade_in', 'fade_out', 'loop_begin', 'loop_end')):
                self.tblTrimInfo.setItem(index, COL_TRIM_START + offset,
                                         QTableWidgetItem(sync_trim_tool.format_trim_value(row.get(key))))
        resize_table_and_window(self.tblTrimInfo, self)

    # 以指定行为基准，把所有使用同一 originalRelativeFilePath 的 AudioSource 裁剪信息改为该行数值
    def sync_from_row(self, row: int):
        if not 0 <= row < len(self.__rows):
            return
        source = self.__sources[row]
        result = sync_trim_tool.sync_trim_apply(self.__rows[row]['source_id'], apply=True)
        if result.get('error'):
            Logger().warning(result['error'])
            return
        self.on_sync_finished(source.name, result.get('relative_path', ''), result.get('target_count', 0))

    # 同步完成后提示并刷新表格（源文件与引用关系没变，只重读裁剪信息）
    def on_sync_finished(self, source_name: str, relative_path: str, count: int):
        Logger().info(f'已将 {count} 个使用 [{relative_path}] 的 AudioSource 同步为 [{source_name}] 的裁剪设置')
        self.refresh_sources()
