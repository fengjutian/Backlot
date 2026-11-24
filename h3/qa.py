"""项目的量化验收：运动幅度、色调漂移、人物一致性对照图。

为什么要有它
------------
验收靠肉眼会骗人：

* **缩略图会吃掉俯仰角和材质** —— 曾从缩略图误判「镜 7 画成了男的」，
  打开原图才发现是合格的女侠仰角。
* **静帧和「有动作」肉眼很难区分** —— 必须算。

三个可量化指标：

1. **帧间差异** —— 相邻两帧灰度图的平均绝对差。``< 2.0`` = 静帧级，
   拼出来就是幻灯片。
2. **主体色调** —— 每镜中间帧主体区（画面中间竖条）的 RGB 均值。
   跨镜极差 ``> 30`` 观众能看出调子跳。
3. **人物一致性** —— 每镜中间帧按人物位置裁成竖条并排贴成一张图。

依赖
----
只这个模块要 ``numpy`` + ``Pillow``；主流水线仍是零第三方依赖。
缺了会明确告诉用户装什么（:class:`QaDependencyError`），不静默跳过。

``scripts/qa_project.py`` 是这个模块的薄命令行包装；
``h3 project run --qa`` 把它当质量门禁用。
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from . import assemble

#: 帧间差异低于这个值就算「静帧级」。
STILL_THRESHOLD = 2.0

#: 跨镜主体亮度极差超过这个值观众就能看出来。
TONE_SPREAD_WARN = 30.0

#: 主体区（画面中间竖条）左右边界比例。
STRIP_LEFT = 0.38
STRIP_RIGHT = 0.62

#: 分析用的缩略分辨率。帧间差异/主体色调在 160×90 上已经足够稳定，
#: 却比逐帧解 PNG 快一个量级、内存只占一帧。
ANALYSIS_W = 160
ANALYSIS_H = 90

#: 一帧 rgb24 的字节数。
_FRAME_BYTES = ANALYSIS_W * ANALYSIS_H * 3


class QaDependencyError(RuntimeError):
    """缺少 numpy / Pillow。"""


@dataclass(frozen=True)
class ShotMetrics:
    """一镜的量化指标。"""

    id: str
    frames: int
    motion: float
    max_jump: float
    bright: float
    rgb: tuple[float, float, float]

    @property
    def still(self) -> bool:
        return self.motion < STILL_THRESHOLD


@dataclass
class QaReport:
    """一组镜头的验收结果。"""

    rows: list[ShotMetrics]
    sheet: Path | None = None
    #: 明确标记为「本来就应该静」的镜头 id（ProjectShot.expected_motion）。
    expected_still: frozenset[str] = frozenset()

    @property
    def average_motion(self) -> float:
        return sum(r.motion for r in self.rows) / len(self.rows) if self.rows else 0.0

    @property
    def stills(self) -> list[ShotMetrics]:
        return [r for r in self.rows if r.still]

    @property
    def unexpected_stills(self) -> list[ShotMetrics]:
        """静帧级里**没有**标记 expected_motion="still" 的镜头。"""
        return [r for r in self.stills if r.id not in self.expected_still]

    @property
    def tone_spread(self) -> float:
        if not self.rows:
            return 0.0
        means = [sum(r.rgb) / 3 for r in self.rows]
        return max(means) - min(means)

    @property
    def problems(self) -> list[str]:
        out = [
            f"{r.id} 是静帧级（帧间差异 {r.motion:.2f} < {STILL_THRESHOLD:.1f}）"
            for r in self.unexpected_stills
        ]
        if self.tone_spread > TONE_SPREAD_WARN:
            out.append(
                f"主体亮度极差 {self.tone_spread:.1f} > {TONE_SPREAD_WARN:.0f}"
                "（跨镜色调漂移明显）"
            )
        return out

    @property
    def ok(self) -> bool:
        return bool(self.rows) and not self.problems

    def summary(self) -> str:
        if not self.rows:
            return "没有量到任何镜头"
        intentional = len(self.stills) - len(self.unexpected_stills)
        still_note = ""
        if intentional:
            still_note = f"（其中有意静止 {intentional}）"
        return (
            f"平均帧间差异 {self.average_motion:.2f}"
            f" | 静帧级镜数(<{STILL_THRESHOLD:.1f}) {len(self.stills)}/{len(self.rows)}"
            f"{still_note}"
            f" | 主体亮度极差 {self.tone_spread:.1f}"
            + ("  <- 漂移过大" if self.tone_spread > TONE_SPREAD_WARN else "")
        )

    def render(self, *, title: str = "") -> str:
        lines = [title] if title else []
        lines.append(
            f"{'镜头':<8}{'帧数':>5}{'帧间差异':>10}{'最大跳变':>10}"
            f"{'首帧亮度':>10}   主体 RGB"
        )
        lines.append("-" * 78)
        for r in self.rows:
            if r.still and r.id in self.expected_still:
                flag = "  <- 静帧级（有意）"
            elif r.still:
                flag = "  <- 静帧级"
            else:
                flag = ""
            lines.append(
                f"{r.id:<8}{r.frames:>5}{r.motion:>10.2f}{r.max_jump:>10.2f}"
                f"{r.bright:>10.1f}   "
                f"{r.rgb[0]:5.1f}/{r.rgb[1]:5.1f}/{r.rgb[2]:5.1f}{flag}"
            )
        lines.append("-" * 78)
        lines.append(self.summary())
        if self.sheet:
            lines.append(f"对照图 {self.sheet}")
        return "\n".join(lines)


def _need_deps():
    """按需导入 numpy / Pillow，缺了给出可执行的安装命令。"""
    missing = []
    numpy = None
    image = None
    try:
        import numpy as np

        numpy = np
    except ImportError:
        missing.append("numpy")
    try:
        from PIL import Image

        image = Image
    except ImportError:
        missing.append("Pillow")
    if missing or numpy is None or image is None:
        raise QaDependencyError(
            "量化验收需要 " + "、".join(missing or ["numpy", "Pillow"])
            + "；安装：pip install " + " ".join(missing or ["numpy", "Pillow"])
        )
    return numpy, image


def extract_frames(ffmpeg: str, video: Path, dest: Path) -> list[Path]:
    """把视频逐帧抽成 PNG。

    用 ``-fps_mode passthrough``（不要用已废弃的 ``-vsync``——ffmpeg 9 直接
    报 ``Unrecognized option 'vsync'``）。
    """
    dest.mkdir(parents=True, exist_ok=True)
    pattern = str(dest / "f%04d.png")
    subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
         "-i", str(video), "-fps_mode", "passthrough", pattern],
        check=True,
        capture_output=True,
    )
    return sorted(dest.glob("f*.png"))


def _read_exact(stream, size: int) -> bytes:
    """从管道里读满 ``size`` 字节；EOF 时返回已经读到的部分。"""
    chunks = bytearray()
    while len(chunks) < size:
        block = stream.read(size - len(chunks))
        if not block:
            break
        chunks.extend(block)
    return bytes(chunks)


def _iter_analysis_frames(ffmpeg: str, video: Path):
    """把视频解码成 **160×90 rgb24** 原始帧，逐帧 yield。

    这样不需要把每帧落成 PNG，也不保存整幅全分辨率帧：
    峰值只有一帧（160×90×3 ≈ 43 KB）+ 上一帧灰度（≈ 57 KB），
    另外每帧只留 3 个浮点的主体均值（用来取中间帧的色调）。
    """
    proc = subprocess.Popen(
        [
            ffmpeg, "-v", "error", "-i", str(video),
            "-vf", f"scale={ANALYSIS_W}:{ANALYSIS_H}:flags=area",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    try:
        while True:
            raw = _read_exact(proc.stdout, _FRAME_BYTES)
            if len(raw) < _FRAME_BYTES:
                break
            yield raw
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        proc.wait()


def _extract_frame(ffmpeg: str, video: Path, index: int, dest: Path) -> Path:
    """把第 ``index`` 帧（0 起）原分辨率抽成 PNG，给对照图用。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    assemble.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video),
        "-vf", f"select=eq(n\\,{index})",
        "-frames:v", "1", "-fps_mode", "passthrough", str(dest),
    ])
    return dest


