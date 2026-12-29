"""媒体资源大小统计工具

无 Qt 数据层：GUI 窗口与 MCP 工具共用；由 libraries/utils/wwise/media_stats.py 拆分而来。
"""
from __future__ import annotations

import os
from pathlib import Path

from libraries.utils.wwise import soundbank_info_utils, wem_utils


# ---------- 文本格式化（与 GUI 窗口同口径） ----------

def format_kb(kilobytes: float) -> str:
    if kilobytes is None:
        return "-"
    bytes_value = kilobytes * 1024
    if bytes_value < 1024 * 1024:
        return f"{kilobytes:.2f} KB"
    if bytes_value < 1024 * 1024 * 1024:
        return f"{kilobytes / 1024:.2f} MB"
    return f"{kilobytes / (1024 * 1024):.2f} GB"


def format_ratio(numerator: float, denominator: float) -> str:
    if denominator <= 0:
        return "-"
    ratio = numerator / denominator
    if abs(ratio - round(ratio)) < 1e-9:
        return f"{round(ratio)}:1"
    return f"{ratio:.2f}:1"


# ---------- 媒体资源大小统计 ----------

# 与 windows/media_size_window.py 的 HEADERS 相同（多一列 id 供程序定位）
MEDIA_SIZE_COLUMNS = [
    "id", "name", "type",
    "stream_source_count", "memory_source_count", "total_source_count",
    "original_wav_kb", "ratio", "total_wem_kb", "memory_wem_kb", "stream_wem_kb",
]


def _media_size_prefetch_source_properties(nodes, waapi_utils, soundbank_utils):
    # 复制自 MediaSizeWindow.__prefetch_source_properties：一次性取回源/父级需要的属性
    sources = [
        node for node in nodes
        if (node.wwise_dict or {}).get("type") == "AudioFileSource"
    ]
    if not sources:
        return {}
    nodes_by_path = {node.path.rstrip("\\"): node for node in nodes if node.path}
    parents_by_source_id = {}
    property_objects = {source.id: source for source in sources}
    for source in sources:
        parent_path, separator, _source_name = source.path.rpartition("\\")
        parent = nodes_by_path.get(parent_path) if separator else None
        if parent and parent.id != source.id:
            parents_by_source_id[source.id] = parent
            property_objects[parent.id] = parent
    properties_by_id = waapi_utils.get_objects_properties(
        list(property_objects.values()),
        ["originalFilePath", "originalRelativeFilePath", "originalWavFilePath",
         "convertedWemFilePath", "IsStreamingEnabled", "audioSource:language"],
    )
    cached_properties = {}
    for source in sources:
        parent = parents_by_source_id.get(source.id)
        source_properties = properties_by_id.get(source.id)
        if parent is None or source_properties is None:
            continue
        cached_properties[source.id] = {
            **source_properties,
            soundbank_utils.PARENT_STREAMING_CACHE_KEY:
                properties_by_id.get(parent.id, {}).get("IsStreamingEnabled", False),
        }
    return cached_properties


