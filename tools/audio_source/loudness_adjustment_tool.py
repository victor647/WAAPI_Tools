"""响度调整工具的无 Qt 数据层（GUI 窗口与 MCP 工具共用）。

对应 tools/audio_source/loudness_adjustment_window.py 的分析/调整逻辑；
由 libraries/utils/wwise/audio_tools.py 拆分而来。
"""
from __future__ import annotations

import math
import os
from datetime import datetime

import numpy
import soundfile

from libraries.utils import audio_utils
from libraries.utils.wwise import audio_source_utils, event_utils, localization_utils, mixing_utils, waapi_utils
from objects.wwise_object import WwiseObject, WwiseObjectType

# 与 GUI 窗口一致：不出现削波的峰值上限
CLIP_LIMIT_PEAK = 1.0
# 与 audio_silence_trim_window 一致的分析窗口采样数
SOUND_FRAME_SAMPLES = 128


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


def _resolve_loudness_targets(object_ids=None, file_paths=None) -> tuple[list[dict], list[str]]:
    # 返回 entries: [{'key','path','wwise_objects'}]；按绝对路径合并多个引用它的对象
    entries: list[dict] = []
    by_key: dict[str, dict] = {}
    errors: list[str] = []

    if object_ids:
        sources, errs = _audio_sources_of_objects(object_ids)
        errors.extend(errs)
        if sources:
            properties = waapi_utils.get_objects_properties(sources, ["originalFilePath"])
            for source in sources:
                file_path = (properties.get(source.id) or {}).get("originalFilePath") or ""
                if not file_path or not os.path.exists(file_path):
                    errors.append(f"{source.name}: 找不到源文件")
                    continue
                key = os.path.normcase(os.path.abspath(file_path))
                if key not in by_key:
                    by_key[key] = {"key": key, "path": os.path.abspath(file_path), "wwise_objects": []}
                    entries.append(by_key[key])
                by_key[key]["wwise_objects"].append(source)
    for file_path in file_paths or []:
        absolute = os.path.abspath(str(file_path))
        key = os.path.normcase(absolute)
        if key in by_key or not os.path.exists(absolute):
            if not os.path.exists(absolute):
                errors.append(f"文件不存在：{absolute}")
            continue
        by_key[key] = {"key": key, "path": absolute, "wwise_objects": []}
        entries.append(by_key[key])
    return entries, errors


def _standard_from_name(name) -> audio_utils.LoudnessStandard:
    text = str(name or "rms").lower()
    if text in ("lufs", "lu", "lufs_i"):
        return audio_utils.LoudnessStandard.LUFS
    return audio_utils.LoudnessStandard.RMS


def _fmt_loudness(loudness, unit: str) -> str:
    if loudness is None:
        return ""
    if loudness <= audio_utils.MIN_LOUDNESS_DB:
        return "无信号"
    return f"{loudness:.1f} {unit}"


def _loudness_status(loudness, final, target, tolerance) -> str:
    if loudness is None:
        return ""
    if loudness <= audio_utils.MIN_LOUDNESS_DB:
        return "完全静音"
    value = final if final is not None else loudness
    delta = target - value
    if abs(delta) <= tolerance:
        return "无需处理"
    return "需提高" if delta > 0 else "需降低"


def _serialize_gain_chain(details) -> list:
    """把 mixing_utils.get_gain_details 的 [(node, {属性: 值})] 序列化成可 JSON 的行（含每级小计）。"""
    rows = []
    for node, values in details:
        values = values or {}
        rows.append({
            "id": node.id,
            "name": node.name,
            "path": node.path,
            "type": str((node.wwise_dict or {}).get("type", "") or ""),
            "values": {key: round(float(value), 3) for key, value in values.items()},
            "subtotal_db": round(sum(values.values()), 3),
        })
    return rows


