import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from libraries.utils.wwise import wem_utils
from libraries.utils.text_filter import TextFilter


@dataclass
class DuplicateMediaFile:
    packed_path: str
    soundbank_names: list[str] = field(default_factory=list)
    size_bytes: int | None = None
    duration_seconds: float | None = None
    codec: str = ""
    sample_rate: int | None = None

    @property
    def wem_id(self) -> str:
        value = self.packed_path.replace("\\", "/")
        if value.casefold().startswith("media/"):
            value = value[len("media/"):]
        if value.casefold().endswith(".wem"):
            value = value[:-len(".wem")]
        return value


# 一个原始音频路径对应多个打包 wem 的查重结果
@dataclass
class DuplicateMediaGroup:
    original_path: str
    files: list[DuplicateMediaFile] = field(default_factory=list)

    @property
    def event_names(self) -> list[str]:
        names = []
        for file_info in self.files:
            for name in file_info.soundbank_names:
                if name and name not in names:
                    names.append(name)
        return names


@dataclass
class SoundBankInfoResult:
    platform: str = ""
    project_root: str = ""
    source_files_root: str = ""
    soundbanks_root: str = ""
    soundbank_count: int = 0
    media_file_count: int = 0
    unique_original_count: int = 0
    duplicate_total_size_bytes: int = 0
    duplicate_extra_size_bytes: int = 0
    missing_duplicate_size_count: int = 0
    duplicate_groups: list[DuplicateMediaGroup] = field(default_factory=list)

    @property
    def duplicate_original_count(self) -> int:
        return len(self.duplicate_groups)

    @property
    def duplicate_wem_count(self) -> int:
        return sum(len(group.files) for group in self.duplicate_groups)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(element: ET.Element, child_name: str) -> str:
    for child in element:
        if _local_name(child.tag) == child_name:
            return (child.text or "").strip()
    return ""


def _path_key(path: str) -> str:
    return path.replace("\\", "/").strip().casefold()


def _source_relative_keys(path_key: str) -> list[str]:
    text = path_key.strip().lstrip("/")
    parts = text.split("/")
    lower_parts = [part.casefold() for part in parts]
    if "originals" in lower_parts:
        originals_index = lower_parts.index("originals")
        text = "/".join(parts[originals_index + 1:])
        parts = text.split("/")
        lower_parts = [part.casefold() for part in parts]

    keys = [text] if text else []
    if lower_parts and lower_parts[0] == "sfx":
        keys.append("/".join(parts[1:]))
    elif lower_parts and lower_parts[0] == "voices" and len(parts) >= 3:
        keys.append("/".join(parts[2:]))
    return [key for key in keys if key]


def _append_unique(values: list[str], value: str) -> None:
    if value and value not in values:
        values.append(value)


# 快速统计 SoundBank 起始节点，供解析进度条使用；不解析 XML 内容
def count_soundbanks(xml_path: str | Path) -> int:
    path = Path(xml_path)
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")
    count = 0
    prefix = b"<SoundBank"
    with path.open("rb") as file:
        for line in file:
            stripped = line.lstrip()
            if not stripped.startswith(prefix):
                continue
            next_char = stripped[len(prefix):len(prefix) + 1]
            if next_char in (b" ", b"\t", b">", b"/", b"\r", b"\n"):
                count += 1
    return count


# 只读 XML 根节点的 Platform，用于自动匹配 SoundBanksInfo.xml 与当前平台
def read_soundbanks_info_platform(xml_path: str | Path) -> str:
    try:
        for _event, element in ET.iterparse(str(xml_path), events=("start",)):
            if _local_name(element.tag) == "SoundBanksInfo":
                return element.get("Platform") or element.get("BasePlatform") or ""
            return ""
    except (ET.ParseError, OSError):
        return ""


def _resolve_soundbanks_root(xml_dir: Path, root_text: str) -> Path:
    if not root_text:
        return xml_dir
    root = Path(root_text)
    return root if root.is_absolute() else (xml_dir / root).resolve()


