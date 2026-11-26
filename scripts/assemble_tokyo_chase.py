#!/usr/bin/env python3
"""《雨夜东京 · 特工飙车追逐》20 秒成片装配：裁帧 → 调色 → 1080p → 混音。

为什么单独一个脚本，而不是塞进 ``h3``
------------------------------------
``h3 project run`` 负责「把 8 镜各生成 3 秒」，成片要的是「从这 8 段里裁出
20.000 秒」。生成端只能出 ``17k+5`` 帧（1.63 / 2.33 / 3.04 s），8 镜凑不出整
20 秒，所以必须裁——而裁哪一帧是**这条片子的剪辑决定**（动作片要切在动作上，
不是切在时间轴上），不是通用能力，所以固化成一张 EDL 表放在这里：
谁要改节奏，改表；谁要换素材，重跑。

这条片子没有台词，入点不靠语音时间戳，靠「动作落在素材的哪一段」：
每段素材开头约 0.15–0.3s 常是模型的「起手」帧（几乎静止），
入点统一跳过它；爆点镜（S02/S05）把水花最大的那几帧留在切点之间。

画面：8 段 1024×576 先逐帧裁、再 concat、再一次编码到 1920×1080；
中间加冷蓝调色 / 高光 halation / 数码颗粒 / 暗角，和交付版逐字一致。
声音：逐镜解码成 48 kHz PCM → 按镜测响度 → 对齐到 -17 LUFS（限 -6/+12 dB）
→ 拼接 → 整体 -16 LUFS → -1.5 dBTP 限幅 → 只编码一次 AAC。

用法::

    python scripts/assemble_tokyo_chase.py
    python scripts/assemble_tokyo_chase.py --out work/film/test.mp4 --crf 23
    python scripts/assemble_tokyo_chase.py --dry-run
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h3 import assemble, console  # noqa: E402

console.configure_stdio()

CLIPS = ROOT / "work" / "clip"
TMP = ROOT / "work" / "edit"
DEFAULT_OUT = ROOT / "work" / "film" / "雨夜东京_飙车追逐_20s_1080p.mp4"

FPS = 24
TOTAL_FRAMES = 480  # 20.000s
SR = 48000

#: 每镜在 ``work/clip/`` 里的文件名（风格后缀由流水线自动加）
CLIP_NAMES = {
    f"S{i:02d}": f"tokyo-chase@tokyo-rain-chase-S{i:02d}" for i in range(1, 9)
}

#: 素材总长（帧）。7 镜 73 帧 + 1 镜 73 帧，全部同一档位。
SOURCE_FRAMES = 73

#: EDL：素材入帧 + 时长帧。总和必须等于 480。
#: 与 ``h3/projects/tokyo_chase.py`` 的 ``CUT_FRAMES`` 对应（那里只记时长）。
EDL: dict[str, tuple[int, int]] = {
    "S01": (12, 58),
    "S02": (6, 58),
    "S03": (10, 58),
    "S04": (14, 52),
    "S05": (8, 52),
    "S06": (8, 58),
    "S07": (2, 71),
    "S08": (0, 73),
}

#: 逐镜响度目标与增益上限。H3 原生电平随提示词密度漂，逐镜对齐后
#: 引擎声/水声才不会在切点上忽大忽小。
SHOT_LUFS = -17.0
GAIN_RANGE = (-6.0, 12.0)

#: 成片母带目标。动作片比对话片响 1–2 LU。
MASTER_LUFS = -16.0
TRUE_PEAK = 0.84  # -1.5 dBFS


def ffmpeg() -> str:
    exe = assemble.find_ffmpeg(None)
    if not exe:
        raise SystemExit("找不到 ffmpeg：pip install imageio-ffmpeg 或装系统 ffmpeg")
    return exe


def probe_duration(path: Path, exe: str) -> float:
    import re

    out = subprocess.run(
        [exe, "-hide_banner", "-i", str(path)],
        capture_output=True, text=True, errors="replace",
    ).stderr
    match = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", out)
    if not match:
        raise SystemExit(f"读不出时长：{path}")
    return int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3))


def measure_lufs(path: Path, exe: str) -> float:
    import re

    out = subprocess.run(
        [exe, "-hide_banner", "-nostats", "-i", str(path),
         "-af", "loudnorm=print_format=json", "-f", "null", "NUL"],
        capture_output=True, text=True, errors="replace",
    ).stderr
    match = re.search(r'"input_i"\s*:\s*"([-\d.]+)"', out)
    return float(match.group(1)) if match else -23.0


def read_wav(path: Path) -> np.ndarray:
    handle = wave.open(str(path), "rb")
    channels = handle.getnchannels()
    if handle.getframerate() != SR:
        raise SystemExit(f"采样率不是 {SR}：{path}")
    data = np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)
    handle.close()
    return data.reshape(-1, channels).astype(np.float32) / 32768.0


def write_wav(path: Path, data: np.ndarray) -> None:
    handle = wave.open(str(path), "wb")
    handle.setnchannels(2)
    handle.setsampwidth(2)
    handle.setframerate(SR)
    handle.writeframes((np.clip(data, -1, 1) * 32767).astype(np.int16).tobytes())
    handle.close()


def check_edl() -> None:
    total = sum(dur for _, dur in EDL.values())
    if total != TOTAL_FRAMES:
        raise SystemExit(f"EDL 总帧数 {total} != {TOTAL_FRAMES}")
    for shot_id, (in_frame, dur) in EDL.items():
        if in_frame < 0 or dur <= 0:
            raise SystemExit(f"{shot_id} 的入帧/时长非法：{in_frame}+{dur}")
        if in_frame + dur > SOURCE_FRAMES:
            raise SystemExit(
                f"{shot_id} 越界：入帧 {in_frame} + 时长 {dur} > 素材 {SOURCE_FRAMES} 帧"
            )


def soft_limit(audio: np.ndarray, ceiling: float = TRUE_PEAK) -> np.ndarray:
    """透明限幅：只削过冲的瞬态，不整体拉低电平。

    动作片的浪峰比（引擎爆点、水花撞击）比对话片大得多。第一版沿用对话片的
    做法——整段乘一个系数把峰值压到 -1.5 dBFS——结果综合响度从 -16 掉到
    -19.66（峰值削掉 3.6 dB，全片跟着小 3.6 dB）。这里改成 5ms 前视 +
    25ms 释放的增益包络，只压那几帧过冲，响度几乎不动。
    """
    if audio.size == 0:
        return audio
    la = max(1, int(0.005 * SR))
    rel = max(1, int(0.025 * SR))
    absmono = np.max(np.abs(audio), axis=1)
    padded = np.pad(absmono, (la, la), mode="edge")
    env = np.maximum.reduce([padded[k:k + absmono.size] for k in range(2 * la + 1)])
    need = np.minimum(1.0, ceiling / np.maximum(env, 1e-9))
    kernel = np.ones(rel) / rel
    smoothed = np.convolve(need, kernel, mode="same")
    gain = np.minimum(smoothed, need)  # 不许因为平滑而漏峰
    out = audio * gain[:, None]
    top = float(np.max(np.abs(out)))
    if top > ceiling:
        out *= ceiling / top
    return out


def build_audio(exe: str, log=print):
    """逐镜裁 + 增益 → 拼接 → 母带（限幅收敛）。返回成片 wav 与增益表。"""
    TMP.mkdir(parents=True, exist_ok=True)
    pieces, gains = [], {}
    for shot_id, (in_frame, dur) in EDL.items():
        src = CLIPS / f"{CLIP_NAMES[shot_id]}.mp4"
        raw = TMP / f"{shot_id}.48k.wav"
        subprocess.run(
            [exe, "-y", "-hide_banner", "-loglevel", "error",
             "-i", str(src), "-vn", "-ac", "2", "-ar", str(SR),
             "-c:a", "pcm_s16le", str(raw)],
            check=True,
        )
        data = read_wav(raw)
        start = int(round(in_frame / FPS * SR))
        end = start + int(round(dur / FPS * SR))
        seg = data[start:end].copy()
        # 切点 12ms 微淡：硬切在 AAC 里容易爆音；动作片切点密度高，这一步不能省
        fade = int(0.012 * SR)
        if len(seg) > 2 * fade:
            seg[:fade] *= np.linspace(0, 1, fade)[:, None]
            seg[-fade:] *= np.linspace(1, 0, fade)[:, None]
        seg_wav = TMP / f"{shot_id}.seg.wav"
        write_wav(seg_wav, seg)
        loud = measure_lufs(seg_wav, exe)
        gain_db = float(np.clip(SHOT_LUFS - loud, *GAIN_RANGE))
        gains[shot_id] = (round(loud, 2), round(gain_db, 2))
        pieces.append(seg * (10 ** (gain_db / 20.0)))
        log(f"  {shot_id}: I={loud:6.2f} LUFS → {gain_db:+5.2f} dB")

    audio = np.concatenate(pieces, axis=0)
    target = int(round(TOTAL_FRAMES / FPS * SR))
    if len(audio) < target:
        audio = np.pad(audio, ((0, target - len(audio)), (0, 0)))
    audio = audio[:target]

    # 与画面同步的淡入；片尾 0.6s 长淡出，让「消失在雨里」有个收音
    n_in, n_out = int(0.35 * SR), int(0.60 * SR)
    audio[:n_in] *= np.linspace(0, 1, n_in)[:, None]
    audio[-n_out:] *= np.linspace(1, 0, n_out)[:, None]

    # 测响度：先缩到不削波的量级再测，读数加回缩放量（响度是线性的）
    edit_wav = TMP / "edit_audio.wav"
    top = float(np.max(np.abs(audio)))
    probe_scale = min(1.0, 0.9 / top) if top > 0 else 1.0
    write_wav(edit_wav, audio * probe_scale)
    mix_lufs = measure_lufs(edit_wav, exe) - 20.0 * np.log10(probe_scale)

    gain_db = float(np.clip(MASTER_LUFS - mix_lufs, -6.0, 6.0))
    for attempt in range(3):
        mastered = soft_limit(audio * (10 ** (gain_db / 20.0)))
        write_wav(edit_wav, mastered)
        got = measure_lufs(edit_wav, exe)
        log(f"  母带第 {attempt + 1} 遍：{got:.2f} LUFS"
            f"（目标 {MASTER_LUFS:.1f}，增益 {gain_db:+.2f} dB）")
        if abs(got - MASTER_LUFS) <= 0.3:
            break
        gain_db += MASTER_LUFS - got
    peak = float(np.max(np.abs(mastered)))
    log(f"  混音 {mix_lufs:.2f} LUFS；峰值 {peak:.3f}（{20 * np.log10(peak):.2f} dBFS）")
    return edit_wav, gains


def build_command(
    exe: str, audio: Path, out: Path, crf: int, width: int, height: int,
) -> list[str]:
    """裁帧 → 拼接 → 冷蓝调色/halation/颗粒/暗角 → 上采样 → 混流。"""
    inputs: list[str] = []
    filters: list[str] = []
    for index, (shot_id, (in_frame, dur)) in enumerate(EDL.items()):
        inputs += ["-i", str(CLIPS / f"{CLIP_NAMES[shot_id]}.mp4")]
        filters.append(
            f"[{index}:v]trim=start_frame={in_frame}:end_frame={in_frame + dur},"
            f"setpts=PTS-STARTPTS,fps={FPS}[v{index}]"
        )
    concat_in = "".join(f"[v{i}]" for i in range(len(EDL)))
    grade = (
        # 1) 高光 halation：模糊层 screen 叠回去（霓虹与车灯都在高光里）
        "split[g0][g1];"
        "[g1]gblur=sigma=16,eq=brightness=0.05[gl];"
        "[g0][gl]blend=all_mode=screen:all_opacity=0.14,"
        # 2) 冷蓝调色：压饱和、提对比，阴影偏青蓝、高光留一点中性
        "eq=contrast=1.07:brightness=-0.015:saturation=0.88,"
        "colorbalance=rs=-0.06:gs=0.0:bs=0.08:rm=-0.03:bm=0.05:rh=0.02:gh=0.0:bh=-0.03,"
        "curves=master='0/0.028 0.25/0.23 0.72/0.75 1/0.98',"
        # 3) 上采样 + 轻锐化 + 暗角 + 胶片颗粒
        f"scale={width}:{height}:flags=lanczos,"
        "unsharp=5:5:0.6:5:5:0.0,"
        "vignette=PI/4.8,"
        "noise=alls=5:allf=t,"
        "fade=t=in:st=0:d=0.15,"
        f"fade=t=out:st={TOTAL_FRAMES / FPS - 0.55:.3f}:d=0.55,"
        "format=yuv420p"
    )
    filters.append(f"{concat_in}concat=n={len(EDL)}:v=1:a=0[vc];[vc]{grade}[vout]")

    return [
        exe, "-y", "-hide_banner", "-loglevel", "warning",
        *inputs, "-i", str(audio),
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", f"{len(EDL)}:a",
        "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-tune", "film",
        "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-r", str(FPS), "-frames:v", str(TOTAL_FRAMES),
        "-c:a", "aac", "-b:a", "320k", "-ar", str(SR), "-ac", "2",
        "-movflags", "+faststart",
        "-t", f"{TOTAL_FRAMES / FPS:.3f}",
        str(out),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="装配《雨夜东京》20s 1080p 成片")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--crf", type=int, default=20)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--dry-run", action="store_true", help="只打印命令")
    args = parser.parse_args(argv)

    check_edl()
    missing = [sid for sid in EDL if not (CLIPS / f"{CLIP_NAMES[sid]}.mp4").is_file()]
    if missing:
        print("缺素材：" + ", ".join(missing) + "；先跑 python -m h3 project run tokyo-chase")
        return 1

    exe = ffmpeg()
    print(f"EDL {TOTAL_FRAMES} 帧 / {TOTAL_FRAMES / FPS:.3f}s；素材 {len(EDL)} 段")
    audio, gains = build_audio(exe)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_command(exe, audio, args.out, args.crf, args.width, args.height)
    if args.dry_run:
        print(" ".join(cmd))
        return 0
    print("编码中……")
    subprocess.run(cmd, check=True)
    print(f"WROTE {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
