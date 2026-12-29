"""菜单动作类补齐（naming_tools / mixing_tools / container_tools / import_export / localization）。

把之前只有 GUI 菜单或 AI 本地才有的批量操作，做成注册表工具：
输入 object_ids（或文件路径）、输出结构化结果；mutating 工具支持 confirmed 闸门。
"""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime
from pathlib import Path

from libraries.tool_registry import (
    Logger, WwiseObject, WwiseObjectType, _require_object_ids, register_tool, waapi_utils,
)


def _resolve_objects(ids: list[str]):
    objects, errors = [], []
    for object_id in ids:
        try:
            obj = WwiseObject.from_id(object_id)
            if obj and obj.is_valid:
                objects.append(obj)
            else:
                errors.append(f"{object_id}: 对象无效")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{object_id}: {e}")
    return objects, errors


def _run_per_object(ids: list[str], fn, *, key_name: str = "success") -> dict:
    """逐对象调用 bool 返回的函数，汇总成功/失败与逐项结果。"""
    objects, errors = _resolve_objects(ids)
    results = []
    ok_count = 0
    for obj in objects:
        item = {"id": obj.id, "name": obj.name, "type": obj.type.value, "path": obj.path}
        try:
            ok = bool(fn(obj))
            item[key_name] = ok
            if ok:
                ok_count += 1
        except Exception as e:  # noqa: BLE001
            item[key_name] = False
            item["error"] = str(e)
            errors.append(f"{obj.path}: {e}")
        results.append(item)
    return {"requested": len(ids), "attempted": len(objects), "success_count": ok_count,
            "failed_count": len(objects) - ok_count, "results": results, "errors": errors}


# =====================================================================================
# 命名 / 工程规范（naming_tools）
# =====================================================================================

_NAMING_RULES = {
    "short": ("rename_to_short_name", "去掉父级重复前缀后的最简名"),
    "full": ("rename_to_full_name", "带父级链与缩写约定的完整命名"),
    "remove_prefix": ("remove_name_prefix", "去掉名称开头第一个下划线前的前缀段"),
    "remove_suffix": ("remove_name_suffix", "去掉名称末尾最后一个下划线后的后缀段"),
    "acronym": ("rename_with_acronym", "把名称前缀替换为工程约定的类型缩写"),
    "lower": ("rename_to_lower_case", "全小写"),
    "title": ("rename_to_title_case", "首字母大写（Title Case）"),
    "upper": ("rename_to_upper_case", "全大写"),
}


def _handler_rename_objects_by_rule(args: dict) -> dict:
    from libraries.utils.wwise import common_utils
    rule = str(args.get("rule") or "")
    if rule not in _NAMING_RULES:
        return {"error": f"rule 只能是：{'/'.join(_NAMING_RULES)}"}
    fn_name, label = _NAMING_RULES[rule]
    fn = getattr(common_utils, fn_name)
    ids = _require_object_ids(args)
    result = _run_per_object(ids, fn)
    result.update({"rule": rule, "rule_label": label})
    return result


register_tool(
    name="rename_objects_by_rule",
    description=(
        "按 GUI「名称优化/大小写」菜单的规则批量重命名对象：rule=short（最简名）/ full（完整名）/ "
        "remove_prefix（去前缀）/ remove_suffix（去后缀）/ acronym（按约定缩写）/ lower / title / upper。"
        "修正类规则依赖工程规范配置。会修改对象名称。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "要重命名的对象 GUID 列表"},
            "rule": {"type": "string",
                     "enum": list(_NAMING_RULES),
                     "description": "命名规则：short / full / remove_prefix / remove_suffix / acronym / lower / title / upper"},
        },
        "required": ["object_ids", "rule"],
    },
    handler=_handler_rename_objects_by_rule,
    group="naming_tools",
    mutating=True,
    output_schema={
        "type": "object",
        "properties": {
            "rule": {"type": "string"}, "requested": {"type": "integer"},
            "success_count": {"type": "integer"}, "failed_count": {"type": "integer"},
            "results": {"type": "array", "items": {"type": "object"}},
            "errors": {"type": "array"},
        },
    },
    examples=[{
        "title": "把对象改成首字母大写",
        "arguments": {"object_ids": ["{GUID}"], "rule": "title"},
    }],
)










