r"""项目的量化验收：运动幅度、色调漂移、人物一致性对照图。

**为什么要有这个**
--------------
验收靠肉眼是会骗人的：

* **缩略图会吃掉俯仰角和材质** —— 我曾从缩略图误判「镜 7 画成了男的」，
  打开原图才发现是合格的女侠仰角。
* **静帧和「有动作」肉眼很难区分** —— 必须算。

所以这里用三个**能量化**的指标：

1. **帧间差异** —— 相邻两帧灰度图的平均绝对差。**< 2.0 = 静帧级**，
   拼出来就是幻灯片。
2. **主体色调** —— 每镜主体区（画面中间竖条）的 RGB 均值。跨镜漂移 > 30
   观众能看出来。
3. **人物一致性** —— 把每镜的中间帧按人物位置裁成竖条并排贴成一张图，
   看脸、看衣服、看发髻是不是同一个人。

**用法**
-----
```powershell
# 验收整个项目
python scripts\qa_project.py dragon-inn

# 指定前缀（默认用项目名）和产物目录
python scripts\qa_project.py dragon-inn --prefix dragon-inn
python scripts\qa_project.py dragon-inn --clips-dir work\clip --out work\_qa
```

依赖 `numpy` + `Pillow`（只这个脚本要；流水线本身仍是零第三方依赖）。
缺了就直接告诉用户装什么，不静默跳过。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h3 import assemble as assemble_mod  # noqa: E402
from h3 import project as project_mod  # noqa: E402

#: 帧间差异低于这个值就算「静帧级」。
STILL_THRESHOLD = 2.0

#: 跨镜主体亮度极差超过这个值观众就能看出来。
TONE_SPREAD_WARN = 30.0


def _need_deps() -> None:
    missing = []
    try:
        import numpy  # noqa: F401
    except ImportError:
        missing.append("numpy")
    try:
        import PIL  # noqa: F401
    except ImportError:
        missing.append("pillow")
    if missing:
        raise SystemExit(
            "这个脚本需要 " + " ".join(missing) + "：\n"
            f"    pip install {' '.join(missing)}"
        )


def extract_frames(ffmpeg: str, video: Path, dest: Path) -> list[Path]:
    """把一段视频拆成逐帧 PNG。"""
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [ffmpeg, "-y", "-i", str(video), "-fps_mode", "passthrough",
         str(dest / "%03d.png")],
        capture_output=True,
    )
    return sorted(dest.glob("*.png"))


def measure(ffmpeg: str, video: Path, work: Path,
            keep: Path | None = None) -> dict | None:
    """量一段视频。取不到就返回 ``None``。

    :param keep: 中间帧的**留档目录**。给了就把中间帧复制一份出去——
        临时抽帧目录在 ``finally`` 里会被删掉，而 ``mid_frame`` 字段
        要给 ``contact_sheet`` 用，指着一个不存在的路径会直接崩。
    """
    import numpy as np
    from PIL import Image

    if not video.is_file() or video.stat().st_size < 1000:
        return None
    tmp = work / video.stem
    try:
        frames = extract_frames(ffmpeg, video, tmp)
        if not frames:
            return None
        grays = [
            np.asarray(Image.open(f).convert("L"), dtype=np.float32)
            for f in frames
        ]
        diffs = [
            float(np.abs(grays[i + 1] - grays[i]).mean())
            for i in range(len(grays) - 1)
        ]
        mid = frames[len(frames) // 2]
        rgb = np.asarray(Image.open(mid).convert("RGB"), dtype=np.float32)
        h, w, _ = rgb.shape
        strip = rgb[:, int(w * 0.38):int(w * 0.62)]
        r, g, b = (float(strip[:, :, i].mean()) for i in range(3))
        mid_ref = mid
        if keep is not None:
            keep.mkdir(parents=True, exist_ok=True)
            mid_ref = keep / f"{video.stem}-mid.png"
            shutil.copy2(mid, mid_ref)
        return {
            "frames": len(frames),
            "motion": float(np.mean(diffs)) if diffs else 0.0,
            "max_jump": float(max(diffs)) if diffs else 0.0,
            "bright": float(grays[0].mean()),
            "rgb": (r, g, b),
            "mid_frame": mid_ref,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def contact_sheet(rows: list[tuple[str, dict]], out: Path) -> Path:
    """人物对照图：每镜的中间帧裁成竖条并排。

    同时拼一行整帧（看构图和场景）。

    12 镜排成一行会有两万多像素宽，肉眼根本看不过来，
    所以按 **6 列** 折成网格。
    """
    from PIL import Image

    if not rows:
        raise SystemExit("没有可用的镜头")

    cols = min(6, len(rows))
    gap = 6

    strips = []
    for _name, m in rows:
        img = Image.open(m["mid_frame"]).convert("RGB")
        w, h = img.size
        strips.append(img.crop((int(w * 0.38), 0, int(w * 0.62), h)))
    sw, sh = strips[0].size
    grid = Image.new("RGB", (cols * sw + gap * (cols - 1),
                             len(strips) * sh + gap * (len(strips) - 1)),
                     (16, 16, 18))
    for i, s in enumerate(strips):
        r, c = divmod(i, cols)
        grid.paste(s, (c * (sw + gap), r * (sh + gap)))

    fulls = [Image.open(m["mid_frame"]).convert("RGB") for _n, m in rows]
    fw, fh = fulls[0].size
    scale = fh / 300
    small = [f.resize((int(fw * scale), int(fh * scale))) for f in fulls]
    sw2, sh2 = small[0].size
    grid2 = Image.new("RGB", (cols * sw2 + gap * (cols - 1),
                              len(small) * sh2 + gap * (len(small) - 1)),
                      (16, 16, 18))
    for i, s in enumerate(small):
        r, c = divmod(i, cols)
        grid2.paste(s, (c * (sw2 + gap), r * (sh2 + gap)))

    sheet = Image.new("RGB",
                      (max(grid.width, grid2.width),
                       grid.height + gap + grid2.height),
                      (16, 16, 18))
    sheet.paste(grid, (0, 0))
    sheet.paste(grid2, (0, grid.height + gap))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="项目的量化验收（运动幅度 / 色调漂移 / 人物一致性）")
    parser.add_argument("project", help="项目名（如 dragon-inn）")
    parser.add_argument("--prefix", help="产物前缀（默认用项目名）")
    parser.add_argument("--clips-dir", default="work/clip", help="片段目录")
    parser.add_argument("--out", default="work/_qa", help="对照图输出目录")
    args = parser.parse_args(argv)

    _need_deps()

    try:
        proj = project_mod.load_project(args.project)
    except (FileNotFoundError, ValueError) as exc:
        print(f"失败: {exc}")
        return 1

    prefix = args.prefix or proj.name
    clips = ROOT / args.clips_dir
    ffmpeg = assemble_mod.find_ffmpeg(None)

    print(f"项目《{proj.title}》  {len(proj.shots)} 镜  {proj.duration:.2f}s")
    print(f"{'镜头':<8}{'帧数':>5}{'帧间差异':>10}{'最大跳变':>10}"
          f"{'首帧亮度':>10}   主体 RGB")
    print("-" * 78)

    rows: list[tuple[str, dict]] = []
    keep = ROOT / args.out / "_frames"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for shot in proj.shots:
            video = clips / f"{prefix}-{shot.id}.mp4"
            m = measure(ffmpeg, video, work, keep)
            if m is None:
                print(f"{shot.id:<8}  缺失  {video.name}")
                continue
            rows.append((shot.id, m))
            flag = "  <- 静帧级" if m["motion"] < STILL_THRESHOLD else ""
            print(f"{shot.id:<8}{m['frames']:>5}{m['motion']:>10.2f}"
                  f"{m['max_jump']:>10.2f}{m['bright']:>10.1f}   "
                  f"{m['rgb'][0]:5.1f}/{m['rgb'][1]:5.1f}/{m['rgb'][2]:5.1f}{flag}")

    if not rows:
        print("没有量到任何镜头。")
        return 1

    motions = [m["motion"] for _n, m in rows]
    stills = sum(1 for v in motions if v < STILL_THRESHOLD)
    mags = [sum(m["rgb"]) / 3 for _n, m in rows]
    spread = max(mags) - min(mags)

    print("-" * 78)
    print(f"平均帧间差异 {sum(motions) / len(motions):.2f}"
          f" | 静帧级镜数(<{STILL_THRESHOLD}) {stills}/{len(rows)}"
          f" | 主体亮度极差 {spread:.1f}"
          + ("  <- 漂移过大" if spread > TONE_SPREAD_WARN else ""))

    sheet = contact_sheet(rows, ROOT / args.out / f"{prefix}-qa.png")
    print(f"对照图 {sheet}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
