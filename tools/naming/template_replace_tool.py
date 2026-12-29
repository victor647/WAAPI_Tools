"""模板替换工具的无 Qt 数据层（GUI 窗口与 MCP 工具共用）。

由 project_tools.py 拆分而来。
"""
from __future__ import annotations

from libraries.utils.wwise import audio_source_utils, localization_utils, waapi_utils
from objects.wwise_object import WwiseObject, WwiseObjectType


def _as_objects(object_ids):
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


# =====================================================================================
# 模板替换
# =====================================================================================

def _template_rename_structure(obj: WwiseObject, old_name: str, new_name: str) -> bool:
    if old_name not in obj.name:
        return False
    return bool(waapi_utils.rename_object(obj, obj.name.replace(old_name, new_name)))


def _template_replace_source_wave(obj: WwiseObject, old_name: str, new_name: str) -> dict:
    renamed = _template_rename_structure(obj, old_name, new_name)
    sources = [s for s in waapi_utils.get_child_objects(obj) if s.type == WwiseObjectType.AudioSource]
    properties_by_id = waapi_utils.get_objects_properties(
        sources, ["originalFilePath", localization_utils.AUDIO_SOURCE_LANGUAGE_PROPERTY])
    replaced = []
    for source in sources:
        properties = properties_by_id.get(source.id)
        original_path = audio_source_utils.get_source_absolute_path(source, properties)
        language = localization_utils.get_sound_language(source, properties)
        new_wave_path = original_path.replace(old_name, new_name)
        waapi_utils.delete_object(source)
        waapi_utils.import_audio_file(new_wave_path, obj, language)
        replaced.append({"old_path": original_path, "new_path": new_wave_path, "language": language})
    return {"renamed": renamed, "sources_replaced": replaced}


def _template_replace_event(obj: WwiseObject, old_name: str, new_name: str) -> dict:
    new_event_name = obj.name.replace(old_name, new_name).replace("_01", "")
    renamed = bool(waapi_utils.rename_object(obj, new_event_name))
    updated_targets = []
    for action in waapi_utils.get_child_objects(obj):
        target = waapi_utils.get_referenced_object(action, "Target")
        if not target:
            continue
        target_full = waapi_utils.get_full_info_from_obj_id(target.id)
        new_target_path = target_full.path.replace(old_name, new_name)
        new_target = waapi_utils.find_object_by_path(new_target_path)
        if new_target:
            waapi_utils.set_object_reference(action, "Target", new_target)
            updated_targets.append({"action_id": action.id, "new_target_id": new_target.id,
                                    "new_target_path": new_target_path})
            from libraries.utils.wwise import common_utils
            common_utils.update_notes_and_color(obj)
    return {"renamed": renamed, "new_event_name": new_event_name, "updated_targets": updated_targets}


def _template_replace_bank(bank: WwiseObject, old_name: str, new_name: str) -> dict:
    new_bank_name = bank.name.replace(old_name, new_name).replace("_01", "")
    renamed = bool(waapi_utils.rename_object(bank, new_bank_name))
    old_inclusions = waapi_utils.get_bank_inclusions(bank)
    waapi_utils.clear_bank_inclusions(bank)
    reattached = 0
    for old_inclusion_obj in old_inclusions:
        target_full = waapi_utils.get_full_info_from_obj_id(old_inclusion_obj["object"])
        new_target_path = target_full.path.replace(old_name, new_name)
        new_target = waapi_utils.find_object_by_path(new_target_path)
        if new_target:
            waapi_utils.set_bank_inclusion_object(bank, new_target, False, old_inclusion_obj["filter"])
            reattached += 1
    return {"renamed": renamed, "new_bank_name": new_bank_name, "inclusions": len(old_inclusions),
            "reattached": reattached}


def template_replace(object_ids: list, old_name: str, new_name: str,
                     replace_type: str = "structure") -> dict:
    """按模板把对象名里的 old_name 换成 new_name，并按类型做相应替换。

    replace_type: 'audio_source'（Sound：改名 + 替换源 wav）、'event'（Event：改名 + 重指 Action Target）、
    'sound_bank'（Bank：改名 + 重连 include）、'structure'（只做名称替换）。
    """
    if not old_name:
        return {"error": "old_name 不能为空"}
    objs, errors = _as_objects(object_ids)
    results = []
    for obj in objs:
        item = {"id": obj.id, "name": obj.name, "type": obj.type.value, "path": obj.path}
        try:
            if replace_type == "structure":
                item["changed"] = _template_rename_structure(obj, old_name, new_name)
            elif replace_type == "audio_source" and obj.type == WwiseObjectType.Sound:
                if old_name in obj.name:
                    item.update(_template_replace_source_wave(obj, old_name, new_name))
                    item["changed"] = True
                else:
                    item["changed"] = False
            elif replace_type == "audio_source" and obj.type == WwiseObjectType.AudioSource:
                item["changed"] = False
            elif replace_type == "event" and obj.type == WwiseObjectType.Event:
                if old_name in obj.name:
                    item.update(_template_replace_event(obj, old_name, new_name))
                    item["changed"] = True
                else:
                    item["changed"] = False
            elif replace_type == "sound_bank" and obj.type == WwiseObjectType.SoundBank:
                if old_name in obj.name:
                    item.update(_template_replace_bank(obj, old_name, new_name))
                    item["changed"] = True
                else:
                    item["changed"] = False
            else:
                # 与 GUI 窗口原逻辑一致：其它类型都只做「名称里的 old -> new」结构改名
                item["changed"] = _template_rename_structure(obj, old_name, new_name)
        except Exception as e:  # noqa: BLE001
            item["error"] = str(e)
            errors.append(f"{obj.path}: {e}")
        results.append(item)
    return {"replace_type": replace_type, "old_name": old_name, "new_name": new_name,
            "count": len(results), "changed_count": sum(1 for r in results if r.get("changed")),
            "rows": results, "errors": errors}
