"""深渊潮汐 · 15 秒一镜到底（东方古建筑 / 鲸尾女仆 / 水术）

一条参考提示词的落地脚本：`<Picture 1>` 是开场首帧，`<Picture 2>` 是人物定妆。
本地 H3 的图生视频只吃首帧，所以定妆照先画、再用它把首帧画准，
视频只从首帧出发，用一条 362 帧（15.08s）的长镜完成全部六个节拍。

用法：
    python scripts/shoot_abyssal_tide.py sheet                 # 人物定妆 <Picture 2>
    python scripts/shoot_abyssal_tide.py frame --seed 41001    # 开场首帧 <Picture 1>
    python scripts/shoot_abyssal_tide.py test                  # 73 帧试片（3.04s）
    python scripts/shoot_abyssal_tide.py full                  # 362 帧完整长镜
    python scripts/shoot_abyssal_tide.py deliver               # 15.000s / 1080p
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h3 import clip as clip_mod  # noqa: E402
from h3.client import ComfyClient  # noqa: E402
from h3.config import Settings  # noqa: E402

NAME = "abyssal-tide"
SHEET_NAME = "abyssal-tide-sheet"
RES = (1024, 576)
SHEET_RES = (1024, 1536)
FRAME_RES = (1536, 864)
TEST_FRAMES = 73          # 3.042s
FULL_FRAMES = 362         # 15.083s → 交付裁到 15.000s
TARGET_LUFS = -20.0
STYLE = "abyssal-tide"

SHEET_PROMPT = (
    "Full-body casting reference photograph of a 22-year-old Chinese woman, tall "
    "and slender with a full feminine figure and very long legs, a delicate oval "
    "face with soft cheekbones, deep amber-brown almond eyes, a small straight "
    "nose, natural full lips, pale translucent skin with visible fine texture, "
    "long glossy dark chestnut-brown hair in loose waves falling past her waist, "
    "wearing a deep navy-blue off-shoulder maid dress with a white lace sweetheart "
    "neckline, short sheer white puff sleeves, a white lace maid headband in her "
    "hair, a white lace choker, a short deep-blue pleated skirt, a white apron "
    "tied at the waist with a large white bow, white thigh-high stockings and "
    "chunky black platform high heels, and a smooth deep blue-grey whale tail "
    "with a broad horizontal fluke attached at the small of her back, curving out "
    "behind her legs; she stands in a three-quarter view with her face to the "
    "camera, her arms relaxed, a calm cool expression; plain dark grey seamless "
    "studio backdrop, soft cold key light from the front left and a warm white "
    "rim light from behind, her full figure from the top of her head to the tips "
    "of her heels in frame, 85mm lens, sharp focus, natural skin texture, fine "
    "35mm grain, 2:3 vertical framing"
)

FRAME_PROMPT = (
    "Medium-full cinematic film still, the opening frame of a continuous take, "
    "live-action Eastern fantasy, cold blue-grey pre-dawn light. The same young "
    "woman from {P1}, a 22-year-old Chinese woman, tall and slender with a full "
    "figure and very long legs, long glossy dark chestnut-brown hair in voluminous "
    "loose waves, deep amber-brown eyes, pale skin with fine texture, bare-faced "
    "with minimal makeup, wearing a deep navy-blue off-shoulder maid dress with a "
    "white lace sweetheart neckline, short sheer white puff sleeves, a white lace "
    "maid headband, a white lace choker, a short deep-blue pleated skirt, a white "
    "apron with a large white bow, white thigh-high stockings, chunky black "
    "platform high heels and a smooth deep blue-grey whale tail with a broad fluke "
    "behind her legs; she stands on a high wet stone terrace of a vast dark "
    "Chinese palace, above a slow sea of ink-black cloud, dark tiled roofs, carved "
    "stone balustrades and a distant gate tower receding into blue mist behind "
    "her; her body angled three-quarters toward camera right, her right arm "
    "extended forward at chest height with her palm open and fingers relaxed, her "
    "head turned a little toward screen left, her eyes following a fast whip of "
    "water, a cool alert expression; a transparent glassy ribbon of water cuts "
    "diagonally across the lower-left foreground close to the lens, its surface "
    "dark and refractive with one thin bright edge and a few fine droplets, a "
    "second thin arc of water spiraling around her open palm, clear and glassy; a "
    "warm white backlight from behind her right shoulder rims her hair, the white "
    "lace and the water; wet stone mirrors the cold sky, 35mm cinema lens, "
    "medium-full framing from the knees up, shallow depth of field with her face "
    "tack sharp, natural skin texture with visible pores, fine 35mm grain, muted "
    "cold grade"
)

VIDEO_PROMPT = """\
integrated_multimodal_description: [Shot 1] Live-action Eastern fantasy feature film, one unbroken 15-second take, 35mm, cold blue-grey palette with a warm white backlight. The shot begins exactly on the first frame: a tall young woman in a deep navy off-shoulder maid dress with white lace, a white lace headband and choker, long wavy dark chestnut hair, white thigh-high stockings, chunky platform heels and a smooth deep blue-grey whale tail, standing on the wet stone terrace of a dark ancient Chinese palace above a sea of ink-black cloud. A fast transparent ribbon of water whips across the lower-left foreground close to the lens, throwing tiny droplets and refracted highlights. 0-2s: the camera arcs quickly to the right and drops slightly, skimming past her outstretched open right hand; her eyes and head follow the water, her long curls swinging with the turn, and her fingers hook inward, pulling the stream into a bright curve. 2-4s: the camera keeps orbiting her right side at close distance; she turns her upper body with her shoulders leading, glances at the water passing her, then snaps her head back to look straight into the lens, her hair sweeping behind her shoulder and catching a warm white rim light through the tips and the lace headband; the camera holds the look for a beat, then glides to her front three-quarter. 4-7s: she spins once, light on her feet, her skirt, apron bow, hair and whale tail lagging in layers; her left hand draws an arc up from her waist, her right hand opens outward, and the water on both sides gathers into several huge transparent bands coiling around her; the camera orbits with the spin and sinks to a low angle, then at seven seconds she lands facing three-quarters to camera, her long legs and heels planting, her right palm pushing forward with a dense core of dark sea water. 7-10s: her eyes sharpen, her weight shifts forward and she pushes her right arm out; the core detonates into a spiral shockwave of seawater, huge waves rising on both sides and rushing past the camera with real volume, refraction, turbulence and fine spray; the camera retreats fast and arcs right as spray flicks the lens; her hair, skirt, apron, stockings and whale tail stream backward in the pressure; the ink clouds tear open and a dark Eastern palace appears in the blue-white water light. 10-13s: she steps lightly back and sideways with the residual spin, sweeps her right hand outward and turns her wrist, drawing the spent water back; the great bands coil around her tall slender body in complex transparent arcs as the camera follows her sideways and swings back to the front. 13-15s: she closes her fingers; the water slows and breaks into countless suspended droplets; she settles, tilts her head slightly and looks into the lens, her hair and skirt falling back, the whale tail swaying slowly; the camera pushes in smoothly and stops in a low close shot of her face and shoulders, warm backlight through the last droplets on her skin, lace, hair and navy sweetheart neckline, her expression cool, soft and quietly confident, a very small smile, then holds still for the last half second. The camera moves continuously around the same woman, no cuts, no dissolves, no white flashes, no full-frame occlusion, her face stays clear and her identity stays exactly the same.