def loudness_report(object_ids=None, file_paths=None, standard="rms",
                    target_loudness: float | None = None, tolerance: float | None = None,
                    include_chain_detail: bool = False) -> dict:
    """响度调整窗口的「一键分析」：测源文件响度 + 引用对象的链路音量偏移（对象/总线），给最终响度与状态。"""
    from data import user_config

    saved = user_config.get_window_settings("loudness_adjustment") or {}
    if target_loudness is None:
        target_loudness = float(saved.get("target_loudness_db", -16.0))
    if tolerance is None:
        tolerance = float(saved.get("tolerance_db", 1.0))
    std = _standard_from_name(standard or saved.get("loudness_standard", "rms"))
    entries, errors = _resolve_loudness_targets(object_ids=object_ids, file_paths=file_paths)
    rows = []
    gain_cache = mixing_utils.GainOffsetCache()
    for entry in entries:
        path = entry["path"]
        try:
            if not os.path.exists(path):
                raise FileNotFoundError(path)
            loudness = audio_utils.calculate_loudness_by_standard(path, std)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{path}: {exc}")
            loudness = None
        object_gain = bus_gain = None
        gain_details = []
        if entry["wwise_objects"]:
            for obj in entry["wwise_objects"]:
                try:
                    og, bg = mixing_utils.get_gain_offsets(obj, gain_cache)
                    details = {"object_id": obj.id, "name": obj.name, "path": obj.path,
                               "object_gain_db": round(float(og), 3), "bus_gain_db": round(float(bg), 3)}
                    if include_chain_detail:
                        # 与「响度调整明细」窗口同口径：对象链 / 总线链逐级每个属性的增益
                        object_details, bus_details = mixing_utils.get_gain_details(obj, gain_cache)
                        details["object_chain"] = _serialize_gain_chain(object_details)
                        details["bus_chain"] = _serialize_gain_chain(bus_details)
                    gain_details.append(details)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{obj.path}: 读取音量偏移失败 {exc}")
            if gain_details:
                object_gain = round(gain_details[0]["object_gain_db"], 3)
                bus_gain = round(gain_details[0]["bus_gain_db"], 3)
                # 多个引用对象取值不一致时视为不唯一（与 GUI 同口径：留空）
                if any(abs(d["object_gain_db"] - object_gain) > 1e-6 for d in gain_details):
                    object_gain = None
                if any(abs(d["bus_gain_db"] - bus_gain) > 1e-6 for d in gain_details):
                    bus_gain = None
        final_loudness = None
        if loudness is not None and object_gain is not None and bus_gain is not None:
            final_loudness = round(loudness + object_gain + bus_gain, 3)
        status = _loudness_status(loudness, final_loudness, target_loudness, tolerance)
        rows.append({
            "path": path,
            "name": os.path.basename(path),
            "wwise_object_ids": [obj.id for obj in entry["wwise_objects"]],
            "loudness": round(loudness, 3) if loudness is not None else None,
            "loudness_text": _fmt_loudness(loudness, std.unit),
            "object_gain_db": object_gain,
            "bus_gain_db": bus_gain,
            "final_loudness": final_loudness,
            "final_loudness_text": _fmt_loudness(final_loudness, std.unit) if final_loudness is not None else "",
            "status": status,
            "gain_details": gain_details,
        })
    return {
        "standard": std.value,
        "unit": std.unit,
        "target_loudness": target_loudness,
        "tolerance": tolerance,
        "rows": rows,
        "count": len(rows),
        "errors": errors,
    }


