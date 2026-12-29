import webbrowser

from libraries.base_dialog import BaseDialog
from libraries.utils.log_utils import Logger
from PySide6.QtWidgets import QDialog, QWidget

from data import user_config
from ui.AdvancedFind_ui import Ui_AdvancedFind

# Wwise 官方 WAQL 说明文档（「?」帮助按钮打开）
WAQL_DOC_URL = 'https://www.audiokinetic.com/zh/library/edge/?source=SDK&id=waql_getting_started.html'


# 高级查找窗口：按属性查找、按类型查找子对象、保留原始层级开关
class AdvancedFindDialog(BaseDialog, Ui_AdvancedFind):

    def __init__(self, main_window, parent: QWidget = None):
        super().__init__(parent)
        self.setupUi(self)
        self.__main = main_window
        # 先回填再连信号，避免回填过程触发一次保存
        self.__sync_from_main()
        self.setup_triggers()

    # 绑定控件信号槽
    def setup_triggers(self):
        self.cbxKeepSelf.toggled.connect(self._on_keep_self_toggled)
        self.cbbFindChildType.selectionChanged.connect(self._on_find_child_type_changed)
        self.btnFindChildType.clicked.connect(self._on_find_child_type)
        self.cbbFindProperty.currentTextChanged.connect(self._on_find_property_changed)
        self.btnFindProperty.clicked.connect(self._on_find_property)
        self.btnWaplQuery.clicked.connect(self._on_waql_query)
        self.btnWaplHelp.clicked.connect(self._open_waql_doc)
        # 关窗（无论确定还是取消）时把 WAQL 文本写回 user_config
        self.finished.connect(lambda _result: user_config.save_advanced_find_settings(
            {"waql_query": self.pteWaplQuery.toPlainText().strip()}))

    # 打开时从 user_config 恢复上次保存的选项
    def __sync_from_main(self):
        settings = user_config.get_advanced_find_settings()
        # 类型选项复用主窗口筛选里的类型列表（可复选，一个都没勾时按全部类型查找）
        self.cbbFindChildType.set_options(
            self.__main.get_filter_type_options(), settings["find_child_types"], all_text='全部类型')
        # 「找属性」下拉框恢复上次选择
        index = self.cbbFindProperty.findText(settings["find_property"])
        if index >= 0:
            self.cbbFindProperty.setCurrentIndex(index)
        # WAQL 输入框恢复上次内容
        self.pteWaplQuery.setPlainText(str(settings.get("waql_query") or ""))
        # 「保留原始层级」由主窗口的那份隐藏控件持有状态（各类查找共用），这里只做同步
        self.cbxKeepSelf.blockSignals(True)
        self.cbxKeepSelf.setChecked(self.__main.cbxKeepSelf.isChecked())
        self.cbxKeepSelf.blockSignals(False)

    # 保留原始层级变化时同步主窗口（由主窗口负责写入 user_config）
    def _on_keep_self_toggled(self, checked: bool):
        self.__main.cbxKeepSelf.setChecked(checked)

    # 类型勾选变化时保存
    def _on_find_child_type_changed(self):
        user_config.save_advanced_find_settings({"find_child_types": self.cbbFindChildType.checked_options()})

    # 按所选类型查找表格对象的子对象
    def _on_find_child_type(self):
        type_names = self.cbbFindChildType.checked_options()
        user_config.save_advanced_find_settings({"find_child_types": type_names})
        self.__main.find_children_by_type(type_names)
        # 查找动作已经作用到主窗口，直接关闭本窗口
        self.accept()

    # 「找属性」下拉框选择变化时保存
    def _on_find_property_changed(self, text: str):
        user_config.save_advanced_find_settings({"find_property": text})

    # 按所选属性查找表格对象引用到的对象
    def _on_find_property(self):
        property_name = self.cbbFindProperty.currentText()
        user_config.save_advanced_find_settings({"find_property": property_name})
        self.__main.find_by_property(property_name)
        # 查找动作已经作用到主窗口，直接关闭本窗口
        self.accept()

    # 打开 Wwise 官方 WAQL 说明页面
    def _open_waql_doc(self):
        webbrowser.open(WAQL_DOC_URL)

    # 执行 WAQL 查找（整个工程范围）：命中对象替换主窗口表格后关闭本窗口
    def _on_waql_query(self):
        waql = self.pteWaplQuery.toPlainText().strip()
        if waql.startswith('$'):
            waql = waql[1:].strip()
        if not waql:
            Logger().warning('请输入 WAQL 查询语句')
            return
        user_config.save_advanced_find_settings({"waql_query": waql})
        result = self.__main.find_by_waql(waql)
        if isinstance(result, dict) and result.get('ok'):
            self.accept()
