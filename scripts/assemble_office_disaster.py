"""《屏幕里的末日》25.000 秒成片装配：14 段 EDL → 1080p / 60fps。

**为什么不是通用 concat**
- 源素材 24fps、1024×576、每段带 H3 原生对白/环境声；
- 成片要求 25.000s、1920×1080、60fps；
- 耳光需要局部升格，第一人称跌落的切点必须卡在接触之后；
- 开场配乐只在前 4.8 秒，随后必须完全退出。

**流程**
1. 每段按 EDL 裁到 24fps 精确帧数（S12 用 1.47× 时间拉伸做短暂升格）；
2. 每段单独调色、上采样到 1080p、插帧到 60fps（不能整片插帧，否则切点会拖影）；
3. 60fps 段拼接；
4. 混入 0–4.8s 的轻快日式电子配乐（之后是数字静音）；
5. 整体 -18 LUFS / -1.5 dBTP，H.264 + AAC。

用法::

    python scripts/assemble_office_disaster.py
    python scripts/assemble_office_disaster.py --no-interp   # 快速预览 24fps
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from h3.assemble import find_ffmpeg  # noqa: E402

SRC = ROOT / "work" / "clip" / "office"
POV = ROOT / "work" / "office" / "pov"
WORK = ROOT / "work" / "office" / "edit"
OUT = ROOT / "work" / "film" / "屏幕里的末日_25s_1080p60.mp4"
BGM = ROOT / "work" / "office" / "audio" / "bgm.wav"
SFX = ROOT / "work" / "office" / "audio" / "sfx.wav"

FPS_SRC = 24
FPS_OUT = 60
TOTAL_SRC_FRAMES = 600
TOTAL_OUT_FRAMES = 1500


@dataclass(frozen=True)
class Segment:
    shot: str
    start: int          # 源素材入帧（24fps）
    frames: int         # 成片 24fps 帧数
    speed: float = 1.0  # 1.47 = 局部升格
    mute: bool = False
    gain_db: float = 0.0
    note: str = ""


# 14 段 EDL。顺序、帧数与剧本时轴一一对应；总帧数必须 = 600。
EDL: tuple[Segment, ...] = (
    Segment("S01", 0, 56, gain_db=8.0, note="文件落桌 + D1"),
    Segment("S02", 8, 31, gain_db=11.0, note="D2 连续道歉"),
    Segment("S03", 0, 39, gain_db=2.0, note="D3 打断"),
    Segment("S04", 0, 73, gain_db=3.0, note="屏幕核爆 + 两人反应"),
    Segment("S05", 0, 20, gain_db=5.0, note="扯领带（只取前段，脱手用切点省略）"),
    Segment("S06", 0, 56, gain_db=-5.0, note="D4 冲动告白"),
    Segment("S07", 6, 67, gain_db=5.0, note="撑跃上桌、低跪（延展落桌后的稳定）"),
    Segment("S08", 0, 20, gain_db=5.0, note="短暂越界亲吻（只取侧背/眼部前 20 帧）"),
    Segment("S09", 0, 20, gain_db=7.0, note="女上司眼部惊愕（只取 H3 稳定前 20 帧）"),
    Segment("S10", 0, 36, gain_db=8.0, note="左手关屏"),
    Segment("S11", 18, 55, gain_db=5.0, note="声音骤停、松手、看黑屏"),
    Segment("S12", 0, 18, mute=True, note="唯一一次耳光，接触插入/白闪"),
    Segment("S13", 0, 62, mute=True, note="第一人称连续跌落（程序化）"),
    Segment("S14", 0, 47, mute=True, note="桌腿间看女上司，缓慢闭眼（程序化）"),
)


def run(cmd: list[str], *, quiet: bool = True) -> None:
    print("  $", " ".join(str(c) for c in cmd[:10]), "..." if len(cmd) > 10 else "")
    proc = subprocess.run(
        [str(c) for c in cmd],
        capture_output=quiet,
        text=True,
        errors="replace",
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-4000:]
        raise RuntimeError(f"ffmpeg 失败：{tail}")


def build_24fps(ffmpeg: str, seg: Segment) -> Path:
    """裁出精确 24fps / 目标帧数的中间段（带原生音频）。"""
    if seg.shot in ("S12", "S13", "S14"):
        src = POV / f"{seg.shot}.mp4"
        seg = Segment(seg.shot, 0, seg.frames, 1.0, True, seg.gain_db, seg.note)
    else:
        src = SRC / f"{seg.shot}.mp4"
    if not src.is_file():
        raise FileNotFoundError(src)
    dest = WORK / f"{seg.shot}_24.mov"
    if dest.is_file() and dest.stat().st_size > 1000:
        return dest
    out_frames = seg.frames
    if seg.shot == "S06":
        # H3 在 D4 尾段自己拉远、露出第三个人。保留前 40 帧的吼叫特写，
        # 后 16 帧冻结在同一张脸上，原生台词音轨仍然完整播完。
        vf = (
            "trim=start_frame=0:end_frame=40,setpts=PTS-STARTPTS,"
            "tpad=stop_mode=clone:stop_duration=0.70,"
            "trim=duration=2.333,fps=24"
        )
        af = "atrim=start=0:end=2.333,asetpts=PTS-STARTPTS"
    elif seg.speed == 1.0:
        vf = f"trim=start_frame={seg.start}:end_frame={seg.start + seg.frames},setpts=PTS-STARTPTS"
        af = (
            f"atrim=start={seg.start / FPS_SRC:.6f}:"
            f"end={(seg.start + seg.frames) / FPS_SRC:.6f},asetpts=PTS-STARTPTS"
        )
    else:
        # 取更短的源区间，再用 setpts 拉长到目标帧数，得到真正的慢动作。
        src_frames = max(2, int(round(out_frames / seg.speed)))
        vf = (
            f"trim=start_frame={seg.start}:end_frame={seg.start + src_frames},"
            f"setpts={seg.speed}*(PTS-STARTPTS),fps={FPS_SRC}"
        )
        af = "anull"
    if not seg.mute and abs(seg.gain_db) > 0.01:
        af = f"{af},volume={seg.gain_db:.1f}dB"
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
    ]
    if seg.mute:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    cmd += [
        "-vf", vf,
        "-frames:v", str(out_frames),
        "-r", str(FPS_SRC),
        "-c:v", "libx264", "-preset", "fast", "-crf", "16",
        "-pix_fmt", "yuv420p",
    ]
    if seg.mute:
        cmd += [
            "-map", "0:v:0", "-map", "1:a:0", "-shortest",
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
        ]
    else:
        cmd += [
            "-af", af,
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
        ]
    cmd += [str(dest)]
    run(cmd)
    return dest


def grade_chain() -> str:
    return ",".join([
        "eq=contrast=1.045:saturation=0.88:brightness=-0.004",
        "colorbalance=rs=-0.015:bs=0.020:rm=0.008:bm=-0.012:rh=0.028:bh=-0.018",
        "curves=all='0/0.018 0.25/0.24 0.75/0.762 1/0.982'",
        "unsharp=5:5:0.32",
        "vignette=PI/5",
    ])


def build_60fps(ffmpeg: str, seg: Segment, interp: bool) -> Path:
    """把 24fps 中间段上采样到 1080p，并单独插帧到 60fps。"""
    src = WORK / f"{seg.shot}_24.mov"
    dest = WORK / f"{seg.shot}_60.mp4"
    if dest.is_file() and dest.stat().st_size > 1000:
        return dest
    out_frames = int(round(seg.frames * FPS_OUT / FPS_SRC))
    vf = [f"scale=1920:1080:flags=lanczos", grade_chain()]
    if interp:
        vf.append(
            "minterpolate=fps=60:mi_mode=mci:mc_mode=aobmc:vsbmc=1:"
            "scd=fdiff:scd_threshold=8"
        )
    vf.append("fps=60")
    vf.append("noise=alls=4:allf=t+u")
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-vf", ",".join(vf),
        "-frames:v", str(out_frames),
        "-fps_mode", "cfr",
        "-r", "60",
        "-c:v", "libx264", "-preset", "medium", "-crf", "17",
        "-pix_fmt", "yuv420p",
        "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
        str(dest),
    ]
    run(cmd)
    return dest


def concat(ffmpeg: str, parts: list[Path]) -> Path:
    listing = WORK / "concat.txt"
    listing.write_text(
        "".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8"
    )
    dest = WORK / "cut_60.mp4"
    run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(listing),
        "-c", "copy", str(dest),
    ])
    return dest


def finish(ffmpeg: str, cut: Path) -> Path:
    """混 BGM、整体响度、最终编码。"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = WORK / "final_tmp.mp4"
    run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(cut),
        "-i", str(BGM),
        "-i", str(SFX),
        "-filter_complex",
        "[1:a]volume=0.22[bg];[2:a]volume=0.90[sfx];"
        "[0:a][bg][sfx]amix=inputs=3:duration=first:"
        "dropout_transition=0:normalize=0[a]",
        "-map", "0:v:0", "-map", "[a]",
        "-c:v", "copy", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
        str(tmp),
    ])
    run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(tmp),
        "-af", "loudnorm=I=-18:TP=-1.5:LRA=7",
        "-frames:v", "1500", "-t", "25.000",
        "-c:v", "libx264", "-preset", "slow", "-crf", "19",
        "-profile:v", "high", "-level", "4.2",
        "-pix_fmt", "yuv420p", "-r", "60",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(OUT),
    ])
    return OUT


