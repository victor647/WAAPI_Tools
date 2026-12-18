from objects.wwise_profiler_object import WwiseProfilerObject


class Event(WwiseProfilerObject):
    """AudioEvent：GUID 是 Wwise Event 对象；path 来自反查结果。
    根节点（Event tab）：ID 列显示事件实例的 playingID（多个实例时显示 Multiple），值列是 GameObject N。
    引用节点（Voice tab 的 AudioEvent 行）：传入 voice 时 ID 列是该 Voice 的 playingID，值列是该 Event 名。
    该 Event 身上挂着哪些 Game Object（及各 GO 上的 Voice）由 game_object_voices 记录。"""

    def __init__(self, wwise_dict: dict | None = None, playing_ids=None, game_object_count: int = 0):
        super().__init__(wwise_dict)
        self.playing_ids = list(playing_ids or [])
        self.game_object_count = game_object_count
        # gameObjectId -> [Voice]（此 Event 在该 GO 上播放的 Voice 实例）
        self.game_object_voices: dict[int, list] = {}

    def get_type(self) -> str:
        return "Event"

    def get_id(self, voice=None):
        if voice is not None:
            # 作为 Voice 的引用节点：ID 列显示该 Voice 的 playingID
            playing_id = getattr(voice, "playing_id", None)
            return playing_id if playing_id is not None else ""
        if len(self.playing_ids) == 1:
            return self.playing_ids[0]
        return "Multiple" if self.playing_ids else ""

    def get_value(self, voice=None) -> str:
        if voice is not None:
            # 作为 Voice 的引用节点：值列显示 Event 名
            return self.name or ""
        return f"GameObject {self.game_object_count}"

    def get_description(self) -> str:
        return f"Path={self.path}" if self.path else ""