def _handler_auto_update_notes_and_colors(args: dict) -> dict:
    from libraries.utils.wwise import common_utils
    ids = _require_object_ids(args)
    want_notes = args.get("notes", True) is not False
    want_color = args.get("color", True) is not False
    clear_stale_notes = args.get("clear_stale_notes", True) is not False

    def _update(obj):
        return common_utils.update_event_reference_links(
            obj, want_notes=want_notes, want_color=want_color,
            clear_stale_notes=clear_stale_notes)

    return _run_per_object(ids, _update)


register_tool(
    name="auto_update_notes_and_colors",
    description="按工程规范更新对象的备注与颜色（GUI「按规范更新备注和颜色」）。默认同时更新备注+颜色；notes=False 只设色（原 auto_set_object_colors）；color=False, clear_stale_notes=False 只写引用备注（原 auto_add_reference_notes）。会修改对象属性。",
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                            "description": "要更新的对象 GUID 列表"},
            "notes": {"type": "boolean", "description": "默认 True：写引用备注"},
            "color": {"type": "boolean", "description": "默认 True：按约定设色"},
            "clear_stale_notes": {"type": "boolean", "description": "默认 True：清理不再匹配的旧备注；要保留请 false（旧 auto_add_reference_notes 行为）"},
        },
        "required": ["object_ids"],
    },
    handler=_handler_auto_update_notes_and_colors,
    group="naming_tools",
    mutating=True,
    output_schema={"type": "object", "properties": {
        "success_count": {"type": "integer"}, "results": {"type": "array"},
    }},
    examples=[{"title": "更新备注和颜色", "arguments": {"object_ids": ["{GUID}"]}}],
)


# =====================================================================================
# 混音（mixing_tools）
# =====================================================================================

def _handler_mix_down_mix_fader(args: dict) -> dict:
    from libraries.utils.wwise import mixing_utils
    ids = _require_object_ids(args)

    def _fn(obj):
        mixing_utils.down_mix_fader(obj)
        return True

    return _run_per_object(ids, _fn)


register_tool(
    name="mix_down_mix_fader",
    description="把当前层的音量/音高/滤波器参数向下逐层传递并清零当前层（GUI「Fader 下传」）。会修改对象属性。",
    parameters={
        "type": "object",
        "properties": {"object_ids": {"type": "array", "items": {"type": "string"},
                                     "description": "要处理的对象 GUID 列表"}},
        "required": ["object_ids"],
    },
    handler=_handler_mix_down_mix_fader,
    group="mixing_tools",
    mutating=True,
    output_schema={"type": "object", "properties": {"success_count": {"type": "integer"}, "results": {"type": "array"}}},
    examples=[{"title": "Fader 下传", "arguments": {"object_ids": ["{GUID}"]}}],
)


def _handler_mix_volume_to_gain(args: dict) -> dict:
    from libraries.utils.wwise import mixing_utils
    ids = _require_object_ids(args)

    def _fn(obj):
        mixing_utils.volume_to_gain(obj)
        return True

    return _run_per_object(ids, _fn)


register_tool(
    name="mix_volume_to_gain",
    description="把对象的音量值并入增益并清零音量（GUI「音量并入增益」；Bus 类对象不处理）。会修改对象属性。",
    parameters={
        "type": "object",
        "properties": {"object_ids": {"type": "array", "items": {"type": "string"},
                                     "description": "要处理的对象 GUID 列表"}},
        "required": ["object_ids"],
    },
    handler=_handler_mix_volume_to_gain,
    group="mixing_tools",
    mutating=True,
    output_schema={"type": "object", "properties": {"success_count": {"type": "integer"}, "results": {"type": "array"}}},
    examples=[{"title": "音量并入增益", "arguments": {"object_ids": ["{GUID}"]}}],
)


