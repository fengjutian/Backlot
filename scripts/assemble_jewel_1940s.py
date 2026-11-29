#!/usr/bin/env python3
"""《色戒 · 珠宝店》30 秒成片装配：7 段素材 -> 1920×864 / 20:9 / 24fps / 30.000s。

为什么单独一个脚本
------------------
``h3 project run`` 出的是 7 段 3.7–5.9 秒的素材（834 帧）。成片要的是
**720 帧整**（30.000 s @ 24fps）——生成端的帧数只能落在 ``17k+5`` 网格上，
7 段怎么凑都凑不出 720，所以必须裁。裁哪一帧取决于**每句台词落在素材的
哪里**：先用 Vosk 逐词时间戳量出来（``work/_jewel_asr.py``），再按
「台词前留 0.30 s、台词后留 0.20 s」定入点，最后把余量全给尾部的定格。

四段剧情节拍（剧本给的四个镜头）
--------------------------------
=========  ==============================  ==========  ==============================
节拍        素材                             成片时码     台词
=========  ==============================  ==========  ==============================
镜头一      S01                              00.000–     我不懂这些珠宝，只是唯独喜欢看你戴上它的样子。
镜头二      S02A → S02B → S02C               ~05.0–      我配不上…… / 我们本来就不该有牵扯…… / 我每次和你在一起……
镜头三      S03A → S03B                      ~20.0–      你和我在一起…… / 对错、利弊、身份……
镜头四      S04                              ~25.8–30.0  可我这一生，终究是栽在你手里……
=========  ==============================  ==========  ==============================

画面：7 段 1280×576 先逐帧裁、再 concat、一次性编码到 1920×864（精确 20:9，
1.5× lanczos，不裁边）。调色走「暖琥珀 + 哑光米 + 低饱和复古黑」：柔光
halation → 压饱和提对比 → 暖高光冷阴影 → 胶片曲线 → 颗粒 → 暗角。
**没有淡入淡出**：剧本要求硬切进、硬切出，最后 0.3 s 停在王佳芝脸上。

声音：逐段解码 48 kHz PCM → 按段测响度 → 对齐到 -20 LUFS（限 -6/+12 dB）
→ 拼接 → 整体到 -19 LUFS → 峰值 -1.5 dBFS 限幅 → 只编码一次 AAC。
全片**没有配乐**：只有 H3 原生对白 + 极简环境声。

用法::

    python scripts/assemble_jewel_1940s.py
    python scripts/assemble_jewel_1940s.py --probe      # 只列素材帧数/时长
    python scripts/assemble_jewel_1940s.py --out work/film/test.mp4 --crf 23
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h3 import assemble  # noqa: E402

CLIPS = ROOT / "work" / "clip"
TMP = ROOT / "work" / "edit" / "jewel"
DEFAULT_OUT = ROOT / "work" / "film" / "色戒_珠宝店_30s_20x9.mp4"
POSTER_AT = 28.9

FPS = 24
TOTAL_FRAMES = 720
SR = 48000

PREFIX = "lust-caution-jewel@shanghai-jewel-1940s-"

#: EDL：(镜 id, 素材入帧, 时长帧)。入点按 Vosk 词级时间戳反推
#: （台词前留 0.15 s、后留 0.08 s），尾部吃掉剩余素材。
#:
#: **为什么总和是 772 而不是 720**：七句台词按 H3 原生语速念完要 30.33 s，
#: 加上每段的气口是 32.17 s（772 帧）——这个剧本的 148 个字本来就装不进
#: 30.000 s。所以时间线统一压 7%（``TIME_SCALE``）：音、画同速率，
#: 口型同步不受影响，等价于 25.4fps 拍摄后 conform 回 24fps 的老办法。
EDL: tuple[tuple[str, int, int], ...] = (
    ("S01", 12, 108),
    ("S02A", 19, 86),
    ("S02B", 6, 117),
    ("S02C", 0, 141),
    ("S03A", 4, 116),
    ("S03B", 0, 89),
    ("S04", 6, 115),
)

#: 素材帧合计（= 720 × TIME_SCALE）。
SOURCE_FRAMES = sum(dur for _, _, dur in EDL)
TIME_SCALE = SOURCE_FRAMES / 720.0

#: 逐段响度对齐目标；成片母带另算。
SHOT_LUFS = -20.0
GAIN_RANGE = (-6.0, 12.0)

#: 成片母带：对白戏，安静但不发闷。
MASTER_LUFS = -19.0
TRUE_PEAK = 0.84  # -1.5 dBFS


def ffmpeg() -> str:
    exe = assemble.find_ffmpeg(None)
    if not exe:
        raise SystemExit("找不到 ffmpeg：pip install imageio-ffmpeg 或装系统 ffmpeg")
    return exe


def clip_path(shot_id: str) -> Path:
    return CLIPS / f"{PREFIX}{shot_id}.mp4"


def probe_frames(path: Path, exe: str) -> int:
    """数一段素材有多少帧（ffprobe 不在时退化成数包）。"""
    out = subprocess.run(
        [exe, "-hide_banner", "-nostats", "-i", str(path),
         "-map", "0:v:0", "-c", "copy", "-f", "null", "NUL"],
        capture_output=True, text=True, errors="replace",
    ).stderr
    match = re.search(r"frame=\s*(\d+)", out)
    if match:
        return int(match.group(1))
    raise SystemExit(f"读不出帧数：{path}")


def measure_lufs(path: Path, exe: str) -> float:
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
    handle.setnchannels(data.shape[1] if data.ndim > 1 else 1)
    handle.setsampwidth(2)
    handle.setframerate(SR)
    handle.writeframes((np.clip(data, -1, 1) * 32767).astype(np.int16).tobytes())
    handle.close()


def check_edl(exe: str) -> None:
    total = sum(dur for _, _, dur in EDL)
    if total != SOURCE_FRAMES:
        raise SystemExit(f"EDL 总帧数 {total} != SOURCE_FRAMES {SOURCE_FRAMES}")
    for shot_id, start, dur in EDL:
        src = clip_path(shot_id)
        if not src.is_file():
            raise SystemExit(f"缺素材：{src}")
        have = probe_frames(src, exe)
        if start + dur > have:
            raise SystemExit(
                f"{shot_id} 需要 {start}+{dur} 帧，素材只有 {have} 帧"
            )


def build_audio(exe: str, log=print):
    """逐段裁 + 增益 → 拼接 → 母带。返回成片 wav 与增益表。"""
    TMP.mkdir(parents=True, exist_ok=True)
    pieces, gains = [], {}
    for shot_id, start_frame, dur in EDL:
        src = clip_path(shot_id)
        raw = TMP / f"{shot_id}.48k.wav"
        subprocess.run(
            [exe, "-y", "-hide_banner", "-loglevel", "error",
             "-i", str(src), "-vn", "-ac", "2", "-ar", str(SR),
             "-c:a", "pcm_s16le", str(raw)],
            check=True,
        )
        data = read_wav(raw)
        start = int(round(start_frame / FPS * SR))
        end = start + int(round(dur / FPS * SR))
        seg = data[start:end].copy()
        # 切点 12 ms 微淡：AAC 硬切容易爆音；台词离切点 ≥ 40 ms 不会被吃掉。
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
    target = int(round(SOURCE_FRAMES / FPS * SR))
    if len(audio) < target:
        audio = np.pad(audio, ((0, target - len(audio)), (0, 0)))
    audio = audio[:target]

    edit_wav = TMP / "edit_audio.wav"
    write_wav(edit_wav, audio)
    mix_lufs = measure_lufs(edit_wav, exe)
    master = float(np.clip(MASTER_LUFS - mix_lufs, -6.0, 6.0))
    audio = audio * (10 ** (master / 20.0))
    # 头 20 ms / 尾 40 ms 防爆音；不做音乐淡出——剧本要求台词说完就收。
    n_in, n_out = int(0.020 * SR), int(0.040 * SR)
    audio[:n_in] *= np.linspace(0, 1, n_in)[:, None]
    audio[-n_out:] *= np.linspace(1, 0, n_out)[:, None]
    peak = float(np.max(np.abs(audio)))
    if peak > TRUE_PEAK:
        audio *= TRUE_PEAK / peak
    write_wav(edit_wav, audio)
    log(f"  混音 {mix_lufs:.2f} LUFS → 母带 {master:+.2f} dB；峰值 {peak:.3f}")
    return edit_wav, gains


def grade_chain() -> str:
    """暖琥珀 · 哑光米 · 低饱和复古黑的胶片链（逐字定死，可复现）。"""
    return (
        # 1) 柔光 halation：模糊层 screen 叠回 = 钨丝灯在胶片上的晕
        "split[g0][g1];"
        "[g1]gblur=sigma=20,eq=brightness=0.05[gl];"
        "[g0][gl]blend=all_mode=screen:all_opacity=0.14,"
        # 2) 调色：压饱和、提对比、暖高光冷阴影
        "eq=contrast=1.06:brightness=-0.010:saturation=0.86,"
        "colorbalance=rs=-0.02:bs=0.045:rm=0.0:bm=0.02:rh=0.06:gh=0.012:bh=-0.05,"
        "curves=master='0/0.030 0.25/0.240 0.72/0.730 1/0.972',"
        # 3) 1.5× 上采样到 1920×864（精确 20:9）+ 轻锐化 + 暗角 + 35mm 颗粒
        "scale=1920:864:flags=lanczos,"
        "unsharp=5:5:0.45:5:5:0.0,"
        "vignette=PI/5,"
        "noise=alls=4:allf=t,"
        "format=yuv420p"
    )


def build_command(exe: str, audio: Path, out: Path, crf: int) -> list[str]:
    inputs: list[str] = []
    filters: list[str] = []
    for index, (shot_id, start, dur) in enumerate(EDL):
        inputs += ["-i", str(clip_path(shot_id))]
        filters.append(
            f"[{index}:v]trim=start_frame={start}:end_frame={start + dur},"
            f"setpts=PTS-STARTPTS,fps={FPS}[v{index}]"
        )
    concat_in = "".join(f"[v{i}]" for i in range(len(EDL)))
    filters.append(
        f"{concat_in}concat=n={len(EDL)}:v=1:a=0[vcat];"
        # 统一压 6%：素材 763 帧 -> 30.000s（音轨用同样的 TIME_SCALE 走 atempo）
        f"[vcat]setpts=(PTS-STARTPTS)/{TIME_SCALE:.6f},fps={FPS},"
        f"{grade_chain()}[vout]"
    )
    return [
        exe, "-y", "-hide_banner", "-loglevel", "warning",
        *inputs, "-i", str(audio),
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", f"{len(EDL)}:a",
        "-af", f"atempo={TIME_SCALE:.6f}",
        "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-tune", "film",
        "-maxrate", "14M", "-bufsize", "28M",
        "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-r", str(FPS), "-frames:v", str(TOTAL_FRAMES),
        "-c:a", "aac", "-b:a", "320k", "-ar", str(SR), "-ac", "2",
        "-movflags", "+faststart",
        "-t", f"{TOTAL_FRAMES / FPS:.3f}",
        str(out),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="装配《色戒 · 珠宝店》30s 20:9 成片")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--crf", type=int, default=20)
    parser.add_argument("--probe", action="store_true", help="只列素材帧数与时长")
    parser.add_argument("--dry-run", action="store_true", help="只打印命令")
    args = parser.parse_args(argv)

    exe = ffmpeg()
    if args.probe:
        for shot_id, start, dur in EDL:
            src = clip_path(shot_id)
            if not src.is_file():
                print(f"{shot_id}: 缺素材")
                continue
            have = probe_frames(src, exe)
            print(f"{shot_id}: {have} 帧（{have / FPS:.3f}s）; EDL {start}+{dur}")
        print(f"EDL 合计 {sum(d for _, _, d in EDL)} 帧")
        return 0

    check_edl(exe)
    print(
        f"EDL 素材 {SOURCE_FRAMES} 帧（{SOURCE_FRAMES / FPS:.3f}s）→ "
        f"压 {TIME_SCALE:.4f}× 到 {TOTAL_FRAMES} 帧 / {TOTAL_FRAMES / FPS:.3f}s；"
        f"{len(EDL)} 段"
    )
    audio, _gains = build_audio(exe)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_command(exe, audio, args.out, args.crf)
    if args.dry_run:
        print(" ".join(cmd))
        return 0
    print("编码中……")
    subprocess.run(cmd, check=True)

    poster = args.out.with_name(args.out.stem.replace("_30s_20x9", "") + "_海报帧.png")
    subprocess.run(
        [exe, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{POSTER_AT}",
         "-i", str(args.out), "-frames:v", "1", str(poster)],
        check=True,
    )
    print(f"WROTE {args.out}")
    print(f"POSTER {poster}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
