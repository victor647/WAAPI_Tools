"""工程检查规则的无 Qt 数据层：各条校验规则与修复动作（GUI 窗口与 MCP 共用）。

由 tools/project_validation/project_validation_window.py 拆分而来：窗口保留界面与检查流程，
规则函数与对象级修复都放这里。
"""
from __future__ import annotations

import os
import re

from data import project_conventions, user_config
from libraries.utils import audio_utils
from libraries.utils.log_utils import Logger
from libraries.utils.wwise import (
    audio_source_utils, common_utils, container_utils, event_utils, localization_utils,
    mixing_utils, soundbank_utils, waapi_utils, wwise_compat,
)
from objects.wwise_object import WwiseObject, WwiseObjectType

# 对象可用属性/引用名缓存（按对象类型）：同一类型返回的列表一致，避免对每个对象各查一次
_AVAILABLE_NAMES_CACHE: dict[str, set] = {}

# 检查结果表的路径列（第 0 列固定为「选中」）
PATH_COL = 4


def _available_names(obj: WwiseObject) -> set:
    type_name = obj.type.name
    names = _AVAILABLE_NAMES_CACHE.get(type_name)
    if names is None:
        names = set(waapi_utils.get_property_and_reference_names(obj))
        _AVAILABLE_NAMES_CACHE[type_name] = names
    return names


def remove_duplicated_rtpc(obj: WwiseObject):
    # todo - reassign reference to existing rtpc
    obj_name = obj.name
    print(f'已删除重复绑定的RTPC[{obj_name}]')
    return waapi_utils.delete_object(obj)


# 删除非必要的Event
def remove_unnecessary_event(event: WwiseObject):
    event_name = event.name
    # 1P/3P后缀事件转换为播放上层SwitchContainer内容
    suffix = project_conventions.get_net_role_suffix_from_name(event_name)
    if suffix:
        new_event_name = event_name[:-len(suffix)]
        existing_event = waapi_utils.find_object_by_name_and_type(new_event_name, WwiseObjectType.Event)
        if existing_event:
            return True
        waapi_utils.rename_object(event, new_event_name)
        actions = waapi_utils.get_child_objects(event)
        for action in actions:
            target = waapi_utils.get_referenced_object(action, 'Target')
            if target and target.name.endswith(suffix):
                target_parent = waapi_utils.get_parent_object(target)
                if target_parent.type == WwiseObjectType.SwitchContainer:
                    return event_utils.set_action_target(action, target_parent)
    # Stop类型事件直接删除
    else:
        return waapi_utils.delete_object(event)


# 将嵌套的WorkUnit改为Folder类型
def fix_nested_work_unit(work_unit: WwiseObject):
    if len(work_unit.path.split('\\')) > 3:
        return common_utils.convert_to_type(work_unit, WwiseObjectType.Folder)
    return False


# region ProjectStandards
# 取出参与大小写检查的名称分段；返回 None 表示该对象不参与检查
def name_case_words(obj: WwiseObject):
    obj_type = obj.type
    obj_path = obj.path
    if 'Factory' in obj_path:
        return None
    if obj_type == WwiseObjectType.EventAction:
        return None
    # 过滤根目录和MIDI对象
    if obj_type == WwiseObjectType.WorkUnit and len(obj_path.split('\\')) == 2:
        return None
    obj_name = obj.name
    if obj_type == WwiseObjectType.Folder and (obj_path.startswith('MIDI')):
        return None

    words = obj_name.split('_')
    if len(words) == 1:
        words = obj_name.split(' ')
    return words


# 检查对象名是否符合设置里选择的大小写方式（首字母大写/全小写/全大写）
def is_wrong_name_case(obj: WwiseObject):
    words = name_case_words(obj)
    if words is None:
        return False
    mode = project_conventions.get_name_case_mode()
    for word in words:
        if len(word) <= 1:
            continue
        if mode == 'lower':
            pattern = r'^[a-z\d]+$'
        elif mode == 'upper':
            pattern = r'^[A-Z\d]+$'
        else:
            pattern = r'^[A-Z\d][a-zA-Z\d]*$'
        if not re.match(pattern, word):
            return True
    return False


