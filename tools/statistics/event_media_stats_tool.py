"""EventMedia 映射统计工具

无 Qt 数据层：GUI 窗口与 MCP 工具共用；由 libraries/utils/wwise/media_stats.py 拆分而来。
"""
from __future__ import annotations

import os
from pathlib import Path

from libraries.utils.wwise import soundbank_info_utils, wem_utils


# ---------- EventMedia 映射统计 ----------

EVENT_MEDIA_COLUMNS = ["event_name", "media_count", "total_size_bytes", "total_size_text"]


def compute_event_media_result(soundbanks_info_path: str, name_filter: str = "",
                               min_media_count: int | None = None,
                               min_media_size_mb: float | None = None):
    """读 SoundBanksInfo.xml 并算出 EventMediaResult（dataclass，GUI 明细窗口也用它）。

    失败时返回 {"error": ...}。
    """
    path = str(soundbanks_info_path or "")
    if not path or not Path(path).is_file():
        return {"error": f"soundbanks_info_path 不存在：{path!r}"}
    try:
        result = soundbank_info_utils.find_event_media(path, name_filter or "")
        if result.media_file_count:
            soundbank_info_utils.fill_event_media_sizes(result, path)
        events = list(result.events)
        count_enabled = min_media_count is not None
        size_enabled = min_media_size_mb is not None
        if count_enabled or size_enabled:
            threshold_bytes = int(float(min_media_size_mb) * 1024 * 1024) if size_enabled else 0
            threshold_count = int(min_media_count) if count_enabled else 0
            events = [
                e for e in events
                if (count_enabled and e.media_count > threshold_count)
                or (size_enabled and e.total_size_bytes > threshold_bytes)
            ]
            result.events = events
            result.soundbank_count = len(events)
            result.media_file_count = sum(e.media_count for e in events)
            result.missing_size_count = sum(e.missing_size_count for e in events)
    except Exception as exc:  # noqa: BLE001
        return {"error": f"解析 SoundBanksInfo.xml 失败：{exc}"}
    return result


def event_media_stats(soundbanks_info_path: str, name_filter: str = "",
                      min_media_count: int | None = None,
                      min_media_size_mb: float | None = None,
                      include_files: bool = False) -> dict:
    """按 SoundBanksInfo.xml 统计每个自动定义 Event Bank 的媒体数量/大小。

    min_media_count / min_media_size_mb 与 GUI 的最小数量/最小大小筛选同口径（任一命中即保留）。
    """
    path = str(soundbanks_info_path or "")
    result = compute_event_media_result(path, name_filter, min_media_count, min_media_size_mb)
    if isinstance(result, dict) and result.get("error"):
        return result
    events = result.events
    rows = []
    for entry in events:
        all_missing = entry.media_count > 0 and entry.missing_size_count == entry.media_count
        size_text = "-" if all_missing else wem_utils.format_file_size(entry.total_size_bytes)
        row = {
            "event_name": entry.event_name,
            "media_count": entry.media_count,
            "total_size_bytes": entry.total_size_bytes,
            "total_size_text": size_text,
            "missing_size_count": entry.missing_size_count,
            "event_id": getattr(entry, "event_id", ""),
            "bank_path": getattr(entry, "bank_path", ""),
            "language": getattr(entry, "language", ""),
        }
        if include_files:
            from tools.statistics import event_media_detail_tool
            detail = event_media_detail_tool.build_detail_rows(entry, result, path)
            row["files"] = [
                {"original_path": f["original_path"], "packed_path": f["packed_path"],
                 "wav_size_bytes": f["wav_size"], "wem_size_bytes": f["wem_size"]}
                for f in detail.get("rows", [])
            ]
            row["wav_total_bytes"] = detail.get("wav_total", 0)
            row["wem_total_bytes"] = detail.get("wem_total", 0)
            row["missing_wav"] = detail.get("missing_wav", 0)
            row["missing_wem"] = detail.get("missing_wem", 0)
        rows.append(row)
    return {
        "soundbanks_info_path": path,
        "platform": getattr(result, "platform", ""),
        "columns": EVENT_MEDIA_COLUMNS,
        "rows": rows,
        "event_count": len(rows),
        "media_file_count": result.media_file_count,
        "missing_size_count": getattr(result, "missing_size_count", 0),
        "project_root": getattr(result, "project_root", ""),
    }
