#!/usr/bin/env python3
"""把一个项目的**全部提示词**导成 Markdown（图提示词 + 三段式视频提示词）。

为什么需要它
------------
``h3 project show`` 只摊开分镜表，看不到真正提交给模型的文本；
项目文件里的 ``core`` 还要经过「角色 look 注入 → {P1} 槽位替换 → 风格底座拼接」
才是最终提示词。做交付文档、复现、code review 时，手抄一遍必然和代码漂移。

这个脚本直接调用 :func:`h3.project.shot_core`、:func:`h3.prompts.compose` 和
:func:`h3.project_runner.shot_video_prompt`——和运行时**同一条拼装路径**，
所以导出的就是模型真实看到的那段字。

用法::

    python scripts/dump_project_prompts.py tang-palace
    python scripts/dump_project_prompts.py dragon-inn --out docs/_dragon.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h3 import console, project as project_mod, project_runner, prompts  # noqa: E402


console.configure_stdio()


def render(project: project_mod.Project) -> str:
    """整个项目的提示词表（Markdown）。"""
    style = (
        prompts.resolve_style_pack(project.style)
        if project.style is not None
        else prompts.default_style_pack()
    )
    lines = [
        f"# 《{project.title}》提示词全表",
        "",
        f"- 项目：`{project.name}`",
        f"- 风格底座：`{project.style or '@default'}`",
        f"- 镜头：{len(project.shots)} 个 / {project.total_frames} 帧 / "
        f"{project.duration:.2f}s @24fps",
        "",
        "> 本文件由 `scripts/dump_project_prompts.py` 生成，"
        "与运行时走同一条拼装路径。改项目文件后重新生成，不要手改。",
        "",
    ]
    for index, shot in enumerate(project.shots, start=1):
        core = project_mod.shot_core(project, shot)
        anamorphic = bool(style is not None and style.anamorphic)
        image_prompt = prompts.compose(core, anamorphic=anamorphic, style=style)
        video_prompt = project_runner.shot_video_prompt(
            shot, index, style=style, core=core
        )
        lines += [
            f"## {shot.id} · {shot.title}",
            "",
            f"- 帧数：{shot.frames}（{shot.duration:.2f}s）",
            f"- 画幅：{shot.width}×{shot.height}"
            + (f"，视频 {shot.video_res[0]}×{shot.video_res[1]}" if shot.video_res else ""),
            f"- 参考图：{', '.join(shot.refs) or '无'}",
            f"- 角色：{', '.join(shot.characters) or '无'}",
            f"- 设计备注：{shot.note}" if shot.note else "",
            "",
            "**首帧图提示词**",
            "",
            "```text",
            image_prompt,
            "```",
            "",
        ]
        if video_prompt:
            video_prompt = video_prompt.replace("{P1}", "<Picture 1>").replace(
                "{P2}", "<Picture 2>"
            )
            lines += ["**视频提示词（三段式）**", "", "```text", video_prompt, "```", ""]
        else:
            lines += ["**视频提示词**：未单独指定，走 `h3 clip` 默认模板。", ""]
    return "\n".join(line for line in lines if line is not None).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导出项目的全部提示词（Markdown）")
    parser.add_argument("name", help="项目名（如 tang-palace）")
    parser.add_argument("--out", type=Path, default=None, help="写入文件（默认打印到 stdout）")
    args = parser.parse_args(argv)

    try:
        project = project_mod.load_project(args.name)
    except (FileNotFoundError, ValueError) as exc:
        print(f"失败: {exc}")
        return 1

    text = render(project)
    if args.out is None:
        sys.stdout.write(text)
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"写入 {args.out}（{len(text)} 字符）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
