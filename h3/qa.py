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

import shutil
import subprocess
import tempfile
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

    @property
    def average_motion(self) -> float:
        return sum(r.motion for r in self.rows) / len(self.rows) if self.rows else 0.0

    @property
    def stills(self) -> list[ShotMetrics]:
        return [r for r in self.rows if r.still]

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
            for r in self.stills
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
        return (
            f"平均帧间差异 {self.average_motion:.2f}"
            f" | 静帧级镜数(<{STILL_THRESHOLD:.1f}) {len(self.stills)}/{len(self.rows)}"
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
            flag = "  <- 静帧级" if r.still else ""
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


def measure_video(
    ffmpeg: str,
    video: Path,
    work: Path,
    keep: Path | None = None,
    *,
    label: str | None = None,
) -> ShotMetrics | None:
    """量一镜；文件缺失/太小时返回 ``None``。

    :param label: 中间帧落盘用的名字（默认取文件名）。项目片名是
        ``dragon-inn-S01``，而镜头 id 是 ``S01``，对照图要按后者找。
    """
    np, Image = _need_deps()
    if not video.is_file() or video.stat().st_size < 1000:
        return None
    stem = label or video.stem
    tmp = work / stem
    try:
        frames = extract_frames(ffmpeg, video, tmp)
        if not frames:
            return None
        grays = [
            np.asarray(Image.open(f).convert("L"), dtype=np.float32) for f in frames
        ]
        diffs = [
            float(np.abs(grays[i + 1] - grays[i]).mean()) for i in range(len(grays) - 1)
        ]
        mid = frames[len(frames) // 2]
        rgb = np.asarray(Image.open(mid).convert("RGB"), dtype=np.float32)
        _h, w, _ = rgb.shape
        strip = rgb[:, int(w * STRIP_LEFT):int(w * STRIP_RIGHT)]
        r, g, b = (float(strip[:, :, i].mean()) for i in range(3))
        if keep is not None:
            keep.mkdir(parents=True, exist_ok=True)
            shutil.copy2(mid, keep / f"{stem}-mid.png")
        return ShotMetrics(
            id=stem,
            frames=len(frames),
            motion=float(np.mean(diffs)) if diffs else 0.0,
            max_jump=float(max(diffs)) if diffs else 0.0,
            bright=float(grays[0].mean()),
            rgb=(r, g, b),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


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
) -> QaReport:
    """量一批镜头，可选输出人物对照图。

    :param labels: 每段视频对应的镜 id（默认用文件名）。
    :param out_dir: 给了就写对照图，中间帧落在 ``_frames/``。
    """
    _need_deps()
    exe = assemble.find_ffmpeg(ffmpeg)
    names = list(labels) if labels is not None else [v.stem for v in videos]
    if len(names) != len(videos):
        raise ValueError("labels 与 videos 数量不一致")

    keep = (out_dir / "_frames") if out_dir is not None else None
    rows: list[ShotMetrics] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        for name, video in zip(names, videos, strict=True):
            metrics = measure_video(exe, Path(video), work, keep, label=name)
            if metrics is None:
                continue
            rows.append(metrics)

    sheet: Path | None = None
    if out_dir is not None and rows:
        sheet = contact_sheet(rows, out_dir / sheet_name, keep or out_dir)
    return QaReport(rows=rows, sheet=sheet)


def evaluate_project(project, clips_dir: Path, *, ffmpeg: str | None = None,
                     out_dir: Path | None = None, prefix: str | None = None) -> QaReport:
    """按项目声明的镜头顺序量 ``<prefix>-<shot.id>.mp4``。"""
    prefix = prefix or project.name
    videos = [Path(clips_dir) / f"{prefix}-{shot.id}.mp4" for shot in project.shots]
    labels = [shot.id for shot in project.shots]
    return evaluate(
        videos, labels=labels, ffmpeg=ffmpeg, out_dir=out_dir,
        sheet_name=f"{prefix}-qa.png",
    )