# 按设置的大小写方式重命名对象，用于自动修复「不符合大小写规范」
def rename_to_name_case(obj: WwiseObject) -> bool:
    words = name_case_words(obj)
    if words is None:
        return False
    mode = project_conventions.get_name_case_mode()
    split_char = '_' if '_' in obj.name else ' '
    fixed_words = []
    for word in words:
        if mode == 'lower':
            fixed_words.append(word.lower())
        elif mode == 'upper':
            fixed_words.append(word.upper())
        elif len(word) <= 1:
            fixed_words.append(word)
        else:
            fixed_words.append(word[0].upper() + word[1:])
    new_name = split_char.join(fixed_words)
    if new_name == obj.name:
        return False
    return waapi_utils.rename_object(obj, new_name)


# 检查对象是否命名长度不符合要求
def violates_naming_length(obj: WwiseObject):
    obj_path = obj.path
    if wwise_compat.is_music_object(obj):
        if obj.type in (WwiseObjectType.MusicSegment, WwiseObjectType.MusicTrack):
            return False
        return '_' in obj.name
    if wwise_compat.is_containers_path(obj_path):
        if obj.type == WwiseObjectType.AudioSource:
            return False
        if obj.type == WwiseObjectType.Sound:
            if audio_source_utils.sound_play_from_plugin(obj):
                return False
            return '_' not in obj.name
        return '_' in obj.name
    return False


# 检查对象的颜色是否符合类型规范
def color_mismatch_category(obj: WwiseObject):
    if obj.type == WwiseObjectType.AudioSource:
        return False
    category = project_conventions.get_object_category(obj)
    if not category:
        return False
    obj_color = common_utils.get_object_color(obj)
    color = project_conventions.get_color_by_category(category)
    if color == obj_color or color == obj_color + 13:
        return False
    print(f"Color of {obj.type} [{obj.name}] is {obj_color}, should be {color}")
    return True


# 检查对象是否缺少引用的备注与颜色标记
def wrong_reference_notes_or_color(obj: WwiseObject):
    # 备注与深色标记各自受设置开关控制，关闭的那部分不参与检查
    use_notes = project_conventions.use_event_ref_notes()
    use_dark_color = project_conventions.use_dark_color_for_event_ref()
    obj_type = obj.type
    # 对象是Event且播放别的对象
    if obj.type == WwiseObjectType.Event:
        targets = event_utils.get_event_targets(obj)
        if len(targets) == 1:
            target = targets[0]
            if 'Bus' in target.type.value:
                return False
            references = waapi_utils.get_object_references(target)
            # 对象被唯一事件引用时才检查备注
            if use_notes and len(references) == 1:
                notes = common_utils.get_object_notes(obj)
                if notes != target.path:
                    return True
            return use_dark_color and not has_dark_color_tag(target)
    else:
        references = waapi_utils.get_object_references(obj)
        action_references = [
            reference for reference in references
            if reference.type == WwiseObjectType.EventAction
        ]
        action_properties = waapi_utils.get_objects_properties(action_references, ['ActionType'])
        notes = common_utils.get_object_notes(obj) if use_notes else ''
        obj_path = obj.path
        # 对象被SoundBank引用
        if obj_type == WwiseObjectType.Folder or obj_type == WwiseObjectType.WorkUnit:
            if obj_path.startswith('\\Events'):
                for reference in references:
                    if reference.type == WwiseObjectType.SoundBank:
                        if use_notes and notes != f"Included by SoundBank [{reference.name}]":
                            return True
                        return use_dark_color and not has_dark_color_tag(obj)
        # 对象被Event引用
        elif 'Hierarchy' in obj_path:
            for reference in references:
                if reference.type == WwiseObjectType.EventAction:
                    action_type = action_properties.get(reference.id, {}).get('ActionType')
                    if action_type == 1:
                        event = waapi_utils.get_parent_object(reference)
                        if use_notes and notes != f"Played by Event [{event.name}]":
                            return True
                    return use_dark_color and not has_dark_color_tag(obj)
    return False


# 对象是否因为引用设置了特殊颜色
def has_dark_color_tag(obj: WwiseObject):
    properties = waapi_utils.get_object_properties(obj, ['OverrideColor', 'Color'])
    if not properties.get('OverrideColor'):
        return False
    color = properties.get('Color')
    parent = waapi_utils.get_parent_object(obj)
    if not parent:
        return False
    parent_color = common_utils.get_object_color(parent)
    return parent_color - color == 13
# endregion ProjectStandards


# region DesignStructure
# 检查WorkUnit是否只包含子级WorkUnit
def is_work_unit_nested(work_unit: WwiseObject, properties: dict = None):
    if work_unit.type != WwiseObjectType.WorkUnit:
        return False
    # 物理文件夹会只有一个路径，故跳过
    path_splits = work_unit.path.split('\\')
    if len(path_splits) <= 2:
        return False
    work_unit_type = properties.get('workUnitType') if properties and 'workUnitType' in properties \
        else waapi_utils.get_object_property(work_unit, 'workUnitType')
    if work_unit_type == WwiseObjectType.Folder:
        return False
    children = waapi_utils.get_child_objects(work_unit)
    # 空的占位WorkUnit可以接受
    if len(children) == 0:
        return False
    for child in children:
        if child.type != WwiseObjectType.WorkUnit:
            return False
    return work_unit.name != 'Default Work Unit'


# 检查ActorMixer是否包含有效信息
def is_actor_mixer_redundant(actor_mixer: WwiseObject):
    if not wwise_compat.is_property_container(actor_mixer):
        return False
    parent = waapi_utils.get_parent_object(actor_mixer)
    if parent.type == WwiseObjectType.WorkUnit:
        return False
    names = _available_names(actor_mixer)
    effects_name = next((name for name in ('Effects', '@Effects', 'Effect') if name in names), None)
    rtpcs_name = next((name for name in ('RTPC', '@RTPC') if name in names), None)
    property_names = [name for name in (effects_name, rtpcs_name) if name]
    properties = waapi_utils.get_object_properties(actor_mixer, property_names)
    effects = properties.get(effects_name) if effects_name else None
    rtpcs = properties.get(rtpcs_name) if rtpcs_name else None
    if effects or rtpcs:
        return False
    return not mixing_utils.has_fader_edits(actor_mixer)


# 检查是否存在不包含或仅包含一个子节点的Container
def container_has_single_child(container: WwiseObject):
    if not container.is_container:
        return False
    # 音乐容器可以只包含一首
    if container.type == 'MusicPlaylistContainer':
        return False
    children = waapi_utils.get_child_objects(container)
    return len(children) == 1


# 检查对象是否不包含子对象
def is_node_empty(obj: WwiseObject):
    obj_path = obj.path
    if not wwise_compat.is_containers_path(obj_path):
        return False
    obj_type = obj.type
    if obj.type == WwiseObjectType.Sound or obj.type == WwiseObjectType.AudioSource:
        return False
    if obj.name == 'Default Work Unit':
        return False
    children = waapi_utils.get_child_objects(obj)
    return len(children) == 0
# endregion DesignStructure


# region SoundLocalization
# 检查源文件是否与Sound命名一致
def file_path_different_from_sound(sound: WwiseObject):
    if sound.type != WwiseObjectType.Sound:
        return False
    sound_name = sound.name
    suffix = project_conventions.get_net_role_suffix_from_name(sound_name)
    audio_sources = [
        child for child in waapi_utils.get_child_objects(sound)
        if child.type == WwiseObjectType.AudioSource
    ]
    properties_by_id = waapi_utils.get_objects_properties(audio_sources, ['originalFilePath'])
    for audio_source in audio_sources:
        source_path = audio_source_utils.get_source_absolute_path(
            audio_source, properties_by_id.get(audio_source.id, {})
        )
        if source_path:
            source_name = os.path.basename(source_path)[:-4]
            if sound_name != source_name:
                if not suffix:
                    return True
                # 带有身份结尾的特殊情况
                elif sound_name[:-len(suffix)] != source_name:
                    return True
    return False


# 检测音效是否丢失或缺失中英文中的某个语言
def sound_missing_or_not_localized(sound: WwiseObject):
    if sound.type != WwiseObjectType.Sound:
        return False
    # 未接入语言不需要本地化；其余工程语言都需要存在对应语音
    unimplemented_languages = project_conventions.get_unimplemented_languages()
    implemented_languages = [
        language
        for language in localization_utils.get_all_language_names()
        if language not in unimplemented_languages
    ]
    if localization_utils.get_sound_language(sound) == 'SFX':
        path = audio_source_utils.get_source_absolute_path(sound)
        if not path:
            return not audio_source_utils.sound_play_from_plugin(sound)
        return not os.path.exists(path)
    else:
        children = waapi_utils.get_child_objects(sound)
        audio_sources = [child for child in children if child.type == WwiseObjectType.AudioSource]
        missing_languages = len(implemented_languages)
        source_properties = waapi_utils.get_objects_properties(
            audio_sources, ['audioSource:language'])
        for child in audio_sources:
            language = localization_utils.get_sound_language(
                child, source_properties.get(child.id, {})
            )
            if language in implemented_languages:
                missing_languages -= 1
        return missing_languages > 0


