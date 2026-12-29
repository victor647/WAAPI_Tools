"""把 MCP 工具 schema 导出为 JSON。

内容就是 libraries/tool_registry.py 注册的全部工具定义：name / description / parameters(输入 JSON Schema) /
output_schema / group / mutating / needs_waapi / examples / reference。

仓库根目录的 mcp_tools_schema.json 是源文件（用本模块生成：python -m waapi_mcp.schema_export --out mcp_tools_schema.json）。
package_mcp.py 打包时把它复制到 dist/WaapiMCP/（与 WaapiMCP.exe 同级）；publish_merged.py 再复制到发布目录。
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

# 与 WaapiMCP.exe 同级的目标文件名
SCHEMA_FILE_NAME = "mcp_tools_schema.json"
SCHEMA_FORMAT = "waapi_tools_mcp_tool_schemas"
SCHEMA_FORMAT_VERSION = 1


def build_mcp_tool_schemas(software_version: str = "") -> dict:
    """从注册表生成 schema 字典（不写文件）。"""
    from libraries import tool_registry

    specs = tool_registry.list_tools()
    tools = []
    group_counts: dict[str, int] = {}
    for spec in specs:
        group_counts[spec.group] = group_counts.get(spec.group, 0) + 1
        tools.append({
            "name": spec.name,
            "description": spec.description,
            "group": spec.group,
            "mutating": bool(spec.mutating),
            "needs_waapi": bool(spec.needs_waapi),
            "parameters": spec.parameters,
            "output_schema": spec.output_schema,
            "examples": [dict(example) for example in spec.examples],
            "reference": spec.reference,
        })
    try:
        from globals.version import get_software_version
        software_version = software_version or get_software_version()
    except Exception:  # noqa: BLE001
        pass
    return {
        "format": SCHEMA_FORMAT,
        "format_version": SCHEMA_FORMAT_VERSION,
        "software_version": software_version,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "tool_count": len(tools),
        "group_counts": dict(sorted(group_counts.items())),
        "tools": tools,
        "notes": [
            "parameters 是工具输入的 JSON Schema（OpenAI function-calling / MCP inputSchema 同源）。",
        ],
    }


def export_mcp_tool_schemas(output_path: str | Path, software_version: str = "") -> dict:
    """生成 schema JSON 并写到 output_path，返回写入的 payload。"""
    payload = build_mcp_tool_schemas(software_version=software_version)
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="导出全部 MCP 工具 schema 为 JSON")
    parser.add_argument("--out", default=SCHEMA_FILE_NAME, help=f"输出文件路径（默认 ./{SCHEMA_FILE_NAME}）")
    parser.add_argument("--version", default="", help="可选的 software_version 覆盖值")
    args = parser.parse_args()
    payload = export_mcp_tool_schemas(args.out, software_version=args.version)
    print(f"已导出 {payload['tool_count']} 个 MCP 工具 schema -> {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
