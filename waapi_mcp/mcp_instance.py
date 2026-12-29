# FastMCP 单例：由 registry_mcp_tools 按 libraries/tool_registry.py 注册全部 tool
# 新环境使用独立 fastmcp 包（from fastmcp import FastMCP）；
# 旧环境（mcp SDK <2.0）仍可用 mcp.server.fastmcp，保留兜底导入。
try:
    from fastmcp import FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP

_MCP_INSTRUCTIONS = (
    "这是 Wwise WAAPI 工具集的 MCP 服务。开始前先调用 get_guidelines 读常驻指南与技能索引；"
    "再根据用户需求用 match_skills(query=用户原话) 或 list_skills → load_skill(name) 加载相关专题技能"
    "（waql / search / property / event / recipes / tool-map / compat），技能里写了正确的 toolchain 组织方式、"
    "WAQL 写法和常见坑，先读技能再动手。工具分组默认只暴露 core，需要其他分组时用 load_tools(group=...)，"
    "它也会顺带返回同名技能正文。"
)

mcp = FastMCP("Wwise WAAPI", instructions=_MCP_INSTRUCTIONS)
