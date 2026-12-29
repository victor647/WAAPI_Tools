# 把 libraries/tool_registry.py 里的中立工具批量注册为 MCP tool：
# 与软件内 AI 助手、手动工具共享同一份「名称/描述/参数/handler」定义，避免各层重复实现。
from __future__ import annotations

from typing import Any

from libraries import tool_registry
from libraries.waapi_client import WAAPIClient
from data import user_config
from waapi_mcp.mcp_instance import mcp

# JSON schema 类型 -> python 注解（FastMCP 依据真实函数签名生成自己的 JSON schema）
_ANNOTATION_BY_TYPE = {
    "string": "str",
    "integer": "int",
    "number": "float",
    "boolean": "bool",
    "array": "list",
    "object": "dict",
}


def _annotation_for(prop: dict) -> str:
    type_name = prop.get("type")
    # 支持 JSON Schema 的联合类型（如 ["number", "string", "boolean"]）
    if isinstance(type_name, list):
        parts = []
        for item in type_name:
            annotation = _ANNOTATION_BY_TYPE.get(item)
            if annotation and annotation not in parts:
                parts.append(annotation)
        return " | ".join(parts) if parts else "object"
    if type_name == "array":
        items = prop.get("items") or {}
        inner = _annotation_for(items) if items else "object"
        return f"list[{inner}]"
    return _ANNOTATION_BY_TYPE.get(type_name, "object")


def _build_mcp_function(spec: tool_registry.ToolSpec):
    # 按注册表的 parameters 动态生成带类型注解的真实函数，供 FastMCP 推导工具 schema
    properties = spec.parameters.get("properties", {})
    required = set(spec.parameters.get("required") or [])
    # Python 要求必填参数在前、带默认值的在后
    required_defs = []
    optional_defs = []
    for name, prop in properties.items():
        annotation = _annotation_for(prop)
        if name in required:
            required_defs.append(f"{name}: {annotation}")
        else:
            optional_defs.append(f"{name}: {annotation} | None = None")
    signature = ", ".join(required_defs + optional_defs)
    namespace: dict[str, Any] = {
        "_handler": spec.handler,
        "WAAPIClient": WAAPIClient,
    }
    # 纯文件/注册表类工具不强制连接 Wwise（例如 get_guidelines）
    connect_line = "    WAAPIClient().connect()\n" if spec.needs_waapi else ""
    code = (
        f"def _tool({signature}):\n"
        "    _kwargs = {k: v for k, v in locals().items() if v is not None}\n"
        f"{connect_line}"
        "    return _handler(_kwargs)\n"
    )
    exec(code, namespace)
    fn = namespace["_tool"]
    fn.__name__ = spec.name
    fn.__doc__ = spec.description
    return fn


# —— 按对象类型分组懒加载（与 GUI AI 助手同一套 tool_registry 分组）——
# 启动只注册 core 分组（通用工具 + 元工具），其余分组等 load_tools(group=...) 时再动态 add_tool，
# 避免一次把 170+ 个工具的 schema 塞进每个会话的上下文。
_registered_tool_names: set[str] = set()


def _allowed_for_mcp(spec: tool_registry.ToolSpec) -> bool:
    return True


def _register_spec(spec: tool_registry.ToolSpec) -> bool:
    if spec.name in _registered_tool_names or not _allowed_for_mcp(spec):
        return False
    mcp.tool(name=spec.name, description=spec.description)(_build_mcp_function(spec))
    _registered_tool_names.add(spec.name)
    return True


def register_group(group: str) -> list[str]:
    # 把某个分组的工具动态加入当前 MCP 服务的工具表（已注册的跳过）
    names: list[str] = []
    for spec in tool_registry.grouped_tool_specs({group}):
        if spec.group != group:
            continue
        if _register_spec(spec):
            names.append(spec.name)
    return names


_original_load_tools_handler = tool_registry.get_tool("load_tools").handler


def _mcp_load_tools_sync(args: dict) -> dict:
    # 调原 load_tools 逻辑（记 _active_groups）后，把该组工具实际注册进 FastMCP
    result = _original_load_tools_handler(args)
    group = str(result.get("group") or "")
    if result.get("activated") and group:
        added = register_group(group)
        result["registered_in_mcp"] = added
        result["hint"] = (
            "这些工具已加入本 MCP 会话的工具列表，可直接调用；"
            "不确定参数时用 get_tool_schema / get_tool_examples。"
        )
    return result


async def _mcp_load_tools_tool(group: str) -> dict:
    # load_tools 的 MCP 版（async：注册完工具后给客户端发 tools/list_changed 通知）
    result = _mcp_load_tools_sync({"group": group})
    if result.get("activated"):
        try:
            from fastmcp.server.dependencies import get_context
            from mcp.types import ToolListChangedNotification
            ctx = get_context()
            await ctx.send_notification(ToolListChangedNotification())
        except Exception:
            # 通知发不出去也不影响：工具已注册，客户端下次 tools/list 能看到
            pass
    return result


def _register_initial_tools() -> None:
    # 常驻只有 core（通用对象读写 + get_guidelines / get_tool_schema / list_tool_groups / load_tools ...）
    for spec in tool_registry.grouped_tool_specs(set()):
        if spec.name == "load_tools":
            mcp.tool(name=spec.name, description=spec.description)(_mcp_load_tools_tool)
            _registered_tool_names.add(spec.name)
            continue
        _register_spec(spec)


_register_initial_tools()