def _handler_set_effect_slot_property(args: dict) -> dict:
    from libraries.utils.wwise import mixing_utils
    property_name = str(args.get("property_name") or "")
    if property_name not in ("Render", "Bypass"):
        return {"error": "property_name 只能是 Render 或 Bypass"}
    if not isinstance(args.get("value"), bool):
        return {"error": "value 必须是布尔值 true/false"}
    value = args["value"]
    ids = _require_object_ids(args)

    def _fn(obj):
        return mixing_utils.set_effect_slot_property(obj, property_name, value)

    result = _run_per_object(ids, _fn)
    result["property_name"] = property_name
    result["value"] = value
    return result


register_tool(
    name="set_effect_slot_property",
    description=(
        "设置对象 Effect 槽的 Render（效果器预渲染）或 Bypass（效果器旁通）开关"
        "（对应 GUI「开启/关闭效果器预渲染」「开启/关闭效果器旁通」）。会修改对象属性。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "要处理的对象 GUID 列表"},
            "property_name": {"type": "string", "enum": ["Render", "Bypass"],
                              "description": "效果槽属性名：Render=预渲染，Bypass=旁通"},
            "value": {"type": "boolean", "description": "true=开启，false=关闭"},
        },
        "required": ["object_ids", "property_name", "value"],
    },
    handler=_handler_set_effect_slot_property,
    group="mixing_tools",
    mutating=True,
    output_schema={"type": "object", "properties": {
        "property_name": {"type": "string"}, "value": {"type": "boolean"},
        "success_count": {"type": "integer"}, "results": {"type": "array"},
    }},
    examples=[{"title": "开启效果器预渲染",
               "arguments": {"object_ids": ["{GUID}"], "property_name": "Render", "value": True}}],
)


# =====================================================================================
# 容器（container_tools）
# =====================================================================================

def _handler_group_as_random(args: dict) -> dict:
    from libraries.utils.wwise import container_utils
    ids = _require_object_ids(args)
    return _run_per_object(ids, container_utils.group_as_random)


register_tool(
    name="group_as_random",
    description=(
        "把同级对象自动归组为 Random/Sequence 容器（GUI「归组为随机容器」）。按 Sound 对象处理，"
        "会新建容器并移动对象，属于结构修改。"
    ),
    parameters={
        "type": "object",
        "properties": {"object_ids": {"type": "array", "items": {"type": "string"},
                                     "description": "要归组的 Sound 对象 GUID 列表"}},
        "required": ["object_ids"],
    },
    handler=_handler_group_as_random,
    group="container_tools",
    mutating=True,
    output_schema={"type": "object", "properties": {"success_count": {"type": "integer"}, "results": {"type": "array"}}},
    examples=[{"title": "归组为随机容器", "arguments": {"object_ids": ["{GUID}", "{GUID}"]}}],
)


def _handler_rename_random_children(args: dict) -> dict:
    from libraries.utils.wwise import container_utils
    ids = _require_object_ids(args)
    return _run_per_object(ids, container_utils.rename_random_children)


register_tool(
    name="rename_random_children",
    description=(
        "按工程命名规范重命名 Random/Sequence 容器下的子对象（编号规则，GUI「重命名随机容器子项」）。"
        "会修改子对象名称。"
    ),
    parameters={
        "type": "object",
        "properties": {"object_ids": {"type": "array", "items": {"type": "string"},
                                     "description": "Random/Sequence Container 的 GUID 列表"}},
        "required": ["object_ids"],
    },
    handler=_handler_rename_random_children,
    group="container_tools",
    mutating=True,
    output_schema={"type": "object", "properties": {"success_count": {"type": "integer"}, "results": {"type": "array"}}},
    examples=[{"title": "重命名随机容器子项", "arguments": {"object_ids": ["{GUID}"]}}],
)


# =====================================================================================
# 导入导出（import_export）
# =====================================================================================

