# skills/<name>/SKILL.md 的加载与关键词路由（AI 助手按需加载专题知识）
from __future__ import annotations

import ast
import os
import re

from libraries.utils import path_utils

SKILLS_DIR_NAME = "skills"
_FRONT_MATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)

# 本轮已激活的技能名（按关键词自动命中 + load_skill 手工加载），每轮新提问会 reset
_active_skill_names: set[str] = set()


def skills_root() -> str:
    return path_utils.get_resource_path(SKILLS_DIR_NAME)


def _parse_meta_value(value: str):
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        try:
            parsed = ast.literal_eval(value)
            if isinstance(parsed, (list, tuple)):
                return [str(item).strip() for item in parsed if str(item).strip()]
        except (ValueError, SyntaxError):
            pass
        return [item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip()]
    return value


def _parse_front_matter(raw: str) -> tuple[dict, str]:
    match = _FRONT_MATTER_RE.match(raw)
    if not match:
        return {}, raw
    meta: dict = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        meta[key.strip().lower()] = _parse_meta_value(value)
    return meta, raw[match.end():]


def load_skills() -> list[dict]:
    root = skills_root()
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    out: list[dict] = []
    for dirname in names:
        path = os.path.join(root, dirname, "SKILL.md")
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                raw = handle.read()
        except OSError:
            continue
        meta, body = _parse_front_matter(raw)
        keywords = meta.get("keywords") or []
        if isinstance(keywords, str):
            keywords = [keywords]
        out.append({
            "name": str(meta.get("name") or dirname),
            "description": str(meta.get("description") or ""),
            "keywords": [str(k) for k in keywords],
            "content": body.strip(),
            "path": path,
        })
    return out


def get_skill(name: str) -> dict | None:
    name = (name or "").strip().lower()
    if not name:
        return None
    for skill in load_skills():
        if skill["name"].lower() == name or os.path.basename(os.path.dirname(skill["path"])).lower() == name:
            return skill
    return None


def match_skills(prompt: str, limit: int = 3) -> list[str]:
    # 关键词路由：用户提问里命中 skill 的 keywords 越多排越前，最多加载 limit 个
    text = (prompt or "").lower()
    scored: list[tuple[int, str]] = []
    for skill in load_skills():
        score = 0
        for kw in skill["keywords"]:
            keyword = kw.strip().lower()
            if keyword and keyword in text:
                score += 1
        if score:
            scored.append((score, skill["name"]))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [name for _, name in scored[: max(1, int(limit))]]


def reset_active(names=()) -> None:
    global _active_skill_names
    _active_skill_names = set(names or ())


def activate(name: str) -> None:
    if name:
        _active_skill_names.add(str(name))


def active_names() -> set[str]:
    return set(_active_skill_names)


def skills_context(names=None) -> str:
    wanted = set(_active_skill_names if names is None else names)
    if not wanted:
        return ""
    by_name = {skill["name"]: skill for skill in load_skills()}
    parts = []
    for name in sorted(wanted):
        skill = by_name.get(name)
        if skill and skill["content"]:
            parts.append(f"### 技能 {name}\n{skill['content']}")
    if not parts:
        return ""
    return "## 已加载技能（skills/）\n\n" + "\n\n".join(parts)
