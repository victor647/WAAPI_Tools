from objects.wwise_profiler_object import WwiseProfilerObject


def _fmt_num(value) -> str:
    if isinstance(value, float):
        text = f"{value:.3f}".rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text
    return str(value)


class SwitchItem(WwiseProfilerObject):
    """SwitchGroup（Switch 名对应 Wwise SwitchGroup 对象的 GUID）。
    根节点 ID 列留空（只有开关值才显示整型 id），值列是 GameObject N 或 SwitchValue 名。
    该 SwitchGroup 身上挂着哪些 Game Object（及其取值）由 game_object_values 记录。

    get_id(go_id) / get_value(go_id) 传入 GameObject ID 时返回该 GO 上的整型取值 /
    SwitchValue 名，供引用子节点展示时直接走同一接口。"""

    def __init__(self, wwise_dict: dict | None = None, values: list[float] | None = None,
                 value_text: str = ""):
        super().__init__(wwise_dict)
        self.values = list(values or [])
        self.value_text = value_text
        # 每个 key 是 gameObjectId，value 是该 GO 上的整型取值列表
        self.game_object_values: dict[int, list[float]] = {}
        # 该 SwitchGroup 对象上的 Game Object 引用（GameObject 实例）
        self.game_objects: list = []
        # SwitchValue 名称换算回调：由窗口在构建快照时设置（需要访问 Wwise SwitchGroup 子项）
        self.value_name_resolver = None

    def get_type(self) -> str:
        return "Switch"

    def get_id(self, go_id=None):
        if go_id is None:
            # SwitchGroup 根节点的 ID 列留空；整型取值只在它的开关值行里显示
            return ""
        values = self.game_object_values.get(int(go_id), [])
        val = values[-1] if values else None
        return str(int(val)) if isinstance(val, (int, float)) else ""

    def get_value(self, go_id=None) -> str:
        if go_id is None:
            return self.value_text
        values = self.game_object_values.get(int(go_id), [])
        val = values[-1] if values else None
        if self.value_name_resolver is not None:
            return self.value_name_resolver(self.id, val)
        return _fmt_num(val) if val is not None else ""

    def get_description(self) -> str:
        return f"Path={self.path}" if self.path else ""
