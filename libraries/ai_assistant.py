# AI 助手：把「表格中的 Wwise 对象」交给大模型处理。
# - 系统提示词模板见仓库根目录 ai_assistant_prompt.md，动态附加本次表格对象清单；
#   模型以 OpenAI 兼容 function calling 调用下方工具；
# - 工具实现复用 libraries.utils.wwise 下与 GUI 一致的 *_utils 封装，不在本模块直接操作 WAAPIClient；
# - 本模块不依赖 Qt，便于测试；HTTP 请求由 libraries.utils.ai_utils 提供。
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from libraries import skill_library, tool_registry
from libraries.utils import ai_utils, path_utils
from data import user_config
from libraries.utils.log_utils import Logger
from libraries.utils.wwise import waapi_utils
from objects.wwise_object import WwiseObject, WwiseObjectType

# 每个工具结果回传给模型的最大字符数，避免长列表撑爆上下文
RESULT_CHAR_LIMIT = 6000
# 工具结果按字符预算收缩：先减列表条数，再缩短超长字符串，保证回传的 JSON 始终完整可解析
MODEL_LIST_ITEM_CAP = 30
MODEL_STRING_LIMIT = 240

# 这些工具的结果本身就是"读取/统计大结果"的产物，不允许再落盘一次：
# 否则 read_result_file 会把自己读到的分页又写成新的 result_file，模型永远读不到内容
NO_OFFLOAD_TOOLS = frozenset({
    "read_result_file",
    "group_result_file",
    "count_tool_items",
    "group_tool_items",
    "aggregate_tool_chain",
})

# 大结果落盘目录（每次任务一个，任务结束自动删除）
_RESULT_DIR_PREFIX = "waapi_ai_"
_result_dir: str | None = None
_result_counter = 0

# 部分模型（如 MiniMax）会把内部推理写在 <think> 块里，展示给用户时去除
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)

# 模型提示词模板文件：与 material.css 同级放在仓库根目录，打包时需作为资源一并打入
PROMPT_FILE_NAME = "ai_assistant_prompt.md"

# 模板文件缺失时的兜底提示词（保证功能可用，并在日志中提示打包问题）
_FALLBACK_TEMPLATE = (
    "你是嵌入在「WAAPI 工具集」软件中的 Wwise 音频工程助手。\n"
    "规则：只使用下方对象清单或工具返回结果中的 object_id；破坏性操作需用户明确要求；"
    "用中文简洁回复。\n"
    "警告：未找到提示词模板文件 ai_assistant_prompt.md，请检查打包配置是否包含该资源。"
)


class AiToolError(ValueError):
    pass


class AIAgentStopped(RuntimeError):
    """agent loop 被用户中止（不是代理错误）。"""


@dataclass
class AIAssistantResult:
    content: str = ""
    mutated: bool = False
    turn_count: int = 0
    tool_call_count: int = 0
    executed_tools: list[dict] = field(default_factory=list)


def _require_object_ids(args: dict) -> list[str]:
    # 工具入参统一支持 object_ids 数组（个别情况容忍单个字符串）
    value = args.get("object_ids")
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not value:
        raise AiToolError("缺少 object_ids 参数，应传入 Wwise 对象 id 数组")
    return [str(item) for item in value]


# AI 助手专用：把对象发送到主窗口表格（默认替换表格内容；MCP/无界面环境不可用）
_table_sink: Callable[[list[str], bool], None] | None = None
# 本次任务的表格对象 id：支持在工具参数里用 "@table" 指代，避免模型罗列大量 id
_table_object_ids: list[str] = []
_SPECIAL_ID_TOKENS = ("@table", "@selection")


def set_table_sink(sink: Callable[[list[str], bool], None] | None) -> None:
    global _table_sink
    _table_sink = sink


def set_table_context(object_ids: list[str]) -> None:
    global _table_object_ids
    _table_object_ids = list(object_ids)


# 主线程 GUI 调用桥：由主窗口注入（无界面环境为空）
_gui_invoker: Callable[..., object] | None = None


def set_gui_invoker(invoker: Callable[..., object] | None) -> None:
    global _gui_invoker
    _gui_invoker = invoker


def _invoke_gui(runner, wait: bool = True, timeout: float | None = 30):
    # runner(window) 在主线程执行；wait=False 用于"打开窗口给用户看"这类不需要返回值的操作；
    # timeout=None 表示一直等（点击「分析」这类会同步跑统计、可能很久的按钮）
    if _gui_invoker is None:
        raise AiToolError("当前环境不支持操作软件界面（仅软件内 AI 助手可用）")
    return _gui_invoker(runner, wait, timeout)


def _wait_for_table_fill(timeout: float = 15.0) -> None:
    # 主窗口 refresh_table 后用批处理异步逐行填表（进度窗「获取音频信息」）。
    # 这里在主线程里等它结束再读，避免 gui 工具读到半截表格（0 / 2179 / 6155）。
    import time
    from PySide6.QtWidgets import QApplication
    from libraries.multi_thread import batch_processor
    deadline = time.monotonic() + timeout
    while batch_processor.is_busy() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.02)
    QApplication.processEvents()


# 危险操作的用户授权：由主窗口注入（弹窗确认），模型无法自行授权
_confirm_sink: Callable[[dict], bool] | None = None
# 本次任务内已获用户批准的工具名：同一工具只问一次，避免批量操作弹一屏确认框
_approved_tools: set[str] = set()


# 方案轮（用户还没点「是」）只允许调用这些「只读的发现工具」：先查有哪些工具/参数，再决定能不能做到
_PLAN_TURN_DISCOVERY_TOOLS = frozenset({
    "list_tool_groups", "load_tools", "get_tool_schema", "get_tool_examples", "get_tool_reference",
    "search_property_schema", "list_skills", "load_skill", "match_skills",
})


def _looks_like_plan_offer(text: str) -> bool:
    # 判断方案轮的文本是否是「给用户的操作步骤 + 询问是否帮他做」的格式
    text = text or ""
    if "您应该" in text or "需要我帮您操作" in text or "需要我帮你操作" in text:
        return True
    return bool(re.search(r"(需要|要不要).{0,4}我.{0,4}(帮|帮您|帮你).{0,3}操作", text))


def _ask_plan_confirmation(content: str) -> bool:
    # 在主线程弹「是/否」确认框：点「是」返回 True（继续按方案用工具执行），否则 False（只留操作指引）
    text = (content or "").strip()
    if not text:
        return False
    if "需要我帮您操作" not in text and "需要我帮你操作" not in text:
        text = text + "\n\n需要我帮您操作吗？"

    def runner(window):
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(window)
        box.setWindowTitle("AI 助手")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(text)
        yes_button = box.addButton("是", QMessageBox.ButtonRole.YesRole)
        no_button = box.addButton("否", QMessageBox.ButtonRole.NoRole)
        box.setDefaultButton(yes_button)
        box.setEscapeButton(no_button)
        box.exec()
        return box.clickedButton() is yes_button

    try:
        return bool(_invoke_gui(runner, timeout=None))
    except Exception:
        return False


def set_confirm_sink(sink: Callable[[dict], bool] | None) -> None:
    global _confirm_sink
    _confirm_sink = sink


def _reset_approvals() -> None:
    _approved_tools.clear()


# 工具说明/必填参数的统一查询：注册表优先，其余为 AI 助手本地工具
_local_schemas: dict[str, dict] = {}


def _local_schema(name: str) -> dict:
    if not _local_schemas:
        try:
            schemas = build_tool_schemas()
        except Exception as e:
            # 预览/闸门不能因为取不到 schema 而把整个任务带崩
            Logger().error(f"读取本地工具 schema 失败，危险操作将按普通工具处理：{e}")
            return {}
        for schema in schemas:
            function = schema.get("function") or {}
            _local_schemas[function.get("name") or ""] = function
    return _local_schemas.get(name) or {}


def _tool_required(name: str) -> list:
    spec = tool_registry.get_tool(name)
    if spec is not None:
        return list(spec.parameters.get("required") or [])
    return list((_local_schema(name).get("parameters") or {}).get("required") or [])


def _tool_description(name: str) -> str:
    spec = tool_registry.get_tool(name)
    if spec is not None:
        return spec.description
    return _local_schema(name).get("description") or ""


def _needs_user_approval(name: str) -> bool:
    # 会改动工程的工具，或自身要求 confirmed 的工具（如 gui_run_action），都要过策略闸门
    return _is_mutating_tool(name) or "confirmed" in _tool_required(name)


# 修改策略的日志文案（取值见 user_config.MUTATION_POLICIES）
MUTATION_POLICY_LABELS = {
    "read_only": "只读（拒绝一切改动）",
    "ask_before_changes": "改动前弹窗确认",
    "allow_changes": "直接执行",
}


