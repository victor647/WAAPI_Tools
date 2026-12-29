"""音频分析/处理类（audio_tools 分组）工具的注册：响度、多语言对比、静音裁剪、同步裁剪。"""
from __future__ import annotations

from libraries.tool_registry import register_tool


def _handler_loudness_report(args: dict) -> dict:
    from tools.audio_source import loudness_adjustment_tool
    return loudness_adjustment_tool.loudness_report(
        object_ids=args.get("object_ids"), file_paths=args.get("file_paths"),
        standard=args.get("standard") or "rms",
        target_loudness=args.get("target_loudness"),
        tolerance=args.get("tolerance"),
        include_chain_detail=bool(args.get("include_chain_detail")),
    )


_OBJECT_OR_FILES = {
    "object_ids": {"type": "array", "items": {"type": "string"},
                   "description": "Wwise 对象 GUID 列表（会展开其子树里的 AudioFileSource）"},
    "file_paths": {"type": "array", "items": {"type": "string"},
                   "description": "也可直接传本地音频文件（wav）绝对路径列表"},
}

register_tool(
    name="loudness_report",
    description=(
        "响度调整窗口的「一键分析」数据版：测量音频源文件的响度（RMS dBFS 或 LUFS，按 standard），"
        "并读取引用它的 Wwise 对象的对象链路/总线链路音量偏移，算出最终响度与状态（需提高/无需处理/需降低）。只读。"
    ),
    parameters={
        "type": "object",
        "properties": {
            **_OBJECT_OR_FILES,
            "standard": {"type": "string", "enum": ["rms", "lufs"], "description": "响度标准，默认 rms"},
            "target_loudness": {"type": "number", "description": "目标响度；省略用响度调整窗口保存的设置"},
            "tolerance": {"type": "number", "description": "宽容度（dB）；省略用窗口保存的设置"},
            "include_chain_detail": {
                "type": "boolean",
                "description": "可选，默认 false：为 true 时每行 gain_details 的每个引用对象额外带 object_chain / bus_chain（链路上逐级节点的 Volume、MakeupGain、OutputBusVolume、BusVolume 明细与每级小计，对应响度调整明细窗口）",
            },
        },
    },
    handler=_handler_loudness_report,
    group="audio_tools",
    output_schema={
        "type": "object",
        "properties": {
            "standard": {"type": "string"}, "unit": {"type": "string"},
            "target_loudness": {"type": "number"}, "tolerance": {"type": "number"},
            "rows": {"type": "array", "items": {"type": "object"}},
            "count": {"type": "integer"}, "errors": {"type": "array"},
        },
    },
    examples=[{
        "title": "分析对象音频的响度",
        "description": "返回每个音频的响度、链路增益、最终响度与状态",
        "arguments": {"object_ids": ["{GUID}"], "standard": "lufs"},
    }],
)


def _handler_loudness_adjust(args: dict) -> dict:
    from tools.audio_source import loudness_adjustment_tool
    apply = bool(args.get("apply"))
    if apply and args.get("confirmed") is not True:
        return {"error": "危险操作被拦截：apply=true 会改写源 wav 文件，请显式传入 confirmed=true 确认执行"}
    return loudness_adjustment_tool.loudness_adjust(
        object_ids=args.get("object_ids"), file_paths=args.get("file_paths"),
        standard=args.get("standard") or "rms",
        target_loudness=args.get("target_loudness"),
        tolerance=args.get("tolerance"),
        apply=apply,
    )


register_tool(
    name="loudness_adjust",
    description=(
        "响度调整窗口的「统一响度」：按目标响度与宽容度调整音频（最终响度口径：目标 − 对象/总线链路偏移）。"
        "默认 apply=false 只给调整方案；apply=true 才会改写源 wav（提升时按峰值 -1..1 限幅防削波，源格式保留）。"
        "会改源文件，apply=true 时必须 confirmed=true。"
    ),
    parameters={
        "type": "object",
        "properties": {
            **_OBJECT_OR_FILES,
            "standard": {"type": "string", "enum": ["rms", "lufs"]},
            "target_loudness": {"type": "number"},
            "tolerance": {"type": "number"},
            "apply": {"type": "boolean", "description": "true 才真正改写文件；默认 false 仅返回方案"},
            "confirmed": {"type": "boolean", "description": "危险操作确认：apply=true 时必须传 true"},
        },
    },
    handler=_handler_loudness_adjust,
    group="audio_tools",
    mutating=True,
    output_schema={
        "type": "object",
        "properties": {
            "standard": {"type": "string"}, "target_loudness": {"type": "number"},
            "apply": {"type": "boolean"},
            "rows": {"type": "array", "items": {"type": "object"}},
        },
    },
    examples=[{
        "title": "统一响度（先看方案）",
        "description": "apply=false 只返回每文件的计划增益，不改文件",
        "arguments": {"object_ids": ["{GUID}"], "target_loudness": -16, "tolerance": 1},
    }],
)


