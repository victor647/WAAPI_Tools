from objects.wwise_profiler_object import WwiseProfilerObject


class BusItem(WwiseProfilerObject):
    """Bus：GUID 是 Wwise Bus 对象，pipelineID 是 Profiler 管线 ID。
    ID 列是 pipelineID，值列是 Voice N / Effect N。该 Bus 上的 Voice 由 voices 记录。"""

    def __init__(self, raw: dict):
        obj_dict = {"id": raw.get("objectGUID", ""), "name": raw.get("objectName", ""), "path": ""}
        super().__init__(obj_dict)
        self.raw = raw
        # 该 Bus 归属的 Voice 实例（快照构建时反查生成）
        self.voices: list = []

    @property
    def pipeline_id(self):
        return self.raw.get("pipelineID")

    def get_type(self) -> str:
        return "Bus"

    def get_id(self):
        return self.pipeline_id

    def get_value(self) -> str:
        return f"Voice {self.raw.get('voiceCount', 0)} / Effect {self.raw.get('effectCount', 0)}"

    def get_description(self) -> str:
        return f"Path={self.path}" if self.path else ""