def _mutation_gate(name: str, arguments: dict) -> str | None:
    # 返回 None 表示放行；否则返回回传给模型的说明，且本次调用不执行
    if not _needs_user_approval(name):
        return None
    policy = user_config.get_ai_mutation_policy()
    if policy == "read_only":
        return (
            f"当前 AI 修改策略为「只读」，已拒绝执行会改动工程的 {name}。"
            "需要修改时请用户在「设置 → AI 助手 → 修改策略」中调整。"
        )
    if policy == "ask_before_changes" and name not in _approved_tools:
        try:
            preview = tool_registry.describe_action(name, arguments)
            preview["summary"] = preview.get("summary") or _tool_description(name).split("。")[0]
        except Exception as e:
            preview = {"tool": name, "summary": f"（自动预览失败：{e}）", "targets": []}
        if _confirm_sink is None or not _confirm_sink(preview):
            return (
                f"用户未批准本次工程修改，{name} 未执行。"
                "先用一句话说明将要改什么并征求用户同意，得到同意后再重新调用同一个工具。"
            )
        _approved_tools.add(name)
    # 策略放行或用户已批准：由程序代用户补上 confirmed，模型不需要也不应该自己声明
    if "confirmed" in _tool_required(name):
        arguments["confirmed"] = True
    return None


def _resolve_special_token(token: str) -> list[str] | None:
    if token == "@table":
        return list(_table_object_ids)
    if token == "@selection":
        return [obj.id for obj in waapi_utils.get_selected_objects()]
    return None


def _expand_special_ids(arguments: dict) -> tuple[dict, int]:
    # 把参数里的 "@table" / "@selection" 展开为真实 id 列表
    expanded = dict(arguments)
    expanded_count = 0
    for key, value in list(expanded.items()):
        values = value if isinstance(value, list) else [value]
        if not any(isinstance(item, str) and item in _SPECIAL_ID_TOKENS for item in values):
            continue
        resolved: list[str] = []
        for item in values:
            token_ids = _resolve_special_token(item) if isinstance(item, str) else None
            if token_ids:
                resolved.extend(token_ids)
                expanded_count += len(token_ids)
            elif isinstance(item, str):
                resolved.append(item)
        expanded[key] = resolved
    return expanded, expanded_count


def _set_table_objects(args: dict) -> str:
    ids = _require_object_ids(args)
    append = bool(args.get("append", False))
    if _table_sink is None:
        return "当前环境不支持“发送到表格”（该能力仅在软件界面的 AI 助手中可用）"
    _table_sink(ids, append)
    return f"已把 {len(ids)} 个对象{'追加到' if append else '替换为'}表格内容"


# —— 软件界面操作（与手动点按钮/菜单等价，主线程执行）——


def _gui_get_wwise_selection(args: dict) -> str:
    _invoke_gui(lambda window: window.get_selected_objects())
    return "已执行「获取Wwise选中对象」，表格已按 Wwise 当前选中刷新"


def _gui_find_children(args: dict) -> str:
    recursive = bool(args.get("recursive", True))
    keep_self = bool(args.get("keep_self", False))

    def runner(window):
        window.cbxRecursiveFind.setChecked(recursive)
        window.cbxKeepSelf.setChecked(keep_self)
        window.find_children()

    _invoke_gui(runner)
    return f"已查找下级（递归={recursive}，保留自身={keep_self}）并更新表格"


def _gui_find_parent(args: dict) -> str:
    recursive = bool(args.get("recursive", True))
    keep_self = bool(args.get("keep_self", False))

    def runner(window):
        window.cbxRecursiveFind.setChecked(recursive)
        window.cbxKeepSelf.setChecked(keep_self)
        window.find_parent()

    _invoke_gui(runner)
    return f"已查找上级（递归={recursive}，保留自身={keep_self}）并更新表格"


def _gui_set_filter(args: dict) -> str:
    keyword = str(args.get("keyword") or "")
    # 类型筛选控件支持多选：这里同时接受单个类型名与类型名数组
    raw_type = args.get("object_type") or []
    object_types = [str(name) for name in (raw_type if isinstance(raw_type, list) else [raw_type]) if name]
    only_included = bool(args.get("only_included", False))
    case_sensitive = bool(args.get("case_sensitive", False))

    def runner(window):
        # object_type 必须是 WwiseObjectType 枚举名：RandomContainer 不存在，随机容器的名字是 RandomSequenceContainer
        valid = set(window.get_filter_type_options())
        unknown = [name for name in object_types if name not in valid]
        if unknown:
            return {"error": (
                "未知的对象类型：" + "、".join(unknown) + "。object_type 必须是 WwiseObjectType 枚举名"
                "（随机容器是 RandomSequenceContainer，不是 RandomContainer）。可选值：" + str(sorted(valid))
            )}
        window.ledFilterKeyword.setText(keyword)
        window.cbxCaseSensitive.setChecked(case_sensitive)
        window.cbxOnlyIncludedEnabled.setChecked(only_included)
        window.cbbFilterType.set_checked_options(object_types)
        window.apply_table_filter(record_history=True)
        # 带上筛选后口径：可见行数 / 总行数（省得模型再去读表/翻控件确认）
        visible = total = None
        try:
            visible = len(window.get_visible_objects() or [])
            total = window.table.model.rowCount()
        except Exception:
            pass
        return {"ok": True, "visible": visible, "total": total}

    result = _invoke_gui(runner)
    if isinstance(result, dict) and result.get("error"):
        return result
    extra = ""
    if isinstance(result, dict) and result.get("visible") is not None:
        extra = f"，可见 {result.get('visible')}/{result.get('total')} 条"
    return f"已应用筛选（关键字={keyword or '无'}，类型={'、'.join(object_types) or '全部'}）{extra}"


def _gui_open_window(args: dict) -> str:
    window_key = str(args.get("window") or "").strip()
    if not window_key:
        raise AiToolError("缺少 window 参数")
    name = _invoke_gui(lambda window: window.ai_open_window(window_key), wait=False)
    return name or f"已请求打开窗口：{window_key}"


def _gui_run_action(args: dict) -> str:
    action_name = str(args.get("action_name") or "").strip()
    if not action_name:
        raise AiToolError("缺少 action_name 参数（菜单 action 的 objectName）")
    if args.get("confirmed") is not True:
        raise AiToolError("触发菜单动作可能修改工程：请在用户明确要求后传 confirmed=true")
    _invoke_gui(lambda window: window.ai_run_action(action_name))
    return f"已触发菜单动作：{action_name}"


def _gui_list_actions(args: dict) -> dict:
    keyword = str(args.get("keyword") or "").strip().lower()
    actions = _invoke_gui(lambda window: window.ai_list_actions(keyword))
    return {"count": len(actions), "actions": actions}


# —— 软件内部 computer use：窗口/控件检查与操作（主线程执行；不模拟系统鼠标键盘）——

def _visible_top_windows(main_window) -> list:
    from PySide6.QtWidgets import QApplication
    return [w for w in QApplication.topLevelWidgets() if w.isVisible()]


def _window_brief(w) -> dict:
    from PySide6.QtWidgets import QDialog
    return {"title": w.windowTitle(), "class": type(w).__name__,
            "object_name": w.objectName(), "dialog": isinstance(w, QDialog)}


def _resolve_window(main_window, selector):
    # 按标题片段/类名/objectName 找可见窗口；空选择器=当前活动对话框，其次主窗口
    from PySide6.QtWidgets import QApplication, QDialog
    selector = str(selector or "").strip()
    windows = _visible_top_windows(main_window)
    if not selector:
        modal = QApplication.activeModalWidget()
        if modal is not None and modal is not main_window:
            return modal, None
        active = QApplication.activeWindow()
        if active is not None and active.isVisible() and active is not main_window \
                and isinstance(active, QDialog) and active.isModal():
            return active, None
        modals = [w for w in windows if isinstance(w, QDialog) and w is not main_window and w.isModal()]
        if modals:
            return modals[-1], None
        # 省略 window 时不再拿 ProgressBar 之类的非模态窗口当目标，默认主窗口
        return main_window, None
    lowered = selector.lower()
    exact, partial = [], []
    for w in windows:
        title, cls, obj = w.windowTitle() or "", type(w).__name__, w.objectName() or ""
        if selector in (title, cls, obj):
            exact.append(w)
        elif lowered in title.lower() or lowered in cls.lower() or lowered in obj.lower():
            partial.append(w)
    matches = exact or partial
    if not matches:
        names = "；".join(f"{w.windowTitle() or type(w).__name__}" for w in windows)
        return None, f"没有找到窗口「{selector}」。当前可见窗口：{names}"
    if len(matches) > 1:
        names = "；".join(f"{w.windowTitle() or type(w).__name__}" for w in matches)
        return None, f"窗口「{selector}」匹配到多个（{names}），请用更精确的窗口标题"
    return matches[0], None


