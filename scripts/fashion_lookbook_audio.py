#!/usr/bin/env python3
"""ONE HIT 造型手册 · 配乐与音效（160 BPM / 15.000s / 48kHz）

为什么自己合成一条
----------------
这条片子的节奏是**写死的**：剪点每 1.5 秒一个（10 段 × 1.5s = 15s），
所以音乐必须正好 10 个小节、每小节 4 拍、每拍 0.375 秒 —— 160 BPM。
外部音乐要卡到「每 1.5 秒一刀、第 14.625 秒定格」几乎一定要变速或裁剪，
而变速会把鼓点的瞬态抹掉。

所以这里用 numpy 直接写一条 160 BPM 的极简电子时装秀节拍：
底鼓 / 拍手 / 16 分踩镲 / 次低音 / 和弦 stab / 噪声 riser，
再叠上 9 个剪点的快门声和 4 个重音 impact。
所有事件都落在采样级精确的网格上（`at = bar*1.5 + beat*0.375`），
所以「卡点」不是剪出来的，是算出来的。

用法::

    python scripts/fashion_lookbook_audio.py            # → work/edit/oh_music.wav
    python scripts/fashion_lookbook_audio.py --stems    # 额外导出分轨，方便调平衡
"""

from __future__ import annotations

import argparse
import wave
from pathlib import Path

import numpy as np
from scipy import signal

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "work" / "edit" / "oh_music.wav"

SR = 48000
BPM = 160
BEAT = 60.0 / BPM          # 0.375s
BAR = 4 * BEAT             # 1.5s
BARS = 10
DUR = BARS * BAR           # 15.000s
N = int(round(DUR * SR))   # 720000

#: 全片剪点（秒）：0.0 起每 1.5 秒一刀，15.0 收尾。
CUTS = [round(i * BAR, 4) for i in range(BARS + 1)]

#: 最后一拍的定格点。
FREEZE = round(9 * BAR + 3 * BEAT, 4)   # 14.625s

RNG = np.random.default_rng(20261126)


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------


def midi(note: int) -> float:
    """MIDI 音高 → 频率。"""
    return 440.0 * 2.0 ** ((note - 69) / 12.0)


def tvec(n: int) -> np.ndarray:
    return np.arange(n, dtype=np.float64) / SR


def lp(x: np.ndarray, fc: float, order: int = 2) -> np.ndarray:
    b, a = signal.butter(order, min(fc / (SR / 2), 0.99), btype="low")
    return signal.lfilter(b, a, x)


def hp(x: np.ndarray, fc: float, order: int = 2) -> np.ndarray:
    b, a = signal.butter(order, max(fc / (SR / 2), 1e-4), btype="high")
    return signal.lfilter(b, a, x)


def bp(x: np.ndarray, lo: float, hi: float, order: int = 2) -> np.ndarray:
    b, a = signal.butter(
        order, [max(lo / (SR / 2), 1e-4), min(hi / (SR / 2), 0.99)], btype="band"
    )
    return signal.lfilter(b, a, x)


def noise(n: int) -> np.ndarray:
    return RNG.standard_normal(n)


def _biquad(x: np.ndarray, b: list[float], a: list[float]) -> np.ndarray:
    b = np.asarray(b, dtype=np.float64) / a[0]
    a = np.asarray(a, dtype=np.float64) / a[0]
    return signal.lfilter(b, a, x)


def peaking(x: np.ndarray, fc: float, gain_db: float, q: float = 1.0) -> np.ndarray:
    """参数均衡：在 fc 上做 gain_db 的钟形提升/衰减（RBJ cookbook）。"""
    A = 10.0 ** (gain_db / 40.0)
    w = 2 * np.pi * fc / SR
    alpha = np.sin(w) / (2 * q)
    return _biquad(
        x,
        [1 + alpha * A, -2 * np.cos(w), 1 - alpha * A],
        [1 + alpha / A, -2 * np.cos(w), 1 - alpha / A],
    )


