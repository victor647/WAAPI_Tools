from libraries.base_dialog import BaseDialog
from PySide6.QtCore import Qt
from libraries.utils.log_utils import Logger
from ui.RenameByTable_ui import Ui_RenameByTable
from PySide6.QtWidgets import QDialog, QTableWidgetItem
from libraries.table_view.table_cell_data import CellSeverity
from libraries.table_view.table_severity_delegate import SeverityTableDelegate
from libraries.multi_thread import batch_processor
from libraries.utils.wwise import waapi_utils
from tools.naming import table_rename_tool
from objects.wwise_object import WwiseObjectType
from libraries.utils import io_utils
from data import user_config
from libraries.utils.qt_utils import resize_table_and_window


# 通过读表批量重命名工具
class TableRenamer(BaseDialog, Ui_RenameByTable):

    def __init__(self, main_window):
        super().__init__()
        self.setupUi(self)
        # 先回填持久化选项再连信号，避免回填过程触发一次保存
        self.load_user_settings()
        self.setup_triggers()
        self.tblConfigItems.setItemDelegate(SeverityTableDelegate(self.tblConfigItems))
        self.__csvData = []
        self.__objects = []
        self.__renamedCount = 0
        self.__removedCount = 0

    def setup_triggers(self):
        self.btnChooseConfig.clicked.connect(self.read_from_table)
        self.btnDoRename.clicked.connect(self.start_renaming)
        self.tblConfigItems.itemDoubleClicked.connect(self.show_object_in_wwise)
        self.cbbObjectType.currentIndexChanged.connect(self._on_option_changed)
        self.cbxExactMatch.toggled.connect(self._on_option_changed)
        self.cbxHasHeaderRow.toggled.connect(self._on_option_changed)

    # 读取本窗口持久化的选项（user_config.json 的 window_settings.table_rename）
    def load_user_settings(self):
        saved = user_config.get_window_settings('table_rename')
        obj_type = saved.get('object_type')
        if obj_type is not None:
            index = self.cbbObjectType.findText(str(obj_type))
            if index >= 0:
                self.cbbObjectType.setCurrentIndex(index)
        self.cbxExactMatch.setChecked(bool(saved.get('exact_match', self.cbxExactMatch.isChecked())))
        self.cbxHasHeaderRow.setChecked(bool(saved.get('has_header_row', self.cbxHasHeaderRow.isChecked())))

    # 把本窗口选项写回 user_config.json
    def save_user_settings(self):
        user_config.set_window_settings('table_rename', {
            'object_type': self.cbbObjectType.currentText(),
            'exact_match': self.cbxExactMatch.isChecked(),
            'has_header_row': self.cbxHasHeaderRow.isChecked(),
        })

    # 选项一变就落盘：窗口没有确定/取消按钮，Esc 关闭不会触发 closeEvent
    def _on_option_changed(self, _value=None):
        self.save_user_settings()

    # 读取CSV文件，必须为3列
    def read_from_table(self):
        self.tblConfigItems.setRowCount(0)
        self.__csvData = io_utils.import_from_csv()
        self.__objects = []
        # 带有表头则不读第一行
        if self.cbxHasHeaderRow.isChecked():
            self.__csvData = self.__csvData[1:]

        batch_processor.create_async(
            self.__csvData,
            lambda index, row: self.parse_csv_line(row),
            '读取表格',
            on_finished=self.on_read_finished,
        )

    # 读表完成后自动设置宽度
    def on_read_finished(self):
        resize_table_and_window(self.tblConfigItems, self)

    # 逐行读表（分析与状态判定走 project_tools.analyze_rename_row，与 MCP 工具共用）
    def parse_csv_line(self, data):
        obj_type = WwiseObjectType(self.cbbObjectType.currentText())
        exact_match = self.cbxExactMatch.isChecked()
        if len(data) < 2:
            return
        old_name = data[0]
        new_name = data[1]
        if old_name is None or old_name == '':
            return
        if new_name is None or new_name == '':
            return
        current_row = self.tblConfigItems.rowCount()
        self.tblConfigItems.insertRow(current_row)
        self.tblConfigItems.setItem(current_row, 0, QTableWidgetItem(old_name))
        self.tblConfigItems.setItem(current_row, 1, QTableWidgetItem(new_name))
        analysis = table_rename_tool.analyze_rename_row(old_name, new_name, obj_type, exact_match)
        old_obj, new_obj = analysis['old_obj'], analysis['new_obj']
        status_item = QTableWidgetItem(analysis['status_text'])
        if analysis['status'] == 'both':
            status_item.setData(Qt.ItemDataRole.BackgroundRole, CellSeverity.Warning)
        elif analysis['status'] == 'old_only':
            status_item.setData(Qt.ItemDataRole.BackgroundRole, CellSeverity.Success)
        elif analysis['status'] == 'neither':
            status_item.setData(Qt.ItemDataRole.BackgroundRole, CellSeverity.Danger)
        self.tblConfigItems.setItem(current_row, 2, status_item)
        self.__objects.append([old_obj, new_obj, old_name, new_name])

    def start_renaming(self):
        # 重命名/删除的实际逻辑在 project_tools.rename_by_table（无 Qt，MCP 工具共用）
        result = table_rename_tool.rename_by_table(
            rows=[[entry[2], entry[3]] for entry in self.__objects],
            object_type=self.cbbObjectType.currentText(),
            exact_match=self.cbxExactMatch.isChecked(),
            apply=True,
        )
        self.__renamedCount = result.get('renamed_count', 0)
        self.__removedCount = result.get('deleted_count', 0)
        for error in result.get('errors', []):
            Logger().warning(error)
        self.on_rename_finished()

    # 重命名结束回调
    def on_rename_finished(self):
        Logger().info(f'重命名完毕，共进行{self.__renamedCount}次重命名，删除{self.__removedCount}次旧资源。')

    # 在Wwise中选中列表中双击的对象
    def show_object_in_wwise(self, item: QTableWidgetItem):
        new_obj = waapi_utils.find_object_by_name_and_type(item.text(), WwiseObjectType(self.cbbObjectType.currentText()), self.cbxExactMatch.isChecked())
        waapi_utils.select_objects_in_wwise([new_obj])