def _find_named_widget(win, name: str):
    from PySide6.QtWidgets import QWidget
    hits = [w for w in win.findChildren(QWidget) if w.objectName() == name]
    if not hits:
        return None, f"窗口「{win.windowTitle() or type(win).__name__}」里没有 objectName 为「{name}」的控件；可先用 gui_inspect_window 查控件名"
    if len(hits) > 1:
        return None, f"窗口「{win.windowTitle() or type(win).__name__}」里有 {len(hits)} 个同名控件「{name}」，无法确定操作哪个"
    return hits[0], None


def _widget_info(w) -> dict:
    from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QComboBox, QDoubleSpinBox,
                                   QGroupBox, QLabel, QLineEdit, QPlainTextEdit, QSpinBox,
                                   QTabWidget, QTextEdit)
    data = {"widget": w.objectName(), "type": type(w).__name__}
    text = ""
    if isinstance(w, QAbstractButton):
        text = w.text()
        data["checked"] = bool(w.isChecked())
    elif isinstance(w, QLabel):
        text = w.text()
    elif isinstance(w, QLineEdit):
        text = w.text()
        data["value"] = w.text()
    elif isinstance(w, (QTextEdit, QPlainTextEdit)):
        text = w.toPlainText()
        data["value"] = text
    elif isinstance(w, QComboBox):
        text = w.currentText()
        data["value"] = text
        data["options"] = [w.itemText(i) for i in range(min(w.count(), 50))]
        if hasattr(w, "checked_options"):
            try:
                data["checked_options"] = list(w.checked_options())
            except Exception:
                pass
    elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
        text = str(w.value())
        data["value"] = w.value()
    elif isinstance(w, QGroupBox):
        text = w.title()
    elif isinstance(w, QTabWidget):
        text = w.tabText(w.currentIndex()) if w.count() else ""
    elif isinstance(w, QAbstractItemView):
        model = w.model()
        rows = model.rowCount() if model is not None else 0
        columns = model.columnCount() if model is not None else 0
        data["rows"] = rows
        data["columns"] = columns
        text = f"{rows} 行 x {columns} 列"
    data["text"] = str(text).replace("\n", " ")[:200]
    data["enabled"] = w.isEnabled()
    data["visible"] = w.isVisible()
    return data


def _interesting_widget(w) -> bool:
    from PySide6.QtWidgets import (QAbstractButton, QComboBox, QDoubleSpinBox, QGroupBox, QLabel,
                                   QLineEdit, QPlainTextEdit, QSpinBox, QTabWidget, QTableView,
                                   QTableWidget, QTextEdit, QTreeView, QTreeWidget)
    return isinstance(w, (QAbstractButton, QLabel, QLineEdit, QTextEdit, QPlainTextEdit, QComboBox,
                          QSpinBox, QDoubleSpinBox, QGroupBox, QTabWidget, QTableWidget, QTableView,
                          QTreeWidget, QTreeView))


def _gui_list_windows(args: dict) -> dict:
    def runner(window):
        from PySide6.QtWidgets import QApplication
        items = []
        for w in _visible_top_windows(window):
            info = _window_brief(w)
            info["is_main"] = w is window
            items.append(info)
        active = QApplication.activeWindow()
        return {"count": len(items), "windows": items,
                "active": (active.windowTitle() or type(active).__name__) if active is not None else ""}
    return _invoke_gui(runner)


def _gui_inspect_window(args: dict) -> dict:
    keyword = str(args.get("keyword") or "").strip().lower()
    try:
        limit = max(1, min(500, int(args.get("limit") or 200)))
    except (TypeError, ValueError):
        limit = 200

    def runner(window):
        from PySide6.QtWidgets import QWidget
        target, err = _resolve_window(window, args.get("window"))
        if err:
            return {"error": err}
        widgets = []
        truncated = False
        for w in target.findChildren(QWidget):
            if not _interesting_widget(w):
                continue
            info = _widget_info(w)
            if not info.get("widget") and not info.get("text"):
                continue
            if keyword and keyword not in (info.get("widget", "") + " " + info.get("text", "")).lower():
                continue
            if len(widgets) >= limit:
                truncated = True
                break
            widgets.append(info)
        return {"window": _window_brief(target), "count": len(widgets),
                "widgets": widgets, "truncated": truncated,
                "hint": "widget 是 objectName：用 gui_click 点按钮 / gui_set_field 设值 / gui_read_table 读表格"}
    return _invoke_gui(runner)


def _gui_click(args: dict) -> dict:
    name = str(args.get("widget") or "").strip()
    if not name:
        raise AiToolError("缺少 widget 参数（控件 objectName，如 btnAnalyze；可先用 gui_inspect_window 查）")

    def runner(window):
        from PySide6.QtWidgets import QAbstractButton
        target, err = _resolve_window(window, args.get("window"))
        if err:
            return {"error": err}
        widget, err = _find_named_widget(target, name)
        if err:
            return {"error": err}
        if not widget.isEnabled():
            info = _widget_info(widget)
            return {"error": f"控件「{name}」当前不可用(enabled=false)（{info.get('text', '')}）"}
        if isinstance(widget, QAbstractButton):
            label = widget.text().replace("&", "")
            widget.click()
            return {"ok": True, "clicked": name, "text": label, "window": target.windowTitle()}
        if callable(getattr(widget, "click", None)):
            widget.click()
            return {"ok": True, "clicked": name, "window": target.windowTitle()}
        return {"error": f"控件「{name}」（{type(widget).__name__}）不是可点击的按钮类控件"}
    # 点击可能同步触发耗时统计（如「分析」），不限时等待主线程完成
    return _invoke_gui(runner, timeout=None)


def _gui_set_field(args: dict) -> dict:
    name = str(args.get("widget") or "").strip()
    if not name:
        raise AiToolError("缺少 widget 参数（控件 objectName）")
    if "value" not in args:
        raise AiToolError("缺少 value 参数（要设置的值）")
    value = args.get("value")

    def runner(window):
        from PySide6.QtWidgets import (QAbstractButton, QComboBox, QDoubleSpinBox, QLineEdit,
                                       QPlainTextEdit, QSpinBox, QTextEdit)
        target, err = _resolve_window(window, args.get("window"))
        if err:
            return {"error": err}
        widget, err = _find_named_widget(target, name)
        if err:
            return {"error": err}
        if not widget.isEnabled():
            return {"error": f"控件「{name}」当前不可用(enabled=false)"}
        if isinstance(widget, QAbstractButton):
            if not widget.isCheckable():
                return {"error": f"控件「{name}」不是 checkbox/radio，不能设勾选状态；要按它请用 gui_click"}
            checked = bool(value)
            widget.setChecked(checked)
            return {"ok": True, "widget": name, "checked": widget.isChecked()}
        if isinstance(widget, QLineEdit):
            widget.setText(str(value))
            return {"ok": True, "widget": name, "value": widget.text()}
        if isinstance(widget, (QTextEdit, QPlainTextEdit)):
            widget.setPlainText(str(value))
            return {"ok": True, "widget": name, "value": widget.toPlainText()[:200]}
        if isinstance(widget, QComboBox):
            if hasattr(widget, "set_checked_options"):
                # 多选下拉（如高级查找的 cbbFindChildType）：value 传类型名数组（或用逗号分隔的字符串）
                values = list(value) if isinstance(value, (list, tuple)) else [str(value)]
                values = [str(item) for item in values if str(item).strip()]
                widget.set_checked_options(values)
                return {"ok": True, "widget": name, "checked_options": list(widget.checked_options())}
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                index = int(value)
                if not 0 <= index < widget.count():
                    return {"error": f"下拉框「{name}」序号 {index} 越界（0..{widget.count() - 1}）"}
                widget.setCurrentIndex(index)
            else:
                text = str(value)
                index = widget.findText(text)
                if index < 0:
                    if not widget.isEditable():
                        options = [widget.itemText(i) for i in range(widget.count())]
                        return {"error": f"下拉框「{name}」没有选项「{text}」，可选：{options}"}
                    widget.setCurrentText(text)
                else:
                    widget.setCurrentIndex(index)
            return {"ok": True, "widget": name, "value": widget.currentText()}
        if isinstance(widget, (QSpinBox, QDoubleSpinBox)):
            try:
                widget.setValue(float(value) if isinstance(widget, QDoubleSpinBox) else int(value))
            except (TypeError, ValueError):
                return {"error": f"数值控件「{name}」的值不合法：{value!r}"}
            return {"ok": True, "widget": name, "value": widget.value()}
        return {"error": f"控件「{name}」（{type(widget).__name__}）不是可设置的输入控件"}
    return _invoke_gui(runner)


