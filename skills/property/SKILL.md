---
name: property
description: 属性名不确定：先查离线 schema（search_property_schema），exact 没有就挑一个最接近的只试一次，不行就停。
keywords: ['属性', 'property', 'notes', '备注', 'volume', '音量', 'playmode', 'pitch', '音高']
---

## 属性名不确定时：先查离线 schema，只试一次

用户说的属性名经常和 Wwise 官方名不一样（例：「PlayMode」实际是 PlayMechanismStepOrContinuous）。

**这些都在「给用户出方案（弹窗）之前」完成**：方案轮（用户还没点「是」）就可以调用 `search_property_schema`
（它是只读的发现工具，方案轮即使没 load 过 property 分组也允许调用）。

1. **先查离线 schema**：`search_property_schema(query="PlayMode", type_name="RandomSequenceContainer")`
   （数据来自 objects/wwise_object_properties.py，不访问 Wwise；中文概念先翻成英文关键词再搜，如 音量→volume、循环→loop）。
   - 有 `exact` → 直接用 exact 的名字；
   - 没有 exact → 从返回的 `candidates` 里挑 **一个** 语义最接近的。
2. **把确定的属性名写进给用户的方案里**（「您应该：」的 WAQL 原文用这个属性名），然后弹窗确认。
3. 用户点「是」后，按方案**只执行一次** `gui_waql_query(waql=...)`。这一次没查到 / 报错 → **立即停止**，
   如实告诉用户「没找到 / 做不到」，可把候选名给他确认。不要再改属性名、改条件去查第二次，也不要换第二个、
   第三个名字去试 get_object_property；更不要用 dump_object_properties 导出全部属性来翻找。

- 反例（不要这样）：PlayMode → ContinuousMode → RandomOrSequence → PlayMechanismStepOrContinuous 连试好几个名字。
- 属性名大小写不敏感（schema 里全是小写，传 CamelCase 也行）。
- `get_object_property` 返回 `{"error": "类型 X 没有属性「Y」（离线 schema 判定…）"}` 时，说明这个类型确实没有这个名字：
  别再换名字试；要用候选就从 search_property_schema 里挑一个只试一次，还不行就放弃。
- 同一个概念不要连续试多个候选名。
- **回到方案之前就查好**：不要等用户点了「是」才去 search_property_schema —— 方案里的 WAQL 必须已经用查证后的
  正确属性名；用户点了「是」只该执行那一次。
