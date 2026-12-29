"""静音裁剪工具的无 Qt 数据层（GUI 窗口与 MCP 工具共用）。

对应 tools/audio_source/audio_silence_trim_window.py 的分析/裁剪逻辑；
由 libraries/utils/wwise/audio_tools.py 拆分而来。
"""
from __future__ import annotations

import os
import time

import soundfile

from libraries.utils import audio_utils
from libraries.utils.wwise import audio_source_utils, event_utils, waapi_utils
from objects.wwise_object import WwiseObject, WwiseObjectType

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


def _silence_settings(cut_threshold_db, trim_head_threshold_ms, trim_tail_threshold_ms,
                      fade_in_ms, fade_out_ms) -> dict:
    from data import user_config

    saved = user_config.get_window_settings("audio_silence_trim") or {}
    return {
        "cut_threshold_db": float(cut_threshold_db if cut_threshold_db is not None else saved.get("cut_threshold_db", -60.0)),
        "trim_head_threshold_ms": float(trim_head_threshold_ms if trim_head_threshold_ms is not None else saved.get("trim_head_threshold_ms", 100.0)),
        "trim_tail_threshold_ms": float(trim_tail_threshold_ms if trim_tail_threshold_ms is not None else saved.get("trim_tail_threshold_ms", 100.0)),
        "fade_in_ms": float(fade_in_ms if fade_in_ms is not None else saved.get("fade_in_ms", 0.0)),
        "fade_out_ms": float(fade_out_ms if fade_out_ms is not None else saved.get("fade_out_ms", 0.0)),
    }


def silence_trim_report(file_paths=None, object_ids=None, cut_threshold_db=None,
                        trim_head_threshold_ms=None, trim_tail_threshold_ms=None,
                        fade_in_ms=None, fade_out_ms=None,
                        trim_head=True, trim_tail=True) -> dict:
    """静音裁剪窗口的「分析音频」：分析每个 wav 的头/尾静音时长、占比与是否可裁剪。"""
    settings = _silence_settings(cut_threshold_db, trim_head_threshold_ms, trim_tail_threshold_ms,
                                 fade_in_ms, fade_out_ms)
    threshold_linear = audio_utils.decibel_to_linear(settings["cut_threshold_db"])
    fade_in = settings["fade_in_ms"] / 1000.0
    fade_out = settings["fade_out_ms"] / 1000.0
    head_threshold = max(settings["trim_head_threshold_ms"] / 1000.0, fade_in)
    tail_threshold = max(settings["trim_tail_threshold_ms"] / 1000.0, fade_out)

    paths = [str(p) for p in (file_paths or [])]
    errors = []
    if object_ids:
        sources, errs = _audio_sources_of_objects(object_ids)
        errors.extend(errs)
        if sources:
            props = waapi_utils.get_objects_properties(sources, ["originalFilePath"])
            for source in sources:
                p = (props.get(source.id) or {}).get("originalFilePath") or ""
                if p and p not in paths:
                    paths.append(p)
    rows = []
    for file_path in paths:
        if not os.path.exists(file_path):
            errors.append(f"文件不存在：{file_path}")
            continue
        try:
            with soundfile.SoundFile(file_path) as sound_file:
                audio_data = sound_file.read()
                frames, samplerate = sound_file.frames, sound_file.samplerate
        except (OSError, RuntimeError) as error:
            errors.append(f"{os.path.basename(file_path)}: 读取失败 {error}")
            continue
        duration = round(frames / samplerate, 3) if samplerate else 0.0
        head_silence = tail_silence = None
        if trim_head:
            silence_frames = audio_utils.get_silence_duration_frames(
                audio_data, SOUND_FRAME_SAMPLES, threshold_linear, False)
            head_silence = round(silence_frames * SOUND_FRAME_SAMPLES / samplerate, 3)
        if trim_tail:
            silence_frames = audio_utils.get_silence_duration_frames(
                audio_data, SOUND_FRAME_SAMPLES, threshold_linear, True)
            tail_silence = round(silence_frames * SOUND_FRAME_SAMPLES / samplerate, 3)
        if audio_utils.get_sound_frame_max_amp(audio_data) == 0:
            if trim_head:
                head_silence = duration
            if trim_tail:
                tail_silence = duration
            status = "完全静音"
            head_trimmable = tail_trimmable = False
        else:
            head_trimmable = bool(trim_head and head_silence is not None and head_silence > head_threshold)
            tail_trimmable = bool(trim_tail and tail_silence is not None and tail_silence > tail_threshold)
            analyzed = (head_silence or 0.0) + (tail_silence or 0.0)
            if analyzed >= duration - 1e-6:
                status = "整段低于阈值"
            elif head_trimmable or tail_trimmable:
                status = "可裁剪"
            else:
                status = "无需裁剪"
        ratio_percent = None
        if head_silence is not None or tail_silence is not None:
            analyzed_duration = (head_silence or 0.0) + (tail_silence or 0.0)
            ratio_percent = round(min(100.0, analyzed_duration / duration * 100), 1) if duration > 0 else 0.0
        rows.append({
            "path": os.path.abspath(file_path),
            "duration": duration,
            "head_silence": head_silence,
            "tail_silence": tail_silence,
            "head_trimmable": head_trimmable,
            "tail_trimmable": tail_trimmable,
            "silence_ratio_percent": ratio_percent,
            "status": status,
        })
    return {"settings": settings, "rows": rows, "count": len(rows), "errors": errors}


