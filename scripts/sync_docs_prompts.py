#!/usr/bin/env python3
"""把 ``docs/03_创作方案与提示词全表.md`` 里的提示词代码块与 ``h3/plan.py`` 对齐。

为什么需要它
------------
``h3/plan.py`` 是唯一事实来源，但文档里的提示词是手抄的。上游实战里我们踩过的
「场景描述里写了 ``no people`` / ``no body visible``」这类否定词，最初就藏在文档的
手抄版本里——代码已经改对，文档还停在旧版，读文档的人会把否定词抄回提示词。

所以这里做两件事：

1. ``--check``：只比对并报告差异（适合进 CI / 预提交）
2. 默认：把差异**直接改写**回文档

比对时忽略空白差异：``plan.py`` 里提示词是分片字符串拼接、文档里是一整行，
两者语义相同但排版不同。

用法::

    python scripts/sync_docs_prompts.py            # 改写
    python scripts/sync_docs_prompts.py --check    # 只检查，有差异就退出码 1
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from h3 import plan, prompts  # noqa: E402


def _force_utf8_stdio() -> None:
    """Windows 控制台默认 GBK，中文会乱码。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


_force_utf8_stdio()

DOC = ROOT / "docs" / "03_创作方案与提示词全表.md"

HEADING_RE = re.compile(r"^###\s+(\S+)\s+·\s*(.*)$")
FENCE_RE = re.compile(r"^```\s*$")


def _norm(text: str) -> str:
    """把提示词压成单行单空格，便于比对。"""
    return re.sub(r"\s+", " ", text).strip()


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def expected_blocks() -> dict[tuple[str, str], str]:
    """返回 ``(kind, ident) -> 期望的提示词正文``。

    ``kind`` 取 ``asset`` / ``image`` / ``video``。
    """
    out: dict[tuple[str, str], str] = {}
    for asset in plan.ASSETS:
        out[("asset", asset.id)] = prompts.substitute_pictures(
            asset.prompt, len(asset.refs)
        )
    for shot in plan.SHOTS:
        out[("image", shot.id)] = prompts.substitute_pictures(
            shot.prompt, len(shot.refs)
        )
        out[("video", shot.id)] = shot.video_prompt
    return out


def classify(ident: str, rest: str) -> tuple[str, str] | None:
    """按标题判断这个代码块属于哪一类。

    资产图与分镜图靠 id 就能定；分镜图与分镜视频在文档里标题长得像
    （都带 seed），所以先按标题粗分类，再由 :func:`pick_kind` 按内容相似度定夺。
    """
    if re.fullmatch(r"A\d+", ident):
        return ("asset", ident)
    if re.fullmatch(r"S\d+[AB]?", ident):
        if "帧" in rest:
            return ("video", ident)
        return ("image", ident)
    return None


def pick_kind(ident: str, rest: str, content: str) -> tuple[str, str] | None:
    """内容级分类：标题只是粗筛，最终用相似度决定是分镜图还是分镜视频。"""
    rough = classify(ident, rest)
    if rough is None:
        return None
    if rough[0] != "image" or ident not in {s.id for s in plan.SHOTS}:
        return rough

    image_exp = prompts.substitute_pictures(
        plan.SHOT_BY_ID[ident].prompt, len(plan.SHOT_BY_ID[ident].refs)
    )
    video_exp = plan.SHOT_BY_ID[ident].video_prompt
    if _similarity(content, video_exp) > _similarity(content, image_exp):
        return ("video", ident)
    return ("image", ident)



def parse_doc(text: str) -> tuple[list[tuple[tuple[str, str], int, int, int, str]], list[str]]:
    """扫描文档，返回 ``(块列表, 行数组)``。

    块列表元素为 ``(key, 内容起始行, 内容结束行, 内容起始下标, 内容)``。
    行号从 1 开始且闭区间；下标是 0 基，用于切片替换。
    """
    lines = text.split("\n")
    blocks: list[tuple[tuple[str, str], int, int, int, str]] = []
    i = 0
    while i < len(lines):
        heading = HEADING_RE.match(lines[i])
        if not heading:
            i += 1
            continue
        rough = classify(heading.group(1), heading.group(2))
        if rough is None:
            i += 1
            continue
        # 往下找第一个围栏
        j = i + 1
        while j < len(lines) and not FENCE_RE.match(lines[j]):
            j += 1
        if j >= len(lines):
            break
        end = j + 1
        while end < len(lines) and not FENCE_RE.match(lines[end]):
            end += 1
        content = "\n".join(lines[j + 1:end])
        key = pick_kind(heading.group(1), heading.group(2), content)
        if key is None:
            i = end + 1
            continue
        # 内容行的 1 基闭区间是 [j+2, end]；内容下标区间是 [j+1, end)
        blocks.append((key, j + 2, end, j + 1, content))
        i = end + 1
    return blocks, lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同步 docs/03 的提示词代码块")
    parser.add_argument("--check", action="store_true", help="只报告差异，不改写")
    args = parser.parse_args(argv)

    if not DOC.is_file():
        print(f"找不到文档：{DOC}")
        return 2

    text = DOC.read_text(encoding="utf-8")
    expected = expected_blocks()
    blocks, lines = parse_doc(text)

    seen: set[tuple[str, str]] = set()
    diffs: list[str] = []
    edits: list[tuple[int, int, str]] = []

    for key, start, end, idx, content in blocks:
        seen.add(key)
        want = expected.get(key)
        if want is None:
            diffs.append(f"{key[0]} {key[1]}: 文档里有这一块，但 plan.py 里没有")
            continue
        if _norm(content) == _norm(want):
            continue
        diffs.append(f"{key[0]} {key[1]}: 不一致（第 {start}–{end} 行）")
        edits.append((idx, end, want))

    missing = sorted(set(expected) - seen)
    for key in missing:
        diffs.append(f"{key[0]} {key[1]}: plan.py 里有，但文档里没有对应代码块")

    if not diffs:
        print(f"docs/03 与 h3/plan.py 完全一致（{len(blocks)} 个代码块）")
        return 0

    for line in diffs:
        print("  " + line)

    if args.check:
        print(f"\n共 {len(diffs)} 处差异（--check 模式，未改写）")
        return 1

    # 从后往前替换，避免下标漂移。切片是 [idx, end)，只覆盖内容行，不碰围栏。
    for idx, end, want in sorted(edits, reverse=True):
        lines[idx:end] = want.split("\n")

    DOC.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n已改写 {len(edits)} 个代码块 -> {DOC}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
