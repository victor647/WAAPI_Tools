# 媒体查重明细的无 Qt 数据层：明细行构建、事件/引用查找、按引用修复任务等（从 MediaDuplicateDetailDialog 拆出）
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import soundfile

from libraries.utils.log_utils import Logger
from libraries.utils.wwise import audio_source_utils, event_utils, waapi_utils, wem_utils
from objects.wwise_object import WwiseObject, WwiseObjectType

POST_EVENT_SOURCE_PLACEHOLDER = "PostEventAction间接引用"


@dataclass
class ReferenceFixTask:
    source_id: str
    source_name: str
    target_rows: list[int]
    settings: dict
    copy_conversion: bool
    copy_edit: bool
    copy_fade: bool
    copy_loop_flag: bool
    copy_loop_region: bool
    copy_loop_override: bool
    copy_render: bool
    success: bool = True
    changed: bool = False


class MediaDuplicateDetailDataMixin:
    def resolve_wem_path(self, packed_path: str) -> Path:
        relative_path = Path(packed_path)
        candidates = [directory / relative_path for directory in self._search_dirs]
        for candidate in candidates:
            if candidate.is_file():
                return candidate
        return candidates[0] if candidates else relative_path

    @staticmethod
    @staticmethod
    def original_audio_size_text(original_audio_path: str | Path | None) -> str:
        if not original_audio_path:
            return "未找到"
        try:
            return wem_utils.format_file_size(Path(original_audio_path).stat().st_size)
        except OSError:
            return "未找到"

    @staticmethod
    @staticmethod
    def original_audio_duration_text(original_audio_path: str | Path | None) -> str:
        if not original_audio_path:
            return "-"
        try:
            with soundfile.SoundFile(str(original_audio_path)) as sound_file:
                duration = sound_file.frames / sound_file.samplerate if sound_file.samplerate else None
        except (OSError, RuntimeError):
            return "-"
        return wem_utils.format_duration(duration)
    def build_detail_rows(self, event_names: list[str]) -> list[tuple]:
        rows = []
        for event_name in event_names:
            related_wems = [
                file_info for file_info in self._group.files
                if event_name in file_info.soundbank_names
            ]
            if not related_wems:
                continue
            source_infos = self._event_source_info.get(event_name, [])
            missing_source_name = (
                POST_EVENT_SOURCE_PLACEHOLDER
                if self._event_post_event.get(event_name)
                else "-"
            )
            if not source_infos:
                rows.extend(
                    (file_info, event_name, missing_source_name, "", None, "", "-", None, [], False)
                    for file_info in related_wems
                )
                continue

            used_wem_ids: set[str] = set()
            seen_rows: set[tuple] = set()
            for source_info in source_infos:
                wem_id = str(source_info.get("wem_id") or "").casefold()
                # 同一个 wem 可能被多个 AudioSource 引用，匹配时允许复用
                file_info = next(
                    (
                        item for item in related_wems
                        if item.wem_id.casefold() == wem_id
                    ),
                    None,
                )
                # convertedWemFilePath 取不到时，优先按 Event 下的 wem 与 Source 顺序配对
                if file_info is None:
                    file_info = next(
                        (
                            item for item in related_wems
                            if item.wem_id.casefold() not in used_wem_ids
                        ),
                        related_wems[0],
                    )
                used_wem_ids.add(file_info.wem_id.casefold())
                conversion_name = source_info.get("conversion_name") or "-"
                override_wav_loop = source_info.get("override_wav_loop")
                if isinstance(override_wav_loop, str):
                    override_wav_loop = override_wav_loop.casefold() == "true"
                edit_pair = (
                    source_info.get("trim_begin"),
                    source_info.get("trim_end"),
                    source_info.get("fade_in"),
                    source_info.get("fade_out"),
                    source_info.get("loop_begin"),
                    source_info.get("loop_end"),
                    override_wav_loop,
                )
                # 按 wem + AudioSource + Conversion + 剪辑/淡入淡出/循环设置去重，
                # 避免把仅有 Trim/Fade/Loop 差异的行合并掉
                row_key = (
                    file_info.wem_id.casefold(),
                    source_info.get("source_name"),
                    conversion_name,
                    edit_pair,
                    source_info.get("is_looping", False),
                )
                if row_key in seen_rows:
                    continue
                seen_rows.add(row_key)
                rows.append((
                    file_info,
                    event_name,
                    source_info.get("source_name") or "-",
                    source_info.get("source_id") or "",
                    source_info.get("source_path"),
                    source_info.get("owner_path"),
                    conversion_name,
                    source_info.get("conversion_object"),
                    [edit_pair],
                    source_info.get("is_looping", False),
                ))

            for file_info in related_wems:
                if file_info.wem_id.casefold() not in used_wem_ids:
                    rows.append((
                        file_info,
                        event_name,
                        missing_source_name,
                        "",
                        None,
                        "",
                        "-",
                        None,
                        [],
                        False,
                    ))
        return rows
    @staticmethod
    def format_edit_value(value) -> str:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return "-"
        if numeric < 0:
            return "-"
        return f"{numeric:.3f} s"
    def resolved_edit(self, file_info, edit_pairs: list[tuple]):
        mapped = None
        if file_info is not None and self._cause is not None:
            mapped = self._cause.edit_by_media.get(file_info.wem_id.casefold())
        if not edit_pairs:
            return mapped
        values = edit_pairs[0]
        if mapped is None:
            return values
        # WAAPI 未返回的字段用分析阶段的 WorkUnit 结果补全
        return tuple(
            mapped[index] if value is None else value
            for index, value in enumerate(values)
        )
    def resolved_conversion_name(self, file_info, conversion_name: str | None) -> str:
        if conversion_name and conversion_name != "-":
            return conversion_name
        if file_info is not None and self._cause is not None:
            mapped = self._cause.conversion_by_media.get(file_info.wem_id.casefold())
            if mapped:
                return mapped
        return conversion_name or "-"
    def resolved_render_text(self, file_info) -> str:
        if file_info is not None and self._cause is not None:
            mapped = self._cause.render_by_media.get(file_info.wem_id.casefold())
            if mapped:
                return mapped
        return "-"

    @staticmethod
    @staticmethod
    def unique_objects(objects) -> list:
        result = []
        seen: set[str] = set()
        for obj in objects:
            if obj and obj.is_valid and obj.id and obj.id not in seen:
                seen.add(obj.id)
                result.append(obj)
        return result

    # 先按 Event 查找；找不到时再按 SoundBank 查找，兼容 user-defined SoundBank
    # 先按 Event 查找；找不到时再按 SoundBank 查找，兼容 user-defined SoundBank
    def resolve_name_objects(self, name: str) -> tuple[list, str]:
        if name in self._name_objects:
            return self._name_objects[name], self._name_kind.get(name, "missing")
        matches = waapi_utils.find_all_objects_by_name(name, exact_match=True)
        events = self.unique_objects(
            obj for obj in matches if obj.type == WwiseObjectType.Event
        )
        if events:
            objects, kind = events, "event"
        else:
            soundbanks = self.unique_objects(
                obj for obj in matches if obj.type == WwiseObjectType.SoundBank
            )
            if soundbanks:
                objects, kind = soundbanks, "soundbank"
            else:
                event = waapi_utils.find_object_by_name_and_type(
                    name, WwiseObjectType.Event
                )
                if event and event.is_valid:
                    objects, kind = [event], "event"
                else:
                    soundbank = waapi_utils.find_object_by_name_and_type(
                        name, WwiseObjectType.SoundBank
                    )
                    if soundbank and soundbank.is_valid:
                        objects, kind = [soundbank], "soundbank"
                    else:
                        objects, kind = [], "missing"
        self._name_objects[name] = objects
        self._name_kind[name] = kind
        return objects, kind
    def find_events(self, event_names: list[str]) -> list:
        objects = []
        seen_ids: set[str] = set()
        for event_name in event_names:
            matches, kind = self.resolve_name_objects(event_name)
            if kind != "event":
                continue
            for match in matches:
                if match.id not in seen_ids:
                    seen_ids.add(match.id)
                    objects.append(match)
        return objects
    def find_named_objects(self, names: list[str]) -> list:
        objects = []
        seen_ids: set[str] = set()
        for name in names:
            matches, _kind = self.resolve_name_objects(name)
            for match in matches:
                if match.id not in seen_ids:
                    seen_ids.add(match.id)
                    objects.append(match)
        return objects
    def collect_audio_sources(self, root) -> list:
        sources = []
        visited: set[str] = set()

        def visit(obj):
            if not obj or not obj.id or obj.id in visited:
                return
            visited.add(obj.id)
            if obj.type == WwiseObjectType.AudioSource:
                sources.append(obj)
                return
            for child in waapi_utils.get_child_objects(obj):
                visit(child)

        visit(root)
        return sources
    def find_event_sources(self, event_name: str) -> tuple[list, bool]:
        sources = []
        seen_ids: set[str] = set()
        has_post_event = False
        for event in self.find_events([event_name]):
            for target in event_utils.get_event_targets(event):
                if target.type == WwiseObjectType.Event:
                    has_post_event = True
                    continue
                for source in self.collect_audio_sources(target):
                    if source.id and source.id not in seen_ids:
                        seen_ids.add(source.id)
                        sources.append(source)
        return sources, has_post_event
    def load_event_source_info(self, event_names: list[str]) -> dict[str, list[dict]]:
        source_by_event: dict[str, list] = {}
        all_sources: dict[str, object] = {}
        for event_name in event_names:
            _objects, kind = self.resolve_name_objects(event_name)
            if kind != "event":
                self._event_post_event[event_name] = False
                source_by_event[event_name] = []
                Logger().debug(
                    f"[{event_name}] 在 Wwise 中按 {kind} 处理，跳过 AudioSource 查找"
                )
                continue
            sources, has_post_event = self.find_event_sources(event_name)
            self._event_post_event[event_name] = has_post_event
            Logger().debug(
                f"Event [{event_name}] 下找到 {len(sources)} 个 AudioSource，"
                f"PostEvent={has_post_event}"
            )
            source_by_event[event_name] = sources
            for source in sources:
                all_sources[source.id] = source
        if not all_sources:
            return {}

        parents_by_source_id = {}
        unique_parents = {}
        for source in all_sources.values():
            parent = waapi_utils.get_parent_object(source)
            if parent and parent.is_valid:
                parents_by_source_id[source.id] = parent
                unique_parents[parent.id] = parent
        parent_properties = (
            waapi_utils.get_objects_properties(
                list(unique_parents.values()), ["IsLoopingEnabled"]
            )
            if unique_parents else {}
        )
        properties_by_id = waapi_utils.get_objects_properties(
            list(all_sources.values()),
            [
                "originalFilePath",
                "convertedWemFilePath",
                "Conversion",
                "TrimBegin",
                "TrimEnd",
                "FadeInDuration",
                "FadeOutDuration",
                "LoopBegin",
                "LoopEnd",
                "OverrideWavLoop",
            ],
        )
        original_key = self._group.original_path.replace("\\", "/").casefold()
        source_info_by_event: dict[str, list[dict]] = {}
        for event_name, sources in source_by_event.items():
            source_infos = []
            for source in sources:
                properties = properties_by_id.get(source.id, {})
                original_path = str(properties.get("originalFilePath") or "")
                original_key_in_source = original_path.replace("\\", "/").casefold()
                if original_key_in_source and not original_key_in_source.endswith(original_key):
                    continue
                parent = parents_by_source_id.get(source.id)
                is_looping = bool(
                    (parent_properties.get(parent.id) or {}).get("IsLoopingEnabled", False)
                ) if parent else False
                source_info = {
                    "source_name": source.name,
                    "source_id": source.id,
                    "source_path": original_path,
                    "owner_path": parent.path if parent and parent.is_valid else "",
                    "wem_id": self.wem_id_from_path(properties.get("convertedWemFilePath")),
                    "conversion_object": (
                        properties.get("Conversion") or properties.get("conversion")
                    ),
                    "conversion_name": self.conversion_name(
                        properties.get("Conversion")
                        or properties.get("conversion")
                    ),
                    "trim_begin": properties.get("TrimBegin"),
                    "trim_end": properties.get("TrimEnd"),
                    "fade_in": properties.get("FadeInDuration"),
                    "fade_out": properties.get("FadeOutDuration"),
                    "loop_begin": properties.get("LoopBegin"),
                    "loop_end": properties.get("LoopEnd"),
                    "override_wav_loop": properties.get("OverrideWavLoop"),
                    "is_looping": is_looping,
                }
                if source_info not in source_infos:
                    source_infos.append(source_info)
            if sources and not source_infos:
                Logger().debug(f"Event [{event_name}] 的 AudioSource 未匹配当前原始音频路径")
            source_info_by_event[event_name] = source_infos
        return source_info_by_event

    @staticmethod
    @staticmethod
    def wem_id_from_path(wem_path: str | None) -> str:
        if not wem_path:
            return ""
        name = str(wem_path).replace("\\", "/").rsplit("/", 1)[-1]
        if name.casefold().endswith(".wem"):
            name = name[:-len(".wem")]
        return name

    @staticmethod
    @staticmethod
    def conversion_name(value) -> str:
        if isinstance(value, list):
            value = value[0] if value else None
        if isinstance(value, dict):
            return str(value.get("name") or value.get("path") or value.get("id") or "-")
        return str(value) if value else "-"

    # Event 列：复制/选中/WAAPI 播放；Audio Source 列：复制/选中/预览；Conversion 列：选中
    def build_reference_tasks(
        self,
        reference_row: int,
        settings: dict,
        copy_conversion: bool,
        copy_edit: bool,
        copy_fade: bool,
        copy_loop_flag: bool,
        copy_loop_region: bool,
        copy_loop_override: bool,
        copy_render: bool,
    ) -> list[ReferenceFixTask]:
        reference = self._row_sources.get(reference_row, {})
        reference_wem = str(reference.get("wem_id") or "")
        reference_source_id = str(reference.get("id") or "")
        tasks_by_source: dict[str, ReferenceFixTask] = {}
        for row, source in self._row_sources.items():
            if row == reference_row:
                continue
            source_id = str(source.get("id") or "")
            if not source_id or source.get("name") == POST_EVENT_SOURCE_PLACEHOLDER:
                continue
            if source_id == reference_source_id:
                continue
            if reference_wem and str(source.get("wem_id") or "") == reference_wem:
                continue
            task = tasks_by_source.get(source_id)
            if task is None:
                task = ReferenceFixTask(
                    source_id=source_id,
                    source_name=str(source.get("name") or source_id),
                    target_rows=[],
                    settings=settings,
                    copy_conversion=copy_conversion,
                    copy_edit=copy_edit,
                    copy_fade=copy_fade,
                    copy_loop_flag=copy_loop_flag,
                    copy_loop_region=copy_loop_region,
                    copy_loop_override=copy_loop_override,
                    copy_render=copy_render,
                )
                tasks_by_source[source_id] = task
            if row not in task.target_rows:
                task.target_rows.append(row)
        return list(tasks_by_source.values())
    def process_reference_task(self, _index: int, task: ReferenceFixTask) -> bool:
        try:
            source = waapi_utils.get_full_info_from_obj_id(task.source_id)
            if source is None or source.type != WwiseObjectType.AudioSource:
                task.success = False
                return True
            owner = waapi_utils.get_parent_object(source)
            settings = task.settings
            if task.copy_conversion:
                conversion = settings.get("conversion_object")
                if (conversion is not None and conversion.is_valid
                        and owner is not None and owner.is_valid
                        and owner.has_property("Conversion")):
                    ok = waapi_utils.set_object_reference(owner, "Conversion", conversion)
                    task.success = task.success and ok
                    task.changed = True
            if task.copy_edit or task.copy_fade:
                current = audio_source_utils.get_source_edit_info(source)
                trim_begin = settings.get("trim_begin") if task.copy_edit else None
                trim_end = settings.get("trim_end") if task.copy_edit else None
                fade_in = settings.get("fade_in") if task.copy_fade else None
                fade_out = settings.get("fade_out") if task.copy_fade else None
                if any(value is not None for value in (trim_begin, trim_end, fade_in, fade_out)):
                    ok = audio_source_utils.set_source_trim_range(
                        source,
                        trim_begin=trim_begin,
                        trim_end=trim_end,
                        fade_in=fade_in,
                        fade_out=fade_out,
                        current=current,
                    )
                    task.success = task.success and ok
                    task.changed = True
            if task.copy_loop_flag:
                is_looping = settings.get("is_looping")
                if (is_looping is not None and owner is not None and owner.is_valid
                        and owner.has_property("IsLoopingEnabled")):
                    ok = waapi_utils.set_object_property(
                        owner, "IsLoopingEnabled", bool(is_looping)
                    )
                    task.success = task.success and ok
                    task.changed = True
            skip_loop_region = (
                task.copy_loop_override
                and settings.get("override_wav_loop") is True
            )
            # 覆盖WAV循环为 True 时 LoopBegin/End 不参与渲染，保持目标原值
            if task.copy_loop_region and not skip_loop_region:
                for property_name, key in (
                    ("LoopBegin", "loop_begin"),
                    ("LoopEnd", "loop_end"),
                ):
                    value = settings.get(key)
                    if value is None:
                        continue
                    ok = waapi_utils.set_object_property(source, property_name, value)
                    task.success = task.success and ok
                    task.changed = True
            if task.copy_loop_override:
                override = settings.get("override_wav_loop")
                if override is not None:
                    ok = waapi_utils.set_object_property(
                        source, "OverrideWavLoop", override
                    )
                    task.success = task.success and ok
                    task.changed = True
            if task.copy_render:
                ok, changed = self.set_render_state(owner, bool(settings.get("render_on")))
                task.success = task.success and ok
                task.changed = task.changed or changed
        except Exception:
            task.success = False
            Logger().exception(f"参考处理失败：{task.source_name}")
        return True
    def set_render_state(self, owner, enabled: bool) -> tuple[bool, bool]:
        if owner is None or not owner.is_valid:
            return True, False
        ok = True
        changed = False
        current = owner
        visited: set[str] = set()
        while current is not None and current.is_valid and current.id not in visited:
            visited.add(current.id)
            effect_slots = waapi_utils.get_object_property(current, "@Effects") or []
            for slot_dict in effect_slots:
                slot = WwiseObject(slot_dict)
                if not slot.is_valid:
                    continue
                if bool(waapi_utils.get_object_property(slot, "Render")) != enabled:
                    ok = waapi_utils.set_object_property(slot, "Render", enabled) and ok
                    changed = True
            current = waapi_utils.get_parent_object(current)
        return ok, changed