def lowshelf(x: np.ndarray, fc: float, gain_db: float) -> np.ndarray:
    """低架：把 fc 以下的整体抬/压。"""
    A = 10.0 ** (gain_db / 40.0)
    w = 2 * np.pi * fc / SR
    cw, sw = np.cos(w), np.sin(w)
    alpha = sw / 2 * np.sqrt(2.0)
    sq = 2 * np.sqrt(A) * alpha
    return _biquad(
        x,
        [A * ((A + 1) - (A - 1) * cw + sq),
         2 * A * ((A - 1) - (A + 1) * cw),
         A * ((A + 1) - (A - 1) * cw - sq)],
        [(A + 1) + (A - 1) * cw + sq,
         -2 * ((A - 1) + (A + 1) * cw),
         (A + 1) + (A - 1) * cw - sq],
    )


def highshelf(x: np.ndarray, fc: float, gain_db: float) -> np.ndarray:
    """高架：把 fc 以上的整体抬/压。"""
    A = 10.0 ** (gain_db / 40.0)
    w = 2 * np.pi * fc / SR
    cw, sw = np.cos(w), np.sin(w)
    alpha = sw / 2 * np.sqrt(2.0)
    sq = 2 * np.sqrt(A) * alpha
    return _biquad(
        x,
        [A * ((A + 1) + (A - 1) * cw + sq),
         -2 * A * ((A - 1) + (A + 1) * cw),
         A * ((A + 1) + (A - 1) * cw - sq)],
        [(A + 1) - (A - 1) * cw + sq,
         2 * ((A - 1) - (A + 1) * cw),
         (A + 1) - (A - 1) * cw - sq],
    )


def sweep(f0: float, f1: float, n: int, curve: float = 1.0) -> np.ndarray:
    """频率从 f0 扫到 f1 的正弦（相位连续）。"""
    t = tvec(n)
    k = (t / max(t[-1], 1e-9)) ** curve
    freq = f0 + (f1 - f0) * k
    return np.sin(2 * np.pi * np.cumsum(freq) / SR)


def env(n: int, attack: float, decay: float, curve: float = 4.0) -> np.ndarray:
    """快起慢落包络：attack 秒线性上升，之后指数衰减。"""
    t = tvec(n)
    rise = np.clip(t / max(attack, 1e-6), 0, 1)
    fall = np.exp(-np.maximum(t - attack, 0) / max(decay, 1e-6))
    return rise * fall ** (1.0 / curve) if curve != 1.0 else rise * fall


def saw(freq: float, n: int, detune: float = 0.0) -> np.ndarray:
    t = tvec(n)
    phase = (freq + detune) * t
    return 2.0 * (phase - np.floor(phase + 0.5))


def stereo(x: np.ndarray, pan: float = 0.0) -> np.ndarray:
    """等功率声像：pan=−1 全左，+1 全右。"""
    angle = (pan + 1.0) * np.pi / 4.0
    return np.stack([x * np.cos(angle), x * np.sin(angle)], axis=1)


def place(bus: np.ndarray, sig: np.ndarray, at: float, pan: float = 0.0,
          gain: float = 1.0) -> None:
    """把一段单声道信号按时间/声像/增益叠加进立体声总线。

    ``at`` 可以是负数（剪点前的 whoosh）：超出开头的部分直接丢掉。
    """
    piece = stereo(np.asarray(sig, dtype=np.float64), pan) * gain
    i = int(round(at * SR))
    if i < 0:
        piece = piece[-i:]
        i = 0
    if i >= bus.shape[0] or piece.shape[0] == 0:
        return
    j = min(bus.shape[0], i + piece.shape[0])
    bus[i:j] += piece[: j - i]


# --------------------------------------------------------------------------
# 乐器
# --------------------------------------------------------------------------


def kick(punch: float = 1.0) -> np.ndarray:
    n = int(0.52 * SR)
    body = sweep(150.0, 46.0, n, curve=0.35) * env(n, 0.002, 0.085, 3.0)
    click = hp(noise(n), 1800) * env(n, 0.0005, 0.004, 6.0) * 0.5
    out = np.tanh((body + click) * 1.6) * 0.62
    return out * punch


def clap() -> np.ndarray:
    n = int(0.42 * SR)
    out = np.zeros(n)
    for offset, amp in ((0.0, 0.7), (0.011, 0.9), (0.023, 1.0)):
        i = int(offset * SR)
        burst = bp(noise(n - i), 900, 4200) * env(n - i, 0.0005, 0.012, 3.0)
        out[i:] += burst * amp
    # 房间尾巴
    tail = bp(noise(n), 900, 5000) * env(n, 0.004, 0.09, 2.5) * 0.35
    return np.tanh((out + tail) * 1.3) * 0.62


