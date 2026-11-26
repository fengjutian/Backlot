#!/usr/bin/env python3
"""ONE HIT · SS26 造型手册 15s 成片装配：裁帧 → 调色 → 排版 → 抠像合成 → 混音。

这一层在做什么
--------------
生成端只负责「人」：九段 1024×576 的图生视频 + 一张白棚剧照。成片的另外一半
是**版式**：超大英文、条形码、扫描线、十字准星、坐标、编号、网格、细边框，
以及 160 BPM 的卡点。

这些全部在后期算出来（PIL + numpy），原因有两个：

1. 模型画的字不可控。字号、字距、对齐、字符正确率都不稳，而这支片子的
   第一眼就是那行「ONE HIT」；
2. 版式要**逐帧**跟节拍走。字从 0.60 倍弹到 1.0 倍、红条从 0 长到 460px、
   扫描线扫过整幅——这些是时间轴上的事件，不是一张静态图能表达的。

三段式
------
::

    1024×576 素材 ──裁点/推拉──► 1920×1080 ──调色/颗粒/暗角──► 排版层 ──► 编码
        (10 段)                     (相机运动)        (胶片质感)      (PIL)

**版式层不过调色器**：红章、红条、黄字必须保持纯色，不能跟着画面一起被
去色（这一条踩过一次坑：整支片子的红色全被 B&W 曲线吃掉了）。
所以顺序是「先调画面，再压字」。

开场段 S01 是唯一反向合成的一段：白棚剧照扣掉白底 → 压在排版层**上面**，
所以「ONE HIT」是真真正正在她身后的。

用法::

    python scripts/assemble_fashion_lookbook.py                     # 出 1080p 成片
    python scripts/assemble_fashion_lookbook.py --stills 0,40,200   # 只看几帧
    python scripts/assemble_fashion_lookbook.py --crf 16            # 更高质量
"""

from __future__ import annotations

import argparse
import math
import subprocess
import sys
import wave
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h3 import assemble as h3_assemble  # noqa: E402
from h3 import console as h3_console  # noqa: E402

h3_console.configure_stdio()

FPS = 24
TOTAL_FRAMES = 360          # 15.000s
SEG_FRAMES = 36             # 1.5s
#: 素材是 1280×736（H3 在 8GB 卡上能稳定跑的上限档），裁掉上下各 8px 得 16:9 的 1280×720，
#: 再 1.5× 上采样到 1080p。之前用 1024×576 是 1.875×，细节全在放大里糊掉了。
SRC_RAW_W, SRC_RAW_H = 1280, 736
SRC_W, SRC_H = 1280, 720
SRC_CROP_Y = (SRC_RAW_H - SRC_H) // 2
W, H = 1920, 1080

CLIP_DIR = ROOT / "work" / "clip"
ASSET_DIR = ROOT / "work" / "assets"
EDIT_DIR = ROOT / "work" / "edit"
FILM_DIR = ROOT / "work" / "film"
MUSIC_WAV = EDIT_DIR / "oh_music.wav"
DEFAULT_OUT = FILM_DIR / "ONE_HIT_SS26_15s_1080p.mp4"

SR = 48000
MASTER_LUFS = -16.0
TRUE_PEAK = 0.84            # -1.5 dBFS

#: clip → 剧照 id。只给 ``--preview-plates`` 用：视频还没出时，先用剧照
#: 预览版式，免得等 20 分钟出来才发现字号压到脸上。
CLIP_TO_PLATE = {
    "oh-S02": "Y0", "oh-S03": "Y2", "oh-S04": "Y3", "oh-S05": "Y4",
    "oh-S06": "Y5", "oh-S07": "Y6", "oh-S08": "Y7", "oh-S09": "Y8",
    "oh-S10": "Y9",
}

#: 最后一拍定格（14.625s → 第 351 帧）。
FREEZE_FRAME = int(round(14.625 * FPS))

INK = (17, 17, 19, 255)
PAPER = (246, 245, 242, 255)
RED = (222, 16, 32, 255)
BLUE = (18, 44, 196, 255)
YELLOW = (246, 202, 12, 255)

FONTS = Path("C:/Windows/Fonts")
F_BLACK = FONTS / "ariblk.ttf"
F_NARROW = FONTS / "ARIALNB.TTF"
F_MONO = FONTS / "consola.ttf"


# --------------------------------------------------------------------------
# 段落表
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Seg:
    """一段 1.5 秒。``kind`` 决定素材从哪来、怎么合成。"""

    shot: str
    kind: str            # "clip"（图生视频） | "still"（剧照抠像合成）
    source: str          # clip 名 或 资产 id
    big: str             # 主视觉大字
    index: str           # 编号
    kicker: str          # 左上角小标
    theme: str           # paper | ink | red | grey | acid
    grade: str           # 调色预设
    in_frame: int        # 素材入点（帧）
    zoom: tuple[float, float]     # 推拉：起幅/落幅倍率
    anchor: tuple[float, float] = (0.5, 0.5)   # 推拉锚点（归一化）
    sub: str = ""        # 竖排副标


