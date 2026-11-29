"""《屏幕里的末日》拍摄脚本：定妆 / 首帧 / 视频三段式。

为什么不用 `h3 project run` 一条龙：
- 8GB 卡上「首帧图 + 视频」连续跑容易换页，首帧必须先看一遍再烧视频；
- 本项目人物近景多，首帧脸不对就要换 seed，先出图能省掉整段视频；
- 成片是 14 段 EDL，不是通用 concat，最终装配走
  `scripts/assemble_office_disaster.py`。

用法::

    python scripts/shoot_office_disaster.py --stage assets
    python scripts/shoot_office_disaster.py --stage frames --only S01 --ref-max-side 512
    python scripts/shoot_office_disaster.py --stage videos --only S01 --ref-max-side 512
    python scripts/shoot_office_disaster.py --stage all --only S01

产物：
    work/assets/P*.png             定妆 / 站位 / 道具锚点
    work/clip/office/S*.png        每镜首帧
    work/clip/office/S*.mp4        每镜视频（含 H3 原生对白与环境声）
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from h3 import project as project_mod  # noqa: E402
from h3 import prompts as prompts_mod  # noqa: E402
from h3 import runner as runner_mod  # noqa: E402
from h3 import session  # noqa: E402
from h3.client import ComfyClient  # noqa: E402
from h3.clip import run_clip  # noqa: E402
from h3.config import Settings  # noqa: E402
from h3.project_runner import shot_video_prompt  # noqa: E402

PROJECT = project_mod.load_project("office_screen_disaster")
STYLE = prompts_mod.resolve_style_pack(PROJECT.style)
CLIP_DIR = "office"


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


def stage_assets(settings: Settings, client: ComfyClient, only: str | None, force: bool, seed_bump: int) -> None:
    runner_mod.run_assets(
        client, settings,
        only=_ids(only), skip=None, resume=not force, seed_bump=seed_bump,
        assets=PROJECT.assets,
        default_style=STYLE,
        log=print,
    )


def stage_frames(settings: Settings, client: ComfyClient, only: str | None, force: bool, ref_side: int) -> None:
    for shot in _selected(only):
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
            width=shot.width,
            height=shot.height,
            video_res=shot.video_res,
            ref_max_side=ref_side,
            image_only=True,
            guard=True,
            log=print,
        )
        print(f"[{'OK' if result.ok else 'FAIL'}] {shot.id} {result.detail}")
        if not result.ok:
            raise SystemExit(1)


def stage_videos(settings: Settings, client: ComfyClient, only: str | None, force: bool, ref_side: int, seed_bump: int = 0) -> None:
    for index, shot in enumerate(PROJECT.shots, start=1):
        if only and shot.id.upper() not in _ids(only):
            continue
        name = f"{CLIP_DIR}/{shot.id}"
        image_path = settings.clips_dir / f"{name}.png"
        video_path = settings.clips_dir / f"{name}.mp4"
        if not image_path.is_file():
            raise SystemExit(f"{shot.id} 首帧不存在：{image_path}")
        if video_path.is_file() and not force:
            print(f"[skip] {shot.id} 视频已存在：{video_path}")
            continue
        core = project_mod.shot_core(PROJECT, shot)
        prompt = shot_video_prompt(shot, index, style=STYLE, core=core)
        print(f"\n=== {shot.id} 视频 · {shot.title} · {shot.frames} 帧 ===")
        session.release_vram(client)
        time.sleep(2)
        result = run_clip(
            client, settings,
            core=core,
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
    parser = argparse.ArgumentParser(description="屏幕里的末日 · 分阶段拍摄")
    parser.add_argument("--stage", required=True, choices=["assets", "frames", "videos", "all"])
    parser.add_argument("--only", default=None, help="镜头 id / 资产 id，逗号分隔")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--ref-max-side", type=int, default=0)
    parser.add_argument("--seed-bump", type=int, default=0)
    args = parser.parse_args()

    settings = Settings()
    client = ComfyClient(settings.server)
    if args.stage in ("assets", "all"):
        stage_assets(settings, client, args.only, args.force, args.seed_bump)
    if args.stage in ("frames", "all"):
        stage_frames(settings, client, args.only, args.force, args.ref_max_side)
    if args.stage in ("videos", "all"):
        stage_videos(settings, client, args.only, args.force, args.ref_max_side, args.seed_bump)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
