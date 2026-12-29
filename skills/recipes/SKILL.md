---
name: recipes
description: 常见需求的 toolchain 模板：SwitchContainer→VirtualFolder 改类型、音乐媒体大小统计等。
keywords: ['改名', '重命名', '改类型', '转类型', '拆文件夹', '拆分', '打散', '拆除', '播放事件', '音乐大小', '模板']
---

## 常见需求的 toolchain 模板

### 例 1：「我想把脚步声从 SwitchContainer 改成 VirtualFolder」

1. 定位「脚步声」根：`find_object_by_path(path="\\Actor-Mixer Hierarchy\\...\\脚步声")`，
   或用户已在 Wwise 选中时 `get_selected_objects` / `gui_get_wwise_selection`，或用 `gui_waql_query`。
2. 找子树里的 SwitchContainer：`get_descendants_of_type(object_ids=[根id], child_type="SwitchContainer")`
   —— 对应界面：「获取下级」+ 类型筛选 SwitchContainer。
3. 改成 VirtualFolder：对每个 id 调 `convert_to_type(object_id=..., target_type="Folder")`
   —— 对应主界面菜单「改变类型为 → VirtualFolder」（菜单 action `actConvertToVirtualFolder`；
   界面叫 VirtualFolder，内部类型名是 `Folder`）。

用户只是问「要怎么做」时：把上面三步写成中文操作指引即可，不要调用 convert_to_type 改工程。
要执行时：可先 `set_table_objects` / `select_objects_in_wwise` 定位对象，再按顺序调工具；
改类型会重建对象（id 变化），之后重新查询。

### 例 2：「我们所有的音乐加起来有多大」

「音乐」= Interactive Music Hierarchy 根节点下的所有音乐对象。根节点怎么取：

- 旧版 Wwise：路径 `\Interactive Music Hierarchy`，`find_object_by_path(path="\\Interactive Music Hierarchy")`；
- 2025+：音频与音乐统一在 `\Containers`，根是 `\Containers`（见「Wwise 2025+ 兼容」）；
- 不确定/找不到路径时：`gui_waql_query("from type workunit where workunittype = \"folder\" and parent = null")`
  找顶层节点，再挑出 Interactive Music Hierarchy / Containers。

toolchain（界面展示 + 数据结论）：

1. `set_table_objects(object_ids=[音乐根id])` → 主窗口表格变成这个根（行默认勾选）。
2. `gui_open_window(window="media_size")` → 打开「媒体资源大小统计」窗口（真窗口，不是后台默默跑）。
3. `gui_list_windows()` 确认窗口标题「媒体资源大小统计」。
4. `gui_inspect_window(window="媒体资源大小统计", keyword="btnAnalyze")` 确认「分析」按钮 →
   `gui_click(window="媒体资源大小统计", widget="btnAnalyze")`（等同帮用户点「分析」）。
5. 等窗口里结果表出现数据后 `gui_read_table(window="媒体资源大小统计", widget="tblMediaSize")`
   读结果（最后一行通常是「总计」）→ 告诉用户总大小。

如果用户只是要一个数值、不要求开窗口，可以直接 `media_size_stats(object_ids=[音乐根id])`；
用户说「把窗口调出来 / 帮我点分析」时按上面走 GUI。