def _gui_read_table(args: dict) -> dict:
    name = str(args.get("widget") or "").strip()
    if not name:
        raise AiToolError("缺少 widget 参数（表格控件 objectName，如 tblMediaSize）")
    try:
        offset = max(0, int(args.get("offset") or 0))
        limit = max(1, min(200, int(args.get("limit") or 50)))
    except (TypeError, ValueError):
        raise AiToolError("offset/limit 必须是整数")

    def runner(window):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QTableWidget, QTableView
        _wait_for_table_fill()
        target, err = _resolve_window(window, args.get("window"))
        if err:
            return {"error": err}
        widget, err = _find_named_widget(target, name)
        if err:
            return {"error": err}
        if isinstance(widget, QTableWidget):
            total = widget.rowCount()
            cols = widget.columnCount()
            headers = []
            for c in range(cols):
                item = widget.horizontalHeaderItem(c)
                headers.append(item.text() if item else "")

            def get_row(r):
                row = []
                for c in range(cols):
                    item = widget.item(r, c)
                    row.append(item.text() if item is not None else "")
                return row
        elif isinstance(widget, QTableView):
            model = widget.model()
            total = model.rowCount() if model is not None else 0
            cols = model.columnCount() if model is not None else 0
            headers = [str(model.headerData(c, Qt.Orientation.Horizontal) or "") for c in range(cols)]

            def get_row(r):
                return [str(model.data(model.index(r, c)) or "") for c in range(cols)]
        else:
            return {"error": f"控件「{name}」（{type(widget).__name__}）不是表格控件"}

        # 主窗口的筛选/语言过滤是用 QTableView.setRowHidden 实现的：只读「可见行」，
        # 并且同时给出 total_rows（全部）与 visible_rows（筛选后），模型核对筛选结果看 visible_rows。
        visible_indices = [r for r in range(total) if not widget.isRowHidden(r)]
        visible_total = len(visible_indices)
        page = visible_indices[offset:offset + limit]
        rows = [get_row(r) for r in page]
        return {"window": target.windowTitle(), "widget": name, "columns": headers,
                "total_rows": total, "visible_rows": visible_total,
                "hidden_rows": total - visible_total,
                "offset": offset, "returned": len(rows),
                "has_more": offset + len(rows) < visible_total, "rows": rows}
    return _invoke_gui(runner)


def _gui_close_window(args: dict) -> dict:
    def runner(window):
        target, err = _resolve_window(window, args.get("window"))
        if err:
            return {"error": err}
        if target is window:
            return {"error": "这是主窗口，不能关闭；请传入要关闭的对话框 window（可用 gui_list_windows 查看）"}
        title = target.windowTitle() or type(target).__name__
        target.close()
        return {"ok": True, "closed": title}
    return _invoke_gui(runner)


def _result_file_path(raw_path) -> str:
    # 只允许读取本次任务落盘目录内的文件
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise AiToolError("缺少 result_file 参数（工具结果里返回的文件路径）")
    if not _result_dir:
        raise AiToolError("当前没有可读的结果文件目录")
    base = os.path.realpath(_result_dir)
    resolved = os.path.realpath(raw_path)
    if os.path.commonpath([resolved, base]) != base:
        raise AiToolError("result_file 只能指向本次任务生成的结果文件")
    if not os.path.isfile(resolved):
        raise AiToolError(f"结果文件不存在或已被清理：{raw_path}")
    return resolved


def _load_result_items(path: str) -> list:
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("items", "objects", "data", "results", "matched_objects", "groups"):
            if isinstance(data.get(key), list):
                return data[key]
        for item in data.values():
            if isinstance(item, list):
                return item
    return []


def _result_page(items: list, offset: int, limit: int, fields: list) -> dict:
    page = {
        "total": len(items),
        "offset": offset,
        "limit": limit,
        "has_more": offset + limit < len(items),
        "next_offset": offset + limit,
        "items": items[offset : offset + limit],
    }
    if fields:
        page["fields"] = fields
    return page


def _read_result_file(args: dict) -> dict:
    path = _result_file_path(args.get("result_file"))
    items = _load_result_items(path)
    try:
        offset = max(int(args.get("offset") or 0), 0)
        limit = int(args.get("limit") or 50)
    except (TypeError, ValueError):
        raise AiToolError("offset / limit 必须是整数")
    limit = max(limit, 1)
    raw_fields = args.get("fields")
    fields = [str(name) for name in raw_fields if str(name).strip()] if isinstance(raw_fields, list) else []
    if fields:
        # 只保留关心的字段，避免整份对象字典把单页预算撑爆
        items = [
            {name: item.get(name) for name in fields} if isinstance(item, dict) else item
            for item in items
        ]
    # 结果文件本身已是大结果的分页视图：这里按模型侧长度预算收缩单页，
    # 保证"读文件"的结果不会再被落盘一次（否则模型始终读不到内容）
    while limit > 1:
        page = _result_page(items, offset, limit, fields)
        if len(json.dumps(page, ensure_ascii=False)) <= RESULT_CHAR_LIMIT:
            return page
        limit //= 2
    return _result_page(items, offset, 1, fields)


def _group_result_file(args: dict) -> dict:
    path = _result_file_path(args.get("result_file"))
    group_by = str(args.get("group_by") or "").strip()
    if not group_by:
        raise AiToolError("缺少 group_by 参数（按哪个字段分组，如 root_id / type）")
    items = _load_result_items(path)
    counts: dict = {}
    for item in items:
        key = item.get(group_by) if isinstance(item, dict) else None
        key = str(key) if key not in (None, "") else "(未知)"
        counts[key] = counts.get(key, 0) + 1
    try:
        min_count = int(args.get("min_count") or 0)
    except (TypeError, ValueError):
        min_count = 0
    groups = [{"group": key, "count": count} for key, count in counts.items()]
    matched = (
        sorted((group for group in groups if group["count"] > min_count), key=lambda g: g["count"], reverse=True)
        if min_count > 0
        else []
    )
    return {
        "matched_count": len(matched) if min_count > 0 else None,
        "total_items": len(items),
        "group_by": group_by,
        "min_count": min_count,
        "groups": groups,
        "matched_groups": matched,
    }


def _gui_waql_query(args: dict) -> dict:
    # 走「高级查找」窗口的 WAQL 入口（main_window.find_by_waql），而不是后台执行 waql：
    # 结果会显示到主窗口表格，这里只回传 count + 前 30 个对象供模型继续用。
    waql = str(args.get("waql") or "").strip()
    if waql.startswith("$"):
        waql = waql[1:].strip()
    if not waql:
        return {"error": "缺少 waql 参数（WAQL 查询语句，例如 from type Sound where @Notes != \"\"）"}

    def runner(window):
        result = window.find_by_waql(waql)
        if not isinstance(result, dict):
            return {"ok": False, "error": "WAQL 查找没有返回结果"}
        if not result.get("ok"):
            return {"ok": False, "error": str(result.get("error") or "WAQL 查找失败（详见日志）")}
        # find_by_waql → refresh_table 是批处理异步逐行填的，等填完再取预览/计数
        _wait_for_table_fill()
        visible = window.get_visible_objects() or []
        items = []
        for obj in visible[:30]:
            try:
                items.append({"id": obj.id, "name": obj.name, "type": obj.type.value, "path": obj.path})
            except Exception:
                continue
        return {"ok": True, "count": result.get("count", len(visible)), "items": items,
                "shown": len(items), "skipped": result.get("skipped", 0),
                "note": "已通过高级查找窗口的 WAQL 入口执行并把结果放进主表格；完整列表用 gui_read_table(window='MainWindow', widget='tblWwiseObjects') 读取"}

    return _invoke_gui(runner, timeout=None)


TOOL_HANDLERS: dict[str, Callable[[dict], str]] = {
    # AI 专属（注册表/MCP 没有）：表格/大结果读写 + 主线程界面桥
    "set_table_objects": _set_table_objects,
    "read_result_file": _read_result_file,
    "group_result_file": _group_result_file,
    "gui_get_wwise_selection": _gui_get_wwise_selection,
    "gui_find_children": _gui_find_children,
    "gui_find_parent": _gui_find_parent,
    "gui_set_filter": _gui_set_filter,
    "gui_open_window": _gui_open_window,
    "gui_list_actions": _gui_list_actions,
    "gui_run_action": _gui_run_action,
    "gui_list_windows": _gui_list_windows,
    "gui_inspect_window": _gui_inspect_window,
    "gui_click": _gui_click,
    "gui_set_field": _gui_set_field,
    "gui_read_table": _gui_read_table,
    "gui_close_window": _gui_close_window,
    "gui_waql_query": _gui_waql_query,
}


def _object_ids_schema(description: str, required: bool = True) -> dict:
    # object_ids 数组参数的公共 JSON Schema
    return {
        "type": "object",
        "properties": {
            "object_ids": {
                "type": "array",
                "items": {"type": "string", "description": "Wwise 对象 GUID（来自表格上下文）"},
                "description": description,
            }
        },
        "required": ["object_ids"] if required else [],
    }


