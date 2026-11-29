#!/usr/bin/env python3
"""《娘子，我爱你》30 秒成片装配：5 段素材 -> 1920×1080 / 16:9 / 24fps / 30.000s。

生成端是 1024×576 / 24fps，5 段合计 790 帧（32.917s）。成片要 720 帧整
（30.000s），所以整条时间线统一压 790/720 = 1.09722×；音、画同速率，
口型同步一个音节都不动。24 秒固定镜头由 S01A–S01D 四段末帧接力，
6 秒过肩推镜是 S02；硬切落在 S01D 末尾 B 的凝视上。

声音：逐段解码 48 kHz PCM → 逐段轻对齐（±4 dB）→ 拼接 → atempo 同速率
→ 整体到 -19.5 LUFS → 峰值限到 -1.5 dBFS。全片无配乐。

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
TOTAL_FRAMES = 720
SR = 48000

#: 五段素材的顺序与生成帧数。S01A–S01D 是同一个固定机位，末帧接力；
#: S02 换过肩机位。总和 790 帧 = 32.917s。
SHOTS: tuple[tuple[str, int], ...] = (
    ("S01A", 226),
    ("S01B", 141),
    ("S01C", 141),
    ("S01D", 124),
    ("S02", 158),
)
SOURCE_FRAMES = sum(frames for _, frames in SHOTS)
TIME_SCALE = SOURCE_FRAMES / TOTAL_FRAMES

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


def check_sources(exe: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for shot_id, want in SHOTS:
        src = clip_path(shot_id)
        if not src.is_file():
            raise SystemExit(f"缺素材：{src}")
        have = probe_frames(src, exe)
        if have != want:
            raise SystemExit(f"{shot_id} 帧数 {have} != 预期 {want}")
        counts[shot_id] = have
    if sum(counts.values()) != SOURCE_FRAMES:
        raise SystemExit("素材总帧数与 SHOTS 表不一致")
    return counts


def build_audio(exe: str, log=print) -> Path:
    """逐段轻对齐 -> 拼接 -> 统一时压 -> 母带。"""
    TMP.mkdir(parents=True, exist_ok=True)
    pieces, gains = [], {}
    for shot_id, _frames in SHOTS:
        src = clip_path(shot_id)
        raw = TMP / f"{shot_id}.48k.wav"
        subprocess.run(
            [exe, "-y", "-hide_banner", "-loglevel", "error",
             "-i", str(src), "-vn", "-ac", "2", "-ar", str(SR),
             "-c:a", "pcm_s16le", str(raw)],
            check=True,
        )
        data = read_wav(raw)
        # 切点 8 ms 微淡：AAC 硬切容易爆音；台词离切点 ≥ 80 ms 不会被吃掉。
        fade = int(0.008 * SR)
        if len(data) > 2 * fade:
            data[:fade] *= np.linspace(0, 1, fade)[:, None]
            data[-fade:] *= np.linspace(1, 0, fade)[:, None]
        seg_wav = TMP / f"{shot_id}.seg.wav"
        write_wav(seg_wav, data)
        loud = measure_lufs(seg_wav, exe)
        gain_db = float(np.clip(SHOT_LUFS - loud, *GAIN_RANGE))
        gains[shot_id] = (round(loud, 2), round(gain_db, 2))
        pieces.append(data * (10 ** (gain_db / 20.0)))
        log(f"  {shot_id}: I={loud:6.2f} LUFS -> {gain_db:+5.2f} dB")

    audio = np.concatenate(pieces, axis=0)
    concat_wav = TMP / "concat_48k.wav"
    write_wav(concat_wav, audio)

    # 音画同速率：790 帧素材 -> 720 帧成片。
    sped = TMP / "concat_sped.wav"
    subprocess.run(
        [exe, "-y", "-hide_banner", "-loglevel", "error",
         "-i", str(concat_wav), "-filter:a", f"atempo={TIME_SCALE:.6f}",
         "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s16le", str(sped)],
        check=True,
    )

    data = read_wav(sped)
    target = TOTAL_FRAMES / FPS
    target_samples = int(round(target * SR))
    if len(data) < target_samples:
        data = np.pad(data, ((0, target_samples - len(data)), (0, 0)))
    data = data[:target_samples]

    mix_lufs = measure_lufs(sped, exe)
    master = float(np.clip(MASTER_LUFS - mix_lufs, -6.0, 6.0))
    data = data * (10 ** (master / 20.0))
    # 头 12 ms / 尾 250 ms 防爆音；不在台词中间做淡出。
    n_in, n_out = int(0.012 * SR), int(0.250 * SR)
    data[:n_in] *= np.linspace(0, 1, n_in)[:, None]
    data[-n_out:] *= np.linspace(1, 0, n_out)[:, None]
    peak = float(np.max(np.abs(data)))
    if peak > TRUE_PEAK:
        data *= TRUE_PEAK / peak
    out_wav = TMP / "final.wav"
    write_wav(out_wav, data)
    log(f"  混音 {mix_lufs:.2f} LUFS -> 母带 {master:+.2f} dB；峰值 {peak:.3f}")
    return out_wav


def grade_chain() -> str:
    """宋式日光 · 茶褐 + 靛青的胶片链（逐字定死，可复现）。"""
    return (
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
        f"fade=t=out:st={TOTAL_FRAMES / FPS - 0.30:.3f}:d=0.30,"
        "format=yuv420p"
    )


def build_command(exe: str, audio: Path, out: Path, crf: int) -> list[str]:
    inputs: list[str] = []
    filters: list[str] = []
    for index, (shot_id, frames) in enumerate(SHOTS):
        inputs += ["-i", str(clip_path(shot_id))]
        filters.append(
            f"[{index}:v]trim=end_frame={frames},setpts=PTS-STARTPTS,fps={FPS}[v{index}]"
        )
    concat_in = "".join(f"[v{i}]" for i in range(len(SHOTS)))
    filters.append(
        f"{concat_in}concat=n={len(SHOTS)}:v=1:a=0[vcat];"
        f"[vcat]setpts=(PTS-STARTPTS)/{TIME_SCALE:.6f},fps={FPS},"
        f"{grade_chain()}[vout]"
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
        "-t", f"{TOTAL_FRAMES / FPS:.3f}",
        str(out),
    ]


def make_stills(exe: str, out: Path) -> None:
    poster = out.with_name("娘子我爱你_海报帧.png")
    slap = out.with_name("娘子我爱你_巴掌帧.png")
    subprocess.run(
        [exe, "-y", "-hide_banner", "-loglevel", "error", "-ss", "0.80",
         "-i", str(out), "-frames:v", "1", str(poster)],
        check=True,
    )
    subprocess.run(
        [exe, "-y", "-hide_banner", "-loglevel", "error", "-ss", "24.25",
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
        for shot_id, want in SHOTS:
            src = clip_path(shot_id)
            if not src.is_file():
                print(f"{shot_id}: 缺素材")
                continue
            have = probe_frames(src, exe)
            print(f"{shot_id}: {have} 帧（{have / FPS:.3f}s）; 预期 {want}")
        print(f"合计 {SOURCE_FRAMES} 帧 -> 压 {TIME_SCALE:.6f}× -> {TOTAL_FRAMES} 帧")
        return 0

    check_sources(exe)
    print(
        f"素材 {SOURCE_FRAMES} 帧（{SOURCE_FRAMES / FPS:.3f}s）"
        f" -> 压 {TIME_SCALE:.6f}× -> {TOTAL_FRAMES} 帧 / {TOTAL_FRAMES / FPS:.3f}s"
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
