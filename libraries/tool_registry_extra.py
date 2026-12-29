"""GUI 独占工具补齐为 MCP / AI 可用的注册表工具（覆盖统计、音频、工程、命名、混音、导入导出）。

这些工具与 libraries/tool_registry.py 里的工具同源注册：handler 统一收 args dict，
返回 JSON 兼容字典；由 waapi_mcp/registry_mcp_tools.py 自动生成为 MCP 工具。
本文件只做「参数解析 → 调用无 Qt 后端」，不做任何 Qt / 界面操作。
"""
from __future__ import annotations

from typing import Any

from libraries.tool_registry import (
    Logger, WwiseObject, WwiseObjectType, _require_object_ids,
    register_tool, waapi_utils,
)


def _resolve_objects(ids: list[str]) -> tuple[list, list[str]]:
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


# =====================================================================================
# 媒体统计类（stats 分组）
# =====================================================================================

def _handler_media_size_stats(args: dict) -> dict:
    from tools.statistics import media_size_tool
    
    ids = _require_object_ids(args)
    return media_size_tool.media_size_stats(
        ids,
        mode=str(args.get("mode") or "wwise"),
        soundbanks_info_path=str(args.get("soundbanks_info_path") or ""),
        language=args.get("language") or None,
    )


register_tool(
    name="media_size_stats",
    description=(
        "统计对象列表子树下的媒体大小（媒体资源大小统计窗口的数据版）：每个根对象一行，"
        "给出流式/非流式源文件数、原始 wav 大小、平均压缩比、合计/内存/流式 wem 大小，并附合计行。"
        "mode='wwise' 用 Wwise 当前平台内部读取；mode='xml' 用给定的 SoundBanksInfo.xml。"
        "只读，不改工程。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "要统计的根对象 GUID（等价于 GUI 表格勾选的对象；会扫描其子树）"},
            "mode": {"type": "string", "enum": ["wwise", "xml"],
                     "description": "数据源：wwise=Wwise 当前平台内部读取（默认）；xml=解析 SoundBanksInfo.xml"},
            "soundbanks_info_path": {"type": "string",
                                     "description": "mode=xml 时必填：SoundBanksInfo.xml 的绝对路径"},
            "language": {"type": "string",
                         "description": "可选：只统计该语言（如 Chinese），不传统计全部语言"},
        },
        "required": ["object_ids"],
    },
    handler=_handler_media_size_stats,
    group="stats",
    output_schema={
        "type": "object",
        "properties": {
            "mode": {"type": "string"}, "platform": {"type": "string"},
            "language": {"type": ["string", "null"]},
            "columns": {"type": "array", "items": {"type": "string"}},
            "rows": {"type": "array", "items": {"type": "object"}},
            "total": {"type": "object"},
            "object_count": {"type": "integer"}, "node_count": {"type": "integer"},
        },
    },
    examples=[{
        "title": "统计对象子树的媒体大小",
        "description": "按 Wwise 平台读取，返回 rows 与合计 total",
        "arguments": {"object_ids": ["{GUID}"], "mode": "wwise"},
    }],
)


def _handler_media_duplicate_stats(args: dict) -> dict:
    from tools.statistics import media_duplicate_tool
    
    return media_duplicate_tool.media_duplicate_stats(
        str(args.get("soundbanks_info_path") or ""),
        project_root=str(args.get("project_root") or ""),
    )


register_tool(
    name="media_duplicate_stats",
    description=(
        "媒体查重（媒体查重窗口的数据版）：解析 SoundBanksInfo.xml，找出同一原始音频对应多个打包 wem 的重复组，"
        "返回每个重复组的同源 wem 数、引用 Event 数、额外包体大小与明细，以及整体汇总。只读文件统计，不改工程。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "soundbanks_info_path": {"type": "string", "description": "SoundBanksInfo.xml 的绝对路径"},
            "project_root": {"type": "string", "description": "可选，Wwise 工程目录提示（当前实现不解析重复原因）"},
        },
        "required": ["soundbanks_info_path"],
    },
    handler=_handler_media_duplicate_stats,
    group="stats",
    needs_waapi=False,
    output_schema={
        "type": "object",
        "properties": {
            "platform": {"type": "string"},
            "columns": {"type": "array", "items": {"type": "string"}},
            "rows": {"type": "array", "items": {"type": "object"}},
            "summary": {"type": "object"},
        },
    },
    examples=[{
        "title": "查媒体重复",
        "description": "传入 SoundBanksInfo.xml，得到重复组列表",
        "arguments": {"soundbanks_info_path": "D:/Wwise/GeneratedSoundBanks/Windows/SoundBanksInfo.xml"},
    }],
)


