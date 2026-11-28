#!/usr/bin/env python3
"""《汴河荷风 · 双姝闲游》30 秒成片装配：裁帧 → 调色 → 1080p → 混音。

生成端每镜 56 / 73 / 107 / 124 帧（2.33 / 3.04 / 4.46 / 5.17s），
成片按下面的 EDL 裁成 **720 帧 = 30.000s**。裁哪一帧不是通用能力，
是这条片子的剪辑决定：台词前留足气口，切点避开字头字尾。

画面
----
8 段 1024×576 先逐帧裁、再 concat、一次编码到 1920×1080。
调色只做宋式低饱和：压饱和、提一点对比、阴影偏青灰、高光留一点暖，
不套青橙。S02 额外加一个 0.45s 的横向 settle，把剧本里的「快速横移」
补在成片上（生成端给的是稳定中景）。

声音
----
逐镜解码 48 kHz PCM → 按镜测响度 → 对齐到 -20 LUFS（限 -6/+12 dB）
→ 拼接 → 整体 -19 LUFS → -1.5 dBTP 软限幅 → 只编码一次 AAC。
S07B→S09 的切点做 0.3s 淡出/淡入：市井声退，古琴/箫从 S09 原生音轨升起来。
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
DEFAULT_OUT = ROOT / "work" / "film" / "汴河荷风_双姝闲游_30s_1080p.mp4"

FPS = 24
TOTAL_FRAMES = 720  # 30.000s
SR = 48000

PREFIX = "song-bianhe@song-bianhe"

#: 每镜素材帧数（和 h3/projects/song_bianhe.py 的 frames 对齐）。
SOURCE_FRAMES = {
    "S01": 107,
    "S02": 73,
    "S03": 73,
    "S04": 73,
    "S05": 107,
    "S06": 107,
    "S07A": 56,
    "S07B": 56,
    "S09": 124,
}

#: EDL：素材入帧 + 时长帧。总和必须等于 720。
#: 台词镜的入点先用 ASR 时间戳粗定，成片前可逐镜微调。
EDL: dict[str, tuple[int, int]] = {
    "S01": (4, 96),    # 4.000s  航拍荷塘
    "S02": (1, 72),    # 3.000s  递扇 /「风很舒服」
    "S03": (1, 72),    # 3.000s  俯拍凭栏
    "S04": (1, 72),    # 3.000s  水面低机位
    "S05": (4, 96),    # 4.000s  画舫备茶 /「前面便是街市了」
    "S06": (4, 96),    # 4.000s  汴河市井
    "S07A": (2, 48),   # 2.000s  青抬眼
    "S07B": (0, 56),   # 2.333s  月回话
    "S09": (0, 112),   # 4.667s  航拍拉高后拉 / 古琴箫声
}

#: 台词区间（秒，素材内时间）。只用于自检：入点要给台词留气口，
#: 切点必须在台词后 ≥0.02s。实际值由 ASR 复核后填。
SPEECH = {
    "S01": (2.07, 3.18),     # 荷开得正好（画外）
    "S02": (1.62, 2.67),     # 风很舒服
    "S05": (2.52, 4.02),     # 前面便是街市了
    "S07B": (0.81, 1.95),    # 我们去桥上看看
}

#: 逐镜轻微色偏修正。S02 偏冷，S05/S07 偏黄；只做很小的 offset，
#: 不动曝光和饱和度，避免把已经统一的宋式低饱和调色拉花。
COLOR_MATCH = {
    "S02": "colorbalance=rs=0.018:gs=0.008:bs=-0.010",
    "S05": "colorbalance=rs=-0.018:bs=0.028",
    "S07A": "colorbalance=rs=-0.030:bs=0.040",
    "S07B": "colorbalance=rs=-0.030:bs=0.040",
}

#: 逐镜响度目标。对白镜稍高，空镜稍低；S09 有原生古琴/箫，留一点动态。
SHOT_LUFS = {
    "S01": -21.0,
    "S02": -19.5,
    "S03": -21.5,
    "S04": -21.5,
    "S05": -19.5,
    "S06": -21.0,
    "S07A": -21.0,
    "S07B": -19.5,
    "S09": -19.0,
}
GAIN_RANGE = (-6.0, 12.0)

MASTER_LUFS = -19.0
TRUE_PEAK = 0.84  # -1.5 dBFS


def ffmpeg() -> str:
    exe = assemble.find_ffmpeg(None)
    if not exe:
        raise SystemExit("找不到 ffmpeg：pip install imageio-ffmpeg 或装系统 ffmpeg")
    return exe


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
        source = SOURCE_FRAMES[shot_id]
        if in_frame < 0 or dur <= 0 or in_frame + dur > source:
            raise SystemExit(
                f"{shot_id} 越界：入帧 {in_frame} + 时长 {dur} > 素材 {source} 帧"
            )
        start, end = SPEECH.get(shot_id, (0.0, 0.0))
        if end <= start:
            continue
        lead = start - in_frame / FPS
        tail = (in_frame + dur) / FPS - end
        lead_max = 2.50
        if not (0.03 <= lead <= lead_max):
            raise SystemExit(
                f"{shot_id} 台词前余量 {lead:.2f}s 不在 0.03–{lead_max:.2f}s"
            )
        if tail < 0.02:
            raise SystemExit(f"{shot_id} 台词后余量只有 {tail:.2f}s，会切到字")


def soft_limit(audio: np.ndarray, ceiling: float = TRUE_PEAK) -> np.ndarray:
    """透明限幅：只削过冲瞬态，不整体拉低电平。"""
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
    gain = np.minimum(smoothed, need)
    out = audio * gain[:, None]
    top = float(np.max(np.abs(out)))
    if top > ceiling:
        out *= ceiling / top
    return out


def _fade(seg: np.ndarray, n_in: int, n_out: int) -> np.ndarray:
    if n_in > 0 and len(seg) > n_in:
        seg[:n_in] *= np.linspace(0.0, 1.0, n_in)[:, None]
    if n_out > 0 and len(seg) > n_out:
        seg[-n_out:] *= np.linspace(1.0, 0.0, n_out)[:, None]
    return seg


def _decode_segment(exe: str, src: Path, start: float, end: float) -> np.ndarray:
    """解一段 48k 立体声 PCM，按秒裁。"""
    raw = TMP / "_bed_tmp.wav"
    subprocess.run(
        [exe, "-y", "-hide_banner", "-loglevel", "error",
         "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", str(src),
         "-vn", "-ac", "2", "-ar", str(SR), "-c:a", "pcm_s16le", str(raw)],
        check=True,
    )
    return read_wav(raw)


def build_ambience_bed(exe: str, log=print) -> np.ndarray:
    """用本片自己的环境声拼一条 30s 底噪，填 S03/S04/S06 的近静音。

    H3 原生音效电平极不稳定：S01 -20 LUFS，S03/S04/S06 只有 -41 LUFS 左右。
    这里从 S01（航拍风、水、鸟）、S04（桥上荷叶水声）、S02（桥面衣料/水声）
    和 S07A（市井底噪）里取没有人声的片段，交叉淡入拼成一条 30s 的底噪，
    压到 -35 LUFS 铺在全片下面：对白时听不见，切到静镜时接得住，
    S09 的古琴/箫起来时也不会突兀。
    """
    s01 = CLIPS / f"{PREFIX}-S01.mp4"
    s02 = CLIPS / f"{PREFIX}-S02.mp4"
    s04 = CLIPS / f"{PREFIX}-S04.mp4"
    s07a = CLIPS / f"{PREFIX}-S07A.mp4"
    # S01 的人声在 2.07–3.18s，S02 在 1.62–2.67s，避开这两段。
    parts = [
        _decode_segment(exe, s01, 0.0, 1.8),
        _decode_segment(exe, s01, 3.30, 4.30),
        _decode_segment(exe, s04, 0.0, 2.8),
        _decode_segment(exe, s02, 0.0, 1.2),
        _decode_segment(exe, s02, 2.75, 3.00),
        _decode_segment(exe, s07a, 0.0, 1.8),
    ]
    loop = np.concatenate(parts, axis=0)
    target = int(round(TOTAL_FRAMES / FPS * SR))
    fade = int(0.45 * SR)
    out = loop.copy()
    while len(out) < target + fade:
        base = out[-fade:].copy()
        add = loop[:fade].copy()
        base *= np.linspace(1.0, 0.0, fade)[:, None]
        add *= np.linspace(0.0, 1.0, fade)[:, None]
        out = np.concatenate([out[:-fade], base + add, loop[fade:]], axis=0)
    out = out[:target]
    # 很慢的幅度起伏，打散 6–13s 循环的“可识别重复感”。
    t = np.arange(len(out), dtype=np.float32) / SR
    out *= (0.965 + 0.035 * np.sin(2 * np.pi * 0.055 * t + 0.7))[:, None]
    _fade(out, int(0.8 * SR), int(1.2 * SR))
    bed_wav = TMP / "_bed.wav"
    write_wav(bed_wav, out)
    loud = measure_lufs(bed_wav, exe)
    gain_db = -35.0 - loud
    out = out * (10 ** (gain_db / 20.0))
    log(f"  底噪：{loud:.2f} LUFS → {-35.0:.1f} LUFS（{gain_db:+.2f} dB）")
    return out


def build_audio(exe: str, log=print, bed_lufs: float = -35.0):
    TMP.mkdir(parents=True, exist_ok=True)
    pieces, gains = [], {}
    for shot_id, (in_frame, dur) in EDL.items():
        src = CLIPS / f"{PREFIX}-{shot_id}.mp4"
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
        fade = int(0.012 * SR)
        if len(seg) > 2 * fade:
            seg[:fade] *= np.linspace(0, 1, fade)[:, None]
            seg[-fade:] *= np.linspace(1, 0, fade)[:, None]
        # 镜头之间的情绪过渡：S07B 市井声退，S09 古琴/箫升。
        if shot_id == "S07B":
            _fade(seg, 0, int(0.20 * SR))
        if shot_id == "S09":
            _fade(seg, int(0.30 * SR), int(1.20 * SR))
        seg_wav = TMP / f"{shot_id}.seg.wav"
        write_wav(seg_wav, seg)
        loud = measure_lufs(seg_wav, exe)
        gain_db = float(np.clip(SHOT_LUFS[shot_id] - loud, *GAIN_RANGE))
        gains[shot_id] = (round(loud, 2), round(gain_db, 2))
        pieces.append(seg * (10 ** (gain_db / 20.0)))
        log(f"  {shot_id}: I={loud:6.2f} LUFS → {gain_db:+5.2f} dB")

    audio = np.concatenate(pieces, axis=0)
    target = int(round(TOTAL_FRAMES / FPS * SR))
    if len(audio) < target:
        audio = np.pad(audio, ((0, target - len(audio)), (0, 0)))
    audio = audio[:target]
    if bed_lufs:
        audio = audio + build_ambience_bed(exe, log=log)

    edit_wav = TMP / "song_edit_audio.wav"
    write_wav(edit_wav, audio)
    mix_lufs = measure_lufs(edit_wav, exe)
    master = float(np.clip(MASTER_LUFS - mix_lufs, -6.0, 6.0))
    audio = audio * (10 ** (master / 20.0))
    _fade(audio, int(0.60 * SR), int(1.40 * SR))
    audio = soft_limit(audio)
    write_wav(edit_wav, audio)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    log(f"  混音 {mix_lufs:.2f} LUFS → 母带 {master:+.2f} dB；峰值 {peak:.3f}")
    return edit_wav, gains


def build_command(exe: str, audio: Path, out: Path, crf: int,
                  width: int, height: int) -> list[str]:
    inputs: list[str] = []
    filters: list[str] = []
    for index, (shot_id, (in_frame, dur)) in enumerate(EDL.items()):
        inputs += ["-i", str(CLIPS / f"{PREFIX}-{shot_id}.mp4")]
        chain = (
            f"[{index}:v]trim=start_frame={in_frame}:end_frame={in_frame + dur},"
            f"setpts=PTS-STARTPTS,fps={FPS}"
        )
        if shot_id in COLOR_MATCH:
            chain += "," + COLOR_MATCH[shot_id]
        # S02：剧本的「快速横移」在生成端没有完全发生，成片补一个 0.45s
        # 的横向 settle——从画面左侧的荷塘/栏杆滑到两人脸上。
        if shot_id == "S02":
            chain += (
                ",crop=920:518:x='(iw-ow)*min(t/0.45,1)':y=29,"
                "scale=1024:576:flags=lanczos"
            )
        filters.append(chain + f"[v{index}]")

    concat_in = "".join(f"[v{i}]" for i in range(len(EDL)))
    grade = (
        # 柔光：只给高光一点点宋画的润，不做现代 halation
        "split[g0][g1];"
        "[g1]gblur=sigma=14,eq=brightness=0.05[gl];"
        "[g0][gl]blend=all_mode=screen:all_opacity=0.08,"
        # 低饱和、轻对比、青灰阴影、月白高光
        "eq=contrast=1.05:brightness=-0.008:saturation=0.88,"
        "colorbalance=rs=-0.03:bs=0.05:rm=0.015:bm=0.02:rh=0.05:gh=0.015:bh=-0.04,"
        "curves=master='0/0.03 0.28/0.27 0.72/0.73 1/0.98',"
        # 1080p 上采样 + 轻锐化 + 暗角 + 胶片颗粒 + 首尾淡入淡出
        f"scale={width}:{height}:flags=lanczos,"
        "unsharp=5:5:0.45:5:5:0.0,"
        "vignette=PI/5.2,"
        "noise=alls=3:allf=t,"
        "fade=t=in:st=0:d=0.60,"
        "fade=t=out:st=29.20:d=0.80,"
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
        "-t", "30.000",
        str(out),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="装配《汴河荷风》30s 1080p 成片")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--crf", type=int, default=19)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--dry-run", action="store_true", help="只打印命令")
    parser.add_argument("--no-bed", action="store_true",
                        help="不加 30s 环境底噪（默认加，填近静音镜）")
    args = parser.parse_args(argv)

    check_edl()
    missing = [sid for sid in EDL
               if not (CLIPS / f"{PREFIX}-{sid}.mp4").is_file()]
    if missing:
        print("缺素材：" + ", ".join(missing)
              + "；先跑 python scripts/shoot_song_bianhe.py --stage videos")
        return 1

    exe = ffmpeg()
    print(f"EDL {TOTAL_FRAMES} 帧 / {TOTAL_FRAMES / FPS:.3f}s；素材 {len(EDL)} 段")
    audio, gains = build_audio(exe, bed_lufs=0.0 if args.no_bed else -35.0)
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
