from libraries.base_dialog import BaseDialog
from data import user_config
from libraries.utils.log_utils import Logger
from tools.project import work_unit_import_tool
from ui.WorkUnitImporter_ui import Ui_WorkUnitImporter


# 导入WorkUnit到另一个Wwise工程：GUI 层只负责选项/文件选择；导入逻辑在 work_unit_import_tool
class WorkUnitImporter(BaseDialog, Ui_WorkUnitImporter):

    def __init__(self):
        super().__init__()
        self.setupUi(self)
        # 先回填持久化选项再连信号，避免回填过程触发一次保存
        self.load_user_settings()
        self.setup_triggers()

    def setup_triggers(self):
        self.btnStartImport.clicked.connect(self.start_import)
        for checkbox in (self.cbxImportEffects, self.cbxImportSourceFile, self.cbxImportConversion,
                         self.cbxImportAttenuation, self.cbxImportBus, self.cbxImportRTPC):
            checkbox.toggled.connect(self._on_option_changed)
        self.cbbMissingAction.currentIndexChanged.connect(self._on_option_changed)

    # 读取本窗口持久化的导入选项（user_config.json 的 window_settings.work_unit_import）
    def load_user_settings(self):
        saved = user_config.get_window_settings('work_unit_import')
        self.cbxImportEffects.setChecked(bool(saved.get('import_effects', self.cbxImportEffects.isChecked())))
        self.cbxImportSourceFile.setChecked(bool(saved.get('import_source_file', self.cbxImportSourceFile.isChecked())))
        self.cbxImportConversion.setChecked(bool(saved.get('import_conversion', self.cbxImportConversion.isChecked())))
        self.cbxImportAttenuation.setChecked(bool(saved.get('import_attenuation', self.cbxImportAttenuation.isChecked())))
        self.cbxImportBus.setChecked(bool(saved.get('import_bus', self.cbxImportBus.isChecked())))
        self.cbxImportRTPC.setChecked(bool(saved.get('import_rtpc', self.cbxImportRTPC.isChecked())))
        action = saved.get('missing_action')
        if action is not None:
            index = self.cbbMissingAction.findText(str(action))
            if index >= 0:
                self.cbbMissingAction.setCurrentIndex(index)

    # 把本窗口选项写回 user_config.json
    def save_user_settings(self):
        user_config.set_window_settings('work_unit_import', self.options())

    # 当前界面上的导入选项 -> 传给 tool 的 options
    def options(self) -> dict:
        return {
            'import_effects': self.cbxImportEffects.isChecked(),
            'import_source_file': self.cbxImportSourceFile.isChecked(),
            'import_conversion': self.cbxImportConversion.isChecked(),
            'import_attenuation': self.cbxImportAttenuation.isChecked(),
            'import_bus': self.cbxImportBus.isChecked(),
            'import_rtpc': self.cbxImportRTPC.isChecked(),
            'missing_action': self.cbbMissingAction.currentText(),
        }

    # 选项一变就落盘：窗口没有确定/取消按钮，Esc 关闭不会触发 closeEvent
    def _on_option_changed(self, _value=None):
        self.save_user_settings()

    # 从 WorkUnit 中根据名称导入对象
    def start_import(self):
        from libraries.utils import io_utils
        root, path = io_utils.import_from_xml('wwu')
        if not root or not path:
            return
        self.statusbar.clearMessage()
        importer = work_unit_import_tool.WorkUnitImporter(self.options())
        result = importer.import_file(path)
        if result.get('error'):
            Logger().warning(result['error'])
            self.statusbar.showMessage(result['error'])
            return
        self.statusbar.showMessage(f"导入完成，共导入 {result.get('object_count', 0)} 个对象")