def _handler_multi_language_compare(args: dict) -> dict:
    from tools.audio_source import multi_language_compare_tool
    ids = args.get("object_ids") or []
    if isinstance(ids, str):
        ids = [ids]
    return multi_language_compare_tool.multi_language_compare(list(ids), standard=args.get("standard") or "rms")


register_tool(
    name="multi_language_compare",
    description=(
        "多语言对比窗口的数据版：对输入的非 SFX Sound，找出每种语言实际在用的 AudioFileSource，"
        "测量裁剪后的响度与时长，按语言返回对比结果。只读。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "Sound 对象 GUID 列表（非 SFX 的会被比较，SFX 的跳过）"},
            "standard": {"type": "string", "enum": ["rms", "lufs"]},
        },
        "required": ["object_ids"],
    },
    handler=_handler_multi_language_compare,
    group="audio_tools",
    output_schema={
        "type": "object",
        "properties": {
            "standard": {"type": "string"}, "languages": {"type": "array"},
            "rows": {"type": "array", "items": {"type": "object"}},
        },
    },
    examples=[{
        "title": "比较多语言的响度/时长",
        "description": "每个 Sound 一行，languages 下按语言给响度与时长",
        "arguments": {"object_ids": ["{GUID}", "{GUID}"]},
    }],
)


_SILENCE_PARAMS = {
    "file_paths": {"type": "array", "items": {"type": "string"},
                   "description": "要分析的本地音频文件绝对路径列表"},
    "object_ids": {"type": "array", "items": {"type": "string"},
                   "description": "也可传 Wwise 对象 GUID（会展开其 AudioFileSource 的源文件）"},
    "cut_threshold_db": {"type": "number", "description": "静音阈值（dB，默认用窗口保存的设置）"},
    "trim_head_threshold_ms": {"type": "number", "description": "头部静音超过该值才算可裁剪（毫秒）"},
    "trim_tail_threshold_ms": {"type": "number", "description": "尾部静音超过该值才算可裁剪（毫秒）"},
    "fade_in_ms": {"type": "number", "description": "裁剪后保留的淡入时长（毫秒）"},
    "fade_out_ms": {"type": "number", "description": "裁剪后保留的淡出时长（毫秒）"},
    "trim_head": {"type": "boolean", "description": "是否处理头部（默认 true）"},
    "trim_tail": {"type": "boolean", "description": "是否处理尾部（默认 true）"},
}


def _silence_kwargs(args: dict) -> dict:
    return {
        "file_paths": args.get("file_paths"), "object_ids": args.get("object_ids"),
        "cut_threshold_db": args.get("cut_threshold_db"),
        "trim_head_threshold_ms": args.get("trim_head_threshold_ms"),
        "trim_tail_threshold_ms": args.get("trim_tail_threshold_ms"),
        "fade_in_ms": args.get("fade_in_ms"), "fade_out_ms": args.get("fade_out_ms"),
        "trim_head": args.get("trim_head", True) is not False,
        "trim_tail": args.get("trim_tail", True) is not False,
    }


def _handler_silence_trim_report(args: dict) -> dict:
    from tools.audio_source import audio_silence_trim_tool
    return audio_silence_trim_tool.silence_trim_report(**_silence_kwargs(args))


register_tool(
    name="silence_trim_report",
    description=(
        "静音裁剪窗口的「分析音频」数据版：分析音频头尾静音时长、静音占比、是否可裁剪与状态。只读。"
    ),
    parameters={"type": "object", "properties": dict(_SILENCE_PARAMS)},
    handler=_handler_silence_trim_report,
    group="audio_tools",
    output_schema={
        "type": "object",
        "properties": {
            "settings": {"type": "object"},
            "rows": {"type": "array", "items": {"type": "object"}},
            "count": {"type": "integer"}, "errors": {"type": "array"},
        },
    },
    examples=[{
        "title": "分析静音",
        "description": "返回每个文件头/尾静音时长与能否裁剪",
        "arguments": {"object_ids": ["{GUID}"]},
    }],
)


