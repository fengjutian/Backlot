"""``docs/03`` 与 ``h3/plan.py`` 的提示词同步测试。

背景
----
`h3/plan.py` 是唯一事实来源，但 `docs/03_创作方案与提示词全表.md` 里的提示词
代码块曾经是**手抄**的——代码里已经清理掉的否定词（`no people` / `no body visible`
/ `no second scabbard`），文档里还留着。照着文档改提示词就会把否定词抄回生产代码。

所以这里用 `scripts/sync_docs_prompts.py` 的解析逻辑做断言：
只要 `plan.py` 的提示词改了而文档没跟上，这个测试就红。

`scripts/sync_docs_prompts.py` 是它的可执行版本（`--check` 只报告，缺省直接改写）。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from h3 import plan, prompts

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "03_创作方案与提示词全表.md"


def _load_script(name: str):
    """把 ``scripts/<name>.py`` 当模块加载（它们不是包的一部分）。"""
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_sync_module():
    return _load_script("sync_docs_prompts")


sync = _load_sync_module()


def _doc_blocks():
    text = DOC.read_text(encoding="utf-8")
    blocks, _lines = sync.parse_doc(text)
    return {key: content for key, _s, _e, _i, content in blocks}


@pytest.fixture(scope="module")
def doc_blocks():
    assert DOC.is_file(), f"缺少文档：{DOC}"
    return _doc_blocks()


def test_doc_has_all_prompt_blocks(doc_blocks):
    """docs/03 必须给每个资产、每张分镜图、每段视频都留了代码块。"""
    expected = set(sync.expected_blocks())
    missing = sorted(expected - set(doc_blocks))
    assert not missing, f"docs/03 缺少这些提示词代码块：{missing}"


def test_doc_has_no_extra_prompt_blocks(doc_blocks):
    """反向检查：文档里不能出现 plan.py 里没有的提示词块。"""
    extra = sorted(set(doc_blocks) - set(sync.expected_blocks()))
    assert not extra, f"docs/03 里有 plan.py 没有的提示词代码块：{extra}"


@pytest.mark.parametrize("kind", ["asset", "image", "video"])
def test_doc_prompts_match_plan(doc_blocks, kind):
    """逐条比对：文档里的提示词必须和 plan.py 完全一致（忽略空白排版差异）。"""
    mismatches = []
    for (block_kind, ident), want in sync.expected_blocks().items():
        if block_kind != kind:
            continue
        got = doc_blocks.get((block_kind, ident))
        if got is None:
            mismatches.append(f"{ident}: 文档里没有代码块")
        elif sync._norm(got) != sync._norm(want):
            mismatches.append(f"{ident}: 文档与 plan.py 不一致")
    assert not mismatches, (
        "docs/03 与 h3/plan.py 的提示词漂移了：\n  " + "\n  ".join(mismatches)
        + "\n修复：python scripts/sync_docs_prompts.py"
    )


def test_doc_prompts_contain_no_negation():
    """文档里的提示词不能带否定词——这是最容易被手抄搞坏的铁律。

    STYLE_BIBLE 里的 `no CGI` / `not anime` 属于风格排除，合法；
    这里校验的是**场景描述正文**（即 plan.py 里的核心提示词）。
    """
    import re

    negation = re.compile(r"\b(no|not|without|never)\b", re.IGNORECASE)
    offenders = []
    for asset in plan.ASSETS:
        for match in negation.finditer(asset.prompt):
            offenders.append(f"{asset.id}: ...{asset.prompt[max(0, match.start() - 30):match.end() + 30]}...")
    for shot in plan.SHOTS:
        for match in negation.finditer(shot.prompt):
            offenders.append(f"{shot.id}: ...{shot.prompt[max(0, match.start() - 30):match.end() + 30]}...")
    assert not offenders, "场景描述里出现了否定词：\n  " + "\n  ".join(offenders)


def test_s02_has_positive_people_count_constraint():
    """S02 挂了带人的 A5 参考图，必须有正向的人数约束兜底。

    这是实机踩出来的：A5 里有一名路人，参考图会把第二个人带进画面。
    """
    text = prompts.substitute_pictures(plan.SHOT_BY_ID["S02"].prompt, 2)
    assert "exactly one person in the frame" in text
    assert "no " not in text.lower() and " not " not in text.lower()


def test_readme_test_count_matches_suite():
    """README 里的测试数量必须是**当前套件**的实际数量。

    这个数字已经漂移过两次（338 / 479，实际早已过 500）。
    手写数字天生会烂，所以这里在运行时收集一遍再比；
    修复用 ``python scripts/sync_test_count.py``。
    """
    sync = _load_script("sync_test_count")
    count = sync.collect_count()
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    counts = sync.counts_in(text)
    assert counts and all(value == count for value in counts), (
        f"README 的测试数量与现实不符（实际 {count} 项，README 写的是 {counts}）；"
        "运行 python scripts/sync_test_count.py 修复"
    )
