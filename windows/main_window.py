from collections.abc import Callable
from datetime import datetime
from functools import partial
import json
from pathlib import Path
import threading

import clipboard
import webbrowser

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QAction, QTextCursor
from qt_material import build_stylesheet

import globals.global_variables as gv
from data import project_conventions, user_config
from data.action_help import ACTION_HELP
from globals.version import get_software_version
from globals.constants import DOCUMENTATION_URL
from libraries.multi_thread import batch_processor
from libraries.table_view.table_item_model import INCLUSION_COL
from libraries.utils import single_instance
from libraries.utils.log_utils import Logger, set_log_theme
from libraries.waapi_client import WAAPIClient
from objects.wwise_object import WwiseObject, WwiseObjectType
from libraries.utils.wwise import compression_utils
from table.wwise_object_table_gui import WwiseTableImpl
from table.wwise_object_table import WwiseTableDisplayMode
from table.wwise_table_headers import CHECK_BOX_COL, COMMON_HEADERS, DESCRIPTION_COL, ENABLE_COL, \
    TABLE_DISPLAY_MODE_LABELS, PATH_COL
from tools.audio_source.audio_silence_trim_window import AudioSilenceTrimWindow as AudioSilenceTrimWindow
from tools.audio_source.loudness_adjustment_window import LoudnessAdjustmentWindow as LoudnessAdjustmentWindow
from tools.audio_source.multi_language_compare_window import MultiLanguageCompareWindow as MultiLanguageCompareWindow
from tools.statistics.optimize_random_count_window import OptimizeRandomCountWindow as OptimizeRandomCountWindow
from tools.audio_source.fill_missing_resources_window import FillMissingResourcesWindow as FillMissingResourcesWindow
from windows.advanced_filter_dialog import AdvancedFilterDialog as AdvancedFilterDialog
from windows.advanced_find_dialog import AdvancedFindDialog as AdvancedFindDialog
from tools.audio_source.sync_trim_window import SyncTrimWindow as SyncTrimWindow
from tools.naming.table_rename_window import TableRenamer as TableRenamer
from tools.naming.template_replace_window import TemplateReplacer as TemplateReplacer
from tools.soundbank.bank_assignment_window import BankAssignmentMatrix as BankAssignmentMatrix
from tools.project_validation.project_validation_window import ProjectValidation as ProjectValidation
from tools.project.work_unit_import_window import WorkUnitImporter as WorkUnitImporter
from windows.project_settings_dialog import ProjectSettingsDialog as ProjectSettingsDialog
from tools.statistics.media_size_window import MediaSizeWindow as MediaSizeWindow
from tools.statistics.media_duplicate_window import MediaDuplicateWindow as MediaDuplicateWindow
from tools.statistics.event_media_stats_window import EventMediaStatsWindow as EventMediaStatsWindow
from tools.statistics.wem_format_stats_window import WemFormatStatsWindow as WemFormatStatsWindow
from windows.property_query_dialog import PropertyQueryDialog as PropertyQueryDialog
from tools.auto_compression.auto_compression_settings_window import AutoCompressionSettingsWindow as AutoCompressionSettingsWindow
from waapi import CannotConnectToWaapiException
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMainWindow, QMenu, QMessageBox, QTableWidgetItem
from ui.MainWindow_ui import Ui_MainWindow
from windows.export_object_list_dialog import ExportObjectListDialog as ExportObjectListDialog
from libraries.utils.wwise import common_utils, audio_source_utils, game_sync_utils, soundbank_utils, \
    localization_utils, project_utils, event_utils, container_utils, migration_utils, waapi_utils, mixing_utils, \
    wwise_compat
from libraries.utils import ai_utils, io_utils, path_utils
from libraries.utils.wwise import workunit_utils

# 「撤销/重做」菜单项最多显示多少个工具撤销组名
UNDO_GROUP_NAME_LIMIT = 20


# 关闭主窗口之外的其它顶层窗口（预览、各工具窗口等）。
# 残留的可见窗口会让 Qt 事件循环不退出，主窗口关掉后进程还挂在后台。
def close_child_windows(main_window) -> None:
    # 用 allWidgets + isWindow：带父级的对话框（如挂在主窗口上的预览窗口）也是窗口，同样要关
    for widget in QApplication.allWidgets():
        if widget is main_window or not widget.isWindow() or not widget.isVisible():
            continue
        widget.close()


# AI 模型列表后台拉取线程：避免启动时在界面线程发 HTTP 请求
class AiModelListWorker(QThread):
    models_loaded = Signal(list)

    def __init__(self, connection: dict, api_key: str, parent=None):
        super().__init__(parent)
        self._connection = connection
        self._api_key = api_key

    def run(self):
        try:
            models = ai_utils.list_models(self._connection, self._api_key)
        except Exception:
            models = []
        self.models_loaded.emit(models)


# AI 请求在主线程执行的 GUI 任务（工作线程等待结果）
class AiGuiJob:
    def __init__(self, runner):
        self.runner = runner
        self.event = threading.Event()
        self.result = None
        self.error = None


# AI 对话工作线程：在后台请求 AI 代理并执行模型请求的工具调用，避免阻塞界面
class AiChatWorker(QThread):
    log_signal = Signal(str)
    finished_signal = Signal(str)
    failed_signal = Signal(str)
    stopped_signal = Signal(str)
    # AI 要求把对象发送到主窗口表格（参数二：是否追加，默认替换）
    table_objects_signal = Signal(list, bool)
    # AI 请求在主线程执行界面操作
    gui_job_signal = Signal(object)
    # 参数一：仍有效的对象列表；参数二：发送时可见对象的原始 id 列表
    objects_refreshed_signal = Signal(list, list)

    def __init__(self, prompt: str, objects: list, parent=None):
        super().__init__(parent)
        self._prompt = prompt
        self._objects = objects
        self._stop_event = threading.Event()

    def stop_requested(self):
        # 请求中止：agent loop 会在每轮/每次网络请求等待期间响应
        self._stop_event.set()

    def invoke_gui(self, runner, wait: bool = True, timeout: float | None = 30):
        # 把界面操作切到主线程执行；wait=False 用于"打开窗口给用户看"这类不等结果的操作；
        # timeout=None 表示一直等（用户确认弹窗这类必须等用户操作）
        job = AiGuiJob(runner)
        self.gui_job_signal.emit(job)
        if not wait:
            return None
        if not job.event.wait(timeout):
            raise TimeoutError("界面操作等待超时（可能被模态窗口阻塞）")
        if job.error is not None:
            raise job.error
        return job.result

    def run(self):
        try:
            from libraries.ai_assistant import (
                AIAgentStopped, run_assistant, set_confirm_sink, set_gui_invoker, set_table_sink,
            )

            set_table_sink(lambda ids, append: self.table_objects_signal.emit(list(ids), append))
            set_gui_invoker(self.invoke_gui)
            # 危险操作的授权只能来自用户本人：模型无法自己声明 confirmed
            set_confirm_sink(
                lambda preview: bool(self.invoke_gui(lambda w: w.ai_confirm_mutation(preview), timeout=None))
            )
            try:
                result = run_assistant(
                    self._prompt,
                    self._objects,
                    on_log=self.log_signal.emit,
                    should_stop=self._stop_event.is_set,
                )
            finally:
                set_table_sink(None)
                set_gui_invoker(None)
                set_confirm_sink(None)
            if result.mutated:
                refreshed = self._resolve_objects_after_ai()
                self.objects_refreshed_signal.emit(refreshed, [obj.id for obj in self._objects])
            self.finished_signal.emit(result.content)
        except AIAgentStopped:
            self.stopped_signal.emit("已按用户要求中止 AI 处理")
        except Exception as e:
            self.failed_signal.emit(str(e))

    # AI 修改过对象后，逐个重新解析可见对象的最新状态
    def _resolve_objects_after_ai(self):
        refreshed = []
        for obj in self._objects:
            updated = waapi_utils.get_full_info_from_obj_id(obj.id)
            if not updated.is_valid:
                # 原 id 已失效（删除或类型转换等），尝试按原路径找回
                updated = waapi_utils.find_object_by_path(obj.path)
            if updated and updated.is_valid:
                refreshed.append(updated)
        return refreshed


