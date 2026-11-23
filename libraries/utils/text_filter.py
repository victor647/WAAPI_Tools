from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class TextFilterSegment:
    text: str
    exclude: bool = False
    exact: bool = False


# 全工程统一的文本筛选：分号分隔多个条件，所有包含条件都需命中。
# 前缀 - 表示排除，前缀 = 表示全字匹配（完整值或路径节点）。
class TextFilter:

    def __init__(self, expression: str, case_sensitive: bool = False):
        self.case_sensitive = case_sensitive
        self.segments = self._parse(expression or "")

    @property
    def is_empty(self) -> bool:
        return not self.segments

    def matches(self, values: Iterable[str] | str) -> bool:
        if self.is_empty:
            return True
        if isinstance(values, str):
            values = [values]
        normalized_values = [
            self._normalize(str(value)) for value in values
        ]
        for segment in self.segments:
            matched = self._segment_matches(
                normalized_values,
                segment.text,
                segment.exact,
            )
            if segment.exclude:
                if matched:
                    return False
            elif not matched:
                return False
        return True

    def matches_text(self, text: str) -> bool:
        return self.matches([text])

    def _parse(self, expression: str) -> tuple[TextFilterSegment, ...]:
        segments: list[TextFilterSegment] = []
        for raw_segment in expression.split(";"):
            text = raw_segment.strip()
            if not text:
                continue
            exclude = text.startswith("-")
            if exclude:
                text = text[1:].strip()
            exact = text.startswith("=")
            if exact:
                text = text[1:].strip()
            if not text:
                continue
            segments.append(TextFilterSegment(
                text=self._normalize(text),
                exclude=exclude,
                exact=exact,
            ))
        return tuple(segments)

    def _normalize(self, text: str) -> str:
        return text if self.case_sensitive else text.casefold()

    @staticmethod
    def _segment_matches(
        values: list[str],
        text: str,
        exact: bool,
    ) -> bool:
        if not exact:
            return any(text in value for value in values)
        for value in values:
            if value == text:
                return True
            path_nodes = value.replace("\\", "/").split("/")
            if any(node == text for node in path_nodes):
                return True
        return False
