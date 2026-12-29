#!/usr/bin/env python3
"""仅构建 MCP：产出 ``packager/dist/WaapiMCP/``（独立 ``_internal``）。

使用 ``WaapiMCP_standalone.spec`` + ``bundle_helpers.py``。与 ``package_gui.py`` 分别运行后，
用 ``publish_merged.py`` 合并拷贝到发布目录。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

_PACKAGER_DIR = Path(__file__).resolve().parent
ROOT = _PACKAGER_DIR.parent
SPEC = _PACKAGER_DIR / "WaapiMCP_standalone.spec"
DISTPATH = _PACKAGER_DIR / "dist"
WORKDIR = _PACKAGER_DIR / "build" / "mcp"

sys.path.insert(0, str(_PACKAGER_DIR))
from build_meta import prepare_build  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="PyInstaller：仅 MCP（WaapiMCP.exe）")
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help="不传入 --clean（默认每次清理 PyInstaller 缓存）",
    )
    args = parser.parse_args()

    if not SPEC.is_file():
        print(f"未找到 spec: {SPEC}", file=sys.stderr)
        return 1
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("未安装 PyInstaller：pip install pyinstaller", file=sys.stderr)
        return 1

    meta = prepare_build()
    print(f"候选构建版本：{meta['version']}（版本号将在 publish_merged 成功发布时递增）", flush=True)

    DISTPATH.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        str(SPEC),
        "--noconfirm",
        "--distpath",
        str(DISTPATH),
        "--workpath",
        str(WORKDIR),
    ]
    if not args.no_clean:
        cmd.append("--clean")
    print(f"\n>>> {' '.join(cmd)}\n", flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)
    out = DISTPATH / "WaapiMCP"
    _copy_mcp_schema(out)
    print("\nDone.", flush=True)
    print(f"  产出: {out}", flush=True)
    return 0


def _copy_mcp_schema(out_dir: Path) -> Path:
    # 仓库根目录的 mcp_tools_schema.json 是唯一源文件（用 python -m waapi_mcp.schema_export 生成）；
    # 打包时原样复制到 exe 同级，publish_merged.py 再复制到发布目录
    import shutil

    schema_src = ROOT / "mcp_tools_schema.json"
    if not schema_src.is_file():
        raise FileNotFoundError(
            f"未找到 MCP 工具 schema 源文件：{schema_src}\n"
            "请先在仓库根目录运行：python -m waapi_mcp.schema_export --out mcp_tools_schema.json"
        )
    dst = out_dir / schema_src.name
    shutil.copy2(schema_src, dst)
    print(f"已复制 MCP 工具 schema: {schema_src} -> {dst}", flush=True)
    return dst


if __name__ == "__main__":
    raise SystemExit(main())
