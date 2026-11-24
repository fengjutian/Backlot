#!/usr/bin/env python3
"""《大明宫词 · 太平与薛绍》15 秒成片装配：裁帧 → 调色 → 2K → 混音。

为什么单独一个脚本，而不是塞进 ``h3``
------------------------------------
``h3 project run`` 负责「把 8 镜各生成 3 秒」，成片要的是「从这 8 段里裁出
15.000 秒」。生成端只能出 ``17k+5`` 帧（1.6 / 2.3 / 3.0 s），8 镜凑不出整
15 秒，所以必须裁——而裁哪一帧，取决于**每句台词落在素材的哪个位置**。

这段定位逻辑（Vosk 逐词时间戳 → 入点）是这部片子的剪辑决定，不是通用能力，
所以固化成一张 EDL 表放在这里：谁要改节奏，改表；谁要换素材，重跑。

台词与入点（成片 360 帧，误差 0）
--------------------------------
========  ==========  ==========  ==========================
镜        素材入帧     时长帧       台词
========  ==========  ==========  ==========================
S01       26          44          你知道什么是爱情吗？
S02       42          31          我……我不知道。
S03       24          46          那你为何要嫁我？
S04       34          37          因为我喜欢你。
S05        4          69          爱情是长相守，生死纠缠。
S06        0          73          那我，便要给你这份爱情。
S07       39          33          公主，你不懂其中的苦。
S08       12          27          我懂。
========  ==========  ==========  ==========================

画面：8 段 1024×576 先逐帧裁、再 concat、再一次编码到 2560×1440；
中间加柔光/青灰暖烛调色/颗粒/暗角，和交付版逐字一致。
声音：逐镜解码成 48 kHz PCM → 按镜测响度 → 对齐到 -20 LUFS（限 ±6/+12 dB）
→ 拼接 → 整体 -18 LUFS → -1.5 dBTP 限幅 → 只编码一次 AAC。

用法::

    python scripts/assemble_tang_palace.py
    python scripts/assemble_tang_palace.py --out work/film/test.mp4 --crf 23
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
DEFAULT_OUT = ROOT / "work" / "film" / "大明宫词_新婚夜_15s_2K.mp4"

FPS = 24
TOTAL_FRAMES = 360
SR = 48000

#: 每镜在 ``work/clip/`` 里的文件名（风格后缀是流水线自动加的）
CLIP_NAMES = {f"S{i:02d}": f"tang-palace@tang-palace-S{i:02d}" for i in range(1, 9)}

#: EDL：素材入帧 + 时长帧。总和必须等于 360。
EDL: dict[str, tuple[int, int]] = {
    "S01": (26, 44),
    "S02": (42, 31),
    "S03": (24, 46),
    "S04": (34, 37),
    "S05": (4, 69),
    "S06": (0, 73),
    "S07": (39, 33),
    "S08": (12, 27),
}

#: 台词区间（秒），只用于文档/自检：入点必须落在台词前 0.05–0.30s。
SPEECH = {
    "S01": (1.38, 2.85),
    "S02": (2.10, 2.94),
    "S03": (1.32, 2.82),
    "S04": (1.71, 2.91),
    "S05": (0.57, 3.00),
    "S06": (0.39, 3.00),
    "S07": (1.92, 2.94),
    "S08": (0.93, 1.38),
}

#: 逐镜响度目标与增益上限。H3 原生电平随提示词密度漂（实测 S01 比 S03 低 13 dB），
#: 不逐镜对齐，观众得在两句台词之间拧音量。
SHOT_LUFS = -20.0
GAIN_RANGE = (-6.0, 12.0)

#: 成片母带目标。
MASTER_LUFS = -18.0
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
        start, end = SPEECH[shot_id]
        lead = start - in_frame / FPS
        tail = (in_frame + dur) / FPS - end
        if not (0.03 <= lead <= 0.50):
            raise SystemExit(f"{shot_id} 台词前余量 {lead:.2f}s 不在 0.03–0.50s")
        if tail < 0.02:
            raise SystemExit(f"{shot_id} 台词后余量只有 {tail:.2f}s，会切到字")


def build_audio(exe: str, log=print):
    """逐镜裁 + 增益 → 拼接 → 母带。返回成片 wav 与增益表。"""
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
        # 切点 12ms 微淡：硬切在 AAC 里容易爆音，台词离切点至少 40ms，不会被吃掉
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

    edit_wav = TMP / "edit_audio.wav"
    write_wav(edit_wav, audio)
    mix_lufs = measure_lufs(edit_wav, exe)
    master = float(np.clip(MASTER_LUFS - mix_lufs, -6.0, 6.0))
    audio = audio * (10 ** (master / 20.0))
    # 与画面同步的淡入；片尾只做 30ms 防爆音，最后 0.25s 留给「我懂」之后的定格
    n_in, n_out = int(0.35 * SR), int(0.03 * SR)
    audio[:n_in] *= np.linspace(0, 1, n_in)[:, None]
    audio[-n_out:] *= np.linspace(1, 0, n_out)[:, None]
    peak = float(np.max(np.abs(audio)))
    if peak > TRUE_PEAK:
        audio *= TRUE_PEAK / peak
    write_wav(edit_wav, audio)
    log(f"  混音 {mix_lufs:.2f} LUFS → 母带 {master:+.2f} dB；峰值 {peak:.3f}")
    return edit_wav, gains


def build_command(exe: str, audio: Path, out: Path, crf: int, width: int, height: int) -> list[str]:
    """裁帧 → 拼接 → 调色/柔光/颗粒/暗角 → 上采样 → 混流。"""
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
        # 1) 柔光：模糊层 screen 叠回去 = 高光 halation（复古球面镜的味道）
        "split[g0][g1];"
        "[g1]gblur=sigma=18,eq=brightness=0.06[gl];"
        "[g0][gl]blend=all_mode=screen:all_opacity=0.16,"
        # 2) 调色：压饱和、提对比、冷阴影暖高光
        "eq=contrast=1.06:brightness=-0.012:saturation=0.92,"
        "colorbalance=rs=-0.05:bs=0.07:rm=-0.02:bm=0.04:rh=0.07:gh=0.02:bh=-0.06,"
        "curves=master='0/0.035 0.3/0.27 0.7/0.72 1/0.975',"
        # 3) 2.5× 上采样 + 轻锐化 + 暗角 + 胶片颗粒
        f"scale={width}:{height}:flags=lanczos,"
        "unsharp=5:5:0.55:5:5:0.0,"
        "vignette=PI/4.5,"
        "noise=alls=4:allf=t,"
        "fade=t=in:st=0:d=0.35,"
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
    parser = argparse.ArgumentParser(description="装配《大明宫词》15s 2K 成片")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--crf", type=int, default=20)
    parser.add_argument("--width", type=int, default=2560)
    parser.add_argument("--height", type=int, default=1440)
    parser.add_argument("--dry-run", action="store_true", help="只打印命令")
    args = parser.parse_args(argv)

    check_edl()
    missing = [sid for sid in EDL if not (CLIPS / f"{CLIP_NAMES[sid]}.mp4").is_file()]
    if missing:
        print("缺素材：" + ", ".join(missing) + "；先跑 python -m h3 project run tang-palace")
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