def hat(open_: bool = False, bright: float = 1.0) -> np.ndarray:
    decay = 0.12 if open_ else 0.028
    n = int((0.18 if open_ else 0.06) * SR)
    tick = hp(noise(n), 7600, 3) * env(n, 0.0004, decay, 2.5)
    metal = hp(saw(6100 * bright, n) * env(n, 0.0004, decay * 0.6), 5000) * 0.08
    return (tick + metal) * 0.30


def bass_note(freq: float, dur: float, accent: float = 1.0) -> np.ndarray:
    n = int(dur * SR)
    sub = np.sin(2 * np.pi * freq * tvec(n))
    grit = saw(freq * 2.0, n) * 0.35 + saw(freq * 2.0, n, detune=0.7) * 0.2
    body = lp(sub + grit, 210.0, 4)
    return body * env(n, 0.006, dur * 0.55, 2.0) * 0.55 * accent


def pad(chord: list[float], dur: float) -> np.ndarray:
    n = int(dur * SR)
    out = np.zeros(n)
    for f in chord:
        out += saw(f, n) * 0.5 + saw(f, n, detune=1.3) * 0.5
        out += saw(f * 0.5, n) * 0.25
    out = lp(out, 1500.0, 2)
    envl = np.minimum(tvec(n) / 0.35, 1.0) * np.minimum((dur - tvec(n)) / 0.5, 1.0)
    return out * np.clip(envl, 0, 1) * 0.22


def stab(chord: list[float]) -> np.ndarray:
    n = int(0.34 * SR)
    out = np.zeros(n)
    for f in chord:
        out += saw(f * 2.0, n) + saw(f * 2.0, n, detune=2.2)
    out = lp(out, 4200.0, 2)
    out = out * env(n, 0.003, 0.10, 2.2)
    return np.tanh(out * 0.5) * 0.36


def impact(deep: float = 1.0) -> np.ndarray:
    n = int(1.5 * SR)
    boom = sweep(90.0, 34.0, n, curve=0.5) * env(n, 0.004, 0.45, 2.2)
    air = lp(noise(n), 900) * env(n, 0.002, 0.20, 2.5) * 0.5
    return np.tanh((boom + air) * 1.4) * 0.7 * deep


def riser(dur: float) -> np.ndarray:
    n = int(dur * SR)
    t = tvec(n)
    sweep_noise = hp(noise(n), 400) * (t / dur) ** 2.2
    tone = sweep(220.0, 1400.0, n, curve=1.6) * (t / dur) ** 2.0 * 0.35
    return (sweep_noise * 0.55 + tone) * 0.35


def shutter() -> np.ndarray:
    n = int(0.09 * SR)
    click = bp(noise(n), 2400, 7000) * env(n, 0.0004, 0.010, 2.0)
    tick = bp(noise(n), 900, 1800) * env(n, 0.0004, 0.004, 3.0) * 0.5
    return np.tanh((click + tick) * 2.2) * 0.5


def whoosh() -> np.ndarray:
    n = int(0.22 * SR)
    return bp(noise(n), 700, 6500) * env(n, 0.02, 0.05, 2.0) * 0.28


def heel() -> np.ndarray:
    n = int(0.16 * SR)
    click = bp(noise(n), 700, 2600) * env(n, 0.0004, 0.018, 2.5)
    thud = np.sin(2 * np.pi * 120 * tvec(n)) * env(n, 0.001, 0.035, 2.0) * 0.5
    return (click + thud) * 0.45


def room_ir(seconds: float = 0.85, decay: float = 0.26,
            cutoff: float = 7000.0) -> np.ndarray:
    n = int(seconds * SR)
    ir = noise(n) * np.exp(-tvec(n) / decay)
    ir = lp(ir, cutoff, 1)
    ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
    return ir


# --------------------------------------------------------------------------
# 编曲
# --------------------------------------------------------------------------

