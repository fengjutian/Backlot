"""成片合成：裁剪 → 拼接 → 淡入淡出。

上游的做法是「丢进剪映手动卡点」，这里用 ffmpeg 全自动完成，且**逐帧对齐剧本时轴**。

时间轴来自 :mod:`h3.plan`：10 段的原始素材总长 25.46s（611 帧 / 24fps），
按每镜的目标片长裁剪后正好 20.0s，再加头尾 0.5s 黑场淡入淡出 → 20.04s。

三步走：

1. **裁剪** —— 每段用同一套编码参数重新编码到目标时长（保证 concat 可直接 copy）
2. **拼接** —— concat demuxer，``-c copy`` 不重编码
3. **调色收尾** —— 整体黑场淡入淡出（视频 ``fade`` + 音频 ``afade``）

裁剪步骤必须**重编码**：``-c copy`` 配合 ``-t`` 只能在关键帧处断开，
会出现首帧丢失或音画不同步。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from . import plan

#: 成片编码参数。分段与成片保持一致，concat 才能 -c copy。
ENCODER_ARGS = [
    "-c:v", "libx264",
    "-preset", "medium",
    "-crf", "17",
    "-pix_fmt", "yuv420p",
    "-r", "24",
    "-g", "48",
    "-c:a", "aac",
    "-b:a", "192k",
    "-ar", "48000",
    "-ac", "2",
]


class FfmpegError(RuntimeError):
    """ffmpeg / ffprobe 调用失败。"""


@dataclass
class AssembleResult:
    output: Path
    duration: float
    segments: int
    fade_in: float
    fade_out: float
    seconds: float


# --------------------------------------------------------------------------
# 工具函数
# --------------------------------------------------------------------------


def find_ffmpeg(explicit: str | None = None) -> str:
    """定位 ffmpeg 可执行文件。

    查找顺序：显式路径 → PATH → imageio-ffmpeg 自带的静态二进制 → 常见安装目录。

    最后那个兜底很实用：``pip install imageio-ffmpeg`` 会在 wheel 里附带一份
    约 100 MB 的静态 ffmpeg（v9.x），装上就直接能用，不需要另外下载安装包。
    """
    if explicit:
        if Path(explicit).exists():
            return explicit
        raise FfmpegError(f"指定的 ffmpeg 不存在: {explicit}")
    found = shutil.which("ffmpeg")
    if found:
        return found

    try:
        import imageio_ffmpeg

        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        if bundled and Path(bundled).exists():
            return bundled
    except Exception:  # noqa: BLE001 - 没装就算了，继续往下找
        pass

    for candidate in (
        Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
        Path(r"C:\ffmpeg\ffmpeg.exe"),
        Path(r"D:\ffmpeg\bin\ffmpeg.exe"),
        Path("/usr/bin/ffmpeg"),
        Path("/opt/homebrew/bin/ffmpeg"),
    ):
        if candidate.exists():
            return str(candidate)

    raise FfmpegError(
        "找不到 ffmpeg。三种办法任选其一：\n"
        "  1) pip install imageio-ffmpeg        （自带静态 ffmpeg，最省事）\n"
        "  2) winget install --id Gyan.FFmpeg -e  （需要重开终端刷新 PATH）\n"
        "  3) 用 --ffmpeg 指定可执行文件的绝对路径"
    )


def find_ffprobe(explicit: str | None = None) -> str:
    """定位 ffprobe。

    **找不到时返回空字符串而不是抛异常**——``imageio-ffmpeg`` 只带 ffmpeg 不带 ffprobe，
    但我们并不是非要 ffprobe：探测逻辑会自动退回到解析 ``ffmpeg -i`` 的输出。
    """
    if explicit:
        if Path(explicit).exists():
            return explicit
        raise FfmpegError(f"指定的 ffprobe 不存在: {explicit}")
    found = shutil.which("ffprobe")
    if found:
        return found
    exe = shutil.which("ffmpeg")
    if exe:
        sibling = Path(exe).with_name("ffprobe.exe" if exe.endswith(".exe") else "ffprobe")
        if sibling.exists():
            return str(sibling)
    return ""


def run(cmd: Sequence[str]) -> str:
    """执行命令，失败时抛出带 stderr 的异常。"""
    proc = subprocess.run(
        list(cmd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        tail = (proc.stderr or "")[-1500:]
        raise FfmpegError(f"命令失败（退出码 {proc.returncode}）:\n{' '.join(cmd[:12])} ...\n{tail}")
    return proc.stdout


_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d\d):(\d\d(?:\.\d+)?)")
_AUDIO_RE = re.compile(r"Stream #\d+:\d+.*: Audio:", re.IGNORECASE)


def _probe_via_ffmpeg(path: Path, ffmpeg: str) -> tuple[float, bool]:
    """没有 ffprobe 时，解析 ``ffmpeg -i`` 的 stderr 拿时长和音轨信息。

    ``ffmpeg -i`` 读文件后会因为没给输出而以退出码 1 结束，
    但它已经把 Duration 和流信息打印到 stderr 了。
    """
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    text = proc.stderr or ""
    match = _DURATION_RE.search(text)
    if not match:
        raise FfmpegError(f"读不到 {path.name} 的时长（ffmpeg -i 输出里没有 Duration）")
    hours, minutes, seconds = match.groups()
    duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    return duration, bool(_AUDIO_RE.search(text))


def probe(path: Path, ffprobe: str) -> dict:
    """返回 ffprobe 的 JSON 输出。"""
    out = run([
        ffprobe, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ])
    return json.loads(out)


def probe_duration(path: Path, ffprobe: str, ffmpeg: str = "") -> float:
    """返回媒体时长（秒）。"""
    if not ffprobe:
        if not ffmpeg:
            ffmpeg = find_ffmpeg()
        return _probe_via_ffmpeg(path, ffmpeg)[0]
    info = probe(path, ffprobe)
    try:
        return float(info["format"]["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise FfmpegError(f"读不到 {path.name} 的时长") from exc


def has_audio(path: Path, ffprobe: str, ffmpeg: str = "") -> bool:
    """判断媒体里有没有音轨。"""
    if not ffprobe:
        if not ffmpeg:
            ffmpeg = find_ffmpeg()
        return _probe_via_ffmpeg(path, ffmpeg)[1]
    info = probe(path, ffprobe)
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


# --------------------------------------------------------------------------
# 命令构建（拆成纯函数，方便单测）
# --------------------------------------------------------------------------


def build_trim_cmd(
    *,
    ffmpeg: str,
    src: Path,
    dest: Path,
    duration: float,
    has_audio_stream: bool,
) -> list[str]:
    """构建「裁剪并统一编码」的命令。"""
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    if has_audio_stream:
        cmd += ["-i", str(src)]
    else:
        # 没有音轨就补一条静音轨，否则 concat 时各段流不一致会失败
        cmd += [
            "-i", str(src),
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        ]
    cmd += ["-t", f"{duration:.3f}"]
    if not has_audio_stream:
        cmd += ["-map", "0:v:0", "-map", "1:a:0"]
    cmd += ENCODER_ARGS
    cmd += ["-movflags", "+faststart", str(dest)]
    return cmd


def build_concat_cmd(*, ffmpeg: str, list_file: Path, dest: Path) -> list[str]:
    """构建「拼接」的命令。"""
    return [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-c", "copy", "-movflags", "+faststart", str(dest),
    ]


def build_fade_cmd(
    *,
    ffmpeg: str,
    src: Path,
    dest: Path,
    total_duration: float,
    fade_in: float,
    fade_out: float,
    title: str | None = None,
    title_font: str | None = None,
) -> list[str]:
    """构建「黑场淡入淡出 + 可选片名字幕」的命令。"""
    fade_out_start = max(0.0, total_duration - fade_out)

    video_filters = []
    if title and title_font:
        # 片名竖排在左上角留白处
        video_filters.append(
            f"drawtext=fontfile='{title_font}':text='{title}':"
            f"x=w*0.06:y=h*0.10:fontsize=h*0.085:fontcolor=black@0.82:"
            f"line_spacing=h*0.12"
        )
    video_filters.append(f"fade=t=in:st=0:d={fade_in:.3f}")
    video_filters.append(f"fade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}")

    audio_filters = [
        f"afade=t=in:st=0:d={fade_in:.3f}",
        f"afade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}",
    ]

    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        # 用 -t 把成片总长卡死到计划值。
        # AAC 编码按 1024 样本对齐，每段裁剪后都会比目标长 20~50ms，
        # 10 段累积下来能偏出 0.2s。这一步本来就要重编码，顺手切准最划算。
        "-t", f"{total_duration:.3f}",
        "-vf", ",".join(video_filters),
        "-af", ",".join(audio_filters),
        "-c:v", "libx264", "-preset", "medium", "-crf", "17",
        "-pix_fmt", "yuv420p", "-r", "24",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(dest),
    ]
    return cmd


def write_concat_list(paths: Sequence[Path], dest: Path) -> Path:
    """写 concat demuxer 清单。路径里的反斜杠要转义成正斜杠。"""
    lines = []
    for path in paths:
        safe = str(path.resolve()).replace("\\", "/")
        lines.append(f"file '{safe}'")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------


def assemble(
    videos_dir: Path,
    out_path: Path,
    *,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    fade_in: float = 0.5,
    fade_out: float = 0.5,
    title: str | None = None,
    title_font: str | None = None,
    keep_temp: bool = False,
    log=lambda _s: None,
) -> AssembleResult:
    """把 10 段视频合成为成片。

    :param videos_dir: 存放 ``S01.mp4`` … ``S09.mp4`` 的目录。
    :param out_path: 成片输出路径。
    :param fade_in: 开头黑场淡入秒数。
    :param fade_out: 结尾黑场淡出秒数。
    :param title: 可选片名，用 ffmpeg drawtext 叠在画面上（需要 ``title_font``）。
    """
    import time

    started = time.time()
    ffmpeg_bin = find_ffmpeg(ffmpeg)
    ffprobe_bin = find_ffprobe(ffprobe)

    temp_dir = out_path.parent / f".assemble_{out_path.stem}"
    if temp_dir.exists():
        shutil.rmtree(temp_dir, ignore_errors=True)
    temp_dir.mkdir(parents=True, exist_ok=True)

    try:
        trimmed: list[Path] = []
        for shot in plan.SHOTS:
            src = videos_dir / f"{shot.id}.mp4"
            if not src.exists():
                raise FfmpegError(f"缺少视频素材: {src}")
            dest = temp_dir / f"trim_{shot.id}.mp4"
            log(f"  裁剪 {shot.id}: {shot.frames} 帧 -> {shot.duration}s")
            run(build_trim_cmd(
                ffmpeg=ffmpeg_bin,
                src=src,
                dest=dest,
                duration=shot.duration,
                has_audio_stream=has_audio(src, ffprobe_bin, ffmpeg_bin),
            ))
            trimmed.append(dest)

        concat_list = write_concat_list(trimmed, temp_dir / "concat.txt")
        merged = temp_dir / "merged.mp4"
        log(f"  拼接 {len(trimmed)} 段")
        run(build_concat_cmd(ffmpeg=ffmpeg_bin, list_file=concat_list, dest=merged))

        total = plan.TOTAL_DURATION
        out_path.parent.mkdir(parents=True, exist_ok=True)
        log(f"  淡入淡出 -> {out_path.name}")
        run(build_fade_cmd(
            ffmpeg=ffmpeg_bin,
            src=merged,
            dest=out_path,
            total_duration=total,
            fade_in=fade_in,
            fade_out=fade_out,
            title=title,
            title_font=title_font,
        ))

        actual = probe_duration(out_path, ffprobe_bin, ffmpeg_bin)
        return AssembleResult(
            output=out_path,
            duration=round(actual, 3),
            segments=len(trimmed),
            fade_in=fade_in,
            fade_out=fade_out,
            seconds=round(time.time() - started, 2),
        )
    finally:
        if not keep_temp:
            shutil.rmtree(temp_dir, ignore_errors=True)
