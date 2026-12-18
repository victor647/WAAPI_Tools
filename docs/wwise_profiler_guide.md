# 通过 Wwise Profiler 诊断音频问题（外部工具参考）

本文件给外部音频 bug 修复工具做参考，说明如何用 `waapi_tools` 的 Profiler 能力完成：
**主动连接 Profiler → 抓快照 → 查某个 Event 是否在播 → 播放则取它的音量贡献链分析「为什么听不见」**。

对应代码位置：

- 高层封装（推荐外部工具直接用这个）：`libraries/utils/wwise/profiler_utils.py`
- Event → 播放目标：`libraries/utils/wwise/event_utils.py` 的 `get_event_targets`（MCP 工具名 `get_event_targets`）
- 底层 WAAPI 客户端（如果外部工具不走 Python 包，可直接调 WAAPI）：`libraries/waapi_client.py` 中 `WAAPIClient` 的 `*_remote` / `*_profiler_*` 方法
- 本文所有步骤都已在 Wwise 2023.1.19 + 远程 Messiah Engine 实例上实测验证。

> **端口**：默认 WAAPI 为 `ws://127.0.0.1:8080/waapi`。Wwise 侧可改用其他端口，外部工具应先确认。
> **前提**：Wwise Authoring 已启动、WAAPI 已开启；目标游戏使用开启了通信的 Wwise 构建（Sound Engine 的 Profiler/Communication 未禁用）。

---

## 第 1 步：主动连接 Profiler

### 1.1 直接知道目标机器

```python
from libraries.utils.wwise import profiler_utils

ok = profiler_utils.connect_remote(host="10.219.160.31", command_port=55259)
# 可选参数：notification_port、app_name
```

底层 WAAPI：`ak.wwise.core.remote.connect`，参数 `{"host": "...", "commandPort": 55259, "notificationPort": ..., "appName": "..."}`。

### 1.2 不知道目标时先扫描

```python
consoles = profiler_utils.get_available_consoles()
# [{"name": "GIH-D-28740", "host": "10.219.160.31", "platform": "Windows",
#   "appName": "Messiah Engine", "commandPort": 55259, "notificationPort": ..., "customPlatform": "Windows"}, ...]

console = consoles[0]
profiler_utils.connect_remote(
    host=console["host"],
    command_port=console.get("commandPort"),
    notification_port=console.get("notificationPort"),
    app_name=console.get("appName"),
)
```

### 1.3 确认已连接

```python
status = profiler_utils.get_remote_connection_status()
# {"isConnected": True,
#  "status": "Connected to GIH-D-28740 (Windows - 10.219.160.31) Messiah Engine",
#  "console": {"name": "GIH-D-28740", "host": "10.219.160.31", "platform": "Windows",
#              "appName": "Messiah Engine", "customPlatform": "Windows"}}
```

- `isConnected` 为 `True` 才继续。
- 断开：`profiler_utils.disconnect_remote()`（`ak.wwise.core.remote.disconnect`）。
- ⚠️ 实测 `getConnectionStatus` 在 Wwise 处于某些状态（刚启动 / WAAPI 正忙 / Profiler 刚断开）时可能长时间挂起不返回；
  外部工具需要**自行加超时/重试**，不要无限等。

---

## 第 2 步：在某一时刻抓取快照

### 2.1 快照时间点 `time` 的含义

所有 Profiler 查询（voices / busses / rtpcs / game_objects / contributions）都带一个 `time` 参数：

| 值 | 含义 |
|---|---|
| `"capture"`（默认） | 抓包缓冲区里**最新时间点**（Profiler 正在录制、光标在最右端） |
| `"user"` | 用户在 Wwise Profiler 界面里手动选中的时间点 |
| 整数（毫秒） | 绝对时间点，来自 `get_profiler_cursor_time` 的返回值 |

想「抓当前最新」就传 `"capture"`（或不传）。传其他值会被 WAAPI schema 拒绝。

### 2.2 取 Voice 快照

```python
fields = [
    "pipelineID", "playingID", "soundID",
    "objectGUID", "objectName",                    # 实际发声的叶子对象（Sound / RandomContainer 等）
    "playTargetGUID", "playTargetID", "playTargetName",  # 播放目标（Event 的 Action Target）
    "gameObjectID", "gameObjectName",
    "isVirtual", "isStarted", "baseVolume", "priority",
]
voices = profiler_utils.get_profiler_voices(time="capture", fields=fields)
```

