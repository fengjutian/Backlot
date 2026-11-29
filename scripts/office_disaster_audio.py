"""《屏幕里的末日》开场配乐：轻快日式电子纯器乐，只在 0.0–4.8s 低音量铺底。

屏幕灾难开始后配乐必须退出，由大屏播放声、对白与现场动作声承担节奏。
所以这里只生成一条 25 秒轨：前 4.8 秒有音乐，之后是绝对数字静音；
混音时不会再补任何音乐。

输出：
    work/office/audio/bgm.wav   25.000s / 48kHz / 立体声
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from street_stop_audio import (  # noqa: E402
    SR, add, bass_note, chord_notes, hat, kick, marimba, midi, pad, pluck, write_wav,
)

DUR = 25.0
N = int(SR * DUR)
OUT = ROOT / "work" / "office" / "audio"


def compose() -> np.ndarray:
    buf = np.zeros((2, N))
    rng = np.random.default_rng(710)

    # 120 BPM，四小节，每小节 2 秒；4.8 秒处硬收。
    bars = [
        (0.0, 57, "m9"),
        (1.2, 53, "maj9"),
        (2.4, 48, "maj9"),
        (3.6, 55, "sus"),
    ]
    for start, root, kind in bars:
        notes = chord_notes(root, kind)
        end = min(4.8, start + 1.2)
        # 轻底鼓与闭镲，音量刻意压得很低
        bt = start
        while bt < end - 0.01:
            add(buf, bt, kick(0.30, 0.55), 0.0, 0.16)
            add(buf, bt + 0.25, hat(0.04), 0.22, 0.09)
            add(buf, bt + 0.50, hat(0.03), -0.20, 0.05)
            bt += 0.50
        # 贝斯：根音与五度
        for beat, note, amp in (
            (0.0, notes[0] / 2, 0.22),
            (0.50, notes[2] / 2, 0.14),
            (0.75, notes[0] / 2, 0.18),
        ):
            add(buf, start + beat, bass_note(note, 0.20, amp), -0.05, 0.8)
        # 铺底
        add(buf, start, pad(notes, 1.1, 0.065), 0.0, 0.8)
        # 拨弦 16 分音符，日系电子感
        arp = [notes[0], notes[2], notes[1], notes[3], notes[2], notes[4 % len(notes)],
               notes[3], notes[1]]
        for i in range(8):
            at = start + i * 0.15
            if at >= end:
                break
            add(buf, at, pluck(arp[i % len(arp)] * 2, 0.16, 0.10, 0.85),
                0.26 if i % 2 else -0.26, 0.9)

    # 木琴主题：轻快、带一点办公室喜剧的俏皮
    melody = [
        (0.30, 76, 0.22), (0.60, 79, 0.22), (0.90, 81, 0.35),
        (1.50, 79, 0.22), (1.80, 76, 0.35),
        (2.40, 72, 0.22), (2.70, 76, 0.22), (3.00, 79, 0.35),
        (3.60, 74, 0.22), (3.90, 72, 0.45),
    ]
    for at, note, dur in melody:
        add(buf, at, marimba(midi(note), dur + 0.20, 0.13), 0.10, 0.9)

    # 4.5–4.8 收尾：一个短促的上行拨弦，然后硬切静音
    for i, note in enumerate((79, 81, 84)):
        add(buf, 4.46 + i * 0.07, pluck(midi(note), 0.20, 0.10, 0.8), 0.1, 0.8)

    # 4.8 秒之后绝对静音（不靠混音时再 gate）
    cut = int(4.80 * SR)
    buf[:, cut:] = 0.0
    # 4.55–4.80 淡出 60ms，避免爆音
    fade = int(0.25 * SR)
    buf[:, cut - fade:cut] *= np.linspace(1.0, 0.0, fade) ** 1.5

    # 轻微立体声宽度与底噪
    side = np.roll(buf[0], 23) * 0.12
    buf[1] += side
    hiss = rng.standard_normal(N) * 0.0007
    buf[0] += hiss
    buf[1] += np.roll(hiss, 31)

    peak = float(np.max(np.abs(buf))) or 1.0
    return buf / peak * 0.20


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    music = compose()
    write_wav(OUT / "bgm.wav", music)
    print(f"wrote {OUT / 'bgm.wav'}  25.000s @ {SR}Hz  peak={np.max(np.abs(music)):.3f}")


if __name__ == "__main__":
    main()
