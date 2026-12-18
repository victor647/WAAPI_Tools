from objects.wwise_object import WwiseObject


class WwiseProfilerObject(WwiseObject):
    """Profiler 快照对象的基类（与工程里的 WwiseObject 区分开）：
    继承 WwiseObject 的 id/name/path/type，再附加快照维度的属性。
    每个对象在快照里只有一份实例，各 tab 视图只是把这些实例按不同关系重新排列。

    对象之间的关系（如 GameObject 身上有哪些 RTPC/Switch/Voice）存在对象自己的属性里；
    作为根节点展示时展开这些关系（attributes），作为其他对象的引用节点展示时只显示基础列。"""

    def __init__(self, wwise_dict: dict | None = None):
        super().__init__(wwise_dict or {})
        # 该对象上挂着的子对象（例如 GameObject.voices / GameObject.rtpcs / GameObject.switches）
        self.attached: dict[str, list] = {}

    # 以下接口由子类按 Profiler 里的语义覆盖；基类默认：type = Wwise 对象类型名，
    # id = 对象 GUID，value = 对象名，description = 工程路径（Path=...）
    def get_type(self) -> str:
        try:
            if self.type is None:
                return ""
            return getattr(self.type, "name", str(self.type))
        except Exception:
            return ""

    def get_id(self):
        return self.id or ""

    def get_value(self) -> str:
        return self.name or ""

    def get_description(self) -> str:
        return f"Path={self.path}" if self.path else ""