def media_size_stats(object_ids: list[str], mode: str = "wwise",
                     soundbanks_info_path: str = "", language: str | None = None,
                     row_checked_by_path: dict | None = None) -> dict:
    """统计对象列表子树下的媒体大小（wav / 内存 wem / 流式 wem）。

    mode='wwise' 用 Wwise 当前平台内部读取（convertedWemFilePath）；
    mode='xml' 用给定的 SoundBanksInfo.xml。
    """
    from libraries.utils.wwise import (
        compression_utils, project_utils, soundbank_utils, waapi_utils,
    )
    from objects.wwise_object import WwiseObject

    mode = str(mode or "wwise").lower()
    if mode not in ("wwise", "xml"):
        return {"error": "mode 只能是 'wwise' 或 'xml'"}
    ids = [str(item) for item in object_ids if item]
    if not ids:
        return {"error": "object_ids 不能为空"}
    objects = []
    errors = []
    for object_id in ids:
        try:
            objects.append(WwiseObject.from_id(object_id))
        except Exception as e:  # noqa: BLE001 - 单个对象取不到不影响其它对象
            errors.append(f"{object_id}: {e}")
    roots = compression_utils.scan_roots(objects)
    if not roots:
        return {"error": "没有可统计的对象", "errors": errors}

    xml_index = None
    platform = ""
    xml_status = ""
    if mode == "xml":
        path = str(soundbanks_info_path or "")
        if not path or not Path(path).is_file():
            return {"error": f"mode=xml 时必须提供存在的 soundbanks_info_path：{path!r}"}
        platform = soundbank_info_utils.read_soundbanks_info_platform(path) or ""
        try:
            project_dir = ""
            try:
                project_dir = project_utils.get_project_directory() or ""
            except Exception:  # noqa: BLE001
                pass
            xml_index = soundbank_info_utils.SoundBankInfoSizeIndex(
                path, project_root=project_dir, platform=platform)
            xml_index.platform = xml_index.platform_name or xml_index.base_platform_name or platform
            platform = xml_index.platform or platform
            xml_status = f"XML 已加载：{platform or '-'}（{xml_index.entry_count} 条媒体）"
        except Exception as exc:  # noqa: BLE001
            return {"error": f"SoundBanksInfo.xml 加载失败：{exc}"}
    else:
        try:
            platform_id = waapi_utils.get_project_info("currentPlatformId")
            platform_obj = waapi_utils.get_full_info_from_obj_id(platform_id) if platform_id else None
            platform = platform_obj.name if platform_obj else ""
        except Exception:  # noqa: BLE001
            platform = ""

    use_wwise_wems = mode != "xml"
    only_language = str(language) if language else None

    # 展开每个根下面的所有节点（与窗口同口径：按 id 去重）
    stats = [soundbank_utils.MediaSizeNodeStatistics() for _ in roots]
    nodes = []
    node_root = []
    seen_ids: set[str] = set()
    for root_index, obj in enumerate(roots):
        for node in [obj] + waapi_utils.get_child_objects(obj, True):
            if not node.id or node.id in seen_ids:
                continue
            # GUI 传入表格勾选范围：未勾选行对应的子树跳过（与窗口原 is_excluded_by_scope 同口径）
            if row_checked_by_path and compression_utils.is_excluded_by_rows(node.path, row_checked_by_path):
                continue
            seen_ids.add(node.id)
            nodes.append(node)
            node_root.append(root_index)

    source_properties = _media_size_prefetch_source_properties(nodes, waapi_utils, soundbank_utils)
    for index, node in enumerate(nodes):
        stats[node_root[index]].accumulate(
            node, source_properties, only_language,
            xml_index=xml_index, use_wwise_wems=use_wwise_wems)

    rows = []
    total_wav = total_mem = total_stream = 0.0
    total_stream_files = total_memory_files = total_files = 0
    for index, st in enumerate(stats):
        obj = roots[index]
        wav_kb, mem_kb, stream_kb, used_files, stream_files, memory_files = st.finish()
        total_wav += wav_kb
        total_mem += mem_kb
        total_stream += stream_kb
        stream_count, mem_count, file_count = len(stream_files), len(memory_files), len(used_files)
        total_stream_files += stream_count
        total_memory_files += mem_count
        total_files += file_count
        total_wem_kb = mem_kb + stream_kb
        ratio = (wav_kb / total_wem_kb) if total_wem_kb > 0 else 0.0
        rows.append({
            "id": obj.id, "name": obj.name, "type": obj.type.name,
            "stream_source_count": stream_count,
            "memory_source_count": mem_count,
            "total_source_count": file_count,
            "original_wav_kb": round(wav_kb, 3),
            "ratio": round(ratio, 4),
            "total_wem_kb": round(total_wem_kb, 3),
            "memory_wem_kb": round(mem_kb, 3),
            "stream_wem_kb": round(stream_kb, 3),
            "display": {
                "名称": obj.name, "类型": obj.type.name,
                "流式源文件": str(stream_count),
                "非流式源文件": str(mem_count),
                "总源文件数": str(file_count),
                "原始wav": format_kb(wav_kb),
                "平均压缩比": format_ratio(wav_kb, total_wem_kb),
                "合计wem": format_kb(total_wem_kb),
                "内存wem": format_kb(mem_kb),
                "流式wem": format_kb(stream_kb),
            },
        })
    total_wem = total_mem + total_stream
    total = {
        "id": "", "name": "合计", "type": "",
        "stream_source_count": total_stream_files,
        "memory_source_count": total_memory_files,
        "total_source_count": total_files,
        "original_wav_kb": round(total_wav, 3),
        "ratio": round((total_wav / total_wem) if total_wem > 0 else 0.0, 4),
        "total_wem_kb": round(total_wem, 3),
        "memory_wem_kb": round(total_mem, 3),
        "stream_wem_kb": round(total_stream, 3),
        "display": {
            "名称": "合计", "类型": "",
            "流式源文件": str(total_stream_files),
            "非流式源文件": str(total_memory_files),
            "总源文件数": str(total_files),
            "原始wav": format_kb(total_wav),
            "平均压缩比": format_ratio(total_wav, total_wem),
            "合计wem": format_kb(total_wem),
            "内存wem": format_kb(total_mem),
            "流式wem": format_kb(total_stream),
        },
    }
    return {
        "mode": mode,
        "platform": platform,
        "language": only_language,
        "columns": MEDIA_SIZE_COLUMNS,
        "rows": rows,
        "total": total,
        "object_count": len(roots),
        "node_count": len(nodes),
        "xml_status": xml_status,
        "errors": errors,
    }