实测一条 Voice 的返回：

```json
{
  "objectName": "Island",
  "pipelineID": 145,
  "gameObjectID": 1,
  "playingID": 66,
  "soundID": 569111251,
  "priority": 30,
  "playTargetGUID": "{84A8AF4A-9AAB-4C69-8E6F-F777662F5CD8}",
  "playTargetID": 47103041,
  "baseVolume": -110.9854507446289,
  "isStarted": true,
  "isVirtual": true,
  "objectGUID": "{E33C51B6-D798-47D9-A53D-B4AE9E09204C}",
  "gameObjectName": "Global2D",
  "playTargetName": "AMB_Pad_Open_World_General"
}
```

**关键点**：
- **必须显式在 `fields` 里带上 `playTargetGUID` / `playTargetName`**。WAAPI 默认只返回 `pipelineID`/`objectGUID`/`gameObjectID` 三个字段。
- `pipelineID` 就是后面 `getVoiceContributions` 要的 `voicePipelineID`。
- `isVirtual=true`：该 Voice 已被虚拟化（听不见，但逻辑上仍在播放）。是否算「正在播放」由业务决定。
- 同一 `playTargetGUID` 可能对应**多条** Voice（不同 Game Object，或同一目标的多个 Sound）。

### 2.3 其他可选快照

```python
busses       = profiler_utils.get_profiler_busses(time="capture", fields=["objectName","volume","voiceCount","downstreamGain","depth"])
game_objects = profiler_utils.get_profiler_game_objects(time="capture")   # id / name / registerTime / unregisterTime
rtpcs        = profiler_utils.get_profiler_rtpcs(time="capture", name="avg_speed", game_object_id=1)
```

---

## 第 3 步：把 Event 解析成它「播放的目标」

**`getVoices` 返回里没有 Event 名/GUID**。行里的 `playTargetGUID` / `playTargetName` 是
**Event 里 Play Action 的 Target 对象**，不是 Event 本身。所以要先从 Event 拿到 target：

```python
from libraries.utils.wwise import event_utils, profiler_utils, waapi_utils
from objects.wwise_object import WwiseObjectType

# 3a. 按名字找到 Event 对象
candidates = waapi_utils.find_all_objects_by_name("Play_AMB_Pad_Open_World_General")
event = next(o for o in candidates if o.type == WwiseObjectType.Event)

# 也可以走 WAQL（底层 WAAPI）：
#   ak.wwise.core.object.get  waql = '$ from type Event where name = "Play_AMB_Pad_Open_World_General"'
#   返回 {"return": [{"id": "{EC796633-...}", "name": "...", "type": "Event", "path": "..."}]}

# 3b. 取 Event 的 Action Target（一个 Event 可能有多个 Action / 多个 Target）
targets = event_utils.get_event_targets(event)
# → [WwiseObject(id="{84A8AF4A-9AAB-4C69-8E6F-F777662F5CD8}", name="AMB_Pad_Open_World_General", type=SwitchContainer)]
```

- MCP 工具名是 **`get_event_targets`**（参数 `object_id` = Event 的 GUID），不是 `get_event_target`。
- 实测：Event `Play_AMB_Pad_Open_World_General` 唯一 Action 的 `Target` =
  `{84A8AF4A-9AAB-4C69-8E6F-F777662F5CD8}`，名字 `AMB_Pad_Open_World_General`，**类型是 SwitchContainer**。
- target 可能是 SwitchContainer / MusicSwitchContainer / Sound 等任意被 Event 播放的对象，**不保证是 Event**。

---

## 第 4 步：在快照中匹配「正在播放该 Event 的 Voice」

```python
target_ids   = {str(t.id).upper() for t in targets}
target_names = {t.name for t in targets}

hits = [
    v for v in voices
    if str(v.get("playTargetGUID", "")).upper() in target_ids
    or v.get("playTargetName") in target_names     # 名字精确匹配，作为兜底
]

playing = bool(hits)
```