def _write_text(file_path: str, content: str) -> bool:
    try:
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        Path(file_path).write_text(content, encoding="utf-8")
        return True
    except OSError as e:
        Logger().error(f"写入文件失败：{file_path} ({e})")
        return False


def _handler_export_object_list(args: dict) -> dict:
    ids = _require_object_ids(args)
    fields = [str(f) for f in (args.get("fields") or ["name", "type", "path"])]
    file_path = str(args.get("file_path") or "")
    file_format = str(args.get("format") or ("json" if not file_path else
                                              ("csv" if file_path.lower().endswith(".csv") else "json")))
    allowed = {"id", "name", "type", "path", "notes"}
    bad = [f for f in fields if f not in allowed]
    if bad:
        return {"error": f"不支持的 fields：{bad}；可选：{sorted(allowed)}"}
    objects, errors = _resolve_objects(ids)
    notes_by_id = {}
    if "notes" in fields and objects:
        notes_by_id = waapi_utils.get_objects_properties(objects, ["notes"])
    rows = []
    for obj in objects:
        row = {"id": obj.id, "name": obj.name, "type": obj.type.value, "path": obj.path}
        if "notes" in fields:
            row["notes"] = (notes_by_id.get(obj.id) or {}).get("notes") or ""
        rows.append({k: row.get(k, "") for k in fields})
    result = {"fields": fields, "rows": rows, "count": len(rows), "errors": errors}
    if file_path:
        if file_format == "csv":
            import io as _io
            buf = _io.StringIO()
            writer = csv.DictWriter(buf, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
            ok = _write_text(file_path, buf.getvalue())
        elif file_format == "txt" and len(fields) == 1:
            ok = _write_text(file_path, "\n".join(str(r[fields[0]]) for r in rows))
        else:
            ok = _write_text(file_path, json.dumps(result, ensure_ascii=False, indent=2))
        result["file_path"] = file_path
        result["written"] = ok
    result["rows"] = rows
    return result


register_tool(
    name="export_object_list",
    description=(
        "导出对象列表（GUI「导出对象列表」的数据版）：按给定字段输出对象行，可写到 json/csv/txt 文件"
        "（单字段时 txt 不带表头）。不改工程。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "要导出的对象 GUID 列表"},
            "fields": {"type": "array", "items": {"type": "string",
                                                  "enum": ["id", "name", "type", "path", "notes"]},
                       "description": "导出字段，默认 [name,type,path]"},
            "file_path": {"type": "string", "description": "可选：写出文件路径（.csv / .json / .txt）"},
            "format": {"type": "string", "enum": ["json", "csv", "txt"],
                       "description": "写出格式，省略按扩展名自动判断"},
        },
        "required": ["object_ids"],
    },
    handler=_handler_export_object_list,
    group="import_export",
    output_schema={
        "type": "object",
        "properties": {"fields": {"type": "array"}, "rows": {"type": "array"},
                       "count": {"type": "integer"}, "file_path": {"type": "string"}},
    },
    examples=[{"title": "导出对象列表到 csv",
               "arguments": {"object_ids": ["{GUID}"], "fields": ["name", "type", "path"],
                             "file_path": "D:/out/objects.csv"}}],
)


