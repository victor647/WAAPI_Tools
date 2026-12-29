"""Bank 分配矩阵工具的无 Qt 数据层（GUI 窗口与 MCP 工具共用）。

由 project_tools.py 拆分而来；另含从选中对象名拆层级填矩阵的逻辑。
"""
from __future__ import annotations

import itertools

from libraries.utils.wwise import soundbank_utils, waapi_utils
from objects.wwise_object import WwiseObject, WwiseObjectType


def _as_objects(object_ids):
    objects, errors = [], []
    for object_id in object_ids or []:
        try:
            obj = WwiseObject.from_id(str(object_id))
            if obj and obj.is_valid:
                objects.append(obj)
            else:
                errors.append(f"{object_id}: 对象无效")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{object_id}: {e}")
    return objects, errors


def matrix_from_selection() -> dict:
    """从 Wwise 当前选中对象名中拆出各层级候选项，返回给 GUI 填矩阵 / MCP 用。

    与 GUI 原 get_children_from_selection 同口径：各对象按 _ 分段，数量不一致则不填；
    启用缩写规范时第一列放缩写（对象名已带缩写前缀的不重复）。
    """
    from data import project_conventions

    selection = waapi_utils.get_selected_objects()
    if len(selection) == 0:
        return {"matrix": [], "error": "当前没有选中的 Wwise 对象"}
    segment_counts = sorted({len(obj.name.split('_')) for obj in selection})
    if len(segment_counts) > 1:
        counts = '、'.join(str(count) for count in segment_counts)
        return {"matrix": [], "error": f'所选对象的节点数量不一致（{counts} 段），已取消填充，请检查对象命名。'}
    acronym = ''
    if project_conventions.has_acronym_convention():
        category = project_conventions.get_object_category(selection[0])
        acronym = project_conventions.convert_category_to_acronym(category)
    name_levels = []
    for obj in selection:
        segments = obj.name.split('_')
        if acronym and segments[0] == acronym:
            segments = segments[1:]
        for index, segment in enumerate(segments):
            if index == len(name_levels):
                name_levels.append([])
            if segment and segment not in name_levels[index]:
                name_levels[index].append(segment)
    level_values = ([[acronym]] if acronym else []) + name_levels
    if not level_values:
        return {"matrix": [], "error": "无法从选中对象名拆出矩阵层级"}
    width = max(len(values) for values in level_values)
    matrix = []
    for row in range(width):
        matrix.append([values[row] if row < len(values) else "" for values in level_values])
    return {"matrix": matrix, "acronym": acronym}


# =====================================================================================
# Bank 分配矩阵
# =====================================================================================

def _matrix_permutations(matrix: list[list[str]]) -> list[tuple]:
    columns = []
    if matrix:
        width = max(len(r) for r in matrix)
        for col in range(width):
            values = []
            for row in matrix:
                if col < len(row):
                    value = str(row[col] or "")
                    if value != "":
                        values.append(value)
            if values:
                columns.append(values)
    return list(itertools.product(*columns)) if columns else []


def matrix_permutations(matrix: list[list[str]]) -> list[tuple]:
    # 对外暴露：Bank 矩阵的列组合（GUI 窗口与 MCP 工具共用）
    return _matrix_permutations(matrix)


def _bank_name(permutation) -> str:
    return "_".join(str(p) for p in permutation)


def bank_matrix_plan(matrix: list[list[str]]) -> dict:
    """矩阵 → 组合出的 Bank 名称列表（含拆分开关下的 _Event / _Media）。"""
    from data import project_conventions
    permutations = _matrix_permutations(matrix)
    split = bool(project_conventions.split_bank_event_media())
    names = []
    for perm in permutations:
        name = _bank_name(perm)
        if split:
            names.extend([name + "_Event", name + "_Media"])
        else:
            names.append(name)
    return {"permutations": [list(p) for p in permutations], "split_event_media": split,
            "bank_names": names, "count": len(names)}


def bank_matrix_create_banks(matrix: list[list[str]]) -> dict:
    """按矩阵组合创建 Bank（与 GUI「创建 Bank」一致；会真正创建对象）。"""
    from data import project_conventions
    plan = bank_matrix_plan(matrix)
    if not plan["bank_names"]:
        return {"error": "矩阵为空，无法生成 Bank 名称"}
    created = []
    for name in plan["bank_names"]:
        bank = soundbank_utils.create_sound_bank_by_name(name)
        created.append({"name": name, "id": bank.id if bank else "",
                        "created": bool(bank)})
    return {**plan, "created": created,
            "created_count": sum(1 for c in created if c["created"])}


def bank_matrix_assign_media(object_ids: list, matrix: list[list[str]], apply: bool = False) -> dict:
    """按矩阵把对象子树里匹配的媒体加入对应 Bank（GUI「分配 Media」）。apply=False 只给计划。"""
    from data import project_conventions
    permutations = _matrix_permutations(matrix)
    split = bool(project_conventions.split_bank_event_media())
    roots, errors = _as_objects(object_ids)

    plan = []

    def _matching_bank(obj: WwiseObject):
        for perm in permutations:
            match = True
            for item in perm:
                key = item
                if item.isupper():
                    key = project_conventions.convert_acronym_to_category(item)
                if key not in obj.path:
                    match = False
                    break
            if match:
                bank_name = _bank_name(perm)
                if split:
                    bank_name += "_Media"
                return bank_name
        return None

    def _walk(obj: WwiseObject, visited: set):
        children = waapi_utils.get_child_objects(obj)
        for child in children:
            if child.id in visited:
                continue
            visited.add(child.id)
            bank_name = _matching_bank(child)
            if bank_name:
                plan.append({"object_id": child.id, "path": child.path, "bank_name": bank_name,
                             "applied": False})
            elif child.type != WwiseObjectType.Sound:
                _walk(child, visited)

    visited: set = set()
    for root in roots:
        try:
            _walk(root, visited)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{root.path}: {e}")

    if apply:
        for item in plan:
            try:
                bank = waapi_utils.find_object_by_name_and_type(
                    item["bank_name"], WwiseObjectType.SoundBank)
                if not bank or bank.name != item["bank_name"]:
                    item["error"] = "找不到对应的 SoundBank"
                    continue
                obj = WwiseObject(id=item["object_id"]) if False else WwiseObject.from_id(item["object_id"])
                ok = waapi_utils.set_bank_inclusion_object(bank, obj, False, ["media"])
                item["applied"] = bool(ok)
            except Exception as e:  # noqa: BLE001
                item["error"] = str(e)
    return {"assignments": plan, "assignment_count": len(plan), "apply": bool(apply),
            "split_event_media": split, "errors": errors}
