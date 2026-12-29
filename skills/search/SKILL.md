---
name: search
description: 查找：按类型查找子对象走「高级查找」窗口；表格为空/全工程查找用 gui_waql_query 等全工程工具。
keywords: ['查找', '搜索', '找出', '找到', '高级查找', '子对象', '全工程', '表格为空', '所有对象']
---

## 按类型查找子对象：走「高级查找」窗口

需求像「找出表格对象下所有 RandomContainer / Sound / Event」时，界面上的正确做法是「高级查找」窗口里的
「查找特定类型的子对象」，**不要**用「查找下级（递归）+ 类型筛选」去凑（那样会先把全部子级放进表格）：

1. `gui_open_window(window="advanced_find")` 打开「高级查找」窗口。
2. `gui_set_field(window="高级查找", widget="cbbFindChildType", value=["RandomSequenceContainer"])`
   —— `cbbFindChildType` 是复选下拉（MultiSelectCombo），value 传**类型名数组**；要保留原对象可再
   `gui_set_field(window="高级查找", widget="cbxKeepSelf", value=True)`。
   类型名必须是 `WwiseObjectType` 枚举名：随机容器是 **RandomSequenceContainer**（没有 RandomContainer）。
   不确定时可 `gui_inspect_window(window="高级查找", keyword="cbbFindChildType")` 看 options / checked_options。
3. `gui_click(window="高级查找", widget="btnFindChildType")` —— 窗口自动关闭，主表格直接变成「指定类型的子对象」。

补充：
- `gui_set_filter` 只是对**当前表格已有行**做筛选，不会重新查找子对象；它的 object_type 也要 WwiseObjectType
  枚举名（写错会返回错误并列出可选值）。
- 用户只要数据结论（不要求看表格）时，可直接
  `get_descendants_of_type(object_ids=["@table"], child_type="RandomSequenceContainer")`；要把结果放进表格用
  `set_table_objects(object_ids=[...])`。大结果被 offload 时 result_file 是分页的，不能把一页当全部。
- 做 gui 操作后要核对结果：`gui_read_table` 返回里看 **`visible_rows`**（当前筛选后可见行数）与 `rows`；
  `total_rows` 是全部行数（筛选前）。确认后再向用户汇报「表格已显示 N 个」；没确认不要声称完成。
  gui_read_table 会等异步填表结束再返回；返回 `visible_rows` 已是筛选后口径，不要再用 gui_inspect_window 到处找控件文本去验证。
- 主窗口对象表：`gui_read_table(window="MainWindow", widget="tblWwiseObjects", limit=...)`（QTableView）。

## 表格为空 & 全工程查找

表格可能是空的（0 个对象），这不代表不能处理。涉及整工程的问题（如「整个工程里 notes 不为空的对象」）
直接用**全工程工具**（不需要表格对象）：

- `gui_waql_query(waql="…")`：**WAQL 查找请用这个入口** —— 等同「高级查找」窗口里的 WAQL 输入框 +「执行 WAQL 查找」按钮：
  整工程范围，命中对象会直接显示/替换在主窗口表格（并清掉旧筛选），返回 count 和前 30 个对象。
  例：`gui_waql_query(waql='from type Sound where @Notes != ""')` —— 把 Sound 换成关心的类型
  （`Event` / `MusicSegment` / `AudioFileSource` … 可分别查）。完整列表用
  `gui_read_table(window="MainWindow", widget="tblWwiseObjects")` 读。
- `find_all_objects_by_type(obj_type)` / `find_all_objects_by_name(obj_name, exact_match)`：全工程按类型/名称查（数据工具，不填表）。
- 注意：`get_children` / `get_descendants_of_type` / `find_objects_by_property` 都要根对象（子树范围），
  表格为空时没有根，**别**用它们（会失败或只能拿 @table 空集）；改用上面的全工程工具。
- `[ "@table" ]` 为空时不要瞎用；没有表格对象也能回答 / 出方案。
- 要把全工程查找结果放进表格核对：优先 `gui_waql_query`（自带填表）；数据工具拿到 id 列表后用 `set_table_objects(object_ids=[...])`。
- 后端的 `waql_query` 只用于外部 MCP / 纯数据返回：它返回 items 但**不会**把结果放进主表格。GUI AI 助手做 WAQL 查找一律用 `gui_waql_query`。
