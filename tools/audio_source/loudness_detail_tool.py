"""响度调整明细窗口的无 Qt 数据层：链路构建 + 逐属性合计（GUI 与 MCP 共用）。"""
from __future__ import annotations

from enum import Enum

from libraries.utils.wwise import mixing_utils


class DetailChain(Enum):
    Object = "object"
    Bus = "bus"


# 对象类型文本：祖先链里可能存在 WAAPI 未返回类型的节点，直接读字典避免枚举转换抛异常
def get_type_text(node) -> str:
    return str((node.wwise_dict or {}).get("type", "") or "")


def build_chains(wwise_objects, chain: DetailChain) -> list:
    """按指定链路取每个引用对象的逐级增益明细。

    返回 [{'object', 'rows': [(node, values)...], 'nodes': [...], 'values': {id: dict}}]；
    没有数量属性的层级（WorkUnit / Folder 等）在 rows 里被过滤掉。
    """
    chains = []
    for wwise_object in wwise_objects:
        object_details, bus_details = mixing_utils.get_gain_details(wwise_object)
        details = object_details if chain == DetailChain.Object else bus_details
        rows = [(node, values) for node, values in details if values]
        chains.append({
            "object": wwise_object,
            "rows": rows,
            "nodes": [node for node, _values in rows],
            "values": {node.id: dict(values) for node, values in rows},
        })
    return chains


def total_of(values_list: list, name: str):
    """一组层级里某个属性的合计；都没有该属性时返回 None。"""
    present = [values.get(name) for values in values_list if values.get(name) is not None]
    return sum(present) if present else None


def chain_offset(chain: dict, node_values: dict) -> float:
    return sum(sum(node_values.get(node.id, {}).values()) for node in chain["nodes"])