#: 每小节的和弦根音与三音和弦（A 小调）。
ROOTS = [45, 45, 45, 41, 41, 36, 36, 43, 45, 45]      # A1 A1 A1 F1 F1 C2 C2 G1 A1 A1
CHORDS = [
    [220.0, 261.63, 329.63],   # Am
    [220.0, 261.63, 329.63],
    [220.0, 261.63, 329.63],
    [174.61, 220.0, 261.63],   # F
    [174.61, 220.0, 261.63],
    [261.63, 329.63, 392.0],   # C
    [261.63, 329.63, 392.0],   # C
    [196.0, 246.94, 293.66],   # G
    [220.0, 261.63, 329.63],   # Am
    [220.0, 261.63, 329.63],
]


def build(stems: bool = False) -> dict[str, np.ndarray]:
    drums = np.zeros((N, 2))
    bass = np.zeros((N, 2))
    music = np.zeros((N, 2))
    fx = np.zeros((N, 2))
    send = np.zeros((N, 2))   # 混响送出

    for bar in range(BARS):
        start = bar * BAR
        root = midi(ROOTS[bar])
        chord = CHORDS[bar]

        # ---- 底鼓 ----
        if bar == 0:
            for beat in (0, 2):
                place(drums, kick(0.55), start + beat * BEAT)
        elif bar == 9:
            place(drums, kick(1.0), start)
        elif bar == 8:
            for step in range(8):                       # 8 分连踩：加速
                place(drums, kick(0.9 if step % 2 == 0 else 0.6),
                      start + step * BEAT / 2)
        else:
            for beat in (0, 1, 2, 3):
                place(drums, kick(1.0 if beat in (0, 2) else 0.8),
                      start + beat * BEAT)
            # 小节最后一拍推一个 16 分鬼音，把重音顶到剪点上
            place(drums, kick(0.45), start + 3.75 * BEAT)

        # ---- 拍手 ----
        if 1 <= bar <= 8:
            for beat in (1, 3):
                place(drums, clap(), start + beat * BEAT, pan=0.06)
                place(send, clap() * 0.35, start + beat * BEAT)
        if bar == 3:
            place(drums, clap() * 0.5, start + 2.75 * BEAT, pan=-0.1)

        # ---- 踩镲 ----
        if bar >= 1:
            for step in range(16):
                at = start + step * BEAT / 4
                if at >= DUR - 0.02:
                    continue
                acc = 1.0 if step % 4 == 0 else (0.55 if step % 2 == 0 else 0.32)
                place(drums, hat(), at, pan=0.22, gain=acc * 0.34)
            place(drums, hat(open_=True), start + 3.5 * BEAT, pan=0.22, gain=0.28)
        else:
            for beat in (0, 1, 2, 3):
                place(drums, hat(), start + beat * BEAT, pan=0.2, gain=0.18)

        # ---- 低音 ----
        if bar >= 1:
            pattern = [0, 0.75, 1.5, 2.0, 2.75, 3.5] if bar != 8 else \
                      [0, 0.5, 0.75, 1.0, 1.5, 2.0, 2.5, 2.75, 3.0, 3.5, 3.75]
            for k, beat_pos in enumerate(pattern):
                octave = 1.0 if k % 3 else 2.0
                place(bass, bass_note(root * octave, 0.30), start + beat_pos * BEAT,
                      gain=0.75)
        elif bar == 0:
            place(bass, bass_note(root, BAR * 0.9, accent=0.8), start, gain=0.30)

        # ---- 铺底 / 和弦 ----
        place(music, pad(chord, BAR * 0.98), start, gain=0.55)
        place(send, pad(chord, BAR * 0.98) * 0.5, start)

        if 2 <= bar <= 8:
            for beat_pos in (0.75, 1.75):
                place(music, stab(chord), start + beat_pos * BEAT, pan=-0.12,
                      gain=0.55)
                place(send, stab(chord) * 0.4, start + beat_pos * BEAT)

        # ---- 剪点：快门 + whoosh ----
        place(fx, shutter(), start, pan=-0.15, gain=0.5)
        place(fx, whoosh(), start - 0.02, pan=0.1, gain=0.55)

        # ---- 重音 ----
        if bar in (0, 2, 6):
            place(fx, impact(0.55 if bar == 0 else 0.8), start, gain=0.7)
            place(send, impact(0.8) * 0.4, start)

    # ---- 最后两小节：riser + 定格重音 ----
    place(fx, riser(BAR * 1.0), 6 * BAR + BAR * 0.5, gain=0.6)
    place(fx, riser(BAR * 0.8), 8 * BAR + BAR * 0.2, gain=0.7)
    place(fx, impact(1.0), 9 * BAR, gain=1.0)                      # 13.5
    place(music, pad(CHORDS[9], 1.1), 9 * BAR, gain=1.0)
    place(fx, impact(0.9), FREEZE, gain=0.85)                      # 14.625 最后一拍
    place(drums, kick(1.0), FREEZE)
    place(drums, clap(), FREEZE, pan=0.0)

    # ---- 低频噪声底（磁带感），只在整段铺一层 ----
    hiss = lp(noise(N), 9000) * 0.0006
    music += stereo(hiss, 0.0)

    # ---- 侧链：底鼓压低音与铺底 ----
    kick_env = np.max(np.abs(drums), axis=1)
    win = int(0.09 * SR)
    kernel = np.ones(win) / win
    kick_env = np.convolve(kick_env, kernel, mode="same")
    duck = 1.0 - 0.42 * np.clip(kick_env / (kick_env.max() + 1e-9) * 3.0, 0, 1)
    bass *= duck[:, None]
    music *= duck[:, None] ** 0.6

    # ---- 混响 ----
    ir = room_ir()
    wet = np.stack([
        signal.fftconvolve(send[:, c], ir)[:N] for c in range(2)
    ], axis=1) * 0.9
    fx += wet * 0.5

    # ---- 总线 ----
    mix = (
        drums * 1.00
        + bass * 0.72
        + music * 0.80
        + fx * 0.75
    )

    # 母带：高通 + 空气感 + 软饱和
    mix = np.stack([hp(mix[:, 0], 32.0), hp(mix[:, 1], 32.0)], axis=1)
    air = np.stack([hp(mix[:, c], 7000.0) * 0.12 for c in range(2)], axis=1)
    mix = mix + air
    # 母带 EQ：压一点超低、补人体感与存在感、收一点齿音
    for c in range(2):
        mix[:, c] = lowshelf(mix[:, c], 120.0, -3.0)
        mix[:, c] = peaking(mix[:, c], 350.0, 2.0, 0.9)
        mix[:, c] = peaking(mix[:, c], 900.0, 1.0, 1.0)
        mix[:, c] = peaking(mix[:, c], 2600.0, -2.5, 0.9)
        mix[:, c] = highshelf(mix[:, c], 10000.0, -1.5)
    mix = np.tanh(mix * 1.12) * 0.92

    # 精确 15.000s：尾巴在 15.0 处自然收干净
    end = int(round(DUR * SR))
    mix = mix[:end]
    fade = int(0.05 * SR)
    mix[-fade:] *= np.linspace(1, 0, fade)[:, None]

    peak = float(np.max(np.abs(mix)))
    if peak > 0.89:
        mix *= 0.89 / peak

    out = {
        "mix": mix,
        "drums": drums[:end],
        "bass": bass[:end],
        "music": music[:end],
        "fx": fx[:end],
    }
    return out if stems else {"mix": mix}


def write_wav(path: Path, data: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(data, -1.0, 1.0) * 32767.0).astype(np.int16)
    handle = wave.open(str(path), "wb")
    handle.setnchannels(2)
    handle.setsampwidth(2)
    handle.setframerate(SR)
    handle.writeframes(pcm.tobytes())
    handle.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ONE HIT 配乐合成")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--stems", action="store_true", help="额外导出分轨")
    args = parser.parse_args(argv)

    stems = build(stems=args.stems)
    write_wav(args.out, stems["mix"])
    peak = float(np.max(np.abs(stems["mix"])))
    rms = float(np.sqrt(np.mean(stems["mix"] ** 2)))
    print(f"WROTE {args.out}  {stems['mix'].shape[0] / SR:.3f}s  "
          f"peak {peak:.3f}  rms {20 * np.log10(rms + 1e-9):.1f} dBFS")
    if args.stems:
        for name, data in stems.items():
            if name == "mix":
                continue
            path = args.out.with_name(f"{args.out.stem}_{name}.wav")
            write_wav(path, data)
            print(f"  stem {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