def silence_trim_apply(file_paths=None, object_ids=None, mode="trim",
                       cut_threshold_db=None, trim_head_threshold_ms=None, trim_tail_threshold_ms=None,
                       fade_in_ms=None, fade_out_ms=None, trim_head=True, trim_tail=True,
                       apply: bool = False) -> dict:
    """静音裁剪窗口的「开始裁剪」。

    mode='trim' 裁剪 wav 源文件（改文件，写回原路径）；
    mode='zero' 把静音段置 0（不缩短时长）；
    mode='wwise' 只改 Wwise AudioFileSource 的 TrimBegin/TrimEnd/FadeIn/FadeOut（不动源文件）。
    apply=False 只返回方案不执行。
    """
    report = silence_trim_report(
        file_paths=file_paths, object_ids=object_ids, cut_threshold_db=cut_threshold_db,
        trim_head_threshold_ms=trim_head_threshold_ms, trim_tail_threshold_ms=trim_tail_threshold_ms,
        fade_in_ms=fade_in_ms, fade_out_ms=fade_out_ms, trim_head=trim_head, trim_tail=trim_tail)
    settings = report["settings"]
    fade_in = settings["fade_in_ms"] / 1000.0
    fade_out = settings["fade_out_ms"] / 1000.0
    head_threshold = max(settings["trim_head_threshold_ms"] / 1000.0, fade_in)
    tail_threshold = max(settings["trim_tail_threshold_ms"] / 1000.0, fade_out)
    if mode not in ("trim", "zero", "wwise"):
        return {"error": "mode 只能是 trim / zero / wwise"}

    # wwise 模式：按文件路径找到输入对象解析出来的 AudioSource
    sources_by_path: dict[str, list] = {}
    if mode == "wwise" and object_ids:
        sources, _errs = _audio_sources_of_objects(object_ids)
        if sources:
            props = waapi_utils.get_objects_properties(sources, ["originalFilePath"])
            for source in sources:
                p = (props.get(source.id) or {}).get("originalFilePath") or ""
                if p:
                    sources_by_path.setdefault(os.path.normcase(os.path.normpath(p)), []).append(source)

    results = []
    for row in report["rows"]:
        path = row["path"]
        item = {"path": path, "status": "无需处理", "applied": False}
        head_silence = row["head_silence"] or 0.0
        tail_silence = row["tail_silence"] or 0.0
        trim_h = bool(trim_head and head_silence > head_threshold)
        trim_t = bool(trim_tail and tail_silence > tail_threshold)
        if row["status"] in ("完全静音", "整段低于阈值"):
            item["status"] = f"{row['status']}，跳过"
            results.append(item)
            continue
        if not trim_h and not trim_t:
            results.append(item)
            continue
        item["trim_head"] = trim_h
        item["trim_tail"] = trim_t
        if mode == "wwise":
            sources = sources_by_path.get(os.path.normcase(os.path.normpath(path)), [])
            if not sources:
                item["status"] = "无Wwise对象，跳过"
                results.append(item)
                continue
            duration = row["duration"]
            trim_begin = max(0.0, head_silence - fade_in) if trim_h else None
            trim_end = max(0.0, duration - (tail_silence - fade_out)) if trim_t else None
            if trim_begin is not None and duration > 0:
                trim_begin = min(trim_begin, duration)
            if trim_end is not None and trim_begin is not None:
                trim_end = max(trim_end, trim_begin)
            retained = (duration - (trim_begin or 0.0) - (duration - trim_end)
                        if (duration > 0 and trim_end is not None) else duration - (trim_begin or 0.0))
            fi = min(fade_in, max(0.0, retained)) if trim_h else None
            fo = min(fade_out, max(0.0, retained)) if trim_t else None
            item.update({"trim_begin": trim_begin, "trim_end": trim_end, "fade_in": fi, "fade_out": fo})
            if not apply:
                item["status"] = "待执行"
                results.append(item)
                continue
            ok = 0
            for source in sources:
                old_info = audio_source_utils.get_source_edit_info(source) or (None,) * 6
                if audio_source_utils.set_source_trim_range(source, trim_begin, trim_end, fi, fo, current=old_info):
                    ok += 1
            item["applied"] = ok > 0
            item["status"] = "已在Wwise裁剪" if ok else "设置裁剪失败"
            results.append(item)
            continue
        item["status"] = "待执行" if not apply else "处理中"
        if not apply:
            results.append(item)
            continue
        try:
            with soundfile.SoundFile(path) as sound_file:
                audio_data = sound_file.read()
                sample_rate = sound_file.samplerate
                subtype = sound_file.subtype
        except (OSError, RuntimeError) as error:
            item["status"] = f"读取失败：{error}"
            results.append(item)
            continue
        if mode == "zero":
            if trim_h:
                end_sample = int(round(head_silence * sample_rate))
                audio_data[:end_sample] = 0
                audio_utils.fade(audio_data, int(fade_in * sample_rate), 1)
            if trim_t:
                start_sample = len(audio_data) - int(round(tail_silence * sample_rate))
                audio_data[start_sample:] = 0
                audio_utils.fade(audio_data, int(fade_out * sample_rate), -1)
            status = "已置0"
        else:
            if trim_h:
                audio_data = audio_utils.trim(audio_data, (head_silence - fade_in) * sample_rate, 0)
                audio_utils.fade(audio_data, int(fade_in * sample_rate), 1)
            if trim_t:
                keep_samples = len(audio_data) - (tail_silence - fade_out) * sample_rate
                if keep_samples > 0:
                    audio_data = audio_utils.trim(audio_data, 0, keep_samples)
                audio_utils.fade(audio_data, int(fade_out * sample_rate), -1)
            status = "已裁剪"
        try:
            soundfile.write(file=path, data=audio_data, samplerate=sample_rate, subtype=subtype)
            item["status"] = status
            item["applied"] = True
        except (OSError, RuntimeError) as error:
            item["status"] = f"写入失败：{error}"
        results.append(item)
    return {
        "mode": mode, "apply": bool(apply), "settings": settings,
        "rows": results, "count": len(results), "errors": report["errors"],
    }