def measure_video(
    ffmpeg: str,
    video: Path,
    work: Path,
    keep: Path | None = None,
    *,
    label: str | None = None,
) -> ShotMetrics | None:
    """量一镜；文件缺失/太小时返回 ``None``。

    解码走 rawvideo 管道（160×90），不落 PNG、不把整段帧读进内存；
    只有对照图需要的那张中间帧才按原分辨率单独抽一次。

    :param work: 保留参数（旧实现用它解 PNG）；现在不再需要临时目录。
    :param label: 中间帧落盘用的名字（默认取文件名）。项目片名是
        ``dragon-inn-S01``，而镜头 id 是 ``S01``，对照图要按后者找。
    """
    np, _Image = _need_deps()
    if not video.is_file() or video.stat().st_size < 1000:
        return None
    stem = label or video.stem

    diffs: list[float] = []
    rgb_means: list[tuple[float, float, float]] = []
    previous = None
    first_bright = 0.0
    strip_left = int(ANALYSIS_W * STRIP_LEFT)
    strip_right = int(ANALYSIS_W * STRIP_RIGHT)

    for raw in _iter_analysis_frames(ffmpeg, video):
        frame = np.frombuffer(raw, dtype=np.uint8).reshape(
            ANALYSIS_H, ANALYSIS_W, 3,
        )
        gray = frame.astype(np.float32).mean(axis=2)
        if previous is None:
            first_bright = float(gray.mean())
        else:
            diffs.append(float(np.abs(gray - previous).mean()))
        previous = gray

        strip = frame[:, strip_left:strip_right, :].reshape(-1, 3)
        mean = strip.mean(axis=0)
        rgb_means.append((float(mean[0]), float(mean[1]), float(mean[2])))

    frames = len(rgb_means)
    if not frames:
        return None

    middle = frames // 2
    if keep is not None:
        keep.mkdir(parents=True, exist_ok=True)
        _extract_frame(ffmpeg, video, middle, keep / f"{stem}-mid.png")

    return ShotMetrics(
        id=stem,
        frames=frames,
        motion=float(np.mean(diffs)) if diffs else 0.0,
        max_jump=float(max(diffs)) if diffs else 0.0,
        bright=first_bright,
        rgb=rgb_means[middle],
    )