def build_tool_schemas(active_groups=None) -> list[dict]:
    # 供 chat/completions 的 tools 参数使用（function calling 格式）
    def function_schema(name: str, description: str, parameters: dict) -> dict:
        return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}

    # 先注册表（libraries/tool_registry.py，AI/MCP/手动三方共用），再拼接 AI 专属本地工具
    schemas = [
        spec.to_openai_schema()
        for spec in tool_registry.grouped_tool_specs(active_groups)
    ]
    # 只拼 AI 专属的本地工具（其余工具全部来自注册表，不再重复下发同名/同功能定义）
    schemas.extend([
        function_schema(
            "set_table_objects",
            "把对象发送到主窗口表格：默认**替换**表格当前内容，append=true 时改为追加。用户说“把结果发送到表格 / 放到表格里 / 替换表格”时用",
            {
                "type": "object",
                "properties": {
                    "object_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "要发送到表格的对象 id",
                    },
                    "append": {
                        "type": "boolean",
                        "description": "默认 false=替换表格内容；true=追加到现有内容",
                    },
                },
                "required": ["object_ids"],
            },
        ),
        function_schema(
            "read_result_file",
            "分页读取工具结果落盘文件（当工具返回 result_file 时使用）。offset/limit 控制分页，返回 total/has_more/next_offset/items；fields 可只取关心的字段（如 [\"id\",\"name\"]）让单页装下更多条目。只求计数/分组/求和时不要读文件，直接用 count_tool_items / group_tool_items / aggregate_tool_chain",
            {
                "type": "object",
                "properties": {
                    "result_file": {"type": "string", "description": "工具结果里返回的 result_file 路径"},
                    "offset": {"type": "integer", "description": "起始下标，默认 0"},
                    "limit": {"type": "integer", "description": "本次读取条数，默认 50"},
                    "fields": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选：只返回这些字段，如 [\"id\",\"name\"]；条目字段多时可显著提高单页容量",
                    },
                },
                "required": ["result_file"],
            },
        ),
        function_schema(
            "group_result_file",
            "对工具结果落盘文件按字段分组统计（如按 root_id 统计每个对象下有多少条），min_count 可只保留数量大于该值的分组并返回 matched_count",
            {
                "type": "object",
                "properties": {
                    "result_file": {"type": "string", "description": "工具结果里返回的 result_file 路径"},
                    "group_by": {"type": "string", "description": "分组字段，如 root_id / parent_id / type"},
                    "min_count": {"type": "integer", "description": "可选：只保留数量大于该值的分组"},
                },
                "required": ["result_file", "group_by"],
            },
        ),
        function_schema(
            "gui_get_wwise_selection",
            "软件界面操作：等同点击「获取Wwise选中对象」按钮，把 Wwise 当前选中的对象取到表格（无需参数）",
            {"type": "object", "properties": {}},
        ),
        function_schema(
            "gui_find_children",
            "软件界面操作：等同点击「查找下级」按钮（可按递归/保留原始层级选项），用表格内对象的下级替换表格内容",
            {
                "type": "object",
                "properties": {
                    "recursive": {"type": "boolean", "default": True, "description": "是否递归查找全部下级"},
                    "keep_self": {"type": "boolean", "default": False, "description": "是否保留原始对象"},
                },
            },
        ),
        function_schema(
            "gui_find_parent",
            "软件界面操作：等同点击「查找上级」按钮（可按递归/保留原始层级选项），用上级替换表格内容",
            {
                "type": "object",
                "properties": {
                    "recursive": {"type": "boolean", "default": True, "description": "是否递归查到最上层"},
                    "keep_self": {"type": "boolean", "default": False, "description": "是否保留原始对象"},
                },
            },
        ),
        function_schema(
            "gui_set_filter",
            "软件界面操作：等同在表格筛选区输入关键字/选择类型/勾选选项并应用筛选。object_type 必须是 WwiseObjectType 枚举名（如 Sound / Event / RandomSequenceContainer；随机容器不是 RandomContainer），写错会返回错误并列出可选值。注意：这只是对当前表格做筛选，不会按类型重新查找子对象；要「找出某类型的所有子对象」请走高级查找窗口（gui_open_window(\"advanced_find\") → gui_set_field(cbbFindChildType=[...]) → gui_click(btnFindChildType)）",
            {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "筛选关键字（支持 ; 多条件、-排除、=全字匹配）"},
                    "object_type": {"type": ["string", "array"], "description": "对象类型筛选：WwiseObjectType 枚举名（如 Sound / Event / RandomSequenceContainer）；可传单个字符串或数组；留空为全部类型"},
                    "only_included": {"type": "boolean", "default": False, "description": "仅显示启用对象"},
                    "case_sensitive": {"type": "boolean", "default": False, "description": "区分大小写"},
                },
            },
        ),
        function_schema(
            "gui_open_window",
            "软件界面操作：打开软件里的功能窗口（等同点菜单/按钮）。可用值：property_query(属性查询) / multi_editor(多项编辑器) / batch_rename(批量重命名) / template_replace(模板替换) / table_rename(读表重命名) / audio_silence_trim(裁剪静音) / sync_trim(同步裁剪) / loudness_adjustment(响度调整) / multi_language_compare(多语言对比) / auto_compression(自动转码设置) / media_size(媒体资源大小统计) / media_duplicate(媒体查重) / event_media_stats(EventMedia 映射统计) / wem_format_stats(WEM 格式统计) / optimize_random_count(优化随机数量) / bank_matrix(Bank分配矩阵) / project_validation(工程检查) / fill_missing_resources(填补缺失资源) / advanced_find(高级查找) / advanced_filter(高级筛选) / settings(设置)。窗口打开后可用 gui_list_windows / gui_inspect_window 查看并 gui_click 点窗口里的按钮",
            {
                "type": "object",
                "properties": {
                    "window": {"type": "string", "description": "要打开的窗口标识（见工具说明）"},
                },
                "required": ["window"],
            },
        ),
        function_schema(
            "gui_run_action",
            "软件界面操作：触发菜单里的某个 action（按 objectName，如 actTemplateReplace / actRenameByDataTable）。不确定有哪些动作时先用 gui_list_actions 查；仅当用户明确要求执行该菜单功能时使用，需 confirmed=true",
            {
                "type": "object",
                "properties": {
                    "action_name": {"type": "string", "description": "菜单 action 的 objectName"},
                    "confirmed": {"type": "boolean", "description": "用户已明确要求执行时传 true"},
                },
                "required": ["action_name", "confirmed"],
            },
        ),
        function_schema(
            "gui_list_actions",
            "软件界面操作：列出软件里的菜单动作（objectName / 名称 / 是否可用 / 使用说明），可用 keyword 过滤。用于在不确定时先发现能做什么，再用 gui_run_action 触发",
            {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "可选关键字，按动作名称或 objectName 过滤"},
                },
            },
        ),
        function_schema(
            "gui_list_windows",
            "软件界面操作：列出当前所有可见窗口/对话框（标题、类名、objectName、是否主窗口、当前活动窗口）。用于确认窗口是否已打开，再 gui_inspect_window 查控件",
            {"type": "object", "properties": {}},
        ),
        function_schema(
            "gui_inspect_window",
            "软件界面操作：列出某窗口里的控件（objectName/类型/文本/是否勾选/是否可用/下拉选项/表格行数）；包含 QTableView 对象表和可多选下拉（会带 checked_options）。先查控件名，再 gui_click / gui_set_field / gui_read_table。window 可传标题片段或类名，省略=当前模态对话框，否则主窗口；keyword 按 objectName 或文本过滤",
            {
                "type": "object",
                "properties": {
                    "window": {"type": "string", "description": "窗口标题片段/类名/objectName；省略=当前模态对话框，否则主窗口"},
                    "keyword": {"type": "string", "description": "可选：按控件 objectName 或文本过滤"},
                    "limit": {"type": "integer", "description": "最多返回控件数，默认 200"},
                },
            },
        ),
        function_schema(
            "gui_click",
            "软件界面操作：点某个窗口里的按钮/复选框（按 objectName，如 btnAnalyze）。等同用户手动点这个按钮；会先检查 enabled。不确定控件名时先 gui_inspect_window",
            {
                "type": "object",
                "properties": {
                    "window": {"type": "string", "description": "窗口标题片段/类名/objectName；省略=当前模态对话框，否则主窗口"},
                    "widget": {"type": "string", "description": "控件 objectName，如 btnAnalyze"},
                },
                "required": ["widget"],
            },
        ),
        function_schema(
            "gui_set_field",
            "软件界面操作：设置某窗口里的输入控件（QLineEdit/QTextEdit/QComboBox/QSpinBox/QCheckBox）。value 可传文本、数字或布尔；下拉框可传选项文本或序号；多选下拉（如高级查找的 cbbFindChildType）的 value 传类型名数组",
            {
                "type": "object",
                "properties": {
                    "window": {"type": "string", "description": "窗口标题片段/类名/objectName；省略=当前模态对话框，否则主窗口"},
                    "widget": {"type": "string", "description": "控件 objectName"},
                    "value": {"description": "要设置的值（字符串/数字/布尔）"},
                },
                "required": ["widget", "value"],
            },
        ),
        function_schema(
            "gui_read_table",
            "软件界面操作：读取某窗口里的表格控件（如统计结果表 tblMediaSize、主窗口对象表 tblWwiseObjects）。返回 columns、total_rows（全部行数）、visible_rows（当前筛选后可见行数）、hidden_rows、rows（可见行里的 [offset, offset+limit) 文本行，含汇总行如有）。主窗口筛选是隐藏行实现的：核对筛选结果看 visible_rows，不是 total_rows；rows 也只来自可见行。会等异步填表完成后才读",
            {
                "type": "object",
                "properties": {
                    "window": {"type": "string", "description": "窗口标题片段/类名/objectName；省略=当前模态对话框，否则主窗口"},
                    "widget": {"type": "string", "description": "表格控件 objectName，如 tblMediaSize"},
                    "offset": {"type": "integer", "description": "可见行里的起始位置，默认 0"},
                    "limit": {"type": "integer", "description": "最多返回行数，默认 50（上限 200）"},
                },
                "required": ["widget"],
            },
        ),
        function_schema(
            "gui_waql_query",
            "软件界面操作：在「高级查找」窗口的 WAQL 入口里执行 WAQL（等同填 pteWaplQuery 点 btnWaplQuery），整工程范围，命中对象会显示/替换在主窗口列表中（并清掉旧筛选）。WAQL 查找请用这个入口，不要用后端 waql_query。waql 直接写 WAQL（如 from type Sound where @Notes != \"\"），不用带 $ 前缀；返回 count 与前 30 个对象，完整列表可 gui_read_table(window='MainWindow', widget='tblWwiseObjects')",
            {
                "type": "object",
                "properties": {
                    "waql": {"type": "string", "description": "WAQL 查询语句（整工程），如 from type Sound where @Notes != \"\"；不写 $ 前缀"},
                },
                "required": ["waql"],
            },
        ),
        function_schema(
            "gui_close_window",
            "软件界面操作：关闭窗口/对话框（等同点关闭按钮）。window 省略=当前活动对话框；主窗口不能关闭",
            {"type": "object", "properties": {"window": {"type": "string", "description": "窗口标题片段/类名；省略=当前活动对话框"}}},
        ),
    ])
    # 注册表已是唯一权威；本地工具只剩 AI 专属的表格/结果读写与 gui_* 界面桥
    seen: set[str] = set()
    unique_schemas = []
    for schema in schemas:
        name = schema["function"]["name"]
        if name in seen:
            continue
        seen.add(name)
        unique_schemas.append(schema)
    return unique_schemas


