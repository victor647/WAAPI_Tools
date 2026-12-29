"""优化随机数量工具（Random Container 统计）

无 Qt 数据层：GUI 窗口与 MCP 工具共用；由 libraries/utils/wwise/media_stats.py 拆分而来。
"""
from __future__ import annotations

import os
from pathlib import Path

from libraries.utils.wwise import soundbank_info_utils, wem_utils


# ---------- 优化随机数量：Random Container 各平台启用子对象数量统计 ----------

def random_container_stats(object_ids: list[str], platforms: list[str] | None = None) -> dict:
    """统计对象列表下 Random 模式 Random Container 的子对象数量（总/各平台启用）。

    与「优化随机数量」窗口的分析阶段同口径：只统计命名规范允许且可设 Inclusion 的子对象；
    不修改工程。各平台允许数量取 user_config 里保存的工具设置。
    """
    from data import user_config
    from libraries.utils.wwise import compression_utils, project_utils, waapi_utils
    from libraries.utils.wwise import common_utils
    from data import project_conventions
    from objects.wwise_object import WwiseObject, WwiseObjectType

    ids = [str(item) for item in object_ids if item]
    if not ids:
        return {"error": "object_ids 不能为空"}
    objects = []
    errors = []
    for object_id in ids:
        try:
            objects.append(WwiseObject.from_id(object_id))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{object_id}: {e}")
    roots = compression_utils.scan_roots(objects)
    if not roots:
        return {"error": "没有可分析的对象", "errors": errors}

    try:
        project_platforms = project_utils.get_platforms()
        current_platform = project_utils.get_current_platform_name()
    except Exception:  # noqa: BLE001
        project_platforms, current_platform = [], ""
    all_platform_names = [
        str(item["name"]) for item in project_platforms
        if isinstance(item, dict) and item.get("name")
    ]
    if platforms:
        wanted = [str(p) for p in platforms if str(p) in all_platform_names] or all_platform_names
    else:
        wanted = all_platform_names
    if not wanted:
        return {"error": "未读取到工程平台，无法分析随机容器"}

    root_types = {
        WwiseObjectType.RandomContainer, WwiseObjectType.BlendContainer,
        WwiseObjectType.SwitchContainer, WwiseObjectType.MusicPlaylistContainer,
        WwiseObjectType.MusicSwitchContainer, WwiseObjectType.MusicSegment,
    }
    found = {}
    for root in roots:
        try:
            if root.type == WwiseObjectType.RandomContainer:
                found.setdefault(root.id, root)
            if root.type in root_types:
                for obj in waapi_utils.get_descendants_of_type(root, WwiseObjectType.RandomContainer):
                    found.setdefault(obj.id, obj)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{root.path}: {e}")
    containers = list(found.values())
    if not containers:
        return {"error": "没有找到可用于「优化随机数量」的 Random Container", "errors": errors}

    # 只保留 RandomOrSequence == Random 的容器
    def _is_random_mode(value):
        if value is None:
            return None
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in ("random", "1", "true"):
                return True
            if normalized in ("sequence", "0", "false"):
                return False
            return None
        try:
            return int(value) == 1
        except (TypeError, ValueError):
            return None

    modes = waapi_utils.get_objects_properties(containers, ["RandomOrSequence"])
    random_containers = []
    skipped_sequence = 0
    skipped_unknown = 0
    for container in containers:
        value = _is_random_mode((modes.get(container.id) or {}).get("RandomOrSequence"))
        if value is True:
            random_containers.append(container)
        elif value is False:
            skipped_sequence += 1
        else:
            skipped_unknown += 1
    if not random_containers:
        return {"error": "没有找到 Random 模式的 Random Container（Sequence 模式已跳过）"}

    # 子对象：按父级归组；只保留可设 inclusion 且符合 Random 子项命名规范的
    children_objects = waapi_utils.get_children_of_objects(random_containers, return_fields=["parent"])
    grouped: dict[str, list] = {}
    for child in children_objects:
        parent = (child.wwise_dict or {}).get("parent") or {}
        parent_id = parent.get("id") if isinstance(parent, dict) else ""
        if parent_id:
            grouped.setdefault(parent_id, []).append(child)

    def sorted_children(children):
        pattern = project_conventions.get_random_container_child_pattern()
        candidates, skipped_names = [], []
        for index, child in enumerate(children):
            if not common_utils.can_set_object_inclusion(child):
                continue
            if not pattern:
                candidates.append(((0, index), child))
                continue
            sort_key = project_conventions.get_random_container_child_sort_key(child.name)
            if sort_key is None:
                skipped_names.append(child.name)
                continue
            candidates.append((sort_key, child))
        candidates.sort(key=lambda item: item[0])
        return [child for _, child in candidates], skipped_names

    container_children = {}
    skipped_by_container = {}
    for container in random_containers:
        children, skipped_names = sorted_children(grouped.get(container.id, []))
        container_children[container.id] = children
        skipped_by_container[container.id] = skipped_names

    all_children = {}
    for children in container_children.values():
        for child in children:
            all_children.setdefault(child.id, child)

    # 各平台统计启用（Inclusion）数量
    counts: dict[str, dict[str, int]] = {p: {c.id: 0 for c in random_containers} for p in wanted}
    for platform in wanted:
        properties = waapi_utils.get_objects_properties(list(all_children.values()), ["Inclusion"], platform=platform)
        platform_counts = counts.setdefault(platform, {})
        for child in all_children.values():
            parent = (child.wwise_dict or {}).get("parent") or {}
            parent_id = parent.get("id") if isinstance(parent, dict) else ""
            if not parent_id or parent_id not in platform_counts:
                continue
            if (properties.get(child.id) or {}).get("Inclusion"):
                platform_counts[parent_id] += 1

    settings = user_config.get_optimize_random_count_settings()
    default_allowed = settings.get("allowed_count", 1)
    allowed_by_platform = settings.get("allowed_by_platform") or {}

    rows = []
    for container in random_containers:
        children = container_children.get(container.id, [])
        base_names = []
        for child in children:
            base_name = project_conventions.get_random_container_base_name(child.name)
            if base_name and base_name not in base_names:
                base_names.append(base_name)
        platform_counts = {p: counts.get(p, {}).get(container.id, 0) for p in wanted}
        allowed = {p: allowed_by_platform.get(p, default_allowed) for p in wanted}
        rows.append({
            "id": container.id,
            "name": container.name,
            "path": container.path,
            "children_count": len(children),
            "counts": platform_counts,
            "allowed": allowed,
            "over_limit": {p: platform_counts[p] > allowed[p] for p in wanted},
            "skipped_child_names": list(skipped_by_container.get(container.id, [])),
            "child_base_names": base_names,
            "multi_group": len(base_names) > 1,
        })
    return {
        "platforms": wanted,
        "current_platform": current_platform,
        "default_allowed": default_allowed,
        "allowed_by_platform": allowed_by_platform,
        "rows": rows,
        "container_count": len(rows),
        "skipped_sequence_containers": skipped_sequence,
        "skipped_unknown_mode_containers": skipped_unknown,
        "errors": errors,
    }


