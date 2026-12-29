"""多语言对比工具的无 Qt 数据层（GUI 窗口与 MCP 工具共用）。

对应 tools/audio_source/multi_language_compare_window.py 的收集/测量逻辑；
由 libraries/utils/wwise/audio_tools.py 拆分而来。
"""
from __future__ import annotations

import math
import os

import numpy
import soundfile

from libraries.utils import audio_utils
from libraries.utils.wwise import audio_source_utils, event_utils, localization_utils, waapi_utils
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


def _standard_from_name(name) -> audio_utils.LoudnessStandard:
    text = str(name or "rms").lower()
    if text in ("lufs", "lu", "lufs_i"):
        return audio_utils.LoudnessStandard.LUFS
    return audio_utils.LoudnessStandard.RMS


def multi_language_compare(object_ids: list, standard="rms") -> dict:
    """多语言对比窗口的数据版：找出非 SFX Sound 各语言实际在用的源，测裁剪后的响度与时长。"""
    std = _standard_from_name(standard)
    sounds, errors = _as_objects(object_ids)
    sounds = [s for s in sounds if s.type == WwiseObjectType.Sound]
    rows = []
    for sound in sounds:
        try:
            children = waapi_utils.get_child_objects(sound)
            properties_by_id = audio_source_utils.get_source_analysis_properties([sound] + children)
            languages = []
            grouped = {}
            for child in children:
                if child.type != WwiseObjectType.AudioSource:
                    continue
                props = properties_by_id.get(child.id, {})
                language = _language_from_properties(props)
                languages.append(language)
                grouped.setdefault(language, []).append((child, bool(props.get("originalFilePath"))))
            if not languages or languages[0] == localization_utils.SFX_LANGUAGE_NAME:
                continue
            workunit_path = properties_by_id.get(sound.id, {}).get("workUnit.filePath")
            active_ids = {obj.id for obj in audio_source_utils.get_active_sources(
                sound, children=children, workunit_path=workunit_path)}
            sources = {}
            ambiguous = {}
            for language, candidates in grouped.items():
                matched = [child for child, _installed in candidates if child.id in active_ids]
                if matched:
                    sources[language] = matched[0]
                    if len(matched) > 1:
                        ambiguous[language] = [child.name for child in matched]
                    continue
                usable = [child for child, installed in candidates if installed] or [c for c, _ in candidates]
                sources[language] = usable[0]
                if len(usable) > 1:
                    ambiguous[language] = [child.name for child in usable]
            metric = {}
            for language, source in sources.items():
                props = properties_by_id.get(source.id, {})
                loudness, _duration = audio_source_utils.measure_trimmed_audio(source, std, props)
                duration = audio_source_utils.get_trimmed_duration(source, props)
                metric[language] = {
                    "source_id": source.id,
                    "source_name": source.name,
                    "source_path": source.path,
                    "loudness": round(loudness, 3) if isinstance(loudness, (int, float)) else None,
                    "duration": round(duration, 3) if isinstance(duration, (int, float)) else None,
                }
            rows.append({
                "sound_id": sound.id, "sound_name": sound.name, "sound_path": sound.path,
                "languages": metric, "ambiguous_languages": ambiguous,
            })
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{sound.path}: {exc}")
    languages = sorted({lang for row in rows for lang in row["languages"]})
    return {
        "standard": std.value, "unit": std.unit,
        "languages": languages, "rows": rows, "count": len(rows), "errors": errors,
    }


def _language_from_properties(props: dict):
    value = (props or {}).get("audioSource:language")
    if isinstance(value, dict):
        return value.get("name") or None
    if isinstance(value, str):
        return value or None
    return None


# ---- GUI 窗口逐条收集/测量时调用的数据接口（与窗口原逻辑同口径） ----

def language_from_properties(properties: dict) -> str:
    # 批量取回的属性里读语言名；取不到按 SFX 处理
    language = (properties or {}).get('audioSource:language')
    if isinstance(language, dict):
        name = language.get('name')
        if name:
            return str(name)
    elif isinstance(language, str) and language:
        return language
    return localization_utils.SFX_LANGUAGE_NAME


