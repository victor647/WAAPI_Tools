# -*- mode: python ; coding: utf-8 -*-
"""WAAPI 工具集 GUI 打包 spec（onedir，产出 dist/WAAPI_Tools/，含 _internal）。

由 package_gui.py 调用：python -m PyInstaller packager/WAAPI_Tools_GUI.spec
spec 本身被 .gitignore 忽略，本文件是各打包机本地生成/维护的产物模板。
"""

import os
import sys

sys.path.insert(0, os.path.abspath(SPECPATH))

from PyInstaller.utils.hooks import collect_all

packager_dir = os.path.abspath(SPECPATH)
root = os.path.dirname(packager_dir)


def _safe_collect(name):
    try:
        datas, binaries, hiddenimports = collect_all(name)
        return datas, binaries, hiddenimports
    except Exception:
        return [], [], []


qt_material_datas, qt_material_binaries, qt_material_hidden = _safe_collect("qt_material")

# 运行时通过 path_utils.get_resource_path 读取的仓库资源（解压到 bundle 根目录）
datas = [
    (os.path.join(root, "material.css"), "."),
    (os.path.join(root, "ai_assistant_prompt.md"), "."),
    (os.path.join(root, "skills"), "skills"),
] + qt_material_datas
# 打包只带「默认值模板」，不要用仓库根目录的配置：
# 否则开发机上的临时设置（主题/窗口尺寸/AI 模型/工程规范调整）会变成新用户的默认值。
# 模板由 package_gui.py 在打包前调用 packager/default_configs.py 用代码默认值重新生成。
defaults_dir = os.path.join(packager_dir, "defaults")
for default_name in ("user_config.json", "ProjectConventions.json"):
    default_file = os.path.join(defaults_dir, default_name)
    if os.path.isfile(default_file):
        datas.append((default_file, "."))
    else:
        print(f"WARNING: 缺少默认配置模板 {default_file}，运行时将使用代码内置默认值")
# 应用图标：main.py 通过 path_utils.get_resource_path("icons/Icon.png") 设置窗口图标
icon_png_file = os.path.join(root, "icons", "Icon.png")
if os.path.isfile(icon_png_file):
    datas.append((icon_png_file, "icons"))
icon_ico_file = os.path.join(root, "icons", "Icon.ico")
binaries = qt_material_binaries
hiddenimports = qt_material_hidden

a = Analysis(
    [os.path.join(root, "main.py")],
    pathex=[root, packager_dir],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # GUI 使用 PySide6；排除本机可能同时安装的其它 Qt 绑定，避免 PyInstaller 报多绑定冲突
    # 同时排除 PyCharm 等 IDE 注入的辅助模块：sitecustomize 会被 PyInstaller 的 hook-site
    # 当作隐藏导入，从而顺着 sitecustomize → matplotlib、datalore.display → pandas 把
    # 几十 MB 无关的包（matplotlib / pandas / PIL / pytest）打进 _internal
    excludes=[
        "PyQt6",
        "PyQt5",
        "sitecustomize",
        "usercustomize",
        "datalore",
        "backend_interagg",
        "pydevd",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="WAAPI_Tools",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_ico_file if os.path.isfile(icon_ico_file) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="WAAPI_Tools",
)
