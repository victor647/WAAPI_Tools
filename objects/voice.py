from objects.wwise_profiler_object import WwiseProfilerObject


def _fmt_num(value) -> str:
    if isinstance(value, float):
        text = f"{value:.3f}".rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text
    return str(value)


class Voice(WwiseProfilerObject):
    """Voice：pipelineID 是主键；objectGUID / playTargetGUID 指向的 Wwise 对象是另外的 WwiseObject。
    ID 列是 pipelineID，值列是最终音量（未取得时为 Voice），说明列是 SoundObject 路径。

    该 Voice 还持有它所属的 Event / GameObject / Bus 对象引用（快照构建时填充），
    所以从一个 Event 或 Bus 出发，可以先拿到它关联的 Game Object，再从 Game Object 的 Voice 里
    筛选出属于该 Event / Bus 的 Voice。"""

    def __init__(self, raw: dict, final_volume=None, object_path: str = "", is_3d: bool = False):
        super().__init__({"id": raw.get("objectGUID", ""),
                          "name": raw.get("objectName", ""),
                          "path": ""})
        self.raw = raw
        self.final_volume = final_volume
        self.object_path = object_path
        # 3D / 2D：contributions 里能取到 AttenuationDistance 的距离即 3D，取不到算 2D
        self.is_3d = is_3d
        # 所属对象引用（WwiseProfilerObject 实例）
        self.events: list = []
        self.game_object = None
        self.buses: list = []

    @property
    def pipeline_id(self):
        return self.raw.get("pipelineID")

    @property
    def playing_id(self):
        return self.raw.get("playingID")

    @property
    def game_object_id(self):
        return self.raw.get("gameObjectID")

    @property
    def is_virtual(self) -> bool:
        return bool(self.raw.get("isVirtual"))

    def get_type(self) -> str:
        return "Voice"

    def get_id(self):
        return self.pipeline_id

    def get_value(self) -> str:
        space_tag = "3D" if self.is_3d else "2D"
        if isinstance(self.final_volume, (int, float)):
            return f"{space_tag} Volume={_fmt_num(self.final_volume)}"
        return space_tag

    def get_description(self) -> str:
        return f"Path={self.object_path}" if self.object_path else ""