def collect_language_sources(sound) -> dict:
    """收集单个 Sound 各语言实际在用的 AudioSource。

    返回 {'sound', 'sources', 'ambiguous', 'properties', 'loudness', 'duration'}；
    SFX 或没有音频源时返回 {}。
    """
    from libraries.utils.log_utils import Logger

    children = waapi_utils.get_child_objects(sound)
    grouped = {}
    properties_by_id = audio_source_utils.get_source_analysis_properties([sound] + children)
    languages = []
    for child in children:
        if child.type != WwiseObjectType.AudioSource:
            continue
        properties = properties_by_id.get(child.id, {})
        language = language_from_properties(properties)
        languages.append(language)
        grouped.setdefault(language, []).append((child, bool(properties.get('originalFilePath'))))
    if not languages or languages[0] == localization_utils.SFX_LANGUAGE_NAME:
        return {}
    workunit_path = properties_by_id.get(sound.id, {}).get('workUnit.filePath')
    active_ids = {obj.id for obj in audio_source_utils.get_active_sources(
        sound, children=children, workunit_path=workunit_path)}
    sources = {}
    ambiguous = {}
    guessed = {}
    for language, candidates in grouped.items():
        matched = [child for child, _installed in candidates if child.id in active_ids]
        if matched:
            sources[language] = matched[0]
            if len(matched) > 1:
                ambiguous[language] = [child.name for child in matched]
            continue
        usable = [child for child, installed in candidates if installed] or [child for child, _installed in candidates]
        sources[language] = usable[0]
        if len(usable) > 1:
            ambiguous[language] = [child.name for child in usable]
            guessed[language] = [child.name for child in usable]
    if guessed:
        detail = '；'.join(f'{language}: {"、".join(names)}' for language, names in guessed.items())
        Logger().warning(f'[{sound.name}] 这些语言在 ActiveSourceList 里没有匹配的源（{detail}），'
                         '暂按「已导入优先、其次取第一个」统计，可能不是 in use 的那个')
    if ambiguous:
        detail = '；'.join(f'{language}: {"、".join(names)}' for language, names in ambiguous.items())
        Logger().debug(f'[{sound.name}] 同语言多个 AudioSource：{detail}')
    return {'sound': sound, 'sources': sources, 'ambiguous': ambiguous,
            'properties': properties_by_id, 'loudness': {}, 'duration': {}}


def measure_source(source, standard, properties: dict = None) -> tuple:
    """测量单个 AudioSource 的（裁剪后）响度与时长。"""
    properties = properties or {}
    loudness, _duration = audio_source_utils.measure_trimmed_audio(source, standard, properties)
    duration = audio_source_utils.get_trimmed_duration(source, properties)
    return loudness, duration


CLIP_LIMIT_PEAK = 1.0


def adjust_trimmed_file(source, file_path: str, current_loudness, target: float, standard) -> dict:
    """按目标响度调整单个被裁剪音频文件（只看实际播放区间做削波保护）。"""
    if current_loudness is None or current_loudness <= audio_utils.MIN_LOUDNESS_DB or not os.path.exists(file_path):
        return {"status": "无信号"}
    with soundfile.SoundFile(file_path) as sound_file:
        data = sound_file.read(dtype="float32")
        samplerate = sound_file.samplerate
        subtype = sound_file.subtype
        total_frames = sound_file.frames
    start_frame, end_frame = audio_source_utils.get_trimmed_frame_range(source, total_frames, samplerate)
    played = data[start_frame:end_frame]
    peak = float(numpy.max(numpy.abs(played))) if played.size else 0.0
    applied_gain = target - current_loudness
    limited = False
    if peak > 0 and applied_gain > 0:
        limit_gain = 20 * math.log10(CLIP_LIMIT_PEAK / peak)
        if applied_gain > limit_gain:
            applied_gain = limit_gain
            limited = True
    factor = 10 ** (applied_gain / 20)
    numpy.clip(data * factor, -CLIP_LIMIT_PEAK, CLIP_LIMIT_PEAK, out=data)
    soundfile.write(file_path, data, samplerate, subtype=subtype)
    new_loudness, _duration = audio_source_utils.measure_trimmed_audio(source, standard)
    return {"status": "adjusted", "old_loudness": current_loudness, "new_loudness": new_loudness,
            "limited": limited, "applied_gain_db": applied_gain}
