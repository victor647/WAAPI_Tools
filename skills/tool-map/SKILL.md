---
name: tool-map
description: 常用工具（意图 → 工具）速查表。
keywords: ['用哪个工具', '用什么工具', '意图', '工具速查']
---

## 常用工具（意图 → 工具）

| 意图 | 工具 |
| --- | --- |
| 对象详情 / 备注 / 启用状态 | get_objects_info |
| 子级全部类型（可 `recursive=true`、`limit=0` 不限量） | get_children |
| 指定类型的后代（Sound / Event / AudioFileSource…） | get_descendants_of_type |
| 谁引用了它 | get_object_references（include_event_flag=true 时每个对象附 referenced_by_event、总计 referenced_by_event_count） |
| 按属性筛选（如 Volume ≠ 0） | find_objects_by_property |
| 属性名不确定 / 用户给的属性和 Wwise 实际名不一致 | search_property_schema(query=..., type_name=...)（离线 schema）→ 有 exact 用 exact；否则从候选里挑一个只试一次 |
| 计数 / 分组 / 多步统计（含求和、平均） | count_tool_items / group_tool_items / aggregate_tool_chain |
| 音频源路径 / 音频资源体积 | get_audio_sources（relative_path / language）/ media_size_stats |
| 按音频时长自动分配转码（长短音效分开转码） | auto_compression_plan（出方案，只读）→ 用户确认 → auto_compression_apply（改工程） |
| 改名 | rename_object（单个指定新名字）/ rename_objects_by_rule（rule=lower/title/upper/acronym/remove_prefix/remove_suffix/short/full） |
| 备注 / 启用 / 颜色 | set_object_notes / set_object_inclusion / auto_update_notes_and_colors |
| 结构（父级 / 类型 / 拆文件夹 / Play 事件） | create_parent / convert_to_type / split_underscore_to_folder / create_play_event |
| 拆除 / 打散容器（子级上移一层 + 删除容器） | break_container |
| 只去掉一层父级、保留容器本身 | replace_parent |
| 把容器子节点拆成独立 Event | create_play_event（传 `like_object_id`=原容器，Event 才与原有 Event 同层级） |
| 删除 | delete_object（软件会按修改策略弹窗确认） |
| 把结果发送到表格（默认替换，`append=true` 追加） | set_table_objects |
| 窗口里有哪些控件 / 按钮叫什么 | gui_list_windows → gui_inspect_window |
| 点窗口里的「分析」等按钮 | gui_click（widget=objectName，如 btnAnalyze） |
| 设置窗口里的输入框 / 勾选 / 下拉 / 数值 | gui_set_field |
| 读窗口里结果表的行（如统计结果/总计） | gui_read_table（widget=表格 objectName，如 tblMediaSize） |
| 找出某类型的所有子对象并显示到表格（如所有随机容器） | gui_open_window("advanced_find") → gui_set_field(window="高级查找", widget="cbbFindChildType", value=[类型名数组]) → gui_click(window="高级查找", widget="btnFindChildType") |
| 读主窗口对象表（筛选后看 visible_rows） | gui_read_table(window="MainWindow", widget="tblWwiseObjects") |
| 关闭工具窗口 / 对话框 | gui_close_window |
| 分页读大结果 / 大结果分组 | read_result_file / group_result_file |
| 任意 WAQL 查询并显示到表格（高级查找的 WAQL 入口） | gui_waql_query(waql=...)（不写 $ 前缀） |
| 全工程查找（按属性 / notes 等，不需要表格对象） | gui_waql_query（如 `from type Sound where @Notes != ""`）/ find_all_objects_by_type / find_all_objects_by_name |
| 工具发现 / 加载专业分组 | list_tool_groups → load_tools；参数不确定用 get_tool_examples / get_tool_schema / get_tool_reference |

多个候选都沾边时取语义最接近的一个；不确定就先 `get_objects_info` 或向用户确认。