- **优先用 GUID 精确匹配**（`target.id` vs `playTargetGUID`），名字匹配只做兜底（不怕重名、改名）。
- 命中的 `hits` 是 Voice 列表，`hits[i]["pipelineID"]` 即下一歩要查贡献链的 ID。
- Game Object 信息就在 Voice 行里（`gameObjectID` / `gameObjectName`）；需要 `registerTime`/`unregisterTime` 时再拿 id 去 `get_profiler_game_objects()` 里找。
- 若只要「真实发声」不看虚拟化：过滤掉 `isVirtual == True` 的项。

---

## 第 5 步：查询音量贡献链，分析「为什么听不见」

```python
for v in hits:
    contrib = profiler_utils.get_profiler_voice_contributions(
        voice_pipeline_id=v["pipelineID"], time="capture")
    # 或者一次传列表：get_profiler_voice_contributions([hits[0]["pipelineID"], hits[1]["pipelineID"]])
```

返回结构（实测）：

```json
{
  "volume": -881.647,
  "LPF": 50.0,
  "HPF": 0.0,
  "objects": [
    {"name": "Master Audio Bus", "volume": -99.0, "LPF": 0.0, "HPF": 0.0, "children": [],
     "parameters": [
        {"value": -99.0, "propertyType": "Volume", "driverValue": null, "driver": "Events", "reason": "Events"},
        {"value": 0.0, "propertyType": "BusVolume", "driverValue": 100.0, "driver": "{28953563-...}", "reason": "RTPC"}
     ]},
    {"name": "Ambiences", "volume": -12.03, "LPF": 0.0, "HPF": 0.0,
     "parameters": [
        {"value": 0.0, "propertyType": "Volume", "driverValue": "{651BB15D-...}", "driver": "{A1BBAAC5-...}", "reason": "State"},
        {"value": 50.0, "propertyType": "LPF", "driverValue": "{4684C0F8-...}", "driver": "{7E795450-...}", "reason": "State"}
     ]},
    {"name": "ATN_AMB_Common_EXT_OBJ_BBQ", "volume": -764.6, "children": [...],
     "parameters": [{"value": -764.6, "propertyType": "OutputBusVolume",
                     "driverValue": 19.37, "driver": "AttenuationDistance", "reason": "AttenuationDistance"}]},
    ...
  ]
}
```

**怎么读**：

| 字段 | 含义 |
|---|---|
| `volume`（顶层） | 该 Voice 最终音量（dB） |
| `LPF` / `HPF`（顶层） | 最终滤波值 |
| `objects[]` | 链路上的每一层（Master Audio Bus → SFX → Ambiences → … → 声源；`children` 里有衰减/监听器层） |
| `objects[].volume` | 该层的局部增益（dB） |
| `objects[].parameters[].reason` | 驱动来源：`Events` / `RTPC` / `State` / `Switch` / `AttenuationDistance` / `SoundBankValue` / … |
| `parameters[].propertyType` | 被驱动的属性：`Volume` / `BusVolume` / `OutputBusVolume` / `LPF` / `HPF` / `MakeUpGain` / … |
| `parameters[].value` | 该项计算出的值 |
| `parameters[].driverValue` | 驱动输入（RTPC 当前值 / State 驱动值 / 距离等） |
| `parameters[].driver` | 驱动源（RTPC/State/事件 GUID，或 `AttenuationDistance` 等字符串） |

**判断「听不见」的常见原因**：
1. 总 `volume` 极低（如 -880 dB）→ 逐层看哪层贡献了极大负值；实测该 Voice 的 -764.6 dB 来自
   `AttenuationDistance`（`OutputBusVolume`），即**距离衰减**把声音压没了。
2. 某层 `parameters` 里 `reason: "State"` 驱动 `Volume` 为较大负值 / `LPF` 很大。
3. `reason: "RTPC"` 的 `driverValue` 异常（可以再用 `get_profiler_rtpcs(name=...)` 核对当前值）。
4. `isVirtual=true`（被虚拟化）→ 不是音量问题，而是被引擎移出真实发声列表。
5. `isStarted` 为 `false` → Voice 尚未真正开始。

---

## 完整流程（伪代码）

