"""生成第一人称跌落 / 桌腿间闭眼两段素材（不经过 H3）。

H3 的图生视频很难稳定执行「第一人称、不出现自己的身体」；这两段改用
P6 的桌底第一人称定帧做程序化运镜：

S13 从桌面高度的高倍裁切开始，快速拉远并下移，落到 P6 的地面视角；
S14 在 P6 上缓慢推近，最后淡黑，等同闭眼。

输出 1024×576 / 24fps / 62、47 帧，音频留空，最终在装配脚本里加
whoosh、落地、呼吸。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from h3.assemble import find_ffmpeg  # noqa: E402

SRC = ROOT / "work" / "assets" / "P6.png"
SLAP_SRC = ROOT / "work" / "clip" / "office" / "S12.png"
OUT = ROOT / "work" / "office" / "pov"
FFMPEG = find_ffmpeg(None)


def make_slap() -> Path:
    """用 S12 定帧做 18 帧「接触 + 受力偏转」的短插入。

    三个镜头段：
    - 0–6 帧：原来的中景（她的右掌已经贴到他左脸）；
    - 7–8 帧：切到手掌与面颊的紧特写，白闪 + 横向运动模糊；
    - 9–17 帧：切到他受力后的脸，向右偏、再回稳。

    H3 生成的 S12 视频会重新给男主系上领带、且没有真实接触；这里只保留
    已经正确的定帧，把接触瞬间做成两帧白闪的插入镜头，声音由 sfx.wav
    里的唯一一次耳光承担。
    """
    frames_dir = OUT / "S12_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    base = Image.open(SLAP_SRC).convert("RGB")
    w, h = base.size
    rng = np.random.default_rng(1201)
    hand_crop = base.crop((360, 80, 1000, 440)).resize((w, h), Image.LANCZOS)
    face_crop = base.crop((500, 40, 1004, 324)).resize((w, h), Image.LANCZOS)

    for i in range(18):
        if i < 7:
            scale = 1.0 + 0.006 * i
            nw, nh = int(w * scale), int(h * scale)
            framed = base.resize((nw, nh), Image.LANCZOS)
            left = (nw - w) // 2
            top = (nh - h) // 2
            img = framed.crop((left, top, left + w, top + h))
        elif i < 9:
            img = hand_crop.copy()
            img = ImageEnhance.Brightness(img).enhance(1.30 if i == 7 else 1.16)
            img = img.filter(ImageFilter.GaussianBlur(1.1))
        else:
            k = (i - 9) / 8.0
            dx = int(round(28 * (1.0 - k)))
            src_arr = np.asarray(face_crop, dtype=np.uint8)
            shifted = np.empty_like(src_arr)
            if dx > 0:
                shifted[:, dx:] = src_arr[:, :-dx]
                shifted[:, :dx] = src_arr[:, :1]
            else:
                shifted = src_arr
            img = Image.fromarray(shifted)
            if i < 12:
                img = ImageEnhance.Brightness(img).enhance(1.10)
                img = img.filter(ImageFilter.GaussianBlur(0.8))
            else:
                # 轻微推近，保持受力后的停顿
                scale = 1.0 + 0.02 * k
                nw, nh = int(w * scale), int(h * scale)
                framed = img.resize((nw, nh), Image.LANCZOS)
                left = (nw - w) // 2
                top = (nh - h) // 2
                img = framed.crop((left, top, left + w, top + h))
        arr = np.asarray(img, dtype=np.float32)
        yy, xx = np.mgrid[0:h, 0:w]
        r = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2)
        vig = np.clip(1.06 - 0.20 * r ** 2, 0.72, 1.0)[..., None]
        arr = arr * vig
        grain = rng.normal(0, 2.4, (h, w, 1))
        arr = np.clip(arr + grain, 0, 255).astype(np.uint8)
        Image.fromarray(arr).save(frames_dir / f"{i:03d}.png")

    dest = OUT / "S12.mp4"
    run([
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-framerate", "24", "-i", str(frames_dir / "%03d.png"),
        "-frames:v", "18", "-r", "24",
        "-c:v", "libx264", "-preset", "slow", "-crf", "17",
        "-pix_fmt", "yuv420p", str(dest),
    ])
    return dest


def run(args: list[str]) -> None:
    print("  $", " ".join(args[:8]), "...")
    p = subprocess.run([str(a) for a in args], capture_output=True, text=True, errors="replace")
    if p.returncode:
        raise SystemExit(p.stderr[-3000:])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    s12 = make_slap()

    # S13：62 帧。2.4× 裁切（桌面底面）→ 1.0× 全景（桌腿与地面），
    # 同时向下平移，模拟头部从桌面高度坠到地面。
    s13 = OUT / "S13.mp4"
    vf13 = (
        "zoompan="
        "z='2.40-1.40*pow(on/61,2)':"
        "x='iw/2-(iw/zoom/2)':"
        "y='ih*0.02+ih*0.36*pow(on/61,2)':"
        "d=62:s=1024x576:fps=24,"
        "rotate='0.012*sin(n/3.2)':fillcolor=black,"
        "gblur=sigma=0.6,"
        "eq=contrast=1.06:brightness=-0.015:saturation=0.9,"
        "noise=alls=5:allf=t"
    )
    run([
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-loop", "1", "-i", str(SRC),
        "-vf", vf13, "-frames:v", "62", "-r", "24",
        "-c:v", "libx264", "-preset", "slow", "-crf", "17",
        "-pix_fmt", "yuv420p", str(s13),
    ])

    # S14：47 帧。极缓推近，最后 0.55s 淡黑（闭眼）。
    s14 = OUT / "S14.mp4"
    vf14 = (
        "zoompan="
        "z='1.0+0.09*on/46':"
        "x='iw/2-(iw/zoom/2)':"
        "y='ih/2-(ih/zoom/2)+ih*0.03*on/46':"
        "d=47:s=1024x576:fps=24,"
        "eq=contrast=1.03:brightness=-0.01:saturation=0.88,"
        "vignette=PI/4.6,"
        "noise=alls=4:allf=t,"
        "fade=t=out:st=1.40:d=0.55"
    )
    run([
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-loop", "1", "-i", str(SRC),
        "-vf", vf14, "-frames:v", "47", "-r", "24",
        "-c:v", "libx264", "-preset", "slow", "-crf", "17",
        "-pix_fmt", "yuv420p", str(s14),
    ])

    print(f"wrote {s12}, {s13} and {s14}")


if __name__ == "__main__":
    main()
