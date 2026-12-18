from objects.wwise_profiler_object import WwiseProfilerObject


def _fmt_num(value) -> str:
    if isinstance(value, float):
        text = f"{value:.3f}".rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text
    return str(value)


class RtpcItem(WwiseProfilerObject):
    """RTPC（GameParameter）。根节点 ID 列留空，值列是 GameObject N 或全局值。
    该 RTPC 对象身上挂着哪些 Game Object（及其当前值）由 game_object_values 记录。

    get_value(go_id) 传入 GameObject ID 时返回该 RTPC 在该 GO 上的值时：
    作为其他对象（GameObject）的引用子节点展示时，值列直接用同一个接口。"""

    def __init__(self, wwise_dict: dict | None = None, value_text: str = ""):
        super().__init__(wwise_dict)
        self.value_text = value_text
        # 每个 key 是 gameObjectId，value 是该 GO 上的取值列表
        self.game_object_values: dict[int, list[float]] = {}
        # 该 RTPC 对象上的 Game Object 引用（GameObject 实例）
        self.game_objects: list = []

    def get_type(self) -> str:
        return "RTPC"

    def get_id(self, go_id=None):
        return ""

    def get_value(self, go_id=None) -> str:
        if go_id is not None:
            values = self.game_object_values.get(int(go_id), [])
            return _fmt_num(values[-1]) if values else ""
        return self.value_text

    def get_description(self) -> str:
        return f"Path={self.path}" if self.path else ""