SEGMENTS: tuple[Seg, ...] = (
    Seg("S01", "still", "Y1", "ONE HIT", "COVER", "SS26 LOOKBOOK", "paper",
        "paper", 0, (1.0, 1.015), (0.5, 0.62)),
    Seg("S02", "clip", "oh-S02", "FACE", "00", "BEAUTY / 85MM", "grey",
        "grey", 2, (1.0, 1.075), (0.53, 0.42), "THE MUSE"),
    Seg("S03", "clip", "oh-S03", "NOIR", "01", "LOOK 01 / TAILORED", "paper",
        "paper", 2, (1.0, 1.06), (0.5, 0.44), "SHARP SHOULDER"),
    Seg("S04", "clip", "oh-S04", "RED", "02", "LOOK 02 / VINYL", "ink",
        "ink", 2, (1.0, 1.055), (0.5, 0.46), "ONE STEP"),
    Seg("S05", "clip", "oh-S05", "TURN", "03", "LOOK 03 / KNIT", "red",
        "red", 3, (1.07, 1.0), (0.5, 0.46), "HALF TURN"),
    Seg("S06", "clip", "oh-S06", "SPORT", "04", "LOOK 04 / COURT", "paper",
        "sport", 2, (1.0, 1.05), (0.5, 0.30), "LEAN IN"),
    Seg("S07", "clip", "oh-S07", "LOW", "05", "LOOK 05 / LEATHER", "grey",
        "grey", 2, (1.0, 1.145), (0.5, 0.55), "CROUCH"),
    Seg("S08", "clip", "oh-S08", "ACID", "06", "LOOK 06 / UNIFORM", "paper",
        "acid", 2, (1.13, 1.0), (0.5, 0.26), "BUTTER & COBALT"),
    Seg("S09", "clip", "oh-S09", "SUIT", "07", "LOOK 07 / BESPOKE", "red",
        "red", 2, (1.0, 1.05), (0.5, 0.30), "WALK IN"),
    Seg("S10", "clip", "oh-S10", "ONE HIT", "08", "MAIN VISUAL", "paper",
        "final", 2, (1.0, 1.02), (0.5, 0.30), "SS26"),
)


# --------------------------------------------------------------------------
# 素材读取
# --------------------------------------------------------------------------


def ffmpeg() -> str:
    exe = h3_assemble.find_ffmpeg(None)
    if not exe:
        raise SystemExit("找不到 ffmpeg")
    return exe


def read_clip_frames(name: str, in_frame: int, count: int) -> list[np.ndarray]:
    """解码整段素材，从 ``in_frame`` 起取 ``count`` 帧（RGB uint8，SRC_W×SRC_H）。

    不去用 ``-ss`` 定位：一段只有 39 帧，整段解出来再切更稳，也免得
    入点落在关键帧之间时少给一帧。
    """
    path = CLIP_DIR / f"{name}.mp4"
    if not path.is_file():
        raise SystemExit(f"缺素材：{path}（先跑 scripts/fashion_lookbook_shots.py）")
    cmd = [
        ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout
    frame_bytes = SRC_RAW_W * SRC_RAW_H * 3
    got = len(out) // frame_bytes
    if got < in_frame + count:
        raise SystemExit(
            f"{name} 只有 {got} 帧，取不到 {in_frame}+{count}（改小入点或重出素材）"
        )
    arr = np.frombuffer(out[: got * frame_bytes], dtype=np.uint8)
    frames = arr.reshape(got, SRC_RAW_H, SRC_RAW_W, 3)[
        :, SRC_CROP_Y:SRC_CROP_Y + SRC_H
    ]
    return list(frames[in_frame:in_frame + count])


@lru_cache(maxsize=4)
def load_still(asset_id: str) -> np.ndarray:
    path = ASSET_DIR / f"{asset_id}.png"
    if not path.is_file():
        raise SystemExit(f"缺剧照：{path}")
    img = Image.open(path).convert("RGB").resize((SRC_W, SRC_H), Image.Resampling.LANCZOS)
    return np.asarray(img, dtype=np.uint8)


@lru_cache(maxsize=2)
def keyed_subject(asset_id: str) -> Image.Image:
    """把白棚剧照扣成 RGBA：白背景按「从画框边缘连通过来的亮区」判定。

    只按亮度阈值扣不够：影棚白背景从来不是均匀 255，中间有热区、四角会掉下去，
    一刀切会在人身上留下半透明的灰云。所以先用「离纯白多远」找候选背景，
    再取**与画框四边连通**的那一块——人身上的高光不会连到画框边缘，
    于是不会被误判成背景。地面那团淡影子连着边缘，会被一起去掉，正好。
    """
    from scipy import ndimage

    path = ASSET_DIR / f"{asset_id}.png"
    img = Image.open(path).convert("RGB")
    rgb = np.asarray(img, dtype=np.float32)
    dist = np.sqrt(((255.0 - rgb) ** 2).sum(axis=2)) / 441.673

    luma = rgb.mean(axis=2) / 255.0
    hi = rgb.max(axis=2)
    lo = rgb.min(axis=2)
    sat = (hi - lo) / np.maximum(hi, 1.0)
    candidate = (dist < 0.085) | ((luma > 0.80) & (sat < 0.12))
    labels, count = ndimage.label(candidate)
    if count:
        border = np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]])
        keep = set(np.unique(border)) - {0}
        bg = np.isin(labels, list(keep))
    else:
        bg = candidate

    # 把小块的「非背景孤岛」（地面上的淡影子、灰尘）并回背景：
    # 人物是最大的一块，比它小两个数量级的碎片一律当背景。
    subject = ~bg
    labels, count = ndimage.label(subject)
    if count:
        areas = ndimage.sum(subject, labels, range(1, count + 1))
        biggest = float(areas.max()) if len(areas) else 0.0
        drop = {idx + 1 for idx, area in enumerate(areas) if area < max(0.004 * biggest, 400)}
        if drop:
            subject = subject & ~np.isin(labels, list(drop))
    alpha = subject.astype(np.float32)
    # 只留画面中央这条竖带：剧照边缘的灯架/柔光箱会被当成「人物的一部分」抠进来
    keep_lo, keep_hi = int(rgb.shape[1] * 0.29), int(rgb.shape[1] * 0.71)
    alpha[:, :keep_lo] = 0.0
    alpha[:, keep_hi:] = 0.0
    alpha = ndimage.gaussian_filter(alpha, 1.1)
    alpha = np.clip(alpha, 0.0, 1.0)
    out = img.convert("RGBA")
    out.putalpha(Image.fromarray((alpha * 255).astype(np.uint8), mode="L"))
    return out