def _handler_event_media_stats(args: dict) -> dict:
    from tools.statistics import event_media_stats_tool
    
    return event_media_stats_tool.event_media_stats(
        str(args.get("soundbanks_info_path") or ""),
        name_filter=str(args.get("name_filter") or ""),
        min_media_count=args.get("min_media_count"),
        min_media_size_mb=args.get("min_media_size_mb"),
        include_files=bool(args.get("include_files")),
    )


register_tool(
    name="event_media_stats",
    description=(
        "EventMedia 映射统计（EventMedia 映射统计窗口的数据版）：按 SoundBanksInfo.xml 统计每个自动定义 Event Bank 的"
        "媒体数量与总大小。可选按名称过滤、按最小媒体数或最小大小筛选（任一命中保留）。只读文件统计。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "soundbanks_info_path": {"type": "string", "description": "SoundBanksInfo.xml 的绝对路径"},
            "name_filter": {"type": "string", "description": "可选，Event 名称过滤（子串）"},
            "min_media_count": {"type": "integer", "description": "可选：只保留媒体数大于该值的 Event"},
            "min_media_size_mb": {"type": "number", "description": "可选：只保留总大小大于该值（MB）的 Event"},
            "include_files": {
                "type": "boolean",
                "description": "可选，默认 false：为 true 时每个 Event 行额外带 files（每个 media 的 original_path / packed_path / wav_size_bytes / wem_size_bytes）与 wav_total_bytes / wem_total_bytes（对应 EventMedia 明细窗口）",
            },
        },
        "required": ["soundbanks_info_path"],
    },
    handler=_handler_event_media_stats,
    group="stats",
    needs_waapi=False,
    output_schema={
        "type": "object",
        "properties": {
            "columns": {"type": "array", "items": {"type": "string"}},
            "rows": {"type": "array", "items": {"type": "object"}},
            "event_count": {"type": "integer"}, "media_file_count": {"type": "integer"},
        },
    },
    examples=[{
        "title": "统计 Event 的媒体数量",
        "description": "从 SoundBanksInfo.xml 读出每个 Event 的媒体数和大小",
        "arguments": {"soundbanks_info_path": "D:/Wwise/GeneratedSoundBanks/Windows/SoundBanksInfo.xml"},
    }],
)


def _handler_wem_format_stats(args: dict) -> dict:
    from tools.statistics import wem_format_stats_tool
    
    return wem_format_stats_tool.wem_format_stats(str(args.get("folder") or ""))


register_tool(
    name="wem_format_stats",
    description=(
        "WEM 格式统计（WEM 格式统计窗口的数据版）：递归扫描文件夹下所有 .wem，返回每个文件的"
        "大小、编码、声道、采样率、码率、时长、修改时间，以及总数/总大小/编码分布。只读文件统计。"
    ),
    parameters={
        "type": "object",
        "properties": {"folder": {"type": "string", "description": "要扫描的文件夹绝对路径"}},
        "required": ["folder"],
    },
    handler=_handler_wem_format_stats,
    group="stats",
    needs_waapi=False,
    output_schema={
        "type": "object",
        "properties": {
            "count": {"type": "integer"}, "total_size_bytes": {"type": "integer"},
            "codec_counts": {"type": "object"},
            "rows": {"type": "array", "items": {"type": "object"}},
        },
    },
    examples=[{
        "title": "扫描 wem 目录",
        "description": "统计文件夹下 wem 的格式与大小",
        "arguments": {"folder": "D:/Wwise/GeneratedSoundBanks/Windows"},
    }],
)


def _handler_random_container_stats(args: dict) -> dict:
    from tools.statistics import optimize_random_count_tool
    
    ids = _require_object_ids(args)
    return optimize_random_count_tool.random_container_stats(ids, platforms=args.get("platforms") or None)


register_tool(
    name="random_container_stats",
    description=(
        "优化随机数量（优化随机数量窗口的数据版）：分析对象列表下 Random 模式的 Random Container，"
        "统计每个容器的子对象总数与各平台启用的子对象数量，并对照各平台允许数量标出 over_limit。"
        "只读分析，不修改工程。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "要分析的根对象 GUID（会扫描其子树里的 Random Container）"},
            "platforms": {"type": "array", "items": {"type": "string"},
                          "description": "可选：只统计这些平台；不传用工程的全部平台"},
        },
        "required": ["object_ids"],
    },
    handler=_handler_random_container_stats,
    group="stats",
    output_schema={
        "type": "object",
        "properties": {
            "platforms": {"type": "array", "items": {"type": "string"}},
            "rows": {"type": "array", "items": {"type": "object"}},
            "container_count": {"type": "integer"},
        },
    },
    examples=[{
        "title": "检查 Random Container 子对象数量",
        "description": "返回每个随机容器在各平台的启用子对象数量与是否超限",
        "arguments": {"object_ids": ["{GUID}"]},
    }],
)