class MainWindow(QMainWindow, Ui_MainWindow):
    # 主窗口：对象列表以 globals.active_objects 为源，表格由 WwiseTableImpl 驱动

    # 日志窗口最多保留的行数（超出后丢弃最旧的行）
    LOG_WINDOW_MAX_LINES = 2000

    # 工作线程里打的日志先发信号回主线程，再写入日志窗口（Qt 控件只能在 GUI 线程访问）
    log_line_received = Signal(str)
    # Wwise 关闭工程的回调来自 waapi 的回调线程，必须发信号切回 GUI 线程再更新界面
    wwise_connection_lost = Signal()
    wwise_connected = Signal()

    # 兼容子窗口对 main_window.activeObjects 的读写（与 gv.active_objects 同步）
    @property
    def activeObjects(self):
        return gv.active_objects

    @activeObjects.setter
    def activeObjects(self, value):
        gv.active_objects = list(value) if value is not None else []

    # 初始化主窗口、表格与对象列表历史栈
    def __init__(self, style_sheet):
        super().__init__()
        self.setupUi(self)
        self.setWindowTitle(f"WAAPI 工具集 {get_software_version()}")
        # 子窗口通过 globals 里的引用临时获取主窗口对象，避免构造时固化旧列表
        gv.main_window = self
        self.style_sheet = style_sheet
        self.table = WwiseTableImpl(self.tblWwiseObjects)
        self._object_history: list[tuple] = []
        self._history_index: int = -1
        # 工具执行产生的撤销组名（按时间顺序）与当前指针，用于「撤销/重做」菜单项显示具体操作
        self._undo_group_names: list[str] = []
        self._undo_group_position: int = 0
        self._restoring_history: bool = False
        self.__eventFilterBase = None
        # 与 Event 筛选起点一起记录的勾选范围，切换「有引用/无引用」时沿用同一批对象
        self.__eventFilterCheckedIds = None
        self.__languageFilterBase = None
        self._full_mode_origin: list[WwiseObject] | None = None
        self._full_mode_entry_ids: tuple | None = None
        self._ai_worker = None
        self._ai_model_worker = None
        self._wwise_close_handler = None
        self._wwise_connected = False
        WAAPIClient.add_on_connected_callback(lambda: self.wwise_connected.emit())
        # 恢复上次保存的高级筛选复选框设置，使视图筛选在启动后立即生效
        advanced_settings = user_config.get_advanced_filter_settings()
        self.cbxCaseSensitive.setChecked(advanced_settings["case_sensitive"])
        self.cbxOnlyIncludedEnabled.setChecked(advanced_settings["only_included"])
        # 恢复查找开关（递归查找 / 保留原始层级，与高级查找窗口共用同一份持久化设置）
        advanced_find_settings = user_config.get_advanced_find_settings()
        self.cbxRecursiveFind.setChecked(advanced_find_settings["recursive_find"])
        self.cbxKeepSelf.setChecked(advanced_find_settings["keep_self"])
        # 恢复表格/日志分隔条位置
        self._restore_splitter_settings()
        self.setup_triggers()
        self._setup_action_help()
        self._setup_ai_assistant()
        # 先按应用目录加载一次规范，未连接 Wwise 时也能拿到配置（连接成功后 check_wwise_connection 会按工程目录再加载）
        try:
            project_conventions.init()
        except Exception as e:
            # 规范加载失败不应阻止主窗口打开
            Logger().warning(f"加载工程规范失败（不影响启动）：{e}")
        self.check_wwise_connection()
        self.update_convention_action_states()
        self._update_history_buttons()

    # 给菜单项写入使用说明：悬停显示气泡（tooltip），同时状态栏显示（statusTip）
    def _setup_action_help(self):
        for menu in self.menubar.findChildren(QMenu):
            menu.setToolTipsVisible(True)
        for menu in self.menubar.findChildren(QMenu):
            for action in menu.actions():
                if action.isSeparator():
                    continue
                text = ACTION_HELP.get(action.objectName())
                if not text:
                    continue
                action.setToolTip(text)
                action.setStatusTip(" ".join(text.split()))

    # 绑定底部 AI 助手输入栏的信号槽
    def _setup_ai_assistant(self):
        # 状态圆点：初始为未确认（红），模型列表拉取成功后转绿
        self._set_ai_proxy_dot(False)
        self.cbbAiModel.clear()
        saved_model = user_config.get_ai_model()
        if saved_model:
            self.cbbAiModel.addItem(saved_model)
            self.cbbAiModel.setCurrentText(saved_model)
        # 后台拉取代理支持的模型列表（失败时仍可手动输入）
        connection = ai_utils.resolve_connection(
            user_config.get_ai_mode(),
            user_config.get_ai_proxy_url(),
            user_config.get_ai_provider(),
            user_config.get_ai_base_url(),
        )
        self._ai_model_worker = AiModelListWorker(
            connection, user_config.get_ai_api_key(), self
        )
        self._ai_model_worker.models_loaded.connect(self._on_ai_models_loaded)
        self._ai_model_worker.start()

    # 把下拉框中当前模型写回 user_config.json（下次启动沿用）
    def _persist_ai_model(self):
        model = self.cbbAiModel.currentText().strip()
        if model and model != user_config.get_ai_model():
            user_config.save_ai_model(model)

    # AI 助手 label 右侧的连接状态圆点：绿=代理可达，红=未连接/拉取失败
    def _set_ai_proxy_dot(self, connected: bool):
        color = "#2ECC71" if connected else "#E74C3C"
        self.lblAiModelStatus.setToolTip(
            "AI 代理服务器已连接" if connected else "未连接到 AI 代理服务器"
        )
        self.lblAiModelStatus.setStyleSheet(
            f"background-color: {color}; border-radius: 6px;"
        )

    # 模型列表就绪后填充下拉框并尽量保持上次选择
    def _on_ai_models_loaded(self, models: list):
        if not models:
            self._set_ai_proxy_dot(False)
            Logger().warning("无法从 AI 代理获取模型列表，请直接在模型下拉框中输入模型名")
            return
        self._set_ai_proxy_dot(True)
        saved_model = user_config.get_ai_model()
        self.cbbAiModel.blockSignals(True)
        self.cbbAiModel.clear()
        self.cbbAiModel.addItems(models)
        if saved_model and saved_model in models:
            self.cbbAiModel.setCurrentText(saved_model)
        elif saved_model:
            # 已保存的模型不在当前列表，保留该值供手动重选
            self.cbbAiModel.addItem(saved_model)
            self.cbbAiModel.setCurrentText(saved_model)
        else:
            self.cbbAiModel.setCurrentIndex(0)
        self.cbbAiModel.blockSignals(False)
        Logger().info(
            f"AI 模型列表已加载（共 {len(models)} 个），当前：{self.cbbAiModel.currentText()}"
        )

    # 发送/处理期间禁用发送按钮，避免重复触发
    def _set_ai_busy(self, busy: bool):
        self.btnAiSend.setEnabled(not busy)
        self.btnAiStop.setEnabled(busy)
        self.ledAiPrompt.setPlaceholderText(
            "AI 正在处理中，请稍候…" if busy
            else "输入你的需求，AI会告诉你应该使用哪些工具，如何操作"
        )

    # 点击「停止」：请求后台 agent loop 尽快中止
    def _on_ai_stop(self):
        if not self._ai_worker or not self._ai_worker.isRunning():
            return
        Logger().info("正在中止 AI 处理…")
        self._ai_worker.stop_requested()

    # 读取输入并启动后台 AI 对话线程
    def _on_ai_send(self):
        if self.is_busy():
            Logger().warning(self.busy_message("发送 AI 指令"))
            return
        prompt = self.ledAiPrompt.text().strip()
        if not prompt:
            return
        objects = self.get_visible_objects()
        # 表格为空也允许发送：AI 可以用 waql_query / find_all_objects_by_type 等全工程查找工具
        model = self.cbbAiModel.currentText().strip()
        if not model:
            Logger().warning("请先选择或输入 AI 模型（输入框左侧的下拉框）")
            return
        self._persist_ai_model()
        Logger().query(f"AI 指令：{prompt}（共 {len(objects)} 个对象）")
        self.ledAiPrompt.clear()
        self._set_ai_busy(True)
        worker = AiChatWorker(prompt, objects, self)
        worker.log_signal.connect(self._on_ai_log)
        worker.objects_refreshed_signal.connect(self._on_ai_objects_refreshed)
        worker.finished_signal.connect(self._on_ai_finished)
        worker.failed_signal.connect(self._on_ai_failed)
        worker.stopped_signal.connect(self._on_ai_stopped)
        worker.table_objects_signal.connect(self._on_ai_set_table_objects)
        worker.gui_job_signal.connect(self._on_ai_gui_job)
        self._ai_worker = worker
        worker.start()

    def _on_ai_log(self, text: str):
        Logger().info(f"[AI] {text}")

    def _on_ai_finished(self, content: str):
        self._set_ai_busy(False)
        self._set_ai_proxy_dot(True)
        if content:
            from libraries.ai_assistant import clean_display_content

            Logger().query(f"AI：{clean_display_content(content)}")

    def _on_ai_failed(self, error: str):
        self._set_ai_busy(False)
        self._set_ai_proxy_dot(False)
        Logger().error(f"AI 处理失败：{error}")

    def _on_ai_stopped(self, text: str):
        self._set_ai_busy(False)
        Logger().warning(text)

    # 在主线程执行 AI 请求的界面操作
    def _on_ai_gui_job(self, job):
        # AI 的 GUI 任务在执行期间允许打开工具窗口（否则 is_busy() 会把它当成「AI 任务正在运行」拦下来）
        previous = getattr(self, "_ai_gui_job_active", False)
        self._ai_gui_job_active = True
        try:
            job.result = job.runner(self)
        except Exception as e:
            job.error = e
        finally:
            self._ai_gui_job_active = previous
            job.event.set()

    # AI 请求改动工程：在主线程弹窗，由用户本人决定是否放行（模型无法自行授权）
    def ai_confirm_mutation(self, preview: dict) -> bool:
        preview = preview if isinstance(preview, dict) else {}
        targets = preview.get("targets") or []
        lines = []
        summary = str(preview.get("summary") or "").strip()
        if summary:
            lines.append(summary)
        if targets:
            lines.append("")
            lines.append(f"影响对象（{len(targets)} 个）：")
            lines.extend(f"  · {item.get('name')}（{item.get('type')}）" for item in targets[:10])
            if len(targets) > 10:
                lines.append(f"  … 其余 {len(targets) - 10} 个")
        elif preview.get("target_count"):
            lines.append("")
            lines.append(f"影响对象：{preview['target_count']} 个（解析不出名称）")
        other = preview.get("other_arguments") or {}
        if other:
            lines.append("")
            lines.append(f"其它参数：{json.dumps(other, ensure_ascii=False)}")
        lines.append("")
        lines.append("允许本次任务执行该操作吗？（同一操作在本次任务内只询问一次）")

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("AI 助手请求修改工程")
        box.setText("\n".join(lines))
        allow_button = box.addButton("允许执行", QMessageBox.ButtonRole.AcceptRole)
        deny_button = box.addButton("拒绝", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(deny_button)
        box.exec()
        allowed = box.clickedButton() is allow_button
        if allowed:
            Logger().info(f"用户已允许 AI 执行 {preview.get('tool')}（{len(targets) or preview.get('target_count') or 0} 个对象）")
        else:
            Logger().warning(f"用户拒绝了 AI 执行 {preview.get('tool')}")
        return allowed

    # AI 打开软件功能窗口（键名见 gui_open_window 工具说明）
    def ai_open_window(self, window_key: str) -> str:
        openers = {
            "property_query": ("属性查询", self.open_property_query_dialog),
            "multi_editor": ("多项编辑器", self.open_in_multi_editor),
            "batch_rename": ("批量重命名", self.open_in_batch_rename),
            "template_replace": ("模板替换", self.open_template_replace_window),
            "table_rename": ("读表重命名", self.open_table_rename_window),
            "audio_silence_trim": ("裁剪静音", self.open_audio_silence_trimmer_window),
            "sync_trim": ("同步裁剪", self.open_sync_trim_window),
            "loudness_adjustment": ("响度调整", self.open_loudness_adjustment_window),
            "multi_language_compare": ("多语言对比", self.open_multi_language_compare_window),
            "auto_compression": ("自动转码设置", self.open_auto_compression_settings_window),
            "media_size": ("媒体资源大小统计", self.open_media_size_window),
            "media_duplicate": ("媒体查重", self.open_media_duplicate_window),
            "event_media_stats": ("EventMedia 映射统计", self.open_event_media_stats_window),
            "wem_format_stats": ("WEM 格式统计", self.open_wem_format_stats_window),
            "optimize_random_count": ("优化随机数量", self.open_optimize_random_count_window),
            "bank_matrix": ("Bank分配矩阵", self.open_bank_assignment_matrix_window),
            "project_validation": ("工程检查", self.open_project_validation_window),
            "fill_missing_resources": ("填补缺失资源", self.open_fill_missing_resources_window),
            "advanced_find": ("高级查找", self.open_advanced_find_dialog),
            "advanced_filter": ("高级筛选", self.open_advanced_filter_dialog),
            "settings": ("设置", self.open_project_settings_dialog),
        }
        entry = openers.get(window_key)
        if entry is None:
            raise ValueError(f"未知窗口「{window_key}」，可用值：{'/'.join(openers)}")
        label, opener = entry
        opener()
        return f"已打开「{label}」窗口"

    # AI 触发菜单 action（按 objectName 精确定位，等价于用户点该菜单项）
    def ai_run_action(self, action_name: str) -> str:
        action = self.findChild(QAction, action_name)
        if action is None:
            raise ValueError(f"未找到菜单动作：{action_name}")
        action.trigger()
        return action.text() or action_name

    # AI 发现可用菜单动作：返回 objectName / 名称 / 是否可用 / 使用说明
    def ai_list_actions(self, keyword: str = "") -> list:
        actions = []
        for action in self.findChildren(QAction):
            name = action.objectName()
            text = action.text().replace("&", "").strip()
            if not name or not text or action.isSeparator():
                continue
            if keyword and keyword not in name.lower() and keyword not in text.lower():
                continue
            actions.append({
                "action_name": name,
                "text": text,
                "enabled": action.isEnabled(),
                "usage": ACTION_HELP.get(name, ""),
            })
            if len(actions) >= 200:
                break
        return actions

    # AI 请求把对象发送到表格：默认替换表格内容，append=True 时追加
    def _on_ai_set_table_objects(self, object_ids: list, append: bool):
        resolved = []
        seen: set[str] = set()
        missing = 0
        for object_id in object_ids:
            if object_id in seen:
                continue
            seen.add(object_id)
            info = waapi_utils.get_full_info_from_obj_id(object_id)
            if info.is_valid:
                resolved.append(info)
            else:
                missing += 1
        if not resolved:
            Logger().warning("AI 要发送到表格的对象都无法解析，已跳过")
            return
        if append:
            existing = {obj.id for obj in gv.active_objects}
            gv.active_objects.extend(obj for obj in resolved if obj.id not in existing)
            action = "追加"
        else:
            gv.active_objects = resolved
            action = "替换"
        suffix = f"，{missing} 个对象无法解析" if missing else ""
        Logger().info(f"AI 已把 {len(resolved)} 个对象{action}为表格内容{suffix}")
        self.reset_filter(False)
        self.show_obj_list()
        self._object_history_reset_with_current()

    # AI 修改过对象后重建 gv.active_objects 并刷新表格
    def _on_ai_objects_refreshed(self, refreshed_objects: list, processed_ids: list[str]):
        replacement = {obj.id: obj for obj in refreshed_objects}
        processed = set(processed_ids)
        rebuilt = []
        dropped = 0
        for obj in gv.active_objects:
            if obj.id in replacement:
                rebuilt.append(replacement[obj.id])
            elif obj.id not in processed:
                # 隐藏行未交给 AI 处理，保持原样
                rebuilt.append(obj)
            else:
                # 交给 AI 处理后已无法解析（被删除或类型转换），从列表移除
                dropped += 1
        gv.active_objects = rebuilt
        if dropped:
            Logger().info(f"AI 处理后有 {dropped} 个对象已不存在（被删除或转换），已从表格移除")
        else:
            Logger().info("AI 已修改对象，正在刷新表格…")
        self.show_obj_list()

    # 初始化表格视图模式下拉框（选项与列定义见 wwise_table_headers / WwiseTableDisplayMode）
    def _setup_table_display_mode_combo(self):
        self.cbbTableDisplayMode.clear()
        self.cbbTableDisplayMode.addItems(list(TABLE_DISPLAY_MODE_LABELS))
        self.cbbTableDisplayMode.blockSignals(True)
        self.cbbTableDisplayMode.setCurrentIndex(self.table.display_mode.value)
        self.cbbTableDisplayMode.blockSignals(False)
        self.cbbTableDisplayMode.currentIndexChanged.connect(self.on_table_display_mode_changed)

    # 类型下拉框的可选项：动态取自 WwiseObjectType 的所有值（筛选与高级查找共用）
    def get_filter_type_options(self) -> list[str]:
        return [member.value for member in sorted(WwiseObjectType, key=lambda item: item.value)]

    # 类型筛选下拉框：可复选，一个都没勾时显示「全部类型」（即不按类型筛选）
    def _setup_type_filter_combo(self):
        self.cbbFilterType.set_options(self.get_filter_type_options(), all_text='全部类型')

    # 绑定「极速模式」开关：默认勾选，只加载基础属性与启用状态
    def _setup_turbo_mode_checkbox(self):
        self.table.light_mode = self.cbxTurboMode.isChecked()
        self.cbxTurboMode.toggled.connect(self._on_turbo_mode_toggled)

    # 打开工程规范设置窗口
    def open_project_settings_dialog(self):
        self.open_tool_window(
            "设置",
            lambda: ProjectSettingsDialog(
                on_ai_saved=self._reload_ai_model_from_settings,
                on_theme_applied=self.apply_app_theme,
            ),
        )
        self.update_convention_action_states()

    # 工具窗口统一入口：记录打开/关闭，便于从日志还原用户操作路径
    def open_tool_window(self, name: str, builder: Callable):
        # 上一个批处理没跑完时不打开新工具窗口，避免两个批处理同时改工程；
        # AI 助手自己的 GUI 任务（点窗口里的按钮/打开窗口）要放行
        if self.is_busy() and not getattr(self, "_ai_gui_job_active", False):
            Logger().warning(self.busy_message(f"打开{name}"))
            return
        Logger().debug(f"打开工具窗口：{name}")
        window = builder()
        window.show()
        window.exec()
        Logger().debug(f"关闭工具窗口：{name}")
        from libraries.base_dialog import bring_to_foreground
        bring_to_foreground(self)

    # 是否有任务正在运行（工具批处理或 AI 任务）：同一时间只允许一个
    def is_busy(self) -> bool:
        ai_worker = getattr(self, "_ai_worker", None)
        return batch_processor.is_busy() or bool(ai_worker and ai_worker.isRunning())

    # 统一的「有任务正在运行」提示
    def busy_message(self, action: str = "") -> str:
        ai_worker = getattr(self, "_ai_worker", None)
        if ai_worker and ai_worker.isRunning():
            prefix = f"「{action}」未执行：" if action else ""
            return f"{prefix}AI 任务正在运行，请等它结束后再试"
        return batch_processor.busy_message(action)

    # 按工程规范开关刷新菜单项可用状态
    def update_convention_action_states(self):
        # 使用类型缩写依赖缩写规范；自动设置颜色依赖颜色规范；自动添加备注依赖互为备注开关
        self.actUseAcronym.setEnabled(project_conventions.is_acronym_enabled())
        self.actAutoSetColor.setEnabled(project_conventions.is_color_enabled())
        self.actAutoAddNotes.setEnabled(project_conventions.use_event_ref_notes())

    # 应用 qt_material 主题：重建样式表并立即刷新到整个应用
    def apply_app_theme(self, theme: str):
        set_log_theme(theme)
        stylesheet = build_stylesheet(theme=theme, template=path_utils.get_resource_path("material.css"))
        self.style_sheet = stylesheet
        app = QApplication.instance()
        if app:
            app.setStyleSheet(stylesheet)
        self.set_widget_style(self.lblWwiseConnection, self.lblWwiseConnection.property("class") or "warning")

    # 设置窗口保存 AI 模型后，同步主窗口下拉框为配置值
    def _reload_ai_model_from_settings(self):
        model = user_config.get_ai_model()
        if not model:
            return
        if self.cbbAiModel.findText(model) < 0:
            self.cbbAiModel.addItem(model)
        self.cbbAiModel.setCurrentText(model)

    # 打开帮助文档：链接统一维护在 user_config.json 的 Documentation，未配置时回退内置常量
    def open_help_documentation(self):
        url = (
                user_config.get_documentation_url()
                or DOCUMENTATION_URL
        )
        if not url:
            Logger().warning("未配置帮助文档链接，请在 user_config.json 的 Documentation 字段中填写")
            return
        webbrowser.open(url)

    # 极速模式勾选切换：勾选时快速查找完整列表；取消勾选进入完整模式，对当前可见对象读取全部属性
    def _on_turbo_mode_toggled(self, checked: bool):
        if self._restoring_history:
            return
        if checked:
            # 若完整模式下没有切换过对象列表，则恢复进入完整模式前的完整列表以便继续查找
            if (self._full_mode_entry_ids is not None
                    and self._object_id_sequence(gv.active_objects) == self._full_mode_entry_ids):
                gv.active_objects = self._full_mode_origin
            self._full_mode_origin = None
            self._full_mode_entry_ids = None
        else:
            self._full_mode_origin = self._clone_object_list(gv.active_objects)
            # 完整模式只针对查找后剩余的可见对象
            visible = self.get_visible_objects()
            self._full_mode_entry_ids = self._object_id_sequence(visible)
            gv.active_objects = visible
        self.table.light_mode = checked
        self.show_obj_list()

    @staticmethod
    def _object_id_sequence(objs: list) -> tuple:
        return tuple(obj.id for obj in objs)

    # 切换表格显示模式并重新应用筛选
    def on_table_display_mode_changed(self, index: int):
        if index < 0:
            return
        # 极速模式仅服务于通用视图：切到设计/集成视图时自动关闭极速模式
        if index != WwiseTableDisplayMode.General.value and self.cbxTurboMode.isChecked():
            self.cbxTurboMode.blockSignals(True)
            self.cbxTurboMode.setChecked(False)
            self.cbxTurboMode.blockSignals(False)
            self.table.light_mode = False
        self.table.set_display_mode(index)
        self.apply_table_filter()

    # 切换对象类型筛选时立即刷新表格（与「应用筛选」一致，并记入对象列表历史）
    def _on_filter_type_changed(self):
        if self._restoring_history:
            return
        self.apply_table_filter(record_history=True)

    # 点击「筛选」按钮后应用关键字筛选并记入历史
    def apply_keyword_filter(self):
        if self._restoring_history:
            return
        self.apply_table_filter(record_history=True)

    # 区分大小写变更时重新筛选并记入历史
    def _on_case_sensitive_changed(self, _checked: bool):
        if self._restoring_history:
            return
        self.apply_table_filter(record_history=True)

    # 「仅显示启用对象」变更时重新筛选并记入历史
    def _on_only_included_toggled(self, _checked: bool):
        if self._restoring_history:
            return
        self.apply_table_filter(record_history=True)

    # 「启用」列写入 Wwise 后，若正在按启用筛选则刷新行可见性
    def _on_wwise_inclusion_cell_changed(self, row: int):
        if 0 <= row < len(self.table.data):
            row_data = self.table.data[row]
            self.table._inclusion_cache.clear()
            self.table._properties_by_id.setdefault(row_data.id, {})['Inclusion'] = row_data[INCLUSION_COL]
        if self.cbxOnlyIncludedEnabled.isChecked():
            self.apply_table_filter(record_history=False)

    # 绑定菜单、工具栏与按钮的信号槽
    def setup_triggers(self):
        self._setup_table_display_mode_combo()
        self._setup_type_filter_combo()
        self._setup_turbo_mode_checkbox()
        # 日志绑定
        self.log_line_received.connect(self._append_log_line)
        self.wwise_connection_lost.connect(self._on_wwise_connection_lost)
        self.wwise_connected.connect(self._on_wwise_auto_connected)
        # 日志窗口只保留最近若干行，避免长时间运行后文档无限增长
        self.txeOutputLogs.document().setMaximumBlockCount(self.LOG_WINDOW_MAX_LINES)
        Logger().set_log_window_stream(self.add_log)
        Logger().set_status_bar_stream(lambda text: self.statusbar.showMessage(text))
        # 所有按键
        self.actReconnectWwise.triggered.connect(self.check_wwise_connection)
        self.actConnectProfiler.triggered.connect(self.open_remote_connect_dialog)
        self.actProfilerAnalysis.triggered.connect(self.open_profiler_analysis_window)
        self.btnGetSelectedObjects.clicked.connect(self.get_selected_objects)
        self.btnSelectInWwise.clicked.connect(self.select_table_objects_in_wwise)
        self.btnClearTable.clicked.connect(self.clear_object_list)
        self.cbxTableSelectAll.toggled.connect(self.select_all_rows)
        self.btnMultiEditor.clicked.connect(self.open_in_multi_editor)
        self.btnBatchRename.clicked.connect(self.open_in_batch_rename)
        self.btnFindParent.clicked.connect(self.find_parent)
        self.btnFindChildren.clicked.connect(self.find_children)
        self.btnFindReferences.clicked.connect(self.find_references)
        self.btnAdvancedFind.clicked.connect(self.open_advanced_find_dialog)
        self.cbxRecursiveFind.toggled.connect(self._on_find_option_toggled)
        self.cbxKeepSelf.toggled.connect(self._on_find_option_toggled)
        self.cbxCaseSensitive.toggled.connect(self._on_case_sensitive_changed)
        self.cbxOnlyIncludedEnabled.toggled.connect(self._on_only_included_toggled)
        self.cbbFilterType.selectionChanged.connect(self._on_filter_type_changed)
        self.btnApplyFilter.clicked.connect(self.apply_keyword_filter)
        self.btnAdvancedFilter.clicked.connect(self.open_advanced_filter_dialog)
        self.btnObjectHistoryBack.clicked.connect(self.object_history_back)
        self.tblWwiseObjects.doubleClicked.connect(self.show_object_in_wwise)
        self.btnObjectHistoryForward.clicked.connect(self.object_history_forward)
        # 文件菜单
        self.actImportObjectList.triggered.connect(self.import_object_list)
        self.actExportObjectList.triggered.connect(self.export_object_list)
        self.actDumpObjectProperties.triggered.connect(self.dump_all_properties)
        self.actDumpObjectNotes.triggered.connect(self.dump_all_notes)
        self.actImportObjectNotes.triggered.connect(self.import_notes)
        self.actProjectSettings.triggered.connect(self.open_project_settings_dialog)
        # 编辑菜单
        self.actUndo.triggered.connect(self.undo_last_group)
        self.actRedo.triggered.connect(self.redo_last_group)

        self.setup_batch_processor(self.actDeleteObjects, lambda index, obj: waapi_utils.delete_object(obj), expand=False)
        # 通用菜单（改变类型为仅表格类型列右键）
        self.setup_batch_processor(self.actCreateWorkUnit, lambda index, obj: common_utils.create_parent(obj, WwiseObjectType.WorkUnit), expand=False)
        self.setup_batch_processor(
            self.actCreateActorMixer,
            lambda index, obj: common_utils.create_parent(
                obj, WwiseObjectType(wwise_compat.default_property_container_type())
            ),
            expand=False,
        )
        self.setup_batch_processor(self.actCreateVirtualFolder, lambda index, obj: common_utils.create_parent(obj, WwiseObjectType.Folder), expand=False)
        self.setup_batch_processor(self.actCreateBlendContainer, lambda index, obj: common_utils.create_parent(obj, WwiseObjectType.BlendContainer), expand=False)
        self.setup_batch_processor(self.actCreateRandomSequenceContainer, lambda index, obj: common_utils.create_parent(obj, WwiseObjectType.RandomContainer), expand=False)
        self.setup_batch_processor(self.actCreateSwitchContainer, lambda index, obj: common_utils.create_parent(obj, WwiseObjectType.SwitchContainer), expand=False)
        # 通用菜单：改变类型（改完会回填两个类型共有的属性，表格行按路径刷新）
        for action, target_type in (
            (self.actConvertToActorMixer, lambda: WwiseObjectType(wwise_compat.default_property_container_type())),
            (self.actConvertToBlendContainer, WwiseObjectType.BlendContainer),
            (self.actConvertToRandomContainer, WwiseObjectType.RandomContainer),
            (self.actConvertToSwitchContainer, WwiseObjectType.SwitchContainer),
            (self.actConvertToVirtualFolder, WwiseObjectType.Folder),
            (self.actConvertToWorkUnit, WwiseObjectType.WorkUnit),
        ):
            action.triggered.connect(
                partial(self._on_convert_action_triggered, target_type, action.text())
            )

        self.setup_batch_processor(self.actMoveToSelection, lambda index, obj: common_utils.move_to_selection(obj), expand=False)
        self.setup_batch_processor(self.actCopyFromSelection, lambda index, obj: common_utils.copy_from_selection(obj), expand=False)

        self.setup_batch_processor(self.actChangeToLowerCase, lambda index, obj: common_utils.rename_to_lower_case(obj))
        self.setup_batch_processor(self.actChangeToTitleCase, lambda index, obj: common_utils.rename_to_title_case(obj))
        self.setup_batch_processor(self.actChangeToUpperCase, lambda index, obj: common_utils.rename_to_upper_case(obj))
        self.setup_batch_processor(self.actRenameToShort, lambda index, obj: common_utils.rename_to_short_name(obj))
        self.setup_batch_processor(self.actRenameToFull, lambda index, obj: common_utils.rename_to_full_name(obj))
        self.setup_batch_processor(self.actRemovePrefix, lambda index, obj: common_utils.remove_name_prefix(obj))
        self.setup_batch_processor(self.actRemoveSuffix, lambda index, obj: common_utils.remove_name_suffix(obj))
        self.setup_batch_processor(self.actUseAcronym, lambda index, obj: common_utils.rename_with_acronym(obj))
        self.setup_batch_processor(self.actAutoSetColor, lambda index, obj: common_utils.update_object_colors(obj))
        self.setup_batch_processor(self.actAutoAddNotes, lambda index, obj: common_utils.update_reference_notes(obj))
        self.setup_batch_processor(self.actSplitUnderScore, lambda index, obj: common_utils.split_underscore_to_folder(obj))

        self.actReplaceByTemplate.triggered.connect(self.open_template_replace_window)
        self.actRenameByDataTable.triggered.connect(self.open_table_rename_window)
        # 源文件菜单
        self.actTrimAudioSilence.triggered.connect(self.open_audio_silence_trimmer_window)
        self.actSyncTrim.triggered.connect(self.open_sync_trim_window)
        self.actLoudnessAdjustment.triggered.connect(self.open_loudness_adjustment_window)
        self.actAutoCompressionSettings.triggered.connect(self.open_auto_compression_settings_window)
        self.actMultiLanguageCompare.triggered.connect(self.open_multi_language_compare_window)
        self.setup_batch_processor(self.actApplyEditsToOriginal, lambda index, obj: audio_source_utils.apply_source_edits(obj), WwiseObjectType.AudioSource)
        self.setup_batch_processor(self.actResetSourceEdits, lambda index, obj: audio_source_utils.reset_source_editor(obj), WwiseObjectType.AudioSource)
        self.setup_batch_processor(self.actRenameOriginalToWwise, lambda index, obj: audio_source_utils.rename_original_to_wwise(obj), WwiseObjectType.Sound)
        self.setup_batch_processor(self.actAutoImport, lambda index, obj: audio_source_utils.auto_import_by_path(obj), WwiseObjectType.Sound)
        self.setup_batch_processor(self.actTidyOriginalFolders, lambda index, obj: audio_source_utils.tidy_original_folders(obj), WwiseObjectType.Sound)
        self.actDeleteUnusedAKDFiles.triggered.connect(audio_source_utils.delete_unused_akd_files)
        # 本地化菜单
        self.actFillMissingResources.triggered.connect(self.open_fill_missing_resources_window)
        # 语言范围由 localize_languages 按高级筛选处理，采集目标时忽略语言筛选
        self.setup_batch_processor(self.actLocalizeLanguages, lambda index, obj: localization_utils.localize_languages(obj), WwiseObjectType.Sound, ignore_language_filter=True)
        # 转为 Voice / Sound：参考语言与 IsVoice 的处理在 localization_utils 内完成
        self.setup_batch_processor(self.actConvertToVoice, lambda index, obj: localization_utils.convert_to_voice(obj), WwiseObjectType.Sound, ignore_language_filter=True)
        self.setup_batch_processor(self.actConvertToSound, lambda index, obj: localization_utils.convert_to_sound(obj), WwiseObjectType.Sound, ignore_language_filter=True)
        # 混音菜单
        self.setup_batch_processor(self.actDownMixFader, lambda index, obj: mixing_utils.down_mix_fader(obj))
        self.setup_batch_processor(self.actVolumeToGain, lambda index, obj: mixing_utils.volume_to_gain(obj))
        self.setup_batch_processor(self.actEnableEffectRender, lambda index, obj: mixing_utils.set_effect_slot_property(obj, 'Render', True))
        self.setup_batch_processor(self.actDisableEffectRender, lambda index, obj: mixing_utils.set_effect_slot_property(obj, 'Render', False))
        self.setup_batch_processor(self.actEnableEffectBypass, lambda index, obj: mixing_utils.set_effect_slot_property(obj, 'Bypass', True))
        self.setup_batch_processor(self.actDisableEffectBypass, lambda index, obj: mixing_utils.set_effect_slot_property(obj, 'Bypass', False))
        # Container菜单
        self.setup_batch_processor(self.actBreakContainer, lambda index, obj: container_utils.break_container(obj), expand=False)
        self.setup_batch_processor(self.actReplaceParent, lambda index, obj: container_utils.replace_parent(obj), expand=False)
        self.setup_batch_processor(self.actAssignSwitchMappings, lambda index, obj: container_utils.auto_assign_switch_mappings(obj), WwiseObjectType.SwitchContainer)
        self.setup_batch_processor(self.actRemoveSwitchMappings, lambda index, obj: waapi_utils.remove_switch_mappings(obj), WwiseObjectType.SwitchContainer)
        self.setup_batch_processor(self.actAssignToGenericPath, lambda index, obj: container_utils.assign_to_generic_path(obj), WwiseObjectType.SwitchContainer)
        self.setup_batch_processor(self.actSplitTo1P3P, lambda index, obj: container_utils.split_by_net_role(obj, False, True), expand=False)
        self.setup_batch_processor(self.actSplitTo1P2P3P, lambda index, obj: container_utils.split_by_net_role(obj, True, True), expand=False)
        self.setup_batch_processor(self.actSplitTo1P2P, lambda index, obj: container_utils.split_by_net_role(obj, True, False), expand=False)
        self.setup_batch_processor(self.actGroupAsRandom, lambda index, obj: container_utils.group_as_random(obj), WwiseObjectType.Sound)
        self.setup_batch_processor(self.actRenameRandomChildren, lambda index, obj: container_utils.rename_random_children(obj), WwiseObjectType.RandomContainer)
        self.actOptimizeRandomCount.triggered.connect(self.open_optimize_random_count_window)
        # Event菜单
        self.setup_batch_processor(self.actCreatePlayEvent, lambda index, obj: event_utils.create_play_event(obj), (
            WwiseObjectType.Sound, WwiseObjectType.RandomContainer, WwiseObjectType.BlendContainer,
            WwiseObjectType.SwitchContainer, WwiseObjectType.MusicPlaylistContainer,
            WwiseObjectType.MusicSwitchContainer, WwiseObjectType.MusicSegment,
        ))
        self.setup_batch_processor(self.actRenameEventByTarget, lambda index, obj: event_utils.rename_event_by_target(obj), WwiseObjectType.Event)
        self.actExportAllEvents.triggered.connect(event_utils.export_all_events)
        # SoundBank菜单
        self.setup_batch_processor(self.actCreateSoundBank, lambda index, obj: soundbank_utils.create_bank_for_object(obj), expand=False)
        self.setup_batch_processor(self.actClearInclusions, lambda index, obj: waapi_utils.clear_bank_inclusions(obj), WwiseObjectType.SoundBank)
        self.setup_batch_processor(self.actIncludeMediaOnly, lambda index, obj: soundbank_utils.set_inclusion_type(obj, ['media']), WwiseObjectType.SoundBank)
        self.setup_batch_processor(self.actIncludeEventsAndStructures, lambda index, obj: soundbank_utils.set_inclusion_type(obj, ['events', 'structures']), WwiseObjectType.SoundBank)
        self.setup_batch_processor(self.actIncludeAll, lambda index, obj: soundbank_utils.set_inclusion_type(obj, ['events', 'structures', 'media']), WwiseObjectType.SoundBank)
        self.actAddToSelectedBank.triggered.connect(self.add_to_selected_bank)

        self.actBankAssignmentMatrix.triggered.connect(self.open_bank_assignment_matrix_window)
        self.actGenerateEventBankMap.triggered.connect(soundbank_utils.generate_event_bank_map)
        # 统计菜单
        self.actCalculateMediaSize.triggered.connect(self.calculate_media_size)
        self.actMediaDuplicate.triggered.connect(self.open_media_duplicate_window)
        self.actEventMediaStats.triggered.connect(self.open_event_media_stats_window)
        self.actWemFormatStats.triggered.connect(self.open_wem_format_stats_window)
        self.actPropertyQuery.triggered.connect(self.open_property_query_dialog)
        # GameSync菜单
        self.actCopyRtpcFromSelection.triggered.connect(self.copy_rtpc_from_selection)
        # 导入菜单
        self.actImportWorkUnit.triggered.connect(self.import_from_work_unit)
        self.actImportFMODEvent.triggered.connect(migration_utils.import_fmod_events)
        self.actImportFMODPreset.triggered.connect(migration_utils.import_fmod_presets)
        # 其他菜单
        self.actHelpDoc.triggered.connect(self.open_help_documentation)
        self.actProjectValidation.triggered.connect(self.open_project_validation_window)        

        self.table.model.inclusion_updated.connect(self._on_wwise_inclusion_cell_changed)
        # AI 助手输入栏
        self.btnAiSend.clicked.connect(self._on_ai_send)
        self.btnAiStop.clicked.connect(self._on_ai_stop)
        self.btnClearLog.clicked.connect(self.clear_log_window)
        self.ledAiPrompt.returnPressed.connect(self._on_ai_send)
        # 用户选择/输入模型后立即持久化到 user_config.json，避免每次启动回到第一个
        self.cbbAiModel.activated.connect(lambda _index: self._persist_ai_model())
        line_edit = self.cbbAiModel.lineEdit()
        if line_edit is not None:
            line_edit.editingFinished.connect(self._persist_ai_model)

    # 连接批处理器到操作（processor 签名为 (index, obj)，与 batch_processor.create_async 一致）
    def setup_batch_processor(self, action, obj_func: Callable, target_types=None, expand: bool = None, ignore_language_filter: bool = False):
        def proc(index, obj):
            obj_func(index, obj)
            return True

        def run_tool():
            # 同一时间只允许一个批处理：上一个工具没跑完就不允许再开新任务
            if self.is_busy():
                Logger().warning(self.busy_message(action.text()))
                return
            objects = self.collect_tool_targets(target_types, expand, ignore_language_filter)
            if not objects:
                Logger().warning(f"「{action.text()}」没有可处理的对象")
                return
            # 一次工具执行记为一个撤销组，名字用于「撤销/重做」菜单项显示具体操作
            self.add_undo_group_name(action.text())
            Logger().info(f"执行工具「{action.text()}」：{len(objects)} 个目标对象")
            Logger().trace(f"{action.text()} 目标对象：" + "；".join(batch_processor.BatchProcessor.object_label(obj)
                                                                for obj in objects), console=False)
            batch_processor.create_async(objects, proc, action.text(), "name", undo_group=action.text())

        action.triggered.connect(run_tool)

    # 记录一次工具撤销组名；新操作会丢弃重做分支，与撤销栈行为一致
    def add_undo_group_name(self, name: str):
        del self._undo_group_names[self._undo_group_position:]
        self._undo_group_names.append(name)
        if len(self._undo_group_names) > UNDO_GROUP_NAME_LIMIT:
            del self._undo_group_names[0]
        self._undo_group_position = len(self._undo_group_names)
        self.update_undo_action_texts()

    # 顶部菜单「改变类型为」：把表格当前可见对象整体改为指定类型
    # 改类型前后的属性搬运在 common_utils.convert_to_type 里完成，表格行在批量结束后按路径刷新
    def _on_convert_action_triggered(self, target_type: WwiseObjectType, action_name: str, _checked: bool = False):
        if callable(target_type):
            target_type = target_type()
        self.change_table_objects_type(target_type, action_name)

    def change_table_objects_type(self, target_type: WwiseObjectType, action_name: str = ""):
        title = f"改变类型为 {action_name}" if action_name else "改变类型"
        if self.is_busy():
            Logger().warning(self.busy_message(title))
            return
        objects = self.get_visible_objects()
        if not objects:
            Logger().warning("表格为空，暂无可改变类型的对象")
            return
        self.add_undo_group_name(title)
        Logger().info(f"执行工具「{title}」：{len(objects)} 个目标对象")
        self.table.convert_visible_rows_to_type(target_type, title)

    # 按当前指针刷新「撤销/重做」菜单项文案（指针处没有对应组时显示纯动作名）
    def update_undo_action_texts(self):
        undo_name = self._undo_group_names[self._undo_group_position - 1] if self._undo_group_position > 0 else ""
        redo_name = (self._undo_group_names[self._undo_group_position]
                     if self._undo_group_position < len(self._undo_group_names) else "")
        self.actUndo.setText(f"撤销 {undo_name}".strip())
        self.actRedo.setText(f"重做 {redo_name}".strip())

    # 撤销上一个工具撤销组
    def undo_last_group(self):
        if waapi_utils.undo() and self._undo_group_position > 0:
            self._undo_group_position -= 1
        self.update_undo_action_texts()

    # 重做下一个工具撤销组
    def redo_last_group(self):
        if waapi_utils.redo() and self._undo_group_position < len(self._undo_group_names):
            self._undo_group_position += 1
        self.update_undo_action_texts()

    # 重置筛选
    def reset_filter(self, apply_filter: bool = True):
        self._restoring_history = True
        try:
            self.ledFilterKeyword.setText("")
            self.cbbFilterType.clear_checked()
            self.cbxCaseSensitive.setChecked(False)
            self.cbxOnlyIncludedEnabled.setChecked(False)
        finally:
            self._restoring_history = False
        if apply_filter:
            self.apply_table_filter()

    # 设置按钮的颜色
    def set_widget_style(self, widget, style: str):
        widget.setProperty("class", style)
        widget.setStyleSheet(self.style_sheet)

    # 检查WAAPI连接状态
    def open_remote_connect_dialog(self):
        from tools.profiler.remote_connect_dialog import RemoteConnectDialog
        dialog = RemoteConnectDialog(self)
        dialog.exec()

    def open_profiler_analysis_window(self):
        from tools.profiler.profiler_analysis_window import ProfilerAnalysisWindow
        self.open_tool_window("Profiler分析", lambda: ProfilerAnalysisWindow(self))

    def check_wwise_connection(self):
        # 连接（可能是重新连接、切了工程）前清掉工程级缓存，保证读到当前工程
        project_utils.clear_project_cache()
        try:
            Logger().debug("正在尝试连接Wwise...")
            client = WAAPIClient()
            if client.is_connected():
                self._subscribe_wwise_close(client)
                self.on_wwise_connection_changed(True)
                project_path = project_utils.get_project_path()
                if project_path:
                    version = project_utils.get_project_version()
                    self.lblWwiseConnection.setText(f'已连接到Wwise{version}')
                    if version and version < 2021:
                        Logger().warning(f'Wwise {version} 低于本工具最低支持版本 2021，部分功能可能不可用')
                    Logger().info(f"Wwise 已连接：{project_path}（版本 {version}）")
                else:
                    Logger().error(f"Wwise未连接，请打开Wwise工程后重试")
                project_conventions.init()
                # 工程目录里可能放着该工程自己的用户配置，连接后重新解析一次
                user_config.reload_config()
        except CannotConnectToWaapiException:
            Logger().warning("无法连接到Wwise，请确认Wwise工程已打开！")
            self.on_wwise_connection_changed(False)

    # 订阅 Wwise 工程关闭事件：同一连接只订阅一次，回调线程里只发信号，不碰界面
    def _subscribe_wwise_close(self, client) -> None:
        if self._wwise_close_handler is not None:
            return
        try:
            self._wwise_close_handler = client.client.subscribe(
                'ak.wwise.core.project.postClosed', lambda: self.wwise_connection_lost.emit())
        except Exception as e:
            Logger().warning(f"订阅 Wwise 工程关闭事件失败：{e}")

    # GUI 线程里处理 Wwise 关闭事件：只更新连接状态，工具本身继续运行
    def _on_wwise_connection_lost(self):
        Logger().warning("Wwise 工程已关闭，工具将保持运行；重新打开工程后可点击「重连Wwise」")
        # 工程已关闭、连接已失效：不做优雅断开，避免等待 WAMP GOODBYE 阻塞界面
        self.on_wwise_connection_changed(False, graceful=False)

    # GUI 线程里处理自动连接成功事件：更新主窗口连接状态并记录日志
    def _on_wwise_auto_connected(self):
        if self._wwise_connected:
            return
        client = WAAPIClient.get_existing()
        if client is None or not client.is_connected():
            return
        self._subscribe_wwise_close(client)
        self.on_wwise_connection_changed(True)
        project_path = project_utils.get_project_path()
        if project_path:
            version = project_utils.get_project_version()
            self.lblWwiseConnection.setText(f'已连接到Wwise{version}')
            if version and version < 2021:
                Logger().warning(f'Wwise {version} 低于本工具最低支持版本 2021，部分功能可能不可用')
            Logger().info(f"Wwise 已自动连接：{project_path}（版本 {version}）")
        else:
            Logger().info("Wwise 已自动连接")
        project_conventions.init()
        user_config.reload_config()

    # 当Wwise连接状态改变时更新
    def on_wwise_connection_changed(self, connected: bool, graceful: bool = True):
        self._wwise_connected = connected
        self.lblWwiseConnection.setText("Wwise工程已连接" if connected else "Wwise工程未连接")
        self.set_widget_style(self.lblWwiseConnection, "success" if connected else "warning")
        if not connected:
            # 连接已失效，旧订阅随连接一起销毁，下次连接需要重新订阅
            self._wwise_close_handler = None
            waapi_utils.close_client(graceful=graceful)

    # 获取Wwise中选中的对象
    def get_selected_objects(self):
        self.__eventFilterBase = None
        self.__languageFilterBase = None
        gv.active_objects = waapi_utils.get_selected_objects()
        # 获取新选中对象只负责载入并展示，不执行任何筛选
        self.reset_filter(False)
        self.table.refresh_table(True)
        self._object_history_reset_with_current()

    # 由 Wwise 右键菜单（--from-wwise）启动时：读取 Wwise 当前选中的对象载入列表
    def load_current_wwise_selection(self):
        try:
            if not WAAPIClient().is_connected():
                Logger().warning("无法连接到Wwise，请确认Wwise工程已打开且已启用Authoring API")
                return
        except CannotConnectToWaapiException:
            Logger().warning("无法连接到Wwise，请确认Wwise工程已打开且已启用Authoring API")
            return
        self.get_selected_objects()

    # 菜单启动与单实例转发共用的载入逻辑：优先用传入的 GUID，没有则读 Wwise 当前选中
    def load_objects_by_request(self, object_ids: list[str], from_wwise: bool):
        if object_ids:
            self.load_external_objects(object_ids)
        elif from_wwise:
            self.load_current_wwise_selection()

    # 已运行实例收到其它进程转发的对象：载入表格并把窗口提到前台
    def apply_single_instance_payload(self, payload: str):
        data = single_instance.decode_payload(payload)
        if data is None:
            Logger().warning(f"忽略无法解析的单实例消息：{payload[:200]}")
            return
        object_ids = [str(item) for item in data.get("object_ids") or []]
        self.load_objects_by_request(object_ids, bool(data.get("from_wwise")))
        self._bring_to_front()

    # 把主窗口从最小化恢复并激活到前台
    def _bring_to_front(self):
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    # 接收 Wwise 右键菜单（Open in WAAPI Tools）传入的对象 GUID 并载入列表
    def load_external_objects(self, object_ids: list[str]):
        if not object_ids:
            return
        try:
            if not WAAPIClient().is_connected():
                Logger().warning("无法连接到Wwise，请确认Wwise工程已打开且已启用Authoring API")
                return
        except CannotConnectToWaapiException:
            Logger().warning("无法连接到Wwise，请确认Wwise工程已打开且已启用Authoring API")
            return
        normalized_ids = [self._normalize_wwise_object_id(raw_id) for raw_id in object_ids]
        # 一次批量查询取回全部对象，避免上千个对象时逐个调用把界面卡住
        fetched = {str(obj.id).upper(): obj for obj in waapi_utils.get_objects_by_ids(normalized_ids) if obj.is_valid}
        objects = []
        for raw_id, normalized_id in zip(object_ids, normalized_ids):
            obj = fetched.get(normalized_id.upper())
            if obj is None:
                Logger().debug(f"无法解析Wwise对象ID，已跳过：{raw_id}")
            else:
                objects.append(obj)
        if not objects:
            Logger().warning("Wwise右键传入的对象均无法在工程中解析，请确认已打开正确的Wwise工程")
            return
        gv.active_objects = objects
        self.reset_filter(False)
        self.table.refresh_table(True)
        self.apply_table_filter()
        self._object_history_reset_with_current()
        Logger().info(f"已从Wwise右键菜单载入 {len(objects)} 个对象")

    # Wwise 菜单宏 ${id} 传入的 GUID 可能带引号或缺少花括号，统一成 WAQL 需要的 "{guid}" 形式
    @staticmethod
    def _normalize_wwise_object_id(raw_id) -> str:
        value = str(raw_id).strip().strip('"').strip()
        is_bare_guid = len(value) == 36 and value.count("-") == 4 and "\\" not in value
        if is_bare_guid and not value.startswith("{"):
            return "{" + value + "}"
        return value

    # 拷贝 WwiseObject 列表（字典级拷贝）
    @staticmethod
    def _clone_object_list(objs: list[WwiseObject]) -> list[WwiseObject]:
        return [WwiseObject(dict(o.wwise_dict) if o.wwise_dict else {}) for o in objs]

    # 采集当前活动对象与筛选控件状态为快照
    def _capture_object_list_snapshot(self) -> tuple:
        return (
            self._clone_object_list(gv.active_objects),
            self.ledFilterKeyword.text(),
            tuple(self.cbbFilterType.checked_options()),
            self.cbxCaseSensitive.isChecked(),
            self.cbxOnlyIncludedEnabled.isChecked(),
        )

    # 比较两快照是否等价（对象 id 序列与筛选条件）
    @staticmethod
    def _snapshots_equal(a: tuple, b: tuple) -> bool:
        oa, kwa, ta, ca, oi_a = a
        ob, kwb, tb, cb, oi_b = b
        if kwa != kwb or ta != tb or ca != cb or oi_a != oi_b:
            return False
        if len(oa) != len(ob):
            return False
        return tuple(x.id for x in oa) == tuple(x.id for x in ob)

    # 清空前进分支并以当前界面状态作为唯一历史项（获取选中时调用）
    def _object_history_reset_with_current(self):
        self._object_history = [self._capture_object_list_snapshot()]
        self._history_index = 0
        self._update_history_buttons()

    # 当前与上一状态不同时追加快照，并丢弃原“前进”栈
    def _history_append_current_if_changed(self):
        snap = self._capture_object_list_snapshot()
        if self._object_history and self._snapshots_equal(snap, self._object_history[self._history_index]):
            return
        self._object_history = self._object_history[: self._history_index + 1]
        self._object_history.append(snap)
        self._history_index = len(self._object_history) - 1
        self._update_history_buttons()

    # 将界面恢复到指定快照（活动对象 + 筛选 + 刷新表格）
    def _restore_object_list_snapshot(self, snap: tuple):
        self.__eventFilterBase = None
        self.__languageFilterBase = None
        objs, kw, ft, cs, oi = snap
        self._restoring_history = True
        try:
            gv.active_objects = self._clone_object_list(objs)
            self.ledFilterKeyword.setText(kw)
            self.cbbFilterType.set_checked_options(ft)
            self.cbxCaseSensitive.setChecked(cs)
            self.cbxOnlyIncludedEnabled.setChecked(oi)
            self.table.refresh_table(True)
            self.apply_table_filter()
        finally:
            self._restoring_history = False
        self._update_history_buttons()

    # 按历史游标启用或禁用后退、前进按钮
    def _update_history_buttons(self):
        n = len(self._object_history)
        self.btnObjectHistoryBack.setEnabled(self._history_index > 0)
        self.btnObjectHistoryForward.setEnabled(n > 0 and self._history_index < n - 1)

    # 后退到上一对象列表快照
    def object_history_back(self):
        if self._history_index <= 0:
            return
        self._history_index -= 1
        self._restore_object_list_snapshot(self._object_history[self._history_index])

    # 前进到下一对象列表快照
    def object_history_forward(self):
        if self._history_index >= len(self._object_history) - 1:
            return
        self._history_index += 1
        self._restore_object_list_snapshot(self._object_history[self._history_index])

    # 按当前 gv.active_objects 重建表格并应用筛选（旧代码中的 show_obj_list；仍被子窗口调用）
    def show_obj_list(self):
        self.table.refresh_table(True)
        self.apply_table_filter()

    # 清空操作对象列表
    def clear_object_list(self):
        self.__eventFilterBase = None
        self.__languageFilterBase = None
        gv.active_objects = []
        self.table.refresh_table(True)

    # 筛选表格内容
    def apply_table_filter(self, record_history: bool = False, workunit_path_by_source_id: dict = None):
        total_count = self.table.model.rowCount()
        # 表格尚未载入数据（异步填充中）时无需筛选，避免误报 0/0
        if total_count == 0:
            return
        self.table.filter_results(self.ledFilterKeyword.text(), self.cbxCaseSensitive.isChecked())
        checked_types = self.cbbFilterType.checked_options()
        self.table.filter_by_type({WwiseObjectType(name) for name in checked_types} if checked_types else None)
        self.table.filter_inclusion_only(self.cbxOnlyIncludedEnabled.isChecked())
        only_in_use = bool(user_config.get_advanced_filter_settings().get("only_in_use", False))
        if only_in_use and workunit_path_by_source_id is None:
            workunit_path_by_source_id = self.collect_source_workunit_path_by_id()
        self.table.filter_in_use_only(only_in_use, workunit_path_by_source_id)
        # 「查找/筛选只对选中对象生效」：未勾选的行不参与筛选，始终保持显示
        if user_config.get_tool_find_filter_checked_only():
            self.table.show_unchecked_rows()
        # 关键词/类型/启用等筛选全部执行完后，一次性输出筛选结果
        shown_count = sum(
            1
            for row in range(total_count)
            if not self.tblWwiseObjects.isRowHidden(row)
        )
        Logger().query(f"筛选完成，显示{shown_count}/{total_count}条")
        self.calculate_checked_rows()
        if record_history and not self._restoring_history:
            self._history_append_current_if_changed()

    # 「只显示在用资源」：先把相关 WorkUnit 的 ActiveSourceList 异步读进缓存（带进度条），
    # 读完再筛选，避免在界面线程里扫描几十 MB 的 .wwu 造成卡顿
    def apply_in_use_filter(self):
        workunit_path_by_source_id = self.collect_source_workunit_path_by_id()
        paths = list(dict.fromkeys(workunit_path_by_source_id.values()))
        if not paths:
            self.apply_table_filter(True, workunit_path_by_source_id)
            return
        batch_processor.create_async(
            paths,
            lambda index, path: workunit_utils.get_active_source_ids(path),
            '读取在用资源',
            on_finished=lambda: self.apply_table_filter(True, workunit_path_by_source_id),
        )

    # 当前可见的 AudioFileSource 行所属的 WorkUnit 路径
    def collect_source_workunit_path_by_id(self) -> dict[str, str]:
        sources = [
            row_info.wwise_object
            for row_info in self.table.data
            if row_info.type == WwiseObjectType.AudioSource
            and not self.tblWwiseObjects.isRowHidden(row_info.row)
        ]
        properties_by_id = waapi_utils.get_objects_properties(sources, ['workUnit.filePath'])
        paths_by_id = {}
        for source in sources:
            path = properties_by_id.get(source.id, {}).get('workUnit.filePath')
            if path:
                paths_by_id[source.id] = path
        return paths_by_id

    # 统计有多少行选中
    def calculate_checked_rows(self):
        checked = 0
        total = 0
        for row_info in self.table.data:
            if self.tblWwiseObjects.isRowHidden(row_info.row):
                continue
            total += 1
            if row_info[INCLUSION_COL]:
                checked += 1
        Logger().status(f"已选中({checked}/{total})")

    # 全选/取消全选当前可见行的「选中」列
    def select_all_rows(self, checked: bool):
        proxy = self.tblWwiseObjects.model()
        for row in range(proxy.rowCount()):
            if self.tblWwiseObjects.isRowHidden(row):
                continue
            source_row = proxy.mapToSource(proxy.index(row, INCLUSION_COL)).row()
            self.table.model.check_row_inclusion(source_row, checked)
        self.table.model.refresh_column(INCLUSION_COL)
        self.calculate_checked_rows()

    # 获取当前筛选后仍可见的 Wwise 对象
    def get_visible_objects(self) -> list[WwiseObject]:
        return [row_data.wwise_object for row_data in self.table.active_data]

    # 获取当前筛选后仍可见、且勾选了「选中」列的 Wwise 对象
    def get_checked_visible_objects(self) -> list[WwiseObject]:
        return [
            row_data.wwise_object
            for row_data in self.table.get_active_rows(checked=True, visible=True)
        ]

    # 勾选根对象 + 「最近表格行是否勾选」路径映射；用于排除未勾选行的整棵子树
    def get_checked_scope(self) -> tuple[list[WwiseObject], dict]:
        checked_objects = self.get_checked_visible_objects()
        row_checked_by_path = {
            compression_utils.normalized_path(obj.path): True
            for obj in checked_objects if obj.path
        }
        for path in self.get_unchecked_visible_paths():
            row_checked_by_path.setdefault(
                compression_utils.normalized_path(path), False
            )
        return checked_objects, row_checked_by_path

    # 分析类工具没有勾选任何对象时的统一提示
    def warn_no_checked_objects(self, tool_name: str):
        message = (
            '主窗口表格里没有勾选任何对象（表格最左侧的「选中」列）。\n'
            '请先勾选要分析的对象。'
        )
        Logger().warning(message)
        QMessageBox.warning(self, tool_name, message)

    # 打开分析工具前确认勾选范围内存在目标类型对象
    def require_checked_targets(
        self, tool_name: str, target_types=None, expand: bool = None
    ) -> bool:
        targets = self.collect_tool_targets(
            target_types, expand, checked_only=True
        )
        if targets:
            return True
        if not self.get_checked_visible_objects():
            self.warn_no_checked_objects(tool_name)
        else:
            self.warn_no_target_objects(tool_name)
        return False

    # 查找/筛选取范围：勾选「选中」列的行作为目标，未勾选的行原样保留
    # 关闭「查找/筛选只对选中对象生效」时，目标为全部可见对象，保留列表为空
    def resolve_find_scope(self) -> tuple[list[WwiseObject], list[WwiseObject]]:
        visible_objects = self.get_visible_objects()
        checked_ids = self.get_checked_scope_ids()
        if checked_ids is None:
            return list(visible_objects), []
        return (
            [obj for obj in visible_objects if obj.id in checked_ids],
            [obj for obj in visible_objects if obj.id not in checked_ids],
        )

    # 「只对选中对象生效」时返回勾选行的对象 id；关闭时返回 None 表示不限制
    def get_checked_scope_ids(self) -> set[str] | None:
        if not user_config.get_tool_find_filter_checked_only():
            return None
        return {obj.id for obj in self.get_checked_visible_objects()}

    # 查找结果可能与保留行重叠，按对象 id 去重并保持顺序
    @staticmethod
    def dedupe_objects(objects: list[WwiseObject]) -> list[WwiseObject]:
        seen_ids = set()
        result = []
        for obj in objects:
            if obj is None or not obj.id or obj.id in seen_ids:
                continue
            seen_ids.add(obj.id)
            result.append(obj)
        return result

    # 查找类操作没有目标对象时的统一提示
    def warn_no_find_targets(self):
        if user_config.get_tool_find_filter_checked_only():
            Logger().warning('没有勾选任何对象，请先在表格最左侧「选中」列勾选要查找的对象')
        else:
            Logger().warning('表格中没有可查找的对象')

    # 获取当前筛选后仍可见、但没有勾选「选中」列的对象路径：分析类工具要跳过它们及其子树
    def get_unchecked_visible_paths(self) -> list[str]:
        return [
            path for path in (
                row_data.wwise_object.path
                for row_data in self.table.active_data
                if not row_data[INCLUSION_COL]
            ) if path
        ]

    # 获取目标类型对象：按「自动获取子对象」设置决定只取可见行还是先展开子级再筛选
    def get_tool_target_objects(self, target_types) -> list[WwiseObject]:
        return self.collect_tool_targets(target_types)

    # 采集不到目标对象时给出可操作的提示，避免工具窗口打开后一片空白却没有反馈
    def warn_no_target_objects(self, tool_name: str):
        Logger().warning(f'没有找到可用于「{tool_name}」的 AudioSource 对象')
        QMessageBox.warning(
            self,
            tool_name,
            f'没有找到可用于「{tool_name}」的 AudioSource 对象。\n\n'
            '请检查：\n'
            '· 设置里的「工具执行前自动获取子对象」是否被关闭'
            '（关闭时只处理表格中本身就是 AudioSource 的行）\n'
            '· 表格当前的筛选（关键字 / 高级筛选）是否把含音频源的行过滤掉了\n'
            '· 高级筛选中是否开启了「当前语言」，把非当前语言的音频源排除了\n'
            '· 表格里的对象（如 Event、SoundBank、Bus 等）本身不含 AudioSource 子对象',
        )

    # 统一的工具执行前对象采集：按「工具执行前自动获取子对象」决定是否展开子级，
    # 可按目标类型筛选（target_types 为 None 表示不筛类型），并遵循高级筛选的语言设置；
    # ignore_language_filter=True 时跳过语言筛选，改用高级筛选应用前的对象列表
    def collect_tool_targets(self, target_types=None, expand: bool = None, ignore_language_filter: bool = False,
                             checked_only: bool = False) -> list[WwiseObject]:
        if target_types is not None and isinstance(target_types, WwiseObjectType):
            target_types = {target_types}
        elif target_types is not None:
            target_types = set(target_types)
        if expand is None:
            expand = user_config.get_tool_auto_fetch_children()
        # 高级筛选中开启「当前语言」时，只收集当前语言的音频源
        language_filter_active = (
                not ignore_language_filter
                and user_config.get_advanced_filter_settings().get("language_filter") == "active"
        )
        active_language = (
            localization_utils.get_current_language() if language_filter_active else None
        )
        row_checked_by_path = {}
        # 分析类工具只取勾选行；未勾选行的整棵子树稍后一起排除
        if checked_only:
            visible_objects, row_checked_by_path = self.get_checked_scope()
        # 语言筛选会把其它语言的语音从表格里移除，忽略该筛选时回到筛选前的列表
        elif ignore_language_filter and self.__languageFilterBase is not None:
            visible_objects = list(self.__languageFilterBase)
        else:
            visible_objects = self.get_visible_objects()
        candidate_by_id = {}
        for obj in visible_objects:
            candidate_by_id.setdefault(obj.id, obj)
            if not expand:
                continue
            if target_types is None:
                descendants = waapi_utils.get_child_objects(obj, True)
            else:
                descendants = waapi_utils.get_descendants_of_type(obj, target_types)
            for descendant in descendants:
                candidate_by_id.setdefault(descendant.id, descendant)
        candidates = list(candidate_by_id.values())
        language_by_id = {}
        if language_filter_active:
            language_candidates = [
                obj for obj in candidates
                if obj.type in (WwiseObjectType.Sound, WwiseObjectType.AudioSource)
                and (target_types is None or obj.type in target_types)
            ]
            language_by_id = localization_utils.get_sound_languages(language_candidates)

        collected: list[WwiseObject] = []
        seen_ids: set[str] = set()

        def add_object(obj: WwiseObject):
            object_type = (obj.wwise_dict or {}).get('type', '')
            if target_types is not None and WwiseObjectType(object_type) not in target_types:
                return
            if checked_only and compression_utils.is_excluded_by_rows(
                obj.path, row_checked_by_path
            ):
                return
            if obj.id not in seen_ids:
                if (
                    language_filter_active
                    and object_type in (WwiseObjectType.Sound.value, WwiseObjectType.AudioSource.value)
                    and localization_utils.is_filtered_out_by_language(
                        obj, active_language, language_by_id.get(obj.id)
                    )
                ):
                    return
                seen_ids.add(obj.id)
                collected.append(obj)

        for obj in candidates:
            add_object(obj)
        return collected

    # 查找父级对象
    def find_parent(self):
        targets, kept = self.resolve_find_scope()
        if not targets:
            self.warn_no_find_targets()
            return
        ancestor_mode = self.cbxRecursiveFind.isChecked()
        found_objects = list(kept)
        if self.cbxKeepSelf.isChecked():
            found_objects.extend(targets)
        for obj in targets:
            if ancestor_mode:
                for ancestor in waapi_utils.get_ancestor_objects(obj):
                    found_objects.append(ancestor)
            else:
                found_objects.append(waapi_utils.get_parent_object(obj))
        gv.active_objects = self.dedupe_objects(found_objects)
        self.table.refresh_table(True)
        self.apply_table_filter()
        self._history_append_current_if_changed()

    # 查找子级对象
    def find_children(self):
        targets, kept = self.resolve_find_scope()
        if not targets:
            self.warn_no_find_targets()
            return
        all_children = list(kept)
        if self.cbxKeepSelf.isChecked():
            all_children.extend(targets)
        for obj in targets:
            for child in waapi_utils.get_child_objects(obj, self.cbxRecursiveFind.isChecked()):
                all_children.append(child)
        gv.active_objects = self.dedupe_objects(all_children)
        self.table.refresh_table(True)
        self.apply_table_filter()
        self._history_append_current_if_changed()

    # 查找指定类型的子对象，可传多个类型名（高级查找窗口调用；遵循「递归查找」与「保留原始层级」设置）
    def find_children_by_type(self, type_names):
        if isinstance(type_names, str):
            type_names = [type_names]
        target_types = {WwiseObjectType(name) for name in (type_names or []) if name and name != '全部类型'}
        targets, kept = self.resolve_find_scope()
        if not targets:
            self.warn_no_find_targets()
            return
        recursive = self.cbxRecursiveFind.isChecked()
        found_objects = list(kept)
        seen_ids = {obj.id for obj in kept}
        if self.cbxKeepSelf.isChecked():
            for obj in targets:
                if obj.id not in seen_ids:
                    seen_ids.add(obj.id)
                    found_objects.append(obj)
        for obj in targets:
            # 递归 + 指定类型时用按类型查后代的接口（单次 WAQL，比全量分页更快）
            if target_types and recursive:
                children = waapi_utils.get_descendants_of_type(obj, target_types)
            else:
                children = waapi_utils.get_child_objects(obj, recursive)
            for child in children:
                if target_types and child.type not in target_types:
                    continue
                if child.id in seen_ids:
                    continue
                seen_ids.add(child.id)
                found_objects.append(child)
        if len(found_objects) == len(kept):
            Logger().warning('没有查找到符合条件的子对象')
            return
        gv.active_objects = found_objects
        self.table.refresh_table(True)
        self.apply_table_filter()
        self._history_append_current_if_changed()
        Logger().info(f'共查找到 {len(found_objects) - len(kept)} 个对象')

    # 查找引用当前表格对象的所有对象，逐一查询并去重后加入表格
    def find_references(self):
        targets, kept = self.resolve_find_scope()
        if not targets:
            self.warn_no_find_targets()
            return
        audio_sources = [obj for obj in targets if obj.type == WwiseObjectType.AudioSource]
        source_properties = waapi_utils.get_objects_properties(
            audio_sources, ['originalRelativeFilePath'])
        references_by_path = {}
        for source in audio_sources:
            relative_path = source_properties.get(source.id, {}).get('originalRelativeFilePath')
            if relative_path not in references_by_path:
                references_by_path[relative_path] = (
                    waapi_utils.find_audio_sources_by_original_path(relative_path)
                    if relative_path else []
                )
        found_objects = list(kept)
        if self.cbxKeepSelf.isChecked():
            found_objects.extend(targets)
        seen_ids = {obj.id for obj in found_objects}
        for obj in targets:
            if obj.type == WwiseObjectType.AudioSource:
                relative_path = source_properties.get(obj.id, {}).get('originalRelativeFilePath')
                references = references_by_path.get(relative_path, [])
            else:
                references = waapi_utils.get_object_references(obj)
            for reference in references:
                if reference.id not in seen_ids:
                    seen_ids.add(reference.id)
                    found_objects.append(reference)
        gv.active_objects = self.dedupe_objects(found_objects)
        self.table.refresh_table(True)
        self.apply_table_filter()
        self._history_append_current_if_changed()

    # 打开高级查找窗口
    def open_advanced_find_dialog(self):
        self.open_tool_window("高级查找", lambda: AdvancedFindDialog(self))

    # 「递归查找 / 保留原始层级」是各类查找共用的开关，改动后写入 user_config
    def _on_find_option_toggled(self, _checked: bool):
        user_config.save_advanced_find_settings({
            'recursive_find': self.cbxRecursiveFind.isChecked(),
            'keep_self': self.cbxKeepSelf.isChecked(),
        })

    # 按属性查找：对表格内每个对象读取指定属性，属性返回对象引用的对象作为新的表格内容（高级查找窗口调用）
    # WAQL 查找（高级查找窗口的 WAQL 入口 + AI 的 gui_waql_query 共用）：
    # 整工程范围执行 WAQL，命中对象替换当前表格并清掉旧筛选
    def find_by_waql(self, waql: str) -> dict:
        waql = (waql or '').strip()
        if waql.startswith('$'):
            waql = waql[1:].strip()
        if not waql:
            Logger().warning('请输入 WAQL 查询语句')
            return {'ok': False, 'error': '请输入 WAQL 查询语句'}
        try:
            rows = waapi_utils.query_waql(waql)
        except Exception as e:  # noqa: BLE001 - WAQL/WAMP 错误反馈到界面，不让主窗口崩
            Logger().error(f'WAQL 查询失败：{e}')
            return {'ok': False, 'error': f'WAQL 查询失败：{e}'}
        found: list[WwiseObject] = []
        seen: set[str] = set()
        skipped = 0
        for row in rows or []:
            if not isinstance(row, dict) or not row.get('id'):
                continue
            obj = WwiseObject(row)
            if obj.id in seen:
                continue
            try:
                _type = obj.type  # WwiseObjectType 没有的 type 不进表格
            except ValueError:
                skipped += 1
                continue
            seen.add(obj.id)
            found.append(obj)
        if not found:
            extra = f'（另有 {skipped} 个不支持类型的对象已跳过）' if skipped else ''
            Logger().warning(f'WAQL 没有查找到符合条件的对象{extra}')
            return {'ok': False, 'error': '没有查找到符合条件的对象', 'skipped': skipped}
        gv.active_objects = found
        self.reset_filter(False)
        self.show_obj_list()
        self._history_append_current_if_changed()
        extra = f'，跳过 {skipped} 个不支持类型的对象' if skipped else ''
        Logger().info(f'WAQL 查找到 {len(found)} 个对象{extra}')
        return {'ok': True, 'count': len(found), 'skipped': skipped}

    def find_by_property(self, property_name: str):
        property_name = (property_name or '').strip()
        if not property_name:
            Logger().warning('请输入要查找的属性名称')
            return
        targets, kept = self.resolve_find_scope()
        if not targets:
            self.warn_no_find_targets()
            return
        found_objects: list[WwiseObject] = list(kept)
        seen_ids: set[str] = {obj.id for obj in kept}

        def process(index, obj):
            target = waapi_utils.get_referenced_object(obj, property_name)
            if target and target.is_valid and target.id not in seen_ids:
                seen_ids.add(target.id)
                found_objects.append(target)
            return True

        def finished():
            if len(found_objects) == len(kept):
                Logger().warning(f'没有对象在属性「{property_name}」上返回有效对象')
                return
            gv.active_objects = found_objects
            self.show_obj_list()
            self._history_append_current_if_changed()
            Logger().info(f'属性「{property_name}」查找到 {len(found_objects) - len(kept)} 个对象')

        batch_processor.create_async(
            targets, process, f'查找属性 {property_name}', 'name', on_finished=finished
        )

    # 恢复表格/日志分隔条位置：两侧都可拖动，窗口变高时按比例一起变高
    def _restore_splitter_settings(self):
        self.splitterTableLogs.setStretchFactor(0, 1)
        self.splitterTableLogs.setStretchFactor(1, 1)
        sizes = user_config.get_window_settings('main_window').get('table_log_sizes')
        if isinstance(sizes, list) and len(sizes) == 2 and all(isinstance(value, int) and value > 0 for value in sizes):
            self.splitterTableLogs.setSizes(sizes)
        else:
            self.splitterTableLogs.setSizes([600, 140])

    # 保存表格/日志分隔条位置
    def _save_splitter_settings(self):
        settings = dict(user_config.get_window_settings('main_window'))
        settings['table_log_sizes'] = self.splitterTableLogs.sizes()
        user_config.set_window_settings('main_window', settings)

    # 按工程当前参考语言筛选对象
    def filter_by_active_language(self):
        if self.__languageFilterBase is None:
            self.__languageFilterBase = list(self.get_visible_objects())
        active_language = localization_utils.get_current_language()
        targets, kept = self.resolve_find_scope()
        languages_by_id = localization_utils.get_sound_languages(targets)
        gv.active_objects = kept + [
            obj
            for obj in targets
            if not localization_utils.is_filtered_out_by_language(
                obj, active_language, languages_by_id.get(obj.id)
            )
        ]
        self.show_obj_list()

    # 重置「语言」筛选：恢复为筛选前的列表
    def reset_active_language_filter(self):
        if self.__languageFilterBase is not None:
            gv.active_objects = self.__languageFilterBase
        else:
            gv.active_objects = [row.wwise_object for row in self.table.data]
        self.__languageFilterBase = None
        self.show_obj_list()

    # 按是否被 Event 引用筛选对象
    def filter_by_event_reference(self, with_ref: bool):
        if self.__eventFilterBase is None:
            self.__eventFilterBase = list(self.get_visible_objects())
            self.__eventFilterCheckedIds = self.get_checked_scope_ids()
        checked_ids = self.__eventFilterCheckedIds

        def should_keep(obj: WwiseObject) -> bool:
            # 未勾选的行不参与筛选，原样保留
            if checked_ids is not None and obj.id not in checked_ids:
                return True
            has_reference = event_utils.has_event_reference(obj)
            return has_reference if with_ref else not has_reference

        gv.active_objects = [obj for obj in self.__eventFilterBase if should_keep(obj)]
        self.show_obj_list()

    # 重置「Event 引用」筛选：恢复为当前表格中的全部行
    def reset_event_reference_filter(self):
        if self.__eventFilterBase is not None:
            gv.active_objects = self.__eventFilterBase
        else:
            gv.active_objects = [row.wwise_object for row in self.table.data]
        self.__eventFilterBase = None
        self.show_obj_list()

    # 打开高级筛选窗口
    def open_advanced_filter_dialog(self):
        self.open_tool_window("高级筛选", lambda: AdvancedFilterDialog(self))

    # 复制对象的路径
    def copy_object_path(self, item: QTableWidgetItem):
        if item.column() != PATH_COL:
            item = self.tblWwiseObjects.item(item.row(), PATH_COL)
        clipboard.copy(self._path_text(item))

    # 双击路径列在 Wwise 中选中对应对象
    def show_object_in_wwise(self, index):
        if not index.isValid() or index.column() != PATH_COL:
            return
        row_data = self.table.data[self.table.get_source_row(index)]
        waapi_utils.select_objects_in_wwise([row_data.wwise_object])

    # 路径列可能显示简写，优先取 UserRole 中的完整路径
    @staticmethod
    def _path_text(item) -> str:
        if item is None:
            return ''
        return item.data(Qt.ItemDataRole.UserRole) or item.text()

    # 在Wwise中同时选中表格里的所有对象
    def select_table_objects_in_wwise(self):
        objects = [row.wwise_object for row in self.table.data]
        if not objects:
            Logger().warning("表格为空，暂无可选中的对象")
            return
        if waapi_utils.select_objects_in_wwise(objects):
            Logger().info(f"已在Wwise中选中表格内的 {len(objects)} 个对象")

    # 导出对象列表
    def export_object_list(self):
        headers = self.table.header_list
        # 「选中」「启用」为表格操作列，不参与导出
        export_headers = [
            header
            for column, header in enumerate(headers)
            if column not in (CHECK_BOX_COL, ENABLE_COL)
        ]
        export_window = ExportObjectListDialog(export_headers)
        if export_window.exec() != QDialog.DialogCode.Accepted:
            return
        selected_headers = export_window.get_selected_headers()
        if not selected_headers:
            Logger().warning("未选择任何导出属性，已取消导出")
            return
        selected_columns = [headers.index(header) for header in selected_headers]
        # 只勾选一列时导出为txt，且不含表头
        if len(selected_columns) == 1:
            io_utils.export_to_txt(
                self.table.build_export_column(selected_columns[0]), 'WAAPI_Tools_Objects'
            )
            return
        rows = [selected_headers]
        rows.extend(self.table.build_export_rows(selected_columns))
        io_utils.export_to_csv(rows, 'WAAPI_Tools_Objects')

    # 导入对象列表
    def import_object_list(self):
        csv_data = io_utils.import_from_csv()
        if not csv_data:
            return
        headers = [str(header).strip() for header in csv_data[0]]
        path_header = COMMON_HEADERS[PATH_COL]
        if path_header not in headers:
            Logger().warning(f"导入失败：CSV中未包含「{path_header}」列，仅支持包含该列的CSV文件")
            return
        path_column = headers.index(path_header)
        paths = []
        for row in csv_data[1:]:
            if len(row) <= path_column:
                continue
            path = str(row[path_column]).strip()
            if path and path not in paths:
                paths.append(path)
        if not paths:
            Logger().warning("导入失败：CSV中没有可导入的路径数据")
            return
        objects = []
        missing_count = 0
        for path in paths:
            obj = waapi_utils.find_object_by_path(path)
            if obj and obj.is_valid:
                objects.append(obj)
            else:
                missing_count += 1
        if not objects:
            Logger().error("导入失败：CSV中的路径在Wwise工程中均未找到")
            return
        gv.active_objects = objects
        self.show_obj_list()
        suffix = f"，{missing_count}个路径未找到" if missing_count else ""
        Logger().info(f"导入完成，共导入{len(objects)}个对象{suffix}")

    # 导出全部属性：把表格中所有对象的属性/引用值 dump 成 JSON（只读，不改工程）
    def dump_all_properties(self):
        objects = self.get_visible_objects()
        if not objects:
            Logger().warning("表格为空，暂无可导出的对象")
            return
        if self.is_busy():
            Logger().warning(self.busy_message("导出全部属性"))
            return
        file_path, _selected_filter = QFileDialog.getSaveFileName(
            self, "导出全部属性",
            f"Wwise_AllProperties_{datetime.now():%Y%m%d_%H%M%S}.json",
            "JSON (*.json)",
        )
        if not file_path:
            return
        # 同一类型的属性和引用名完全一致：按类型分组，再按「查询分页大小」分页读取，
        # 每页一次批量查询，进度条每页步进一次
        page_size = max(1, user_config.get_tool_page_size())
        objects_by_type: dict[str, list[WwiseObject]] = {}
        for obj in objects:
            objects_by_type.setdefault(obj.type.value, []).append(obj)
        tasks = []
        for type_name, type_objects in objects_by_type.items():
            for start in range(0, len(type_objects), page_size):
                tasks.append((type_name, type_objects[start:start + page_size]))
        self.__dump_objects = list(objects)
        self.__dump_file_path = file_path
        self.__dump_properties_by_id = {}
        self.__dump_names_by_type = {}
        # 「设置 → 工具行为 → 导出属性时仅包含可写属性」
        self.__dump_only_writable = user_config.get_dump_only_writable_properties()
        Logger().info(f"开始导出 {len(objects)} 个对象的全部属性…")
        started = batch_processor.create_async(
            tasks,
            self._dump_object_page,
            "导出全部属性",
            on_finished=self._on_dump_finished,
            progress_text_func=lambda _index, task: f"{task[0]}（{len(task[1])} 个）",
        )
        if not started:
            Logger().warning(self.busy_message("导出全部属性"))

    # 批处理线程：读取一页同类型对象的全部属性（属性/引用名按类型缓存）
    def _dump_object_page(self, _index: int, task: tuple) -> bool:
        type_name, page_objects = task
        names = self.__dump_names_by_type.get(type_name)
        if names is None:
            names = list(waapi_utils.get_property_and_reference_names(page_objects[0]))
            if self.__dump_only_writable:
                names = [name for name in names if common_utils.is_writable_property_name(name)]
            self.__dump_names_by_type[type_name] = names
        values = waapi_utils.get_objects_properties_raw(page_objects, names) if names else {}
        for obj in page_objects:
            self.__dump_properties_by_id[obj.id] = values.get(obj.id, {})
        return True

    # 全部读完后按表格顺序组装并写入 JSON
    def _on_dump_finished(self):
        entries = [
            {
                "id": obj.id,
                "name": obj.name,
                "type": obj.type.value,
                "path": obj.path,
                "properties": self._dump_property_values(obj.id),
            }
            for obj in self.__dump_objects
        ]
        payload = {
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "platform": project_utils.get_current_platform_name(),
            "object_count": len(entries),
            "objects": entries,
        }
        if not io_utils.export_to_json_path(payload, self.__dump_file_path):
            QMessageBox.warning(
                self, "导出全部属性", f"写入 JSON 文件失败：\n{self.__dump_file_path}"
            )
            return
        Logger().info(f"已导出 {len(entries)} 个对象的全部属性：{self.__dump_file_path}")
        QMessageBox.information(
            self, "导出全部属性",
            f"已导出 {len(entries)} 个对象的全部属性：\n{self.__dump_file_path}",
        )

    # 单个对象写进 JSON 的属性值：仅可写模式下再丢掉列表与无 id 的复合值
    def _dump_property_values(self, object_id: str) -> dict:
        values = self.__dump_properties_by_id.get(object_id, {})
        if not self.__dump_only_writable:
            return values
        return common_utils.writable_property_values(values)

    # 导出备注：只导出表格中备注非空的对象，JSON 为 {对象路径: 备注文本}
    def dump_all_notes(self):
        objects = self.get_visible_objects()
        if not objects:
            Logger().warning("表格为空，暂无可导出的对象")
            return
        if self.is_busy():
            Logger().warning(self.busy_message("导出备注"))
            return
        file_path, _selected_filter = QFileDialog.getSaveFileName(
            self, "导出备注",
            f"Wwise_ObjectNotes_{datetime.now():%Y%m%d_%H%M%S}.json",
            "JSON (*.json)",
        )
        if not file_path:
            return
        # 按「查询分页大小」分批读取备注，进度条每页步进一次
        page_size = max(1, user_config.get_tool_page_size())
        tasks = [objects[start:start + page_size] for start in range(0, len(objects), page_size)]
        self.__notes_dump_objects = list(objects)
        self.__notes_dump_file_path = file_path
        self.__notes_by_id = {}
        Logger().info(f"开始导出 {len(objects)} 个对象的备注…")
        started = batch_processor.create_async(
            tasks,
            self._dump_notes_page,
            "导出备注",
            on_finished=self._on_dump_notes_finished,
            progress_text_func=lambda _index, task: f"读取备注（{len(task)} 个）",
        )
        if not started:
            Logger().warning(self.busy_message("导出备注"))

    # 批处理线程：读取一页对象的备注
    def _dump_notes_page(self, _index: int, task: list) -> bool:
        values = waapi_utils.get_objects_properties(task, ['notes'])
        for obj in task:
            self.__notes_by_id[obj.id] = values.get(obj.id, {}).get('notes')
        return True

    # 全部读完后按表格顺序组装 {路径: 备注}，只保留非空备注
    def _on_dump_notes_finished(self):
        payload = {}
        for obj in self.__notes_dump_objects:
            notes = self.__notes_by_id.get(obj.id)
            if isinstance(notes, str) and notes.strip():
                payload[obj.path] = notes
        if not io_utils.export_to_json_path(payload, self.__notes_dump_file_path):
            QMessageBox.warning(
                self, "导出备注", f"写入 JSON 文件失败：\n{self.__notes_dump_file_path}"
            )
            return
        Logger().info(f"已导出 {len(payload)} 个对象的备注：{self.__notes_dump_file_path}")
        QMessageBox.information(
            self, "导出备注",
            f"已导出 {len(payload)} 个对象的备注：\n{self.__notes_dump_file_path}",
        )

    # 导入备注：读取 {对象路径: 备注文本} 的 JSON，按路径查找对象并写回 Notes
    def import_notes(self):
        if self.is_busy():
            Logger().warning(self.busy_message("导入备注"))
            return
        file_path, _selected_filter = QFileDialog.getOpenFileName(
            self, "导入备注", "", "JSON (*.json)",
        )
        if not file_path:
            return
        try:
            payload = json.loads(Path(file_path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            Logger().error(f"读取备注 JSON 失败：{file_path} ({e})")
            QMessageBox.warning(self, "导入备注", f"读取 JSON 文件失败：\n{file_path}\n{e}")
            return
        if not isinstance(payload, dict):
            Logger().warning("导入备注失败：JSON 顶层应为 {对象路径: 备注文本}")
            QMessageBox.warning(self, "导入备注", "JSON 格式不正确：顶层应为 {对象路径: 备注文本}")
            return
        entries = [(path, notes) for path, notes in payload.items()
                   if isinstance(path, str) and path and isinstance(notes, str)]
        skipped = len(payload) - len(entries)
        if not entries:
            Logger().warning("导入备注失败：JSON 中没有可导入的备注数据")
            return
        self.__notes_import_updated = {}
        self.__notes_import_missing = 0
        self.__notes_import_failed = 0
        self.__notes_import_skipped = skipped
        # 整批导入算一个撤销组，Wwise 里可一步撤销
        self.add_undo_group_name("导入备注")
        Logger().info(f"开始导入 {len(entries)} 条备注…")
        started = batch_processor.create_async(
            entries,
            self._import_notes_entry,
            "导入备注",
            on_finished=self._on_import_notes_finished,
            progress_text_func=lambda _index, entry: entry[0],
            undo_group="导入备注",
        )
        if not started:
            Logger().warning(self.busy_message("导入备注"))

    # 批处理线程：按路径找到对象后写入备注
    def _import_notes_entry(self, _index: int, entry: tuple) -> bool:
        path, notes = entry
        obj = waapi_utils.find_object_by_path(path)
        if not obj or not obj.is_valid:
            self.__notes_import_missing += 1
            Logger().debug(f"导入备注时未找到对象：{path}")
            return True
        if waapi_utils.set_object_notes(obj, notes):
            self.__notes_import_updated[path] = notes
        else:
            self.__notes_import_failed += 1
            Logger().error(f"导入备注写入失败：{path}")
        return True

    # 全部写完后同步表格备注列并汇总结果
    def _on_import_notes_finished(self):
        # JSON 来自本工具导出的路径，直接按路径更新表格里对应行的备注列
        if self.__notes_import_updated:
            for row, row_data in enumerate(self.table.data):
                notes = self.__notes_import_updated.get(row_data.path)
                if notes is not None:
                    row_data[DESCRIPTION_COL] = notes
                    self.table.model.refresh_cell(row, DESCRIPTION_COL)
        message = f"备注导入完成：更新 {len(self.__notes_import_updated)} 个对象"
        if self.__notes_import_missing:
            message += f"，{self.__notes_import_missing} 个路径未找到"
        if self.__notes_import_failed:
            message += f"，{self.__notes_import_failed} 个写入失败"
        if self.__notes_import_skipped:
            message += f"，跳过 {self.__notes_import_skipped} 条无效数据"
        Logger().info(message)
        QMessageBox.information(self, "导入备注", message)

    # 导入Work Unit
    @staticmethod
    def import_from_work_unit():
        import_window = WorkUnitImporter()
        import_window.show()
        import_window.exec()

    # 打开Wwise的多项编辑器
    def open_in_multi_editor(self):
        waapi_utils.execute_ui_command(self.get_visible_objects(), 'ShowMultiEditor')
        waapi_utils.bring_wwise_to_foreground()

    # 打开Wwise的批量重命名工具
    def open_in_batch_rename(self):
        waapi_utils.execute_ui_command(self.get_visible_objects(), 'ShowBatchRename')
        waapi_utils.bring_wwise_to_foreground()

    # 打开模板批量替换窗口
    def open_template_replace_window(self):
        self.open_tool_window("模板替换", lambda: TemplateReplacer(self))

    # 打开读表重命名窗口
    def open_table_rename_window(self):
        self.open_tool_window("读表重命名", lambda: TableRenamer(self))

    # 打开音频末尾静音裁剪窗口
    def open_audio_silence_trimmer_window(self):
        self.open_tool_window("静音裁剪", AudioSilenceTrimWindow)

    # 打开同步裁剪窗口，列出主窗口表格中的所有 AudioSource 及其裁剪信息
    def open_sync_trim_window(self):
        self.open_tool_window("同步裁剪", SyncTrimWindow)

    # 打开响度调整窗口，统一表格中所有 AudioSource 的响度
    def open_loudness_adjustment_window(self):
        self.open_tool_window("响度调整", LoudnessAdjustmentWindow)

    def open_auto_compression_settings_window(self):
        self.open_tool_window("自动转码设置", lambda: AutoCompressionSettingsWindow(self))

    # 打开多语言对比窗口：按每个 Sound 的直系 AudioSource 分语言对比响度与时长
    def open_multi_language_compare_window(self):
        self.open_tool_window("多语言对比", MultiLanguageCompareWindow)

    # 打开填补缺失资源窗口：分析并批量补静音/正弦波
    def open_fill_missing_resources_window(self):
        self.open_tool_window("填补缺失资源", FillMissingResourcesWindow)

    # 打开媒体资源大小统计窗口（按每个对象逐项展示）
    def open_media_size_window(self):
        self.open_tool_window("媒体资源大小统计", MediaSizeWindow)

    def calculate_media_size(self):
        self.open_media_size_window()

    # 打开媒体查重窗口，从 SoundBanksInfo.xml 找出同源多 wem 的情况
    def open_media_duplicate_window(self):
        self.open_tool_window("媒体查重", MediaDuplicateWindow)

    # 打开 EventMedia 映射统计窗口，从 SoundBanksInfo.xml 统计每个 Event Bank 的媒体数量与大小
    def open_event_media_stats_window(self):
        self.open_tool_window("EventMedia 映射统计", EventMediaStatsWindow)

    # 打开 WEM 格式统计窗口，扫描指定文件夹里的所有 wem
    def open_wem_format_stats_window(self):
        self.open_tool_window("WEM 格式统计", WemFormatStatsWindow)

    # 打开属性查询窗口，对表格可见对象批量读取指定属性
    def open_property_query_dialog(self):
        self.open_tool_window("属性查询", PropertyQueryDialog)

    # 添加列表对象到选中的Bank中
    def add_to_selected_bank(self):
        banks = waapi_utils.get_selected_objects()
        if len(banks) == 0 or banks[0].type != WwiseObjectType.SoundBank:
            return
        soundbank_utils.add_objects_to_bank(banks[0], self.get_visible_objects(), ['media'])

    # 打开Bank的列表分配窗口
    def open_bank_assignment_matrix_window(self):
        self.open_tool_window("Bank分配矩阵", lambda: BankAssignmentMatrix(self))

    # 打开优化随机数量窗口：统计各平台 Random Container 的启用数量并按当前平台优化
    def open_optimize_random_count_window(self):
        self.open_tool_window("优化随机数量", OptimizeRandomCountWindow)

    # 替换对象上的RTPC
    def copy_rtpc_from_selection(self):
        selection = waapi_utils.get_selected_objects()
        if len(selection) < 1:
            return False
        game_sync_utils.copy_rtpc(selection[0], self.get_visible_objects())

    # 打开工程检查窗口
    def open_project_validation_window(self):
        self.open_tool_window("工程检查", lambda: ProjectValidation(self))

    # 添加日志，确保自动定位到最新
    # 写日志窗口：可能由工作线程调用，此时改走信号回到 GUI 线程再写
    def add_log(self, line):
        if QThread.currentThread() is not self.thread():
            self.log_line_received.emit(line)
            return
        self._append_log_line(line)

    def _append_log_line(self, line):
        cursor = self.txeOutputLogs.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.txeOutputLogs.append(line)
        self.txeOutputLogs.setTextCursor(cursor)
        self.txeOutputLogs.ensureCursorVisible()

    # 清空日志窗口内容；只动界面文本，日志文件（gui_log.log / mcp_log.log）不受影响
    def clear_log_window(self):
        self.txeOutputLogs.clear()


    # 窗口关闭事件处理
    def closeEvent(self, event):
        Logger().info("正在关闭应用程序...")
        self._save_splitter_settings()
        # 关闭所有子窗口并立即隐藏主窗口，避免清理阶段阻塞消息循环导致界面显示「未响应」
        close_child_windows(self)
        if gv.progress_bar:
            gv.progress_bar.close()
        self.hide()
        event.accept()
        # 先停掉后台线程：它们可能正在调用 WAAPI，不能带着在途调用直接退出
        if self._ai_worker and self._ai_worker.isRunning():
            self._ai_worker.stop_requested()
            self._ai_worker.wait(2000)
        if self._ai_model_worker and self._ai_model_worker.isRunning():
            self._ai_model_worker.wait(1000)
        # 停止所有正在运行的批处理线程
        if gv.batch_processor and hasattr(gv.batch_processor, "isRunning"):
            gv.batch_processor.stop()
            if gv.batch_processor.isRunning():
                gv.batch_processor.wait(3000)
        # 关闭WAAPI连接：应用退出时不做优雅断开，避免与在途调用并发以及无超时等待 GOODBYE
        try:
            waapi_utils.close_client(graceful=False)
        except Exception as e:
            Logger().error(f"关闭WAAPI连接时出错: {e}")
        Logger().debug("应用程序已关闭")
        # 即使有窗口拒绝了 close，也让事件循环退出，避免进程留在后台
        QApplication.quit()