def load_prompt_template() -> str:
    # 读取提示词模板（开发环境读取仓库根目录；打包后读取 _MEIPASS/_internal 内的资源）
    resource_path = path_utils.get_resource_path(PROMPT_FILE_NAME)
    try:
        with open(resource_path, encoding="utf-8") as f:
            template = f.read().strip()
        if template:
            return template
    except OSError as e:
        Logger().error(f"读取 AI 提示词模板失败：{resource_path}（{e}），使用内置兜底提示词")
    return _FALLBACK_TEMPLATE


def _extract_usage(usage: dict | None) -> dict:
    # 把 OpenAI 兼容 / DeepSeek / Anthropic 的 usage 归一化成 prompt/completion/total/cached
    u = usage if isinstance(usage, dict) else {}
    prompt = u.get("prompt_tokens")
    completion = u.get("completion_tokens")
    cached = 0
    if prompt is None:
        # Anthropic: input_tokens 只算未缓存部分
        prompt = int(u.get("input_tokens") or 0)
        prompt += int(u.get("cache_read_input_tokens") or 0)
        prompt += int(u.get("cache_creation_input_tokens") or 0)
    if completion is None:
        completion = u.get("output_tokens") or 0
    details = u.get("prompt_tokens_details")
    if isinstance(details, dict):
        cached = int(details.get("cached_tokens") or 0)
    for key in ("prompt_cache_hit_tokens", "cache_read_input_tokens"):
        try:
            cached = max(cached, int(u.get(key) or 0))
        except (TypeError, ValueError):
            pass
    try:
        prompt_i = int(prompt or 0)
    except (TypeError, ValueError):
        prompt_i = 0
    try:
        completion_i = int(completion or 0)
    except (TypeError, ValueError):
        completion_i = 0
    try:
        total_i = int(u.get("total_tokens") or 0)
    except (TypeError, ValueError):
        total_i = 0
    if total_i < prompt_i + completion_i:
        total_i = prompt_i + completion_i
    return {"prompt": prompt_i, "completion": completion_i, "total": total_i, "cached": cached}


def build_system_prompt(objects: list[WwiseObject] | None = None, max_context_objects: int = 300) -> str:
    # 只返回固定的提示词模板：不再把「当前表格对象」拼进 system，保证 system+tools 前缀稳定，
    # 才能命中服务商的 prompt prefix cache（缓存要求前缀逐 token 相同）。
    return load_prompt_template()


def build_table_context(objects: list[WwiseObject], max_context_objects: int = 300) -> str:
    # 动态的当前表格对象清单：每次请求临时附在消息末尾（不存进会话历史，避免大清单重复累积）
    total = len(objects)
    listed = objects[:max_context_objects]
    object_lines = []
    for obj in listed:
        if obj.wwise_dict:
            object_lines.append(json.dumps(
                {"id": obj.id, "name": obj.name, "type": obj.type.value, "path": obj.path},
                ensure_ascii=False,
            ))
    text = f"## 当前表格对象\n本次表格中共有 {total} 个对象"
    if total > len(listed):
        text += (
            f"，出于上下文长度限制仅列出前 {len(listed)} 个；"
            "调用工具时可传 object_ids=[\"@table\"] 指代全部表格对象，无需罗列完整 id"
        )
    else:
        text += "；调用工具时也可传 object_ids=[\"@table\"] 指代全部表格对象"
    text += "：\n" + json.dumps([json.loads(line) for line in object_lines], ensure_ascii=False)
    return text


def clean_display_content(content: str) -> str:
    # 去掉模型内部推理块，只保留面向用户的最终回答
    return _THINK_BLOCK_RE.sub("", content or "").strip()


def _extract_think(content: str) -> str:
    # 提取模型思考块（部分模型写在 <think>…</think> 里），用于日志展示
    match = re.search(r"<think>(.*?)</think>", content or "", re.DOTALL)
    return match.group(1).strip() if match else ""


def _shorten_string(text: str) -> str:
    # 路径类字段很长时保留首尾，避免单条就把字符预算吃光
    if len(text) <= MODEL_STRING_LIMIT:
        return text
    head = MODEL_STRING_LIMIT // 2
    tail = MODEL_STRING_LIMIT - head
    return f"{text[:head]}…{text[-tail:]}"


def _shrink_for_model(value, item_cap: int):
    if isinstance(value, dict):
        shrunk = {key: _shrink_for_model(item, item_cap) for key, item in value.items()}
        # 标量字段（count/total/matched_count 等）排到前面，确保被收敛时仍然可见
        scalars = {key: item for key, item in shrunk.items() if not isinstance(item, (list, dict))}
        others = {key: item for key, item in shrunk.items() if isinstance(item, (list, dict))}
        return {**scalars, **others}
    if isinstance(value, list):
        if len(value) > item_cap:
            return {
                "items": [_shrink_for_model(item, item_cap) for item in value[:item_cap]],
                "total": len(value),
                "truncated": True,
                "omitted": len(value) - item_cap,
            }
        return [_shrink_for_model(item, item_cap) for item in value]
    if isinstance(value, str):
        return _shorten_string(value)
    return value


def set_result_dir(path: str | None) -> None:
    # 指定本次任务的大结果落盘目录；None 时退回"就地收缩"模式（如 MCP 调用）
    global _result_dir, _result_counter
    _result_dir = path
    _result_counter = 0


def _cleanup_stale_result_dirs(max_age_seconds: int = 6 * 3600) -> None:
    # 清理异常退出遗留的旧结果目录（正常结束时会在任务尾部删除）
    base = tempfile.gettempdir()
    cutoff = time.time() - max_age_seconds
    try:
        names = os.listdir(base)
    except OSError:
        return
    for name in names:
        if not name.startswith(_RESULT_DIR_PREFIX):
            continue
        path = os.path.join(base, name)
        try:
            if os.path.isdir(path) and os.path.getmtime(path) < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            continue


def _next_result_path() -> str:
    global _result_counter
    _result_counter += 1
    return os.path.join(_result_dir, f"result_{_result_counter}.json")


def _offload_result(value) -> str | None:
    # 完整结果写入临时文件，返回路径；失败返回 None（调用方退回就地收缩）
    if not _result_dir:
        return None
    try:
        os.makedirs(_result_dir, exist_ok=True)
        path = _next_result_path()
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False)
    except OSError as e:
        Logger().warning(f"AI 结果落盘失败，将就地缩减：{e}")
        return None
    return path