def sorted_settable_children(children: list) -> tuple:
    """只保留符合 Random Container 命名规范、可设 Inclusion 的子对象，并按后缀数字升序。"""
    from libraries.utils.wwise import common_utils
    from data import project_conventions

    pattern = project_conventions.get_random_container_child_pattern()
    candidates = []
    skipped_names = []
    for index, child in enumerate(children):
        if not common_utils.can_set_object_inclusion(child):
            continue
        if not pattern:
            candidates.append(((0, index), child))
            continue
        sort_key = project_conventions.get_random_container_child_sort_key(child.name)
        if sort_key is None:
            skipped_names.append(child.name)
            continue
        candidates.append((sort_key, child))
    candidates.sort(key=lambda item: item[0])
    return [child for _, child in candidates], skipped_names


def optimize_container(children: list, skipped_names: list, platforms: list,
                       allowed_by_platform: dict, default_allowed: int,
                       all_platforms: bool = False) -> dict:
    """单个容器在每个平台按顺序启用前 N 个，其余解除该平台链接后停用。

    all_platforms=True 时：超出所有平台允许数量上限的尾部对象会在所有平台全局关闭。
    返回 {'changed', 'failed', 'counts', 'children_count', 'skipped_count'}。
    """
    from libraries.utils.wwise import common_utils, waapi_utils

    children = list(children)
    changed = 0
    failed = 0
    counts = {}
    global_disable_from = len(children)
    if all_platforms:
        global_disable_from = max(allowed_by_platform.get(p, default_allowed) for p in platforms)
    properties_by_platform = {
        platform: (waapi_utils.get_objects_properties(children, ['Inclusion'], platform=platform)
                   if children else {})
        for platform in platforms
    }
    for order, child in enumerate(children):
        if order >= global_disable_from:
            included_platforms = [
                platform for platform in platforms
                if bool((properties_by_platform[platform].get(child.id) or {}).get('Inclusion'))
            ]
            if not included_platforms:
                continue
            global_platforms = 0
            for platform in included_platforms:
                linked = common_utils.is_object_property_linked(child, 'Inclusion', platform)
                if linked is not True and not common_utils.link_object_property(
                        child, 'Inclusion', platform):
                    # 链接失败时退化为只关闭该平台，避免影响其它平台
                    if common_utils.set_object_inclusion_for_platform(child, False, platform):
                        changed += 1
                    else:
                        failed += 1
                    continue
                global_platforms += 1
            if global_platforms:
                if common_utils.set_object_inclusion(child, False):
                    changed += global_platforms
                else:
                    failed += global_platforms
            continue
        for platform in platforms:
            allowed = allowed_by_platform.get(platform, default_allowed)
            included = bool((properties_by_platform[platform].get(child.id) or {}).get('Inclusion'))
            target = order < allowed
            if included == target:
                continue
            if common_utils.set_object_inclusion_for_platform(child, target, platform):
                changed += 1
            else:
                failed += 1
    for platform in platforms:
        final_properties = (waapi_utils.get_objects_properties(children, ['Inclusion'], platform=platform)
                            if children else {})
        counts[platform] = sum(1 for child in children
                               if (final_properties.get(child.id) or {}).get('Inclusion'))
    return {'changed': changed, 'failed': failed, 'counts': counts,
            'children_count': len(children), 'skipped_count': len(skipped_names)}
