"""工程类工具（project_tools 分组）的注册：读表重命名、模板替换、Bank 分配矩阵。"""
from __future__ import annotations

from libraries.tool_registry import _require_object_ids, register_tool


def _handler_rename_by_table(args: dict) -> dict:
    from tools.naming import table_rename_tool
    apply = bool(args.get("apply"))
    if apply and args.get("confirmed") is not True:
        return {"error": "危险操作被拦截：apply=true 会重命名/删除对象，请显式传入 confirmed=true 确认执行"}
    return table_rename_tool.rename_by_table(
        rows=args.get("rows"), object_type=str(args.get("object_type") or "Event"),
        exact_match=args.get("exact_match", True) is not False,
        apply=apply, csv_path=str(args.get("csv_path") or ""),
        has_header_row=bool(args.get("has_header_row")),
    )


register_tool(
    name="rename_by_table",
    description=(
        "按表批量重命名（GUI「读表重命名」的数据版）：给 (旧名, 新名) 的表（CSV 前两列或 rows 数组），"
        "按 object_type 查对象。每行判定：新旧都存在（apply 时删旧）/仅存在旧的（apply 时重命名）/仅存在新的/都不存在。"
        "默认 apply=false 只分析；apply=true 会修改工程，必须 confirmed=true。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}},
                     "description": "行表：[[旧名, 新名], ...]"},
            "csv_path": {"type": "string", "description": "也可给 CSV 文件路径（前两列为 旧名, 新名）"},
            "object_type": {"type": "string", "description": "对象类型，如 Event / Sound / AudioFileSource / SoundBank"},
            "exact_match": {"type": "boolean", "description": "是否名称完全匹配（默认 true）"},
            "has_header_row": {"type": "boolean", "description": "CSV 是否有表头行（默认 false）"},
            "apply": {"type": "boolean", "description": "true 才真正重命名/删除；默认 false 只分析"},
            "confirmed": {"type": "boolean"},
        },
    },
    handler=_handler_rename_by_table,
    group="project_tools",
    mutating=True,
    output_schema={
        "type": "object",
        "properties": {
            "object_type": {"type": "string"}, "row_count": {"type": "integer"},
            "renamed_count": {"type": "integer"}, "deleted_count": {"type": "integer"},
            "rows": {"type": "array"}, "errors": {"type": "array"},
        },
    },
    examples=[{"title": "读表重命名（先分析）",
               "arguments": {"rows": [["OldName", "NewName"]], "object_type": "Event"}}],
)


def _handler_template_replace(args: dict) -> dict:
    from tools.naming import template_replace_tool
    ids = _require_object_ids(args)
    old_name = str(args.get("old_name") or "")
    new_name = str(args.get("new_name") or "")
    if not old_name:
        return {"error": "old_name 不能为空"}
    replace_type = str(args.get("replace_type") or "structure")
    if replace_type not in ("structure", "audio_source", "event", "sound_bank"):
        return {"error": "replace_type 只能是 structure / audio_source / event / sound_bank"}
    if args.get("confirmed") is not True:
        return {"error": "危险操作被拦截：模板替换会修改对象/引用/源文件，请显式传入 confirmed=true 确认执行"}
    return template_replace_tool.template_replace(ids, old_name, new_name, replace_type=replace_type)


register_tool(
    name="template_replace",
    description=(
        "模板批量替换（GUI「模板替换」的数据版）：把对象名里的 old_name 换成 new_name，并按 replace_type 做相应替换："
        "structure=只改名；audio_source=Sound 改名并替换源 wav；event=Event 改名并把 Action Target 重指到新名字的对象；"
        "sound_bank=SoundBank 改名并重连包含项。会修改工程，必须 confirmed=true。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "要处理的对象 GUID 列表"},
            "old_name": {"type": "string", "description": "要被替换的名称片段"},
            "new_name": {"type": "string", "description": "替换为的新名称片段"},
            "replace_type": {"type": "string", "enum": ["structure", "audio_source", "event", "sound_bank"],
                             "description": "替换类型，默认 structure"},
            "confirmed": {"type": "boolean", "description": "必须为 true"},
        },
        "required": ["object_ids", "old_name", "new_name", "confirmed"],
    },
    handler=_handler_template_replace,
    group="project_tools",
    mutating=True,
    output_schema={
        "type": "object",
        "properties": {"replace_type": {"type": "string"}, "changed_count": {"type": "integer"},
                       "rows": {"type": "array"}, "errors": {"type": "array"}},
    },
    examples=[{"title": "模板替换名称",
               "arguments": {"object_ids": ["{GUID}"], "old_name": "Old", "new_name": "New",
                             "replace_type": "structure", "confirmed": True}}],
)


