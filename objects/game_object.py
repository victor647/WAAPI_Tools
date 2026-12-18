from objects.wwise_profiler_object import WwiseProfilerObject


def _fmt_num(value) -> str:
    if isinstance(value, float):
        text = f"{value:.3f}".rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text
    return str(value)


def _format_ms(ms) -> str:
    if not isinstance(ms, (int, float)):
        return str(ms)
    total = int(ms)
    hours, rem = divmod(total, 3600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


class GameObject(WwiseProfilerObject):
    """Game Object：id 是整数 ID（非 GUID），registerTime / distance 是快照属性。
    说明列是 RegisterTime（有 distance 时再拼 Distance）。"""

    def __init__(self, wwise_dict: dict | None = None, register_time=None, distance=None):
        super().__init__(wwise_dict)
        self.register_time = register_time
        self.distance = distance
        # 该 Game Object 上挂着的对象（快照构建时填充，同一批 WwiseProfilerObject 实例）
        self.voices: list = []
        self.rtpcs: list = []
        self.switches: list = []

    @property
    def type(self):
        return None

    @property
    def id(self):
        return (self.wwise_dict or {}).get("id")

    def get_type(self) -> str:
        return "GameObject"

    def get_id(self):
        return self.id

    def get_value(self) -> str:
        return ""

    def get_description(self) -> str:
        parts = [f"RegisterTime={_format_ms(self.register_time) if self.register_time is not None else 'None'}"]
        if self.distance is not None:
            parts.append(f"Distance={_fmt_num(self.distance)}")
        return "  ".join(parts)