def _handler_silence_trim_apply(args: dict) -> dict:
    from tools.audio_source import audio_silence_trim_tool
    apply = bool(args.get("apply"))
    if apply and args.get("confirmed") is not True:
        return {"error": "危险操作被拦截：apply=true 会改写 wav 或 Wwise 裁剪属性，请显式传入 confirmed=true 确认执行"}
    mode = str(args.get("mode") or "trim")
    if mode not in ("trim", "zero", "wwise"):
        return {"error": "mode 只能是 trim（裁剪源文件）/ zero（静音置0）/ wwise（只改 Wwise 裁剪属性）"}
    return audio_silence_trim_tool.silence_trim_apply(mode=mode, apply=apply, **_silence_kwargs(args))


register_tool(
    name="silence_trim_apply",
    description=(
        "静音裁剪窗口的「开始裁剪」：mode=trim 裁剪 wav 源文件、mode=zero 把静音段置0不缩短时长、"
        "mode=wwise 只改 Wwise AudioFileSource 的 TrimBegin/TrimEnd/FadeIn/FadeOut（不动源文件）。"
        "默认 apply=false 只给方案；apply=true 执行，且必须 confirmed=true。"
    ),
    parameters={
        "type": "object",
        "properties": {
            **_SILENCE_PARAMS,
            "mode": {"type": "string", "enum": ["trim", "zero", "wwise"],
                     "description": "处理方式，默认 trim"},
            "apply": {"type": "boolean", "description": "true 才真正执行；默认 false 仅返回方案"},
            "confirmed": {"type": "boolean"},
        },
    },
    handler=_handler_silence_trim_apply,
    group="audio_tools",
    mutating=True,
    output_schema={
        "type": "object",
        "properties": {
            "mode": {"type": "string"}, "apply": {"type": "boolean"},
            "rows": {"type": "array", "items": {"type": "object"}},
        },
    },
    examples=[{
        "title": "裁剪静音（预览）",
        "description": "先不给 apply/confirmed 看方案，再 confirmed=true 执行",
        "arguments": {"object_ids": ["{GUID}"], "mode": "trim"},
    }],
)


def _handler_sync_trim_report(args: dict) -> dict:
    from tools.audio_source import sync_trim_tool
    ids = args.get("object_ids") or []
    if isinstance(ids, str):
        ids = [ids]
    return sync_trim_tool.sync_trim_report(list(ids))


register_tool(
    name="sync_trim_report",
    description=(
        "同步裁剪窗口的数据版：列出输入对象展开后的 AudioFileSource 及其裁剪属性"
        "（TrimBegin/TrimEnd/FadeIn/FadeOut/LoopBegin/LoopEnd）。只读。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "要展开的根对象 GUID（含其子树里的 AudioFileSource）"},
        },
        "required": ["object_ids"],
    },
    handler=_handler_sync_trim_report,
    group="audio_tools",
    output_schema={
        "type": "object",
        "properties": {"rows": {"type": "array", "items": {"type": "object"}}, "count": {"type": "integer"}},
    },
    examples=[{"title": "查看裁剪信息", "arguments": {"object_ids": ["{GUID}"]}}],
)


def _handler_sync_trim_apply(args: dict) -> dict:
    from tools.audio_source import sync_trim_tool
    apply = bool(args.get("apply"))
    if apply and args.get("confirmed") is not True:
        return {"error": "危险操作被拦截：apply=true 会改写 Wwise 裁剪属性，请显式传入 confirmed=true 确认执行"}
    source_id = str(args.get("source_id") or "")
    if not source_id:
        return {"error": "缺少 source_id"}
    return sync_trim_tool.sync_trim_apply(source_id, apply=apply)


register_tool(
    name="sync_trim_apply",
    description=(
        "同步裁剪窗口的「使用此版本」：以指定的 AudioSource 为基准，把工程里同源文件"
        "（同一 originalRelativeFilePath）的所有 AudioSource 裁剪设置同步为它的值。"
        "默认 apply=false 只列会被影响的对象；apply=true 必须 confirmed=true。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "source_id": {"type": "string", "description": "基准 AudioSource 的 GUID"},
            "apply": {"type": "boolean", "description": "true 才真正写回；默认 false"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["source_id"],
    },
    handler=_handler_sync_trim_apply,
    group="audio_tools",
    mutating=True,
    output_schema={
        "type": "object",
        "properties": {
            "source_id": {"type": "string"}, "relative_path": {"type": "string"},
            "target_count": {"type": "integer"}, "target_ids": {"type": "array"},
            "applied_count": {"type": "integer"}, "applied": {"type": "boolean"},
        },
    },
    examples=[{"title": "查看同源对象", "arguments": {"source_id": "{GUID}"}}],
)