def loudness_adjust(object_ids=None, file_paths=None, standard="rms",
                    target_loudness: float | None = None, tolerance: float | None = None,
                    apply: bool = False) -> dict:
    """响度调整窗口的「统一响度」：把文件响度调整到目标（最终响度口径：目标 − 链路偏移）。

    默认 apply=False 只给方案不改文件；apply=True 时才会改写源 wav 文件（按峰值削波保护）。
    """
    from data import user_config

    saved = user_config.get_window_settings("loudness_adjustment") or {}
    if target_loudness is None:
        target_loudness = float(saved.get("target_loudness_db", -16.0))
    if tolerance is None:
        tolerance = float(saved.get("tolerance_db", 1.0))
    std = _standard_from_name(standard or saved.get("loudness_standard", "rms"))
    report = loudness_report(object_ids=object_ids, file_paths=file_paths, standard=std.value,
                             target_loudness=target_loudness, tolerance=tolerance)
    rows = []
    for row in report["rows"]:
        current = row["loudness"]
        if current is None:
            continue
        gain_total = 0.0
        if row["object_gain_db"] is not None and row["bus_gain_db"] is not None:
            gain_total = row["object_gain_db"] + row["bus_gain_db"]
        effective = current + gain_total if (row["object_gain_db"] is not None and row["bus_gain_db"] is not None) else current
        item = {
            "path": row["path"], "name": row["name"],
            "loudness": current, "target": target_loudness,
            "gain_total_db": gain_total,
            "status": "需要调整",
            "applied": False,
            "new_loudness": None,
        }
        if current > audio_utils.MIN_LOUDNESS_DB and abs(target_loudness - effective) <= tolerance:
            item["status"] = "已在目标范围内，跳过"
            rows.append(item)
            continue
        if current <= audio_utils.MIN_LOUDNESS_DB:
            item["status"] = "完全静音，跳过"
            rows.append(item)
            continue
        file_target = target_loudness - gain_total
        applied_gain = file_target - current
        item["planned_gain_db"] = round(applied_gain, 3)
        if not apply:
            rows.append(item)
            continue
        try:
            with soundfile.SoundFile(row["path"]) as sound_file:
                data = sound_file.read(dtype="float32")
                samplerate = sound_file.samplerate
                subtype = sound_file.subtype
            peak = float(numpy.max(numpy.abs(data))) if data.size else 0.0
            limited = False
            actual_gain = applied_gain
            if peak > 0 and actual_gain > 0:
                limit_gain = 20 * math.log10(CLIP_LIMIT_PEAK / peak)
                if actual_gain > limit_gain:
                    actual_gain = limit_gain
                    limited = True
            factor = 10 ** (actual_gain / 20)
            numpy.clip(data * factor, -CLIP_LIMIT_PEAK, CLIP_LIMIT_PEAK, out=data)
            soundfile.write(row["path"], data, samplerate, subtype=subtype)
            new_loudness = audio_utils.calculate_loudness_by_standard(row["path"], std)
            item.update({
                "applied": True, "status": "已调整",
                "applied_gain_db": round(actual_gain, 3),
                "limited": limited,
                "new_loudness": round(new_loudness, 3),
            })
        except (OSError, RuntimeError) as exc:
            item["status"] = f"处理失败：{exc}"
        rows.append(item)
    return {
        "standard": std.value, "unit": std.unit,
        "target_loudness": target_loudness, "tolerance": tolerance,
        "apply": bool(apply),
        "rows": rows, "count": len(rows), "errors": report["errors"],
    }

# ---- GUI 窗口逐条分析/调整时调用的单条数据接口（与窗口原逻辑同口径） ----

def measure_loudness(file_path: str, standard=None) -> float:
    std = standard if isinstance(standard, audio_utils.LoudnessStandard) else _standard_from_name(standard)
    return audio_utils.calculate_loudness_by_standard(file_path, std)


def measure_gain_offsets(objects, gain_cache=None) -> list:
    cache = gain_cache if gain_cache is not None else mixing_utils.GainOffsetCache()
    details = []
    for obj in objects:
        object_gain, bus_gain = mixing_utils.get_gain_offsets(obj, cache)
        details.append((obj, object_gain, bus_gain))
    return details


def adjust_file(file_path: str, current_loudness, target, gain_total: float = 0.0, standard=None) -> dict:
    std = standard if isinstance(standard, audio_utils.LoudnessStandard) else _standard_from_name(standard)
    if current_loudness is None:
        return {"status": "no_analysis"}
    if current_loudness <= audio_utils.MIN_LOUDNESS_DB:
        return {"status": "完全静音"}
    file_target = target - (gain_total or 0.0)
    applied_gain = file_target - current_loudness
    with soundfile.SoundFile(file_path) as sound_file:
        data = sound_file.read(dtype="float32")
        samplerate = sound_file.samplerate
        subtype = sound_file.subtype
    peak = float(numpy.max(numpy.abs(data))) if data.size else 0.0
    limited = False
    if peak > 0 and applied_gain > 0:
        limit_gain = 20 * math.log10(CLIP_LIMIT_PEAK / peak)
        if applied_gain > limit_gain:
            applied_gain = limit_gain
            limited = True
    factor = 10 ** (applied_gain / 20)
    numpy.clip(data * factor, -CLIP_LIMIT_PEAK, CLIP_LIMIT_PEAK, out=data)
    soundfile.write(file_path, data, samplerate, subtype=subtype)
    new_loudness = audio_utils.calculate_loudness_by_standard(file_path, std)
    return {"status": "adjusted", "old_loudness": current_loudness, "new_loudness": new_loudness,
            "limited": limited, "target": target, "applied_gain_db": applied_gain}
