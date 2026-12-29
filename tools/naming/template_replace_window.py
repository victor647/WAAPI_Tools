from libraries.base_dialog import BaseDialog
from objects.wwise_object import WwiseObjectType
from ui.TemplateReplacer_ui import Ui_TemplateReplacer

from libraries.utils.wwise import waapi_utils
from tools.naming import template_replace_tool


# 模板批量替换的 GUI 层：只收集输入/触发，实际替换逻辑在 project_tools.template_replace（无 Qt，MCP 共用）
class TemplateReplacer(BaseDialog, Ui_TemplateReplacer):
    __oldName = ''
    __newName = ''

    def __init__(self, main_window):
        super().__init__()
        self.setupUi(self)
        self.cbxObjectType.clear()
        for member in (WwiseObjectType.AudioSource, WwiseObjectType.Event, WwiseObjectType.SoundBank):
            self.cbxObjectType.addItem(member.name, member)
        self.setup_triggers()
        self.__mainWindow = main_window

    def setup_triggers(self):
        self.btnDoReplace.clicked.connect(self.start_replacing)

    def start_replacing(self):
        self.__oldName = self.iptFindName.text()
        self.__newName = self.iptReplaceName.text()
        replace_type = self.cbxObjectType.currentData()
        replace_key = {
            WwiseObjectType.AudioSource: "audio_source",
            WwiseObjectType.Event: "event",
            WwiseObjectType.SoundBank: "sound_bank",
        }.get(replace_type, "structure")
        # 统一入口：按「工具执行前自动获取子对象」展开，模板替换对全部类型生效
        if hasattr(self.__mainWindow, "collect_tool_targets"):
            target_objects = self.__mainWindow.collect_tool_targets()
        else:
            target_objects = self.__mainWindow.activeObjects
        waapi_utils.begin_undo_group(f'{replace_type}模板批量替换')
        try:
            template_replace_tool.template_replace(
                [obj.id for obj in target_objects], self.__oldName, self.__newName,
                replace_type=replace_key,
            )
        finally:
            waapi_utils.end_undo_group(f'{replace_type}模板批量替换')
