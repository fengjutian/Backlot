"""成片合成：裁剪 → 拼接 → 淡入淡出。

上游的做法是「丢进剪映手动卡点」，这里用 ffmpeg 全自动完成，且**逐帧对齐剧本时轴**。

时间轴来自 :mod:`h3.plan`：10 段的原始素材总长 25.46s（611 帧 / 24fps），
按每镜的目标片长裁剪后正好 20.0s，再加头尾 0.5s 黑场淡入淡出 → 20.04s。

三步走：

1. **裁剪** —— 每段用同一套编码参数重新编码到目标时长（保证 concat 可直接 copy），
   同时按目标画幅做中心裁切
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

#: 成片目标画幅。H3 视频原生输出 1216x512（2.375:1），这里中心裁到 2.35:1。
DEFAULT_ASPECT = 2.35

# --------------------------------------------------------------------------
# 音频响度
# --------------------------------------------------------------------------
#
# H3 生成的原生音效**绝对电平极不一致**：实测同一批 10 段里，
# S01（空山风声）是 -50.6 LUFS，S06B（竹裂）是 -28.8 LUFS，差 22 dB。
# -50 LUFS 在任何播放设备上都基本听不见。
#
# 但**不能**直接用 loudnorm 拉平——剧本里刻意安排了
# 「S03 风声骤停只剩一记板子」「S08 死寂」「S07 狂风怒吼」的动态反差，
# 拉平就把叙事抹掉了。
#
# 所以这里的做法是：**只往上抬，且抬有限**。
# 每段按自己的实测响度算增益，夹在 [min_gain, max_gain] 之间，
# 过安静的抬到听得见，够响的原样保留，最后用 alimiter 兜住峰值。

#: 目标响度（LUFS）。-23 是广播标准，-18 是流媒体，这里取 -20。
DEFAULT_AUDIO_TARGET_LUFS = -20.0
#: 单段最多抬多少 dB。再多就会把 VAE 的底噪一起放大成嘶嘶声。
DEFAULT_AUDIO_MAX_GAIN = 20.0
#: 单段最多压多少 dB。负值表示可以略微压低。
DEFAULT_AUDIO_MIN_GAIN = -3.0
#: 限幅器阈值（线性）。AAC 编码后峰值会略微超过 1.0，留一点余量。
DEFAULT_LIMITER = "alimiter=limit=0.95:attack=5:release=50:level=disabled"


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
#: ffmpeg 的流信息行长这样：
#:   Stream #0:0(und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(...), 1216x512 [SAR ...]
#: 分辨率前面一定是「逗号 + 空格」，这样就不会误匹配 ``0x31637661`` 里的 codec id。
_SIZE_RE = re.compile(r",\s+(\d{2,5})x(\d{2,5})(?=[\s,\[])")


@dataclass(frozen=True)
class MediaInfo:
    """媒体文件的基本信息。"""

    duration: float
    has_audio: bool
    width: int = 0
    height: int = 0

    @property
    def aspect(self) -> float:
        """宽高比。拿不到分辨率时返回 0。"""
        if not self.width or not self.height:
            return 0.0
        return self.width / self.height


def _probe_via_ffmpeg(path: Path, ffmpeg: str) -> MediaInfo:
    """没有 ffprobe 时，解析 ``ffmpeg -i`` 的 stderr 拿时长、音轨和分辨率。

    ``ffmpeg -i`` 读文件后会因为没给输出而以退出码 1 结束，
    但它已经把 Duration 和流信息打印到 stderr 了。

    **必须走这条路**：本机只装了 ``ffmpeg.exe``，没有 ``ffprobe.exe``。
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

    width = height = 0
    size = _SIZE_RE.search(text)
    if size:
        width, height = int(size.group(1)), int(size.group(2))
    return MediaInfo(
        duration=duration,
        has_audio=bool(_AUDIO_RE.search(text)),
        width=width,
        height=height,
    )


def probe(path: Path, ffprobe: str) -> dict:
    """返回 ffprobe 的 JSON 输出。"""
    out = run([
        ffprobe, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ])
    return json.loads(out)