# --------------------------------------------------------------------------
# 调色
# --------------------------------------------------------------------------


def _curve_lut(contrast: float, lift: float, gamma: float,
               tint: tuple[float, float, float]) -> dict[str, np.ndarray]:
    """生成三条 256 项的通道 LUT。"""
    x = np.arange(256, dtype=np.float32) / 255.0
    y = np.power(np.clip(x, 1e-5, 1.0), gamma)
    y = np.clip((y - 0.5) * contrast + 0.5, 0.0, 1.0)
    y = y * (1.0 - lift) + lift
    return {
        ch: np.clip(y * tint[i] * 255.0, 0, 255).astype(np.uint8)
        for i, ch in enumerate("rgb")
    }


GRADES: dict[str, tuple] = {
    # name: (contrast, lift, gamma, tint, saturation)
    "paper": (1.14, 0.018, 0.98, (1.0, 1.0, 1.0), 0.06),
    "grey": (1.19, 0.010, 0.96, (1.01, 1.0, 0.99), 0.0),
    "ink": (1.16, 0.008, 0.97, (1.02, 1.0, 1.01), 0.94),
    "red": (1.13, 0.012, 0.97, (1.03, 0.99, 1.0), 0.86),
    "sport": (1.09, 0.014, 0.99, (1.01, 1.0, 1.0), 0.92),
    "acid": (1.05, 0.012, 1.0, (1.0, 1.0, 1.0), 1.08),
    "final": (1.21, 0.010, 0.95, (1.0, 1.0, 1.0), 0.0),
    #: 开场抠像人物单独一套：贴纸要有「实体感」，比背景版式更硬一点
    "poster": (1.26, 0.004, 0.94, (1.0, 1.0, 1.0), 0.0),
}


@lru_cache(maxsize=8)
def vignette_mask(h: int, w: int, strength: float) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w / 2.0, h / 2.0
    r = np.sqrt(((xx - cx) / cx) ** 2 + ((yy - cy) / cy) ** 2) / math.sqrt(2.0)
    return np.clip(1.0 - strength * np.clip(r, 0, 1) ** 2.2, 0.0, 1.0).astype(np.float32)


def grade_frame(rgb: np.ndarray, preset: str, grain: float = 3.0,
                seed: int = 0, vignette: float = 0.34) -> np.ndarray:
    """去色 / S 曲线 / 染色 / 颗粒 / 暗角。"""
    contrast, lift, gamma, tint, sat = GRADES[preset]
    luts = _curve_lut(contrast, lift, gamma, tint)
    h, w = rgb.shape[:2]

    img = rgb.astype(np.float32) * (1.0 / 255.0)
    if sat < 0.999:
        lum = img[:, :, 0] * 0.2126 + img[:, :, 1] * 0.7152 + img[:, :, 2] * 0.0722
        lum = lum[:, :, None]
        img = lum + (img - lum) * sat
    idx = np.clip(img * 255.0, 0, 255).astype(np.uint8)
    out = np.empty_like(idx)
    out[:, :, 0] = luts["r"][idx[:, :, 0]]
    out[:, :, 1] = luts["g"][idx[:, :, 1]]
    out[:, :, 2] = luts["b"][idx[:, :, 2]]

    if grain > 0:
        rng = np.random.default_rng(seed)
        noise = (rng.normal(0.0, grain, size=(h, w, 1)).astype(np.float32)
                 + rng.normal(0.0, grain * 0.45, size=(h, w, 3)).astype(np.float32))
        out = np.clip(out.astype(np.float32) + noise, 0, 255).astype(np.uint8)

    if vignette > 0:
        out = (out.astype(np.float32) * vignette_mask(h, w, vignette)[:, :, None]
               ).astype(np.uint8)
    return out