overall_soundscape: fast water shearing past the lens with a bright hiss and light wind pressure; water coiling around her, silk and hair brushing the air; a low resonant hum as the spiral gathers; a huge seawater explosion with a deep boom and rushing turbulence; droplets pattering and water spiraling down; then the water settling into a soft lapping hush. No music, no narration, no dialogue.

non_diegetic_music: N/A
"""


def _settings() -> Settings:
    import dataclasses

    settings = dataclasses.replace(Settings(), timeout=7200)
    settings.ensure_dirs()
    return settings


def _log(message: str) -> None:
    print(message, flush=True)


def _client(settings: Settings) -> ComfyClient:
    return ComfyClient(settings.server)


def phase_sheet(settings: Settings, seed: int, name: str) -> int:
    result = clip_mod.run_clip(
        _client(settings), settings,
        core=SHEET_PROMPT,
        name=name,
        frames=22,
        width=SHEET_RES[0],
        height=SHEET_RES[1],
        style=STYLE,
        seed=seed,
        image_only=True,
        guard=True,
        log=_log,
    )
    if not result.ok:
        _log(f"失败：{result.detail}")
        return 1
    _log(f"完成：{result.image}  ({result.seconds:.1f}s)")
    return 0


def phase_frame(settings: Settings, seed: int, name: str, ref: Path) -> int:
    result = clip_mod.run_clip(
        _client(settings), settings,
        core=FRAME_PROMPT,
        name=name,
        refs=(ref,),
        frames=22,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        style=STYLE,
        seed=seed,
        image_only=True,
        ref_max_side=1280,
        guard=True,
        log=_log,
    )
    if not result.ok:
        _log(f"失败：{result.detail}")
        return 1
    _log(f"完成：{result.image}  ({result.seconds:.1f}s)")
    return 0


def phase_video(settings: Settings, seed: int, frames: int, source: Path) -> int:
    """把 source 当作首帧，跑图生视频。"""
    target = settings.clips_dir / f"{NAME}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != target.resolve():
        shutil.copyfile(source, target)
    _log(f"首帧：{source}")
    _log(f"视频：{frames} 帧 = {frames / 24:.3f}s  seed {seed}  {RES[0]}×{RES[1]}")
    result = clip_mod.run_clip(
        _client(settings), settings,
        core=FRAME_PROMPT,
        name=NAME,
        frames=frames,
        width=RES[0],
        height=RES[1],
        video_res=RES,
        video_prompt=VIDEO_PROMPT,
        style=STYLE,
        seed=seed,
        normalize_lufs=TARGET_LUFS,
        skip_image=True,
        allow_shorter=False,
        guard=True,
        log=_log,
    )
    if not result.ok:
        _log(f"失败：{result.detail}")
        return 1
    detail = f"，降级 {'/'.join(result.degraded)}" if result.degraded else ""
    _log(f"完成：{result.video}  {result.frames} 帧 = {result.duration:.3f}s  "
         f"({result.seconds:.1f}s{detail})")
    return 0


def phase_deliver(settings: Settings) -> int:
    from h3.assemble import find_ffmpeg, run

    src = settings.clips_dir / f"{NAME}.mp4"
    if not src.is_file():
        _log(f"找不到片段：{src}")
        return 1
    dest = settings.film_dir / "深渊潮汐_15s_1080p.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    exe = find_ffmpeg(None)
    _log(f"交付：{src.name} → {dest.name}")
    run([
        exe, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-t", "15.0",
        "-vf", "scale=1920:1080:flags=lanczos,unsharp=5:5:0.5:5:5:0.0",
        "-c:v", "libx264", "-preset", "slow", "-crf", "18",
        "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(dest),
    ])
    _log(f"完成：{dest}  ({dest.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="深渊潮汐 15 秒一镜到底")
    parser.add_argument("phase", choices=["sheet", "frame", "test", "full", "deliver"])
    parser.add_argument("--seed", type=int, default=41000)
    parser.add_argument("--name", default=None)
    parser.add_argument("--ref", default=None, help="frame 阶段的定妆参考图")
    parser.add_argument("--from-frame", default=None, help="video 阶段的首帧图")
    args = parser.parse_args(argv)

    settings = _settings()
    if args.phase == "sheet":
        return phase_sheet(settings, args.seed, args.name or SHEET_NAME)
    if args.phase == "frame":
        ref = Path(args.ref) if args.ref else settings.clips_dir / f"{SHEET_NAME}.png"
        return phase_frame(settings, args.seed, args.name or "abyssal-tide-frame", ref)
    if args.phase in ("test", "full"):
        default = settings.clips_dir / "abyssal-tide-frame.png"
        source = Path(args.from_frame) if args.from_frame else default
        frames = TEST_FRAMES if args.phase == "test" else FULL_FRAMES
        return phase_video(settings, args.seed, frames, source)
    return phase_deliver(settings)


if __name__ == "__main__":
    raise SystemExit(main())
