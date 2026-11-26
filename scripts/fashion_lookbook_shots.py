#!/usr/bin/env python3
"""ONE HIT 造型手册 · 视频阶段：把造型剧照直接当首帧，只让模型演「活」的部分。

为什么不用 ``h3 project run``
---------------------------
项目模式的每一镜都会**先生成首帧图**（提示词 + 参考图 → 一张新图），再拿它去
图生视频。这条片子不要这一步：造型剧照（``work/assets/A0–A9.png``）已经是
定稿的构图、灯光和造型，再让模型"参考着重画一遍"只会把脸和衣服重新掷一次。

所以这里走 ``h3 clip`` 的 ``--skip-image`` 路径：把剧照拷成
``work/clip/oh-SXX.png``，直接上传成首帧，模型只负责头发、布料、重心、呼吸。
代价是镜头运动要靠后期（见 ``scripts/assemble_fashion_lookbook.py``），
但这恰好是造型手册该有的克制运动。

开场段 ``S01`` 不在这里出片：它要的是「ONE HIT 在她身后」，靠后期把白棚剧照
抠像后压在排版层上完成，模型画的字不可控。

用法::

    python -m h3 project assets fashion-lookbook          # 先出 10 张剧照
    python scripts/fashion_lookbook_shots.py              # 再出 9 段视频
    python scripts/fashion_lookbook_shots.py --only S05,S06 --force
    python scripts/fashion_lookbook_shots.py --dry-run    # 只打印提示词
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h3 import clip as clip_mod  # noqa: E402
from h3 import console, prompts  # noqa: E402
from h3 import project as project_mod  # noqa: E402
from h3.client import ComfyClient  # noqa: E402
from h3.config import Settings  # noqa: E402

console.configure_stdio()

NAME = "fashion-lookbook"

#: 不出视频的段：开场靠后期抠像合成。
STILL_ONLY = frozenset({"S01"})


def clip_name(shot_id: str) -> str:
    """``work/clip/`` 里的文件名。"""
    return f"oh-{shot_id}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ONE HIT 造型手册 · 视频阶段")
    parser.add_argument("--only", default="", help="只跑这些镜（逗号分隔，如 S02,S05）")
    parser.add_argument("--force", action="store_true", help="已有视频也重跑")
    parser.add_argument("--dry-run", action="store_true", help="只打印提示词，不提交")
    parser.add_argument("--video-res", default="", help="覆盖视频分辨率，如 1280x736")
    parser.add_argument("--comfy-root", default=None)
    parser.add_argument("--server", default=None)
    args = parser.parse_args(argv)

    settings = Settings()
    if args.comfy_root:
        settings = Settings(comfy_root=Path(args.comfy_root))
    if args.server:
        settings = Settings(comfy_root=settings.comfy_root, server=args.server)

    project = project_mod.load_project(NAME)
    style = prompts.resolve_style_pack(project.style)
    override_res = None
    if args.video_res:
        w_str, h_str = args.video_res.lower().split("x")
        override_res = (int(w_str), int(h_str))
    only = {x.strip().upper() for x in args.only.split(",") if x.strip()}

    shots = [s for s in project.shots if s.id not in STILL_ONLY]
    if only:
        shots = [s for s in shots if s.id.upper() in only]
    if not shots:
        print("没有要跑的镜头")
        return 1

    missing = [
        s.id for s in shots
        if not (settings.assets_dir / f"{s.refs[0]}.png").is_file()
    ]
    if missing:
        print("缺剧照：" + ", ".join(missing)
              + "；先跑 python -m h3 project assets " + NAME)
        return 1

    client = ComfyClient(settings.server)
    if not args.dry_run and not client.ping():
        print(f"ComfyUI 不在线：{settings.server}")
        return 1

    print(f"{project.title}：{len(shots)} 段视频（剧照当首帧，{project.style}）")
    started = time.time()
    ok, failed = [], []
    for index, shot in enumerate(shots, start=1):
        plate = settings.assets_dir / f"{shot.refs[0]}.png"
        dest = settings.clips_dir / f"{clip_name(shot.id)}.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        # 剧照即首帧：拷一份到 clip 目录，clip 的 --skip-image 路径会直接上传它。
        if not args.dry_run:
            shutil.copyfile(plate, dest)

        core = project_mod.shot_core(project, shot)
        # 首帧就是剧照，没有参考图可编号：把 {P1} 换成「首帧里的人」，
        # 否则模型会把 {P1} 当成要画进画面的文字。
        core = (core.replace("the same woman from {P1}", "the same woman as the first frame")
                    .replace("from {P1}", "from the first frame")
                    .replace("in {P1}", "in the first frame")
                    .replace("{P1}", "the first frame"))
        print(f"\n[{index}/{len(shots)}] {shot.id} {shot.title}"
              f"（{shot.frames} 帧 / {shot.duration:.3f}s，首帧 {plate.name}）")
        result = clip_mod.run_clip(
            client,
            settings,
            core=core,
            name=clip_name(shot.id),
            frames=shot.frames,
            video_res=override_res or shot.video_res,
            motion=shot.motion,
            soundscape=shot.sound,
            style=style,
            skip_image=True,
            skip_existing=not args.force,
            guard=True,
            allow_shorter=False,
            dry_run=args.dry_run,
            log=lambda s: print("  " + s, flush=True),
        )
        if args.dry_run:
            print("  --- 视频提示词 ---")
            print("  " + (result.prompts.video if result.prompts else "").replace("\n", "\n  "))
            continue
        if result.ok:
            ok.append(shot.id)
            print(f"  OK {result.video}（{result.seconds:.1f}s）")
        else:
            failed.append((shot.id, result.detail))
            print(f"  FAIL {shot.id}：{result.detail}")

    if not args.dry_run:
        print(f"\n完成 {len(ok)}/{len(shots)} 段，用时 {time.time() - started:.1f}s")
        if failed:
            for shot_id, detail in failed:
                print(f"  失败 {shot_id}：{detail}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
