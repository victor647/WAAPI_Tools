---
name: waql
description: WAQL 查询：语法、源/变换、列表函数、返回表达式、属性访问与常见坑；WAQL 查找走 gui_waql_query。
keywords: ['waql', 'where', 'select', 'orderby', 'distinct', 'from type', '查询', '查找', '搜索', '找出', '找到', '过滤', '筛选']
---

## WAQL 速查（gui_waql_query / waql_query）

WAQL 字符串直接交给 Wwise 官方引擎解析（我们不做二次解析），所以支持的能力 = 你装的 Wwise 版本的能力。
官方 UI 里查询以 `$` 开头，**waql 参数里不写 `$`**。完整参考：Wwise 文档 WAQL Reference。

**AI 助手的 WAQL 查找走 GUI 入口**：`gui_waql_query(waql="…")` = 主界面「高级查找」窗口的 WAQL 区域
（输入框 pteWaplQuery → 按钮 btnWaplQuery「执行 WAQL 查找」），整工程查询，命中对象直接显示到主表格
（替换当前表格并清旧筛选），返回 count + 前 30 个对象。后端的 `waql_query` 只在外部 MCP / 纯数据场景用，
它返回 items 但**不会**填表。用户手动操作：主界面点「高级查找」→ 在「WAQL 查询」输入框填语句 → 点「执行 WAQL 查找」。

**方案里必须给用户完整 WAQL 原文**：用「在【WAQL 查询】输入框填写：<完整 WAQL>」的写法，读起来能直接复制执行；
不要把 WAQL 改写成中文描述（如「按…筛选…的查询语句」）。用户问 WAQL 相关问题，通常就是因为自己不会写。

- 结构：`from …`（可省略）+ 逗号分隔的多个 transforms。
  - 源：`from type X`（可多类型：`from type RandomSequenceContainer, SwitchContainer`）、
    `from object "路径/GUID/Event:Name"`、`from search "词"`、`from query "查询编辑器查询"`、`from project`；
    **省略 from（或 from project）= 整个工程所有对象**（如 `where notes != ""`）。
  - 变换：`where …`、`select …`、`orderby … [reverse]`、`distinct`、`skip N`、`take N`，可链式多个：
    `from type Event select children where @ActionType = 1 select target`。
- select 对象表达式：`this`（当前对象；descendants/ancestors 默认不含自己）、`parent`、`children`、`descendants`、
  `ancestors`、`referencesTo`、`owner`、`workunit`、`activeSource`、`@属性` 等（可再点号：`select parent.@Attenuation`）。
- 比较：`=`（字符串不区分大小写）`!=` `<` `<=` `>` `>=`、`:`（词匹配，支持 `*` 通配）、`= /正则/`；
  逻辑 `and` / `or` / `!` / `()`；可用 `null` 判断（`where @UserAuxSend0 != null`）。
- 列表函数：`count()` / `count(cond)`、`any()` / `any(cond)`、`all(cond)`、`first(...)`、`last(...)`、
  `take(N)`、`skip(N)`、`at(N)`、`where(cond)`，可点号串联（如 `children.where(type = "Sound").count()`）。
- 属性访问：`@PropertyName` 原始值、`PropertyName` 有效值（考虑 override）、`@@PropertyName` 用于与内置访问器重名；不区分大小写。
- 返回表达式（return_fields）：`OutputBus.name as bus`、`@RTPC.{propertyName, controlInput} as rtpcs`、
  `[this, ancestors].name`、`Markers.{time, label}` 等；通过 options.return 发送（我们会自动再加 id/name/type/path）。
- 可选参数：`platform` / `language`（对应官方 options.platform / options.language，传名称或 GUID）。
- 坑：WAQL 没有算术运算；字符串只能用双引号；`from type` 走索引，比 `where type = ...` 快；
  `distinct` 可能改变顺序（要固定顺序时把 orderby 放在 distinct 后）；`orderby` / `distinct` 需要与输入序列同样大的内存。
- 性能：大工程别动辄 `from project where …` 全量扫；能用 `from type` 就用。