def apply_wwise_trim(sources, file_path: str, head_seconds: float, tail_seconds: float,
                     duration: float, trim_head: bool, trim_tail: bool,
                     fade_in_seconds: float = 0.0, fade_out_seconds: float = 0.0) -> dict:
    """Wwise 内部裁剪：只改给定 AudioSource 的 TrimBegin/TrimEnd/FadeIn/FadeOut（不动源文件）。

    保留 fade 长度的静音作为淡变区（与文件模式一致）；TrimBegin/TrimEnd 是从头算的绝对时间位置。
    """
    from libraries.utils.log_utils import Logger

    if not sources:
        Logger().warning(f'[{os.path.basename(file_path)}] 没有对应的 AudioFileSource，跳过：'
                         '该文件不是从主窗口对象解析得到的；如需修改 Wwise，请从主窗口选择对象后打开此工具')
        return {"status": "无Wwise对象", "ok": False, "failed": False, "updated_count": 0, "failed_count": 0}
    if duration <= 0:
        try:
            with soundfile.SoundFile(file_path) as sound_file:
                duration = sound_file.frames / sound_file.samplerate
        except (OSError, RuntimeError):
            duration = 0.0
    if trim_tail and duration <= 0:
        Logger().warning(f'[{os.path.basename(file_path)}] 读不到文件时长，无法计算 TrimEnd，跳过尾部裁剪')
        trim_tail = False
    trim_begin = max(0.0, head_seconds - fade_in_seconds) if trim_head else None
    trim_end = max(0.0, duration - (tail_seconds - fade_out_seconds)) if trim_tail else None
    if trim_begin is not None and duration > 0:
        trim_begin = min(trim_begin, duration)
    if trim_end is not None and trim_begin is not None:
        trim_end = max(trim_end, trim_begin)
    retained = duration - (trim_begin or 0.0) - (duration - trim_end) if (duration > 0 and trim_end is not None) \
        else duration - (trim_begin or 0.0)
    fade_in = min(fade_in_seconds, max(0.0, retained)) if trim_head else None
    fade_out = min(fade_out_seconds, max(0.0, retained)) if trim_tail else None
    updated_count = 0
    failed_count = 0
    for source in sources:
        old_info = audio_source_utils.get_source_edit_info(source) or (None, None, None, None, None, None)
        started = time.perf_counter()
        modified = audio_source_utils.set_source_trim_range(
            source, trim_begin, trim_end, fade_in, fade_out, current=old_info)
        elapsed = time.perf_counter() - started
        if elapsed >= 2:
            Logger().warning(f'[{source.name}] Wwise 写入裁剪属性耗时 {elapsed:.1f}s（Wwise 可能正忙或工程仍在加载）')
        if modified:
            updated_count += 1
            Logger().debug(f'[{source.name}] Wwise 裁剪区间：TrimBegin {old_info[0]} -> {trim_begin}，'
                           f'TrimEnd {old_info[1]} -> {trim_end}，'
                           f'FadeIn {old_info[2]} -> {fade_in}，FadeOut {old_info[3]} -> {fade_out}')
        else:
            failed_count += 1
            Logger().error(f'[{source.name}] 设置裁剪区间失败：TrimBegin={trim_begin} TrimEnd={trim_end} '
                           f'FadeIn={fade_in} FadeOut={fade_out}')
    Logger().debug(f'[{os.path.basename(file_path)}] 已在 Wwise 中设置裁剪区间：'
                   f'TrimBegin={trim_begin} TrimEnd={trim_end} FadeIn={fade_in} FadeOut={fade_out}'
                   f'（{updated_count} 个 AudioFileSource）')
    status = f'部分失败({failed_count})' if failed_count else '已在Wwise裁剪'
    return {"status": status, "ok": failed_count == 0, "failed": failed_count > 0,
            "updated_count": updated_count, "failed_count": failed_count,
            "trim_begin": trim_begin, "trim_end": trim_end, "fade_in": fade_in, "fade_out": fade_out}
