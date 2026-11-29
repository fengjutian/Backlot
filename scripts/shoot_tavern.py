"""《娘子，我爱你》拍摄脚本：定妆 / 首帧 / 五段素材。

为什么不用 `h3 project run` 一条龙：
- 24 秒固定机位拆成四段，S01B/C/D 的首帧必须是**上一段视频的末帧本身**，
  不能再让 H3-Image 重画一遍（重画就会漂脸、漂桌面）；
- 8GB 卡上首帧图与视频必须分阶段跑，出图后先看一遍再烧视频；
- 成片要统一时间压缩到 30.000s，走 `scripts/assemble_tavern.py`。

用法::

    python scripts/shoot_tavern.py --stage assets
    python scripts/shoot_tavern.py --stage frames --ref-max-side 640
    python scripts/shoot_tavern.py --stage videos --only S01A --ref-max-side 512
    python scripts/shoot_tavern.py --stage videos

产物：
    work/assets/A1.png / B1.png          定妆
    work/clip/tavern/S01A.png ...         每段首帧
    work/clip/tavern/S01A.mp4 ...         每段视频（含 H3 原生对白与环境声）
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from h3 import assemble as assemble_mod  # noqa: E402
from h3 import project as project_mod  # noqa: E402
from h3 import prompts as prompts_mod  # noqa: E402
from h3 import runner as runner_mod  # noqa: E402
from h3 import session  # noqa: E402
from h3.client import ComfyClient  # noqa: E402
from h3.clip import run_clip  # noqa: E402
from h3.config import Settings  # noqa: E402
from h3.project_runner import extract_last_frame  # noqa: E402

PROJECT = project_mod.load_project("tavern_couple")
STYLE = prompts_mod.resolve_style_pack(PROJECT.style)
CLIP_DIR = "tavern"
IMAGE_RES = (1536, 864)

#: 连续镜头的接力关系：后一段必须从上一段末帧长出来。
RELAY_PREV = {"S01B": "S01A", "S01C": "S01B", "S01D": "S01C"}
#: 需要单独生成首帧的镜头（其余从上一段末帧复制）。
FRAME_SHOTS = ("S01A", "S02")


def _ids(raw: str | None) -> set[str] | None:
    if not raw:
        return None
    return {x.strip().upper() for x in raw.split(",") if x.strip()}


def _selected(raw: str | None) -> list:
    want = _ids(raw)
    shots = list(PROJECT.shots)
    if want is None:
        return shots
    picked = [s for s in shots if s.id.upper() in want]
    if not picked:
        raise SystemExit(f"--only {raw!r} 没有命中任何镜头")
    return picked


def _refs(shot) -> list[Path]:
    settings = Settings()
    refs = []
    for ref_id in shot.asset_refs:
        path = settings.assets_dir / f"{ref_id}.png"
        if not path.is_file():
            raise SystemExit(f"缺少参考资产：{path}")
        refs.append(path)
    return refs


def stage_assets(
    settings: Settings, client: ComfyClient, only: str | None,
    force: bool, seed_bump: int,
) -> None:
    runner_mod.run_assets(
        client, settings,
        only=_ids(only), skip=None, resume=not force, seed_bump=seed_bump,
        assets=PROJECT.assets,
        default_style=STYLE,
        log=print,
    )


def stage_frames(
    settings: Settings, client: ComfyClient, only: str | None,
    force: bool, ref_side: int,
) -> None:
    for shot in _selected(only):
        if shot.id not in FRAME_SHOTS:
            print(f"[skip] {shot.id} 的首帧来自上一段末帧，不单独生成")
            continue
        name = f"{CLIP_DIR}/{shot.id}"
        image_path = settings.clips_dir / f"{name}.png"
        if image_path.is_file() and not force:
            print(f"[skip] {shot.id} 首帧已存在：{image_path}")
            continue
        core = project_mod.shot_core(PROJECT, shot)
        refs = _refs(shot)
        print(f"\n=== {shot.id} 首帧 · {shot.title} · refs={[p.name for p in refs]} ===")
        result = run_clip(
            client, settings,
            core=core,
            name=name,
            refs=refs,
            frames=shot.frames,
            seed=shot.seed,
            style=STYLE,
            width=IMAGE_RES[0],
            height=IMAGE_RES[1],
            video_res=shot.video_res,
            ref_max_side=ref_side,
            image_only=True,
            guard=True,
            log=print,
        )
        print(f"[{'OK' if result.ok else 'FAIL'}] {shot.id} {result.detail}")
        if not result.ok:
            raise SystemExit(1)


def _relay_into(settings: Settings, shot, force: bool) -> bool:
    """把上一段视频的末帧复制成这一段的视频首帧。返回 True = 可以跳过。"""
    name = f"{CLIP_DIR}/{shot.id}"
    image_path = settings.clips_dir / f"{name}.png"
    prev_id = RELAY_PREV.get(shot.id)
    if prev_id is None:
        return False
    prev_video = settings.clips_dir / f"{CLIP_DIR}/{prev_id}.mp4"
    if not prev_video.is_file():
        raise SystemExit(f"{shot.id} 需要 {prev_id}.mp4 的末帧，但文件不存在")
    if image_path.is_file() and not force:
        print(f"[skip] {shot.id} 首帧已存在：{image_path}")
        return True
    ffmpeg = assemble_mod.find_ffmpeg(None)
    print(f"  从 {prev_id}.mp4 抽末帧 -> {image_path.name}")
    extract_last_frame(ffmpeg, prev_video, image_path, at=shot.relay_at)
    return True


def stage_videos(
    settings: Settings, client: ComfyClient, only: str | None,
    force: bool, ref_side: int, seed_bump: int = 0, dry_run: bool = False,
) -> None:
    # 必须按项目顺序跑：后一段依赖前一段的末帧。
    for index, shot in enumerate(PROJECT.shots, start=1):
        if only and shot.id.upper() not in _ids(only):
            continue
        name = f"{CLIP_DIR}/{shot.id}"
        image_path = settings.clips_dir / f"{name}.png"
        video_path = settings.clips_dir / f"{name}.mp4"
        if shot.id in RELAY_PREV:
            _relay_into(settings, shot, force)
        if not image_path.is_file():
            raise SystemExit(f"{shot.id} 首帧不存在：{image_path}")
        if video_path.is_file() and not force and not dry_run:
            print(f"[skip] {shot.id} 视频已存在：{video_path}")
            continue
        prompt = shot.video_prompt
        if not prompt:
            raise SystemExit(f"{shot.id} 没有 video_prompt")
        print(f"\n=== {shot.id} 视频 · {shot.title} · {shot.frames} 帧 ===")
        if dry_run:
            print(prompt)
            continue
        session.release_vram(client)
        time.sleep(2)
        result = run_clip(
            client, settings,
            core=shot.core,
            name=name,
            refs=[],
            frames=shot.frames,
            seed=shot.seed + seed_bump,
            motion=shot.motion,
            video_prompt=prompt,
            soundscape=shot.sound or None,
            style=STYLE,
            width=shot.width,
            height=shot.height,
            video_res=shot.video_res,
            ref_max_side=ref_side,
            skip_image=True,
            allow_shorter=False,
            guard=True,
            log=print,
        )
        print(f"[{'OK' if result.ok else 'FAIL'}] {shot.id} {result.detail}")
        if not result.ok:
            raise SystemExit(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="娘子，我爱你 · 分阶段拍摄")
    parser.add_argument("--stage", required=True, choices=["assets", "frames", "videos", "all"])
    parser.add_argument("--only", default=None, help="镜头 id / 资产 id，逗号分隔")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--ref-max-side", type=int, default=0)
    parser.add_argument("--seed-bump", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    settings = Settings()
    client = ComfyClient(settings.server)
    if args.stage in ("assets", "all"):
        stage_assets(settings, client, args.only, args.force, args.seed_bump)
    if args.stage in ("frames", "all"):
        stage_frames(settings, client, args.only, args.force, args.ref_max_side)
    if args.stage in ("videos", "all"):
        stage_videos(settings, client, args.only, args.force,
                     args.ref_max_side, args.seed_bump, args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
