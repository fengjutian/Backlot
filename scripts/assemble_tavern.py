#!/usr/bin/env python3
"""《娘子，我爱你》30 秒成片装配：5 段素材 -> 1920×1080 / 16:9 / 24fps / 30.000s。

两个镜头分别卡时长：
* 镜头一（S01A–S01D，固定双人中景）：素材 683 帧 -> 576 帧 / 24.000s；
* 镜头二（S02，过肩推镜）：素材 175 帧 -> 144 帧 / 6.000s。

S01 四段全部使用，S01A→S01B 的第一帧就是 S01A 的末帧，切点无缝；B 开口前
那 1.5 秒的停顿保留下来，读成她边嚼边不理会他。两个镜头各自统一时间压缩
（音、画同速率），所以口型同步不受影响。

声音：逐段解码 48 kHz PCM -> 逐段轻对齐（±4 dB）-> 分组拼接 -> 分组
atempo -> 合成 -> 整体到 -19.5 LUFS -> 峰值限到 -1.5 dBFS。全片无配乐。

用法::

    python scripts/assemble_tavern.py
    python scripts/assemble_tavern.py --probe
    python scripts/assemble_tavern.py --out work/film/test.mp4 --crf 23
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

CLIPS = ROOT / "work" / "clip" / "tavern"
TMP = ROOT / "work" / "edit" / "tavern"
DEFAULT_OUT = ROOT / "work" / "film" / "娘子我爱你_30s_1080p.mp4"
FPS = 24
SR = 48000

#: (镜 id, 入帧, 出帧)。四段全部使用，S01B 的第一帧就是 S01A 的末帧。
SHOTS: tuple[tuple[str, int, int], ...] = (
    ("S01A", 0, 226),
    ("S01B", 0, 141),
    ("S01C", 0, 158),
    ("S01D", 0, 158),
    ("S02", 0, 175),
)
SHOT1 = SHOTS[:4]
SHOT2 = SHOTS[4:]
TARGET1 = 576   # 24.000s
TARGET2 = 144   # 6.000s
TOTAL_FRAMES = TARGET1 + TARGET2

SHOT_LUFS = -20.0
GAIN_RANGE = (-4.0, 4.0)
MASTER_LUFS = -19.5
TRUE_PEAK = 0.841  # -1.5 dBFS


def ffmpeg() -> str:
    exe = assemble.find_ffmpeg(None)
    if not exe:
        raise SystemExit("找不到 ffmpeg：pip install imageio-ffmpeg 或装系统 ffmpeg")
    return exe


def clip_path(shot_id: str) -> Path:
    return CLIPS / f"{shot_id}.mp4"


def probe_frames(path: Path, exe: str) -> int:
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


def source_frames(group: tuple[tuple[str, int, int], ...]) -> int:
    return sum(end - start for _, start, end in group)


def check_sources(exe: str) -> None:
    for shot_id, start, end in SHOTS:
        src = clip_path(shot_id)
        if not src.is_file():
            raise SystemExit(f"缺素材：{src}")
        have = probe_frames(src, exe)
        if have < end:
            raise SystemExit(f"{shot_id} 只有 {have} 帧，需要到 {end}")
        print(f"  {shot_id}: {have} 帧，用 {start}..{end}（{end - start} 帧）")


def _tavern_bed(exe: str, seconds: float, level: float = 0.012) -> np.ndarray:
    """从 S01B 开头（B 还没开口）取一段酒楼底噪，循环成 seconds 长的床。

    S02 的原生音轨在巴掌前几乎是数字静音；硬切过去会像突然关掉大堂。
    用同一场戏、同一张桌的底噪补一层，只铺在 S02 开头，不碰对白。
    """
    src = clip_path("S01B")
    wav = TMP / "bed_src.wav"
    subprocess.run(
        [exe, "-y", "-hide_banner", "-loglevel", "error",
         "-i", str(src), "-vn", "-ac", "2", "-ar", str(SR),
         "-c:a", "pcm_s16le", str(wav)],
        check=True,
    )
    data = read_wav(wav)
    a, b = int(0.20 * SR), int(1.60 * SR)
    seed = data[a:b].copy()
    need = int(seconds * SR)
    fade = int(0.06 * SR)
    hop = max(1, len(seed) - fade)
    bed = np.zeros((need, seed.shape[1]), dtype=np.float32)
    pos = 0
    while pos < need:
        chunk = seed.copy()
        chunk[:fade] *= np.linspace(0, 1, fade)[:, None]
        chunk[-fade:] *= np.linspace(1, 0, fade)[:, None]
        end = min(pos + len(chunk), need)
        bed[pos:end] += chunk[:end - pos]
        pos += hop
    bed *= level / max(1e-6, float(np.sqrt((bed ** 2).mean())))
    n_in, n_out = int(0.05 * SR), int(0.30 * SR)
    bed[:n_in] *= np.linspace(0, 1, n_in)[:, None]
    bed[-n_out:] *= np.linspace(1, 0, n_out)[:, None]
    return bed


def build_group_audio(
    exe: str, group: tuple[tuple[str, int, int], ...],
    target_frames: int, label: str, log=print,
) -> np.ndarray:
    pieces, gains = [], {}
    for shot_id, start, end in group:
        src = clip_path(shot_id)
        raw = TMP / f"{shot_id}.48k.wav"
        subprocess.run(
            [exe, "-y", "-hide_banner", "-loglevel", "error",
             "-i", str(src), "-vn", "-ac", "2", "-ar", str(SR),
             "-c:a", "pcm_s16le", str(raw)],
            check=True,
        )
        data = read_wav(raw)
        a = int(round(start / FPS * SR))
        b = int(round(end / FPS * SR))
        seg = data[a:b].copy()
        if shot_id == "S02":
            bed = _tavern_bed(exe, min(2.4, len(seg) / SR))
            seg[:len(bed)] += bed
            log("  S02: 补一层酒楼底噪（0–2.4s）")
        # 切点 8 ms 微淡：AAC 硬切容易爆音；台词离切点 ≥ 80 ms 不会被吃掉。
        fade = int(0.008 * SR)
        if len(seg) > 2 * fade:
            seg[:fade] *= np.linspace(0, 1, fade)[:, None]
            seg[-fade:] *= np.linspace(1, 0, fade)[:, None]
        seg_wav = TMP / f"{shot_id}.seg.wav"
        write_wav(seg_wav, seg)
        loud = measure_lufs(seg_wav, exe)
        gain_db = float(np.clip(SHOT_LUFS - loud, *GAIN_RANGE))
        gains[shot_id] = (round(loud, 2), round(gain_db, 2))
        pieces.append(seg * (10 ** (gain_db / 20.0)))
        log(f"  {shot_id}: I={loud:6.2f} LUFS -> {gain_db:+5.2f} dB")

    audio = np.concatenate(pieces, axis=0)
    concat_wav = TMP / f"{label}_concat.wav"
    write_wav(concat_wav, audio)

    scale = source_frames(group) / target_frames
    sped = TMP / f"{label}_sped.wav"
    subprocess.run(
        [exe, "-y", "-hide_banner", "-loglevel", "error",
         "-i", str(concat_wav), "-filter:a", f"atempo={scale:.6f}",
         "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", str(sped)],
        check=True,
    )
    data = read_wav(sped)
    want = int(round(target_frames / FPS * SR))
    if len(data) < want:
        data = np.pad(data, ((0, want - len(data)), (0, 0)))
    return data[:want]


def build_audio(exe: str, log=print) -> Path:
    TMP.mkdir(parents=True, exist_ok=True)
    a1 = build_group_audio(exe, SHOT1, TARGET1, "shot1", log=log)
    a2 = build_group_audio(exe, SHOT2, TARGET2, "shot2", log=log)
    data = np.concatenate([a1, a2], axis=0)

    mix_wav = TMP / "mix.wav"
    write_wav(mix_wav, data)
    mix_lufs = measure_lufs(mix_wav, exe)
    out_wav = TMP / "final.wav"
    subprocess.run(
        [exe, "-y", "-hide_banner", "-loglevel", "error",
         "-i", str(mix_wav),
         "-af", f"loudnorm=I={MASTER_LUFS}:TP=-1.5:LRA=11",
         "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )
    final_lufs = measure_lufs(out_wav, exe)
    log(f"  混音 {mix_lufs:.2f} LUFS -> 母带 {final_lufs:.2f} LUFS")
    return out_wav


def grade_chain() -> str:
    """宋式日光 · 茶褐 + 靛青的胶片链（逐字定死，可复现）。"""
    return (
        # 0) 补一帧尾巴：fps 重采样会把最后一帧卡在边界外，补 1 秒克隆再截 720 帧
        "tpad=stop_mode=clone:stop_duration=1,"
        # 1) 窗光 halation：很轻的一层 screen，只给高光晕
        "split[g0][g1];"
        "[g1]gblur=sigma=18,eq=brightness=0.04[gl];"
        "[g0][gl]blend=all_mode=screen:all_opacity=0.10,"
        # 2) 调色：压饱和、轻提对比、暖高光冷阴影
        "eq=contrast=1.05:brightness=-0.005:saturation=0.87,"
        "colorbalance=rs=0.015:bs=-0.020:rm=0.010:bm=-0.010:rh=0.035:gh=0.008:bh=-0.030,"
        "curves=master='0/0.020 0.25/0.240 0.72/0.735 1/0.975',"
        # 3) 1.875× 上采样到 1920×1080 + 轻锐化 + 暗角 + 35mm 颗粒
        "scale=1920:1080:flags=lanczos,"
        "unsharp=5:5:0.42:5:5:0.0,"
        "vignette=PI/6,"
        "noise=alls=3:allf=t,"
        "fade=t=in:st=0:d=0.12,"
        f"fade=t=out:st={TOTAL_FRAMES / FPS - 0.08:.3f}:d=0.08,"
        "format=yuv420p"
    )


def build_command(exe: str, audio: Path, out: Path, crf: int) -> list[str]:
    inputs: list[str] = []
    filters: list[str] = []
    for index, (shot_id, start, end) in enumerate(SHOTS):
        inputs += ["-i", str(clip_path(shot_id))]
        filters.append(
            f"[{index}:v]trim=start_frame={start}:end_frame={end},"
            f"setpts=PTS-STARTPTS,fps={FPS}[v{index}]"
        )
    s1 = source_frames(SHOT1) / TARGET1
    s2 = source_frames(SHOT2) / TARGET2
    filters.append(
        "[v0][v1][v2][v3]concat=n=4:v=1:a=0[g1cat];"
        f"[g1cat]setpts=(PTS-STARTPTS)/{s1:.6f},fps={FPS}[g1];"
        f"[v4]setpts=(PTS-STARTPTS)/{s2:.6f},fps={FPS}[g2];"
        "[g1][g2]concat=n=2:v=1:a=0[vcat];"
        f"[vcat]{grade_chain()}[vout]"
    )
    return [
        exe, "-y", "-hide_banner", "-loglevel", "warning",
        *inputs, "-i", str(audio),
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", f"{len(SHOTS)}:a",
        "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-tune", "film",
        "-maxrate", "14M", "-bufsize", "28M",
        "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-r", str(FPS), "-frames:v", str(TOTAL_FRAMES),
        "-c:a", "aac", "-b:a", "320k", "-ar", str(SR), "-ac", "2",
        "-movflags", "+faststart",
        str(out),
    ]


def make_stills(exe: str, out: Path) -> None:
    poster = out.with_name("娘子我爱你_海报帧.png")
    slap = out.with_name("娘子我爱你_巴掌帧.png")
    subprocess.run(
        [exe, "-y", "-hide_banner", "-loglevel", "error", "-ss", "2.80",
         "-i", str(out), "-frames:v", "1", str(poster)],
        check=True,
    )
    subprocess.run(
        [exe, "-y", "-hide_banner", "-loglevel", "error", "-ss", "24.85",
         "-i", str(out), "-frames:v", "1", str(slap)],
        check=True,
    )
    print(f"POSTER {poster}")
    print(f"SLAP   {slap}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="装配《娘子，我爱你》30s 1080p 成片")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--crf", type=int, default=19)
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    exe = ffmpeg()
    if args.probe:
        check_sources(exe)
        print(f"镜头一 {source_frames(SHOT1)} 帧 -> {TARGET1} 帧；"
              f"镜头二 {source_frames(SHOT2)} 帧 -> {TARGET2} 帧")
        return 0

    check_sources(exe)
    print(
        f"镜头一 {source_frames(SHOT1)} 帧 -> {TARGET1} 帧 / 24.000s；"
        f"镜头二 {source_frames(SHOT2)} 帧 -> {TARGET2} 帧 / 6.000s"
    )
    audio = build_audio(exe)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_command(exe, audio, args.out, args.crf)
    if args.dry_run:
        print(" ".join(cmd))
        return 0
    print("编码中……")
    subprocess.run(cmd, check=True)
    make_stills(exe, args.out)
    print(f"WROTE {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
