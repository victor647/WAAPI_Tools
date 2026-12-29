"""填补缺失资源工具的无 Qt 数据层：分析 Sound 缺失语言，批量补静音/正弦波（GUI 与 MCP 共用）。"""
from __future__ import annotations

from libraries.utils.log_utils import Logger
from libraries.utils.wwise import audio_source_utils, localization_utils, waapi_utils
from objects.wwise_object import WwiseObjectType

MODE_SILENCE = "silence"
MODE_SINE = "sine"


def group_audio_sources_by_parent(sounds: list) -> tuple[dict, dict]:
    children = waapi_utils.get_children_of_objects(sounds, return_fields=["parent"])
    sources_by_parent = {}
    for child in children:
        if child.type != WwiseObjectType.AudioSource:
            continue
        parent = (child.wwise_dict or {}).get("parent") or {}
        parent_id = parent.get("id") if isinstance(parent, dict) else ""
        if parent_id:
            sources_by_parent.setdefault(parent_id, []).append(child)
    all_sources = [source for sources in sources_by_parent.values() for source in sources]
    languages_by_source = localization_utils.get_sound_languages(all_sources) if all_sources else {}
    return sources_by_parent, languages_by_source


def analyze_missing_languages(sounds: list, project_languages: list) -> list:
    """对每个 Sound 判定缺失语言。返回与 sounds 对齐的列表：非本地化 Sound 为 None，
    否则 {'sound', 'existing', 'missing'}。
    """
    sources_by_parent, languages_by_source = group_audio_sources_by_parent(sounds)
    results = []
    for sound in sounds:
        sources = sources_by_parent.get(sound.id, [])
        languages_by_id = {
            source.id: languages_by_source.get(source.id, localization_utils.SFX_LANGUAGE_NAME)
            for source in sources
        }
        # 只看 Sound 级语言非 SFX 的对象；纯音效/无源对象不参与缺失语言分析
        first_language = next(iter(languages_by_id.values()), localization_utils.SFX_LANGUAGE_NAME)
        if first_language == localization_utils.SFX_LANGUAGE_NAME:
            results.append(None)
            continue
        all_existing = {language for language in languages_by_id.values() if language}
        project_existing = [language for language in project_languages if language in all_existing]
        other_existing = sorted(all_existing - set(project_languages))
        missing = [language for language in project_languages if language not in all_existing]
        results.append({"sound": sound, "existing": project_existing + other_existing, "missing": missing})
    return results


def fill_missing_languages(sounds: list, languages: list, mode: str, duration: float,
                           frequency: int) -> int:
    """给一批 Sound 的缺失语言补占位源（静音/正弦波）。返回新增的占位源数量。"""
    sources_by_parent, languages_by_source = group_audio_sources_by_parent(sounds)
    assignments = []
    for sound in sounds:
        sources = sources_by_parent.get(sound.id, [])
        existing = {
            languages_by_source.get(source.id, localization_utils.SFX_LANGUAGE_NAME)
            for source in sources
        }
        if not any(language != localization_utils.SFX_LANGUAGE_NAME for language in existing):
            continue
        missing = [language for language in languages if language not in existing]
        if missing:
            assignments.append((sound, missing))
    if not assignments:
        return 0
    # 语言 SourcePlugin 只能挂在 Voice 上；这些对象已有非 SFX 源，统一补齐 IsVoice
    if not waapi_utils.set_objects_property_values(
            [(sound, True) for sound, _ in assignments], "IsVoice"):
        Logger().warning("批量设置 IsVoice=True 失败，继续尝试添加语言源")
    if mode == MODE_SINE:
        ok = audio_source_utils.add_sine_batch(assignments, duration, frequency)
    else:
        ok = audio_source_utils.add_silence_batch(assignments, duration)
    return sum(len(missing) for _, missing in assignments) if ok else 0