def probe_media(path: Path, ffprobe: str, ffmpeg: str = "") -> MediaInfo:
    """读出媒体信息。优先用 ffprobe，没有就退回解析 ``ffmpeg -i``。"""
    if not ffprobe:
        if not ffmpeg:
            ffmpeg = find_ffmpeg()
        return _probe_via_ffmpeg(path, ffmpeg)
    info = probe(path, ffprobe)
    duration = 0.0
    try:
        duration = float(info["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        raise FfmpegError(f"读不到 {path.name} 的时长") from None
    width = height = 0
    has_audio = False
    for stream in info.get("streams", []):
        kind = stream.get("codec_type")
        if kind == "video" and not width:
            width = int(stream.get("width") or 0)
            height = int(stream.get("height") or 0)
        elif kind == "audio":
            has_audio = True
    return MediaInfo(duration=duration, has_audio=has_audio, width=width, height=height)


def probe_duration(path: Path, ffprobe: str, ffmpeg: str = "") -> float:
    """返回媒体时长（秒）。"""
    return probe_media(path, ffprobe, ffmpeg).duration


def has_audio(path: Path, ffprobe: str, ffmpeg: str = "") -> bool:
    """判断媒体里有没有音轨。"""
    return probe_media(path, ffprobe, ffmpeg).has_audio


def probe_dimensions(path: Path, ffprobe: str, ffmpeg: str = "") -> tuple[int, int]:
    """返回媒体的 (宽, 高)。拿不到时返回 (0, 0)。"""
    info = probe_media(path, ffprobe, ffmpeg)
    return info.width, info.height


_LOUDNESS_RE = re.compile(r'"input_i"\s*:\s*"?(-?[\d.]+)')


def measure_loudness(path: Path, ffmpeg: str) -> float | None:
    """返回音频的综合响度（LUFS）。测不出来时返回 ``None``。

    用 ffmpeg 的 ``loudnorm`` 分析模式（只测量不改动）。
    静音轨会返回 ``-inf``，这时也按测不出来处理。
    """
    proc = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-nostats",
            "-i", str(path),
            "-af", "loudnorm=I=-23:TP=-2:print_format=json",
            "-f", "null", "NUL",
        ],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    matches = _LOUDNESS_RE.findall(proc.stderr or "")
    if not matches:
        return None
    try:
        value = float(matches[-1])
    except ValueError:
        return None
    if value <= -90.0:  # -inf / 纯静音
        return None
    return value


def plan_audio_gain(
    measured_lufs: float | None,
    *,
    target_lufs: float | None = DEFAULT_AUDIO_TARGET_LUFS,
    max_gain: float = DEFAULT_AUDIO_MAX_GAIN,
    min_gain: float = DEFAULT_AUDIO_MIN_GAIN,
) -> float:
    """按实测响度算出这一段该加多少增益（dB）。

    规则很简单：**只往上抬，抬有限**。

    * ``target_lufs`` 为 ``None`` 或 0 → 完全不处理，返回 0。
    * 测不出响度 → 不处理（可能是静音轨或纯视频）。
    * 需要的增益夹在 ``[min_gain, max_gain]`` 之间。

    这样「空山风声」（-50 LUFS）会被抬到 -30 LUFS 左右听得见，
    而「狂风怒吼」（本来就 -15 LUFS）几乎原样保留，动态反差还在。
    """
    if not target_lufs or measured_lufs is None:
        return 0.0
    desired = target_lufs - measured_lufs
    return max(min_gain, min(max_gain, desired))


# --------------------------------------------------------------------------
# 画幅裁切
# --------------------------------------------------------------------------
#
# H3 视频模型的原生输出是 1216x512（2.375:1），交付规格要的是 2.35:1。
# 差的这 0.025 不改画面看得见，但成片参数得对得上——所以在裁剪阶段
# 从画面中心切掉一点点宽度，而不是拉伸（拉伸会把 35mm 质感拉变形）。


def crop_to_aspect(
    src_w: int,
    src_h: int,
    aspect: float | None,
) -> tuple[int, int] | None:
    """算出裁到目标画幅后的大小（居中裁剪，只减不增）。

    返回 ``None`` 表示不用裁。宽高都取偶数，x264 的 yuv420p 要求。

    1216x512 -> 2.35:1 会得到 1204x512（2.3516），误差 0.0016，
    这是 2.35:1 下能取到的最接近的偶数组合。
    """
    if not aspect or aspect <= 0 or src_w <= 0 or src_h <= 0:
        return None
    current = src_w / src_h
    if abs(current - aspect) < 1e-6:
        return None
    if current > aspect:
        # 画面太宽，裁宽度
        new_w = 2 * round(src_h * aspect / 2)
        new_h = src_h
    else:
        # 画面太高，裁高度
        new_w = src_w
        new_h = 2 * round(src_w / aspect / 2)
    # 宽高都必须是偶数（yuv420p 的硬要求）。
    # 只裁一边时另一边是原尺寸，可能本来就是奇数，所以这里统一向下取偶。
    new_w -= new_w % 2
    new_h -= new_h % 2
    if new_w < 2 or new_h < 2 or (new_w, new_h) == (src_w, src_h):
        return None
    return new_w, new_h


def build_crop_filter(
    src_w: int,
    src_h: int,
    aspect: float | None,
) -> str | None:
    """生成 ffmpeg 的 ``crop=`` 滤镜字符串。不用裁时返回 ``None``。"""
    size = crop_to_aspect(src_w, src_h, aspect)
    if size is None:
        return None
    new_w, new_h = size
    x = (src_w - new_w) // 2
    y = (src_h - new_h) // 2
    return f"crop={new_w}:{new_h}:{x}:{y}"


# --------------------------------------------------------------------------
# 命令构建（拆成纯函数，方便单测）
# --------------------------------------------------------------------------


def _escape_filter_text(text: str) -> str:
    """转义 ffmpeg 滤镜参数里的特殊字符。

    ``drawtext`` 的 ``text=`` 是一个滤镜选项，里面的 ``'`` 会提前结束引号、
    ``:`` 会被当成分隔符、``%`` 在默认 expansion 下会被当成变量前缀。
    片名是用户输入的（``--title "空山:剑影"`` 这种很自然），不转义就会
    让整条滤镜串解析失败。
    """
    return (
        text.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace(":", "\\:")
        .replace("%", "\\%")
    )


def _escape_fontfile(path: str) -> str:
    """字体路径转义。

    统一成正斜杠（Windows 反斜杠在滤镜串里还有转义含义），
    再把盘符里的 ``:`` 转义掉。
    """
    return Path(path).as_posix().replace("'", "\\'").replace(":", "\\:")


def build_trim_cmd(
    *,
    ffmpeg: str,
    src: Path,
    dest: Path,
    duration: float,
    has_audio_stream: bool,
    crop: str | None = None,
    audio_gain_db: float = 0.0,
    head_freeze: float = 0.0,
) -> list[str]:
    """构建「裁剪并统一编码」的命令。

    :param crop: 可选的 ffmpeg 滤镜串（例如 ``crop=1204:512:6:0``）。
        非空时会插一个 ``-vf``。
    :param audio_gain_db: 音频增益（dB）。非 0 时插一个 ``-af volume=``。
    :param head_freeze: 开头定格秒数。非 0 时用 ``tpad`` 把**第一帧**克隆一段，
        同时给音频加等长的 ``adelay``——不然冻结的只是画面，声音会提前跑，
        形成 A/V 偏移。
    """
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
    filters = []
    if crop:
        filters.append(crop)
    if head_freeze > 0:
        # tpad 克隆的是第一帧，而第 0 帧本来就是它——
        # 所以定格结束、镜头起动的那一刻画面**毫无跳变**。
        filters.append(f"tpad=start_mode=clone:start_duration={head_freeze:.3f}")
    if filters:
        cmd += ["-vf", ",".join(filters)]
    audio_filters: list[str] = []
    if head_freeze > 0:
        # 和 tpad 对齐：画面推迟多久，声音就补多久静音。
        delay_ms = int(round(head_freeze * 1000))
        audio_filters.append(f"adelay=delays={delay_ms}:all=1")
    if abs(audio_gain_db) > 1e-6:
        audio_filters.append(f"volume={audio_gain_db:.2f}dB")
    if audio_filters:
        cmd += ["-af", ",".join(audio_filters)]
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
    limiter: str = DEFAULT_LIMITER,
) -> list[str]:
    """构建「黑场淡入淡出 + 可选片名字幕 + 限幅」的命令。"""
    fade_out_start = max(0.0, total_duration - fade_out)

    video_filters = []
    if title and title_font:
        # 片名竖排在左上角留白处。片名和字体路径都要转义：
        # `--title "空山:剑影"` 里的冒号不转义会把滤镜串截断。
        #
        # ``expansion=none`` 必须排在 ``text=`` **前面**：滤镜选项按顺序生效，
        # 排在后面时文本里的 ``%`` 会先被当成展开变量，报 "Stray %"。
        video_filters.append(
            f"drawtext=fontfile='{_escape_fontfile(title_font)}':"
            f"expansion=none:text='{_escape_filter_text(title)}':"
            f"x=w*0.06:y=h*0.10:fontsize=h*0.085:fontcolor=black@0.82:"
            f"line_spacing=h*0.12"
        )
    video_filters.append(f"fade=t=in:st=0:d={fade_in:.3f}")
    video_filters.append(f"fade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}")

    audio_filters = [
        f"afade=t=in:st=0:d={fade_in:.3f}",
        f"afade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}",
    ]
    # 限幅放在最后：抬过增益的段落不能削顶
    if limiter:
        audio_filters.append(limiter)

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
    aspect: float | None = DEFAULT_ASPECT,
    audio_target_lufs: float | None = DEFAULT_AUDIO_TARGET_LUFS,
    audio_max_gain: float = DEFAULT_AUDIO_MAX_GAIN,
    audio_min_gain: float = DEFAULT_AUDIO_MIN_GAIN,
    keep_temp: bool = False,
    log=lambda _s: None,
) -> AssembleResult:
    """把 10 段视频合成为成片。

    :param videos_dir: 存放 ``S01.mp4`` … ``S09.mp4`` 的目录。
    :param out_path: 成片输出路径。
    :param fade_in: 开头黑场淡入秒数。
    :param fade_out: 结尾黑场淡出秒数。
    :param title: 可选片名，用 ffmpeg drawtext 叠在画面上（需要 ``title_font``）。
    :param aspect: 目标画幅比（如 2.35）。``None`` 或 0 表示不裁。
        裁剪量按素材的**实际分辨率**算，中心裁切，只减不增。
    :param audio_target_lufs: 音频响度目标。``None`` 或 0 = 不做归一化。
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
        # 先探一次第一段素材的分辨率，用来算画幅裁切参数。
        # 各段分辨率一致（同一个模型、同一套常量），探一次就够。
        first_src = videos_dir / f"{plan.SHOTS[0].id}.mp4"
        if not first_src.exists():
            raise FfmpegError(f"缺少视频素材: {first_src}")
        src_w, src_h = probe_dimensions(first_src, ffprobe_bin, ffmpeg_bin)
        crop = build_crop_filter(src_w, src_h, aspect)
        if crop:
            # "crop=1204:512:6:0" -> "1204x512"
            size = crop.split("=", 1)[1].rsplit(":", 2)[0]
            log(f"  画幅裁切 {src_w}x{src_h} -> {size.replace(':', 'x')} "
                f"(目标 {aspect}:1)")
        elif aspect and src_w and src_h:
            log(f"  画幅 {src_w}x{src_h} 已是 {src_w / src_h:.4f}:1，无需裁切")

        trimmed: list[Path] = []
        for shot in plan.SHOTS:
            src = videos_dir / f"{shot.id}.mp4"
            if not src.exists():
                raise FfmpegError(f"缺少视频素材: {src}")
            dest = temp_dir / f"trim_{shot.id}.mp4"

            # 逐段测响度，只往上抬、抬有限，保留剧本刻意安排的动态反差
            gain = 0.0
            if audio_target_lufs:
                measured = measure_loudness(src, ffmpeg_bin)
                gain = plan_audio_gain(
                    measured,
                    target_lufs=audio_target_lufs,
                    max_gain=audio_max_gain,
                    min_gain=audio_min_gain,
                )
                if measured is not None:
                    log(f"  {shot.id} 响度 {measured:.1f} LUFS -> 增益 {gain:+.1f} dB")

            log(f"  裁剪 {shot.id}: {shot.frames} 帧 -> {shot.duration}s")
            run(build_trim_cmd(
                ffmpeg=ffmpeg_bin,
                src=src,
                dest=dest,
                duration=shot.duration,
                has_audio_stream=has_audio(src, ffprobe_bin, ffmpeg_bin),
                crop=crop,
                audio_gain_db=gain,
                head_freeze=shot.head_freeze,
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