# 流式读取 SoundBanksInfo.xml，按原始音频路径汇总所有出现过的打包 wem（Wwise 工具）
def find_duplicate_media(
    xml_path: str | Path,
    progress_callback: Callable[[int], None] | None = None,
) -> SoundBankInfoResult:
    path = Path(xml_path)
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")

    result = SoundBankInfoResult()
    # 原始路径 key -> 展示用原始路径
    original_paths: dict[str, str] = {}
    # 原始路径 key -> 打包路径 key -> 打包文件信息
    packed_files: dict[str, dict[str, DuplicateMediaFile]] = {}
    project_root_text = ""
    source_files_root_text = ""
    soundbanks_root_text = ""

    try:
        context = ET.iterparse(str(path), events=("start", "end"))
        for event, element in context:
            local_name = _local_name(element.tag)
            if event == "start" and local_name == "SoundBanksInfo":
                result.platform = element.get("Platform") or element.get("BasePlatform") or ""
                continue
            if event == "end" and local_name == "SoundBanksRoot":
                soundbanks_root_text = (element.text or "").strip()
                continue
            if event == "end" and local_name == "ProjectRoot":
                project_root_text = (element.text or "").strip()
                continue
            if event == "end" and local_name == "SourceFilesRoot":
                source_files_root_text = (element.text or "").strip()
                continue
            if event != "end" or local_name != "SoundBank":
                continue

            result.soundbank_count += 1
            if progress_callback is not None and result.soundbank_count % 500 == 0:
                progress_callback(result.soundbank_count)
            soundbank_name = _child_text(element, "ShortName")
            media_element = None
            for child in element:
                if _local_name(child.tag) == "Media":
                    media_element = child
                    break
            if media_element is not None:
                for file_element in media_element:
                    if _local_name(file_element.tag) != "File":
                        continue
                    # 本地化样本在不同语言下天然对应不同 wem，不纳入同源查重
                    language = file_element.get("Language") or element.get("Language") or "SFX"
                    if language.casefold() != "sfx":
                        continue
                    original_path = _child_text(file_element, "ShortName")
                    packed_path = _child_text(file_element, "Path")
                    if not original_path or not packed_path:
                        continue
                    result.media_file_count += 1

                    original_key = _path_key(original_path)
                    packed_key = _path_key(packed_path)
                    original_paths.setdefault(original_key, original_path)
                    file_info = packed_files.setdefault(original_key, {}).setdefault(
                        packed_key, DuplicateMediaFile(packed_path=packed_path)
                    )
                    _append_unique(file_info.soundbank_names, soundbank_name)
            element.clear()
    except ET.ParseError as exc:
        raise ValueError(f"SoundBanksInfo.xml 解析失败：{exc}") from exc

    if progress_callback is not None:
        progress_callback(result.soundbank_count)
    result.unique_original_count = len(original_paths)
    for original_key, files_by_path in packed_files.items():
        if len(files_by_path) <= 1:
            continue
        result.duplicate_groups.append(
            DuplicateMediaGroup(
                original_path=original_paths[original_key],
                files=list(files_by_path.values()),
            )
        )
    result.duplicate_groups.sort(key=lambda group: group.original_path.casefold())
    soundbanks_root = _resolve_soundbanks_root(path.parent, soundbanks_root_text)
    result.soundbanks_root = str(soundbanks_root)
    if project_root_text:
        result.project_root = str(_resolve_soundbanks_root(path.parent, project_root_text))
    if source_files_root_text:
        result.source_files_root = str(_resolve_soundbanks_root(path.parent, source_files_root_text))
    return result


# 只读取重复组里的 wem 头和大小，用于统计重复总量、时长和额外包体体积
def fill_duplicate_sizes(
    result: SoundBankInfoResult,
    xml_path: str | Path,
    progress_callback: Callable[[int, int], None] | None = None,
) -> None:
    xml_dir = Path(xml_path).parent
    roots = [Path(result.soundbanks_root)] if result.soundbanks_root else []
    roots.append(xml_dir)
    info_cache: dict[str, wem_utils.WemInfo] = {}
    total = sum(len(group.files) for group in result.duplicate_groups)
    processed = 0
    if progress_callback is not None:
        progress_callback(0, total)
    total_size = 0
    extra_size = 0
    missing_count = 0
    for group in result.duplicate_groups:
        group_sizes = []
        for file_info in group.files:
            cache_key = _path_key(file_info.packed_path)
            if cache_key not in info_cache:
                info_cache[cache_key] = wem_utils.read_wem_info(
                    _resolve_wem_path(file_info.packed_path, roots)
                )
            info = info_cache[cache_key]
            file_info.size_bytes = info.size_bytes
            file_info.duration_seconds = info.duration_seconds
            file_info.codec = info.codec
            file_info.sample_rate = info.sample_rate
            processed += 1
            if progress_callback is not None:
                progress_callback(processed, total)
            if info.size_bytes is None:
                missing_count += 1
            else:
                group_sizes.append(info.size_bytes)
        if group_sizes:
            group_total = sum(group_sizes)
            total_size += group_total
            extra_size += max(0, group_total - min(group_sizes))
    result.duplicate_total_size_bytes = total_size
    result.duplicate_extra_size_bytes = extra_size
    result.missing_duplicate_size_count = missing_count


