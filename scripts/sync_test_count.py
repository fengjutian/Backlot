"""把 README 里写死的测试数量同步成套件的**实际**数量。

为什么要有它
------------
README 里的「338 项 / 479 项」已经漂移过两次：测试一直在加，数字没人记得改。
手写数字天生会烂，所以这里把「有多少测试」变成**运行时统计**：

* ``python scripts/sync_test_count.py``          —— 收集一遍测试，改写 README。
* ``python scripts/sync_test_count.py --check``  —— 只报告，不一致就退出 1（CI 用）。

``tests/test_docs_sync.py`` 里还有一条同样的断言，本地跑测试就能发现漂移。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"

#: 和 ``h3`` 主程序用同一套输出编码策略。
#: 走管道 / CI 采集时，不统一就会和 h3 的输出编码不一致（实测乱码）。
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from h3 import console  # noqa: E402

console.configure_stdio()

#: README 里出现测试数量的几种写法。命名分组 ``n`` 统一指向那个数字。
PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?P<n>\d+)(?P<suffix>\s*项自动回归测试)"),
    re.compile(r"(?P<n>\d+)(?P<suffix>\s*项 pytest 回归测试)"),
    re.compile(r"(?P<prefix>#\s*)(?P<n>\d+)(?P<suffix>\s*项测试)"),
)


def collect_count(root: Path | None = None) -> int:
    """收集整个 ``tests/`` 的用例数（不执行测试）。"""
    base = Path(root) if root is not None else ROOT
    proc = subprocess.run(
        [
            sys.executable, "-m", "pytest", "tests",
            "--collect-only", "-q", "-o", "addopts=", "-p", "no:cacheprovider",
        ],
        cwd=str(base),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    match = re.search(r"(\d+) tests? collected", proc.stdout or "")
    if not match:
        raise RuntimeError(
            "收集测试数量失败：\n"
            + (proc.stdout or "")[-2000:]
            + "\n"
            + (proc.stderr or "")[-2000:]
        )
    return int(match.group(1))


def counts_in(text: str) -> list[int]:
    """README 里记录的所有测试数量（按出现顺序）。"""
    found: list[int] = []
    for pattern in PATTERNS:
        found.extend(int(m.group("n")) for m in pattern.finditer(text))
    return found


def sync_text(text: str, count: int) -> str:
    """把 README 里出现的数量都改成 ``count``，其余内容一字不动。"""

    def replace(match: re.Match[str]) -> str:
        return match.group(0).replace(match.group("n"), str(count), 1)

    for pattern in PATTERNS:
        text = pattern.sub(replace, text)
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同步 README 里的测试数量")
    parser.add_argument("--check", action="store_true",
                        help="只检查不写回；不一致时退出 1")
    args = parser.parse_args(argv)

    if not README.is_file():
        print(f"失败：找不到 {README}")
        return 1

    text = README.read_text(encoding="utf-8")
    count = collect_count()
    current = counts_in(text)
    if not current:
        print("失败：README 里没有找到任何「N 项…测试」的数量标注")
        return 1
    if all(value == count for value in current):
        print(f"OK：README 的 {len(current)} 处数量都等于实际 {count} 项")
        return 0
    if args.check:
        print(f"过期：README 写的是 {current}，实际是 {count} 项"
              "（运行 python scripts/sync_test_count.py 修复）")
        return 1

    README.write_text(sync_text(text, count), encoding="utf-8")
    print(f"已更新：{current} -> {count} 项")
    return 0


if __name__ == "__main__":
    sys.exit(main())
