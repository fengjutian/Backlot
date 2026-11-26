"""把 work/film 里的成片海报帧压成 README「案例」区用的缩略图。

README 要能被 GitHub 直接渲染，图必须**在仓库里**；而 `work/` 整个目录都是
运行时产物、在 `.gitignore` 里，所以海报帧得先拷一份进 `docs/cases/`。
原图是 1920–2560 宽的 PNG（单张 2–4 MB），压到 1200 px 宽的 JPEG 后每张
不到 350 KB（kongshan 是十镜拼图，稍大一点）。

用法（需要 Pillow，和 `h3 qa` 同一个可选依赖）::

    python scripts/make_case_thumbnails.py
    python scripts/make_case_thumbnails.py --width 1600   # 想更清晰

图片不存在时只跳过并提示，不报错——在没跑过片子的机器上 checkout 也不会挂。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "work" / "film"
DST_DIR = ROOT / "docs" / "cases"

#: (源文件, 目标文件, 说明)。源文件都在 work/film/ 下，目标都在 docs/cases/ 下。
CASES = (
    ("成片10镜缩略图.png", "kongshan.jpg", "《空山剑影》十镜缩略图"),
    ("大明宫词_海报帧.png", "tang-palace.jpg", "《大明宫词》新婚夜海报帧"),
    ("雨夜东京_海报帧.png", "tokyo-rain.jpg", "《雨夜东京》飙车海报帧"),
    ("ONE_HIT_海报帧.png", "one-hit.jpg", "《ONE HIT》SS26 海报帧"),
)


def build(width: int, quality: int) -> int:
    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - 取决于本机有没有装可选依赖
        print("需要 Pillow：pip install -e \".[qa]\"", file=sys.stderr)
        return 1

    DST_DIR.mkdir(parents=True, exist_ok=True)
    missing: list[str] = []
    for src_name, dst_name, note in CASES:
        src = SRC_DIR / src_name
        if not src.is_file():
            missing.append(src_name)
            print(f"跳过 {note}：找不到 {src.relative_to(ROOT)}", file=sys.stderr)
            continue
        dst = DST_DIR / dst_name
        with Image.open(src) as im:
            im = im.convert("RGB")
            ow, oh = im.size
            height = round(oh * width / ow)
            im = im.resize((width, height), Image.LANCZOS)
            im.save(dst, "JPEG", quality=quality, optimize=True, progressive=True)
        size_kb = dst.stat().st_size / 1024
        print(f"{dst.relative_to(ROOT)}  {ow}x{oh} -> {width}x{height}  {size_kb:.0f} KB")

    if missing:
        print(f"共 {len(missing)} 张没生成：先跑 `python -m h3 project run` 再回来。")
        return 0  # 缺图不算失败，本机没跑过这批片子是正常的
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 README 案例区的海报帧缩略图")
    parser.add_argument("--width", type=int, default=1200, help="输出宽度（默认 1200）")
    parser.add_argument("--quality", type=int, default=88, help="JPEG 质量（默认 88）")
    args = parser.parse_args(argv)
    if args.width < 200:
        parser.error("--width 至少 200")
    return build(args.width, args.quality)


if __name__ == "__main__":
    raise SystemExit(main())