```python
VOICE_FIELDS = [
    "pipelineID", "playingID", "soundID",
    "objectGUID", "objectName",
    "playTargetGUID", "playTargetID", "playTargetName",
    "gameObjectID", "gameObjectName",
    "isVirtual", "isStarted", "baseVolume", "priority",
]

def diagnose_event(event_name, time="capture", include_virtual=True):
    if not profiler_utils.get_remote_connection_status().get("isConnected"):
        return {"playing": False, "error": "Profiler 未连接"}

    voices = profiler_utils.get_profiler_voices(time=time, fields=VOICE_FIELDS)
    events = [o for o in waapi_utils.find_all_objects_by_name(event_name)
              if o.type == WwiseObjectType.Event]
    if not events:
        return {"playing": False, "error": f"找不到 Event: {event_name}"}

    targets = event_utils.get_event_targets(events[0])
    t_ids = {str(t.id).upper() for t in targets}
    t_names = {t.name for t in targets}
    hits = [v for v in voices
            if str(v.get("playTargetGUID", "")).upper() in t_ids
            or v.get("playTargetName") in t_names]
    if not include_virtual:
        hits = [v for v in hits if not v.get("isVirtual")]

    return {
        "playing": bool(hits),
        "targets": [{"id": t.id, "name": t.name, "type": str(t.type)} for t in targets],
        "voices": hits,
        "game_objects": [{"id": v.get("gameObjectID"), "name": v.get("gameObjectName")} for v in hits],
        "contributions": {
            v["pipelineID"]: profiler_utils.get_profiler_voice_contributions(v["pipelineID"], time)
            for v in hits
        },
    }
```

---

## 直接用 WAAPI（不走 Python 包）时的调用对照

| 步骤 | WAAPI 方法 | 关键参数 |
|---|---|---|
| 扫描实例 | `ak.wwise.core.remote.getAvailableConsoles` | — |
| 连接 | `ak.wwise.core.remote.connect` | `host`、`commandPort`、`notificationPort`（可选）、`appName`（可选） |
| 查询连接状态 | `ak.wwise.core.remote.getConnectionStatus` | — |
| 断开 | `ak.wwise.core.remote.disconnect` | — |
| 开始/停止抓包 | `ak.wwise.core.profiler.startCapture` / `stopCapture` | — |
| 光标时间 | `ak.wwise.core.profiler.getCursorTime` | `cursor`: `"capture"`/`"user"` |
| Voice 快照 | `ak.wwise.core.profiler.getVoices` | `time`、`options.return=[字段...]` |
| 贡献链 | `ak.wwise.core.profiler.getVoiceContributions` | `voicePipelineID`、`time` |
| Bus 快照 | `ak.wwise.core.profiler.getBusses` | `time`、`options.return=[字段...]` |
| Game Object | `ak.wwise.core.profiler.getGameObjects` | `time` |
| RTPC 值 | `ak.wwise.core.profiler.getRTPCs` | `time` |
| Event → 目标 | `ak.wwise.core.object.get`（WAQL）或先查 Action 的 `Target` 引用 | Event 的 id / name |

> **注意**：`getVoices` / `getBusses` 必须通过 `options.return` 指定字段才会返回完整内容（默认只有 3 个）；
> `getRTPCs` / `getGameObjects` 不接受 `options`。

---

## 已实测确认的「不存在」与限制

- `ak.wwise.core.profiler.getStates` / `getSwitches`：**不存在**（实测 `invalid_procedure_uri`）。
  State/Switch 的当前选中值不能通过 WAAPI 读取，只能从贡献链的 `reason: "State"/"Switch"` 间接看到它驱动的值。
- `ak.wwise.core.profiler.getEvents` / `getPlayingEvents`：**不存在**（同上）。只能按「Event → target → Voice」查。
- `getRTPCs` 不接受 `options` 也不接受 `gameObjectId` 过滤（schema `additionalProperties: false`），过滤只能在本地做。
- WAAPI 的 WebSocket 握手在 Wwise 刚启动 / 正忙 / 某些 Profiler 状态下可能超时（端口在但不应答），需要等待或重启 Wwise。
- 一个 Voice 不是「一个音效对象」：同一对象/同一 playTarget 可能有多条 Voice（多 Game Object、或同目标多次播放）。
