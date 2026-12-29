"""媒体查重工具的无 Qt 数据层：SoundBanksInfo 重复统计、重复原因分类、媒体变体索引、额外体积计算。

由 tools/statistics/media_duplicate_window.py 与 libraries/utils/wwise/media_stats.py 拆分而来；
GUI 窗口与 MCP 工具共用。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import soundfile

from libraries.utils.log_utils import Logger
from libraries.utils.wwise import soundbank_info_utils, wem_utils, work_unit_parse_utils, wwise_compat
from objects.wwise_object import WwiseObjectType


# ---------- 媒体查重（SoundBanksInfo.xml 重复统计，MCP 工具 media_duplicate_stats 的数据源） ----------

MEDIA_DUPLICATE_COLUMNS = [
    "original_path", "wem_count", "event_count", "cause_label", "extra_size_bytes",
    "extra_size_text",
]


def media_duplicate_stats(soundbanks_info_path: str, project_root: str = "") -> dict:
    """从 SoundBanksInfo.xml 找出同一原始音频对应多个打包 wem 的重复组。

    只做读 XML / 读 wem 头信息的统计，不改工程。重复原因（conversion/edit/...）需要解析工程 WorkUnit，
    这里不做，cause_label 固定为空字符串（与 GUI 的「未分析」同义）。
    """
    path = str(soundbanks_info_path or "")
    if not path or not Path(path).is_file():
        return {"error": f"soundbanks_info_path 不存在：{path!r}"}
    try:
        result = soundbank_info_utils.find_duplicate_media(path)
        soundbank_info_utils.fill_duplicate_sizes(result, path)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"解析 SoundBanksInfo.xml 失败：{exc}"}

    rows = []
    for group in result.duplicate_groups:
        wem_count = len(group.files)
        event_count = len(group.event_names)
        sizes = [f.size_bytes for f in group.files if f.size_bytes is not None]
        extra_size = int(max(0, sum(sizes) - min(sizes))) if sizes else 0
        rows.append({
            "original_path": group.original_path,
            "wem_count": wem_count,
            "event_count": event_count,
            "cause_label": "",
            "extra_size_bytes": extra_size,
            "extra_size_text": wem_utils.format_file_size(extra_size),
            "files": [
                {
                    "packed_path": f.packed_path,
                    "size_bytes": f.size_bytes,
                    "duration_seconds": f.duration_seconds,
                    "codec": f.codec,
                    "sample_rate": f.sample_rate,
                    "soundbank_names": list(f.soundbank_names),
                }
                for f in group.files
            ],
            "event_names": list(group.event_names),
        })
    return {
        "soundbanks_info_path": path,
        "platform": result.platform or "",
        "columns": MEDIA_DUPLICATE_COLUMNS,
        "rows": rows,
        "columns_display": ["原始音频路径", "同源 wem 数", "引用 Event 数", "重复原因（双击查看详情）", "额外包体大小", "当前状态"],
        "summary": {
            "soundbank_count": result.soundbank_count,
            "media_file_count": result.media_file_count,
            "unique_original_count": result.unique_original_count,
            "duplicate_original_count": result.duplicate_original_count,
            "duplicate_wem_count": result.duplicate_wem_count,
            "duplicate_total_size_bytes": result.duplicate_total_size_bytes,
            "duplicate_extra_size_bytes": result.duplicate_extra_size_bytes,
            "missing_duplicate_size_count": result.missing_duplicate_size_count,
        },
        "project_root_hint": project_root or "",
    }

CAUSE_CONVERSION = "conversion"
CAUSE_EDIT = "edit"
CAUSE_DURATION = "duration"
CAUSE_FADE = "fade"
CAUSE_LOOP_FLAG = "loop_flag"
CAUSE_LOOP_REGION = "loop_region"
CAUSE_LOOP_OVERRIDE = "loop_override"
CAUSE_RENDER = "render"
CAUSE_UNKNOWN = "unknown"
CAUSE_UNMATCHED = "unmatched"
CAUSE_PARTIAL_UNMATCHED = "partial_unmatched"
CAUSE_NOT_ANALYZED = "not_analyzed"
CAUSE_MISSING_FILTER = "missing"
CAUSE_MISSING_KINDS = (CAUSE_UNMATCHED, CAUSE_PARTIAL_UNMATCHED)
DURATION_CAUSE_TOLERANCE = 0.01

CAUSE_LABELS = {
    CAUSE_CONVERSION: "压缩设置",
    CAUSE_EDIT: "样本剪辑",
    CAUSE_DURATION: "时长不等",
    CAUSE_FADE: "淡入淡出",
    CAUSE_LOOP_FLAG: "Sound循环",
    CAUSE_LOOP_REGION: "Loop区间",
    CAUSE_LOOP_OVERRIDE: "覆盖WAV循环",
    CAUSE_RENDER: "效果器渲染",
    CAUSE_UNKNOWN: "未知原因",
    CAUSE_UNMATCHED: "WorkUnit或wem不匹配",
    CAUSE_PARTIAL_UNMATCHED: "WorkUnit或wem不匹配",
}

CAUSE_FILTER_OPTIONS = [
    ("全部原因", ""),
    (CAUSE_LABELS[CAUSE_CONVERSION], CAUSE_CONVERSION),
    (CAUSE_LABELS[CAUSE_EDIT], CAUSE_EDIT),
    (CAUSE_LABELS[CAUSE_DURATION], CAUSE_DURATION),
    (CAUSE_LABELS[CAUSE_FADE], CAUSE_FADE),
    (CAUSE_LABELS[CAUSE_LOOP_FLAG], CAUSE_LOOP_FLAG),
    (CAUSE_LABELS[CAUSE_LOOP_REGION], CAUSE_LOOP_REGION),
    (CAUSE_LABELS[CAUSE_LOOP_OVERRIDE], CAUSE_LOOP_OVERRIDE),
    (CAUSE_LABELS[CAUSE_RENDER], CAUSE_RENDER),
    (CAUSE_LABELS[CAUSE_UNKNOWN], CAUSE_UNKNOWN),
    (CAUSE_LABELS[CAUSE_UNMATCHED], CAUSE_MISSING_FILTER),
]

CAUSE_DETAIL_FIELDS = {
    CAUSE_CONVERSION: ("conversion", "format", "sample_rate"),
    CAUSE_EDIT: ("trim_begin", "trim_end"),
    CAUSE_FADE: ("fade_in", "fade_out"),
    CAUSE_LOOP_FLAG: ("is_looping",),
    CAUSE_LOOP_REGION: ("loop_begin", "loop_end"),
    CAUSE_LOOP_OVERRIDE: ("override_wav_loop",),
    CAUSE_RENDER: ("render_effect",),
}


# 多原因取并集；未知/未匹配原因不带任何设置字段
def _cause_detail_fields(cause) -> set[str]:
    if cause is None:
        return set()
    fields: set[str] = set()
    for part in cause.kind.split("+"):
        fields.update(CAUSE_DETAIL_FIELDS.get(part, ()))
    return fields


def _is_default_loop_value(value) -> bool:
    try:
        return abs(float(value) - work_unit_parse_utils.DEFAULT_EDIT_VALUE) <= 1e-6
    except (TypeError, ValueError):
        return True


@dataclass(frozen=True)
class MediaVariant:
    media_id: str
    owner_id: str
    owner_path: str
    conversion: str
    edit: work_unit_parse_utils.SourceEditSettings
    source_id: str = ""
    source_name: str = ""
    source_path: str = ""
    audio_file: str = ""
    render_signature: str = ""
    conversion_key: str = ""
    looping: bool = False


AUTO_FIX_UNDO_GROUP = "媒体查重自动处理"
AUTO_FIX_ACTION_LABELS = {
    "loop": "Sound循环",
    "fade": "淡入淡出",
    "render": "效果器渲染",
}
LOOPABLE_CONTAINER_TYPES = {
    WwiseObjectType.RandomContainer,
    WwiseObjectType.SwitchContainer,
    WwiseObjectType.BlendContainer,
}


@dataclass
class AutoFixTask:
    action: str
    target_id: str
    target_name: str
    group_paths: list[str]
    success: bool = True
    changed: bool = False


@dataclass
class DuplicateCause:
    kind: str = CAUSE_UNMATCHED
    conversions: list[str] = field(default_factory=list)
    edits: list[str] = field(default_factory=list)
    durations: list[float] = field(default_factory=list)
    fades: list[str] = field(default_factory=list)
    loops: list[bool] = field(default_factory=list)
    loop_regions: list[str] = field(default_factory=list)
    loop_overrides: list[bool] = field(default_factory=list)
    renders: list[str] = field(default_factory=list)
    variant_count: int = 0
    expected_media_count: int = 0
    matched_media_count: int = 0
    original_duration_seconds: Optional[float] = None
    edit_total_seconds: Optional[float] = None
    edit_waste_seconds: Optional[float] = None
    file_intervals: dict[str, tuple[float, float]] = field(default_factory=dict)
    file_bytes_per_second: dict[str, float] = field(default_factory=dict)
    conversion_by_media: dict[str, str] = field(default_factory=dict)
    edit_by_media: dict[str, tuple] = field(default_factory=dict)
    looping_by_media: dict[str, bool] = field(default_factory=dict)
    render_by_media: dict[str, str] = field(default_factory=dict)
    sources_by_media: dict[str, list[dict]] = field(default_factory=dict)

    @property
    def label(self) -> str:
        if self.kind == CAUSE_UNMATCHED:
            return CAUSE_LABELS[CAUSE_UNMATCHED]
        if self.kind == CAUSE_PARTIAL_UNMATCHED:
            if self.expected_media_count:
                return (
                    f"{CAUSE_LABELS[CAUSE_PARTIAL_UNMATCHED]}"
                    f"（{self.matched_media_count}/{self.expected_media_count}）"
                )
            return CAUSE_LABELS[CAUSE_PARTIAL_UNMATCHED]
        parts = self.kind.split("+")
        labels = [CAUSE_LABELS.get(part, part) for part in parts]
        if CAUSE_EDIT in parts and self.edit_total_seconds is not None:
            if (self.edit_waste_seconds or 0) <= 1e-9:
                labels[parts.index(CAUSE_EDIT)] = f"{CAUSE_LABELS[CAUSE_EDIT]}（无重叠）"
            else:
                labels[parts.index(CAUSE_EDIT)] = (
                    f"{CAUSE_LABELS[CAUSE_EDIT]}（重叠 {self.edit_waste_seconds:.3f}s）"
                )
        if self.expected_media_count and self.matched_media_count < self.expected_media_count:
            note = (
                f"{CAUSE_LABELS[CAUSE_PARTIAL_UNMATCHED]}"
                f"（{self.matched_media_count}/{self.expected_media_count}，"
                "SoundBanksInfo 可能过时）"
            )
            labels.append(note)
        return "；".join(labels)

    @property
    def conversion_text(self) -> str:
        return " | ".join(self.conversions) if self.conversions else "-"

    @property
    def edit_text(self) -> str:
        return " | ".join(self.edits) if self.edits else "-"

    @property
    def fade_text(self) -> str:
        return " | ".join(self.fades) if self.fades else "-"

    @property
    def render_text(self) -> str:
        return " | ".join(self.renders) if self.renders else "-"


# 比较同一原始音频的多个媒体变体，判定重复来自 conversion、剪辑还是渲染效果
def classify_media_variants(
    variants: list[MediaVariant],
    durations: list[float] | None = None,
) -> DuplicateCause:
    if not variants:
        return DuplicateCause(kind=CAUSE_UNMATCHED)

    conversions = sorted({variant.conversion for variant in variants if variant.conversion})
    conversion_keys = sorted({variant.conversion_key or variant.conversion for variant in variants})
    trim_edits = sorted({variant.edit.trim_signature for variant in variants})
    loop_ranges = sorted({
        f"loop {variant.edit.loop_begin:.3f}~{variant.edit.loop_end:.3f}s"
        for variant in variants
    })
    # 剪辑已经不同时，重复原因已明确，不再继续比较 Fade
    if len(trim_edits) > 1:
        edits = trim_edits
        fade_edits: list[str] = []
    else:
        edits = sorted({variant.edit.describe() for variant in variants})
        fade_edits = sorted({variant.edit.fade_signature for variant in variants})
    loop_values = sorted({variant.looping for variant in variants})
    loop_overrides = sorted({variant.edit.override_wav_loop for variant in variants})
    # Trim 编辑会让 Wwise 自动打开 OverrideWavLoop；剪辑已不同时不再把
    # OverrideWavLoop 的连带变化单独算成循环原因。
    loop_flag_cause = len(loop_values) > 1
    loop_region_cause = len(loop_ranges) > 1
    loop_override_cause = len(loop_overrides) > 1 and len(trim_edits) <= 1
    duration_values = sorted({
        round(float(value), 3) for value in (durations or [])
        if value is not None and float(value) > 0
    })
    duration_cause = (
        len(duration_values) >= 2
        and duration_values[-1] - duration_values[0] > DURATION_CAUSE_TOLERANCE
        and len(trim_edits) <= 1
    )
    renders = sorted({variant.render_signature for variant in variants if variant.render_signature})

    conversion_by_media: dict[str, str] = {}
    edit_by_media: dict[str, tuple] = {}
    looping_by_media: dict[str, bool] = {}
    render_by_media: dict[str, str] = {}
    sources_by_media: dict[str, list[dict]] = {}
    for variant in variants:
        media_key = variant.media_id.casefold()
        if variant.conversion:
            conversion_by_media.setdefault(media_key, variant.conversion)
        edit = variant.edit
        edit_by_media.setdefault(media_key, (
            edit.trim_begin,
            edit.trim_end,
            edit.fade_in,
            edit.fade_out,
            edit.loop_begin,
            edit.loop_end,
            edit.override_wav_loop,
        ))
        looping_by_media.setdefault(media_key, variant.looping)
        if variant.render_signature:
            render_by_media.setdefault(media_key, variant.render_signature)
        source_entry = {
            "audio_source_id": variant.source_id,
            "audio_source_name": variant.source_name,
            "audio_source_path": variant.source_path,
            "audio_file": variant.audio_file,
            "owner_object_id": variant.owner_id,
            "owner_object_path": variant.owner_path,
            "conversion": variant.conversion,
            "is_looping": variant.looping,
            "render_effect": variant.render_signature,
            "trim_begin": edit.trim_begin,
            "trim_end": edit.trim_end,
            "fade_in": edit.fade_in,
            "fade_out": edit.fade_out,
            "loop_begin": edit.loop_begin,
            "loop_end": edit.loop_end,
            "override_wav_loop": edit.override_wav_loop,
        }
        entries = sources_by_media.setdefault(media_key, [])
        if source_entry not in entries:
            entries.append(source_entry)

    causes: list[str] = []
    if len(conversion_keys) > 1:
        causes.append(CAUSE_CONVERSION)
    if len(trim_edits) > 1:
        causes.append(CAUSE_EDIT)
    if duration_cause:
        causes.append(CAUSE_DURATION)
    if loop_flag_cause:
        causes.append(CAUSE_LOOP_FLAG)
    if loop_region_cause:
        causes.append(CAUSE_LOOP_REGION)
    if loop_override_cause:
        causes.append(CAUSE_LOOP_OVERRIDE)
    if len(fade_edits) > 1:
        causes.append(CAUSE_FADE)
    if len(renders) > 1:
        causes.append(CAUSE_RENDER)

    return DuplicateCause(
        kind="+".join(causes) if causes else CAUSE_UNKNOWN,
        conversions=conversions,
        edits=edits,
        durations=duration_values if duration_cause else [],
        fades=fade_edits if len(fade_edits) > 1 else [],
        loops=loop_values if loop_flag_cause else [],
        loop_regions=loop_ranges if loop_region_cause else [],
        loop_overrides=loop_overrides if loop_override_cause else [],
        renders=renders,
        variant_count=len(variants),
        conversion_by_media=conversion_by_media,
        edit_by_media=edit_by_media,
        looping_by_media=looping_by_media,
        render_by_media=render_by_media,
        sources_by_media=sources_by_media,
    )


def _merge_interval_length(intervals: list[tuple[float, float]]) -> float:
    if not intervals:
        return 0.0
    intervals = sorted(intervals)
    merged_start, merged_end = intervals[0]
    union_length = 0.0
    for start, end in intervals[1:]:
        if start <= merged_end:
            merged_end = max(merged_end, end)
        else:
            union_length += merged_end - merged_start
            merged_start, merged_end = start, end
    union_length += merged_end - merged_start
    return max(0.0, union_length)


def _variant_interval(variant: MediaVariant, duration: float) -> tuple[float, float] | None:
    if duration <= 0:
        return None
    trim_begin = variant.edit.trim_begin if variant.edit.trim_begin >= 0 else 0.0
    trim_end = variant.edit.trim_end if variant.edit.trim_end >= 0 else 0.0
    start = max(0.0, min(float(trim_begin), duration))
    end = max(start, min(duration, duration - float(trim_end)))
    return (start, end) if end > start else None


def _resolve_original_duration(project_root: Path, original_path: str) -> Optional[float]:
    relative_path = Path(original_path)
    candidates = [
        project_root / "Originals" / "SFX" / relative_path,
        project_root / "Originals" / relative_path,
    ]
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            with soundfile.SoundFile(str(candidate)) as sound_file:
                return sound_file.frames / sound_file.samplerate if sound_file.samplerate else None
        except (OSError, RuntimeError):
            return None
    return None


def _overlap_extra_size(group, cause: DuplicateCause) -> Optional[float]:
    file_data: list[tuple[float, float, float]] = []
    for file_info in group.files:
        key = file_info.wem_id.casefold()
        interval = cause.file_intervals.get(key)
        bytes_per_second = cause.file_bytes_per_second.get(key)
        if interval is None or not bytes_per_second or bytes_per_second <= 0:
            return None
        start, end = interval
        if end <= start:
            return None
        file_data.append((start, end, bytes_per_second))
    if len(file_data) < 2:
        return None

    points = sorted({point for start, end, _bps in file_data for point in (start, end)})
    extra_size = 0.0
    for start, end in zip(points, points[1:]):
        if end <= start:
            continue
        covering = [
            bytes_per_second
            for file_start, file_end, bytes_per_second in file_data
            if file_start <= start + 1e-9 and file_end >= end - 1e-9
        ]
        if len(covering) <= 1:
            continue
        # 同一时间段保留码率最低的一份，其余份数都算额外包体
        covering.sort()
        extra_size += (end - start) * sum(covering[1:])
    return max(0.0, extra_size)


def _group_extra_size(group, cause: DuplicateCause) -> float:
    sizes = [
        file_info.size_bytes
        for file_info in group.files
        if file_info.size_bytes is not None
    ]
    if not sizes:
        return 0.0
    group_total = sum(sizes)
    group_extra = max(0, group_total - min(sizes))
    if cause is not None:
        parts = cause.kind.split("+")
        # 剪辑/Fade：按时间轴重叠部分计算真正冗余的那几份，而不是整份 wem 扣最小
        if CAUSE_EDIT in parts or CAUSE_FADE in parts:
            overlap_extra = _overlap_extra_size(group, cause)
            if overlap_extra is not None:
                return overlap_extra
    return group_extra


# 多种原因时分别归入各自分类，便于查看每种原因各占多少重复体积
def _cause_categories(cause: DuplicateCause) -> list[str]:
    if cause is None:
        return ["未分析"]
    parts = cause.kind.split("+")
    if CAUSE_UNMATCHED in parts or CAUSE_PARTIAL_UNMATCHED in parts:
        return [CAUSE_LABELS[CAUSE_UNMATCHED]]
    if CAUSE_UNKNOWN in parts:
        return [CAUSE_LABELS[CAUSE_UNKNOWN]]
    categories = []
    for part in parts:
        label = CAUSE_LABELS.get(part)
        if label and label not in categories:
            categories.append(label)
    return categories or ["未分析"]


def build_media_variant_index(
    project_root: Path,
    platform: str,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> dict[str, list[MediaVariant]]:
    index = work_unit_parse_utils.build_work_unit_index(
        project_root, file_progress_callback=progress_callback
    )
    variants_by_media: dict[str, list[MediaVariant]] = {}
    for record in index.audio_sources:
        media_id = work_unit_parse_utils.media_id_for_platform(record.media_ids_by_platform, platform)
        if not media_id:
            continue
        conversion, conversion_id = index.effective_conversion_pair(record.owner_id)
        owner_path = index.path_of(record.owner_id)
        if record.hierarchy_root:
            owner_path = f"{record.hierarchy_root}/{owner_path}"
        source_path = (
            f"{owner_path}/{record.audio_source_name}"
            if record.audio_source_name else owner_path
        )
        variant = MediaVariant(
            media_id=media_id,
            owner_id=record.owner_id,
            owner_path=owner_path,
            conversion=conversion,
            edit=record.edit,
            source_id=record.audio_source_id,
            source_name=record.audio_source_name,
            source_path=source_path,
            audio_file=record.audio_file,
            render_signature=index.effective_render_signature(record.owner_id),
            conversion_key=conversion_id or conversion,
            looping=index.effective_looping(record.owner_id),
        )
        variants_by_media.setdefault(media_id, []).append(variant)
    return variants_by_media


# ---------- 重复原因分析（窗口 worker 的 analyse 部分；无 Qt，可被 MCP/脚本复用） ----------

def analyse_causes(result, project_root: Path, on_status=None, on_stage=None,
                   on_progress=None) -> dict:
    """解析工程 XML，判定每个重复组是 conversion 差异还是剪辑差异造成。"""
    if on_status:
        on_status(f"正在分析重复原因：{project_root}")
    if on_stage:
        on_stage("正在扫描 WorkUnit 文件…")
    variants_by_media = build_media_variant_index(project_root, result.platform, on_progress)
    if on_stage:
        on_stage("正在统计重复原因…")
    causes: dict = {}
    duration_cache: dict = {}
    for group in result.duplicate_groups:
        variants = []
        intervals: list = []
        file_intervals: dict = {}
        file_bytes_per_second: dict = {}
        duration = duration_cache.get(group.original_path)
        if group.original_path not in duration_cache:
            duration = _resolve_original_duration(project_root, group.original_path)
            duration_cache[group.original_path] = duration
        for file_info in group.files:
            media_variants = variants_by_media.get(file_info.wem_id, [])
            variants.extend(media_variants)
            if media_variants and duration:
                interval = _variant_interval(media_variants[0], duration)
                if interval is not None:
                    intervals.append(interval)
                    key = file_info.wem_id.casefold()
                    file_intervals[key] = interval
                    interval_seconds = interval[1] - interval[0]
                    base_seconds = (file_info.duration_seconds
                                    if file_info.duration_seconds and file_info.duration_seconds > 0
                                    else interval_seconds)
                    if file_info.size_bytes is not None and base_seconds > 0:
                        file_bytes_per_second[key] = file_info.size_bytes / base_seconds
        durations = sorted(
            file_info.duration_seconds
            for file_info in group.files
            if file_info.duration_seconds is not None and file_info.duration_seconds > 0
        )
        cause = classify_media_variants(variants, durations)
        cause.file_intervals = file_intervals
        cause.file_bytes_per_second = file_bytes_per_second
        if duration and len(intervals) >= 2:
            total_seconds = sum(end - start for start, end in intervals)
            union_seconds = _merge_interval_length(intervals)
            cause.original_duration_seconds = duration
            if CAUSE_EDIT in cause.kind.split("+"):
                cause.edit_total_seconds = total_seconds
                cause.edit_waste_seconds = max(0.0, total_seconds - union_seconds)
        cause.expected_media_count = len(group.files)
        cause.matched_media_count = sum(
            1 for file_info in group.files if variants_by_media.get(file_info.wem_id)
        )
        if cause.kind == CAUSE_UNKNOWN and cause.matched_media_count < cause.expected_media_count:
            cause.kind = CAUSE_PARTIAL_UNMATCHED
        causes[group.original_path.casefold()] = cause
    return causes


def apply_edit_aware_extra_sizes(result, causes: dict) -> None:
    result.duplicate_extra_size_bytes = int(round(sum(
        _group_extra_size(group, causes.get(group.original_path.casefold()))
        for group in result.duplicate_groups
    )))


def resolve_project_root(result, xml_path: str, project_root_hint: str = ""):
    """从 Wwise 当前工程 / SoundBanksInfo 路径 / 用户提示里找 Wwise 工程根目录。"""
    from libraries.utils.wwise import project_utils

    candidates: list = []
    # 工具本身连着 Wwise，优先使用当前打开的工程目录
    try:
        project_directory = project_utils.get_project_directory()
        if project_directory:
            candidates.append(Path(project_directory))
    except Exception:
        Logger().debug("未能从 Wwise 读取当前工程目录，继续尝试其它来源")
    if result.project_root:
        candidates.append(Path(result.project_root))
    path = Path(xml_path).resolve()
    if len(path.parents) >= 3:
        candidates.append(path.parents[2])
    if project_root_hint:
        candidates.append(Path(project_root_hint))
    for candidate in candidates:
        if any((candidate / folder).is_dir() for folder in wwise_compat.HIERARCHY_FOLDER_NAMES):
            return candidate
    return None