def probe(ffmpeg: str, path: Path) -> dict:
    ffprobe = str(Path(ffmpeg).with_name("ffprobe.exe"))
    if not Path(ffprobe).is_file():
        ffprobe = "ffprobe"
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-count_frames", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,r_frame_rate,nb_read_frames",
         "-show_entries", "format=duration,size",
         "-of", "json", str(path)],
        capture_output=True, text=True, errors="replace",
    )
    return json.loads(proc.stdout or "{}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-interp", action="store_true", help="不插帧，快速预览 24fps")
    parser.add_argument("--from-scratch", action="store_true")
    args = parser.parse_args()

    if args.from_scratch and WORK.is_dir():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_ffmpeg(None)

    total = sum(s.frames for s in EDL)
    if total != TOTAL_SRC_FRAMES:
        raise SystemExit(f"EDL 总帧数 {total} != {TOTAL_SRC_FRAMES}")

    print(f"EDL {len(EDL)} 段 / {total} 帧 @24fps = {total / 24:.3f}s")
    parts = []
    for seg in EDL:
        print(f"\n[{seg.shot}] {seg.frames}f  {seg.note}")
        build_24fps(ffmpeg, seg)
        parts.append(build_60fps(ffmpeg, seg, interp=not args.no_interp))

    cut = concat(ffmpeg, parts)
    out = finish(ffmpeg, cut)
    info = probe(ffmpeg, out)
    print("\n=== 成片 ===")
    print(json.dumps(info, ensure_ascii=False, indent=2))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