# 检查样本是否是静音替代资源
def is_audio_source_silent(source: WwiseObject, properties: dict = None):
    source_type = source.type
    if source_type != WwiseObjectType.AudioSource:
        # 检查Wwise Silence插件的情况
        if source_type == WwiseObjectType.SourcePlugin:
            class_id = properties.get('classId') if properties and 'classId' in properties \
                else waapi_utils.get_object_property(source, 'classId')
            return class_id == 6619138
        return False
    source_path = audio_source_utils.get_source_absolute_path(source, properties)
    silent = audio_utils.is_sound_completely_silent(source_path)
    if silent:
        return True


# 检查声音是否被事件所引用
def sound_not_in_any_events(sound: WwiseObject):
    if sound.type != WwiseObjectType.Sound:
        return False
    references = waapi_utils.get_object_references(sound)
    if len(references) == 0:
        parent = waapi_utils.get_parent_object(sound)
        if wwise_compat.is_property_container(parent) or parent.type == WwiseObjectType.WorkUnit:
            return True
        return sound_not_in_any_events(parent)
    return False


# 检查样本的裁剪末尾是否超出时长范围
def audio_trim_out_of_range(audio_source: WwiseObject, properties: dict = None):
    if audio_source.type != WwiseObjectType.AudioSource:
        return False
    if properties is None or not {'TrimEnd', 'playbackDuration'} <= properties.keys():
        missing_properties = [
            name for name in ('TrimEnd', 'playbackDuration')
            if properties is None or name not in properties
        ]
        properties = {
            **(properties or {}),
            **waapi_utils.get_object_properties(audio_source, missing_properties),
        }
    trim_end = properties.get('TrimEnd')
    if trim_end == -1:
        return False
    duration = properties.get('playbackDuration')
    if duration:
        return trim_end > duration['playbackDurationMax']
    return False
# endregion SoundLocalization


# region EventBank
# 检查事件是否正确命名
def event_has_wrong_name(event: WwiseObject):
    if event.type != WwiseObjectType.Event:
        return False
    event_name = event.name
    # 暂时跳过Stop的Event
    if event_name.startswith('Stop_'):
        return False
    targets = event_utils.get_event_targets(event)
    if len(targets) == 0:
        return False
    for target in targets:
        if 'Bus' in target.type.value:
            return False
        correct_name = event_utils.get_event_name(target)
        if correct_name == event_name:
            return False
    return True


# 检查是否存在1P/3P结尾
def event_has_net_role_naming(event: WwiseObject):
    if event.type != WwiseObjectType.Event:
        return False
    event_name = event.name
    suffix = project_conventions.get_net_role_suffix_from_name(event_name)
    return suffix is not None


# 检查事件是否不包含动作或目标
def is_event_empty(event: WwiseObject):
    if event.type != WwiseObjectType.Event:
        return False
    targets = event_utils.get_event_targets(event)
    return len(targets) == 0


# 检查事件是否被Bank所引用
def event_not_included_in_any_banks(event: WwiseObject):
    if event.type != WwiseObjectType.Event:
        return False
    parent = waapi_utils.get_parent_object(event)
    if not parent:
        return True
    references = waapi_utils.get_object_references(parent)
    for reference in references:
        if reference.type == WwiseObjectType.SoundBank:
            return False
    return event_not_included_in_any_banks(parent)


# 检查Bank大小是否在1-10MB之间
def is_bank_size_abnormal(bank: WwiseObject):
    if bank.type != WwiseObjectType.SoundBank:
        return False
    wav_size = memory_wem_size = stream_wem_size = 0
    used_files = []
    _, memory_wem_size, stream_wem_size, _ = soundbank_utils.get_bank_size(bank, wav_size, memory_wem_size, stream_wem_size, used_files)
    total_wem_size = memory_wem_size + stream_wem_size
    abnormal = total_wem_size < 1 or total_wem_size > 10
    if abnormal:
        bank_name = bank.name
        size_str = 'too small' if total_wem_size < 1 else 'too large'
        print(f'Bank [{bank_name}] has size of {total_wem_size}MB, {size_str}!')
    return abnormal