def _result_summary(value) -> dict:
    summary = {}
    if isinstance(value, dict):
        for key in ("count", "total", "total_items", "matched_count", "scanned", "truncated"):
            item = value.get(key)
            if item is not None and not isinstance(item, (list, dict)):
                summary[key] = item
    return summary


def _offload_envelope(value, path: str) -> dict:
    items = value.get("items") if isinstance(value, dict) else value
    preview = []
    if isinstance(items, list):
        preview = [_shrink_for_model(item, MODEL_LIST_ITEM_CAP) for item in items[:3]]
    return {
        "result_file": path,
        "offloaded": True,
        **_result_summary(value),
        "preview": preview,
        "hint": (
            "结果较大，已完整写入 result_file：用 read_result_file 分页读取，"
            "或用 group_result_file 分组统计；任务结束后文件会自动删除"
        ),
    }


def _serialize_for_model(value) -> str:
    text = json.dumps(_shrink_for_model(value, MODEL_LIST_ITEM_CAP), ensure_ascii=False)
    if len(text) <= RESULT_CHAR_LIMIT:
        return text
    path = _offload_result(value)
    if path:
        return json.dumps(_offload_envelope(value, path), ensure_ascii=False)
    # 无法落盘时退回逐级收缩：10/3/0 条
    for item_cap in (10, 3, 0):
        text = json.dumps(_shrink_for_model(value, item_cap), ensure_ascii=False)
        if len(text) <= RESULT_CHAR_LIMIT:
            return text
    return json.dumps(_shrink_for_model(value, 0), ensure_ascii=False)[: RESULT_CHAR_LIMIT - 20] + "…（已截断）"




def _parse_tool_arguments(raw_arguments) -> dict:
    try:
        arguments = json.loads(raw_arguments) if raw_arguments else {}
    except ValueError:
        return {}
    return arguments if isinstance(arguments, dict) else {}


def _execute_tool_call(name: str, arguments: dict, executed: list[dict]) -> str:
    # 执行一次工具调用并返回回传给模型的结果文本（参数已解析、@token 已展开、策略闸门已放行）
    registry_spec = tool_registry.get_tool(name)
    if registry_spec is None and name not in TOOL_HANDLERS:
        return f"未知工具：{name}"
    try:
        if registry_spec is not None:
            # 注册表工具返回 JSON 兼容的结构化结果，统一转成文本回传给模型
            value = tool_registry.execute_tool(name, arguments)
            if isinstance(value, str):
                result_text = value
            elif name in NO_OFFLOAD_TOOLS:
                # 分页/元工具的结果不再落盘，宁可收缩也不能让模型读不到
                result_text = json.dumps(_shrink_for_model(value, MODEL_LIST_ITEM_CAP), ensure_ascii=False)
            else:
                result_text = _serialize_for_model(value)
        else:
            result_text = TOOL_HANDLERS[name](arguments)
            if not isinstance(result_text, str):
                result_text = _serialize_for_model(result_text)
    except tool_registry.ExecutionInterrupted as e:
        # 用户中止：向上抛出，由 agent loop 结束本次任务
        raise AIAgentStopped(str(e)) from e
    except Exception as e:
        result_text = f"工具执行失败：{e}"
        if isinstance(e, TypeError) and registry_spec is not None:
            required = registry_spec.parameters.get("required") or []
            if required:
                result_text += f"；该工具必填参数：{', '.join(required)}（请放在本次调用的参数对象里）"
    executed.append({"name": name, "arguments": arguments, "result": result_text[:200]})
    if len(result_text) > RESULT_CHAR_LIMIT:
        result_text = result_text[:RESULT_CHAR_LIMIT] + "…（结果过长，已截断）"
    return result_text


def _is_mutating_tool(name: str) -> bool:
    # 是否改动工程由注册表 spec.mutating 判定（AI 专属的 gui_run_action 等自身要求 confirmed，另行拦截）
    spec = tool_registry.get_tool(name)
    return bool(spec and spec.mutating)


# 追问上下文：AI 以提问收尾时保留本轮对话，用户回答后接着执行；
# 其它情况（正常总结/中止）下一轮重新开始，避免旧结论影响后续无关指令
_CONVERSATION_HISTORY_CAP = 60
_conversation: dict | None = None


def reset_conversation() -> None:
    global _conversation
    _conversation = None


def _looks_like_question(text: str) -> bool:
    return "？" in (text or "") or "?" in (text or "")


def _looks_like_plan_request(text: str) -> bool:
    # 方案确认轮：即使模型没用问号结尾（如「…请回复 是 开始执行」），也保留对话等用户确认
    text = text or ""
    return ("回复" in text and "是" in text) or ("是否" in text and "执行" in text) or ("帮我执行" in text)


def _conversation_seed(objects: list, prompt: str, system_prompt: str) -> tuple:
    # 整个 app 运行期间共用一个会话：不比较表格对象签名，历史始终沿用。
    # system prompt 每轮都用「当前表格对象」重建（历史里不含 system 消息），所以表格变化也没问题。
    signature = tuple(sorted(obj.id for obj in objects))
    messages = [{"role": "system", "content": system_prompt}]
    if _conversation and _conversation.get("messages"):
        messages.extend(_conversation["messages"])
    messages.append({"role": "user", "content": prompt})
    return signature, messages


def _store_conversation(signature: tuple, messages: list, content: str, force: bool = False) -> None:
    # 同一 app 会话内始终保留上下文：不管本轮结尾是不是问句、表格对象是否变化。
    global _conversation
    history = list(messages[1:])
    if content:
        history.append({"role": "assistant", "content": content})
    _conversation = {"signature": signature, "messages": history[-_CONVERSATION_HISTORY_CAP:]}


def _created_objects_for_table(created: list) -> list:
    # Folder/WorkUnit 只是为放对象搭出来的脚手架，不算"产出的对象"
    scaffold = {WwiseObjectType.Folder, WwiseObjectType.WorkUnit}
    unique: dict = {}
    for obj in created:
        if obj.type not in scaffold:
            unique[obj.id] = obj
    return list(unique.values())


def _send_created_objects_to_table(result: "AIAssistantResult", log) -> None:
    # 任务结束时把本次新建的对象发到表格，方便用户直接查看/继续处理
    created = _created_objects_for_table(waapi_utils.take_recorded_objects())
    if not created:
        return
    if any(item.get("name") == "set_table_objects" for item in result.executed_tools):
        log(f"本次任务新建了 {len(created)} 个对象（表格内容已由 AI 指定，未覆盖）")
        return
    if _table_sink is None:
        log(f"本次任务新建了 {len(created)} 个对象")
        return
    _table_sink([obj.id for obj in created], False)
    log(f"本次任务新建的 {len(created)} 个对象已发送到表格")