def _handler_import_object_list(args: dict) -> dict:
    file_path = str(args.get("file_path") or "")
    if not file_path or not os.path.isfile(file_path):
        return {"error": f"file_path 不存在：{file_path!r}"}
    try:
        with open(file_path, "r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            rows = list(reader)
    except (OSError, UnicodeError) as e:
        return {"error": f"读取 CSV 失败：{e}"}
    if not rows:
        return {"error": "CSV 为空"}
    header = [str(h).strip() for h in rows[0]]
    if "路径" not in header:
        return {"error": "CSV 缺少「路径」列（表头第一行需包含 路径）"}
    col = header.index("路径")
    paths = []
    for row in rows[1:]:
        if len(row) <= col:
            continue
        p = str(row[col]).strip()
        if p and p not in paths:
            paths.append(p)
    items, missing = [], []
    for p in paths:
        try:
            obj = waapi_utils.find_object_by_path(p)
        except Exception as e:  # noqa: BLE001
            missing.append({"path": p, "error": str(e)})
            continue
        if obj and obj.is_valid:
            items.append({"id": obj.id, "name": obj.name, "type": obj.type.value, "path": obj.path})
        else:
            missing.append({"path": p})
    return {"items": items, "count": len(items), "missing": missing,
            "requested_paths": len(paths)}


register_tool(
    name="import_object_list",
    description=(
        "按 CSV 的「路径」列解析 Wwise 对象（GUI「导入对象列表」的数据版）：返回解析到的对象列表与未找到的路径。"
        "MCP 没有主窗口表格，这里只返回对象列表，不修改表格。只读。"
    ),
    parameters={
        "type": "object",
        "properties": {"file_path": {"type": "string", "description": "CSV 绝对路径（含「路径」列表头）"}},
        "required": ["file_path"],
    },
    handler=_handler_import_object_list,
    group="import_export",
    needs_waapi=True,
    output_schema={"type": "object", "properties": {
        "items": {"type": "array"}, "count": {"type": "integer"}, "missing": {"type": "array"},
    }},
    examples=[{"title": "从 CSV 读取对象路径", "arguments": {"file_path": "D:/out/objects.csv"}}],
)


def _dump_properties_payload(object_ids: list, only_writable: bool | None = None) -> tuple[dict, list]:
    from data import user_config
    from libraries.utils.wwise import common_utils, project_utils
    objects, errors = _resolve_objects(object_ids)
    if only_writable is None:
        only_writable = bool(user_config.get_dump_only_writable_properties())
    properties_by_id: dict[str, dict] = {}
    names_by_type: dict[str, list] = {}
    for obj in objects:
        type_name = obj.type.value
        names = names_by_type.get(type_name)
        if names is None:
            names = list(waapi_utils.get_property_and_reference_names(obj))
            if only_writable:
                names = [name for name in names if common_utils.is_writable_property_name(name)]
            names_by_type[type_name] = names
        values = waapi_utils.get_objects_properties_raw([obj], names) if names else {}
        raw = values.get(obj.id, {})
        if only_writable:
            raw = common_utils.writable_property_values(raw)
        properties_by_id[obj.id] = raw
    entries = [{"id": obj.id, "name": obj.name, "type": obj.type.value, "path": obj.path,
                "properties": properties_by_id.get(obj.id, {})} for obj in objects]
    try:
        platform = project_utils.get_current_platform_name()
    except Exception:  # noqa: BLE001
        platform = ""
    payload = {"exported_at": datetime.now().isoformat(timespec="seconds"),
               "platform": platform, "object_count": len(entries), "objects": entries}
    return payload, errors


def _handler_dump_object_properties(args: dict) -> dict:
    ids = _require_object_ids(args)
    file_path = str(args.get("file_path") or "")
    only_writable = args.get("only_writable")
    if only_writable is not None and not isinstance(only_writable, bool):
        return {"error": "only_writable 必须是布尔值"}
    payload, errors = _dump_properties_payload(ids, only_writable)
    result = {"object_count": payload["object_count"], "platform": payload["platform"],
              "errors": errors, "payload": payload}
    if file_path:
        ok = _write_text(file_path, json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        result["file_path"] = file_path
        result["written"] = ok
        result["payload"] = None
    return result


register_tool(
    name="dump_object_properties",
    description=(
        "导出对象的全部属性与引用值为 JSON（GUI「导出全部属性」的数据版）："
        "返回 {objects:[{id,name,type,path,properties}]}；传 file_path 时写入文件并只返回摘要。"
        "可按 only_writable=true 只保留可写属性。只读，不改工程。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "要导出属性的对象 GUID 列表"},
            "file_path": {"type": "string", "description": "可选：JSON 写出路径"},
            "only_writable": {"type": "boolean",
                              "description": "可选：只保留可写属性（默认按 user_config 设置）"},
        },
        "required": ["object_ids"],
    },
    handler=_handler_dump_object_properties,
    group="import_export",
    output_schema={"type": "object", "properties": {
        "object_count": {"type": "integer"}, "platform": {"type": "string"},
        "file_path": {"type": "string"}, "written": {"type": "boolean"}, "payload": {"type": ["object", "null"]},
    }},
    examples=[{"title": "导出对象属性",
               "arguments": {"object_ids": ["{GUID}"], "file_path": "D:/out/props.json"}}],
)


def _handler_dump_object_notes(args: dict) -> dict:
    ids = _require_object_ids(args)
    file_path = str(args.get("file_path") or "")
    objects, errors = _resolve_objects(ids)
    values = waapi_utils.get_objects_properties(objects, ["notes"]) if objects else {}
    payload = {}
    for obj in objects:
        notes = (values.get(obj.id) or {}).get("notes")
        if isinstance(notes, str) and notes.strip():
            payload[obj.path] = notes
    result = {"object_count": len(payload), "notes": payload, "errors": errors}
    if file_path:
        ok = _write_text(file_path, json.dumps(payload, ensure_ascii=False, indent=2))
        result["file_path"] = file_path
        result["written"] = ok
    return result


register_tool(
    name="dump_object_notes",
    description=(
        "导出对象的备注为 JSON（GUI「导出备注」的数据版）：只返回备注非空的对象，"
        "格式 {对象路径: 备注文本}；传 file_path 时写出同格式 JSON。只读。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "要导出备注的对象 GUID 列表"},
            "file_path": {"type": "string", "description": "可选：JSON 写出路径"},
        },
        "required": ["object_ids"],
    },
    handler=_handler_dump_object_notes,
    group="import_export",
    output_schema={"type": "object", "properties": {
        "object_count": {"type": "integer"}, "notes": {"type": "object"},
        "file_path": {"type": "string"}, "written": {"type": "boolean"},
    }},
    examples=[{"title": "导出备注", "arguments": {"object_ids": ["{GUID}"], "file_path": "D:/out/notes.json"}}],
)


