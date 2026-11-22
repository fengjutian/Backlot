"""风格包（StylePack）：把「看起来/听起来像什么」从内容里拆出来。

设计全文见 ``docs/07_多风格与风格包设计.md``。这里只做三件事：

1. 读目录式风格包（``styles/<id>/style.toml`` + ``style.txt``）；
2. 兼容旧格式（``styles/<id>.txt``，正文即全部元数据）；
3. 提供稳定的 ``style_hash``，让 manifest 在风格变化时失效。

本模块**不导入** :mod:`h3.prompts`——内置武侠风格由 prompts 构造，
避免循环依赖。名字解析（``@default`` / ``@none``）也在 prompts 里。
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent

#: 风格别名。与 ``h3.prompts`` 里的同名常量保持一致。
STYLE_DEFAULT = "@default"
STYLE_NONE = "@none"

#: 默认风格 id（内置武侠）。非默认风格会在产物名后加 ``@<id>``。
DEFAULT_STYLE_ID = "wuxia"


def styles_dir() -> Path:
    """风格目录。顺序：``H3_STYLES_DIR`` → 仓库 → 包内 → 安装前缀。

    每次调用都重新读环境变量，方便测试/嵌入式调用时切换。
    """
    override = os.environ.get("H3_STYLES_DIR")
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override).expanduser())
    candidates += [
        PROJECT_ROOT / "styles",          # git 仓库 / 可编辑安装
        PACKAGE_ROOT / "styles",          # 把风格打进包内时
        Path(sys.prefix) / "share" / "h3" / "styles",  # wheel data-files
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


@dataclass(frozen=True)
class SoundRule:
    """一条音效规则：命中任意关键词就追加 ``phrase``。"""

    keys: tuple[str, ...]
    phrase: str


@dataclass(frozen=True)
class StylePack:
    """一个风格包。``prompt`` 是**逐字复用**的视觉底座正文。"""

    id: str
    title: str
    prompt: str
    description: str = ""
    anamorphic: bool = True
    aspect: float | None = None
    target_lufs: float | None = None
    video_header: str | None = None
    default_sound: str | None = None
    sound_rules: tuple[SoundRule, ...] = ()
    version: str = "1"
    source: Path | None = None
    builtin: bool = False

    @property
    def is_default(self) -> bool:
        """内置默认风格（武侠）——产物名不加后缀。"""
        return self.builtin and self.id == DEFAULT_STYLE_ID


def _style_payload(pack: StylePack) -> dict:
    return {
        "id": pack.id,
        "version": pack.version,
        "prompt": pack.prompt,
        "anamorphic": pack.anamorphic,
        "aspect": pack.aspect,
        "target_lufs": pack.target_lufs,
        "video_header": pack.video_header or "",
        "default_sound": pack.default_sound or "",
        "sound_rules": [[list(rule.keys), rule.phrase] for rule in pack.sound_rules],
    }


def style_hash(pack: StylePack | None) -> str:
    """风格包内容指纹。``None`` 也有稳定的空指纹。"""
    if pack is None:
        return hashlib.sha256(STYLE_NONE.encode("utf-8")).hexdigest()
    data = json.dumps(
        _style_payload(pack), ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def style_id(pack: StylePack | None) -> str:
    """写进 manifest/history 的 id。``None`` = ``@none``。"""
    return pack.id if pack is not None else STYLE_NONE


def style_suffix(pack: StylePack | None, *, explicit: bool = False) -> str:
    """产物名后缀：默认风格为空，显式 ``@none`` 为 ``@none``。"""
    if pack is None:
        return "@none" if explicit else ""
    if pack.is_default:
        return ""
    if not pack.id:
        return ""
    return f"@{pack.id}"


def with_style_suffix(name: str, pack: StylePack | None, *, explicit: bool = False) -> str:
    """给产物名加风格后缀（已带则不重复）。"""
    suffix = style_suffix(pack, explicit=explicit)
    if not suffix or name.endswith(suffix):
        return name
    return f"{name}{suffix}"


def _parse_sound_rules(raw: object) -> tuple[SoundRule, ...]:
    if not isinstance(raw, list):
        return ()
    rules: list[SoundRule] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        keys = item.get("keys", ())
        if isinstance(keys, str):
            keys = (keys,)
        if not isinstance(keys, (list, tuple)):
            continue
        phrase = item.get("phrase", "")
        if not phrase or not isinstance(phrase, str):
            continue
        clean_keys = tuple(str(key) for key in keys if str(key).strip())
        if clean_keys:
            rules.append(SoundRule(clean_keys, phrase.strip()))
    return tuple(rules)


def _load_dir(path: Path) -> StylePack:
    manifest = path / "style.toml"
    if not manifest.is_file():
        raise FileNotFoundError(f"风格包缺少 style.toml：{path}")
    try:
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"style.toml 解析失败：{manifest}: {exc}") from exc

    pack_id = str(data.get("id", path.name)).strip()
    if pack_id != path.name:
        raise ValueError(
            f"风格 id 与目录名不一致：{pack_id!r} != {path.name!r}（{manifest}）"
        )
    title = str(data.get("title", pack_id)).strip()
    if not title:
        raise ValueError(f"风格标题为空：{manifest}")

    prompt_name = str(data.get("prompt_file", "style.txt")).strip() or "style.txt"
    prompt_path = (path / prompt_name).resolve()
    root = path.resolve()
    if not prompt_path.is_relative_to(root):
        raise ValueError(f"prompt_file 不能越出风格目录：{prompt_name}")
    if not prompt_path.is_file():
        raise FileNotFoundError(f"风格正文不存在：{prompt_path}")
    prompt = prompt_path.read_text(encoding="utf-8").strip()
    if not prompt:
        raise ValueError(f"风格正文是空的：{prompt_path}")

    aspect = data.get("aspect")
    target_lufs = data.get("target_lufs")
    video_header = data.get("video_header")
    default_sound = data.get("default_sound")

    return StylePack(
        id=pack_id,
        title=title,
        description=str(data.get("description", "")).strip(),
        prompt=prompt,
        anamorphic=bool(data.get("anamorphic", True)),
        aspect=float(aspect) if aspect is not None else None,
        target_lufs=float(target_lufs) if target_lufs is not None else None,
        video_header=str(video_header).strip() if video_header else None,
        default_sound=str(default_sound).strip() if default_sound else None,
        sound_rules=_parse_sound_rules(data.get("sound_rules", [])),
        version=str(data.get("version", "1")).strip() or "1",
        source=path,
    )


def _load_txt(path: Path) -> StylePack:
    try:
        prompt = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ValueError(f"读不了风格文件 {path}: {exc}") from exc
    if not prompt:
        raise ValueError(f"风格文件是空的：{path}")
    return StylePack(
        id=path.stem,
        title=path.stem,
        prompt=prompt,
        description="",
        version="legacy",
        source=path,
    )


def load_style(name: str | Path, *, directory: Path | None = None) -> StylePack:
    """按名字/路径加载风格包。

    - ``styles/<id>/style.toml`` → 目录式；
    - ``styles/<id>.txt`` → 旧格式；
    - 绝对/相对路径（目录或 .txt）→ 直接读。

    :raises FileNotFoundError: 找不到。
    :raises ValueError: 格式不合法。
    """
    raw = Path(name)
    candidates: list[Path] = []
    if raw.is_absolute() or (raw.parent != Path(".") and raw.exists()):
        candidates.append(raw)
    else:
        root = directory or styles_dir()
        candidates.append(root / str(name))
        candidates.append(root / f"{name}.txt")

    for candidate in candidates:
        if candidate.is_dir():
            return _load_dir(candidate)
        if candidate.is_file() and candidate.suffix.lower() == ".txt":
            return _load_txt(candidate)
    raise FileNotFoundError(
        f"风格包不存在：{name}（找过：{', '.join(str(c) for c in candidates)}）"
    )


def list_styles(directory: Path | None = None) -> list[StylePack]:
    """列出目录里的风格包（含旧 txt），跳过 ``_`` 开头和坏包。

    坏包不在这里抛异常——``h3 styles check`` 会逐个报告。
    """
    root = directory or styles_dir()
    if not root.is_dir():
        return []
    packs: list[StylePack] = []
    for child in sorted(root.iterdir()):
        try:
            if child.is_dir():
                if child.name.startswith("_") or not (child / "style.toml").is_file():
                    continue
                packs.append(_load_dir(child))
            elif child.suffix.lower() == ".txt" and not child.name.startswith("_"):
                packs.append(_load_txt(child))
        except (OSError, ValueError):
            continue
    return packs


def check_styles(directory: Path | None = None) -> list[tuple[str, str]]:
    """逐个校验风格包，返回 ``[(id, 错误)]``；空列表表示全部通过。"""
    root = directory or styles_dir()
    if not root.is_dir():
        return [(str(root), "风格目录不存在")]
    problems: list[tuple[str, str]] = []
    for child in sorted(root.iterdir()):
        if child.name.startswith("_"):
            continue
        try:
            if child.is_dir():
                if (child / "style.toml").is_file():
                    _load_dir(child)
                else:
                    problems.append((child.name, "目录里没有 style.toml"))
            elif child.suffix.lower() == ".txt" and child.name != "README.md":
                _load_txt(child)
        except (OSError, ValueError) as exc:
            problems.append((child.name, str(exc)))
    return problems


def describe(pack: StylePack) -> str:
    """一行摘要，给 CLI 列表用。"""
    origin = "builtin" if pack.builtin else str(pack.source or "")
    bits = [f"{pack.id:<24}", pack.title]
    if pack.description:
        bits.append(f"— {pack.description}")
    if origin:
        bits.append(f"[{origin}]")
    return "  ".join(bits)


def sound_phrase(rules: Iterable[SoundRule], text: str) -> list[str]:
    """按关键词匹配音效短语；命中即累加，去重保持顺序。"""
    low = text.lower()
    out: list[str] = []
    for rule in rules:
        if any(key.lower() in low for key in rule.keys):
            if rule.phrase not in out:
                out.append(rule.phrase)
    return out