def _handler_bank_matrix_plan(args: dict) -> dict:
    from tools.soundbank import bank_assignment_tool
    matrix = args.get("matrix")
    if not isinstance(matrix, list):
        return {"error": "matrix 必须是二维数组（每列一组候选词）"}
    return bank_assignment_tool.bank_matrix_plan(matrix)


register_tool(
    name="bank_matrix_plan",
    description=(
        "Bank 分配矩阵的规划（只读）：给二维矩阵（每列是候选词，按列做笛卡尔积），"
        "返回组合出的 Bank 名称列表；若工程设置为拆 Event/Media，则每个组合给 _Event / _Media 两个名字。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "matrix": {"type": "array", "items": {"type": "array", "items": {"type": "string"}},
                       "description": "二维矩阵：matrix[行][列]，每列是候选词"},
        },
        "required": ["matrix"],
    },
    handler=_handler_bank_matrix_plan,
    group="project_tools",
    needs_waapi=True,
    output_schema={
        "type": "object",
        "properties": {
            "permutations": {"type": "array"}, "bank_names": {"type": "array"},
            "split_event_media": {"type": "boolean"}, "count": {"type": "integer"},
        },
    },
    examples=[{"title": "看矩阵会生成哪些 Bank",
               "arguments": {"matrix": [["BGM", "SFX"], ["Chapter1", "Chapter2"]]}}],
)


def _handler_bank_matrix_create(args: dict) -> dict:
    from tools.soundbank import bank_assignment_tool
    if args.get("confirmed") is not True:
        return {"error": "危险操作被拦截：会创建 SoundBank，请显式传入 confirmed=true 确认执行"}
    matrix = args.get("matrix")
    if not isinstance(matrix, list):
        return {"error": "matrix 必须是二维数组"}
    return bank_assignment_tool.bank_matrix_create_banks(matrix)


register_tool(
    name="bank_matrix_create_banks",
    description=(
        "按 Bank 分配矩阵批量创建 SoundBank（GUI「Bank 分配矩阵 → 创建 Bank」）。"
        "矩阵每列候选词做笛卡尔积得到 Bank 名；工程设置为拆分时生成 _Event / _Media 两个 Bank。必须 confirmed=true。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "matrix": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
            "confirmed": {"type": "boolean"},
        },
        "required": ["matrix", "confirmed"],
    },
    handler=_handler_bank_matrix_create,
    group="project_tools",
    mutating=True,
    output_schema={
        "type": "object",
        "properties": {"bank_names": {"type": "array"}, "created": {"type": "array"},
                       "created_count": {"type": "integer"}},
    },
    examples=[{"title": "按矩阵创建 Bank",
               "arguments": {"matrix": [["BGM"], ["Chapter1"]], "confirmed": True}}],
)


def _handler_bank_matrix_assign(args: dict) -> dict:
    from tools.soundbank import bank_assignment_tool
    ids = _require_object_ids(args)
    apply = bool(args.get("apply"))
    if apply and args.get("confirmed") is not True:
        return {"error": "危险操作被拦截：apply=true 会修改 Bank 包含，请显式传入 confirmed=true 确认执行"}
    matrix = args.get("matrix")
    if not isinstance(matrix, list):
        return {"error": "matrix 必须是二维数组"}
    return bank_assignment_tool.bank_matrix_assign_media(ids, matrix, apply=apply)


register_tool(
    name="bank_matrix_assign_media",
    description=(
        "按 Bank 分配矩阵把对象子树里路径匹配的对象作为 media 加入对应 Bank（GUI「Bank 分配矩阵 → 分配 Media」）。"
        "默认 apply=false 只返回匹配计划；apply=true 会修改 Bank 包含，必须 confirmed=true。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "object_ids": {"type": "array", "items": {"type": "string"},
                           "description": "要遍历的根对象 GUID 列表"},
            "matrix": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
            "apply": {"type": "boolean", "description": "true 才真正写入；默认 false"},
            "confirmed": {"type": "boolean"},
        },
        "required": ["object_ids", "matrix"],
    },
    handler=_handler_bank_matrix_assign,
    group="project_tools",
    mutating=True,
    output_schema={
        "type": "object",
        "properties": {"assignments": {"type": "array"}, "assignment_count": {"type": "integer"},
                       "apply": {"type": "boolean"}},
    },
    examples=[{"title": "分配媒体到矩阵 Bank（先看计划）",
               "arguments": {"object_ids": ["{GUID}"], "matrix": [["BGM"], ["Chapter1"]]}}],
)
