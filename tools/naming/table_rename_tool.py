"""读表重命名工具的无 Qt 数据层（GUI 窗口与 MCP 工具共用）。

由 project_tools.py 拆分而来；输入输出均为 JSON 兼容数据。
"""
from __future__ import annotations

import csv
from pathlib import Path

from libraries.utils.wwise import waapi_utils
from objects.wwise_object import WwiseObjectType


def _as_objects(object_ids):
    objects, errors = [], []
    for object_id in object_ids or []:
        try:
            obj = waapi_utils.get_full_info_from_obj_id(str(object_id))
            if obj and obj.is_valid:
                objects.append(obj)
            else:
                errors.append(f"{object_id}: 对象无效")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{object_id}: {e}")
    return objects, errors


# =====================================================================================
# 读表重命名
# =====================================================================================

_RENAME_STATUS = {
    "both": "新旧都存在",
    "old_only": "仅存在旧的",
    "new_only": "仅存在新的",
    "neither": "都不存在",
}


def _normalize_rename_rows(rows, has_header_row: bool = False):
    normalized = []
    for index, row in enumerate(rows or []):
        if isinstance(row, dict):
            old_name = row.get("old_name") or row.get("old") or ""
            new_name = row.get("new_name") or row.get("new") or ""
        elif isinstance(row, (list, tuple)):
            old_name = row[0] if len(row) > 0 else ""
            new_name = row[1] if len(row) > 1 else ""
        else:
            continue
        old_name, new_name = str(old_name or ""), str(new_name or "")
        if old_name == "" or new_name == "":
            continue
        if has_header_row and index == 0:
            continue
        normalized.append({"old_name": old_name, "new_name": new_name})
    return normalized


def analyze_rename_row(old_name: str, new_name: str, object_type: WwiseObjectType,
                       exact_match: bool = True) -> dict:
    """读表重命名单行分析：查旧/新名称的对象并给出状态（GUI 表格与 MCP 工具共用）。"""
    old_obj = waapi_utils.find_object_by_name_and_type(old_name, object_type, exact_match)
    new_obj = waapi_utils.find_object_by_name_and_type(new_name, object_type, exact_match)
    old_exists, new_exists = bool(old_obj), bool(new_obj)
    if old_exists and new_exists:
        status = "both"
    elif old_exists:
        status = "old_only"
    elif new_exists:
        status = "new_only"
    else:
        status = "neither"
    return {"old_obj": old_obj if old_exists else None,
            "new_obj": new_obj if new_exists else None,
            "status": status, "status_text": _RENAME_STATUS[status]}


def rename_by_table(rows=None, object_type: str = "Event", exact_match: bool = True,
                    apply: bool = False, csv_path: str = "", has_header_row: bool = False) -> dict:
    """按 (old_name, new_name) 行表批量重命名（GUI「读表重命名」）。

    apply=False 只分析每行状态；apply=True 时：仅存在旧对象→重命名；新旧都存在→删除旧对象；
    仅存在新对象/都不存在→不处理。
    """
    if csv_path:
        import csv
        from pathlib import Path
        if not Path(csv_path).is_file():
            return {"error": f"csv_path 不存在：{csv_path!r}"}
        with open(csv_path, "r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        has_header_row = bool(has_header_row)
        rows = [[r[0], r[1]] if len(r) >= 2 else r for r in rows]
    try:
        obj_type = WwiseObjectType(object_type)
    except ValueError:
        return {"error": f"未知的 object_type：{object_type!r}"}
    entries = _normalize_rename_rows(rows, has_header_row)
    results = []
    renamed = deleted = 0
    errors = []
    for entry in entries:
        old_name, new_name = entry["old_name"], entry["new_name"]
        item = {"old_name": old_name, "new_name": new_name}
        try:
            analysis = analyze_rename_row(old_name, new_name, obj_type, exact_match)
            old_obj, new_obj = analysis["old_obj"], analysis["new_obj"]
            old_exists, new_exists = bool(old_obj), bool(new_obj)
            item["status"] = analysis["status"]
            item["status_text"] = analysis["status_text"]
            if old_exists and new_exists:
                if apply:
                    waapi_utils.delete_object(old_obj)
                    deleted += 1
                    item["applied"] = "deleted_old"
            elif old_exists:
                if apply:
                    target_name = new_name if exact_match else old_obj.name.replace(old_name, new_name)
                    waapi_utils.rename_object(old_obj, target_name)
                    renamed += 1
                    item["applied"] = "renamed"
            elif new_exists:
                pass
            item["old_object_id"] = old_obj.id if old_exists else ""
            item["new_object_id"] = new_obj.id if new_exists else ""
        except Exception as e:  # noqa: BLE001
            item["error"] = str(e)
            errors.append(f"{old_name} -> {new_name}: {e}")
        results.append(item)
    return {
        "object_type": object_type, "exact_match": bool(exact_match), "apply": bool(apply),
        "row_count": len(results), "renamed_count": renamed, "deleted_count": deleted,
        "rows": results, "errors": errors,
    }