def run_assistant(
    prompt: str,
    objects: list[WwiseObject],
    *,
    on_log: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> AIAssistantResult:
    """与模型对话直到得到最终回复；期间自动执行模型请求的工具调用。"""
    # 连接信息：代理模式 / 官方 API 模式（含 Anthropic 原生协议）
    connection = ai_utils.resolve_connection(
        user_config.get_ai_mode(),
        user_config.get_ai_proxy_url(),
        user_config.get_ai_provider(),
        user_config.get_ai_base_url(),
    )
    model = user_config.get_ai_model()
    api_key = user_config.get_ai_api_key()
    max_turns = user_config.get_ai_max_turns()
    max_context_objects = user_config.get_ai_max_context_objects()

    system_prompt = build_system_prompt()
    conversation_signature, messages = _conversation_seed(objects, prompt, system_prompt)
    # 按用户提问关键词自动加载 skills/<name>/SKILL.md；load_skill 可在本轮内再追加
    skill_library.reset_active(skill_library.match_skills(prompt))
    auto_skill_names = sorted(skill_library.active_names())
    # 动态的表格对象上下文（不进入历史；每次请求临时附在消息末尾，让 system/历史前缀保持稳定）
    table_context_message = {"role": "user", "content": build_table_context(objects, max_context_objects)}
    # 每个用户提问的第一轮：只让模型输出操作步骤方案并弹窗确认（禁用操作类工具）；用户点「是」后才执行。
    # 对话历史会在同一会话内一直累积，所以这里不能用 len(messages) 判断是不是新提问。
    plan_only_turn = True
    # 已 load_tools 加载过的分组在同一 app 会话内一直有效（会话上下文也是持续的），
    # 不再每次提问 reset_active_groups()，否则新一轮又要重新 load_tools。
    schemas = build_tool_schemas(tool_registry.active_groups())
    result = AIAssistantResult()
    usage_total = {"prompt": 0, "completion": 0, "total": 0, "cached": 0, "calls": 0}

    def log(text: str):
        if on_log:
            on_log(text)

    def raise_if_stopped():
        if should_stop and should_stop():
            raise AIAgentStopped("已按用户要求中止 AI 处理")

    def chat_interruptible():
        # HTTP 请求在守护线程中执行，主循环可随时因中止请求退出，不等待网络超时
        holder: dict = {}
        stop_poll = 0.1

        def request():
            try:
                context_parts = [table_context_message["content"]]
                skill_text = skill_library.skills_context()
                if skill_text:
                    context_parts.append(skill_text)
                request_context = {"role": "user", "content": "\n\n".join(context_parts)}
                holder["data"] = ai_utils.chat_completion(
                    connection,
                    messages + [request_context],
                    tools=schemas,
                    model=model,
                    api_key=api_key,
                )
            except Exception as e:
                holder["error"] = e

        thread = threading.Thread(target=request, daemon=True)
        thread.start()
        while thread.is_alive():
            raise_if_stopped()
            time.sleep(stop_poll)
        if "error" in holder:
            raise holder["error"]
        return holder.get("data")

    # agent 任务级撤销组：只包住本次任务产生的写操作，异常/中止/超时也保证收尾
    undo_label = f"AI 任务：{' '.join(prompt.split())[:40]}"
    _undo_state = {"open": False}

    def _ensure_undo_open():
        if _undo_state["open"]:
            return
        if waapi_utils.begin_undo_group(undo_label):
            _undo_state["open"] = True
            log(f"已开启撤销组「{undo_label}」：本次任务的全部修改可一次性撤销")
        else:
            log("警告：未能开启撤销组，本次修改将无法一键撤销")

    def _close_undo_group():
        if _undo_state.pop("open", False):
            waapi_utils.end_undo_group(undo_label)
            log("已结束撤销组：可在 Wwise 用「撤销」一次性回退本次任务的全部修改")

    log(f"已加载 AI 提示词模板：{PROMPT_FILE_NAME}（{len(system_prompt)} 字符）")
    if auto_skill_names:
        log(f"按关键词加载技能：{', '.join(auto_skill_names)}")
    log(
        f"已发送请求到 AI（{connection['mode']}/{connection['protocol']}）{connection['chat_url']}，"
        f"表格对象 {len(objects)} 个"
    )
    # 脚本执行期间同样响应中止请求
    tool_registry.set_execution_guard(lambda: bool(should_stop and should_stop()))
    set_table_context([obj.id for obj in objects])
    _reset_approvals()
    policy = user_config.get_ai_mutation_policy()
    log(f"工程修改策略：{MUTATION_POLICY_LABELS.get(policy, policy)}")
    # 记录本次任务新建的对象，任务结束时把它们发送到表格
    waapi_utils.start_object_recording()
    _cleanup_stale_result_dirs()
    try:
        result_dir = tempfile.mkdtemp(prefix=_RESULT_DIR_PREFIX)
    except OSError:
        result_dir = None
    set_result_dir(result_dir)
    try:
        for turn in range(1, max_turns + 1):
            raise_if_stopped()
            # load_tools 可能在本轮之前加载了新分组，每轮重建一次工具列表；
            # 方案轮（用户没点「是」之前）只给「只读发现工具」：查完工具再输出步骤；不能执行。
            # 其中 search_property_schema 属于 property 分组，方案轮即使没 load 过 property 也要带上它：
            # 让模型在给用户出方案（弹窗）之前就把属性名查准，WAQL 里写确定的属性名。
            schemas = build_tool_schemas(tool_registry.active_groups())
            if plan_only_turn:
                plan_groups = set(tool_registry.active_groups()) | {"property"}
                schemas = [schema for schema in build_tool_schemas(plan_groups)
                           if (schema.get("function") or {}).get("name") in _PLAN_TURN_DISCOVERY_TOOLS]
            data = chat_interruptible()
            try:
                _u = _extract_usage(data.get("usage") if isinstance(data, dict) else None)
                for _k in ("prompt", "completion", "total", "cached"):
                    usage_total[_k] += _u[_k]
                usage_total["calls"] += 1
            except Exception:
                pass
            message = data.get("message") if isinstance(data, dict) else None
            if not isinstance(message, dict):
                raise ai_utils.AIChatError(f"AI 服务响应缺少 message 字段：{str(data)[:300]}")

            assistant_content = message.get("content") or ""
            think_text = _extract_think(assistant_content)
            if think_text:
                log(f"AI 思考（第 {turn} 轮）：{think_text}")

            tool_calls = message.get("tool_calls")
            if tool_calls:
                # 模型在调用工具前给出的计划文本（去掉 think 块）：写进日志，让用户看到它先把 toolchain 讲清楚
                plan_text = clean_display_content(assistant_content)
                if plan_text:
                    log(f"AI 计划（第 {turn} 轮）：{plan_text}")
                result.turn_count = turn
                result.tool_call_count += len(tool_calls)
                assistant_message = {
                    "role": "assistant",
                    "content": assistant_content,
                    "tool_calls": tool_calls,
                }
                messages.append(assistant_message)
                for index, call in enumerate(tool_calls):
                    function = call.get("function") or {}
                    name = function.get("name") or ""
                    arguments = _parse_tool_arguments(function.get("arguments") or "")
                    arguments, _expanded_count = _expand_special_ids(arguments)
                    if plan_only_turn and name not in _PLAN_TURN_DISCOVERY_TOOLS:
                        # 方案轮（用户还没确认）不允许执行任何操作类工具
                        tool_result = (
                            "当前还在方案阶段（用户还没在弹窗点「是」），不能调用操作类工具。"
                            "请只用 list_tool_groups / get_tool_schema / get_tool_examples / get_tool_reference / "
                            "search_property_schema 查询现有工具能不能做到，然后把操作步骤告诉用户确认。"
                        )
                        blocked = None
                    else:
                        blocked = _mutation_gate(name, arguments)
                        if blocked is not None:
                            # 策略拦截或用户未批准：不执行，也不占用撤销组
                            tool_result = blocked
                        else:
                            if _is_mutating_tool(name):
                                _ensure_undo_open()
                            tool_result = _execute_tool_call(name, arguments, result.executed_tools)
                            if _is_mutating_tool(name):
                                result.mutated = True
                    log(
                        f"第 {turn} 轮调用工具 {name}（参数：{' '.join(str(arguments).split())[:120]}"
                        f"；返回：{' '.join(tool_result.split())[:120]}）"
                    )
                    call_id = call.get("id") or f"tool_call_{turn}_{index}"
                    messages.append({
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": tool_result,
                    })
                # agent loop：提示模型根据结果继续推进，直到目标完成
                messages.append({
                    "role": "user",
                    "content": (
                        "请根据上面各工具的结果继续推进这个目标：如果还有需要查询/处理的步骤就继续调用工具，"
                        "一次可以并行请求多个工具；只有确认所有步骤都已完成、结论已核对后，才给出面向用户的中文最终总结。"
                    ),
                })
                log(f"第 {turn} 轮工具执行完成，继续推进…")
                continue

            raise_if_stopped()
            final_content = assistant_content.strip()
            result.content = final_content
            result.turn_count = turn
            if plan_only_turn and final_content and _looks_like_plan_offer(final_content):
                # 方案轮：把这段「您应该：…」弹窗给用户点是/否。
                # 是 → 把方案作为 assistant 消息 + 用户同意作为 user 消息，继续 agent loop（带工具）执行；
                # 否 → 不执行，result.content 仍是操作指引，由调用方打到日志窗口供用户手动操作。
                confirmed = _ask_plan_confirmation(final_content)
                if confirmed:
                    log("用户已确认，开始按方案执行…")
                    messages.append({"role": "assistant", "content": final_content})
                    messages.append({"role": "user", "content": "用户点击了「是」，请按上面的方案开始执行。"})
                    plan_only_turn = False
                    continue
                log("用户选择了自己操作，请按上面的步骤手动操作。")
                return result
            log(f"对话完成（共 {result.turn_count} 轮）")
            return result

    finally:
        _send_created_objects_to_table(result, log)
        _store_conversation(conversation_signature, messages, result.content)
        if usage_total["calls"]:
            cached_text = ""
            if usage_total["cached"]:
                pct = (usage_total["cached"] / usage_total["prompt"] * 100) if usage_total["prompt"] else 0
                cached_text = f"，其中缓存命中 {usage_total['cached']}（{pct:.0f}%）"
            log(
                f"本轮 AI 对话消耗：输入 {usage_total['prompt']} tokens{cached_text}、"
                f"输出 {usage_total['completion']} tokens，合计 {usage_total['total']} tokens"
                f"（模型调用 {usage_total['calls']} 次）"
            )
        tool_registry.set_execution_guard(None)
        set_table_context([])
        set_table_sink(None)
        set_confirm_sink(None)
        set_result_dir(None)
        if result_dir:
            shutil.rmtree(result_dir, ignore_errors=True)
        _close_undo_group()
    result.content = f"达到最大对话轮数（{max_turns}）仍未得到最终回复，已停止；可在 user_config.json 的 ai.max_turns 中调大。"
    log(result.content)
    return result
