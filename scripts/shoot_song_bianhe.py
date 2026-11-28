#!/usr/bin/env python3
"""《汴河荷风》分段拍摄：先出 9 张首帧，再从首帧出 9 段带原生音效的视频。

为什么不用 ``h3 project run`` 一条龙
--------------------------------
16GB 内存装不下 H3 的 27GB 权重，连续跑图会把物理内存吃光（实测进程
PrivateMemory 冲到 20GB，单张图从 60s 变成 10 分钟还在换页）。这条路
把「图」和「视频」分成两个阶段，中间重启 ComfyUI；视频阶段默认每镜
重启一次，用 45s 的启动时间换每一镜都从干净显存/内存开始。

产物仍然落在 ``work/clip/song-bianhe@song-bianhe-Sxx.{png,mp4}``，
和 ``h3 project run`` 的命名一致，后面的装配脚本不用改。

用法::

    python scripts/shoot_song_bianhe.py --stage frames
    python scripts/shoot_song_bianhe.py --stage frames --only S02 --force
    python scripts/shoot_song_bianhe.py --stage videos --only S02
    python scripts/shoot_song_bianhe.py --stage videos --restart-each
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h3 import clip, console, graphs, prompts, session, styles  # noqa: E402
from h3 import project as project_mod  # noqa: E402
from h3 import project_runner  # noqa: E402
from h3.client import ComfyClient  # noqa: E402
from h3.config import Settings  # noqa: E402

console.configure_stdio()

PROJECT_NAME = "song-bianhe"


def _prefix(project: project_mod.Project, pack) -> str:
    return styles.with_style_suffix(project.name, pack, explicit=True)


def _refs_for(shot, settings: Settings) -> list[Path]:
    paths = []
    for ref_id in shot.asset_refs:
        path = settings.assets_dir / f"{ref_id}.png"
        if not path.is_file():
            raise SystemExit(f"{shot.id} 缺参考图：{path}")
        paths.append(path)
    return paths


def _ref_side(shot, default: int) -> int:
    """双参考图再压一档：条件序列长度是单图的两倍。"""
    if default <= 0:
        return 0
    return max(512, default - 128) if len(shot.asset_refs) >= 2 else default


def _maybe_restart(settings: Settings, index: int, every: int, log) -> None:
    if every > 0 and index > 0 and index % every == 0:
        log(f"  重启 ComfyUI（每 {every} 镜一次，清内存碎片）")
        session.comfy_restart(settings, log=log)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="《汴河荷风》分段拍摄")
    parser.add_argument("--stage", choices=("frames", "videos"), required=True)
    parser.add_argument("--only", default="", help="只跑这些镜，逗号分隔（S02,S07A）")
    parser.add_argument("--force", action="store_true", help="已有产物也重跑")
    parser.add_argument("--ref-max-side", type=int, default=768,
                        help="参考图长边上限（默认 768；双参考图自动再减 128）")
    parser.add_argument("--restart-each", action="store_true",
                        help="视频阶段每镜前重启 ComfyUI（8GB 卡推荐）")
    parser.add_argument("--restart-every", type=int, default=0,
                        help="每 N 镜重启一次（图阶段推荐 3；0=不重启）")
    args = parser.parse_args(argv)

    settings = Settings()
    settings.ensure_dirs()
    project = project_mod.load_project(PROJECT_NAME)
    pack = prompts.resolve_style_pack(project.style)
    prefix = _prefix(project, pack)
    client = ComfyClient(settings.server)

    only = {s.strip().upper() for s in args.only.split(",") if s.strip()}
    shots = [s for s in project.shots if not only or s.id.upper() in only]
    if not shots:
        raise SystemExit("--only 没有命中任何镜头")

    if not session.wait_ready(client, log=print):
        print("ComfyUI 未就绪", file=sys.stderr)
        return 1

    print(f"=== {project.title} · {args.stage} · {len(shots)} 镜 ===")
    total_started = time.time()
    failed: list[str] = []

    for index, shot in enumerate(project.shots):
        if shot not in shots:
            continue
        name = f"{prefix}-{shot.id}"
        image_path = settings.clips_dir / f"{name}.png"
        video_path = settings.clips_dir / f"{name}.mp4"

        if args.stage == "frames" and image_path.is_file() and not args.force:
            print(f"  SKIP {shot.id}  首帧已存在")
            continue
        if args.stage == "videos" and video_path.is_file() and not args.force:
            print(f"  SKIP {shot.id}  视频已存在")
            continue

        _maybe_restart(settings, index, args.restart_every, print)
        if args.stage == "videos" and args.restart_each and index > 0:
            print("  重启 ComfyUI（视频阶段每镜一次）")
            session.comfy_restart(settings, log=print)

        core = project_mod.shot_core(project, shot)
        video_prompt = project_runner.shot_video_prompt(
            shot, index + 1, style=pack, core=core,
        )
        started = time.time()
        print(f"\n--- {shot.id} · {shot.title} ---")

        if args.stage == "frames":
            if args.force or not image_path.is_file():
                result = clip.run_clip(
                    client, settings,
                    core=core,
                    name=name,
                    refs=_refs_for(shot, settings),
                    frames=shot.frames,
                    seed=shot.seed,
                    motion=shot.motion,
                    video_prompt=video_prompt,
                    soundscape=shot.sound or None,
                    style=pack,
                    width=shot.width,
                    height=shot.height,
                    video_res=shot.video_res,
                    ref_max_side=_ref_side(shot, args.ref_max_side),
                    allow_shorter=False,
                    image_only=True,
                    guard=True,
                    log=print,
                )
            else:
                result = None
        else:
            if not image_path.is_file():
                print(f"  ERROR {shot.id} 缺首帧：{image_path}", file=sys.stderr)
                failed.append(shot.id)
                continue
            result = clip.run_clip(
                client, settings,
                core=core,
                name=name,
                refs=(),
                frames=shot.frames,
                seed=shot.seed,
                motion=shot.motion,
                video_prompt=video_prompt,
                soundscape=shot.sound or None,
                style=pack,
                width=shot.width,
                height=shot.height,
                video_res=shot.video_res,
                allow_shorter=False,
                skip_image=True,
                guard=True,
                log=print,
            )

        elapsed = time.time() - started
        ok = result is not None and result.ok
        target = image_path if args.stage == "frames" else video_path
        if ok and target.is_file():
            print(f"  OK   {shot.id}  {elapsed:.1f}s  {target.name}")
        else:
            detail = result.detail if result is not None else "首帧已存在"
            print(f"  FAIL {shot.id}  {elapsed:.1f}s  {detail}", file=sys.stderr)
            failed.append(shot.id)

    print(f"\n=== 完成：{len(shots) - len(failed)}/{len(shots)}，"
          f"总耗时 {time.time() - total_started:.1f}s ===")
    if failed:
        print("失败：" + ", ".join(failed), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
