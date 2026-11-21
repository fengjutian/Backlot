r"""项目的量化验收：运动幅度、色调漂移、人物一致性对照图。

实现已挪进 :mod:`h3.qa`（``h3 project run --qa`` 也用它当质量门禁），
这里只保留命令行入口。

```powershell
python scripts\qa_project.py dragon-inn
python scripts\qa_project.py dragon-inn --clips-dir work\clip --out work\_qa
```
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h3 import console, project as project_mod  # noqa: E402
from h3 import qa as qa_mod  # noqa: E402

console.configure_stdio()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="项目的量化验收（运动幅度 / 色调漂移 / 人物一致性）")
    parser.add_argument("project", help="项目名（如 dragon-inn）")
    parser.add_argument("--prefix", help="产物前缀（默认用项目名）")
    parser.add_argument("--clips-dir", default="work/clip", help="片段目录")
    parser.add_argument("--out", default="work/_qa", help="对照图输出目录")
    parser.add_argument("--strict", action="store_true",
                        help="有静帧级镜头或色调漂移时退出 1（当门禁用）")
    args = parser.parse_args(argv)

    try:
        proj = project_mod.load_project(args.project)
    except (FileNotFoundError, ValueError) as exc:
        print(f"失败: {exc}")
        return 1

    try:
        report = qa_mod.evaluate_project(
            proj,
            ROOT / args.clips_dir,
            out_dir=ROOT / args.out,
            prefix=args.prefix,
        )
    except qa_mod.QaDependencyError as exc:
        print(f"失败: {exc}")
        return 1

    if not report.rows:
        print("没有量到任何镜头。")
        return 1

    print(report.render(title=f"项目《{proj.title}》  {len(report.rows)} 镜"))
    for problem in report.problems:
        print(f"  ! {problem}")
    if args.strict and not report.ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
