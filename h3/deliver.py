"""成片交付后处理：上采样、淡入淡出、片名、底噪、切点微淡。

生成链路只管「画面/声音对不对」，交付层负责「能不能直接发」：

* 2× 上采样（默认 lanczos + 轻锐化）；
* 片头/片尾淡入淡出；
* 可选片名（默认微软雅黑，支持中文）；
* 可选底噪（粉/棕噪 + 低通，压住镜间硬切的「真空感」）；
* 可选切点微淡（在已知镜头边界做 30–60ms 的增益下潜，削掉爆音）。

用法::

    h3 deliver work/clip/dragon-inn.mp4 --scale 2 --title "龙门客栈" \
        --bed-db -42 --cuts 1.625,3.25,4.875

``--cuts`` 可以从 ``h3 project show`` 的时轴抄；不传就只做淡入淡出 + 底噪。
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import assemble

#: 片名默认字体（Windows 自带；没有就退回 drawtext 默认字体）。
DEFAULT_FONT = "C:/Windows/Fonts/msyh.ttc"


@dataclass(frozen=True)
class DeliverOptions:
    """交付参数。"""

    scale: int = 2
    fade_in: float = 0.4
    fade_out: float = 0.6
    title: str = ""
    font: str = DEFAULT_FONT
    title_size: int = 52
    title_y: str = "h*0.12"
    bed_db: float | None = None
    cut_fade_ms: int = 45
    cuts: tuple[float, ...] = field(default_factory=tuple)
    crf: int = 17
    preset: str = "slow"


def _drawtext_escape(text: str) -> str:
    """drawtext 的 text 里要转义 ``\\ : ' %``。"""
    out = text.replace("\\", r"\\").replace(":", r"\:")
    out = out.replace("'", r"\'").replace("%", r"\%")
    return out


def _fontfile(path: str) -> str:
    """ffmpeg filter 里的 Windows 路径：正斜杠 + 转义盘符冒号。"""
    return path.replace("\\", "/").replace(":", r"\:")


def _cut_volume_expr(cuts: tuple[float, ...], fade_ms: int) -> str:
    """在切点附近把增益压到 0.35，避免硬切爆音。"""
    width = max(0.005, fade_ms / 1000.0)
    expr = "1"
    for cut in cuts:
        expr = (
            f"if(between(t,{cut - width:.4f},{cut + width:.4f}),0.35,{expr})"
        )
    return expr


def build_filters(duration: float, opts: DeliverOptions) -> tuple[str, str]:
    """返回 ``(video_filter, audio_filter)``。纯函数，方便测试。"""
    video: list[str] = []
    if opts.scale and opts.scale != 1:
        video.append(
            f"scale=iw*{opts.scale}:ih*{opts.scale}:flags=lanczos"
        )
        video.append("unsharp=5:5:0.4:5:5:0.0")
    if opts.fade_in > 0:
        video.append(f"fade=t=in:st=0:d={opts.fade_in:.3f}")
    if opts.fade_out > 0:
        start = max(0.0, duration - opts.fade_out)
        video.append(f"fade=t=out:st={start:.3f}:d={opts.fade_out:.3f}")
    if opts.title.strip():
        video.append(
            "drawtext="
            f"fontfile='{_fontfile(opts.font)}':"
            f"text='{_drawtext_escape(opts.title)}':"
            f"fontsize={opts.title_size}:fontcolor=white@0.92:"
            f"x=(w-text_w)/2:y={opts.title_y}:"
            "shadowcolor=black@0.6:shadowx=2:shadowy=2:"
            "enable='between(t,0.15,3.0)'"
        )

    audio: list[str] = []
    if opts.fade_in > 0:
        audio.append(f"afade=t=in:st=0:d={opts.fade_in:.3f}")
    if opts.fade_out > 0:
        start = max(0.0, duration - opts.fade_out)
        audio.append(f"afade=t=out:st={start:.3f}:d={opts.fade_out:.3f}")
    if opts.cuts and opts.cut_fade_ms > 0:
        expr = _cut_volume_expr(opts.cuts, opts.cut_fade_ms)
        audio.append(f"volume='{expr}':eval=frame")

    return ",".join(video) or "null", ",".join(audio) or "anull"


def build_command(
    ffmpeg: str,
    src: Path,
    dest: Path,
    duration: float,
    opts: DeliverOptions,
) -> list[str]:
    """构造 ffmpeg 命令（不执行，方便测试）。"""
    vf, af = build_filters(duration, opts)
    cmd = [ffmpeg, "-y", "-i", str(src)]
    pieces = [f"[0:v]{vf}[v]"]
    if opts.bed_db is not None:
        cmd += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i",
                "anoisesrc=color=brown:amplitude=0.05"]
        pieces.append(f"[0:a]{af}[a0]")
        pieces.append(
            f"[1:a]lowpass=f=1200,volume={opts.bed_db}dB[bed]"
        )
        pieces.append(
            "[a0][bed]amix=inputs=2:duration=first:dropout_transition=0:"
            "normalize=0[a]"
        )
    else:
        pieces.append(f"[0:a]{af}[a]")
    cmd += [
        "-filter_complex", ";".join(pieces),
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", opts.preset, "-crf", str(opts.crf),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart",
        str(dest),
    ]
    return cmd


def render(
    src: Path,
    dest: Path,
    *,
    opts: DeliverOptions | None = None,
    ffmpeg: str | None = None,
    log=print,
) -> Path:
    """执行交付后处理，返回输出路径。"""
    opts = opts or DeliverOptions()
    ffmpeg = assemble.find_ffmpeg(ffmpeg)
    duration = assemble.probe_duration(src, "", ffmpeg)
    if duration <= 0:
        raise ValueError(f"读不出时长：{src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_command(ffmpeg, src, dest, duration, opts)
    log(f"  交付后处理：{opts.scale}× / fade {opts.fade_in:.2f}+{opts.fade_out:.2f}s"
        f" / 底噪 {'关' if opts.bed_db is None else f'{opts.bed_db:.0f}dB'}"
        f" / 切点 {len(opts.cuts)} 个")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not dest.is_file():
        tail = (proc.stderr or "")[-1500:]
        raise RuntimeError(f"交付后处理失败：{tail}")
    return dest
