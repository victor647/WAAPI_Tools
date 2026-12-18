from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QApplication, QFileDialog, QHeaderView, QMessageBox, QTreeWidgetItem

from libraries.base_dialog import BaseDialog
from libraries.multi_thread.progress_bar import ProgressBar
from libraries.utils import io_utils
from libraries.utils.log_utils import Logger
from libraries.utils import theme_utils
from libraries.utils.text_filter import TextFilter
from libraries.utils.wwise import profiler_utils, waapi_utils
from objects.wwise_object import WwiseObject
from objects.bus_item import BusItem
from objects.game_object import GameObject
from objects.rtpc_item import RtpcItem
from objects.switch_item import SwitchItem
from objects.voice import Voice
from objects.wwise_event import Event
from objects.wwise_profiler_object import WwiseProfilerObject
from ui.ProfilerAnalysis_ui import Ui_ProfilerAnalysis

# 获取快照时向 WAAPI 请求的 Voice 字段（默认只返回 3 个基本字段，不够展示）
VOICE_FIELDS = [
    "pipelineID", "playingID", "soundID",
    "objectGUID", "objectName",
    "playTargetGUID", "playTargetID", "playTargetName",
    "gameObjectID", "gameObjectName",
    "isVirtual", "isStarted", "baseVolume", "gameAuxSendVolume",
    "envelope", "normalizationGain", "lowPassFilter", "highPassFilter",
    "priority", "isForcedVirtual",
]

# 获取快照时向 WAAPI 请求的 Bus 字段
BUS_FIELDS = [
    "pipelineID", "mixBusID", "objectGUID", "objectName",
    "gameObjectID", "gameObjectName", "deviceID",
    "volume", "downstreamGain", "voiceCount", "effectCount", "depth",
]

# 连接远程 Profiler 时使用的默认主机（本机）
DEFAULT_HOST = "127.0.0.1"

# Wwise Profiler 中表示「全局」Game Object 的保留 ID
GLOBAL_GO_ID = 18446744073709551615
# 另一个 64 位保留 ID（Transport/Soundcaster）；这两个都不当作真实 Game Object 展示
RESERVED_GO_IDS = frozenset({GLOBAL_GO_ID, 18446744073709551614})

# 所有 tab 的树列布局统一：名称 / 类型 / ID / 值 / 说明
TREE_COLS = {"name": 0, "type": 1, "id": 2, "value": 3, "desc": 4}


class _ProfilerConnectWorker(QThread):
    finished_signal = Signal(dict)

    def __init__(self, host: str):
        super().__init__()
        self.host = host

    def run(self):
        try:
            ok = profiler_utils.connect_remote(host=self.host)
            status = profiler_utils.get_remote_connection_status() if ok else {}
        except Exception as e:
            Logger().debug(f"异步连接 Profiler 失败: {e}")
            status = {}
        self.finished_signal.emit(status if isinstance(status, dict) else {})


