from windows.base_analysis_dialog import BaseAnalysisDialog
import re
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QTableWidgetItem, QCheckBox, QGroupBox

from data import project_conventions, user_config
from libraries.table_view.table_cell_data import CellSeverity
from libraries.table_view.table_context_menu import install_row_object_context
from libraries.table_view.table_path_item import create_path_item
from libraries.table_view.table_severity_delegate import SeverityTableDelegate
from libraries.utils import audio_utils
from libraries.utils.qt_utils import resize_table_and_window
from libraries.utils.log_utils import Logger
from libraries.utils.wwise import common_utils, audio_source_utils, soundbank_utils, localization_utils, event_utils, \
    container_utils, waapi_utils, mixing_utils, wwise_compat
from objects.wwise_object import WwiseObjectType, WwiseObject
from ui.ProjectValidation_ui import Ui_ProjectValidation
from libraries.multi_thread import batch_processor

# 检查结果表的路径列（第 0 列固定为「选中」）
PATH_COL = 4

from tools.project_validation.project_validation_tool import (
    _available_names, _AVAILABLE_NAMES_CACHE,
    remove_duplicated_rtpc,
    remove_unnecessary_event,
    fix_nested_work_unit,
    name_case_words,
    is_wrong_name_case,
    rename_to_name_case,
    violates_naming_length,
    color_mismatch_category,
    wrong_reference_notes_or_color,
    has_dark_color_tag,
    is_work_unit_nested,
    is_actor_mixer_redundant,
    container_has_single_child,
    is_node_empty,
    file_path_different_from_sound,
    sound_missing_or_not_localized,
    is_audio_source_silent,
    sound_not_in_any_events,
    audio_trim_out_of_range,
    event_has_wrong_name,
    event_has_net_role_naming,
    is_event_empty,
    event_not_included_in_any_banks,
    is_bank_size_abnormal,
    is_bus_unassigned,
    is_switch_container_unassigned,
    switch_to_1p_by_default,
    object_missing_attenuation,
    sound_not_streamed,
)
from tools.project_validation import project_validation_tool


