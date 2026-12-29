---
name: event
description: Event 是否播放声音：看直接子对象 Action 的 ActionType（1=Play），不看 Target 类型 / 后代是否 AudioFileSource。
keywords: ['event', '事件', 'action', 'actiontype', '播放声音', '播放']
---

## Event 是否播放声音：看 Action 的 ActionType，不看 Target

- Wwise 的 Event 子对象是 **Action**（Wwise type 名 `Action`）；Action 有属性 `ActionType`
  （**1 = Play**、2 = Stop、…）和引用 `Target`。
- 「这个 Event 播不播放声音」= 它的直接 children 里有没有 `ActionType = 1`（Play）的 Action。
  **不要**用它的 Target 是什么类型 / 后代有没有 AudioFileSource 来判断（容器 Target 也有音频源；
  Stop/SetState 等非 Play 动作的 Target 也可能有 AudioFileSource）。
- 没有 Play Action 的 Event（用户问「不播放任何声音的 Event」就是这种）：
  `from type Event where children.where(type = "Action" and @ActionType = 1).count() = 0`
  有 Play Action 的用 `> 0`。
- 也可以先 `get_children(object_ids=[...], recursive=false)` 拿 Event 的 Action，再读每个 Action 的
  `ActionType`（1=Play）判断——「有哪些 Play 动作的 Action」可用
  `find_objects_by_property(object_ids=[Event ids], property_name="ActionType", op="==", value=1, child_type="Action")`。
- 反例（不要这样推理/写查询）：`from type Event where descendants.where(type = "AudioFileSource").count() = 0`
  —— 这判的是「后代有没有音频源」，不是「有没有 Play 动作」。
- `get_event_targets` 返回**所有** Action（含 Stop/SetState…）的 Target，不筛 ActionType；要判断是否播放
  请自己看 ActionType = 1。
