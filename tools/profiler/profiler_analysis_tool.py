# Profiler 快照的无 Qt 核心：与 tools/profiler/profiler_analysis_window.py 的导出共用同一套
# 数据获取、逐行构建（5 列文本树）与 JSON 载荷格式，但不导入 PySide6，供 MCP（无界面）调用。
# GUI 侧的 ProfilerAnalysisWindow 只在 populate 时把这里构建的行数据挂到 QTreeWidgetItem 上。

from __future__ import annotations

from datetime import datetime
from typing import Any

from libraries.utils.log_utils import Logger
from libraries.utils.wwise import profiler_utils, waapi_utils
from objects.bus_item import BusItem
from objects.game_object import GameObject
from objects.rtpc_item import RtpcItem
from objects.switch_item import SwitchItem
from objects.voice import Voice
from objects.wwise_event import Event
from objects.wwise_profiler_object import WwiseProfilerObject
from objects.wwise_object import WwiseObject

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

# Wwise Profiler 中表示「全局」Game Object 的保留 ID
GLOBAL_GO_ID = 18446744073709551615
# 另一个 64 位保留 ID（Transport/Soundcaster）；这两个都不当作真实 Game Object 展示
RESERVED_GO_IDS = frozenset({GLOBAL_GO_ID, 18446744073709551614})

# 所有 tab 的树列布局统一：名称 / 类型 / ID / 值 / 说明
TREE_COLS = {"name": 0, "type": 1, "id": 2, "value": 3, "desc": 4}


def value_type_name(value) -> str:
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


