"""EventMedia 明细窗口的无 Qt 数据层：解析 WAV/WEM 路径、读取文件大小、组装明细行（GUI 与 MCP 共用）。"""
from __future__ import annotations

from pathlib import Path

from libraries.utils.wwise import project_utils, waapi_utils


def relative_original_path(original_path: str) -> Path:
    text = original_path.replace("\\", "/").lstrip("/")
    lowered = text.casefold()
    for prefix in ("originals/sfx/", "originals/", "sfx/"):
        if lowered.startswith(prefix):
            text = text[len(prefix):]
            break
    return Path(text)


def resolve_original_path(original_path: str, result, xml_path: str) -> Path | None:
    if not original_path:
        return None
    path = Path(original_path)
    if path.is_absolute() and path.is_file():
        return path
    relative_path = relative_original_path(original_path)
    originals_roots = []
    if waapi_utils.is_connected():
        try:
            originals_roots.append(Path(project_utils.get_originals_folder()))
        except Exception:
            pass
    if getattr(result, "project_root", ""):
        originals_roots.append(Path(result.project_root) / "Originals")
    candidates = []
    for originals_root in originals_roots:
        candidates.extend([originals_root / "SFX" / relative_path, originals_root / relative_path])
    project_root = Path(result.project_root) if getattr(result, "project_root", "") else None
    if project_root is not None:
        candidates.append(project_root / relative_path)
    if xml_path:
        xml_dir = Path(xml_path).parent
        candidates.extend([xml_dir / relative_path, xml_dir / "Originals" / "SFX" / relative_path])
    for candidate in dict.fromkeys(candidates):
        if candidate.is_file():
            return candidate
    return None


def resolve_wem_path(media_file, result, xml_path: str) -> Path | None:
    if not media_file.packed_path:
        return None
    path = Path(media_file.packed_path)
    if path.is_absolute():
        return path if path.is_file() else None
    roots = []
    if getattr(result, "soundbanks_root", ""):
        roots.append(Path(result.soundbanks_root))
    if xml_path:
        roots.append(Path(xml_path).parent)
    if getattr(result, "external_sources_output_root", ""):
        roots.append(Path(result.external_sources_output_root))
    platform = getattr(result, "platform", "")
    if getattr(result, "project_root", "") and platform:
        roots.append(Path(result.project_root) / "GeneratedSoundBanks" / platform)
    for root_dir in dict.fromkeys(roots):
        candidate = root_dir / path
        if candidate.is_file():
            return candidate
    return None


def file_size(path: Path | None) -> int | None:
    if path is None:
        return None
    try:
        return path.stat().st_size
    except OSError:
        return None


def build_detail_rows(entry, result, xml_path: str) -> dict:
    """按当前 Event Bank 的媒体条目，解析实际 WAV/WEM 大小并汇总。"""
    rows = []
    wav_total = 0
    wem_total = 0
    missing_wav = 0
    missing_wem = 0
    for media_file in entry.media_files:
        wav_path = resolve_original_path(media_file.original_path, result, xml_path)
        wav_size = file_size(wav_path)
        wem_size = media_file.size_bytes
        if wem_size is None:
            wem_size = file_size(resolve_wem_path(media_file, result, xml_path))
        if wav_size is None:
            missing_wav += 1
        else:
            wav_total += wav_size
        if wem_size is None:
            missing_wem += 1
        else:
            wem_total += wem_size
        rows.append({
            "original_path": media_file.original_path or "-",
            "original_tooltip": str(wav_path) if wav_path is not None else media_file.original_path,
            "packed_path": media_file.packed_path or "-",
            "packed_tooltip": media_file.packed_path,
            "wav_size": wav_size,
            "wem_size": wem_size,
        })
    return {"rows": rows, "wav_total": wav_total, "wem_total": wem_total,
            "missing_wav": missing_wav, "missing_wem": missing_wem}
