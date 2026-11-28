"""《止まった一秒》25 秒成片装配：12 段 -> 1920x1080 / 24fps / 25.000s。

剪辑点（帧，24fps）：
    S01        156  0.000-6.500   一镜到底：贴地 -> 上摇 -> 环绕 -> 喝水 -> 远处大叔
    S02         24  6.500-7.500   长焦偷窥
    S03A        24  7.500-8.500   怀表特写（8.3s 咔哒）
    S04A_face   26  8.500-9.583   时间冻结：脸部特写（静止）
    S03B        46  9.583-11.500  坏笑潜出
    S04A_hand   24 11.500-12.500  冻结：指间白瓶盖
    S04B        24 12.500-13.500  舔唇
    S04C        48 13.500-15.500  贴背跟拍逼近
    S05         48 15.500-17.500  抽瓶、倒水
    S06A        31 17.500-18.792  蚂蚁视角踩扁（18.26s 脆响）
    S06B        65 18.792-21.500  捡扁瓶小跑，女主双脚静止
    S07         84 21.500-25.000  时间恢复，一脸懵
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FF = r"C:\ffmpeg\ffmpeg.exe"

CLIPS = ROOT / "work" / "clip" / "street"
OUT = ROOT / "work" / "film" / "止まった一秒_25s_1080p.mp4"
POSTER = ROOT / "work" / "film" / "止まった一秒_海报帧.png"
MIX = ROOT / "work" / "street" / "audio" / "mix.wav"

# (文件, 入帧, 出帧, 说明)
EDL = (
    ("S01.mp4", 0, 156, "low-angle follow -> rise -> orbit -> drink"),
    ("S02.mp4", 6, 30, "telephoto peek"),
    ("S03A.mp4", 0, 24, "pocket watch"),
    ("S04A_face.mp4", 0, 26, "frozen face"),
    ("S03B.mp4", 0, 46, "grin and slip out"),
    ("S04A_hand.mp4", 0, 24, "frozen cap hand"),
    ("S04B.mp4", 0, 24, "lip lick"),
    ("S04C.mp4", 24, 72, "handheld approach"),
    ("S05.mp4", 0, 48, "pull bottle / pour"),
    ("S06A.mp4", 0, 31, "stomp"),
    ("S06B.mp4", 0, 65, "pick up and run"),
    ("S07.mp4", 0, 84, "time resumes"),
)


def run(cmd: list[str]) -> None:
    print(" ".join(f'"{c}"' if " " in c else c for c in cmd))
    proc = subprocess.run(cmd, cwd=str(ROOT))
    if proc.returncode:
        raise SystemExit(proc.returncode)


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    for name, _a, _b, _note in EDL:
        p = CLIPS / name
        if not p.is_file():
            raise SystemExit(f"缺少片段：{p}")
    if not MIX.is_file():
        raise SystemExit(f"缺少混音：{MIX}")

    inputs: list[str] = []
    filters: list[str] = []
    labels: list[str] = []
    for index, (name, start, end, _note) in enumerate(EDL):
        inputs += ["-i", str(CLIPS / name)]
        filters.append(
            f"[{index}:v]trim=start_frame={start}:end_frame={end},"
            f"setpts=PTS-STARTPTS,scale=1920:1080:flags=lanczos,setsar=1,fps=24[v{index}]"
        )
        labels.append(f"[v{index}]")
    inputs += ["-i", str(MIX)]

    n = len(EDL)
    chain = ";".join(filters)
    chain += ";" + "".join(labels) + f"concat=n={n}:v=1:a=0[cat]"
    chain += (
        ";[cat]"
        "eq=contrast=1.025:saturation=1.02:brightness=-0.004,"
        "colorbalance=rs=0.004:bs=0.010:rh=0.012:bh=-0.006,"
        "unsharp=5:5:0.32:5:5:0,"
        "noise=alls=2:allf=t+u,"
        "vignette=PI/7,"
        "fade=t=out:st=24.75:d=0.25,"
        "format=yuv420p[v]"
    )
    chain += (
        f";[{n}:a]atrim=0:25,asetpts=PTS-STARTPTS,"
        "afade=t=out:st=24.85:d=0.15[a]"
    )

    cmd = [
        FF, "-hide_banner", "-y", *inputs,
        "-filter_complex", chain,
        "-map", "[v]", "-map", "[a]",
        "-t", "25.000",
        "-r", "24",
        "-c:v", "libx264", "-preset", "slow", "-crf", "17",
        "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(OUT),
    ]
    run(cmd)

    # 海报帧：结尾她盯着白瓶盖的错愕
    run([
        FF, "-hide_banner", "-y", "-ss", "22.00", "-i", str(OUT),
        "-frames:v", "1", str(POSTER),
    ])
    print(f"\nDONE {OUT}")
    print(f"POSTER {POSTER}")


if __name__ == "__main__":
    main()
