"""WEM 格式统计工具

无 Qt 数据层：GUI 窗口与 MCP 工具共用；由 libraries/utils/wwise/media_stats.py 拆分而来。
"""
from __future__ import annotations

import os
from pathlib import Path

from libraries.utils.wwise import soundbank_info_utils, wem_utils


# ---------- WEM 格式统计 ----------

WEM_FORMAT_COLUMNS = [
    "file_name", "path", "size_bytes", "codec", "channels", "sample_rate",
    "bitrate_kbps", "duration_seconds", "modified_time",
]


def wem_format_stats(folder: str) -> dict:
    """递归扫描文件夹下所有 .wem，读取格式/大小/采样率/位深/码率/时长。"""
    root = Path(str(folder or ""))
    if not str(folder or "").strip() or not root.is_dir():
        return {"error": f"folder 不存在或不是目录：{folder!r}"}
    files: list[Path] = []
    try:
        for dirpath, _dirnames, names in os.walk(root, followlinks=False):
            for name in names:
                if name.casefold().endswith(".wem"):
                    path = Path(dirpath) / name
                    if path.is_file():
                        files.append(path)
    except OSError as exc:
        return {"error": f"扫描文件夹失败：{exc}"}
    files.sort(key=lambda p: str(p).casefold())
    rows = []
    errors = []
    total_size = 0
    codec_counts: dict[str, int] = {}
    for path in files:
        try:
            info = wem_utils.read_wem_info(path)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{path}: {exc}")
            continue
        row = {
            "file_name": path.name,
            "path": str(path),
            "size_bytes": info.size_bytes,
            "codec": info.codec,
            "channels": info.channels,
            "sample_rate": info.sample_rate,
            "bitrate_kbps": info.bitrate_kbps,
            "duration_seconds": info.duration_seconds,
            "modified_time": info.modified_time.isoformat() if info.modified_time else None,
            "display": {
                "文件名": path.name,
                "大小": wem_utils.format_file_size(info.size_bytes),
                "编码": info.codec,
                "声道": str(info.channels),
                "采样率": f"{info.sample_rate} Hz" if info.sample_rate else "",
                "码率": f"{info.bitrate_kbps} kbps" if info.bitrate_kbps else "",
                "时长": wem_utils.format_duration(info.duration_seconds),
                "修改时间": wem_utils.format_modified_time(info.modified_time),
            },
        }
        rows.append(row)
        total_size += info.size_bytes or 0
        codec_counts[info.codec or "unknown"] = codec_counts.get(info.codec or "unknown", 0) + 1
    return {
        "folder": str(root),
        "columns": WEM_FORMAT_COLUMNS,
        "rows": rows,
        "count": len(rows),
        "total_size_bytes": total_size,
        "codec_counts": codec_counts,
        "errors": errors[:50],
    }
