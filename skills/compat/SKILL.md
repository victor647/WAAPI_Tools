---
name: compat
description: Wwise 2025+ 兼容：\Containers / \Busses 路径、PropertyContainer、顶层目录查询。
keywords: ['2025', '2026', '版本', 'propertycontainer', 'actormixer', 'containers']
---

## Wwise 2025+ 兼容

- 物理根目录：2025 起音频与音乐统一在 `\Containers`，总线在 `\Busses`；旧版本才是
  `\Actor-Mixer Hierarchy` / `\Interactive Music Hierarchy` / `\Master-Mixer Hierarchy`。
  `\Events`、`\Conversion Settings`、`\Game Parameters` 未变。
- 对象类型：2026 起 `ActorMixer` 改名为 `PropertyContainer`。工具会自动按工程版本映射，
  但描述对象类型时优先说 PropertyContainer。
- 不要猜路径：需要顶层目录时用
  `gui_waql_query("from type workunit where workunittype = \"folder\" and parent = null")`。