def _resolve_wem_path(packed_path: str, roots: list[Path]) -> Path:
    relative_path = Path(packed_path)
    for root in roots:
        candidate = root / relative_path
        if candidate.is_file():
            return candidate
    return roots[0] / relative_path if roots else relative_path


@dataclass
class SoundBankInfoMediaEntry:
    original_path: str
    wem_id: str
    packed_path: str
    cache_path: str
    language: str
    streaming: bool
    location: str


@dataclass
class EventMediaFile:
    media_id: str = ""
    original_path: str = ""
    packed_path: str = ""
    cache_path: str = ""
    language: str = ""
    streaming: bool = False
    location: str = ""
    size_bytes: int | None = None


@dataclass
class EventMediaEntry:
    event_name: str
    event_id: str = ""
    bank_path: str = ""
    language: str = ""
    media_files: list[EventMediaFile] = field(default_factory=list)

    @property
    def media_count(self) -> int:
        return len(self.media_files)

    @property
    def total_size_bytes(self) -> int:
        return sum(
            media_file.size_bytes
            for media_file in self.media_files
            if media_file.size_bytes is not None
        )

    @property
    def missing_size_count(self) -> int:
        return sum(
            1
            for media_file in self.media_files
            if media_file.size_bytes is None
        )


@dataclass
class EventMediaResult:
    platform: str = ""
    project_root: str = ""
    source_files_root: str = ""
    soundbanks_root: str = ""
    external_sources_output_root: str = ""
    soundbank_count: int = 0
    media_file_count: int = 0
    missing_size_count: int = 0
    events: list[EventMediaEntry] = field(default_factory=list)


