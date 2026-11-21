"""产物指纹清单：判断「这个文件是不是用当前参数生成的」。

为什么需要它
------------

流水线原来的续跑判断只有一句 ``dest.exists()``。这在「跑挂了两半接着跑」时是对的，
但在「改了提示词/种子/参考图之后重跑」时就是错的：文件还在，于是**新参数永远不会
生效**。实测：``python -m h3 gen assets --seed-bump 1`` 会把 5 张资产全部
「已存在，跳过」，seed 偏移被静默吞掉。

所以每个产物旁边记一份指纹：把「决定这张图/这段视频长什么样」的所有输入
（提示词、种子、分辨率、参考图**内容**、模型/LoRA/步数）序列化后取 sha256，
写进同目录的 ``.h3-manifest.json``。下次跑同一个文件时：

* 指纹一致   → ``match``   跳过（真续跑）
* 指纹不一致 → ``stale``   重跑（参数变了）
* 没有记录   → ``unknown`` 旧产物，按"跳过"处理并提示（默认不重烧 GPU）

写入是**原子**的：先写 ``.tmp`` 再 ``os.replace``，中途被杀不会留下半个 JSON。
清单本身坏掉（手改、磁盘截断）也只是退化成 ``unknown``，不会炸掉流水线。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping

#: 清单文件名（放在产物所在目录）。
MANIFEST_NAME = ".h3-manifest.json"

#: 指纹格式版本。改了 payload 结构就升它，旧条目自然全变 ``stale``。
FINGERPRINT_VERSION = 1

MATCH = "match"
STALE = "stale"
UNKNOWN = "unknown"


def fingerprint(payload: Mapping[str, Any]) -> str:
    """把一组输入压成一个稳定的 sha256。

    ``sort_keys`` + 紧凑分隔符保证同样的输入永远得到同样的指纹；
    ``ensure_ascii=False`` 让中文提示词按原样参与哈希（不影响正确性，少一次转义）。
    """
    data = json.dumps(
        {"v": FINGERPRINT_VERSION, **payload},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def file_digest(path: Path | str, *, chunk_size: int = 1 << 20) -> str:
    """文件内容的 sha256；文件不存在时返回空串。

    参考图（含接力帧）是**输入**的一部分：上一镜重拍之后接力帧变了，
    下一镜的指纹就该变。所以这里按字节算，不按路径算。
    """
    target = Path(path)
    if not target.is_file():
        return ""
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest_path(directory: Path | str) -> Path:
    """清单文件路径。"""
    return Path(directory) / MANIFEST_NAME


def load(directory: Path | str) -> dict[str, str]:
    """读回清单。文件缺失/损坏一律当成空清单。"""
    path = manifest_path(directory)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(key): str(value) for key, value in raw.items() if isinstance(value, str)}


def get(directory: Path | str, name: str) -> str | None:
    """取一个产物的指纹；没有记录返回 ``None``。"""
    return load(directory).get(name)


def state(directory: Path | str, name: str, key: str) -> str:
    """这个产物相对 ``key`` 是什么状态：``match`` / ``stale`` / ``unknown``。"""
    current = get(directory, name)
    if current is None:
        return UNKNOWN
    return MATCH if current == key else STALE


def mark(directory: Path | str, name: str, key: str) -> bool:
    """记下产物指纹。写失败不抛异常（不能因为记账失败把已出的片作废）。"""
    directory = Path(directory)
    path = manifest_path(directory)
    data = load(directory)
    if data.get(name) == key:
        return True
    data[name] = key
    try:
        directory.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def forget(directory: Path | str, name: str) -> None:
    """删掉一个产物的记录（``--force`` 重跑前用，避免旧的 stale 记录误导）。"""
    directory = Path(directory)
    data = load(directory)
    if name not in data:
        return
    data.pop(name, None)
    try:
        manifest_path(directory).write_text(
            json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass
