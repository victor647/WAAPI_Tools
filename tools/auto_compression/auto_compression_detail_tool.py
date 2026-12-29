"""自动转码明细窗口的无 Qt 数据层：汇总某个节点下每个音频源的时长与分档判定（GUI 与 MCP 共用）。"""
from __future__ import annotations

from libraries.utils.wwise import compression_utils

# 分档显示文案（None = 时长无效）
CATEGORY_DISPLAY = {
    compression_utils.SHORT_CATEGORY: "短音效",
    compression_utils.MEDIUM_CATEGORY: "中音效",
    compression_utils.LONG_CATEGORY: "长音效",
    None: "-",
}


def build_detail_entries(plan, audio_sources, duration_by_source_id,
                         short_threshold=None, long_threshold=None,
                         use_short: bool = True, use_long: bool = True) -> list:
    """返回 [{'source', 'duration', 'category_text'}]，供明细表逐行显示。"""
    rows = compression_utils.describe_target_sources(
        plan.target, list(audio_sources), duration_by_source_id,
        short_threshold, long_threshold, use_short=use_short, use_long=use_long,
    )
    return [
        {
            "source": source,
            "duration": duration,
            "category_text": CATEGORY_DISPLAY.get(category, CATEGORY_DISPLAY[None]),
        }
        for source, duration, category in rows
    ]
