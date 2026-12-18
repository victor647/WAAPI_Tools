"""Wwise Profiler 门面：连接远程实例、抓包、按时间点取快照、查音量贡献链。

底层由 libraries.waapi_client.WAAPIClient 提供（ak.wwise.core.remote.* / ak.wwise.core.profiler.*）。
所有函数失败时返回对应类型的空值并记录错误日志，不抛异常。

注意：本模块不顶层 import waapi_client，避免单独导入时触发
waapi_client <-> project_utils <-> waapi_utils 的循环导入；首次调用时再解析客户端。
"""


def _client():
    # 单独导入本模块后首次调用时才取客户端；waapi_client 与 project_utils/waapi_utils 存在循环导入，
    # 主程序的加载顺序是先导入 waapi_utils，再导入 waapi_client。这里照同样的顺序解开。
    from libraries.utils.wwise import waapi_utils  # noqa: F401
    from libraries.waapi_client import WAAPIClient
    return WAAPIClient()


# region Remote
# 扫描本机或局域网内可连接的游戏实例
def get_available_consoles() -> list[dict]:
    return _client().get_available_consoles()


# 当前远程 Profiler 连接状态（isConnected / status / console）
def get_remote_connection_status() -> dict:
    return _client().get_remote_connection_status()


# 让 Wwise Authoring 主动连接远程游戏实例
def connect_remote(host: str, command_port: int = None,
                   notification_port: int = None, app_name: str = None) -> bool:
    return _client().connect_remote(host, command_port, notification_port, app_name)


# 断开远程 Profiler 连接
def disconnect_remote() -> bool:
    return _client().disconnect_remote()
# endregion Remote


# region Capture
def start_profiler_capture() -> bool:
    return _client().start_profiler_capture()


def stop_profiler_capture() -> bool:
    return _client().stop_profiler_capture()


# 当前 Profiler 光标时间（毫秒）；cursor 支持 "capture"（最新）/ "user"（用户选中）
def get_profiler_cursor_time(cursor: str = "capture") -> int:
    return _client().get_profiler_cursor_time(cursor)
# endregion Capture


# region Snapshot
# 指定时间点的 Voice 列表；time 为 "capture" / "user" / 毫秒整数；可按名称/管线ID/GameObjectID/GUID 本地过滤
def get_profiler_voices(time: str | int = "capture", fields: list[str] = None,
                        name: str = None, pipeline_id: int = None,
                        game_object_id: int = None, object_guid: str = None) -> list[dict]:
    return _client().get_profiler_voices(time, fields, name, pipeline_id, game_object_id, object_guid)


# 指定 Voice 的音量/滤波/衰减贡献链；voice_pipeline_id 可传单个 int 或 int 列表（列表时逐条查询后合并）
def get_profiler_voice_contributions(voice_pipeline_id, time: str | int = "capture") -> dict:
    return _client().get_profiler_voice_contributions(voice_pipeline_id, time)


# 指定时间点的 Bus 状态列表；name 按 objectName 精确匹配（不区分大小写）
def get_profiler_busses(time: str | int = "capture", fields: list[str] = None,
                        name: str = None) -> list[dict]:
    return _client().get_profiler_busses(time, fields, name)


# 指定时间点已注册的 Game Object 列表；name 按名称子串匹配（不区分大小写）
def get_profiler_game_objects(time: str | int = "capture", name: str = None) -> list[dict]:
    return _client().get_profiler_game_objects(time, name)


# 指定时间点的 RTPC 实时值列表；可按 name（不区分大小写）与 game_object_id 过滤
def get_profiler_rtpcs(time: str | int = "capture", name: str = None,
                       game_object_id: int = None) -> list[dict]:
    return _client().get_profiler_rtpcs(time, name, game_object_id)
# endregion Snapshot
