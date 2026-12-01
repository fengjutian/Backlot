"""深渊潮汐 · 15 秒一镜到底（东方古建筑 / 鲸尾女仆 / 水术）

一条参考提示词的落地脚本：`<Picture 1>` 是开场首帧，`<Picture 2>` 是人物定妆。
本地 H3 的图生视频只吃首帧，所以定妆照先画、再用它把首帧画准；结尾再画一张
正面特写当长镜 B 的尾帧，把脸钉死。

8 GB 卡上 362 帧一次生成要 4 小时（4/8 步就 2 小时），所以拆成
175 + 192 帧两段末帧接力：A 的末帧就是 B 的首帧，接点藏在 7.292s 的漩涡爆炸里。

用法：
    python scripts/shoot_abyssal_tide.py sheet                 # 人物定妆 <Picture 2>
    python scripts/shoot_abyssal_tide.py frame --seed 41002    # 开场首帧 <Picture 1>
    python scripts/shoot_abyssal_tide.py end                   # 结尾锚定图（B 的尾帧）
    python scripts/shoot_abyssal_tide.py part-a                # 175 帧（7.292s）
    python scripts/shoot_abyssal_tide.py part-b                # 192 帧（8.000s），首帧=A 末帧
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
PART_A_FRAMES = 175       # 7.292s
PART_B_FRAMES = 192       # 8.000s → 合计 15.292s，交付裁到 15.000s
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

PART_A_PROMPT = """\
integrated_multimodal_description: [Shot 1] Live-action Eastern fantasy feature film, 35mm, cold blue-grey pre-dawn, one continuous camera move. The shot begins exactly on the first frame: a tall young woman in a deep navy off-shoulder maid dress with white lace, a white lace headband and choker, long wavy dark chestnut hair, white thigh-high stockings, chunky platform heels and a smooth deep blue-grey whale tail, on a wet stone terrace of a dark Chinese palace above a sea of ink-black cloud, a transparent glassy ribbon of water cutting across the lower-left foreground close to the lens. 0-2s: the camera skims low past her outstretched right hand and arcs quickly to her right, staying close; her eyes and head follow the water, her curls swinging, her fingers hook inward and pull the stream into a bright curve. 2-4s: the camera keeps circling her right side; she turns her upper body with her shoulders leading, glances at the water passing her, then snaps her head back to the lens, her hair sweeping behind her shoulder, warm backlight through the tips and the lace; the camera holds the look and glides to her front three-quarter. 4-6.5s: she spins once, her skirt, apron bow, hair and whale tail lagging in layers, her left hand drawing an arc up from her waist and her right hand opening outward; the water on both sides gathers into huge transparent bands coiling around her; the camera orbits with the spin and sinks to a low angle. 6.5-7.5s: she lands facing three-quarters to camera, her long legs and heels planting, her right palm pushing forward as a dense dark core of seawater forms in front of it, her eyes sharpening, her body coiled and ready; she holds that pose on the final frame, just before the release, the camera settling low and close. The camera moves continuously around the same woman, no cuts, no dissolves, no white flashes, her face stays clear and her identity stays exactly the same.

overall_soundscape: fast water shearing past the lens with a bright hiss and light wind pressure; water coiling around her, silk and hair brushing the air; a low resonant hum as the spiral gathers and the core forms. No music, no narration, no dialogue.

non_diegetic_music: N/A
"""

PART_B_PROMPT = """\
integrated_multimodal_description: [Shot 1] Live-action Eastern fantasy feature film, 35mm, cold blue-grey pre-dawn, one continuous camera move. The shot begins exactly on the first frame: the same tall young woman in the deep navy off-shoulder maid dress, white lace headband and choker, long wavy dark chestnut hair, white thigh-high stockings, chunky platform heels and deep blue-grey whale tail, low on the wet stone terrace of a dark Chinese palace, her right palm forward holding a dense dark core of seawater, her eyes sharp. 0-1.5s: the core detonates; a spiral shockwave of real seawater erupts toward the camera, huge waves rising on both sides, the camera retreats fast and arcs right, fine spray flicking the lens. 1.5-4s: the waves rush past the lens with volume, refraction, foam, turbulence and torn spray; her hair, skirt, apron, stockings and whale tail stream backward in the pressure; the ink clouds tear open and a dark Eastern palace appears in the blue-white water light, the terrace still floating above an endless sea of ink-black cloud. 4-6s: she steps lightly back and sideways with the residual spin, sweeps her right hand outward and turns her wrist, drawing the spent water back; the great bands coil around her tall body in complex transparent arcs as the camera follows sideways and swings back to the front. 6-7.5s: she closes her fingers, the water slows and breaks into countless suspended droplets, she settles, tilts her head and looks into the lens, her hair and skirt falling, the tail swaying; the camera pushes in smoothly and stops in a low close shot of her face and shoulders, warm backlight through the last droplets on her skin, lace, hair and navy sweetheart neckline; her face is the same narrow oval face as the opening frame, bare-faced with pale natural lips, her expression cool and proud, her lips closed with the faintest trace of a smile, then holds still. The camera moves continuously, no cuts, no dissolves, no white flashes, her face stays clear and exactly the same woman.

overall_soundscape: a huge seawater explosion with a deep boom and rushing turbulence; water crashing past the lens, foam hissing, droplets pattering; a long low rumble fading into a soft lapping hush. No music, no narration, no dialogue.