class ProfilerAnalysisWindow(BaseDialog, Ui_ProfilerAnalysis):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setupUi(self)
        # 统一的快照数据结构（WwiseObject 子类实例，各 tab 共用同一批实例）
        self._voices: list[Voice] = []
        self._rtpcs: list[RtpcItem] = []
        self._switches: list[SwitchItem] = []
        self._busses: list[BusItem] = []
        self._game_objects: list[GameObject] = []
        # 原始 dict 数据（用于导出）
        self._voice_raw: list[dict] = []
        self._rtpc_rows: list[dict] = []
        self._switch_rows: list[dict] = []
        self._bus_raw: list[dict] = []
        # 快照信息（用于导出）：Profiler 光标时间（毫秒）、实际时间
        self._snapshot_cursor_ms = None
        self._snapshot_real_time = ""
        # pipelineID -> 该 Voice 的 contribution 结果
        self._voice_contributions: dict[int, dict] = {}
        self._connected = False
        # 快照获取进度条（仅获取期间显示）
        self._snapshot_progress: ProgressBar | None = None
        # 连接 Profiler 的后台线程与等待弹窗
        self._connect_worker: _ProfilerConnectWorker | None = None
        self._connect_progress: ProgressBar | None = None
        # 获取进度上下文（progress, 起始步, 总步数），仅获取期间有值
        self._progress_context = None
        # 对象 GUID → WwiseObject 封装缓存（全窗口可跳转的 Wwise 对象都用它）
        self._object_cache: dict[str, WwiseObject | None] = {}
        # 播放目标 GUID → 播放它的 Event 列表（Event 封装）
        self._event_by_target_cache: dict[str, list[Event]] = {}
        # 快照后首次筛选前为 False（首次应用初始展开状态）
        self._filter_applied_once = False
        # SwitchGroup GUID → 其 SwitchValue 名称列表（按整型取值顺序）
        self._switch_value_cache: dict[str, list[str]] = {}
        # 主键索引
        self._voice_by_pipeline: dict = {}
        self._go_by_id: dict = {}
        self._events: dict[str, Event] = {}
        self._event_voices: dict[str, dict] = {}   # event guid -> {go_id: [Voice]}
        self._rtpc_by_key: dict[str, dict] = {}     # name -> {"item": RtpcItem, "rows": [...]}
        self._switch_by_key: dict[str, dict] = {}   # name -> {"item": SwitchItem, "rows": [...]}
        self._init_trees()
        self.setup_triggers()
        self._refresh_connection_state()

    # 打开窗口时检查一次 Profiler 连接状态：已连接则按钮显示「断开连接」
    def _refresh_connection_state(self):
        try:
            status = profiler_utils.get_remote_connection_status()
        except Exception as e:
            Logger().debug(f"检查 Profiler 连接状态失败: {e}")
            status = {}
        connected = bool(status.get("isConnected"))
        self._set_connect_state(connected)
        if connected:
            self.lblSnapshotInfo.setText(f"已连接：{status.get('status', '')}")

    # RTPC / Switch tab 的「显示全局值 / 显示默认值」勾选状态变化时重新应用筛选
    def _on_rtpc_global_filter_toggled(self, _checked: bool):
        self.apply_filter()

    # Bus tab 的 Voice / Effect 勾选状态变化时：重写值列计数 + 重新应用筛选
    def _on_bus_type_filter_toggled(self, _checked: bool):
        self._refresh_bus_info_texts()
        self.apply_filter()

    # 「显示虚声部」勾选状态变化时只重新应用筛选（保留各节点的展开状态，不重建树）
    def _on_show_virtual_toggled(self, _checked: bool):
        if self._voices:
            self.apply_filter()

    # 「2D / 3D」勾选状态变化时重新应用筛选（保留展开状态）
    def _on_voice_type_filter_toggled(self, _checked: bool):
        self.apply_filter()

    # GameObject tab 的三个类型筛选勾选状态变化时重新应用筛选；
    # 值列里的类型计数也要跟着勾选去掉，所以顺带更新各 Game Object 的信息列文本
    def _on_go_type_filter_toggled(self, _checked: bool):
        self._refresh_go_info_texts()
        self.apply_filter()

    # 按当前 Voice/RTPC/Switch 勾选状态重写各 Game Object 根节点「值 / 信息」列的计数文本
    def _refresh_go_info_texts(self):
        tree = self.treeGameObjects
        for i in range(tree.topLevelItemCount()):
            go_item = tree.topLevelItem(i)
            counts = go_item.data(0, Qt.ItemDataRole.UserRole + 1)
            if not isinstance(counts, dict):
                continue
            parts = []
            if counts.get("voice") and self.cbxShowVoice.isChecked():
                parts.append(f"Voice {counts['voice']}")
            if counts.get("rtpc") and self.cbxShowRtpc.isChecked():
                parts.append(f"RTPC {counts['rtpc']}")
            if counts.get("switch") and self.cbxShowSwitch.isChecked():
                parts.append(f"Switch {counts['switch']}")
            # 既没有 Voice/RTPC/Switch 的空 Game Object 显示 Idle
            is_empty = not (counts.get("voice") or counts.get("rtpc") or counts.get("switch"))
            go_item.setText(TREE_COLS["value"], "Idle" if is_empty else " / ".join(parts))

    # 按当前 Bus tab 的 Voice / Effect 勾选状态重写各 Bus 根节点「值 / 信息」列的计数文本
    # （计数为 0 的项不显示；与 GameObject tab 的筛选逻辑一致）
    def _refresh_bus_info_texts(self):
        tree = self.treeBusses
        for i in range(tree.topLevelItemCount()):
            bus_item = tree.topLevelItem(i)
            counts = bus_item.data(0, Qt.ItemDataRole.UserRole + 1)
            if not isinstance(counts, dict):
                continue
            parts = []
            if counts.get("voice") and self.cbxShowBusVoice.isChecked():
                parts.append(f"Voice {counts['voice']}")
            if counts.get("effect") and self.cbxShowBusEffect.isChecked():
                parts.append(f"Effect {counts['effect']}")
            bus_item.setText(TREE_COLS["value"], " / ".join(parts))

    # 只把单个节点的文字颜色改成指定颜色（黄色标记 isVirtual 的 Voice；红色标记音量低于 -60 的非虚声部）
    @staticmethod
    def _paint_item_color(item: QTreeWidgetItem, color: str):
        brush = QBrush(QColor(color))
        for col in range(item.columnCount()):
            item.setForeground(col, brush)

    @staticmethod
    def _paint_item_yellow(item: QTreeWidgetItem):
        ProfilerAnalysisWindow._paint_item_color(item, "#ffc107")

    @staticmethod
    def _paint_item_red(item: QTreeWidgetItem):
        ProfilerAnalysisWindow._paint_item_color(item, "#ff4d4f")

    def _init_trees(self):
        # 所有树都有 ID 列（名称 / [类型] / ID / 值 / 说明）：
        # Voice / Event / GameObject / Bus：名称 / 类型 / ID / 值 / 说明
        # RTPC / Switch：名称 / ID / 值 / 说明
        for tree in (self.treeVoices, self.treeEvents, self.treeGameObjects, self.treeRtpcs, self.treeSwitches, self.treeBusses):
            header = tree.header()
            cols = tree.columnCount()
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
            for i in range(1, cols - 1):
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
            if cols > 1:
                header.setSectionResizeMode(cols - 1, QHeaderView.ResizeMode.Stretch)
            tree.setColumnWidth(0, 340)
            # 行距比样式表默认略紧凑，但给列间留出一点空隙，文字不那么挤
            tree.setStyleSheet(
                "QTreeWidget { outline: 0; }"
                "QTreeWidget::item { padding: 2px 8px; min-height: 17px; }"
            )
            tree.setUniformRowHeights(True)
            tree.setIndentation(12)

    # 把毫秒时间格式化为「时:分:秒.毫秒」（从 0 起算的 Profiler 时间轴）
    @staticmethod
    def _format_ms(ms) -> str:
        if not isinstance(ms, (int, float)):
            return str(ms)
        total = int(ms)
        hours, rem = divmod(total, 3600_000)
        minutes, rem = divmod(rem, 60_000)
        seconds, millis = divmod(rem, 1000)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"

    # 数值显示：最多保留三位小数，去掉末尾多余的 0（整数显整数、1~2 位小数显 1~2 位）
    @staticmethod
    def _fmt_num(value) -> str:
        if isinstance(value, float):
            text = f"{value:.3f}".rstrip("0").rstrip(".")
            return "0" if text in ("", "-0") else text
        return str(value)

    def setup_triggers(self):
        self.btnConnectProfiler.clicked.connect(self.toggle_connection)
        self.btnGetSnapshot.clicked.connect(self.fetch_snapshot)
        self.btnGetCursorSnapshot.clicked.connect(self.fetch_cursor_snapshot)
        self.btnExport.clicked.connect(self.export_snapshot)
        # 筛选需点击按钮（或回车）才生效，输入过程中不实时筛选
        self.btnFilter.clicked.connect(self.apply_filter)
        self.iptFilter.returnPressed.connect(self.apply_filter)
        self.btnExpandAll.clicked.connect(self.expand_all_trees)
        self.btnCollapseAll.clicked.connect(self.collapse_all_trees)
        self.cbxShowVirtual.toggled.connect(self._on_show_virtual_toggled)
        self.cbxShow2D.toggled.connect(self._on_voice_type_filter_toggled)
        self.cbxShow3D.toggled.connect(self._on_voice_type_filter_toggled)
        self.cbxShowVoice.toggled.connect(self._on_go_type_filter_toggled)
        self.cbxShowRtpc.toggled.connect(self._on_go_type_filter_toggled)
        self.cbxShowSwitch.toggled.connect(self._on_go_type_filter_toggled)
        self.cbxShowGlobalRtpc.toggled.connect(self._on_rtpc_global_filter_toggled)
        self.cbxShowGlobalSwitch.toggled.connect(self._on_rtpc_global_filter_toggled)
        self.cbxShowBusVoice.toggled.connect(self._on_bus_type_filter_toggled)
        self.cbxShowBusEffect.toggled.connect(self._on_bus_type_filter_toggled)
        for tree in (self.treeVoices, self.treeEvents, self.treeGameObjects, self.treeRtpcs, self.treeSwitches, self.treeBusses):
            tree.itemDoubleClicked.connect(self._on_item_double_clicked)

    # 全部展开 / 全部收起当前所有树（四个 tab 的树都同步，切 tab 后一致）
    def expand_all_trees(self):
        for tree in (self.treeVoices, self.treeEvents, self.treeGameObjects, self.treeRtpcs, self.treeSwitches, self.treeBusses):
            tree.expandAll()

    def collapse_all_trees(self):
        for tree in (self.treeVoices, self.treeEvents, self.treeGameObjects, self.treeRtpcs, self.treeSwitches, self.treeBusses):
            tree.collapseAll()

    # 双击：ID / 值 / 类型列（有内部跳转目标）时跳到对应 tab 并选中该项；
    # 双击名称列复制名称到剪切板；只有在说明列双击才在 Wwise 工程里选中该对象
    def _on_item_double_clicked(self, item: QTreeWidgetItem, column: int):
        tree = item.treeWidget()
        cols = self._tree_columns(tree)
        if cols is None:
            return
        if column in (cols["id"], cols["value"], cols.get("type")):
            target = item.data(0, Qt.ItemDataRole.UserRole + 2)
            if isinstance(target, dict) and target.get("tab") is not None:
                self._jump_to(target)
                return
        if column == cols["name"]:
            # 双击名称列：复制名称到剪切板
            QApplication.clipboard().setText(item.text(cols["name"]))
            return
        if column != cols["desc"]:
            return
        object_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not object_id:
            return
        waapi_utils.select_objects_in_wwise([{"id": object_id}])

    # 所有树的列布局相同（统一 TREE_COLS）；不是本窗口的树返回 None
    def _tree_columns(self, tree) -> dict | None:
        if tree in (self.treeVoices, self.treeEvents, self.treeGameObjects,
                    self.treeRtpcs, self.treeSwitches, self.treeBusses):
            return TREE_COLS
        return None

    # 内部跳转：切到目标 tab，展开祖先，选中并滚动到目标行
    def _jump_to(self, target: dict):
        tab_index = target.get("tab")
        tree = target.get("tree")
        match = target.get("match")  # (column, text) 用来定位目标节点
        if tab_index is None or tree is None or not match:
            return
        self.tabWidget.setCurrentIndex(tab_index)
        found = self._find_tree_item(tree, match[0], match[1])
        if found is None:
            return
        # 展开所有祖先，保证节点可见
        parent = found.parent()
        while parent is not None:
            parent.setExpanded(True)
            parent = parent.parent()
        tree.setCurrentItem(found)
        tree.scrollToItem(found)
        tree.setFocus()

    def _find_tree_item(self, tree, column: int, text: str):
        text = str(text)

        def walk(item: QTreeWidgetItem):
            if item.isHidden():
                return None
            if item.text(column) == text or (item.data(0, Qt.ItemDataRole.UserRole + 2) or {}).get("match") == (column, text):
                return item
            for i in range(item.childCount()):
                hit = walk(item.child(i))
                if hit is not None:
                    return hit
            return None

        for i in range(tree.topLevelItemCount()):
            hit = walk(tree.topLevelItem(i))
            if hit is not None:
                return hit
        return None

    # 给节点的 ID 列设置内部跳转目标：tab 索引 + 目标树 + (匹配列, 匹配文本)
    def _set_jump(self, item: QTreeWidgetItem, tab_index: int, tree, column: int, text) -> None:
        item.setData(0, Qt.ItemDataRole.UserRole + 2, {
            "tab": tab_index, "tree": tree, "match": (column, str(text)),
        })

    # 给节点设置「跳到某个 tab 的某棵树并按匹配列为该文本选中」的跳转目标
    def _set_tree_jump(self, item: QTreeWidgetItem, tree, column: int, text) -> None:
        if text is None or tree is None:
            return
        self._set_jump(item, self._tab_index(tree), tree, column, text)

    # 按树类型给节点设置「跳到自身树、按 ID 列匹配」的默认跳转（同一 tab 内原地选中）
    def _set_self_id_jump(self, item: QTreeWidgetItem, tree, id_text) -> None:
        cols = self._tree_columns(tree)
        if cols is not None and id_text not in (None, ""):
            self._set_tree_jump(item, tree, cols["id"], id_text)

    # 各 tab 的索引（与 UI 中 tab 顺序一致）
    def _tab_index(self, tree) -> int:
        for i in range(self.tabWidget.count()):
            page = self.tabWidget.widget(i)
            if tree.parent() is page:
                return i
        return -1

    # region 连接
    def _set_connect_state(self, connected: bool):
        self._connected = connected
        self.btnConnectProfiler.setText("断开连接" if connected else "开始连接")
        # 已连接时按钮边框/文字换成主题的 warning 色（黄色），未连接恢复默认
        warning = theme_utils.get_semantic_color("warning")
        if connected and warning is not None:
            hex_color = warning.name()
            self.btnConnectProfiler.setStyleSheet(
                f"QPushButton {{ border-color: {hex_color}; color: {hex_color}; }}"
                f"QPushButton:pressed {{ background-color: {hex_color}; color: #1f1f1f; }}"
            )
        else:
            self.btnConnectProfiler.setStyleSheet("")

    def toggle_connection(self):
        # 点击按钮时先查一次当前连接状态（可能已在 Wwise 里手动连接了远程控制台），以实际状态为准
        try:
            status = profiler_utils.get_remote_connection_status()
        except Exception as e:
            Logger().debug(f"检查 Profiler 连接状态失败: {e}")
            status = {}
        connected = bool(status.get("isConnected"))
        # 已连接（按钮显示「断开连接」）：点击即断开
        if connected:
            profiler_utils.disconnect_remote()
            self._set_connect_state(False)
            self.lblSnapshotInfo.setText("已断开 Profiler 连接")
            return
        # 未连接（或查询失败）：在后台线程尝试连接本机游戏客户端，并弹出等待窗口避免界面卡死
        if self._connect_worker is not None and self._connect_worker.isRunning():
            return
        self.btnConnectProfiler.setEnabled(False)
        self._connect_progress = ProgressBar(0, "连接 Profiler", None)
        self._connect_progress.pgbSearching.setRange(0, 0)
        self._connect_progress.set_status("正在连接本机游戏客户端...")
        self._connect_progress.show()
        self._connect_progress.raise_()
        self._connect_progress.activateWindow()

        worker = _ProfilerConnectWorker(DEFAULT_HOST)
        worker.finished_signal.connect(self._on_connect_finished)
        self._connect_worker = worker
        worker.start()

    def _on_connect_finished(self, status: dict):
        if self._connect_progress is not None:
            try:
                self._connect_progress.close()
            except Exception:
                pass
            self._connect_progress = None
        self.btnConnectProfiler.setEnabled(True)
        self._connect_worker = None
        connected = bool(status.get("isConnected"))
        self._set_connect_state(connected)
        if connected:
            self.lblSnapshotInfo.setText(f"已连接：{status.get('status', '')}")
        else:
            Logger().warning("连接 Profiler 失败")
            self.lblSnapshotInfo.setText("未找到本机运行的游戏客户端")
    # endregion 连接

    # region 快照获取
    # 「获取最新快照」：time="capture"，抓包缓冲区最新时间点
    def fetch_snapshot(self):
        self._fetch_snapshot("capture")

    # 「获取光标位置快照」：先 getCookieTime 取得当前光标时间（毫秒），再以该时间点取快照
    def fetch_cursor_snapshot(self):
        self._fetch_snapshot("user")

    def _fetch_snapshot(self, cursor):
        status = profiler_utils.get_remote_connection_status()
        if not status.get("isConnected"):
            self._set_connect_state(False)
            self.lblSnapshotInfo.setText("Wwise 未连接 Profiler，请先点击「开始连接」")
            return
        self._set_connect_state(True)
        self.btnGetSnapshot.setEnabled(False)
        self.btnGetCursorSnapshot.setEnabled(False)
        # 进度条：先建一条「获取快照」的进度（总步数确定后再更新）
        progress = self._start_snapshot_progress("获取 Profiler 快照", 5)
        try:
            if isinstance(cursor, int):
                # 指定毫秒时间点
                time_param = cursor
            elif cursor == "user":
                time_param = profiler_utils.get_profiler_cursor_time("user")
                # 光标时间取不到（0/无效）时退回最新时间，避免查询报错
                if not isinstance(time_param, int) or time_param <= 0:
                    time_param = "capture"
            else:
                time_param = "capture"
            self._snapshot_progress_step(progress, 0, "查询 Voice 列表")
            voices = profiler_utils.get_profiler_voices(time=time_param, fields=VOICE_FIELDS)
            self._snapshot_progress_step(progress, 1, "查询 RTPC / Switch 列表")
            rtpcs = profiler_utils.get_profiler_rtpcs(time=time_param)
            self._snapshot_progress_step(progress, 2, "查询 GameObject 列表")
            game_objects = profiler_utils.get_profiler_game_objects(time=time_param)
            self._snapshot_progress_step(progress, 3, "查询 Bus 列表")
            busses = profiler_utils.get_profiler_busses(time=time_param, fields=BUS_FIELDS)
            cursor_ms = (time_param if isinstance(time_param, int)
                         else profiler_utils.get_profiler_cursor_time("capture"))
            # 接下来逐个 Voice 查询 contributions，再单独一步做解析
            total_steps = 4 + len(voices) + 1
            self._snapshot_progress_total(progress, total_steps)
            self._snapshot_progress_step(progress, 4, "查询 Voice 贡献链")
            self._progress_context = (progress, 4, total_steps)
            self._voice_contributions = {}
            for index, v in enumerate(voices):
                pid = v.get("pipelineID")
                self._snapshot_progress_step(progress, 4 + index,
                                             f"查询 Voice 贡献链 {index + 1}/{len(voices)}")
                if pid is not None and pid not in self._voice_contributions:
                    self._voice_contributions[pid] = profiler_utils.get_profiler_voice_contributions(pid)
            self._snapshot_progress_step(progress, 4 + len(voices), "解析快照数据")
            self._progress_context = None

            self._snapshot_cursor_ms = cursor_ms
            self._filter_applied_once = False
            self._snapshot_real_time = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            self._build_snapshot(voices, rtpcs, game_objects, busses)
            self._populate_voices()
            self._populate_events()
            self._populate_game_objects()
            self._populate_rtpcs()
            self._populate_switches()
            self._populate_busses()
            self.apply_filter()
        finally:
            self._progress_context = None
            self._stop_snapshot_progress(progress)
            self.btnGetSnapshot.setEnabled(True)
            self.btnGetCursorSnapshot.setEnabled(True)

        real_time = self._snapshot_real_time
        self.lblSnapshotInfo.setText(
            f"Voice {len(self._voices)} / RTPC {len(self._rtpc_rows)} / Switch {len(self._switch_rows)}"
            f" / Bus {len(self._busses)} / GameObject {len(self._game_objects)}"
            f" | 快照时间 {self._format_ms(cursor_ms)} | 实际时间 {real_time}"
        )

    # 显示「获取快照」进度条（获取期间置顶模态感不足，仅作为提示）
    def _start_snapshot_progress(self, title: str, total: int) -> ProgressBar:
        self._stop_snapshot_progress(self._snapshot_progress)
        self._snapshot_progress = ProgressBar(total, title, None)
        self._snapshot_progress.show()
        self._snapshot_progress.raise_()
        self._snapshot_progress.activateWindow()
        QApplication.processEvents()
        return self._snapshot_progress

    def _stop_snapshot_progress(self, progress: ProgressBar | None):
        if progress is None:
            return
        try:
            progress.close()
        except Exception:
            pass
        if self._snapshot_progress is progress:
            self._snapshot_progress = None

    # 进度条总步数在拿到 voices 之后才确定；按新的 total 重新算进度（不覆盖当前步骤文字）
    def _snapshot_progress_total(self, progress, total: int):
        if progress is None:
            return
        current = getattr(progress, "current_index", 0)
        progress.total_count = total
        progress.pgbSearching.setValue(int(current / total * 100) if total > 0 else 0)

    # 步进一次进度（index 0-based，调用方传入已完成步骤编号）
    def _snapshot_progress_step(self, progress, index: int, text: str):
        if progress is None:
            return
        progress.current_index = index
        progress.update_progress(index, text)
        QApplication.processEvents()

    # 把 WAAPI 原始数据整理成统一的数据结构（各类 WwiseObject 子类实例，各 tab 共用同一批实例）
    def _build_snapshot(self, voices: list[dict], rtpcs: list[dict],
                        game_objects: list[dict], busses: list[dict]):
        # 原始数据里先把保留的 Game Object（Transport/Soundcaster）丢掉，后续各 tab 不再出现它
        game_objects = [g for g in game_objects
                        if g.get("id") is not None and int(g.get("id")) not in RESERVED_GO_IDS]
        rtpcs = [r for r in rtpcs if r.get("gameObjectId") is None
                 or int(r["gameObjectId"]) == GLOBAL_GO_ID
                 or int(r["gameObjectId"]) not in RESERVED_GO_IDS]
        self._voice_raw = voices
        # --- GameObject 封装（register_time 来自 getGameObjects；distance 后算）
        self._game_objects = [
            GameObject(dict(g), register_time=g.get("registerTime"))
            for g in game_objects
        ]
        self._go_by_id = {int(g.id): g for g in self._game_objects}
        # 表示「全局」的占位 GameObject：只用于把 RTPC/Switch 的全局值行挂到关系里，不进 GameObject tab
        global_go = GameObject({"id": GLOBAL_GO_ID, "name": "Global"}, register_time=None)
        self._go_by_id[GLOBAL_GO_ID] = global_go
        # --- contributions（2D/3D 判断与距离都用它）；_fetch_snapshot 已逐条查好（带进度），这里直接复用
        if not isinstance(getattr(self, "_voice_contributions", None), dict):
            self._voice_contributions = {}
        for v in voices:
            pid = v.get("pipelineID")
            if pid is not None and pid not in self._voice_contributions:
                self._voice_contributions[pid] = profiler_utils.get_profiler_voice_contributions(pid)
        # --- Voice 封装：pipelineID 为主键；final_volume / object_path / is_3d 供 get_value / get_description
        self._voices = []
        for v in voices:
            pid = v.get("pipelineID")
            contrib = self._voice_contributions.get(pid) if pid is not None else None
            final_volume = contrib.get("volume") if isinstance(contrib, dict) else None
            obj_path = self._object_path(v.get("objectGUID"))
            is_3d = bool(self._collect_distances(contrib))
            self._voices.append(Voice(v, final_volume=final_volume, object_path=obj_path, is_3d=is_3d))
        self._voice_by_pipeline = {v.pipeline_id: v for v in self._voices if v.pipeline_id is not None}
        # --- 各 GameObject 的 distance（该 GameObject 上 3D Voice 的最大 AttenuationDistance）
        for v in voices:
            go_id = v.get("gameObjectID")
            go = self._go_by_id.get(int(go_id)) if go_id is not None else None
            if go is None:
                continue
            dists = self._collect_distances(self._voice_contributions.get(v.get("pipelineID"), {}))
            if dists:
                go.distance = max(dists) if go.distance is None else max(go.distance, max(dists))
        # --- Bus / RTPC / Switch 封装
        self._bus_raw = busses
        self._busses = [BusItem(b) for b in busses if b.get("objectGUID") or b.get("pipelineID")]
        self._switch_rows, self._rtpc_rows = [], []
        for row in rtpcs:
            (self._switch_rows if self._is_switch(row.get("id")) else self._rtpc_rows).append(row)
        self._rtpc_by_key = {}
        for row in self._rtpc_rows:
            key = str(row.get("name") or row.get("id") or "")
            entry = self._rtpc_by_key.setdefault(key, {"obj": RtpcItem({"id": row.get("id", ""),
                                                                     "name": row.get("name", ""),
                                                                     "path": ""}),
                                                      "rows": []})
            entry["rows"].append(row)
        self._switch_by_key = {}
        for row in self._switch_rows:
            key = str(row.get("name") or row.get("id") or "")
            entry = self._switch_by_key.setdefault(key, {"obj": SwitchItem({"id": row.get("id", ""),
                                                                           "name": row.get("name", ""),
                                                                           "path": ""}),
                                                         "rows": []})
            entry["rows"].append(row)
        # --- RTPC / Switch 包装对象取 Wwise 工程真实信息（type/path），并按聚合后的 rows 计算 value_text；
        # 同时建立对象间关系：GameObject.rtpcs/switches <-> RtpcItem/SwitchItem.game_objects
        for entry in self._rtpc_by_key.values():
            obj: RtpcItem = entry["obj"]
            real = self._wwise_object(obj.id)
            if real is not None:
                obj.wwise_dict.update({"type": real.wwise_dict.get("type", ""),
                                       "path": real.path, "name": real.name or obj.name})
            rows = entry["rows"]
            only_global = all(r.get("gameObjectId") is not None
                              and int(r["gameObjectId"]) == GLOBAL_GO_ID for r in rows)
            # GameObject N 只统计真实 Game Object，Global 不算
            go_rows = [r for r in rows if r.get("gameObjectId") is None
                       or int(r["gameObjectId"]) != GLOBAL_GO_ID]
            obj.value_text = (self._fmt_num(rows[0].get("value")) if only_global
                              else f"GameObject {len(go_rows)}")
            for r in rows:
                go = self._go_by_id.get(int(r["gameObjectId"])) if r.get("gameObjectId") is not None else None
                if go is None:
                    continue
                if obj not in go.rtpcs:
                    go.rtpcs.append(obj)
                if go not in obj.game_objects:
                    obj.game_objects.append(go)
                obj.game_object_values.setdefault(int(r["gameObjectId"]), []).append(r.get("value"))
        for entry in self._switch_by_key.values():
            obj = entry["obj"]
            # SwitchValue 名称换算（整型取值 -> 开关值名）
            obj.value_name_resolver = self._switch_value_name
            real = self._wwise_object(obj.id)
            if real is not None:
                obj.wwise_dict.update({"type": real.wwise_dict.get("type", ""),
                                       "path": real.path, "name": real.name or obj.name})
            rows = entry["rows"]
            only_global = all(r.get("gameObjectId") is not None
                              and int(r["gameObjectId"]) == GLOBAL_GO_ID for r in rows)
            obj.values = [r.get("value") for r in rows]
            # GameObject N 只统计真实 Game Object，Global 不算
            go_rows = [r for r in rows if r.get("gameObjectId") is None
                       or int(r["gameObjectId"]) != GLOBAL_GO_ID]
            obj.value_text = (self._switch_value_name(obj.id, rows[0].get("value")) if only_global
                              else f"GameObject {len(go_rows)}")
            for r in rows:
                go = self._go_by_id.get(int(r["gameObjectId"])) if r.get("gameObjectId") is not None else None
                if go is None:
                    continue
                if obj not in go.switches:
                    go.switches.append(obj)
                if go not in obj.game_objects:
                    obj.game_objects.append(go)
                obj.game_object_values.setdefault(int(r["gameObjectId"]), []).append(r.get("value"))
        for bus in self._busses:
            real = self._wwise_object(bus.id)
            if real is not None:
                bus.wwise_dict.update({"type": real.wwise_dict.get("type", ""),
                                       "path": real.path, "name": real.name or bus.name})
        # --- Voice 归属关系：Voice.game_object / Voice.buses 反向引用；GameObject.voices / Bus.voices 正向列表
        for v in self._voices:
            go = self._go_by_id.get(int(v.game_object_id)) if v.game_object_id is not None else None
            if go is not None:
                v.game_object = go
                if v not in go.voices:
                    go.voices.append(v)
        bus_by_name = {bus.name: bus for bus in self._busses if bus.name}
        for v in self._voices:
            for obj_name in self._contribution_object_names(self._voice_contributions.get(v.pipeline_id)):
                bus = bus_by_name.get(obj_name)
                if bus is not None:
                    if v not in bus.voices:
                        bus.voices.append(v)
                    if bus not in v.buses:
                        v.buses.append(bus)
        # --- Event 封装：由 Voice 的 playTargetGUID 反查得到的 Event（Wwise Event 对象）；
        # Event 身上挂着哪些 Game Object/Voice 存到 Event 对象，Voice 也反向记录所属 Event
        self._events = {}
        for v in self._voices:
            for ev in self._events_by_target(v.raw.get("playTargetGUID")):
                eid = ev.id
                event_obj = self._events.setdefault(eid, ev)
                go_id = v.game_object_id
                event_obj.game_object_voices.setdefault(go_id, []).append(v)
                if event_obj not in v.events:
                    v.events.append(event_obj)
        for event_obj in self._events.values():
            go_voices = event_obj.game_object_voices
            a = [v.playing_id for vs in go_voices.values() for v in vs if v.playing_id is not None]
            uniq = []
            for p in a:
                if str(p) not in uniq:
                    uniq.append(str(p))
            event_obj.playing_ids = uniq
            event_obj.game_object_count = len(go_voices)
            event_obj.game_object_voices = {int(g): list(vs) for g, vs in go_voices.items()
                                            if g is not None}
    # endregion 快照获取

    # region 填充
    def _go_map(self) -> dict[int, "GameObject"]:
        return self._go_by_id

    def _go_name(self, go_id: int, voices: list | None = None) -> str:
        go = self._go_by_id.get(go_id)
        if go is not None and go.name:
            return str(go.name)
        for v in (voices or []):
            raw = v.raw if isinstance(v, Voice) else v
            if raw.get("gameObjectID") == go_id and raw.get("gameObjectName"):
                return str(raw["gameObjectName"])
        return ""

    # 某个 Voice 是否为 3D：contributions 里能取到 AttenuationDistance 的距离即 3D，取不到算 2D
    def _voice_is_3d(self, voice) -> bool:
        pid = voice.pipeline_id if isinstance(voice, Voice) else voice.get("pipelineID")
        if pid is None:
            return False
        contrib = self._voice_contributions.get(pid)
        if not isinstance(contrib, dict) or not contrib:
            # 未缓存的 Voice 主动查一次（正常 populate 时都会缓存）
            contrib = profiler_utils.get_profiler_voice_contributions(pid)
            self._voice_contributions[pid] = contrib
        return bool(self._collect_distances(contrib))

    # 从 contributions 递归收集 AttenuationDistance 的 driverValue（距离）
    def _collect_distances(self, contrib: dict) -> list[float]:
        distances: list[float] = []

        def walk(obj: dict):
            for param in obj.get("parameters", []) or []:
                if str(param.get("reason", "")).lower() == "attenuationdistance":
                    dv = param.get("driverValue")
                    if isinstance(dv, (int, float)):
                        distances.append(float(dv))
            for child in obj.get("children", []) or []:
                walk(child)

        if isinstance(contrib, dict):
            for obj in contrib.get("objects", []) or []:
                walk(obj)
        return distances

    def _visible_voices(self) -> list[Voice]:
        show_virtual = self.cbxShowVirtual.isChecked()
        show_2d = self.cbxShow2D.isChecked()
        show_3d = self.cbxShow3D.isChecked()
        result = []
        for v in self._voices:
            if not show_virtual and v.is_virtual:
                continue
            if show_2d != show_3d:
                is_3d = self._voice_is_3d(v)
                if is_3d and not show_3d:
                    continue
                if not is_3d and not show_2d:
                    continue
            result.append(v)
        return result

    def _populate_voices(self):
        self.treeVoices.clear()
        for v in self._visible_voices():
            raw = v.raw
            go_id = v.game_object_id
            go = self._go_by_id.get(int(go_id)) if go_id is not None else None
            go_label = (go.name if go is not None and go.name else "") or raw.get("gameObjectName") or ""
            pid = v.pipeline_id
            contrib = self._voice_contributions.get(pid) if pid is not None else None
            distances = self._collect_distances(contrib)
            # 名称只显示 objectName；五列：名称 / 类型 / ID / 值 / 说明
            title = str(raw.get("objectName") or raw.get("objectGUID") or "")
            voice_item = QTreeWidgetItem(self.treeVoices, [
                title, "Voice", str(pid or ""), "", go_label,
            ])
            self._set_self_id_jump(voice_item, self.treeVoices, pid)
            # 双击 Voice 节点在 Wwise 里选中发声对象；另存 Voice 实例供 2D/3D、虚声部筛选判断
            voice_item.setData(0, Qt.ItemDataRole.UserRole, raw.get("objectGUID"))
            voice_item.setData(0, Qt.ItemDataRole.UserRole + 1, v)
            is_virtual = v.is_virtual

            # SoundObject / PlayTarget：包成 WwiseProfilerObject，各列走基类默认逻辑
            # （type = Wwise 对象类型、id = GUID、value = 对象名、description = Path=...）
            # SoundObject 行的 ID 列显示声部的 soundID（SoundObject 维度的 id）
            sound_guid = raw.get("objectGUID")
            sound_prof_obj = self._as_profiler_object(sound_guid)
            sound_item = QTreeWidgetItem(voice_item, [
                "SoundObject", sound_prof_obj.get_type() if sound_prof_obj else "Object",
                str(raw.get("soundID") or ""),
                str(raw.get("objectName") or ""),
                sound_prof_obj.get_description() if sound_prof_obj else "",
            ])
            sound_item.setData(0, Qt.ItemDataRole.UserRole, sound_guid)

            target_guid = raw.get("playTargetGUID")
            target_prof_obj = self._as_profiler_object(target_guid)
            target_item = QTreeWidgetItem(voice_item, [
                "PlayTarget", target_prof_obj.get_type() if target_prof_obj else "Object", "",
                str(raw.get("playTargetName") or ""),
                target_prof_obj.get_description() if target_prof_obj else "",
            ])
            target_item.setData(0, Qt.ItemDataRole.UserRole, target_guid)

            # AudioEvent：通过引用反查引用该 target 的 Event；行显示该 Voice 的 playingID，
            # Event 名 / 路径走 Event 对象上的 getter
            event_infos = self._events_by_target(target_guid)
            for event_obj in event_infos or []:
                # 引用节点展示：ID 列是该 Voice 的 playingID，值列是 Event 名（传 voice 走 Event 的 getter）
                event_item = QTreeWidgetItem(voice_item, [
                    "AudioEvent", event_obj.get_type(), str(event_obj.get_id(v) or ""),
                    event_obj.get_value(v), event_obj.get_description(),
                ])
                if event_obj.id:
                    event_item.setData(0, Qt.ItemDataRole.UserRole, event_obj.id)
                    # 跳到 Event tab 对应的 Event 行
                    self._set_tree_jump(event_item, self.treeEvents, TREE_COLS["name"], event_obj.get_value(v))
            if not event_infos:
                QTreeWidgetItem(voice_item, ["AudioEvent", "Event", str(raw.get("playingID") or ""), "", ""])

            # GameObject：ID 列是 go id，值列是名字；说明列统一走 GameObject.get_description()
            go_item = QTreeWidgetItem(voice_item, [
                "GameObject", "Object", str(go_id) if go_id is not None else "",
                go_label, go.get_description() if go is not None else "",
            ])
            if go_id is not None:
                self._set_tree_jump(go_item, self.treeGameObjects, TREE_COLS["id"], str(go_id))

            # Volume 分组：仅展示该 Voice 的自身音量字段（不含滤波，滤波单独成组）
            volume_keys = ("baseVolume", "gameAuxSendVolume", "envelope", "normalizationGain")
            volume_total = 0.0
            has_volume_value = False
            for k in volume_keys:
                val = raw.get(k)
                if isinstance(val, (int, float)):
                    has_volume_value = True
                    volume_total += float(val)
            volume_value_text = self._fmt_num(volume_total) if has_volume_value else ""
            volume_item = QTreeWidgetItem(voice_item, ["Volume", "dict", "", volume_value_text, ""])
            for k in volume_keys:
                QTreeWidgetItem(volume_item, [
                    k, self._value_type_name(raw.get(k)), "", self._fmt_num(raw.get(k)), "",
                ])
            # 滤波单独成组
            filter_item = QTreeWidgetItem(voice_item, [
                "Filter", "dict", "",
                f"LPF={self._fmt_num(raw.get('lowPassFilter'))} HPF={self._fmt_num(raw.get('highPassFilter'))}", "",
            ])
            QTreeWidgetItem(filter_item, [
                "lowPassFilter", self._value_type_name(raw.get("lowPassFilter")), "",
                self._fmt_num(raw.get("lowPassFilter")), "",
            ])
            QTreeWidgetItem(filter_item, [
                "highPassFilter", self._value_type_name(raw.get("highPassFilter")), "",
                self._fmt_num(raw.get("highPassFilter")), "",
            ])

            # 其余字段（pipelineID 已在根节点 ID 列展示；playingID 在 AudioEvent 行 ID 列；
            # soundID 在 SoundObject 行 ID 列，这里都不再重复）
            is_virtual_field_item = None
            for key in ("priority", "isStarted", "isVirtual", "isForcedVirtual"):
                field_item = QTreeWidgetItem(voice_item, [
                    key, self._value_type_name(raw.get(key)), "", str(raw.get(key)), "",
                ])
                if key == "isVirtual":
                    is_virtual_field_item = field_item

            # 根节点（收起时的视图）：值列显示 2D/3D + contribution 最终 volume；
            # 说明列显示 GameObject=xxx，3D 时再拼上 Distance=xxx
            space_tag = "3D" if distances else "2D"
            final_volume = contrib.get("volume") if isinstance(contrib, dict) else None
            final_volume_text = self._fmt_num(final_volume) if isinstance(final_volume, (int, float)) else ""
            voice_item.setText(TREE_COLS["value"],
                               f"{space_tag} Volume={final_volume_text}" if final_volume_text else space_tag)
            desc_parts = [f"GameObject={go_label}"]
            if distances:
                desc_parts.append(f"Distance={self._fmt_num(max(distances))}")
            voice_item.setText(TREE_COLS["desc"], "  ".join(desc_parts))
            # OutputBus 放在 Volume 之上（需要先有 contributions 数据）
            self._insert_voice_bus_info(voice_item, contrib)
            self._fill_contributions(voice_item, contrib, final_volume if isinstance(final_volume, (int, float)) else 0.0)

            # 虚拟声部：只把根节点和 isVirtual 这一行文字标黄，其余子项保持默认颜色；
            # 非虚声部且最终音量低于 -60 dB：根节点标红
            if is_virtual:
                self._paint_item_yellow(voice_item)
                if is_virtual_field_item is not None:
                    self._paint_item_yellow(is_virtual_field_item)
            elif isinstance(final_volume, (int, float)) and final_volume < -60:
                self._paint_item_red(voice_item)

    # 在 Voice 节点里插入 OutputBus（放在 Volume 之上）：显示该 Voice 直接所在的 Bus ——
    # contributions 的 objects[] 里命中的最后一个 Bus（最深层的那个，不是最浅的 Master）。
    # ID 列是 Bus 的 pipelineID，说明列是 Bus 的 Path=xxx
    def _insert_voice_bus_info(self, parent: QTreeWidgetItem, contrib: dict):
        if not contrib or not self._busses:
            return None
        bus_by_name = {bus.name: bus for bus in self._busses if bus.name}
        direct_name = None
        for obj in contrib.get("objects", []) or []:
            name = str(obj.get("name") or "")
            if name in bus_by_name:
                direct_name = name  # 遍历到底，取最后一个（最深的）命中的 Bus
        if direct_name is None:
            return None
        bus = bus_by_name[direct_name]
        # 先建好节点再加进 parent（parent 已有子节点），最后移到最前面放在 Volume 之上
        item = QTreeWidgetItem(["OutputBus", "Bus", str(bus.get_id() or ""),
                                direct_name, bus.get_description()])
        item.setData(0, Qt.ItemDataRole.UserRole, bus.id)
        # 跳到 Bus tab 按 Bus 的 pipelineID 匹配（Bus 树 ID 列现在是 pipelineID）
        self._set_tree_jump(item, self.treeBusses, TREE_COLS["id"], bus.pipeline_id)
        parent.insertChild(0, item)
        return item

    def _fill_contributions(self, parent: QTreeWidgetItem, contrib: dict,
                            volume_total: float | None = None):
        if not contrib:
            QTreeWidgetItem(parent, ["Contributions", "dict", "", "", "No contribution data"])
            return
        # 数值全为 0 的字段不展示（volume / LPF / HPF 任一非 0 才显示该项）
        def _nonzero_parts(values: dict) -> str:
            parts = []
            for label, val in values.items():
                if isinstance(val, (int, float)) and val == 0:
                    continue
                parts.append(f"{label}={self._fmt_num(val)}")
            return " ".join(parts)

        summary_parts = _nonzero_parts({
            "volume": contrib.get("volume"), "LPF": contrib.get("LPF"), "HPF": contrib.get("HPF")})
        summary = QTreeWidgetItem(parent, ["Contributions", "dict", "", summary_parts, ""])
        volume = contrib.get("volume")
        # 最终 volume 低于 -48 dB 视为可能听不见
        if isinstance(volume, (int, float)) and volume < -48:
            summary.setText(TREE_COLS["desc"], "Very low volume, may be inaudible")
        # 从 contributions 的 children 里找 AttenuationDistance 的 driverValue，即该 Voice 的 GameObject 到监听器的距离
        distances = self._collect_distances(contrib)
        if distances:
            text = f"Distance={self._fmt_num(max(distances))}"
            # 多 Game Object 的 Voice（如 Listener 层多组）并列显示各自距离，去重
            uniq = sorted({self._fmt_num(d) for d in distances}, key=lambda s: float(s))
            if len(uniq) > 1:
                text = "Distance=" + " / ".join(uniq)
            if summary.text(TREE_COLS["desc"]):
                summary.setText(TREE_COLS["desc"], f"{text} | {summary.text(TREE_COLS['desc'])}")
            else:
                summary.setText(TREE_COLS["desc"], text)
        # 递归展开 objects 与 children：距离衰减 / 监听器层在 children 里
        def add_obj(container: QTreeWidgetItem, obj: dict):
            obj_parts = _nonzero_parts({
                "volume": obj.get("volume"), "LPF": obj.get("LPF"), "HPF": obj.get("HPF")})
            params = obj.get("parameters", []) or []
            non_zero_params = [
                param for param in params
                if not (isinstance(param.get("value"), (int, float)) and param.get("value") == 0)
            ]
            children = obj.get("children", []) or []
            if not obj_parts and not non_zero_params and not children:
                return None
            obj_item = QTreeWidgetItem(container, [
                str(obj.get("name", "")), "Layer", "", obj_parts, "",
            ])
            for param in non_zero_params:
                driver = param.get("driver")
                driver_obj = self._wwise_object(driver) if self._is_guid(driver) else None
                driver_value = param.get("driverValue")
                # State/Switch 的 driverValue 是对象 GUID，显示名称；RTPC 的 driverValue 是数值，照常格式化
                if self._is_guid(driver_value):
                    dv_obj = self._wwise_object(driver_value)
                    driver_value_text = (dv_obj.name if dv_obj is not None and dv_obj.name else "") or driver_value
                else:
                    driver_value_text = self._fmt_num(driver_value)
                param_parts = [f"value={self._fmt_num(param.get('value'))}"]
                if driver_value_text not in ("", "None", "0"):
                    param_parts.append(f"driverValue={driver_value_text}")
                driver_desc = self._obj_path_text(driver_obj) if driver_obj is not None else self._path_text(0, driver)
                param_item = QTreeWidgetItem(obj_item, [
                    str(param.get("propertyType", "")), "Driver", "",
                    " ".join(param_parts),
                    f"reason={param.get('reason')} {driver_desc}",
                ])
                if driver and self._is_guid(driver):
                    param_item.setData(0, Qt.ItemDataRole.UserRole, driver)
                if self._is_guid(driver_value):
                    param_item.setData(TREE_COLS["desc"], Qt.ItemDataRole.UserRole, driver_value)
            for child in children:
                add_obj(obj_item, child)
            return obj_item

        # 非零层级优先展示；整棵子树都为 0 时至少保留一条提示，避免“看起来是空的”
        for obj in contrib.get("objects", []):
            add_obj(summary, obj)
        if summary.childCount() == 0:
            QTreeWidgetItem(summary, ["(all layers are 0, hidden)", "", "", "", ""])

    # driver 是否为 Wwise 对象 GUID（以 { 开头）；字符串型 driver（如 AttenuationDistance）无法定位
    @staticmethod
    def _is_guid(value) -> bool:
        return isinstance(value, str) and value.startswith("{") and value.endswith("}")

    # 值在类型列里显示的具体类型名（python 类型 -> int/float/bool/str/None）
    @staticmethod
    def _value_type_name(value) -> str:
        if value is None:
            return "None"
        if isinstance(value, bool):
            return "bool"
        if isinstance(value, int):
            return "int"
        if isinstance(value, float):
            return "float"
        if isinstance(value, str):
            return "str"
        return type(value).__name__

    # 对象 GUID → WwiseObject 封装（带缓存；查不到返回 None）
    def _wwise_object(self, object_id) -> WwiseObject | None:
        if not object_id:
            return None
        key = str(object_id).upper()
        if key in self._object_cache:
            return self._object_cache[key]
        obj = None
        try:
            obj = waapi_utils.get_full_info_from_obj_id(object_id)
            if not (obj and obj.is_valid):
                obj = None
        except Exception as e:
            Logger().debug(f"解析 Wwise 对象失败 {object_id}: {e}")
        self._object_cache[key] = obj
        return obj

    # 把 Wwise 工程对象（WwiseObject）包成 WwiseProfilerObject，使 SoundObject/PlayTarget 等
    # 末端叶子行也走统一的 get_type/get_id/get_value/get_description 接口（基类默认逻辑）
    def _as_profiler_object(self, object_id) -> WwiseProfilerObject | None:
        obj = self._wwise_object(object_id)
        if obj is None:
            return None
        prof = WwiseProfilerObject(dict(obj.wwise_dict or {}))
        return prof

    # WwiseObject 的类型名（Sound / SwitchContainer / Event 等）；无法解析时返回空串
    @staticmethod
    def _type_name(obj: WwiseObject | None) -> str:
        if obj is None:
            return ""
        try:
            if obj.type is None:
                return ""
            return getattr(obj.type, "name", str(obj.type))
        except Exception:
            return ""

    # 对象的工程路径（Path=xxx）；无对象返回空串
    def _obj_path_text(self, obj: WwiseObject | None) -> str:
        if obj is None:
            return ""
        return self._path_text(0, obj.path or "")

    # 通过 Wwise 引用反查：哪些 Event 的 Action.Target 指向该对象（即该对象被哪些 AudioEvent 播放）
    # 返回 [Event]（WwiseObject 子类），按 target GUID 缓存
    def _events_by_target(self, target_guid: str | None) -> list["Event"]:
        if not target_guid:
            return []
        key = str(target_guid).upper()
        if key in self._event_by_target_cache:
            return self._event_by_target_cache[key]
        events: list[Event] = []
        try:
            target = self._wwise_object(target_guid)
            if target is not None and target.is_valid:
                # get_object_references 返回引用该对象的对象（EventAction、SoundBank 等），取其中的 EventAction 并上溯到 Event
                for reference in waapi_utils.get_object_references(target):
                    if self._type_name(reference) != "EventAction":
                        continue
                    event = waapi_utils.get_parent_object(reference)
                    if not event or not event.name:
                        continue
                    if any(x.id == event.id for x in events):
                        continue
                    events.append(Event(dict(event.wwise_dict)))
        except Exception as e:
            Logger().debug(f"反查 Event 失败 {target_guid}: {e}")
        self._event_by_target_cache[key] = events
        return events

    def _populate_game_objects(self):
        self.treeGameObjects.clear()
        all_go_ids = sorted(set(self._go_by_id) - RESERVED_GO_IDS)
        for go_id in all_go_ids:
            go = self._go_by_id.get(go_id)
            if go is None:
                continue
            # 关系来自 GameObject 对象自身：go.voices / go.rtpcs / go.switches
            go_voices = list(go.voices)
            go_rtpcs = list(go.rtpcs)
            go_switches = list(go.switches)
            go_name = go.name or self._go_name(go_id, go_voices)
            # 信息列只显示存在的类型（数量为 0 的类型不显示）；
            # 对应类型筛选 checkbox 未勾选时，值列里也不显示该类型
            parts = []
            if go_voices and self.cbxShowVoice.isChecked():
                parts.append(f"Voice {len(go_voices)}")
            if go_rtpcs and self.cbxShowRtpc.isChecked():
                parts.append(f"RTPC {len(go_rtpcs)}")
            if go_switches and self.cbxShowSwitch.isChecked():
                parts.append(f"Switch {len(go_switches)}")
            # 既没有 Voice 也没有 RTPC/Switch 的 Game Object（只注册未使用）也显示出来，整行标黄，
            # 值 / 信息列显示 Idle
            is_empty_go = not (go_voices or go_rtpcs or go_switches)
            go_item = QTreeWidgetItem(self.treeGameObjects, [
                f"{go_name or '(Unknown)'}", go.get_type(), str(go.get_id()),
                "Idle" if is_empty_go else " / ".join(parts), go.get_description(),
            ])
            if is_empty_go:
                self._paint_item_yellow(go_item)
            go_item.setData(0, Qt.ItemDataRole.UserRole, None)
            self._set_self_id_jump(go_item, self.treeGameObjects, go_id)
            # 保存各类型计数，供筛选 checkbox 变化时重写信息列
            go_item.setData(0, Qt.ItemDataRole.UserRole + 1, {
                "id": go_id,
                "voice": len(go_voices),
                "rtpc": len(go_rtpcs),
                "switch": len(go_switches),
            })
            for v in go_voices:
                voice_child = self._voice_tree_item(v)
                # 说明列统一走 Voice.get_description()（SoundObject 路径），不再拼 Event 路径
                voice_child.setData(0, Qt.ItemDataRole.UserRole, v.raw.get("objectGUID"))
                self._set_tree_jump(voice_child, self.treeVoices, TREE_COLS["id"], v.pipeline_id)
                if v.is_virtual:
                    self._paint_item_yellow(voice_child)
                go_item.addChild(voice_child)
            for rtpc_obj in go_rtpcs:
                # 末端引用行统一走 RTPC 对象的 getter（值取该 GO 上的值）
                child = QTreeWidgetItem(go_item, [
                    rtpc_obj.name, rtpc_obj.get_type(), rtpc_obj.get_id(go_id),
                    rtpc_obj.get_value(go_id),
                    rtpc_obj.get_description(),
                ])
                child.setData(0, Qt.ItemDataRole.UserRole, rtpc_obj.id)
                self._set_tree_jump(child, self.treeRtpcs, TREE_COLS["name"], rtpc_obj.name or "")
            for switch_obj in go_switches:
                # 末端引用行统一走 Switch 对象的 getter（ID 是整型取值，值列是 SwitchValue 名）
                child = QTreeWidgetItem(go_item, [
                    switch_obj.name, switch_obj.get_type(), switch_obj.get_id(go_id),
                    switch_obj.get_value(go_id),
                    switch_obj.get_description(),
                ])
                child.setData(0, Qt.ItemDataRole.UserRole, switch_obj.id)
                self._set_tree_jump(child, self.treeSwitches, TREE_COLS["name"], switch_obj.name or "")

    # Switch Tab：与 RTPC Tab 同构，数据来自 getRTPCs 里路径以 \Switches 开头的条目
    def _populate_switches(self):
        self.treeSwitches.clear()
        for name in sorted(self._switch_by_key):
            entry = self._switch_by_key[name]
            obj: SwitchItem = entry["obj"]
            switch_item = QTreeWidgetItem(self.treeSwitches, [
                name, obj.get_type(), obj.get_id(), obj.get_value(), obj.get_description(),
            ])
            switch_item.setData(0, Qt.ItemDataRole.UserRole, obj.id)
            # 跳转按名称匹配（Switch 名称唯一），ID 列不再是 GUID
            self._set_tree_jump(switch_item, self.treeSwitches, TREE_COLS["name"], name)
            # 该 SwitchGroup 上挂着的 Game Object（obj.game_objects）；
            # Transport/Soundcaster 已在解析原始数据时丢弃（_build_snapshot）
            # 只有 Global（默认）值时不需要展开，根节点值列已显示当前值
            if not all(int(go.id) == GLOBAL_GO_ID for go in obj.game_objects):
                for go in obj.game_objects:
                    go_id = int(go.id)
                    # GLOBAL_GO_ID 行是全局值（Global），与 RTPC tab 一致；Global 不是 GameObject，
                    # 类型 / ID / 说明列都不显示 GameObject 的东西
                    is_global = go_id == GLOBAL_GO_ID
                    go_name = "Global" if is_global else (self._go_name(go_id) or str(go_id))
                    # GO 子行的值是该 Switch 在该 GO 上的开关值名，统一走 SwitchItem.get_value(go_id)
                    child = QTreeWidgetItem(switch_item, [
                        go_name,
                        "" if is_global else go.get_type(),
                        "" if is_global else str(go.get_id()),
                        obj.get_value(go_id),
                        "" if is_global else go.get_description(),
                    ])
                    child.setData(0, Qt.ItemDataRole.UserRole, obj.id)

    # Bus Tab：平铺所有 Bus（不还原 Wwise 原始层级）。
    # 根节点值列只显示 "Voice N / Effect N"；展开后是 Bus 的各种属性（Volume / Effect / Device 等）以及
    # 该 Bus 上的 Voice 列表（通过 Voice 快照与 Bus 归属关系反查）
    def _populate_busses(self):
        self.treeBusses.clear()
        busses = sorted(self._busses,
                        key=lambda b: (b.raw.get("depth", 0) if isinstance(b.raw.get("depth"), (int, float)) else 0,
                                       str(b.name or "")))
        if not busses:
            return
        for bus in busses:
            raw = bus.raw
            name = str(bus.name or "")
            # Bus 上的 Voice 是 Bus 对象自己的关系（bus.voices，快照构建时反查得到）
            voices = bus.voices
            voice_count = len(voices) if voices else raw.get("voiceCount", 0)
            effect_count = raw.get("effectCount", 0)
            # 值 / 信息列：按 checkbox 过滤，计数为 0 的项不显示（与 GameObject tab 一致）
            value_parts = []
            if voice_count and self.cbxShowBusVoice.isChecked():
                value_parts.append(f"Voice {voice_count}")
            if effect_count and self.cbxShowBusEffect.isChecked():
                value_parts.append(f"Effect {effect_count}")
            item = QTreeWidgetItem(self.treeBusses, [
                name, bus.get_type(), str(bus.get_id() or ""),
                " / ".join(value_parts),
                bus.get_description(),
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, bus.id)
            # 保存 Voice / Effect 计数，供筛选 checkbox 变化时重写「值 / 信息」列（与 GameObject tab 一致）
            item.setData(0, Qt.ItemDataRole.UserRole + 1, {
                "voice": voice_count,
                "effect": effect_count,
            })
            self._set_self_id_jump(item, self.treeBusses, bus.get_id())

            # 展开后的 Bus 属性直接挂在 Bus 下（去掉 Attributes 封装）：
            # GameObject 行也走 GameObject 对象接口；volume、downstreamGain 是 Bus 的字段
            bus_go_id = raw.get("gameObjectID")
            bus_go = self._go_by_id.get(int(bus_go_id)) if bus_go_id is not None else None
            if bus_go is not None:
                QTreeWidgetItem(item, [bus_go.name or "(Unknown)", bus_go.get_type(),
                                        str(bus_go.get_id()), bus_go.get_value(),
                                        bus_go.get_description()])
            else:
                go_label = str(raw.get("gameObjectName") or bus_go_id or "")
                QTreeWidgetItem(item, ["GameObject", "Object",
                                        str(bus_go_id) if bus_go_id is not None else "",
                                        go_label, ""])
            QTreeWidgetItem(item, ["volume", self._value_type_name(raw.get("volume")), "",
                                    self._fmt_num(raw.get("volume")), ""])
            QTreeWidgetItem(item, ["downstreamGain", self._value_type_name(raw.get("downstreamGain")), "",
                                    self._fmt_num(raw.get("downstreamGain")), ""])

            # 展开后的 Effect 列表：WAAPI 只提供 effectCount，没有逐个 Effect 的明细；
            # 数量为 0 时不建节点（无可展开内容）
            if raw.get("effectCount"):
                effects = QTreeWidgetItem(item, [
                    "Effects", "Effect", "", f"Effect {raw.get('effectCount')}", "",
                ])
                QTreeWidgetItem(effects, [
                    "(details unavailable)", "Effect", "", "", "Wwise WAAPI only provides effectCount",
                ])

            # 展开后的 Voice 列表：直接平铺在 Bus 下（不再包一层 Voices 分组）；
            # 每条与 GameObject Tab 的 Voice 行一致 —— 值列显示 Volume，说明列显示 SoundObject 路径
            for v in voices:
                voice_child = self._voice_tree_item(v)
                if v.pipeline_id is not None:
                    self._set_tree_jump(voice_child, self.treeVoices, TREE_COLS["id"], v.pipeline_id)
                item.addChild(voice_child)
        self.treeBusses.collapseAll()

    # Event Tab：以 Event 为单位（通过 Voice 的 playTargetGUID 反查引用它的 Event）
    # 根节点值列显示 "GameObject N"（同时在多少个 GameObjects 上播放）；展开后是各 GameObject，
    # 再展开是每个 GameObject 上的 Voice（与 Voice Tab 一致）
    def _populate_events(self):
        self.treeEvents.clear()
        for eid in sorted(self._events, key=lambda k: str(self._events[k].name or "")):
            event_obj = self._events[eid]
            # Event 身上挂着的 Game Object 及其 Voice 是 Event 对象自己的关系（event_obj.game_object_voices）
            go_voices = event_obj.game_object_voices
            go_ids = sorted(go_voices, key=lambda g: (int(g) if isinstance(g, (int, float)) else 0))
            # Event 根节点各列直接走统一接口（ID 列是 playingID，多 instance 为 Multiple）
            event_item = QTreeWidgetItem(self.treeEvents, [
                str(event_obj.name or ""), event_obj.get_type(), str(event_obj.get_id() or ""),
                event_obj.get_value(), event_obj.get_description(),
            ])
            if event_obj.id:
                event_item.setData(0, Qt.ItemDataRole.UserRole, event_obj.id)
                self._set_jump(event_item, self._tab_index(self.treeEvents), self.treeEvents,
                               TREE_COLS["name"], event_obj.name or "")
            for go_id in go_ids:
                go_label = self._go_name(int(go_id)) if isinstance(go_id, (int, float)) else ""
                go = self._go_by_id.get(int(go_id)) if isinstance(go_id, (int, float)) else None
                go_item = QTreeWidgetItem(event_item, [
                    go_label or str(go_id), "GameObject", str(go_id) if go_id is not None else "",
                    f"Voice {len(go_voices[go_id])}",
                    go.get_description() if go is not None else "",
                ])
                if go_id is not None:
                    self._set_tree_jump(go_item, self.treeGameObjects, TREE_COLS["id"], str(go_id))
                for v in go_voices[go_id]:
                    voice_item = self._voice_tree_item(v)
                    if v.pipeline_id is not None:
                        self._set_jump(voice_item, self._tab_index(self.treeVoices),
                                       self.treeVoices, TREE_COLS["id"], v.pipeline_id)
                    go_item.addChild(voice_item)
        self.treeEvents.collapseAll()

    # 单个 Voice 的叶子节点：与 GameObject tab 里的 Voice 行一致 —— 名称 / 类型 / ID(pipelineID) /
    # 值(Volume) / 说明(SoundObject 路径)，即 5 列（Event / Bus 树都有类型 + ID 列）
    def _voice_tree_item(self, v: Voice) -> QTreeWidgetItem:
        raw = v.raw
        name = str(raw.get("objectName") or raw.get("objectGUID") or "")
        item = QTreeWidgetItem([name, v.get_type(), str(v.get_id() or ""),
                                v.get_value(), v.get_description()])
        item.setData(0, Qt.ItemDataRole.UserRole, raw.get("objectGUID"))
        if v.is_virtual:
            self._paint_item_yellow(item)
        return item

    # contributions 里 objects/children 的对象名列表（用于判断 Voice 属于哪些 Bus：Bus 名会出现在贡献链里）
    def _contribution_object_names(self, contrib) -> list[str]:
        names: list[str] = []

        def walk(obj: dict):
            name = str(obj.get("name") or "")
            if name and name not in names:
                names.append(name)
            for child in obj.get("children", []) or []:
                walk(child)

        if isinstance(contrib, dict):
            for obj in contrib.get("objects", []) or []:
                walk(obj)
        return names

    # Switch 的值是 SwitchGroup 下 SwitchValue 的序号（0 起），按序号换成 SwitchValue 的名称
    def _switch_value_name(self, group_guid: str | None, value) -> str:
        if not group_guid:
            return self._fmt_num(value)
        index = int(value) if isinstance(value, (int, float)) else None
        names = self._switch_value_names(group_guid)
        if index is not None and 0 <= index < len(names):
            return names[index]
        return self._fmt_num(value)

    # SwitchGroup 下的子对象（SwitchValue）按顺序缓存的名称列表
    def _switch_value_names(self, group_guid: str) -> list[str]:
        if group_guid in self._switch_value_cache:
            return self._switch_value_cache[group_guid]
        names: list[str] = []
        try:
            group = self._wwise_object(group_guid)
            if group is not None and group.is_valid:
                # 子对象按 Wwise 中的顺序返回，返回顺序即 Switch 的整型取值
                names = [str(getattr(child, "name", "")) for child in waapi_utils.get_child_objects(group)]
        except Exception as e:
            Logger().debug(f"解析 SwitchGroup 子项失败 {group_guid}: {e}")
        self._switch_value_cache[group_guid] = names
        return names

    def _populate_rtpcs(self):
        self.treeRtpcs.clear()
        for name in sorted(self._rtpc_by_key):
            entry = self._rtpc_by_key[name]
            obj: RtpcItem = entry["obj"]
            rtpc_item = QTreeWidgetItem(self.treeRtpcs, [
                name, obj.get_type(), obj.get_id(), obj.get_value(), obj.get_description(),
            ])
            rtpc_item.setData(0, Qt.ItemDataRole.UserRole, obj.id)
            self._set_tree_jump(rtpc_item, self.treeRtpcs, TREE_COLS['name'], name)
            # 该 RTPC 对象身上的 Game Object（obj.game_objects / obj.game_object_values）；
            # 只有 Global 值时不需要展开，根节点直接显示当前值；有真实 GameObject 值才生成子行
            if not all(int(go.id) == GLOBAL_GO_ID for go in obj.game_objects):
                for go in obj.game_objects:
                    go_id = int(go.id)
                    # Global 不是 GameObject：类型 / ID / 说明列都不显示 GameObject 的东西
                    is_global = go_id == GLOBAL_GO_ID
                    go_name = "Global" if is_global else (self._go_name(go_id) or str(go_id))
                    # GO 子行的值走 RtpcItem.get_value(go_id)（该 RTPC 在该 GO 上的值）
                    child = QTreeWidgetItem(rtpc_item, [
                        go_name,
                        "" if is_global else go.get_type(),
                        "" if is_global else str(go.get_id()),
                        obj.get_value(go_id),
                        "" if is_global else go.get_description(),
                    ])
                    child.setData(0, Qt.ItemDataRole.UserRole, obj.id)
    # endregion 填充

    # getRTPCs 返回里混有 Switch：对象路径以 \Switches 开头的是 Switch，其余是 RTPC
    def _is_switch(self, object_id: str | None) -> bool:
        obj = self._wwise_object(object_id)
        path = (obj.path if obj is not None else "") or ""
        return path.lower().startswith("\\switches")

    # 对象 GUID → Wwise 工程内路径（经 WwiseObject 封装缓存；查不到返回空串）
    def _object_path(self, object_id: str | None) -> str:
        obj = self._wwise_object(object_id)
        return (obj.path or "") if obj is not None else ""

    # 说明列中的路径统一显示为 Path=xxx；空路径返回空串
    # 可传 object_id（内部解析路径）或直接传已解析的路径（此时 object_id 传 0）
    def _path_text(self, object_id, path: str | None = None) -> str:
        raw = path if path is not None else self._object_path(object_id)
        return f"Path={raw}" if raw else ""

    # region 筛选
    # 与主窗口一致：使用 TextFilter（; 分隔多条件、- 排除、= 全字匹配），对树上各项所有列的文本做匹配；
    # 任意子项命中时父项也保留显示（祖先天然保留），并自动展开以展示命中项
    def _filter_tree(self, tree, text_filter: TextFilter):
        for i in range(tree.topLevelItemCount()):
            self._filter_item(tree.topLevelItem(i), text_filter)

    def _filter_item(self, item: QTreeWidgetItem, text_filter: TextFilter) -> bool:
        texts = [item.text(c) for c in range(item.columnCount())]
        visible = text_filter.matches(texts)
        for i in range(item.childCount()):
            if self._filter_item(item.child(i), text_filter):
                visible = True
        item.setHidden(not visible)
        if visible and not text_filter.is_empty:
            item.setExpanded(True)
        return visible

    # GameObject tab 的「类型筛选」：按子项类型（Voice / RTPC / Switch）隐藏对应子项，保留 GameObject 根节点
    def _apply_go_type_filter_to_tree(self, text_filter: TextFilter):
        show_by_type = {
            "Voice": self.cbxShowVoice.isChecked(),
            "RTPC": self.cbxShowRtpc.isChecked(),
            "Switch": self.cbxShowSwitch.isChecked(),
        }
        # 三个 checkbox 只要有一个没勾选，就把所有 Idle（空 GameObject）行隐藏
        hide_idle = not all(show_by_type.values())
        for i in range(self.treeGameObjects.topLevelItemCount()):
            go_item = self.treeGameObjects.topLevelItem(i)
            counts = go_item.data(0, Qt.ItemDataRole.UserRole + 1)
            is_idle = isinstance(counts, dict) and not (
                counts.get("voice") or counts.get("rtpc") or counts.get("switch"))
            if is_idle:
                go_item.setHidden(hide_idle or not self._filter_item(go_item, text_filter))
                continue
            children_visible = False
            for j in range(go_item.childCount()):
                child = go_item.child(j)
                type_text = child.text(1)
                if type_text in show_by_type and not show_by_type[type_text]:
                    child.setHidden(True)
                    continue
                visible = self._filter_item(child, text_filter)
                if visible:
                    children_visible = True
            # 只按子项判断（当前筛选范围下没有任何可见子项的 Game Object 直接隐藏，不因自身文本命中而保留）
            go_item.setHidden(not children_visible)
            if children_visible and not text_filter.is_empty:
                go_item.setExpanded(True)

    # 只根据当前勾选状态决定 Voice 树每个根节点是否显示（不改动展开状态）
    def _apply_voice_filters(self, text_filter: TextFilter):
        tree = self.treeVoices
        show_virtual = self.cbxShowVirtual.isChecked()
        show_2d = self.cbxShow2D.isChecked()
        show_3d = self.cbxShow3D.isChecked()
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            voice = item.data(0, Qt.ItemDataRole.UserRole + 1)
            if voice is None:
                continue
            visible = True
            # 「显示虚声部」关闭时隐藏虚声部；未勾选的只有 2D/3D 中的一种时只显示对应类型
            if not show_virtual and voice.is_virtual:
                visible = False
            if show_2d != show_3d:
                is_3d = self._voice_is_3d(voice)
                if is_3d and not show_3d:
                    visible = False
                if not is_3d and not show_2d:
                    visible = False
            if visible and not text_filter.is_empty:
                visible = self._filter_item(item, text_filter)
            elif visible:
                self._filter_item(item, text_filter)
            if not visible:
                item.setHidden(True)

    def apply_filter(self):
        text_filter = TextFilter(self.iptFilter.text())
        self._filter_tree(self.treeEvents, text_filter)
        self._filter_tree(self.treeRtpcs, text_filter)
        self._filter_tree(self.treeSwitches, text_filter)
        # RTPC tab：未勾选「显示全局值」时隐藏 Global 行和只剩全局值的 RTPC
        self._apply_rtpc_global_filter(text_filter)
        # Switch tab：未勾选「显示默认值」时隐藏 Global 行和只剩全局值的 Switch
        self._apply_switch_global_filter(text_filter)
        # Bus tab：V/Effect 类型筛选（按子项类型隐藏 Effects / Voices 子节点）
        self._filter_tree(self.treeBusses, text_filter)
        self._apply_bus_type_filter_to_tree(text_filter)
        # GameObject tab：先按文本筛选整棵树，再叠加类型筛选
        self._filter_tree(self.treeGameObjects, text_filter)
        self._apply_go_type_filter_to_tree(text_filter)
        # Voice tab：文本筛选 + 显示虚声部 + 2D/3D 筛选；保留已有展开状态
        self._filter_tree(self.treeVoices, text_filter)
        self._apply_voice_filters(text_filter)
        if text_filter.is_empty and not self._filter_applied_once:
            # 默认全部收起
            self.treeVoices.collapseAll()
            self.treeGameObjects.collapseAll()
            self.treeRtpcs.collapseAll()
            self.treeSwitches.collapseAll()
            self.treeEvents.collapseAll()
        self._filter_applied_once = True

    # RTPC tab 的「显示全局值」筛选：勾掉后只显示在 Game Object 上的值
    def _apply_rtpc_global_filter(self, text_filter: TextFilter):
        if self.cbxShowGlobalRtpc.isChecked():
            return
        tree = self.treeRtpcs
        for i in range(tree.topLevelItemCount()):
            rtpc_item = tree.topLevelItem(i)
            keep_child_visible = False
            for j in range(rtpc_item.childCount()):
                child = rtpc_item.child(j)
                if child.text(0) == "Global":
                    child.setHidden(True)
                    continue
                visible = self._filter_item(child, text_filter)
                if visible:
                    keep_child_visible = True
            # 只剩全局值的 RTPC 根节点也隐藏
            rtpc_item.setHidden(not keep_child_visible or rtpc_item.isHidden())
            if keep_child_visible and not text_filter.is_empty:
                rtpc_item.setExpanded(True)

    # Switch tab 的「显示默认值」筛选：勾掉后只显示在 Game Object 上的值
    def _apply_switch_global_filter(self, text_filter: TextFilter):
        if self.cbxShowGlobalSwitch.isChecked():
            return
        tree = self.treeSwitches
        for i in range(tree.topLevelItemCount()):
            switch_item = tree.topLevelItem(i)
            keep_child_visible = False
            for j in range(switch_item.childCount()):
                child = switch_item.child(j)
                if child.text(0) == "Global":
                    child.setHidden(True)
                    continue
                visible = self._filter_item(child, text_filter)
                if visible:
                    keep_child_visible = True
            # 只剩全局值的 Switch 根节点也隐藏
            switch_item.setHidden(not keep_child_visible or switch_item.isHidden())
            if keep_child_visible and not text_filter.is_empty:
                switch_item.setExpanded(True)

    # Bus tab 的 Voice / Effect 类型筛选：按子项类型（Voices / Effects）隐藏对应子节点。
    # Bus 根节点的计数文本由 _refresh_bus_info_texts 负责（0 的计数不显示）。
    def _apply_bus_type_filter_to_tree(self, text_filter: TextFilter):
        show_voice = self.cbxShowBusVoice.isChecked()
        show_effect = self.cbxShowBusEffect.isChecked()
        for i in range(self.treeBusses.topLevelItemCount()):
            bus_item = self.treeBusses.topLevelItem(i)
            for j in range(bus_item.childCount()):
                child = bus_item.child(j)
                name = child.text(0)
                type_text = child.text(1)
                # Voice 行已直接平铺在 Bus 下（无 Voices 分组），按类型隐藏
                if type_text == "Voice" and not show_voice:
                    child.setHidden(True)
                elif (name == "Effects" or type_text == "Effect") and not show_effect:
                    child.setHidden(True)
    # endregion 筛选

    # region 导出
    # 当前快照导出为 JSON：顶层 meta + 每个 tab 对应一个 object
    def export_snapshot(self):
        if not self._voices and not self._rtpc_rows and not self._switch_rows and not self._game_objects:
            QMessageBox.information(self, "Profiler分析", "当前没有快照数据，请先点击「获取当前快照」。")
            return
        payload = self.build_export_payload()
        default_name = f"ProfilerSnapshot_{datetime.now():%Y%m%d_%H%M%S}.json"
        default_dir = Path.cwd()
        file_path, _selected_filter = QFileDialog.getSaveFileName(
            self, "导出 Profiler 快照", str(default_dir / default_name), "JSON 文件 (*.json)")
        if not file_path:
            return
        if not file_path.lower().endswith(".json"):
            file_path += ".json"
        if not io_utils.export_to_json_path(payload, file_path):
            QMessageBox.critical(self, "Profiler分析", f"导出失败：\n{file_path}")
            return
        Logger().info(f"Profiler 快照已导出：{file_path}")

    # 导出数据：直接序列化表格里当前存在的内容（每棵树按 name/type/id/value/description 的层级输出）。
    # checkbox 只是可视化筛选，不参与导出：即使取消了某个 checkbox，也按全部勾选的状态输出。
    def build_export_payload(self) -> dict:
        # 与无界面的 ProfilerSnapshot 共用同一套行构建与序列化，保证 GUI / MCP 导出的 JSON 一致
        from libraries.utils.wwise.profiler_snapshot import export_payload_from_window

        return export_payload_from_window(self)

    # 导出时临时把所有 checkbox 设为勾选后，需要刷新依赖 checkbox 的值列文本
    def _on_all_checkboxes_checked_for_export(self):
        self._refresh_go_info_texts()
        self._refresh_bus_info_texts()

    def _on_all_checkboxes_checked_for_export_restore(self):
        self._refresh_go_info_texts()
        self._refresh_bus_info_texts()
        self.apply_filter()
    # endregion 导出

    # endregion