def _handler_import_object_notes(args: dict) -> dict:
    if args.get("confirmed") is not True:
        return {"error": "危险操作被拦截：会覆盖对象 Notes，请显式传入 confirmed=true 确认执行"}
    payload = args.get("notes")
    file_path = str(args.get("file_path") or "")
    if payload is None:
        if not file_path or not os.path.isfile(file_path):
            return {"error": f"需要传 notes 对象或存在的 file_path：{file_path!r}"}
        try:
            payload = json.loads(Path(file_path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            return {"error": f"读取备注 JSON 失败：{e}"}
    if not isinstance(payload, dict):
        return {"error": "备注 JSON 顶层应为 {对象路径: 备注文本}"}
    updated, missing, failed = [], [], []
    skipped = 0
    for path, notes in payload.items():
        if not isinstance(path, str) or not path or not isinstance(notes, str):
            skipped += 1
            continue
        try:
            obj = waapi_utils.find_object_by_path(path)
            if not obj or not obj.is_valid:
                missing.append(path)
                continue
            if waapi_utils.set_object_notes(obj, notes):
                updated.append({"path": path, "id": obj.id})
            else:
                failed.append(path)
        except Exception as e:  # noqa: BLE001
            failed.append(f"{path}: {e}")
    return {"updated_count": len(updated), "updated": updated, "missing": missing,
            "failed": failed, "skipped": skipped}


register_tool(
    name="import_object_notes",
    description=(
        "把 {对象路径: 备注文本} 的 JSON 导入回 Wwise（GUI「导入备注」的数据版）：按路径查找对象并覆盖 Notes。"
        "传 notes 对象或 file_path 均可；会覆盖既有备注，必须 confirmed=true。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "notes": {"type": "object", "description": "对象路径 -> 备注文本 的映射"},
            "file_path": {"type": "string", "description": "或读取 JSON 文件（格式同上）"},
            "confirmed": {"type": "boolean", "description": "必须为 true"},
        },
        "required": ["confirmed"],
    },
    handler=_handler_import_object_notes,
    group="import_export",
    mutating=True,
    output_schema={"type": "object", "properties": {
        "updated_count": {"type": "integer"}, "updated": {"type": "array"},
        "missing": {"type": "array"}, "failed": {"type": "array"},
    }},
    examples=[{"title": "导入备注",
               "arguments": {"file_path": "D:/out/notes.json", "confirmed": True}}],
)


def _handler_export_all_events(args: dict) -> dict:
    from libraries.utils.wwise import event_utils
    all_events = waapi_utils.find_all_objects_by_type(WwiseObjectType.Event)
    rows = []
    items = []
    for event in all_events:
        try:
            targets = event_utils.get_event_targets(event)
            row = [event.name] + [target.path for target in targets]
            rows.append(row)
            items.append({"name": event.name, "id": event.id,
                          "targets": [{"name": t.name, "id": t.id, "path": t.path} for t in targets]})
        except Exception as e:  # noqa: BLE001
            Logger().warning(f"读取事件目标失败 {event.path}: {e}")
    file_path = str(args.get("file_path") or "")
    result = {"count": len(rows), "events": items}
    if file_path:
        import io as _io
        buf = _io.StringIO()
        writer = csv.writer(buf)
        writer.writerows(rows)
        ok = _write_text(file_path, buf.getvalue())
        result["file_path"] = file_path
        result["written"] = ok
    return result


register_tool(
    name="export_all_events",
    description=(
        "导出全部 Event 的播放目标清单（GUI「导出全部事件」的数据版）：返回每个 Event 及其目标对象列表，"
        "传 file_path 时写 CSV（无表头，首列 Event 名，其后为目标路径）。只读。"
    ),
    parameters={
        "type": "object",
        "properties": {"file_path": {"type": "string", "description": "可选：CSV 写出路径"}},
    },
    handler=_handler_export_all_events,
    group="import_export",
    output_schema={"type": "object", "properties": {
        "count": {"type": "integer"}, "events": {"type": "array"},
        "file_path": {"type": "string"}, "written": {"type": "boolean"},
    }},
    examples=[{"title": "导出事件目标表", "arguments": {"file_path": "D:/out/events.csv"}}],
)


def _handler_build_event_bank_map(args: dict) -> dict:
    from libraries.utils.wwise import soundbank_utils
    mapping = soundbank_utils.build_event_bank_map()
    file_path = str(args.get("file_path") or "")
    result = {"count": len(mapping), "event_bank_map": mapping}
    if file_path:
        ok = _write_text(file_path, json.dumps(mapping, ensure_ascii=False, indent=2))
        result["file_path"] = file_path
        result["written"] = ok
    return result


register_tool(
    name="build_event_bank_map",
    description=(
        "生成事件与 Bank 的对应关系表（GUI「生成事件 Bank 映射」的数据版）：返回 {Event名: Bank名} 映射；"
        "传 file_path 时写 JSON。只读。"
    ),
    parameters={
        "type": "object",
        "properties": {"file_path": {"type": "string", "description": "可选：JSON 写出路径"}},
    },
    handler=_handler_build_event_bank_map,
    group="import_export",
    output_schema={"type": "object", "properties": {
        "count": {"type": "integer"}, "event_bank_map": {"type": "object"},
        "file_path": {"type": "string"}, "written": {"type": "boolean"},
    }},
    examples=[{"title": "生成 Event→Bank 映射", "arguments": {"file_path": "D:/out/event_bank_map.json"}}],
)


# =====================================================================================
# 本地化补强（localization 组）
# =====================================================================================

def _handler_convert_to_voice(args: dict) -> dict:
    from libraries.utils.wwise import localization_utils
    ids = _require_object_ids(args)
    return _run_per_object(ids, localization_utils.convert_to_voice)


register_tool(
    name="convert_to_voice",
    description=(
        "把 Sound 转为 Voice（GUI「转为 Voice」）：尝试把音频导入工程所有语言槽（保留原 SFX 子目录，缺失时复制 WAV 到语言目录），"
        "删除其他源并标记为 Voice。会修改工程内容与源文件引用。"
    ),
    parameters={
        "type": "object",
        "properties": {"object_ids": {"type": "array", "items": {"type": "string"},
                                     "description": "要转换的 Sound GUID 列表"}},
        "required": ["object_ids"],
    },
    handler=_handler_convert_to_voice,
    group="localization",
    mutating=True,
    output_schema={"type": "object", "properties": {"success_count": {"type": "integer"}, "results": {"type": "array"}}},
    examples=[{"title": "转为 Voice", "arguments": {"object_ids": ["{GUID}"]}}],
)


def _handler_convert_to_sound(args: dict) -> dict:
    from libraries.utils.wwise import localization_utils
    ids = _require_object_ids(args)
    return _run_per_object(ids, localization_utils.convert_to_sound)


register_tool(
    name="convert_to_sound",
    description=(
        "把 Voice 转为普通 Sound（GUI「转为 Sound」）：保留参考语言的音频文件并转为 SFX，"
        "删除其他语言源并取消 Voice 标记。会修改工程内容。"
    ),
    parameters={
        "type": "object",
        "properties": {"object_ids": {"type": "array", "items": {"type": "string"},
                                     "description": "要转换的 Sound GUID 列表"}},
        "required": ["object_ids"],
    },
    handler=_handler_convert_to_sound,
    group="localization",
    mutating=True,
    output_schema={"type": "object", "properties": {"success_count": {"type": "integer"}, "results": {"type": "array"}}},
    examples=[{"title": "转为 Sound", "arguments": {"object_ids": ["{GUID}"]}}],
)


# =====================================================================================
# 选中/表格类操作的 MCP 等价：move/copy to selection、add to selected bank
# =====================================================================================

def _handler_move_to_selection(args: dict) -> dict:
    from libraries.utils.wwise import common_utils
    ids = _require_object_ids(args)
    return _run_per_object(ids, common_utils.move_to_selection)


register_tool(
    name="move_to_selection",
    description=(
        "把对象移动到 Wwise 当前选中对象之下（GUI「移动到当前选中」）。MCP 用 get_selected_objects 取当时 Wwise 的选中对象。"
        "会改变对象层级。"
    ),
    parameters={
        "type": "object",
        "properties": {"object_ids": {"type": "array", "items": {"type": "string"},
                                     "description": "要移动的对象 GUID 列表"}},
        "required": ["object_ids"],
    },
    handler=_handler_move_to_selection,
    group="core",
    mutating=True,
    output_schema={"type": "object", "properties": {"success_count": {"type": "integer"}, "results": {"type": "array"}}},
    examples=[{"title": "移到 Wwise 当前选中对象下", "arguments": {"object_ids": ["{GUID}"]}}],
)


def _handler_copy_from_selection(args: dict) -> dict:
    from libraries.utils.wwise import common_utils
    ids = _require_object_ids(args)
    return _run_per_object(ids, common_utils.copy_from_selection)


register_tool(
    name="copy_from_selection",
    description=(
        "把 Wwise 当前选中的对象复制到指定对象之下（GUI「从当前选中复制」）。会创建新对象。"
    ),
    parameters={
        "type": "object",
        "properties": {"object_ids": {"type": "array", "items": {"type": "string"},
                                     "description": "作为父级的对象 GUID 列表"}},
        "required": ["object_ids"],
    },
    handler=_handler_copy_from_selection,
    group="core",
    mutating=True,
    output_schema={"type": "object", "properties": {"success_count": {"type": "integer"}, "results": {"type": "array"}}},
    examples=[{"title": "从 Wwise 当前选中复制到这些对象下", "arguments": {"object_ids": ["{GUID}"]}}],
)