# endregion EventBank


# region Mistakes
# 检查是否分配了Bus
def is_bus_unassigned(obj: WwiseObject):
    names = _available_names(obj)
    if 'OutputBus' not in names:
        return False
    property_names = ['OutputBus']
    if 'OverrideOutput' in names:
        property_names.append('OverrideOutput')
    properties = waapi_utils.get_object_properties(obj, property_names)
    bus = mixing_utils.get_output_bus(obj, properties)
    if bus is None:
        return False
    is_master = bus.name == 'Master Audio Bus'
    override = properties.get('OverrideOutput', 0)
    if override:
        return is_master
    # 非override的对象需要检查是否上级已经检查过了
    parent = waapi_utils.get_parent_object(obj)
    if parent:
        parent_has_bus = (
            'OutputBus' in _available_names(parent)
            and mixing_utils.get_output_bus(parent)
        )
        if not parent_has_bus:
            return is_master
    return False


# 检查SwitchContainer是否未分配播放对象
def is_switch_container_unassigned(container: WwiseObject):
    if container.type != WwiseObjectType.SwitchContainer:
        return False
    mappings = waapi_utils.get_switch_mappings(container)
    if len(mappings) == 0:
        return True
    children = waapi_utils.get_child_objects(container)
    for child in children:
        found = False
        for mapping in mappings:
            if mapping['child'] == child.id:
                found = True
                break
        if not found:
            return True
    return False


# SwitchContainer默认播放1P声音
def switch_to_1p_by_default(container: WwiseObject):
    if container.type != WwiseObjectType.SwitchContainer:
        return False
    group = waapi_utils.get_referenced_object(container, 'SwitchGroupOrStateGroup')
    if group and group.name:
        default_switch = waapi_utils.get_referenced_object(container, 'DefaultSwitchOrState')
        return bool(default_switch and default_switch.name and '1P' in default_switch.name)
    return False


# 3D对象未设置衰减曲线
def object_missing_attenuation(obj: WwiseObject):
    if not wwise_compat.is_containers_path(obj.path) or wwise_compat.is_music_object(obj):
        return False
    names = _available_names(obj)
    property_names = []
    if 'OverridePositioning' in names:
        property_names.append('OverridePositioning')
    if '3DSpatialization' in names:
        property_names.append('3DSpatialization')
    properties = waapi_utils.get_object_properties(obj, property_names)
    override = properties.get('OverridePositioning', 0)
    if not override and not mixing_utils.is_mixing_root(obj):
        return False
    if '3DSpatialization' not in names:
        return False
    spatialization_mode = properties.get('3DSpatialization')
    if not spatialization_mode:
        return False
    if spatialization_mode == 0:
        return '_3P' in obj.name
    if 'Attenuation' not in names:
        return True
    attenuation = waapi_utils.get_referenced_object(obj, 'Attenuation')
    return not (attenuation and attenuation.name)


# 检查语音、环境声和音乐是否设为Streaming
def sound_not_streamed(obj: WwiseObject, properties: dict = None):
    obj_type = obj.type
    if obj_type == WwiseObjectType.MusicTrack or obj.type == WwiseObjectType.Sound:
        category = project_conventions.get_object_category(obj)
        if category == 'Ambience' or category == 'Voice' or category == 'Music':
            streaming = properties.get('IsStreamingEnabled') if properties and 'IsStreamingEnabled' in properties \
                else waapi_utils.get_object_property(obj, 'IsStreamingEnabled')
            return not streaming
    return False
# endregion Mistakes


# ---------- 规则判定（由窗口传入的 checkbox 选项驱动；tool 不读任何 Qt 控件） ----------

# 每组规则：group_objectName -> [checkbox objectName, 规则函数(可选 properties 参数时用 lambda)]
# 这些 objectName 与 ui/ProjectValidation.ui 里的控件名一致；窗口把它们的状态收集成 options 传进来。
_GROUP_STANDARDS = "grpProjectStandards"
_GROUP_STRUCTURE = "grpDesignStructure"
_GROUP_LOCALIZATION = "grpSoundLocalization"
_GROUP_EVENT_BANK = "grpEventBank"
_GROUP_MISTAKES = "grpMistakes"