# Wwise工程检查工具
class ProjectValidation(BaseAnalysisDialog, Ui_ProjectValidation):

    def __init__(self, main_window):
        super().__init__()
        self.setupUi(self)
        self.analysis_table = self.setup_analysis_table(
            self.tblValidationResults, ['类别', '问题', '类型', '路径']
        )
        self.load_check_states()
        # 规范开关关闭时对应检查项取消勾选并置灰
        if not project_conventions.is_color_enabled():
            self.cbxColorTypeMismatch.setChecked(False)
            self.cbxColorTypeMismatch.setEnabled(False)
        if not project_conventions.is_name_case_enabled():
            self.cbxWrongCase.setChecked(False)
            self.cbxWrongCase.setEnabled(False)
        if not project_conventions.is_path_length_enabled():
            self.cbxWrongNameLength.setChecked(False)
            self.cbxWrongNameLength.setEnabled(False)
        # 「引用备注/颜色标记」依赖深色标记或互为备注开关，两者都关闭时不可用
        if not (project_conventions.use_dark_color_for_event_ref()
                or project_conventions.use_event_ref_notes()):
            self.cbxNoRefNotesOrColorTag.setChecked(False)
            self.cbxNoRefNotesOrColorTag.setEnabled(False)
        self.setup_triggers()
        self.tblValidationResults.setItemDelegate(SeverityTableDelegate(self.tblValidationResults))
        self.__mainWindow = main_window
        self.__builtInRTPCs = []
        self.__validationPropertiesById = {}
        self.__validationInclusionCache = {}
        self.__pendingProblems = []
        self.__pendingWritten = 0
        self.problematicObjects = []

    def setup_triggers(self):
        self.btnSelectAll.clicked.connect(lambda: self.select_all(True))
        self.btnDeselectAll.clicked.connect(lambda: self.select_all(False))
        self.btnSaveChecks.clicked.connect(self.save_check_states)
        self.btnValidateEntireProject.clicked.connect(self.validate_entire_project)
        self.btnValidateListEntries.clicked.connect(self.validate_checked_objects)
        self.btnValidateProjectSelection.clicked.connect(lambda: self.validate_objects(
            waapi_utils.get_selected_objects()))
        self.btnSendResultToMainWindow.clicked.connect(self.send_results_back)
        self.btnAutoFixSelection.clicked.connect(self.auto_fix_selection)
        install_row_object_context(
            self.tblValidationResults,
            self.objects_at_row,
            path_columns=(PATH_COL,),
            extra_actions=self.add_result_extra_actions,
            default_action="select",
        )
        self.tblValidationResults.setColumnWidth(PATH_COL, 600)

    # 收集所有检查项的开关状态 {objectName: checked}
    def _check_states(self) -> dict:
        return {
            checkbox.objectName(): checkbox.isChecked()
            for checkbox in self.findChildren(QCheckBox)
        }

    # 保存检查项开关到 user_config（以本窗口为节点）
    def save_check_states(self):
        user_config.set_window_settings('project_validation', self._check_states())
        Logger().info('检查项设置已保存')

    # 打开窗口时恢复上次保存的检查项
    def load_check_states(self):
        saved = user_config.get_window_settings('project_validation')
        if not saved:
            return
        for checkbox in self.findChildren(QCheckBox):
            if checkbox.objectName() in saved:
                checkbox.setChecked(bool(saved[checkbox.objectName()]))

    # 每次运行前重置数据
    def reset_data(self):
        self.__builtInRTPCs = []
        self.__validationPropertiesById = {}
        self.__validationInclusionCache = {}
        self.__pendingProblems = []
        self.__pendingWritten = 0
        self.problematicObjects = []
        _AVAILABLE_NAMES_CACHE.clear()
        self.tblValidationResults.setRowCount(0)

    # 全选或全不选检查条目
    def select_all(self, select: bool):
        for widget in self.children():
            if isinstance(widget, QGroupBox):
                widget.setChecked(select)
                for child in widget.children():
                    if isinstance(child, QCheckBox):
                        child.setChecked(select)

    def objects_at_row(self, row: int) -> list:
        return [self.problematicObjects[row]] if 0 <= row < len(self.problematicObjects) else []

    def add_result_extra_actions(self, menu, item, payload):
        problem_item = self.tblValidationResults.item(item.row(), 2)
        if problem_item is not None:
            menu.addAction('自动修复', lambda: self.auto_fix(problem_item))

    # 将检查结果发送到主窗口
    def send_results_back(self):
        results = [
            self.problematicObjects[row]
            for row in self.analysis_table.selected_rows()
            if 0 <= row < len(self.problematicObjects)
        ]
        if not results:
            self.warn_no_selected_rows(title='工程检查', detail='请先在结果表「选中」列勾选要发送的对象。')
            return
        self.__mainWindow.activeObjects = results
        self.__mainWindow.show_obj_list()

    # 开始一键修复列表选中内容
    def auto_fix_selection(self):
        items = [
            self.tblValidationResults.item(row, 2)
            for row in self.analysis_table.selected_rows()
        ]
        items = [item for item in items if item is not None]
        if not items:
            self.warn_no_selected_rows(title='工程检查', detail='请先在结果表「选中」列勾选要修复的对象。')
            return
        batch_processor.create_async(
            items,
            lambda index, item: self.auto_fix(item),
            '自动修复工程',
        )

    # 自动修复列表选中内容
    def auto_fix(self, item: QTableWidgetItem):
        index = item.row()
        problem_item = self.tblValidationResults.item(index, 2)
        # 已经修复的跳过
        if problem_item.data(Qt.ItemDataRole.BackgroundRole) != CellSeverity.Danger:
            return
        problem_type = problem_item.text()
        fixed = False
        obj = self.problematicObjects[index]
        # ProjectStandards
        if problem_type == self.cbxWrongCase.text():
            fixed = rename_to_name_case(obj)
        elif problem_type == self.cbxWrongNameLength.text():
            fixed = common_utils.optimize_name_length(obj)
        elif problem_type == self.cbxColorTypeMismatch.text():
            fixed = common_utils.set_object_color_by_category(obj, True)
        elif problem_type == self.cbxNoRefNotesOrColorTag.text():
            fixed = common_utils.update_notes_and_color(obj)
        # DesignStructure
        elif problem_type == self.cbxNestedWorkUnit.text():
            fixed = fix_nested_work_unit(obj)
        elif problem_type == self.cbxRedundantActorMixer.text():
            fixed = common_utils.convert_to_type(obj, WwiseObjectType.Folder)
        elif problem_type == self.cbxSingleChildContainer.text():
            fixed = container_utils.break_container(obj)
        elif problem_type == self.cbxEmptyNode.text():
            fixed = waapi_utils.delete_object(obj)
        elif problem_type == self.cbxDuplicatedParameter.text():
            fixed = remove_duplicated_rtpc(obj)
        # SoundLocalization
        elif problem_type == self.cbxSourceNameDifferent.text():
            fixed = audio_source_utils.rename_original_to_wwise(obj)
        elif problem_type == self.cbxSourceNotImported.text():
            fixed = False
        elif problem_type == self.cbxSilentPlaceholder.text():
            fixed = False
        elif problem_type == self.cbxInvalidTrimRange.text():
            fixed = waapi_utils.set_object_property(obj, 'TrimEnd', -1)
        elif problem_type == self.cbxSoundNotInEvent.text():
            fixed = event_utils.create_play_event(obj)
        # EventBank
        elif problem_type == self.cbxWrongEventName.text():
            fixed = event_utils.rename_event_by_target(obj)
        elif problem_type == self.cbxEventDuplicatedByNetRole.text():
            fixed = remove_unnecessary_event(obj)
        elif problem_type == self.cbxEmptyEvent.text():
            fixed = waapi_utils.delete_object(obj)
        elif problem_type == self.cbxEventNotInBank.text():
            fixed = False
        elif problem_type == self.cbxAbnormalBankSize.text():
            fixed = False
        # Mistakes
        elif problem_type == self.cbxUnassignedToBus.text():
            fixed = mixing_utils.auto_assign_bus_by_category(obj)
        elif problem_type == self.cbxUnassignedSwitchContainer.text():
            fixed = container_utils.auto_assign_switch_mappings(obj)
        elif problem_type == self.cbxSwitchTo1PByDefault.text():
            fixed = container_utils.set_default_switch_to_3p(obj)
        elif problem_type == self.cbxMissingAttenuation.text():
            fixed = False
        elif problem_type == self.cbxSoundNotStreamed.text():
            fixed = waapi_utils.set_object_property(obj, 'IsStreamingEnabled', True)
        problem_item.setData(
            Qt.ItemDataRole.BackgroundRole,
            CellSeverity.Success if fixed else CellSeverity.Warning,
        )
        return fixed

    # 检查整个Wwise工程
    def validate_entire_project(self):
        self.reset_data()
        global_objects = waapi_utils.get_global_objects()
        self._start_validation(global_objects)

    # 检查对象列表及其所有子对象
    def validate_objects(self, objects):
        self.reset_data()
        all_objects = []
        for obj in objects:
            all_objects.append(obj)
            descendants = waapi_utils.get_child_objects(obj, True)
            for descendant in descendants:
                if descendant.name != '':
                    all_objects.append(descendant)
        self._start_validation(all_objects)

    # 只检查主窗口「选中」列已勾选的对象，未勾选行的子树跳过
    def validate_checked_objects(self):
        objects = self.collect_analysis_targets(expand=True)
        if not objects:
            self.warn_no_analysis_targets(title='工程检查')
            return
        self.reset_data()
        self._start_validation(objects)

    def _start_validation(self, objects: list[WwiseObject]):
        self.__validationObjects = objects
        self.__validationRequests = self._validation_property_requests()
        batch_processor.create_async(
            objects,
            self._validate_object_with_prefetch,
            '工程检查',
            on_finished=self.on_validate_finished,
            on_item_processed=self._on_validation_progress,
            progress_text_func=lambda index, obj: f"已找到 {len(self.__pendingProblems)} 条",
        )

    def _validation_property_requests(self) -> dict[str, list[str]]:
        requests = {}
        if self.grpDesignStructure.isChecked():
            if self.cbxNestedWorkUnit.isEnabled() and self.cbxNestedWorkUnit.isChecked():
                requests[WwiseObjectType.WorkUnit.value] = ['workUnitType']
            if self.cbxDuplicatedParameter.isEnabled() and self.cbxDuplicatedParameter.isChecked():
                requests[WwiseObjectType.RTPC.value] = ['BindToBuiltInParam']
        if self.grpSoundLocalization.isChecked():
            audio_source_properties = []
            if self.cbxSilentPlaceholder.isEnabled() and self.cbxSilentPlaceholder.isChecked():
                requests['SourcePlugin'] = ['classId']
                audio_source_properties.append('originalFilePath')
            if self.cbxInvalidTrimRange.isEnabled() and self.cbxInvalidTrimRange.isChecked():
                audio_source_properties.extend(['TrimEnd', 'playbackDuration'])
            if audio_source_properties:
                requests[WwiseObjectType.AudioSource.value] = list(dict.fromkeys(audio_source_properties))
        if self.grpMistakes.isChecked() and self.cbxSoundNotStreamed.isEnabled() and \
                self.cbxSoundNotStreamed.isChecked():
            requests[WwiseObjectType.Sound.value] = ['IsStreamingEnabled']
            requests[WwiseObjectType.MusicTrack.value] = ['IsStreamingEnabled']
        return requests

    def _validate_object_with_prefetch(self, index: int, obj: WwiseObject):
        if index == 0:
            self.__validationPropertiesById = {}
            unique_objects = {
                item.id: item for item in self.__validationObjects if item.id
            }
            property_sets = [
                waapi_utils.get_objects_properties(list(unique_objects.values()), ['Inclusion'])
            ]
            objects_by_type = {}
            for item in self.__validationObjects:
                object_type = (item.wwise_dict or {}).get('type')
                if object_type in self.__validationRequests and item.id:
                    objects_by_type.setdefault(object_type, {})[item.id] = item
            for object_type, property_names in self.__validationRequests.items():
                candidates = list(objects_by_type.get(object_type, {}).values())
                property_sets.append(waapi_utils.get_objects_properties(candidates, property_names))
            for property_set in property_sets:
                for object_id, properties in property_set.items():
                    self.__validationPropertiesById.setdefault(object_id, {}).update(properties)
        return self.validate_object(obj)

    # 批处理每完成一条：把工作线程新收集的问题边查边插入表格（主线程回调）
    def _on_validation_progress(self, payload):
        _index, _obj = payload
        self._flush_pending_problems()

    # 把工作线程已收集、尚未写入的问题行插入表格（仅在主线程调用）
    def _flush_pending_problems(self):
        for obj, category, rule in self.__pendingProblems[self.__pendingWritten:]:
            self.record_problematic_object(obj, category, rule)
        self.__pendingWritten = len(self.__pendingProblems)

    # 将检查结果写入json文件
    def on_validate_finished(self):
        # 收尾：补写剩余问题行并清理收集缓存
        self._flush_pending_problems()
        self.__pendingProblems = []
        resize_table_and_window(self.tblValidationResults, self)
        problem_count = len(self.problematicObjects)
        if problem_count == 0:
            text = '在工程中未发现任何问题！'
        else:
            text = f'共发现{problem_count}处不符合工程规范！'
        Logger().info(f'检查完毕{text}')

    # 检查单个对象
    # 把窗口上的 checkbox / group 状态收集成纯数据的 options，交给 tool 判定规则（tool 不读 Qt 控件）
    def _validation_options(self) -> dict:
        groups = {}
        for group in (self.grpProjectStandards, self.grpDesignStructure, self.grpSoundLocalization,
                      self.grpEventBank, self.grpMistakes):
            groups[group.objectName()] = {"checked": group.isChecked(), "title": group.title()}
        rules = {}
        for checkbox in self.findChildren(QCheckBox):
            rules[checkbox.objectName()] = {
                "enabled": checkbox.isEnabled(),
                "checked": checkbox.isChecked(),
                "text": checkbox.text(),
            }
        return {"groups": groups, "rules": rules}

    # 检查单个对象
    def validate_object(self, obj: WwiseObject):
        problems = project_validation_tool.validate_object(
            obj, self._validation_options(), self.__validationPropertiesById,
            self.__validationInclusionCache, self.__builtInRTPCs,
        )
        for category, rule in problems:
            self.__pendingProblems.append((obj, category, rule))

    # 记录不符合规范的对象
    def record_problematic_object(self, obj: WwiseObject, category: str, rule: str):
        row_count = self.tblValidationResults.rowCount()
        # 修复是破坏性操作，结果行默认不勾选，由用户明确选择
        self.analysis_table.prepare_row(row_count, checked=False)
        rule_item = QTableWidgetItem(rule)
        rule_item.setData(Qt.ItemDataRole.BackgroundRole, CellSeverity.Danger)
        self.tblValidationResults.setItem(row_count, 1, QTableWidgetItem(category))
        self.tblValidationResults.setItem(row_count, 2, rule_item)
        self.tblValidationResults.setItem(row_count, 3, QTableWidgetItem(obj.type.name))
        self.tblValidationResults.setItem(row_count, PATH_COL, create_path_item(obj.path))
        self.problematicObjects.append(obj)