def halation(rgb: np.ndarray, amount: float = 0.10) -> np.ndarray:
    """高光溢出：亮部模糊后 screen 叠回去，胶片味的来源。"""
    small = Image.fromarray(rgb).resize(
        (rgb.shape[1] // 2, rgb.shape[0] // 2), Image.Resampling.BILINEAR
    )
    arr = np.asarray(small, dtype=np.float32)
    hot = np.clip((arr.max(axis=2) - 196.0) / 59.0, 0.0, 1.0)[:, :, None]
    glow = Image.fromarray((arr * hot).astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(7.0)
    )
    g = np.asarray(glow.resize((rgb.shape[1], rgb.shape[0]),
                               Image.Resampling.BILINEAR), dtype=np.float32)
    base = rgb.astype(np.float32)
    out = 255.0 - (255.0 - base) * (255.0 - g * amount) / 255.0
    return np.clip(out, 0, 255).astype(np.uint8)


def camera(rgb: np.ndarray, zoom: float, anchor: tuple[float, float]) -> np.ndarray:
    """数字推拉：从素材里裁一块再放大到 1080p。"""
    cw = SRC_W / zoom
    ch = SRC_H / zoom
    cx = float(np.clip(anchor[0] * SRC_W, cw / 2, SRC_W - cw / 2))
    cy = float(np.clip(anchor[1] * SRC_H, ch / 2, SRC_H - ch / 2))
    box = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
    img = Image.fromarray(rgb).resize((W, H), Image.Resampling.LANCZOS, box=box)
    # 1.5× 上采样之后补一点点锐化：只作用于**画面**，不碰排版层
    img = img.filter(ImageFilter.UnsharpMask(radius=1.1, percent=52, threshold=2))
    return np.asarray(img, dtype=np.uint8)


def ease_out(t: float) -> float:
    return 1.0 - (1.0 - t) ** 3


def ease_in_out(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


# --------------------------------------------------------------------------
# 排版工具
# --------------------------------------------------------------------------


@lru_cache(maxsize=160)
def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def text_width(text: str, f: ImageFont.FreeTypeFont, tracking: float = 0.0) -> float:
    if not text:
        return 0.0
    return sum(f.getlength(c) for c in text) + tracking * (len(text) - 1)


def draw_tracked(d: ImageDraw.ImageDraw, xy: tuple[float, float], text: str,
                 f: ImageFont.FreeTypeFont, fill, tracking: float = 0.0,
                 stroke: int = 0, stroke_fill=None) -> None:
    x, y = xy
    for ch in text:
        d.text((x, y), ch, font=f, fill=fill, anchor="ls",
               stroke_width=stroke, stroke_fill=stroke_fill)
        x += f.getlength(ch) + tracking


def fit_size(text: str, path: Path, max_w: float, tracking_ratio: float = -0.02,
             start: int = 420) -> tuple[int, float]:
    """从 ``start`` 往下找，直到这行字的宽度塞得进 ``max_w``。返回（字号, 字距）。"""
    size = start
    while size > 24:
        f = font(path, size)
        tracking = tracking_ratio * size
        if text_width(text, f, tracking) <= max_w:
            return size, tracking
        size -= 6
    return 24, -0.5


def text_block(text: str, path: Path, size: int, fill, tracking: float = 0.0,
               stroke: int = 0, stroke_fill=None) -> Image.Image:
    """把一行字渲染成紧贴内容的 RGBA 图（用来做缩放/位移动画）。"""
    f = font(path, size)
    w = int(text_width(text, f, tracking)) + stroke * 2 + 10
    h = int(size * 1.42) + stroke * 2 + 10
    img = Image.new("RGBA", (max(w, 1), max(h, 1)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    draw_tracked(d, (5 + stroke, h - int(size * 0.32)), text, f, fill, tracking,
                 stroke=stroke, stroke_fill=stroke_fill)
    return img


def paste_scaled(base: Image.Image, block: Image.Image, center: tuple[float, float],
                 scale: float, alpha: float = 1.0) -> None:
    if scale <= 0.01:
        return
    w = max(1, int(block.width * scale))
    h = max(1, int(block.height * scale))
    scaled = block.resize((w, h), Image.Resampling.LANCZOS)
    if alpha < 0.999:
        scaled.putalpha(scaled.getchannel("A").point(lambda v: int(v * alpha)))
    base.alpha_composite(scaled, (int(center[0] - w / 2), int(center[1] - h / 2)))


def draw_barcode(d: ImageDraw.ImageDraw, xy: tuple[int, int], width: int, height: int,
                 color, seed: int = 7, alpha: int = 255) -> None:
    rng = np.random.default_rng(seed)
    x = xy[0]
    bars = max(18, width // 5)
    for _ in range(bars):
        w = int(rng.integers(1, 5))
        if x + w > xy[0] + width:
            break
        h = int(height * rng.uniform(0.82, 1.0))
        d.rectangle([x, xy[1] + (height - h), x + w - 1, xy[1] + height],
                    fill=color[:3] + (alpha,))
        x += w + int(rng.integers(2, 5))


def draw_crosshair(d: ImageDraw.ImageDraw, center: tuple[int, int], r: int, color,
                   alpha: int = 190) -> None:
    cx, cy = center
    c = tuple(color[:3]) + (alpha,)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=2)
    d.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=c)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        d.line([cx + dx * (r + 9), cy + dy * (r + 9),
                cx + dx * (r + 23), cy + dy * (r + 23)], fill=c, width=2)


def draw_frame(d: ImageDraw.ImageDraw, color, inset: int = 46, alpha: int = 185,
               tick: int = 26) -> None:
    c = tuple(color[:3]) + (alpha,)
    d.rectangle([inset, inset, W - inset, H - inset], outline=c, width=2)
    for x, y, sx, sy in ((inset, inset, 1, 1), (W - inset, inset, -1, 1),
                         (inset, H - inset, 1, -1), (W - inset, H - inset, -1, -1)):
        d.line([x, y, x + sx * tick, y], fill=c, width=2)
        d.line([x, y, x, y + sy * tick], fill=c, width=2)


def draw_grid(d: ImageDraw.ImageDraw, color, alpha: int = 22, cols: int = 5,
              rows: int = 3, inset: int = 46) -> None:
    c = tuple(color[:3]) + (alpha,)
    for i in range(1, cols):
        x = inset + (W - 2 * inset) * i / cols
        d.line([x, inset, x, H - inset], fill=c, width=1)
    for i in range(1, rows):
        y = inset + (H - 2 * inset) * i / rows
        d.line([inset, y, W - inset, y], fill=c, width=1)


def draw_scanband(img: Image.Image, y: int, color, height: int = 90,
                  alpha: int = 22) -> None:
    band = Image.new("RGBA", (W, height), (0, 0, 0, 0))
    bd = ImageDraw.Draw(band)
    mid = height / 2
    for k in range(0, height, 3):
        a = int(alpha * (1 - abs(k - mid) / mid))
        if a > 0:
            bd.line([(0, k), (W, k)], fill=color[:3] + (a,), width=1)
    img.alpha_composite(band, (0, y))


def theme_colors(theme: str) -> tuple[tuple, tuple]:
    """返回 ``(ink, accent)``。"""
    if theme == "paper":
        return INK, RED
    if theme == "ink":
        return (250, 250, 250, 255), RED
    if theme == "red":
        return (255, 255, 255, 255), INK
    if theme == "grey":
        return INK, RED
    if theme == "acid":
        return INK, BLUE
    return INK, RED


def micro(d: ImageDraw.ImageDraw, text: str, xy: tuple[float, float], color,
          size: int = 19, tracking: float = 3.0, align: str = "left",
          alpha: int = 200) -> None:
    f = font(F_MONO, size)
    w = text_width(text, f, tracking)
    if align == "center":
        x = xy[0] - w / 2
    elif align == "right":
        x = xy[0] - w
    else:
        x = xy[0]
    draw_tracked(d, (x, xy[1]), text, f, tuple(color[:3]) + (alpha,), tracking)


def outline_number(img: Image.Image, d: ImageDraw.ImageDraw, text: str,
                   center: tuple[int, int], size: int, color, stroke_alpha: int = 150) -> None:
    f = font(F_BLACK, size)
    d.text(center, text, font=f, fill=tuple(color[:3]) + (0,), stroke_width=2,
           stroke_fill=tuple(color[:3]) + (stroke_alpha,), anchor="mm")


# --------------------------------------------------------------------------
# 每段的排版
# --------------------------------------------------------------------------


def layout_segment(seg: Seg, i: int, n: int, layer: str) -> Image.Image:
    """渲染第 ``seg`` 段第 ``i`` 帧的排版层（RGBA，1080p）。

    ``layer`` = ``"behind"``（只给 S01：压在人物下面）或 ``"front"``。
    """
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink, accent = theme_colors(seg.theme)
    t = i / max(n - 1, 1)
    shot = seg.shot

    if layer == "behind":
        # ---- S01：白纸海报的底版（字在人物后面） ----
        draw_grid(d, ink, alpha=24, cols=4, rows=3)
        grow = ease_out(min(1.0, i / 10))
        d.rectangle([W / 2 - 240 * grow, 300, W / 2 + 240 * grow, 306], fill=accent)
        size, track = fit_size(seg.big, F_BLACK, 1730, -0.035, 340)
        scale = 0.60 + 0.40 * ease_out(min(1.0, i / 13)) + 0.015 * t
        block = text_block(seg.big, F_BLACK, size, INK, tracking=track)
        paste_scaled(img, block, (W / 2, 566), scale, alpha=0.97)
        f = font(F_NARROW, 36)
        tw = text_width(seg.kicker, f, 15)
        draw_tracked(d, (W / 2 - tw / 2, 258), seg.kicker, f,
                     tuple(INK[:3]) + (228,), 15)
        return img

    # ---- 通用：细边框 / 网格 ----
    draw_frame(d, ink)
    if shot in ("S03", "S05", "S09"):
        draw_grid(d, ink, alpha=18)

    # ---- 主视觉大字（底部左侧，允许出框） ----
    if shot == "S10":
        pass
    elif shot == "S01":
        pass
    else:
        size = {"S03": 310, "S04": 330, "S05": 340, "S06": 300,
                "S07": 330, "S08": 320, "S09": 330}.get(shot, 300)
        size = min(size, fit_size(seg.big, F_BLACK, 1300, -0.04, size)[0])
        block = text_block(seg.big, F_BLACK, size, ink, tracking=-0.028 * size)
        if shot == "S05":
            # 红白两色的背景上，红字会糊；白字压黑边在两边都立得住
            block = text_block(seg.big, F_BLACK, size, (252, 250, 246, 255),
                               tracking=-0.028 * size, stroke=4, stroke_fill=INK)
        elif shot == "S08":
            block = text_block(seg.big, F_BLACK, size, YELLOW,
                               tracking=-0.028 * size, stroke=4, stroke_fill=INK)
        slide = ease_out(min(1.0, i / 6))
        cx = block.width / 2 + 34 - (1.0 - slide) * 300
        # 按**基线**贴：paste_scaled 是按中心贴的，直接给 H-108 会把字底裁掉
        baseline = H - 104
        cy = baseline - block.height / 2 + 0.32 * size
        paste_scaled(img, block, (cx, cy), 1.0, alpha=0.96)

        num_size = {"S03": 290, "S04": 310, "S05": 290, "S06": 270,
                    "S07": 270, "S08": 290, "S09": 290}.get(shot, 270)
        outline_number(img, d, seg.index, (W - 246, 250), num_size, ink,
                       stroke_alpha=178)

    # ---- 左上：小标 + 红条（S01 的标题在后面的版式层里，这里不重复） ----
    if shot != "S01":
        f = font(F_NARROW, 30)
        draw_tracked(d, (86, 124), seg.kicker, f, tuple(ink[:3]) + (232,), 8)
        d.rectangle([86, 144, 86 + 80 * ease_out(min(1.0, i / 5)), 147], fill=accent)
        micro(d, "ISO 400 / 85MM", (86, 186), ink, 17, 2.6, alpha=165)

    # ---- 帧号：S01 在顶部居中（那里是白的），其余挪到右上角 ----
    if shot == "S01":
        micro(d, f"FRAME {i + 1:02d}/{n:02d}", (W / 2, 98), ink, 17, 3.0,
              align="center", alpha=150)
    else:
        micro(d, f"FRAME {i + 1:02d}/{n:02d}", (W - 86, 98), ink, 16, 2.6,
              align="right", alpha=145)

    # ---- 左侧准星 ----
    draw_crosshair(d, (156, 270), 21, ink, alpha=140)

    # ---- 右侧竖排副标 ----
    if seg.sub:
        sub_img = Image.new("RGBA", (460, 64), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sub_img)
        draw_tracked(sd, (4, 42), seg.sub, font(F_NARROW, 26),
                     tuple(ink[:3]) + (200,), 10)
        sub_img = sub_img.rotate(90, expand=True)
        img.alpha_composite(sub_img, (W - 124, 420))

    # ---- 右下：条形码 + 码号 + 坐标 ----
    draw_barcode(d, (W - 300, H - 196), 200, 40, ink, seed=11 + i, alpha=205)
    micro(d, "8 908 001 260 1", (W - 86, H - 132), ink, 17, 2.2, align="right",
          alpha=185)
    micro(d, "SEOUL 37.5665 N / 126.9780 E", (W - 86, H - 96), ink, 16, 1.9,
          align="right", alpha=185)

    # ---- 扫描线 ----
    if shot in ("S02", "S05", "S09", "S10"):
        draw_scanband(img, int(-60 + (H + 120) * ease_in_out(t)), accent)

    # ---- S01 前层：卷号 / 条码 / 红章 ----
    if shot == "S01":
        micro(d, "VOL.01 / SS26", (86, 116), ink, 20, 3.4, alpha=210)
        micro(d, "15 SEC / 16:9", (W - 86, 116), ink, 20, 3.0, align="right",
              alpha=210)
        micro(d, "FASHION FILM / SEOUL", (W - 86, 186), ink, 17, 2.4,
              align="right", alpha=180)
        d.rectangle([W - 268, H - 302, W - 86, H - 250], fill=accent)
        micro(d, "ONE HIT", (W - 254, H - 282), (255, 255, 255, 255), 18, 2.4,
              alpha=255)

    # ---- S10 收尾：定格后补上字标（放在左下角的白场里，别压在黑裙上） ----
    if shot == "S10":
        appear = 1.0 if i >= 27 else max(0.0, (i - 19) / 8.0)
        if appear > 0:
            fh = font(F_BLACK, 132)
            base = H - 118
            draw_tracked(d, (88, base), "ONE HIT", fh,
                         tuple(INK[:3]) + (int(238 * appear),), -3)
            ux = 88 + text_width("ONE HIT", fh, -3) + 10
            d.ellipse([ux, base - 46, ux + 24, base - 22],
                      outline=tuple(INK[:3]) + (int(205 * appear),), width=2)
            draw_tracked(d, (ux + 6, base - 28), "R", font(F_MONO, 14),
                         tuple(INK[:3]) + (int(205 * appear),), 0)
            micro(d, "SS26 / SEOUL / 8 LOOKS", (88, H - 250), ink, 18, 4.0,
                  alpha=int(170 * appear))

    return img


# --------------------------------------------------------------------------
# 逐帧合成
# --------------------------------------------------------------------------


def compose_frame(seg: Seg, i: int, n: int, index: int,
                  src_frames: list[np.ndarray], subject: Image.Image | None,
                  preview: bool = False) -> np.ndarray:
    t = i / max(n - 1, 1)
    zoom = seg.zoom[0] + (seg.zoom[1] - seg.zoom[0]) * ease_in_out(t)

    if seg.kind == "clip":
        src = halation(src_frames[i])
        frame = camera(src, zoom, seg.anchor)
        frame = grade_frame(frame, seg.grade, grain=2.2, seed=index)
        canvas = Image.fromarray(frame).convert("RGBA")
        canvas.alpha_composite(layout_segment(seg, i, n, "front"))
        return np.asarray(canvas.convert("RGB"), dtype=np.uint8)

    # ---- S01：白纸海报 + 抠像人物 ----
    assert subject is not None
    # 按 alpha 的包围盒定位，而不是按图片尺寸：剧照是 1024 还是 1536 都不会跑版
    alpha_full = subject.getchannel("A")
    bb = alpha_full.getbbox()
    if bb is None:
        bb = (0, 0, subject.width, subject.height)
    subj_h = max(1, bb[3] - bb[1])
    s = (0.60 * H) / subj_h
    pw, ph = int(subject.width * s), int(subject.height * s)
    person = subject.resize((pw, ph), Image.Resampling.LANCZOS)
    alpha = person.getchannel("A")
    prgb = grade_frame(np.asarray(
        person.convert("RGB").filter(
            ImageFilter.UnsharpMask(radius=1.0, percent=80, threshold=2)
        ), dtype=np.uint8),
                       "poster", grain=1.6, seed=index, vignette=0.0)
    person = Image.fromarray(prgb).convert("RGBA")
    person.putalpha(alpha)

    px = int(W / 2 - ((bb[0] + bb[2]) / 2.0) * s)
    py = int((H - 74) - bb[3] * s)

    canvas = Image.new("RGBA", (W, H), PAPER)
    canvas.alpha_composite(layout_segment(seg, i, n, "behind"))

    # 白色描边：黑字在身后时，纯黑衣服会和字糊成一片，这一圈把她「剪」出来
    outline_px = 2
    grown = alpha.filter(ImageFilter.MaxFilter(outline_px * 2 + 1))
    outline = Image.new("RGBA", person.size, PAPER[:3] + (0,))
    outline.putalpha(grown)
    canvas.alpha_composite(outline, (px, py))

    canvas.alpha_composite(person, (px, py))
    canvas.alpha_composite(layout_segment(seg, i, n, "front"))
    return np.asarray(canvas.convert("RGB"), dtype=np.uint8)


def build_frames(only: set[int] | None = None,
                 preview: bool = False) -> list[np.ndarray]:
    cache: dict[str, list[np.ndarray]] = {}
    frames: list[np.ndarray] = []

    for si, seg in enumerate(SEGMENTS):
        n = SEG_FRAMES
        if only is not None and not (set(range(si * n, (si + 1) * n)) & only):
            continue

        subject = None
        if preview and seg.kind == "clip":
            plate = load_still(CLIP_TO_PLATE[seg.source])
            src_frames = [plate] * (n + 2)
        elif seg.kind == "clip":
            if seg.source not in cache:
                cache[seg.source] = read_clip_frames(seg.source, seg.in_frame, n)
            src_frames = cache[seg.source]
        else:
            still = load_still(seg.source)
            src_frames = [still] * n
            subject = keyed_subject(seg.source)

        for i in range(n):
            index = si * n + i
            if only is not None and index not in only:
                continue

            if seg.shot == "S10" and index >= FREEZE_FRAME:
                frame = compose_frame(seg, 27, n, index, src_frames, subject, preview)
            else:
                frame = compose_frame(seg, i, n, index, src_frames, subject, preview)

            # 切点第一帧：一条横向错位的「磁带撕裂」（只撕一条带，不是整幅色散）
            if index % n == 0 and index > 0:
                rng = np.random.default_rng(index)
                y0 = int(rng.integers(240, 760))
                h = int(rng.integers(28, 64))
                dx = int(rng.integers(26, 52))
                arr = frame.copy()
                band = arr[y0:y0 + h].astype(np.int16)
                band[:, :, 0] = np.roll(band[:, :, 0], dx, axis=1)
                band[:, :, 2] = np.roll(band[:, :, 2], -dx, axis=1)
                arr[y0:y0 + h] = np.clip(band, 0, 255).astype(np.uint8)
                frame = arr

            frames.append(frame)
    return frames


# --------------------------------------------------------------------------
# 声音
# --------------------------------------------------------------------------


def soft_limit(audio: np.ndarray, ceiling: float = TRUE_PEAK) -> np.ndarray:
    la = max(1, int(0.005 * SR))
    rel = max(1, int(0.025 * SR))
    absmono = np.max(np.abs(audio), axis=1)
    padded = np.pad(absmono, (la, la), mode="edge")
    env = np.maximum.reduce([padded[k:k + absmono.size] for k in range(2 * la + 1)])
    need = np.minimum(1.0, ceiling / np.maximum(env, 1e-9))
    kernel = np.ones(rel) / rel
    gain = np.minimum(np.convolve(need, kernel, mode="same"), need)
    out = audio * gain[:, None]
    top = float(np.max(np.abs(out)))
    if top > ceiling:
        out *= ceiling / top
    return out


def read_wav(path: Path) -> np.ndarray:
    handle = wave.open(str(path), "rb")
    if handle.getframerate() != SR:
        raise SystemExit(f"采样率不是 {SR}: {path}")
    data = np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)
    channels = handle.getnchannels()
    handle.close()
    return data.reshape(-1, channels)[:, :2].astype(np.float32) / 32768.0


def write_wav(path: Path, data: np.ndarray) -> None:
    pcm = (np.clip(data, -1, 1) * 32767).astype(np.int16)
    handle = wave.open(str(path), "wb")
    handle.setnchannels(2)
    handle.setsampwidth(2)
    handle.setframerate(SR)
    handle.writeframes(pcm.tobytes())
    handle.close()


def measure_lufs(path: Path, exe: str) -> float:
    import re

    out = subprocess.run(
        [exe, "-hide_banner", "-nostats", "-i", str(path),
         "-af", "loudnorm=print_format=json", "-f", "null", "NUL"],
        capture_output=True, text=True, errors="replace",
    ).stderr
    match = re.search(r'"input_i"\s*:\s*"([-\d.]+)"', out)
    return float(match.group(1)) if match else -23.0


def master_audio(exe: str, out_wav: Path) -> Path:
    audio = read_wav(MUSIC_WAV)
    target = int(round(TOTAL_FRAMES / FPS * SR))
    if audio.shape[0] < target:
        audio = np.pad(audio, ((0, target - audio.shape[0]), (0, 0)))
    audio = audio[:target]

    probe = EDIT_DIR / "_oh_probe.wav"
    write_wav(probe, audio)
    measured = measure_lufs(probe, exe)
    gain_db = float(np.clip(MASTER_LUFS - measured, -12.0, 12.0))
    mastered = audio
    for _ in range(3):
        mastered = soft_limit(audio * (10 ** (gain_db / 20.0)))
        write_wav(probe, mastered)
        got = measure_lufs(probe, exe)
        print(f"  母带：{got:6.2f} LUFS（目标 {MASTER_LUFS:.1f}，增益 {gain_db:+.2f} dB）")
        if abs(got - MASTER_LUFS) <= 0.3:
            break
        gain_db += MASTER_LUFS - got
    write_wav(out_wav, mastered)
    return out_wav


# --------------------------------------------------------------------------
# 编码
# --------------------------------------------------------------------------


def encode(frames: list[np.ndarray], audio: Path | None, out: Path, crf: int) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg(), "-y", "-hide_banner", "-loglevel", "warning",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
        "-i", "-",
    ]
    if audio is not None:
        cmd += ["-i", str(audio)]
    cmd += [
        "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-tune", "film",
        "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-r", str(FPS), "-frames:v", str(len(frames)),
    ]
    if audio is not None:
        cmd += ["-c:a", "aac", "-b:a", "320k", "-ar", str(SR), "-ac", "2"]
    cmd += ["-movflags", "+faststart", "-shortest", str(out)]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None
    for k, frame in enumerate(frames):
        proc.stdin.write(frame.tobytes())
        if k % 90 == 0:
            print(f"  编码 {k}/{len(frames)}", flush=True)
    proc.stdin.close()
    if proc.wait() != 0:
        raise SystemExit("ffmpeg 编码失败")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ONE HIT 15s 成片装配")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--crf", type=int, default=18)
    parser.add_argument("--stills", default="", help="只导出这些帧（逗号分隔）")
    parser.add_argument("--no-audio", action="store_true")
    parser.add_argument("--preview-plates", action="store_true",
                        help="视频还没出时，用剧照预览版式")
    args = parser.parse_args(argv)

    exe = ffmpeg()
    only = None
    if args.stills:
        only = {int(x) for x in args.stills.split(",") if x.strip()}
    if not args.stills and not MUSIC_WAV.is_file():
        print("先跑 python scripts/fashion_lookbook_audio.py")
        return 1

    print("合成画面……")
    frames = build_frames(only, preview=args.preview_plates)

    if args.stills:
        out_dir = EDIT_DIR / "stills"
        out_dir.mkdir(parents=True, exist_ok=True)
        wanted = sorted(only or [])
        for pos, index in enumerate(wanted):
            if pos >= len(frames):
                break
            path = out_dir / f"frame_{index:03d}.png"
            Image.fromarray(frames[pos]).save(path)
            print(f"  {path}")
        return 0

    if len(frames) != TOTAL_FRAMES:
        print(f"帧数不对：{len(frames)} != {TOTAL_FRAMES}")
        return 1

    audio = None
    if not args.no_audio:
        print("混音……")
        audio = master_audio(exe, EDIT_DIR / "oh_master.wav")

    print(f"编码 → {args.out}")
    encode(frames, audio, args.out, args.crf)
    print(f"WROTE {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