def contact_sheet(rows: Sequence[ShotMetrics], out: Path, keep: Path) -> Path:
    """人物对照图：每镜的中间帧裁成竖条并排，下面再拼一行整帧。"""
    _np, Image = _need_deps()
    if not rows:
        raise ValueError("没有可用的镜头")
    cols = min(6, len(rows))
    gap = 6

    strips = []
    for row in rows:
        img = Image.open(keep / f"{row.id}-mid.png").convert("RGB")
        w, h = img.size
        strips.append(img.crop((int(w * STRIP_LEFT), 0, int(w * STRIP_RIGHT), h)))
    sw, sh = strips[0].size
    grid = Image.new(
        "RGB",
        (cols * sw + gap * (cols - 1), len(strips) * sh + gap * (len(strips) - 1)),
        (16, 16, 18),
    )
    for i, s in enumerate(strips):
        r, c = divmod(i, cols)
        grid.paste(s, (c * (sw + gap), r * (sh + gap)))

    fulls = [Image.open(keep / f"{row.id}-mid.png").convert("RGB") for row in rows]
    fw, fh = fulls[0].size
    scale = fh / 300
    small = [f.resize((int(fw * scale), int(fh * scale))) for f in fulls]
    sw2, sh2 = small[0].size
    grid2 = Image.new(
        "RGB",
        (cols * sw2 + gap * (cols - 1), len(small) * sh2 + gap * (len(small) - 1)),
        (16, 16, 18),
    )
    for i, s in enumerate(small):
        r, c = divmod(i, cols)
        grid2.paste(s, (c * (sw2 + gap), r * (sh2 + gap)))

    sheet = Image.new(
        "RGB",
        (max(grid.width, grid2.width), grid.height + gap + grid2.height),
        (16, 16, 18),
    )
    sheet.paste(grid, (0, 0))
    sheet.paste(grid2, (0, grid.height + gap))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return out


def evaluate(
    videos: Sequence[Path],
    *,
    labels: Sequence[str] | None = None,
    ffmpeg: str | None = None,
    out_dir: Path | None = None,
    sheet_name: str = "qa-contact.png",
    still_ids: Sequence[str] = (),
) -> QaReport:
    """量一批镜头，可选输出人物对照图。

    :param labels: 每段视频对应的镜 id（默认用文件名）。
    :param out_dir: 给了就写对照图，中间帧落在 ``_frames/``。
    :param still_ids: 明确标记为「本来就应该静」的镜 id；不算问题。
    """
    _need_deps()
    exe = assemble.find_ffmpeg(ffmpeg)
    names = list(labels) if labels is not None else [v.stem for v in videos]
    if len(names) != len(videos):
        raise ValueError("labels 与 videos 数量不一致")

    keep = (out_dir / "_frames") if out_dir is not None else None
    rows: list[ShotMetrics] = []
    for name, video in zip(names, videos, strict=True):
        metrics = measure_video(exe, Path(video), out_dir or Path("."), keep,
                                label=name)
        if metrics is None:
            continue
        rows.append(metrics)

    sheet: Path | None = None
    if out_dir is not None and rows:
        sheet = contact_sheet(rows, out_dir / sheet_name, keep or out_dir)
    return QaReport(rows=rows, sheet=sheet, expected_still=frozenset(still_ids))


def evaluate_project(project, clips_dir: Path, *, ffmpeg: str | None = None,
                     out_dir: Path | None = None, prefix: str | None = None) -> QaReport:
    """按项目声明的镜头顺序量 ``<prefix>-<shot.id>.mp4``。"""
    prefix = prefix or project.name
    videos = [Path(clips_dir) / f"{prefix}-{shot.id}.mp4" for shot in project.shots]
    labels = [shot.id for shot in project.shots]
    return evaluate(
        videos, labels=labels, ffmpeg=ffmpeg, out_dir=out_dir,
        sheet_name=f"{prefix}-qa.png",
        still_ids=[
            shot.id for shot in project.shots
            if getattr(shot, "expected_motion", "action") == "still"
        ],
    )