non_diegetic_music: N/A
"""


END_PROMPT = (
    "Close shot from the chest up, low camera, of the same young woman from {P1}, "
    "a 22-year-old Chinese woman, a narrow oval face with soft cheekbones, deep "
    "amber-brown almond eyes, a small straight nose, pale natural lips, pale "
    "translucent skin with visible fine texture and fine pores, bare-faced with "
    "minimal makeup, long glossy dark chestnut-brown hair in loose waves, a white "
    "lace maid headband, a white lace choker, a deep navy-blue off-shoulder maid "
    "dress with a white lace sweetheart neckline and short sheer white puff "
    "sleeves, a few fine water droplets on her hair and skin; she stands on the "
    "same wet stone terrace above an endless sea of ink-black cloud, the dark "
    "palace balustrade and tiled roofs softly out of focus behind her, cold "
    "blue-grey pre-dawn, a warm white backlight from behind her right shoulder "
    "rimming her hair and the white lace; she faces the camera with a calm, cool, "
    "proud expression, her lips closed with the faintest trace of a smile, her "
    "gaze level and steady; 85mm lens, shallow depth of field on her eyes, "
    "natural skin texture, fine 35mm grain, 16:9 cinema framing"
)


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


def phase_end(settings: Settings, seed: int, ref: Path) -> int:
    result = clip_mod.run_clip(
        _client(settings), settings,
        core=END_PROMPT,
        name=f"{NAME}-end",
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


def phase_video(settings: Settings, name: str, seed: int, frames: int,
                source: Path, prompt: str, last_frame: Path | None = None) -> int:
    """把 source 当作首帧，跑一段图生视频。"""
    target = settings.clips_dir / f"{name}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != target.resolve():
        shutil.copyfile(source, target)
    _log(f"首帧：{source}")
    _log(f"视频：{name}  {frames} 帧 = {frames / 24:.3f}s  seed {seed}  {RES[0]}×{RES[1]}")
    result = clip_mod.run_clip(
        _client(settings), settings,
        core=FRAME_PROMPT,
        name=name,
        frames=frames,
        width=RES[0],
        height=RES[1],
        video_res=RES,
        video_prompt=prompt,
        style=STYLE,
        seed=seed,
        normalize_lufs=TARGET_LUFS,
        skip_image=True,
        last_frame=last_frame,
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


def extract_last_frame(settings: Settings, name: str, frames: int) -> Path | None:
    from h3.assemble import find_ffmpeg, run

    src = settings.clips_dir / f"{name}.mp4"
    if not src.is_file():
        _log(f"找不到片段：{src}")
        return None
    dest = settings.clips_dir / f"{name}-last.png"
    exe = find_ffmpeg(None)
    run([
        exe, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-vf", f"select=eq(n\\,{frames - 1})",
        "-fps_mode", "vfr", "-frames:v", "1", str(dest),
    ])
    if not dest.is_file():
        _log("末帧抽取失败")
        return None
    _log(f"末帧：{dest}")
    return dest


def phase_deliver(settings: Settings) -> int:
    from h3.assemble import find_ffmpeg, run

    part_a = settings.clips_dir / f"{NAME}-a.mp4"
    part_b = settings.clips_dir / f"{NAME}-b.mp4"
    for src in (part_a, part_b):
        if not src.is_file():
            _log(f"找不到片段：{src}")
            return 1
    exe = find_ffmpeg(None)
    concat_txt = settings.clips_dir / f"{NAME}-concat.txt"
    concat_txt.write_text(
        "file '" + str(part_a).replace("'", "'\\''") + "'\n"
        "file '" + str(part_b).replace("'", "'\\''") + "'\n",
        encoding="utf-8",
    )
    take = settings.clips_dir / f"{NAME}-take.mp4"
    _log("拼接 A/B ...")
    run([
        exe, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-c", "copy", str(take),
    ])
    dest = settings.film_dir / "深渊潮汐_15s_1080p.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    _log(f"交付：{take.name} → {dest.name}")
    run([
        exe, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(take),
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
    parser.add_argument("phase", choices=["sheet", "frame", "end", "test", "part-a", "part-b", "deliver"])
    parser.add_argument("--seed", type=int, default=41000)
    parser.add_argument("--name", default=None)
    parser.add_argument("--ref", default=None, help="frame 阶段的定妆参考图")
    parser.add_argument("--from-frame", default=None, help="part-a 的首帧图")
    args = parser.parse_args(argv)

    settings = _settings()
    if args.phase == "sheet":
        return phase_sheet(settings, args.seed, args.name or SHEET_NAME)
    if args.phase == "frame":
        ref = Path(args.ref) if args.ref else settings.clips_dir / f"{SHEET_NAME}.png"
        return phase_frame(settings, args.seed, args.name or "abyssal-tide-frame", ref)
    if args.phase == "end":
        ref = Path(args.ref) if args.ref else settings.clips_dir / "abyssal-tide-frame-b.png"
        return phase_end(settings, args.seed, ref)
    if args.phase == "test":
        source = Path(args.from_frame) if args.from_frame else settings.clips_dir / "abyssal-tide-frame.png"
        return phase_video(settings, NAME, args.seed, TEST_FRAMES, source, PART_A_PROMPT)
    if args.phase == "part-a":
        source = Path(args.from_frame) if args.from_frame else settings.clips_dir / "abyssal-tide-frame-b.png"
        return phase_video(settings, f"{NAME}-a", args.seed, PART_A_FRAMES, source, PART_A_PROMPT)
    if args.phase == "part-b":
        last = extract_last_frame(settings, f"{NAME}-a", PART_A_FRAMES)
        if last is None:
            return 1
        end = settings.clips_dir / f"{NAME}-end.png"
        return phase_video(settings, f"{NAME}-b", args.seed, PART_B_FRAMES, last,
                           PART_B_PROMPT, end if end.is_file() else None)
    return phase_deliver(settings)


if __name__ == "__main__":
    raise SystemExit(main())
