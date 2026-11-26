"""身份复核图：定妆照 + 每镜首帧并排，供人工快速检查换人/换装。

为什么不做自动分
----------------
自动人脸身份需要 ArcFace/InsightFace 一类 embedding 模型。本机没有缓存，
硬用颜色直方图打「身份分」会误报——它会把火光、服装颜色当成身份。
所以这里只做**可信的复核图**：不自动判定，但把「该像谁」和「实际长什么样」
放在同一张图上，十秒能看出 S03 那种换人。

以后装了人脸模型，可以在 :func:`build_review_sheet` 旁边加 score，
不需要改调用方。
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from . import project as project_mod
from .config import Settings

THUMB_W = 360
THUMB_H = 152
LABEL_H = 22
GAP = 8
COLS = 4


def _label(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str) -> None:
    draw.text((xy[0] + 3, xy[1] + 4), text, fill=(235, 235, 235))


def build_review_sheet(
    project: project_mod.Project,
    settings: Settings,
    dest: Path,
    *,
    cols: int = COLS,
) -> Path:
    """生成 ``定妆照 + 每镜首帧`` 的对照图。"""
    entries: list[tuple[str, Path]] = []
    for character in project.characters:
        if character.anchor:
            anchor = settings.assets_dir / f"{character.anchor}.png"
            if anchor.is_file():
                entries.append((f"ANCHOR {character.id}", anchor))
                break
    for shot in project.shots:
        frame = settings.clips_dir / f"{project.name}-{shot.id}.png"
        if frame.is_file():
            entries.append((shot.id, frame))
    if not entries:
        raise FileNotFoundError("没有可复核的定妆照/首帧")

    cols = max(1, int(cols))
    rows = (len(entries) + cols - 1) // cols
    cell_h = THUMB_H + LABEL_H
    sheet = Image.new(
        "RGB",
        (cols * THUMB_W + (cols - 1) * GAP, rows * cell_h + (rows - 1) * GAP),
        (16, 16, 18),
    )
    draw = ImageDraw.Draw(sheet)
    for index, (label, path) in enumerate(entries):
        row, col = divmod(index, cols)
        x = col * (THUMB_W + GAP)
        y = row * (cell_h + GAP)
        try:
            with Image.open(path) as image:
                thumb = image.convert("RGB").resize((THUMB_W, THUMB_H))
        except OSError:
            continue
        sheet.paste(thumb, (x, y + LABEL_H))
        _label(draw, (x, y), label[:40])
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest)
    return dest