# 读取自动定义的 Event Bank，统计每个 Event 引用的媒体数量与合计大小。
# 筛选条件按 Event 名称做不区分大小写的包含匹配，在解析阶段直接跳过不匹配的 Bank。
def find_event_media(
    xml_path: str | Path,
    name_filter: str = "",
    progress_callback: Callable[[int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> EventMediaResult:
    path = Path(xml_path)
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在：{path}")

    result = EventMediaResult()
    project_root_text = ""
    source_files_root_text = ""
    soundbanks_root_text = ""
    external_sources_output_root_text = ""
    text_filter = TextFilter(name_filter)
    processed = 0

    try:
        context = ET.iterparse(str(path), events=("start", "end"))
        for event, element in context:
            local_name = _local_name(element.tag)
            if event == "start":
                if local_name == "SoundBanksInfo":
                    result.platform = (
                        element.get("Platform") or element.get("BasePlatform") or ""
                    )
                continue

            if local_name == "ProjectRoot":
                project_root_text = (element.text or "").strip()
                continue
            if local_name == "SourceFilesRoot":
                source_files_root_text = (element.text or "").strip()
                continue
            if local_name == "SoundBanksRoot":
                soundbanks_root_text = (element.text or "").strip()
                continue
            if local_name == "ExternalSourcesOutputRoot":
                external_sources_output_root_text = (element.text or "").strip()
                continue
            if local_name != "SoundBank":
                continue

            processed += 1
            if cancel_check is not None and cancel_check():
                raise InterruptedError
            if progress_callback is not None and processed % 100 == 0:
                progress_callback(processed)

            # 只统计自动定义的 Event Bank；User/Bus 等自定义 Bank 排除
            bank_type = (element.get("Type") or "").strip().casefold()
            if bank_type != "event":
                element.clear()
                continue

            result.soundbank_count += 1
            event_name = _child_text(element, "ShortName")
            if not event_name:
                event_name = _child_text(element, "ObjectPath").rsplit("\\", 1)[-1]
            if not text_filter.matches_text(event_name):
                element.clear()
                continue

            media_files: list[EventMediaFile] = []
            seen_media: set[str] = set()
            media_element = None
            for child in element:
                if _local_name(child.tag) == "Media":
                    media_element = child
                    break
            if media_element is not None:
                for file_element in media_element:
                    if _local_name(file_element.tag) != "File":
                        continue
                    media_id = file_element.get("Id") or ""
                    original_path = _child_text(file_element, "ShortName")
                    packed_path = _child_text(file_element, "Path")
                    cache_path = _child_text(file_element, "CachePath")
                    if not media_id and not packed_path and not cache_path:
                        continue
                    media_key = (
                        media_id.casefold()
                        if media_id else _path_key(packed_path or cache_path)
                    )
                    if media_key in seen_media:
                        continue
                    seen_media.add(media_key)
                    location = file_element.get("Location") or ""
                    media_files.append(EventMediaFile(
                        media_id=media_id,
                        original_path=original_path,
                        packed_path=packed_path,
                        cache_path=cache_path,
                        language=file_element.get("Language") or "",
                        streaming=(
                            (file_element.get("Streaming") or "").casefold() == "true"
                            or location.casefold() == "streaming"
                        ),
                        location=location,
                    ))

            result.events.append(EventMediaEntry(
                event_name=event_name,
                event_id=element.get("Id") or "",
                bank_path=_child_text(element, "Path"),
                language=element.get("Language") or "",
                media_files=media_files,
            ))
            result.media_file_count += len(media_files)
            element.clear()
    except ET.ParseError as exc:
        raise ValueError(f"SoundBanksInfo.xml 解析失败：{exc}") from exc

    if progress_callback is not None:
        progress_callback(processed)
    soundbanks_root = _resolve_soundbanks_root(path.parent, soundbanks_root_text)
    result.soundbanks_root = str(soundbanks_root)
    if project_root_text:
        result.project_root = str(
            _resolve_soundbanks_root(path.parent, project_root_text)
        )
    if source_files_root_text:
        result.source_files_root = str(
            _resolve_soundbanks_root(path.parent, source_files_root_text)
        )
    if external_sources_output_root_text:
        result.external_sources_output_root = str(
            _resolve_soundbanks_root(
                path.parent, external_sources_output_root_text
            )
        )
    result.events.sort(key=lambda entry: entry.event_name.casefold())
    return result


# 为 Event 引用的媒体补全实际文件大小；只 stat 文件，不读取 wem 头
def fill_event_media_sizes(
    result: EventMediaResult,
    xml_path: str | Path,
    progress_callback: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> None:
    xml_dir = Path(xml_path).parent
    project_root = Path(result.project_root) if result.project_root else None
    source_files_root = (
        Path(result.source_files_root) if result.source_files_root else None
    )
    external_output_root = (
        Path(result.external_sources_output_root)
        if result.external_sources_output_root else None
    )
    soundbanks_root = (
        Path(result.soundbanks_root) if result.soundbanks_root else xml_dir
    )
    platform = result.platform
    size_cache: dict[str, int | None] = {}
    total = result.media_file_count
    processed = 0
    missing = 0
    if progress_callback is not None:
        progress_callback(0, total)

    for entry in result.events:
        for media_file in entry.media_files:
            if cancel_check is not None and cancel_check():
                raise InterruptedError
            resolved = _resolve_event_media_path(
                media_file,
                xml_dir,
                soundbanks_root,
                project_root,
                source_files_root,
                external_output_root,
                platform,
            )
            size = None
            if resolved is not None:
                cache_key = str(resolved).casefold()
                if cache_key not in size_cache:
                    try:
                        size_cache[cache_key] = resolved.stat().st_size
                    except OSError:
                        size_cache[cache_key] = None
                size = size_cache[cache_key]
            media_file.size_bytes = size
            if size is None:
                missing += 1
            processed += 1
            if progress_callback is not None and processed % 100 == 0:
                progress_callback(processed, total)

    if progress_callback is not None:
        progress_callback(processed, total)
    result.missing_size_count = missing


def _resolve_event_media_path(
    media_file: EventMediaFile,
    xml_dir: Path,
    soundbanks_root: Path,
    project_root: Path | None,
    source_files_root: Path | None,
    external_output_root: Path | None,
    platform: str,
) -> Path | None:
    for value, is_cache in (
        (media_file.packed_path, False),
        (media_file.cache_path, True),
    ):
        if not value:
            continue
        for candidate in _event_media_candidates(
            value,
            is_cache,
            xml_dir,
            soundbanks_root,
            project_root,
            source_files_root,
            external_output_root,
            platform,
        ):
            if candidate.is_file():
                return candidate
    return None


def _event_media_candidates(
    value: str,
    is_cache: bool,
    xml_dir: Path,
    soundbanks_root: Path,
    project_root: Path | None,
    source_files_root: Path | None,
    external_output_root: Path | None,
    platform: str,
) -> list[Path]:
    path = Path(value)
    if path.is_absolute():
        return [path]

    candidates: list[Path] = []
    if is_cache:
        if source_files_root is not None:
            candidates.append(source_files_root / path)
        if project_root is not None and platform:
            candidates.append(project_root / ".cache" / platform / path)
    else:
        if platform and xml_dir.name.casefold() == "sounds":
            candidates.append(
                xml_dir.parent / "ExtraSounds" / platform / path
            )
        candidates.extend([soundbanks_root / path, xml_dir / path])
        if external_output_root is not None:
            candidates.append(external_output_root / path)
        if project_root is not None and platform:
            candidates.append(
                project_root / "GeneratedSoundBanks" / platform / path
            )
    if is_cache and project_root is not None:
        candidates.append(project_root / path)
    return list(dict.fromkeys(candidates))


# SoundBanksInfo.xml 不记录 wem 字节大小，只记录打包路径/CachePath。
# 这里建立“原始音频路径 -> 打包 wem”索引，按需 stat 实际文件，供本地未生成 Bank 时补大小。
class SoundBankInfoSizeIndex:

    def __init__(self, xml_path: str | Path, project_root: str | Path = "", platform: str = ""):
        self.xml_path = Path(xml_path)
        self.xml_dir = self.xml_path.parent
        self.project_root = Path(project_root) if project_root else None
        self.platform = platform
        self.platform_name = ""
        self.base_platform_name = ""
        self.xml_project_root: Path | None = None
        self.soundbanks_root = self.xml_dir
        self.source_files_root: Path | None = None
        self.entries_by_original: dict[str, list[SoundBankInfoMediaEntry]] = {}
        self.entry_count = 0
        self._size_cache: dict[str, int | None] = {}
        self._parse()

    def _parse(self):
        project_root_text = ""
        source_files_root_text = ""
        soundbanks_root_text = ""
        media_depth = 0
        seen_entries: set[tuple] = set()
        try:
            context = ET.iterparse(str(self.xml_path), events=("start", "end"))
            for event, element in context:
                local_name = _local_name(element.tag)
                if event == "start":
                    if local_name == "SoundBanksInfo":
                        self.platform_name = (
                            element.get("Platform") or element.get("BasePlatform") or ""
                        )
                        self.base_platform_name = element.get("BasePlatform") or ""
                    elif local_name == "Media":
                        media_depth += 1
                    continue

                if local_name == "Media":
                    media_depth = max(0, media_depth - 1)
                    element.clear()
                elif local_name == "ProjectRoot":
                    project_root_text = (element.text or "").strip()
                elif local_name == "SourceFilesRoot":
                    source_files_root_text = (element.text or "").strip()
                elif local_name == "SoundBanksRoot":
                    soundbanks_root_text = (element.text or "").strip()
                elif local_name == "File" and media_depth > 0:
                    original_path = _child_text(element, "ShortName")
                    packed_path = _child_text(element, "Path")
                    cache_path = _child_text(element, "CachePath")
                    if original_path and (packed_path or cache_path):
                        wem_id = element.get("Id") or ""
                        language = element.get("Language") or ""
                        location = element.get("Location") or ""
                        streaming = (
                            (element.get("Streaming") or "").casefold() == "true"
                            or location.casefold() == "streaming"
                        )
                        key = _path_key(original_path)
                        entry_key = (key, wem_id, packed_path, cache_path, streaming)
                        if entry_key not in seen_entries:
                            seen_entries.add(entry_key)
                            self.entries_by_original.setdefault(key, []).append(
                                SoundBankInfoMediaEntry(
                                    original_path=original_path,
                                    wem_id=wem_id,
                                    packed_path=packed_path,
                                    cache_path=cache_path,
                                    language=language,
                                    streaming=streaming,
                                    location=location,
                                )
                            )
                            self.entry_count += 1
                    element.clear()
                elif local_name == "SoundBank":
                    element.clear()
                if local_name == "SoundBanks":
                    break
        except ET.ParseError as exc:
            raise ValueError(f"SoundBanksInfo.xml 解析失败：{exc}") from exc

        if soundbanks_root_text:
            self.soundbanks_root = _resolve_soundbanks_root(self.xml_dir, soundbanks_root_text)
        if project_root_text:
            self.xml_project_root = _resolve_soundbanks_root(self.xml_dir, project_root_text)
        if source_files_root_text:
            self.source_files_root = _resolve_soundbanks_root(
                self.xml_dir, source_files_root_text
            )

    def lookup(self, original_paths: list[str], language: str = "") -> list[tuple[int, bool, str]]:
        keys: list[str] = []
        for original_path in original_paths:
            if not original_path:
                continue
            key = _path_key(original_path)
            keys.append(key)
            keys.append(key.lstrip("/"))
            # Originals 下的 wav 去掉 Originals、SFX 或 Voices/<语言> 前缀后
            # 才能与 SoundBanksInfo.xml 的 ShortName 对齐
            keys.extend(_source_relative_keys(key))

        found = self._lookup_keys(keys, language)
        if not found and language:
            # Wwise 语言名（如 Chinese）与 SoundBanksInfo 里的短代码（如 CHS）
            # 可能不一致；精确语言没命中时退回不按语言过滤
            found = self._lookup_keys(keys, "")
        return found

    def _lookup_keys(
        self, keys: list[str], language: str
    ) -> list[tuple[int, bool, str]]:
        found: list[tuple[int, bool, str]] = []
        seen: set[str] = set()
        for key in dict.fromkeys(keys):
            for entry in self.entries_by_original.get(key, []):
                if language and entry.language and entry.language.casefold() not in (
                    "sfx", language.casefold()
                ):
                    continue
                resolved_path = self._resolve_entry_path(entry)
                if resolved_path is None:
                    continue
                resolved_key = str(resolved_path).casefold()
                if resolved_key in seen:
                    continue
                seen.add(resolved_key)
                size = self._size(resolved_path)
                if size is not None:
                    found.append((size, entry.streaming, str(resolved_path)))
        return found

    def _resolve_entry_path(self, entry: SoundBankInfoMediaEntry) -> Path | None:
        for candidate in self._candidate_paths(entry.packed_path, cache=False):
            if candidate.is_file():
                return candidate
        for candidate in self._candidate_paths(entry.cache_path, cache=True):
            if candidate.is_file():
                return candidate
        return None

    def _candidate_paths(self, value: str, cache: bool) -> list[Path]:
        if not value:
            return []
        path = Path(value)
        if path.is_absolute():
            return [path]

        candidates: list[Path] = []
        # 打包工程的 Android/iOS 额外音频常在 Package\ExtraSounds\<platform> 下
        if self.platform and self.xml_dir.name.casefold() == "sounds":
            candidates.append(self.xml_dir.parent / "ExtraSounds" / self.platform / path)
        candidates.extend([self.xml_dir / path, self.soundbanks_root / path])
        if self.platform:
            if self.project_root is not None:
                candidates.append(
                    self.project_root / "GeneratedSoundBanks" / self.platform / path
                )
            candidates.append(self.xml_dir.parent / "ExtraSounds" / self.platform / path)
        if cache:
            if self.source_files_root is not None:
                candidates.append(self.source_files_root / path)
            if self.project_root is not None and self.platform:
                candidates.append(
                    self.project_root / ".cache" / self.platform / path
                )
        if self.xml_project_root is not None:
            candidates.append(self.xml_project_root / path)
        return list(dict.fromkeys(candidates))

    def _size(self, path: Path) -> int | None:
        key = str(path).casefold()
        if key not in self._size_cache:
            try:
                self._size_cache[key] = path.stat().st_size
            except OSError:
                self._size_cache[key] = None
        return self._size_cache[key]