def format_ms(ms) -> str:
    # 把毫秒时间格式化为「时:分:秒.毫秒」（从 0 起算的 Profiler 时间轴）
    if not isinstance(ms, (int, float)):
        return str(ms)
    total = int(ms)
    hours, rem = divmod(total, 3600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def fmt_num(value) -> str:
    # 数值显示：最多保留三位小数，去掉末尾多余的 0（整数显整数、1~2 位小数显 1~2 位）
    if isinstance(value, float):
        text = f"{value:.3f}".rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text
    return str(value)


def is_guid(value) -> bool:
    # driver 是否为 Wwise 对象 GUID（以 { 开头）；字符串型 driver（如 AttenuationDistance）无法定位
    return isinstance(value, str) and value.startswith("{") and value.endswith("}")


# 快照里的一行文本树节点：五列文本，与 GUI 树节点一致；children 保序
class RowNode:
    def __init__(self, cells, meta=None):
        self.cells = list(cells)
        self.meta = meta
        self.children: list = []

    def add_child(self, child) -> "RowNode":
        self.children.append(child)
        return child


class ProfilerSnapshot:
    # 无 Qt 的快照数据：获取原始数据 → 解析成对象实例 → 构建各 tab 的文本行 → 导出 JSON。
    # 行数据与 GUI populate 后的树逐列一致（名称/类型/ID/值/说明），因此两边的导出格式相同。
    def __init__(self):
        self._object_cache: dict[str, WwiseObject | None] = {}
        self._event_by_target_cache: dict[str, list[Event]] = {}
        self._switch_value_cache: dict[str, list[str]] = {}
        # 原始数据
        self._voice_raw: list[dict] = []
        self._bus_raw: list[dict] = []
        self._rtpc_rows: list[dict] = []
        self._switch_rows: list[dict] = []
        self._voice_contributions: dict = {}
        # 解析后的对象 / 索引
        self._voices: list[Voice] = []
        self._voice_by_pipeline: dict = {}
        self._go_by_id: dict = {}
        self._game_objects: list[GameObject] = []
        self._busses: list[BusItem] = []
        self._rtpc_by_key: dict = {}
        self._switch_by_key: dict = {}
        self._events: dict[str, Event] = {}
        # 快照信息
        self.snapshot_cursor_ms = None
        self.snapshot_real_time = ""
        self._filter_applied_once = False

    # ---- 数据获取 ----

    def fetch(self, time_param="capture") -> bool:
        # 与 GUI 的 _fetch_snapshot 同一流程；返回 False 表示未连接 Profiler
        status = profiler_utils.get_remote_connection_status()
        if not status.get("isConnected"):
            self.snapshot_status_text = "Wwise 未连接 Profiler，请先点击「开始连接」"
            return False
        if isinstance(time_param, int):
            cursor = time_param
        elif time_param == "user":
            cursor = profiler_utils.get_profiler_cursor_time("user")
            if not isinstance(cursor, int) or cursor <= 0:
                cursor = "capture"
        else:
            cursor = "capture"
        voices = profiler_utils.get_profiler_voices(time=cursor, fields=VOICE_FIELDS)
        rtpcs = profiler_utils.get_profiler_rtpcs(time=cursor)
        game_objects = profiler_utils.get_profiler_game_objects(time=cursor)
        busses = profiler_utils.get_profiler_busses(time=cursor, fields=BUS_FIELDS)
        cursor_ms = (cursor if isinstance(cursor, int)
                     else profiler_utils.get_profiler_cursor_time("capture"))
        self._voice_contributions = {}
        for v in voices:
            pid = v.get("pipelineID")
            if pid is not None and pid not in self._voice_contributions:
                self._voice_contributions[pid] = profiler_utils.get_profiler_voice_contributions(pid)
        self.snapshot_cursor_ms = cursor_ms
        self._filter_applied_once = False
        self.snapshot_real_time = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self.build_snapshot(voices, rtpcs, game_objects, busses)
        return True

    # ---- 快照解析（与 GUI 的 _build_snapshot 同逻辑） ----

    def build_snapshot(self, voices: list[dict], rtpcs: list[dict],
                       game_objects: list[dict], busses: list[dict]):
        game_objects = [g for g in game_objects
                        if g.get("id") is not None and int(g.get("id")) not in RESERVED_GO_IDS]
        rtpcs = [r for r in rtpcs if r.get("gameObjectId") is None
                 or int(r["gameObjectId"]) == GLOBAL_GO_ID
                 or int(r["gameObjectId"]) not in RESERVED_GO_IDS]
        self._voice_raw = voices
        self._game_objects = [
            GameObject(dict(g), register_time=g.get("registerTime"))
            for g in game_objects
        ]
        self._go_by_id = {int(g.id): g for g in self._game_objects}
        self._go_by_id[GLOBAL_GO_ID] = GameObject({"id": GLOBAL_GO_ID, "name": "Global"}, register_time=None)
        if not isinstance(getattr(self, "_voice_contributions", None), dict):
            self._voice_contributions = {}
        for v in voices:
            pid = v.get("pipelineID")
            if pid is not None and pid not in self._voice_contributions:
                self._voice_contributions[pid] = profiler_utils.get_profiler_voice_contributions(pid)
        self._voices = []
        for v in voices:
            pid = v.get("pipelineID")
            contrib = self._voice_contributions.get(pid) if pid is not None else None
            final_volume = contrib.get("volume") if isinstance(contrib, dict) else None
            obj_path = self._object_path(v.get("objectGUID"))
            is_3d = bool(self._collect_distances(contrib))
            self._voices.append(Voice(v, final_volume=final_volume, object_path=obj_path, is_3d=is_3d))
        self._voice_by_pipeline = {v.pipeline_id: v for v in self._voices if v.pipeline_id is not None}
        for v in voices:
            go_id = v.get("gameObjectID")
            go = self._go_by_id.get(int(go_id)) if go_id is not None else None
            if go is None:
                continue
            dists = self._collect_distances(self._voice_contributions.get(v.get("pipelineID"), {}))
            if dists:
                go.distance = max(dists) if go.distance is None else max(go.distance, max(dists))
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
        for entry in self._rtpc_by_key.values():
            obj: RtpcItem = entry["obj"]
            real = self._wwise_object(obj.id)
            if real is not None:
                obj.wwise_dict.update({"type": real.wwise_dict.get("type", ""),
                                       "path": real.path, "name": real.name or obj.name})
            rows = entry["rows"]
            only_global = all(r.get("gameObjectId") is not None
                              and int(r["gameObjectId"]) == GLOBAL_GO_ID for r in rows)
            go_rows = [r for r in rows if r.get("gameObjectId") is None
                       or int(r["gameObjectId"]) != GLOBAL_GO_ID]
            obj.value_text = (fmt_num(rows[0].get("value")) if only_global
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
            obj.value_name_resolver = self._switch_value_name
            real = self._wwise_object(obj.id)
            if real is not None:
                obj.wwise_dict.update({"type": real.wwise_dict.get("type", ""),
                                       "path": real.path, "name": real.name or obj.name})
            rows = entry["rows"]
            only_global = all(r.get("gameObjectId") is not None
                              and int(r["gameObjectId"]) == GLOBAL_GO_ID for r in rows)
            obj.values = [r.get("value") for r in rows]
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

    # ---- 数据访问辅助 ----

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

    def _go_name(self, go_id: int, voices: list | None = None) -> str:
        go = self._go_by_id.get(go_id)
        if go is not None and go.name:
            return str(go.name)
        for v in (voices or []):
            raw = v.raw if isinstance(v, Voice) else v
            if raw.get("gameObjectID") == go_id and raw.get("gameObjectName"):
                return str(raw["gameObjectName"])
        return ""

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

    def _as_profiler_object(self, object_id) -> WwiseProfilerObject | None:
        obj = self._wwise_object(object_id)
        if obj is None:
            return None
        return WwiseProfilerObject(dict(obj.wwise_dict or {}))

    def _object_path(self, object_id: str | None) -> str:
        obj = self._wwise_object(object_id)
        return (obj.path or "") if obj is not None else ""

    def _path_text(self, object_id, path: str | None = None) -> str:
        raw = path if path is not None else self._object_path(object_id)
        return f"Path={raw}" if raw else ""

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

    def _events_by_target(self, target_guid: str | None) -> list[Event]:
        if not target_guid:
            return []
        key = str(target_guid).upper()
        if key in self._event_by_target_cache:
            return self._event_by_target_cache[key]
        events: list[Event] = []
        try:
            target = self._wwise_object(target_guid)
            if target is not None and target.is_valid:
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

    def _switch_value_name(self, group_guid: str | None, value) -> str:
        if not group_guid:
            return fmt_num(value)
        index = int(value) if isinstance(value, (int, float)) else None
        names = self._switch_value_names(group_guid)
        if index is not None and 0 <= index < len(names):
            return names[index]
        return fmt_num(value)

    def _switch_value_names(self, group_guid: str) -> list[str]:
        if group_guid in self._switch_value_cache:
            return self._switch_value_cache[group_guid]
        names: list[str] = []
        try:
            group = self._wwise_object(group_guid)
            if group is not None and group.is_valid:
                names = [str(getattr(child, "name", "")) for child in waapi_utils.get_child_objects(group)]
        except Exception as e:
            Logger().debug(f"解析 SwitchGroup 子项失败 {group_guid}: {e}")
        self._switch_value_cache[group_guid] = names
        return names

    def _is_switch(self, object_id: str | None) -> bool:
        obj = self._wwise_object(object_id)
        path = (obj.path if obj is not None else "") or ""
        return path.lower().startswith("\\switches")

    # ---- 行构建（与 GUI populate 同逻辑，产出纯文本行树） ----

    def build_rows(self) -> dict:
        # 返回 {"voices": [...], "events": [...], "gameObjects": [...], "rtpcs": [...],
        #       "switches": [...], "buses": [...]}，每个元素是 RowNode（五列 cells + children）
        return {
            "voices": self.build_voice_rows(),
            "events": self.build_event_rows(),
            "gameObjects": self.build_game_object_rows(),
            "rtpcs": self.build_rtpc_rows(),
            "switches": self.build_switch_rows(),
            "buses": self.build_bus_rows(),
        }

    def build_voice_rows(self) -> list[RowNode]:
        roots: list[RowNode] = []
        for v in self._voices:
            raw = v.raw
            go_id = v.game_object_id
            go = self._go_by_id.get(int(go_id)) if go_id is not None else None
            go_label = (go.name if go is not None and go.name else "") or raw.get("gameObjectName") or ""
            pid = v.pipeline_id
            contrib = self._voice_contributions.get(pid) if pid is not None else None
            distances = self._collect_distances(contrib)
            title = str(raw.get("objectName") or raw.get("objectGUID") or "")
            root = RowNode([title, "Voice", str(pid or ""), "", go_label])
            roots.append(root)
            sound_guid = raw.get("objectGUID")
            sound_prof_obj = self._as_profiler_object(sound_guid)
            root.add_child(RowNode([
                "SoundObject", sound_prof_obj.get_type() if sound_prof_obj else "Object",
                str(raw.get("soundID") or ""),
                str(raw.get("objectName") or ""),
                sound_prof_obj.get_description() if sound_prof_obj else "",
            ]))
            target_guid = raw.get("playTargetGUID")
            target_prof_obj = self._as_profiler_object(target_guid)
            root.add_child(RowNode([
                "PlayTarget", target_prof_obj.get_type() if target_prof_obj else "Object", "",
                str(raw.get("playTargetName") or ""),
                target_prof_obj.get_description() if target_prof_obj else "",
            ]))
            event_infos = self._events_by_target(target_guid)
            for event_obj in event_infos or []:
                root.add_child(RowNode([
                    "AudioEvent", event_obj.get_type(), str(event_obj.get_id(v) or ""),
                    event_obj.get_value(v), event_obj.get_description(),
                ]))
            if not event_infos:
                root.add_child(RowNode(["AudioEvent", "Event", str(raw.get("playingID") or ""), "", ""]))
            root.add_child(RowNode([
                "GameObject", "Object", str(go_id) if go_id is not None else "",
                go_label, go.get_description() if go is not None else "",
            ]))
            volume_keys = ("baseVolume", "gameAuxSendVolume", "envelope", "normalizationGain")
            volume_total = 0.0
            has_volume_value = False
            for k in volume_keys:
                val = raw.get(k)
                if isinstance(val, (int, float)):
                    has_volume_value = True
                    volume_total += float(val)
            volume_value_text = fmt_num(volume_total) if has_volume_value else ""
            volume_item = root.add_child(RowNode(["Volume", "dict", "", volume_value_text, ""]))
            for k in volume_keys:
                volume_item.add_child(RowNode([
                    k, value_type_name(raw.get(k)), "", fmt_num(raw.get(k)), "",
                ]))
            filter_item = root.add_child(RowNode([
                "Filter", "dict", "",
                f"LPF={fmt_num(raw.get('lowPassFilter'))} HPF={fmt_num(raw.get('highPassFilter'))}", "",
            ]))
            filter_item.add_child(RowNode([
                "lowPassFilter", value_type_name(raw.get("lowPassFilter")), "",
                fmt_num(raw.get("lowPassFilter")), "",
            ]))
            filter_item.add_child(RowNode([
                "highPassFilter", value_type_name(raw.get("highPassFilter")), "",
                fmt_num(raw.get("highPassFilter")), "",
            ]))
            for key in ("priority", "isStarted", "isVirtual", "isForcedVirtual"):
                root.add_child(RowNode([
                    key, value_type_name(raw.get(key)), "", str(raw.get(key)), "",
                ]))
            space_tag = "3D" if distances else "2D"
            final_volume = contrib.get("volume") if isinstance(contrib, dict) else None
            final_volume_text = fmt_num(final_volume) if isinstance(final_volume, (int, float)) else ""
            root.cells[3] = f"{space_tag} Volume={final_volume_text}" if final_volume_text else space_tag
            desc_parts = [f"GameObject={go_label}"]
            if distances:
                desc_parts.append(f"Distance={fmt_num(max(distances))}")
            root.cells[4] = "  ".join(desc_parts)
            self._insert_voice_bus_info(root, contrib)
            self._fill_contributions(root, contrib, final_volume if isinstance(final_volume, (int, float)) else 0.0)
        return roots

    def _insert_voice_bus_info(self, parent: RowNode, contrib: dict):
        if not contrib or not self._busses:
            return None
        bus_by_name = {bus.name: bus for bus in self._busses if bus.name}
        direct_name = None
        for obj in contrib.get("objects", []) or []:
            name = str(obj.get("name") or "")
            if name in bus_by_name:
                direct_name = name
        if direct_name is None:
            return None
        bus = bus_by_name[direct_name]
        item = RowNode(["OutputBus", "Bus", str(bus.get_id() or ""), direct_name, bus.get_description()])
        parent.children.insert(0, item)
        return item

    def _fill_contributions(self, parent: RowNode, contrib: dict, volume_total: float | None = None):
        if not contrib:
            parent.add_child(RowNode(["Contributions", "dict", "", "", "No contribution data"]))
            return

        def _nonzero_parts(values: dict) -> str:
            parts = []
            for label, val in values.items():
                if isinstance(val, (int, float)) and val == 0:
                    continue
                parts.append(f"{label}={fmt_num(val)}")
            return " ".join(parts)

        summary_parts = _nonzero_parts({
            "volume": contrib.get("volume"), "LPF": contrib.get("LPF"), "HPF": contrib.get("HPF")})
        summary = parent.add_child(RowNode(["Contributions", "dict", "", summary_parts, ""]))
        volume = contrib.get("volume")
        if isinstance(volume, (int, float)) and volume < -48:
            summary.cells[4] = "Very low volume, may be inaudible"
        distances = self._collect_distances(contrib)
        if distances:
            text = f"Distance={fmt_num(max(distances))}"
            uniq = sorted({fmt_num(d) for d in distances}, key=lambda s: float(s))
            if len(uniq) > 1:
                text = "Distance=" + " / ".join(uniq)
            if summary.cells[4]:
                summary.cells[4] = f"{text} | {summary.cells[4]}"
            else:
                summary.cells[4] = text

        def add_obj(container: RowNode, obj: dict):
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
            obj_item = container.add_child(RowNode([
                str(obj.get("name", "")), "Layer", "", obj_parts, "",
            ]))
            for param in non_zero_params:
                driver = param.get("driver")
                driver_obj = self._wwise_object(driver) if is_guid(driver) else None
                driver_value = param.get("driverValue")
                if is_guid(driver_value):
                    dv_obj = self._wwise_object(driver_value)
                    driver_value_text = (dv_obj.name if dv_obj is not None and dv_obj.name else "") or driver_value
                else:
                    driver_value_text = fmt_num(driver_value)
                param_parts = [f"value={fmt_num(param.get('value'))}"]
                if driver_value_text not in ("", "None", "0"):
                    param_parts.append(f"driverValue={driver_value_text}")
                driver_desc = self._obj_path_text(driver_obj) if driver_obj is not None else self._path_text(0, driver)
                obj_item.add_child(RowNode([
                    str(param.get("propertyType", "")), "Driver", "",
                    " ".join(param_parts),
                    f"reason={param.get('reason')} {driver_desc}",
                ]))
            for child in children:
                add_obj(obj_item, child)
            return obj_item

        for obj in contrib.get("objects", []):
            add_obj(summary, obj)
        if not summary.children:
            summary.add_child(RowNode(["(all layers are 0, hidden)", "", "", "", ""]))

    def _obj_path_text(self, obj: WwiseObject | None) -> str:
        if obj is None:
            return ""
        return self._path_text(0, obj.path or "")

    def build_event_rows(self) -> list[RowNode]:
        roots: list[RowNode] = []
        for eid in sorted(self._events, key=lambda k: str(self._events[k].name or "")):
            event_obj = self._events[eid]
            go_voices = event_obj.game_object_voices
            go_ids = sorted(go_voices, key=lambda g: (int(g) if isinstance(g, (int, float)) else 0))
            event_item = RowNode([
                str(event_obj.name or ""), event_obj.get_type(), str(event_obj.get_id() or ""),
                event_obj.get_value(), event_obj.get_description(),
            ])
            roots.append(event_item)
            for go_id in go_ids:
                go_label = self._go_name(int(go_id)) if isinstance(go_id, (int, float)) else ""
                go = self._go_by_id.get(int(go_id)) if isinstance(go_id, (int, float)) else None
                go_item = event_item.add_child(RowNode([
                    go_label or str(go_id), "GameObject", str(go_id) if go_id is not None else "",
                    f"Voice {len(go_voices[go_id])}",
                    go.get_description() if go is not None else "",
                ]))
                for v in go_voices[go_id]:
                    go_item.add_child(self._voice_row(v))
        return roots

    def _voice_row(self, v: Voice) -> RowNode:
        raw = v.raw
        name = str(raw.get("objectName") or raw.get("objectGUID") or "")
        return RowNode([name, v.get_type(), str(v.get_id() or ""), v.get_value(), v.get_description()])

    def build_game_object_rows(self) -> list[RowNode]:
        roots: list[RowNode] = []
        all_go_ids = sorted(set(self._go_by_id) - RESERVED_GO_IDS)
        for go_id in all_go_ids:
            go = self._go_by_id.get(go_id)
            if go is None:
                continue
            go_voices = list(go.voices)
            go_rtpcs = list(go.rtpcs)
            go_switches = list(go.switches)
            go_name = go.name or self._go_name(go_id, go_voices)
            parts = []
            if go_voices:
                parts.append(f"Voice {len(go_voices)}")
            if go_rtpcs:
                parts.append(f"RTPC {len(go_rtpcs)}")
            if go_switches:
                parts.append(f"Switch {len(go_switches)}")
            is_empty_go = not (go_voices or go_rtpcs or go_switches)
            go_item = RowNode([
                f"{go_name or '(Unknown)'}", go.get_type(), str(go.get_id()),
                "Idle" if is_empty_go else " / ".join(parts), go.get_description(),
            ])
            roots.append(go_item)
            for v in go_voices:
                go_item.add_child(self._voice_row(v))
            for rtpc_obj in go_rtpcs:
                go_item.add_child(RowNode([
                    rtpc_obj.name, rtpc_obj.get_type(), rtpc_obj.get_id(go_id),
                    rtpc_obj.get_value(go_id), rtpc_obj.get_description(),
                ]))
            for switch_obj in go_switches:
                go_item.add_child(RowNode([
                    switch_obj.name, switch_obj.get_type(), switch_obj.get_id(go_id),
                    switch_obj.get_value(go_id), switch_obj.get_description(),
                ]))
        return roots

    def build_rtpc_rows(self) -> list[RowNode]:
        roots: list[RowNode] = []
        for name in sorted(self._rtpc_by_key):
            entry = self._rtpc_by_key[name]
            obj: RtpcItem = entry["obj"]
            rtpc_item = RowNode([
                name, obj.get_type(), obj.get_id(), obj.get_value(), obj.get_description(),
            ])
            roots.append(rtpc_item)
            if not all(int(go.id) == GLOBAL_GO_ID for go in obj.game_objects):
                for go in obj.game_objects:
                    go_id = int(go.id)
                    is_global = go_id == GLOBAL_GO_ID
                    go_name = "Global" if is_global else (self._go_name(go_id) or str(go_id))
                    rtpc_item.add_child(RowNode([
                        go_name,
                        "" if is_global else go.get_type(),
                        "" if is_global else str(go.get_id()),
                        obj.get_value(go_id),
                        "" if is_global else go.get_description(),
                    ]))
        return roots

    def build_switch_rows(self) -> list[RowNode]:
        roots: list[RowNode] = []
        for name in sorted(self._switch_by_key):
            entry = self._switch_by_key[name]
            obj: SwitchItem = entry["obj"]
            switch_item = RowNode([
                name, obj.get_type(), obj.get_id(), obj.get_value(), obj.get_description(),
            ])
            roots.append(switch_item)
            if not all(int(go.id) == GLOBAL_GO_ID for go in obj.game_objects):
                for go in obj.game_objects:
                    go_id = int(go.id)
                    is_global = go_id == GLOBAL_GO_ID
                    go_name = "Global" if is_global else (self._go_name(go_id) or str(go_id))
                    switch_item.add_child(RowNode([
                        go_name,
                        "" if is_global else go.get_type(),
                        "" if is_global else str(go.get_id()),
                        obj.get_value(go_id),
                        "" if is_global else go.get_description(),
                    ]))
        return roots

    def build_bus_rows(self) -> list[RowNode]:
        roots: list[RowNode] = []
        busses = sorted(self._busses,
                        key=lambda b: (b.raw.get("depth", 0) if isinstance(b.raw.get("depth"), (int, float)) else 0,
                                       str(b.name or "")))
        for bus in busses:
            raw = bus.raw
            name = str(bus.name or "")
            voices = bus.voices
            voice_count = len(voices) if voices else raw.get("voiceCount", 0)
            effect_count = raw.get("effectCount", 0)
            value_parts = []
            if voice_count:
                value_parts.append(f"Voice {voice_count}")
            if effect_count:
                value_parts.append(f"Effect {effect_count}")
            item = RowNode([
                name, bus.get_type(), str(bus.get_id() or ""),
                " / ".join(value_parts), bus.get_description(),
            ])
            roots.append(item)
            bus_go_id = raw.get("gameObjectID")
            bus_go = self._go_by_id.get(int(bus_go_id)) if bus_go_id is not None else None
            if bus_go is not None:
                item.add_child(RowNode([bus_go.name or "(Unknown)", bus_go.get_type(),
                                        str(bus_go.get_id()), bus_go.get_value(),
                                        bus_go.get_description()]))
            else:
                go_label = str(raw.get("gameObjectName") or bus_go_id or "")
                item.add_child(RowNode(["GameObject", "Object",
                                        str(bus_go_id) if bus_go_id is not None else "",
                                        go_label, ""]))
            item.add_child(RowNode(["volume", value_type_name(raw.get("volume")), "",
                                    fmt_num(raw.get("volume")), ""]))
            item.add_child(RowNode(["downstreamGain", value_type_name(raw.get("downstreamGain")), "",
                                    fmt_num(raw.get("downstreamGain")), ""]))
            if raw.get("effectCount"):
                effects = item.add_child(RowNode([
                    "Effects", "Effect", "", f"Effect {raw.get('effectCount')}", "",
                ]))
                effects.add_child(RowNode([
                    "(details unavailable)", "Effect", "", "", "Wwise WAAPI only provides effectCount",
                ]))
            for v in voices:
                item.add_child(self._voice_row(v))
        return roots

    # ---- 导出 ----

    def build_export_payload(self) -> dict:
        return build_export_payload_from_rows(self.build_rows(), self.snapshot_cursor_ms, self.snapshot_real_time)

    def summary(self) -> dict:
        return {
            "voice_count": len(self._voices),
            "rtpc_count": len(self._rtpc_rows),
            "switch_count": len(self._switch_rows),
            "bus_count": len(self._busses),
            "game_object_count": len(self._game_objects),
        }


def _node_to_dict(node: RowNode) -> dict:
    data = {}
    for key, text in (
        ("name", node.cells[0] if len(node.cells) > 0 else ""),
        ("type", node.cells[1] if len(node.cells) > 1 else ""),
        ("id", node.cells[2] if len(node.cells) > 2 else ""),
        ("value", node.cells[3] if len(node.cells) > 3 else ""),
        ("description", node.cells[4] if len(node.cells) > 4 else ""),
    ):
        if text:
            data[key] = text
    if node.children:
        data["children"] = [_node_to_dict(child) for child in node.children]
    return data


def build_export_payload_from_rows(rows: dict, snapshot_cursor_ms, snapshot_real_time: str) -> dict:
    # 顶层 meta + 每个 tab 一个数组；行按 name/type/id/value/description 输出
    # （空字符串字段不写），有子节点时带 children
    return {
        "meta": {
            "snapshot_time_ms": snapshot_cursor_ms,
            "snapshot_time": format_ms(snapshot_cursor_ms),
            "real_time": snapshot_real_time,
        },
        "voices": [_node_to_dict(n) for n in rows["voices"]],
        "events": [_node_to_dict(n) for n in rows["events"]],
        "gameObjects": [_node_to_dict(n) for n in rows["gameObjects"]],
        "rtpcs": [_node_to_dict(n) for n in rows["rtpcs"]],
        "switches": [_node_to_dict(n) for n in rows["switches"]],
        "buses": [_node_to_dict(n) for n in rows["buses"]],
    }


def export_profiler_snapshot(time_param="capture", file_path: str = "") -> dict:
    # 模块级入口：无需 Qt 窗口即可「获取快照 + 导出 JSON」（MCP 工具使用）
    from libraries.utils import io_utils

    snapshot = ProfilerSnapshot()
    if not snapshot.fetch(time_param):
        return {"exported": False, "error": getattr(snapshot, "snapshot_status_text", "Wwise 未连接 Profiler")}
    if not snapshot._voices and not snapshot._rtpc_rows and not snapshot._switch_rows and not snapshot._game_objects:
        return {"exported": False, "error": "当前没有快照数据"}
    payload = snapshot.build_export_payload()
    if file_path:
        ok = io_utils.export_to_json_path(payload, file_path)
        if not ok:
            return {"exported": False, "error": f"写入文件失败：{file_path}"}
    return {
        "exported": True,
        "file_path": file_path,
        **snapshot.summary(),
    }


# —— Profiler 窗口的数据整理逻辑（从 ProfilerAnalysisWindow 拆出的无 Qt 方法；窗口通过继承使用）——
class ProfilerAnalysisDataMixin:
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
    # 数值显示：最多保留三位小数，去掉末尾多余的 0（整数显整数、1~2 位小数显 1~2 位）
    @staticmethod
    def _fmt_num(value) -> str:
        if isinstance(value, float):
            text = f"{value:.3f}".rstrip("0").rstrip(".")
            return "0" if text in ("", "-0") else text
        return str(value)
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
    # driver 是否为 Wwise 对象 GUID（以 { 开头）；字符串型 driver（如 AttenuationDistance）无法定位
    @staticmethod
    def _is_guid(value) -> bool:
        return isinstance(value, str) and value.startswith("{") and value.endswith("}")

    # 值在类型列里显示的具体类型名（python 类型 -> int/float/bool/str/None）
    @staticmethod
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
    # 对象的工程路径（Path=xxx）；无对象返回空串
    def _obj_path_text(self, obj: WwiseObject | None) -> str:
        if obj is None:
            return ""
        return self._path_text(0, obj.path or "")

    # 通过 Wwise 引用反查：哪些 Event 的 Action.Target 指向该对象（即该对象被哪些 AudioEvent 播放）
    # 返回 [Event]（WwiseObject 子类），按 target GUID 缓存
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
    # getRTPCs 返回里混有 Switch：对象路径以 \Switches 开头的是 Switch，其余是 RTPC
    def _is_switch(self, object_id: str | None) -> bool:
        obj = self._wwise_object(object_id)
        path = (obj.path if obj is not None else "") or ""
        return path.lower().startswith("\\switches")

    # 对象 GUID → Wwise 工程内路径（经 WwiseObject 封装缓存；查不到返回空串）
    # 对象 GUID → Wwise 工程内路径（经 WwiseObject 封装缓存；查不到返回空串）
    def _object_path(self, object_id: str | None) -> str:
        obj = self._wwise_object(object_id)
        return (obj.path or "") if obj is not None else ""

    # 说明列中的路径统一显示为 Path=xxx；空路径返回空串
    # 可传 object_id（内部解析路径）或直接传已解析的路径（此时 object_id 传 0）
    # 说明列中的路径统一显示为 Path=xxx；空路径返回空串
    # 可传 object_id（内部解析路径）或直接传已解析的路径（此时 object_id 传 0）
    def _path_text(self, object_id, path: str | None = None) -> str:
        raw = path if path is not None else self._object_path(object_id)
        return f"Path={raw}" if raw else ""

    # region 筛选
    # 与主窗口一致：使用 TextFilter（; 分隔多条件、- 排除、= 全字匹配），对树上各项所有列的文本做匹配；
    # 任意子项命中时父项也保留显示（祖先天然保留），并自动展开以展示命中项