def is_duplicated_parameter(parameter: WwiseObject, properties_by_id: dict, builtin_rtpcs: list) -> bool:
    """检查是否存在重复绑定的 RTPC（builtin_rtpcs 为本次校验的累计状态）。"""
    if parameter.type != WwiseObjectType.RTPC:
        return False
    properties = properties_by_id.get(parameter.id)
    built_in = (
        properties.get('BindToBuiltInParam')
        if properties is not None and 'BindToBuiltInParam' in properties
        else waapi_utils.get_object_property(parameter, 'BindToBuiltInParam')
    )
    if not built_in:
        return False
    if built_in in builtin_rtpcs:
        return True
    builtin_rtpcs.append(built_in)
    return False


def validate_object(obj: WwiseObject, options: dict, properties_by_id: dict,
                    inclusion_cache: dict, builtin_rtpcs: list) -> list:
    """按窗口传入的选项校验单个对象，返回 [(category_title, rule_text), ...]。

    options 形如：
      {"groups": {group_objectName: {"checked": bool, "title": str}},
       "rules": {checkbox_objectName: {"enabled": bool, "checked": bool, "text": str}}}
    """
    if not common_utils.is_object_included(
            obj, inclusion_cache=inclusion_cache, property_values_by_id=properties_by_id):
        return []
    if obj.type == WwiseObjectType.EventAction:
        return []

    groups = options.get("groups") or {}
    rules = options.get("rules") or {}
    problems = []

    def check(group_name: str, checkbox_name: str, rule_function):
        group = groups.get(group_name) or {}
        rule = rules.get(checkbox_name) or {}
        if not group.get("checked"):
            return
        if not rule.get("enabled") or not rule.get("checked"):
            return
        if rule_function(obj):
            problems.append((group.get("title") or "", rule.get("text") or ""))

    standards = _GROUP_STANDARDS
    if project_conventions.is_name_case_enabled():
        check(standards, "cbxWrongCase", is_wrong_name_case)
    if project_conventions.is_path_length_enabled():
        check(standards, "cbxWrongNameLength", violates_naming_length)
    if project_conventions.is_color_enabled():
        check(standards, "cbxColorTypeMismatch", color_mismatch_category)
    check(standards, "cbxNoRefNotesOrColorTag", wrong_reference_notes_or_color)

    structure = _GROUP_STRUCTURE
    check(structure, "cbxNestedWorkUnit",
          lambda item: is_work_unit_nested(item, properties_by_id.get(item.id)))
    check(structure, "cbxRedundantActorMixer", is_actor_mixer_redundant)
    check(structure, "cbxSingleChildContainer", container_has_single_child)
    check(structure, "cbxEmptyNode", is_node_empty)
    check(structure, "cbxDuplicatedParameter",
          lambda item: is_duplicated_parameter(item, properties_by_id, builtin_rtpcs))

    localization = _GROUP_LOCALIZATION
    check(localization, "cbxSourceNameDifferent", file_path_different_from_sound)
    check(localization, "cbxSourceNotImported", sound_missing_or_not_localized)
    check(localization, "cbxSilentPlaceholder",
          lambda item: is_audio_source_silent(item, properties_by_id.get(item.id)))
    check(localization, "cbxSoundNotInEvent", sound_not_in_any_events)
    check(localization, "cbxInvalidTrimRange",
          lambda item: audio_trim_out_of_range(item, properties_by_id.get(item.id)))

    event_bank = _GROUP_EVENT_BANK
    check(event_bank, "cbxWrongEventName", event_has_wrong_name)
    check(event_bank, "cbxEventDuplicatedByNetRole", event_has_net_role_naming)
    check(event_bank, "cbxEmptyEvent", is_event_empty)
    check(event_bank, "cbxEventNotInBank", event_not_included_in_any_banks)
    check(event_bank, "cbxAbnormalBankSize", is_bank_size_abnormal)

    mistakes = _GROUP_MISTAKES
    check(mistakes, "cbxUnassignedToBus", is_bus_unassigned)
    check(mistakes, "cbxUnassignedSwitchContainer", is_switch_container_unassigned)
    check(mistakes, "cbxSwitchTo1PByDefault", switch_to_1p_by_default)
    check(mistakes, "cbxMissingAttenuation", object_missing_attenuation)
    check(mistakes, "cbxSoundNotStreamed",
          lambda item: sound_not_streamed(item, properties_by_id.get(item.id)))

    return problems
