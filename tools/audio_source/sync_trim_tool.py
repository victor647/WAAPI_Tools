"""同步裁剪工具的无 Qt 数据层（GUI 窗口与 MCP 工具共用）。

对应 tools/audio_source/sync_trim_window.py 的裁剪信息读取/同步逻辑；
由 libraries/utils/wwise/audio_tools.py 拆分而来。
"""
from __future__ import annotations

from libraries.utils.wwise import audio_source_utils, event_utils, waapi_utils
from objects.wwise_object import WwiseObject, WwiseObjectType


def _as_objects(object_ids: list) -> tuple[list, list[str]]:
    objects, errors = [], []
    for object_id in object_ids or []:
        try:
            obj = WwiseObject.from_id(str(object_id))
            if obj and obj.is_valid:
                objects.append(obj)
            else:
                errors.append(f"{object_id}: 对象无效")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{object_id}: {e}")
    return objects, errors


def _audio_sources_of_objects(object_ids: list) -> tuple[list, list[str]]:
    # 与 GUI「表格勾选对象」口径类似：对象本身或其子树里的 AudioFileSource
    objects, errors = _as_objects(object_ids)
    sources = []
    seen = set()
    for obj in objects:
        try:
            if obj.type == WwiseObjectType.AudioSource:
                found = [obj]
            elif obj.type == WwiseObjectType.Event:
                found = []
                for target in event_utils.get_event_targets(obj):
                    found.extend(waapi_utils.get_descendants_of_type(target, WwiseObjectType.AudioSource))
            else:
                found = waapi_utils.get_descendants_of_type(obj, WwiseObjectType.AudioSource)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{obj.path}: {e}")
            continue
        for source in found:
            if source.id not in seen:
                seen.add(source.id)
                sources.append(source)
    return sources, errors


# ---------- 同步裁剪 ----------

def _trim_value_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)) and (value == 0 or abs(value + 0.001) < 1e-6):
        return ""
    if isinstance(value, float):
        return f"{value:.3f}".rstrip("0").rstrip(".") or "0"
    return str(value)


def sync_trim_report(object_ids: list) -> dict:
    """同步裁剪窗口的数据版：列出输入对象对应的 AudioSource（同源文件的合并）及裁剪属性。"""
    sources, errors = _audio_sources_of_objects(object_ids)
    properties = audio_source_utils.get_source_analysis_properties(sources) if sources else {}
    rows = []
    for source in sources:
        props = properties.get(source.id, {})
        info = audio_source_utils.get_source_edit_info(source, props)
        relative_path = props.get("originalRelativeFilePath") or ""
        rows.append({
            "source_id": source.id,
            "source_path": source.path,
            "original_relative_path": relative_path,
            "trim_begin": info[0] if info else None,
            "trim_end": info[1] if info else None,
            "fade_in": info[2] if info else None,
            "fade_out": info[3] if info else None,
            "loop_begin": info[4] if info else None,
            "loop_end": info[5] if info else None,
            "display": [(_trim_value_text(v) if v is not None else "") for v in (info or ())],
        })
    return {"rows": rows, "count": len(rows), "errors": errors}


def sync_trim_apply(source_id: str, apply: bool = False) -> dict:
    """以指定 AudioSource 为基准，把同一 originalRelativeFilePath 的所有 AudioSource 的裁剪设置同步为它的值。"""
    source, errors = _as_objects([source_id])
    if not source:
        return {"error": "source_id 无效", "errors": errors}
    source = source[0]
    info = audio_source_utils.get_source_edit_info(source)
    relative_path = waapi_utils.get_object_property(source, "originalRelativeFilePath")
    if not relative_path or not info:
        return {"error": "无法读取源对象路径或裁剪信息", "source_id": source_id}
    targets = waapi_utils.find_audio_sources_by_original_path(relative_path)
    if not apply:
        return {"source_id": source_id, "relative_path": relative_path, "target_count": len(targets),
                "target_ids": [t.id for t in targets], "edit_info": list(info), "applied": False}
    ok = 0
    for target in targets:
        if audio_source_utils.set_source_edit_info(target, *info):
            ok += 1
    return {"source_id": source_id, "relative_path": relative_path,
            "target_count": len(targets), "applied_count": ok, "applied": True}

def format_trim_value(value) -> str:
    """表格显示用：None / 0 / -0.001 等价视为「无」，浮点最多 3 位小数。"""
    if value is None:
        return "无"
    if isinstance(value, (int, float)) and (value == 0 or abs(value + 0.001) < 1e-6):
        return "无"
    if isinstance(value, float):
        text = f"{value:.3f}".rstrip("0").rstrip(".")
        return text if text not in ("", "-") else "0"
    return str(value)


def collect_sync_trim_rows(object_ids) -> dict:
    """同步裁剪窗口的完整数据收集（GUI 与 MCP 共用）：

    输入对象先展开成 AudioSource，按 originalRelativeFilePath 分组，并反查工程内所有同源引用对象
    （组内编号即使用次数），最后读取每个对象的裁剪信息。

    返回 {"rows": [...], "sources": [WwiseObject...], "input_file_count": n, "errors": [...]}
    """
    sources, errors = _audio_sources_of_objects(object_ids)
    if not sources:
        return {"rows": [], "sources": [], "input_file_count": 0, "errors": errors}
    props = waapi_utils.get_objects_properties(sources, ["originalRelativeFilePath"])
    input_by_path: dict = {}
    for source in sources:
        relative_path = (props.get(source.id) or {}).get("originalRelativeFilePath") or ""
        if relative_path:
            input_by_path.setdefault(relative_path, []).append(source)
    ordered = []
    seen_ids = set()
    usage: dict = {}
    path_by_id: dict = {}
    for relative_path, input_sources in input_by_path.items():
        group = list(input_sources)
        group_ids = {obj.id for obj in group}
        for obj in waapi_utils.find_audio_sources_by_original_path(relative_path):
            if obj.id not in group_ids:
                group_ids.add(obj.id)
                group.append(obj)
        usage_index = 0
        for obj in group:
            if obj.id in seen_ids:
                continue
            seen_ids.add(obj.id)
            usage_index += 1
            usage[obj.id] = usage_index
            path_by_id[obj.id] = relative_path
            ordered.append(obj)
    analysis = audio_source_utils.get_source_analysis_properties(ordered) if ordered else {}
    rows = []
    for obj in ordered:
        info = audio_source_utils.get_source_edit_info(obj, analysis.get(obj.id, {}))
        rows.append({
            "source_id": obj.id,
            "source_path": obj.path,
            "original_relative_path": path_by_id.get(obj.id, ""),
            "usage": usage.get(obj.id, ""),
            "trim_begin": info[0] if info else None,
            "trim_end": info[1] if info else None,
            "fade_in": info[2] if info else None,
            "fade_out": info[3] if info else None,
            "loop_begin": info[4] if info else None,
            "loop_end": info[5] if info else None,
        })
    return {"rows": rows, "sources": ordered, "input_file_count": len(input_by_path), "errors": errors}
