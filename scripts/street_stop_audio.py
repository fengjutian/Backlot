"""《止まった一秒》25 秒声音设计：日系俏皮电子配乐 + 手工 Foley。

输出 48 kHz 立体声 WAV：
    work/street/audio/music.wav   纯配乐（无人声）
    work/street/audio/sfx.wav     纯音效 / 环境
    work/street/audio/mix.wav     成片音轨（25.000s）

时间轴按导演提示词写死：
    08.5s 怀表咔哒，环境与配乐骤停
    18.2s 帆布鞋踩扁塑料瓶，配乐切双倍速
    21.5s 环境恢复，配乐回到主题
"""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

SR = 48_000
DUR = 25.0
N = int(SR * DUR)
OUT = Path("work/street/audio")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def midi(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


def t_axis(dur: float) -> np.ndarray:
    return np.arange(int(dur * SR), dtype=np.float64) / SR


def env_ad(n: int, attack: float, decay: float, curve: float = 2.0) -> np.ndarray:
    a = max(1, int(attack * SR))
    d = max(1, n - a)
    e = np.ones(n)
    e[:a] = np.linspace(0.0, 1.0, a) ** 0.6
    e[a:] = np.exp(-np.linspace(0.0, 1.0, d) * curve * 5.0 * (0.2 / max(decay, 0.02)))
    return e


def lowpass(x: np.ndarray, cutoff: float, order: int = 2) -> np.ndarray:
    if len(x) == 0:
        return x
    f = np.fft.rfftfreq(len(x), 1 / SR)
    h = 1.0 / np.sqrt(1.0 + (f / max(cutoff, 20.0)) ** (2 * order))
    return np.fft.irfft(np.fft.rfft(x) * h, n=len(x))


def highpass(x: np.ndarray, cutoff: float, order: int = 2) -> np.ndarray:
    if len(x) == 0:
        return x
    f = np.fft.rfftfreq(len(x), 1 / SR)
    h = 1.0 / np.sqrt(1.0 + (max(cutoff, 20.0) / np.maximum(f, 1e-9)) ** (2 * order))
    return np.fft.irfft(np.fft.rfft(x) * h, n=len(x))


def bandpass(x: np.ndarray, lo: float, hi: float, order: int = 2) -> np.ndarray:
    return lowpass(highpass(x, lo, order), hi, order)


def noise(dur: float, rng: np.random.Generator) -> np.ndarray:
    return rng.standard_normal(int(dur * SR))


def pan_gains(pan: float) -> tuple[float, float]:
    pan = float(np.clip(pan, -1.0, 1.0))
    ang = (pan + 1.0) * math.pi / 4.0
    return math.cos(ang), math.sin(ang)


def add(buf: np.ndarray, start: float, sig: np.ndarray, pan: float = 0.0, gain: float = 1.0) -> None:
    i = int(start * SR)
    if i >= buf.shape[1] or i + len(sig) <= 0:
        return
    if i < 0:
        sig = sig[-i:]
        i = 0
    n = min(len(sig), buf.shape[1] - i)
    gl, gr = pan_gains(pan)
    buf[0, i:i + n] += sig[:n] * gain * gl
    buf[1, i:i + n] += sig[:n] * gain * gr


# ---------------------------------------------------------------------------
# 乐器
# ---------------------------------------------------------------------------


def kick(dur: float = 0.45, punch: float = 1.0) -> np.ndarray:
    t = t_axis(dur)
    f = 92.0 * np.exp(-t * 22.0) + 42.0
    phase = 2 * np.pi * np.cumsum(f) / SR
    body = np.sin(phase) * np.exp(-t * 7.5)
    click = highpass(noise(dur, np.random.default_rng(1)), 2500) * np.exp(-t * 70) * 0.25
    return (body + click) * punch


def snare(dur: float = 0.26, bright: float = 1.0) -> np.ndarray:
    rng = np.random.default_rng(2)
    t = t_axis(dur)
    n = bandpass(rng.standard_normal(len(t)), 900, 7500) * np.exp(-t * 22)
    tone = np.sin(2 * np.pi * 185 * t) * np.exp(-t * 28) * 0.55
    return (n * 0.65 * bright + tone) * 0.8


def clap(dur: float = 0.2) -> np.ndarray:
    rng = np.random.default_rng(3)
    out = np.zeros(int(dur * SR))
    for i, off in enumerate((0.0, 0.011, 0.023, 0.034)):
        t = t_axis(dur - off)
        burst = bandpass(rng.standard_normal(len(t)), 1100, 4500) * np.exp(-t * 55) * (0.8 - i * 0.12)
        out[int(off * SR):int(off * SR) + len(burst)] += burst
    return out


def hat(dur: float = 0.06, open_: bool = False) -> np.ndarray:
    rng = np.random.default_rng(4)
    t = t_axis(dur)
    return highpass(rng.standard_normal(len(t)), 7000, 4) * np.exp(-t * (18 if open_ else 70)) * 0.32


def bass_note(freq: float, dur: float, amp: float = 0.42) -> np.ndarray:
    t = t_axis(dur)
    e = env_ad(len(t), 0.006, 0.18, 3.0)
    saw = 2 * ((t * freq) % 1.0) - 1
    sub = np.sin(2 * np.pi * freq * t)
    tone = lowpass(saw, 420, 2) * 0.45 + sub * 0.9
    return tone * e * amp


def pluck(freq: float, dur: float = 0.32, amp: float = 0.22, bright: float = 1.0) -> np.ndarray:
    t = t_axis(dur)
    out = np.zeros(len(t))
    for k in range(1, 8):
        det = 1.0 + (k - 1) * 0.0007
        decay = 5.5 + k * 2.8
        out += (np.sin(2 * np.pi * freq * k * det * t + k * 0.7) / (k ** 0.85)) * np.exp(-t * decay)
    e = np.exp(-t * 3.0)
    return out * e * amp * (0.6 + 0.4 * bright)


def marimba(freq: float, dur: float = 0.5, amp: float = 0.25) -> np.ndarray:
    t = t_axis(dur)
    y = (
        np.sin(2 * np.pi * freq * t) * np.exp(-t * 7.0)
        + 0.35 * np.sin(2 * np.pi * freq * 3.98 * t) * np.exp(-t * 12.0)
        + 0.12 * np.sin(2 * np.pi * freq * 9.8 * t) * np.exp(-t * 20.0)
    )
    return y * amp


def music_box(freq: float, dur: float = 1.2, amp: float = 0.18) -> np.ndarray:
    t = t_axis(dur)
    y = (
        np.sin(2 * np.pi * freq * t) * np.exp(-t * 3.2)
        + 0.4 * np.sin(2 * np.pi * freq * 2.01 * t) * np.exp(-t * 5.0)
        + 0.2 * np.sin(2 * np.pi * freq * 4.03 * t) * np.exp(-t * 8.0)
    )
    return y * amp


def pad(freqs: list[float], dur: float, amp: float = 0.10) -> np.ndarray:
    t = t_axis(dur)
    out = np.zeros(len(t))
    for f in freqs:
        for det in (-0.004, 0.0, 0.004):
            ff = f * (1 + det)
            out += (2 * ((t * ff) % 1.0) - 1) / len(freqs) / 3
    out = lowpass(out, 1300, 2)
    e = np.minimum(1.0, t / 0.35) * np.exp(-np.maximum(0.0, t - dur + 0.25) * 8)
    return out * e * amp


def tick(freq: float = 3200, dur: float = 0.035, amp: float = 0.25) -> np.ndarray:
    t = t_axis(dur)
    return (np.sin(2 * np.pi * freq * t) * np.exp(-t * 150) + 0.3 * noise(dur, np.random.default_rng(5)) * np.exp(-t * 300)) * amp


def watch_click(amp: float = 0.55) -> np.ndarray:
    out = np.zeros(int(0.12 * SR))
    for off, f, a in ((0.0, 4800, 0.7), (0.018, 2600, 1.0), (0.055, 3900, 0.5)):
        s = tick(f, 0.05, a)
        i = int(off * SR)
        out[i:i + len(s)] += s
    return out * amp


def water_pour(dur: float = 0.9, amp: float = 0.18) -> np.ndarray:
    rng = np.random.default_rng(6)
    t = t_axis(dur)
    n = bandpass(rng.standard_normal(len(t)), 900, 6500)
    mod = 0.55 + 0.45 * np.sin(2 * np.pi * 11 * t + 1.2) * np.sin(2 * np.pi * 3.1 * t)
    e = np.minimum(1.0, t / 0.08) * np.minimum(1.0, (dur - t) / 0.18)
    return n * mod * e * amp


def plastic_creak(dur: float = 0.22, amp: float = 0.25) -> np.ndarray:
    rng = np.random.default_rng(7)
    t = t_axis(dur)
    n = bandpass(rng.standard_normal(len(t)), 700, 4200)
    # 一串细小的粘滑脉冲
    mod = np.zeros(len(t))
    for k in range(7):
        c = 0.012 + k * 0.028
        mod += np.exp(-np.abs(t - c) * 260)
    return n * mod * amp


def crunch(dur: float = 0.42, amp: float = 0.9) -> np.ndarray:
    rng = np.random.default_rng(8)
    t = t_axis(dur)
    out = np.zeros(len(t))
    for k in range(10):
        c = 0.01 + k * 0.026
        burst = bandpass(rng.standard_normal(len(t)), 500 + k * 160, 3200 + k * 300)
        out += burst * np.exp(-np.abs(t - c) * 120) * (1.0 - k * 0.055)
    thud = np.sin(2 * np.pi * (80 * np.exp(-t * 18) + 38) * t) * np.exp(-t * 14) * 0.8
    return (out * 0.7 + thud) * amp


def bottle_clatter(dur: float = 0.5, amp: float = 0.45) -> np.ndarray:
    rng = np.random.default_rng(9)
    t = t_axis(dur)
    out = np.zeros(len(t))
    for k, off in enumerate((0.0, 0.09, 0.18, 0.29)):
        s = tick(1800 + k * 300, 0.08, 0.5) + bandpass(rng.standard_normal(int(0.08 * SR)), 800, 5000) * np.exp(-np.abs(t_axis(0.08)) * 90) * 0.25
        i = int(off * SR)
        out[i:i + len(s)] += s[:len(out) - i]
    return out * amp


def whoosh(dur: float = 0.6, amp: float = 0.25) -> np.ndarray:
    rng = np.random.default_rng(10)
    t = t_axis(dur)
    n = rng.standard_normal(len(t))
    # 用多个带通拼出扫频感
    out = np.zeros(len(t))
    for k in range(8):
        c = 300 * (2.2 ** k)
        out += bandpass(n, c * 0.7, c * 1.4) * np.exp(-np.abs(t - (0.05 + k * 0.065)) * 9)
    return out * amp


def record_scratch(dur: float = 0.45, amp: float = 0.35) -> np.ndarray:
    rng = np.random.default_rng(11)
    t = t_axis(dur)
    n = bandpass(rng.standard_normal(len(t)), 300, 6000)
    mod = (0.5 + 0.5 * np.sign(np.sin(2 * np.pi * 13 * t))) * np.exp(-t * 5)
    return n * mod * amp


def sub_drop(dur: float = 1.4, amp: float = 0.5) -> np.ndarray:
    t = t_axis(dur)
    f = 65 * np.exp(-t * 2.0) + 27
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 2.2) * amp


def ring(dur: float = 4.0, freq: float = 6200, amp: float = 0.035) -> np.ndarray:
    t = t_axis(dur)
    return np.sin(2 * np.pi * freq * t) * np.exp(-t * 0.55) * amp


def boing(dur: float = 0.55, amp: float = 0.4) -> np.ndarray:
    t = t_axis(dur)
    f = 180 + 520 * (1 - np.exp(-t * 8)) + 40 * np.sin(2 * np.pi * 9 * t)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 3.5) * amp


def ambience(dur: float = 25.0, amp: float = 0.05) -> np.ndarray:
    rng = np.random.default_rng(12)
    t = t_axis(dur)
    n = rng.standard_normal(len(t))
    city = lowpass(n, 500, 2) * 0.55
    air = bandpass(n, 250, 1800) * 0.25
    mod = 0.75 + 0.25 * np.sin(2 * np.pi * 0.13 * t + 0.4)
    return (city + air) * mod * amp


def reverb_ir(dur: float = 0.9, decay: float = 4.0) -> np.ndarray:
    rng = np.random.default_rng(13)
    t = t_axis(dur)
    ir = rng.standard_normal(len(t)) * np.exp(-t * decay)
    ir[: int(0.01 * SR)] *= np.linspace(0, 1, int(0.01 * SR))
    return ir / np.sqrt(np.sum(ir ** 2))


def convolve(x: np.ndarray, ir: np.ndarray) -> np.ndarray:
    n = len(x) + len(ir) - 1
    y = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(ir, n), n)
    return y[: len(x)]


# ---------------------------------------------------------------------------
# 编曲
# ---------------------------------------------------------------------------


def chord_notes(root_midi: int, kind: str) -> list[float]:
    if kind == "m9":
        return [midi(root_midi), midi(root_midi + 3), midi(root_midi + 7), midi(root_midi + 10), midi(root_midi + 14)]
    if kind == "maj9":
        return [midi(root_midi), midi(root_midi + 4), midi(root_midi + 7), midi(root_midi + 11), midi(root_midi + 14)]
    if kind == "7":
        return [midi(root_midi), midi(root_midi + 4), midi(root_midi + 7), midi(root_midi + 10)]
    if kind == "sus":
        return [midi(root_midi), midi(root_midi + 5), midi(root_midi + 7), midi(root_midi + 10)]
    return [midi(root_midi), midi(root_midi + 3), midi(root_midi + 7)]


def compose_music() -> np.ndarray:
    rng = np.random.default_rng(100)
    buf = np.zeros((2, N))

    # ---- 主题段 0.0-8.5：轻快、洗脑、带走路感 ----
    bars = [
        (0.0, 57, "m9"), (2.0, 50, "m9"), (4.0, 53, "maj9"), (6.0, 52, "sus"),
    ]
    for start, root, kind in bars:
        notes = chord_notes(root, kind)
        for beat in range(4):
            bt = start + beat * 0.5
            add(buf, bt, kick(0.42, 0.9), 0.0, 0.55 if beat in (0, 2) else 0.32)
            if beat in (1, 3):
                add(buf, bt, snare(0.24, 1.0), 0.0, 0.30)
            add(buf, bt, hat(0.055, open_=beat == 3), 0.22, 0.22)
            add(buf, bt + 0.25, hat(0.045), -0.25, 0.16)
        # bass: root on 1, fifth on 2&, octave on 4
        for bt, note, amp in (
            (0.0, notes[0], 0.44), (0.75, notes[2], 0.32), (1.5, notes[0] * 1.5, 0.28),
            (2.0, notes[0], 0.44), (2.75, notes[2], 0.32), (3.5, notes[1], 0.26),
        ):
            add(buf, start + bt, bass_note(note / 2, 0.32, amp), -0.05, 0.9)
        # pad
        add(buf, start, pad(notes, 2.0, 0.10), 0.0, 0.8)
        # pluck arpeggio 16ths (two bars)
        arp = [notes[0], notes[2], notes[1], notes[3], notes[2], notes[4 % len(notes)], notes[3], notes[1]]
        for i in range(16):
            bt = start + i * 0.125
            add(buf, bt, pluck(arp[i % len(arp)] * 2, 0.18, 0.16, 0.9), 0.28 if i % 2 else -0.28, 0.8)

    # 主题旋律：A 小调五声，第 2 小节进入
    melody = [
        (2.0, 69, 0.25), (2.25, 72, 0.25), (2.5, 76, 0.5), (3.25, 74, 0.25), (3.5, 72, 0.5),
        (4.0, 69, 0.25), (4.25, 71, 0.25), (4.5, 74, 0.5), (5.25, 72, 0.25), (5.5, 69, 0.75),
        (6.0, 67, 0.25), (6.25, 69, 0.25), (6.5, 72, 0.5), (7.25, 71, 0.25), (7.5, 69, 0.75),
    ]
    for bt, note, dur in melody:
        add(buf, bt, marimba(midi(note), dur + 0.25, 0.22), 0.12, 1.0)

    # 6.5-8.5：加密的军鼓滚奏 + 上行铺底
    for i in range(16):
        bt = 6.5 + i * 0.125
        add(buf, bt, snare(0.12, 0.8), -0.1 + 0.2 * (i % 2), 0.10 + i * 0.012)
    add(buf, 6.5, pad(chord_notes(57, "m9"), 2.0, 0.13), 0.0, 1.0)
    add(buf, 7.3, whoosh(0.7, 0.18), 0.0, 1.0)

    # ---- 冻结 8.5-9.6：全停，只留一点机械余响 ----
    # 这里故意什么都不写；mix 阶段会硬切。

    # ---- 9.6-13.5：偷感小段落，半速、拨弦、时钟 ----
    sneaky = [(9.6, 45, "m7"), (11.1, 50, "m7"), (12.6, 53, "maj9")]
    for start, root, kind in sneaky:
        notes = chord_notes(root, kind)
        add(buf, start, pad(notes, 1.5, 0.07), 0.0, 0.8)
        for i, bt in enumerate((0.0, 0.75, 1.0, 1.75)):
            add(buf, start + bt, bass_note(notes[0] / 2, 0.22, 0.34), -0.1, 0.9)
        for i in range(8):
            add(buf, start + i * 0.1875, pluck(notes[(i + 2) % len(notes)] * 2, 0.14, 0.12, 0.7), 0.3, 0.8)
        for bt in (0.5, 1.0, 1.5):
            add(buf, start + bt, tick(2600, 0.03, 0.18), -0.35, 1.0)

    # 11.5 与 12.5 两刀：加短促的“咔”
    for bt in (11.5, 12.5):
        add(buf, bt - 0.02, tick(1800, 0.04, 0.4), 0.0, 1.0)
        add(buf, bt, snare(0.16, 1.0), 0.0, 0.22)

    # ---- 13.5-18.2：推进，四拍底鼓，低音固定音型 ----
    drive = [(13.5, 45, "m7"), (15.0, 50, "m7"), (16.5, 53, "maj9"), (17.5, 52, "sus")]
    for start, root, kind in drive:
        notes = chord_notes(root, kind)
        end = min(18.2, start + 1.5)
        bt = start
        while bt < end - 0.01:
            add(buf, bt, kick(0.4, 1.0), 0.0, 0.5)
            add(buf, bt + 0.25, hat(0.04), 0.2, 0.2)
            if abs((bt - start) % 1.0) < 0.01:
                add(buf, bt, snare(0.18, 0.9), 0.0, 0.26)
            bt += 0.5
        add(buf, start, pad(notes, end - start, 0.10), 0.0, 0.9)
        for i in range(int((end - start) / 0.125)):
            add(buf, start + i * 0.125, bass_note(notes[0] / 2 if i % 4 else notes[0] / 4, 0.11, 0.26), -0.05, 0.9)

    for i in range(12):
        add(buf, 16.9 + i * 0.1, snare(0.1, 1.0), 0.2, 0.08 + i * 0.015)

    # ---- 18.2-21.5：踩瓶后的双倍速欢快段 ----
    happy = [(18.2, 48, "maj9"), (19.0, 55, "7"), (19.8, 57, "m9"), (20.6, 52, "sus")]
    for start, root, kind in happy:
        notes = chord_notes(root, kind)
        for beat in range(2):
            for sub in (0.0, 0.25):
                add(buf, start + beat * 0.5 + sub, kick(0.3, 0.8), 0.0, 0.42 if sub else 0.3)
            add(buf, start + beat * 0.5 + 0.25, clap(0.16), 0.0, 0.24)
            for h in (0.0, 0.125):
                add(buf, start + beat * 0.5 + h, hat(0.04), 0.25, 0.18)
        add(buf, start, pad(notes, 0.8, 0.10), 0.0, 0.8)
        for i in range(8):
            add(buf, start + i * 0.1, bass_note(notes[0] * (2 if i % 4 == 3 else 0.5), 0.09, 0.3), 0.0, 0.9)
        for i in range(8):
            add(buf, start + i * 0.1, marimba(notes[(i + 1) % len(notes)] * 2, 0.22, 0.16), 0.2, 0.9)
    # 欢快段末尾的“提问”上行
    for i, note in enumerate((72, 74, 76, 79)):
        add(buf, 21.15 + i * 0.08, marimba(midi(note), 0.25, 0.2), 0.1, 1.0)

    # ---- 21.5-25：时间恢复，困惑的小音乐盒 ----
    add(buf, 21.5, record_scratch(0.45, 0.5), 0.0, 1.0)
    add(buf, 21.6, whoosh(0.5, 0.18), 0.0, 1.0)
    # 疑问动机：A - Bb - E - A（小二度制造荒诞）
    for bt, note, dur in ((22.0, 69, 0.5), (22.45, 70, 0.35), (22.85, 76, 0.35), (23.25, 69, 0.9)):
        add(buf, bt, music_box(midi(note), dur + 0.4, 0.34), -0.05, 1.0)
    add(buf, 23.7, pad(chord_notes(45, "m7"), 1.0, 0.10), 0.0, 0.8)
    add(buf, 24.55, tick(2200, 0.04, 0.3), 0.0, 1.0)

    # 轻微胶底噪声
    vinyl = lowpass(rng.standard_normal(N), 9000) * 0.0018
    buf[0] += vinyl
    buf[1] += np.roll(vinyl, 17)

    # 总线：软削波 + 归一化
    buf = np.tanh(buf * 1.15) * 0.95
    peak = float(np.max(np.abs(buf))) or 1.0
    return buf / peak * 0.90


def compose_sfx() -> np.ndarray:
    rng = np.random.default_rng(200)
    buf = np.zeros((2, N))

    # 环境底噪（8.5-9.6 会被硬切，21.5 恢复）
    amb = ambience(DUR, 0.06)
    add(buf, 0.0, amb, 0.0, 1.0)

    # 脚步（女主，轻、橡胶底）
    for i, bt in enumerate((0.15, 0.72, 1.31, 1.89, 2.48, 3.06, 3.66, 4.24, 4.84, 5.43, 6.02)):
        step = lowpass(noise(0.12, rng), 380) * np.exp(-t_axis(0.12) * 30) * 0.22
        step += bandpass(noise(0.12, rng), 1800, 5000) * np.exp(-t_axis(0.12) * 60) * 0.05
        add(buf, bt, step, -0.2 if i % 2 else 0.1, 1.0)

    # 1.5s 拧瓶盖：两下塑料齿 + 一声脆响
    add(buf, 1.48, plastic_creak(0.28, 0.30), 0.15, 1.0)
    add(buf, 1.62, tick(1500, 0.04, 0.45), 0.15, 1.0)
    add(buf, 1.66, tick(2600, 0.05, 0.30), 0.15, 1.0)

    # 3.5s 喝水：水声 + 一小口吞咽
    add(buf, 3.45, water_pour(0.55, 0.10), 0.1, 1.0)
    add(buf, 3.62, lowpass(noise(0.18, rng), 700) * np.exp(-t_axis(0.18) * 18) * 0.12, 0.0, 1.0)

    # 5.0s 远处大叔探头：一声很轻的布料摩擦 + 电线嗡鸣
    add(buf, 5.0, bandpass(noise(0.35, rng), 700, 2400) * np.exp(-t_axis(0.35) * 12) * 0.05, -0.35, 1.0)
    add(buf, 5.2, tick(1200, 0.06, 0.05), -0.4, 1.0)

    # 6.5s 切镜：短促的“嗖”
    add(buf, 6.45, whoosh(0.35, 0.08), 0.0, 1.0)

    # 8.3s 怀表：按表冠 -> 咔哒
    add(buf, 8.42, watch_click(0.65), 0.0, 1.0)
    add(buf, 8.42, sub_drop(0.8, 0.24), 0.0, 1.0)

    # 8.5s 冻结：环境硬切，只留高频耳鸣
    add(buf, 8.5, ring(5.0, 6200, 0.05), 0.0, 1.0)
    add(buf, 8.5, ring(4.0, 8800, 0.025), 0.15, 1.0)

    # 9.6s 坏笑：一声很轻的“叮”
    add(buf, 9.6, music_box(midi(88), 0.35, 0.10), 0.2, 1.0)

    # 11.5 / 12.5 快切：钟摆式轻响
    add(buf, 11.5, tick(3000, 0.03, 0.18), -0.3, 1.0)
    add(buf, 12.5, tick(2400, 0.03, 0.18), 0.3, 1.0)

    # 13.5-15.8 大叔逼近：四步，越来越近
    for i, bt in enumerate((13.62, 14.18, 14.74, 15.30, 15.86)):
        step = lowpass(noise(0.15, rng), 300) * np.exp(-t_axis(0.15) * 22) * (0.22 + i * 0.02)
        step += bandpass(noise(0.15, rng), 900, 3000) * np.exp(-t_axis(0.15) * 45) * 0.06
        add(buf, bt, step, 0.0, 1.0)

    # 16.2s 抽瓶：塑料摩擦 + 轻“啵”
    add(buf, 16.45, plastic_creak(0.30, 0.35), 0.2, 1.0)
    add(buf, 16.62, tick(900, 0.05, 0.35), 0.2, 1.0)

    # 17.1s 倒水
    add(buf, 17.08, water_pour(0.75, 0.20), 0.1, 1.0)

    # 17.55s 空瓶落在铁栅格上
    add(buf, 17.52, bottle_clatter(0.55, 0.55), 0.0, 1.0)

    # 18.2s 踩扁：主事件，最响
    add(buf, 18.26, crunch(0.45, 1.0), 0.0, 1.0)
    add(buf, 18.26, kick(0.35, 1.0), 0.0, 0.35)
    add(buf, 18.30, boing(0.45, 0.18), 0.15, 1.0)

    # 18.9-21.1 大叔小跑远去：脚步渐远
    for i, bt in enumerate((19.12, 19.54, 19.96, 20.38, 20.80, 21.10)):
        step = lowpass(noise(0.13, rng), 320) * np.exp(-t_axis(0.13) * 26) * (0.18 - i * 0.022)
        add(buf, bt, step, 0.1 - i * 0.03, 1.0)

    # 21.5s 时间恢复：空气“涌回”
    add(buf, 21.48, whoosh(0.7, 0.16), 0.0, 1.0)

    # 22.0s 女主猛地停步：鞋底蹭地
    add(buf, 21.98, bandpass(noise(0.22, rng), 600, 4200) * np.exp(-t_axis(0.22) * 18) * 0.12, 0.0, 1.0)

    # 22.85s 指间白瓶盖轻响
    add(buf, 22.86, tick(2100, 0.04, 0.22), 0.15, 1.0)

    # 24.2s 远处乌鸦，一声，收尾
    crow_t = t_axis(0.5)
    crow = bandpass(noise(0.5, rng), 600, 1800) * np.exp(-crow_t * 7)
    crow *= (0.5 + 0.5 * np.sin(2 * np.pi * 5 * crow_t))
    add(buf, 24.15, crow * 0.05, -0.5, 1.0)

    peak = float(np.max(np.abs(buf))) or 1.0
    return buf / peak * 0.85


def apply_freeze_gate(sfx: np.ndarray) -> np.ndarray:
    """8.5-9.6 环境硬切；21.5 之后再淡入。"""
    out = sfx.copy()
    i0, i1 = int(8.5 * SR), int(9.6 * SR)
    out[:, i0:i1] *= 0.02
    # 恢复时 80ms 淡入
    n = int(0.08 * SR)
    out[:, i1:i1 + n] *= np.linspace(0.02, 1.0, n)
    return out


def apply_music_gate(music: np.ndarray) -> np.ndarray:
    out = music.copy()
    i0, i1 = int(8.5 * SR), int(9.6 * SR)
    out[:, i0:i1] = 0.0
    # 9.6 恢复时 30ms 淡入
    n = int(0.03 * SR)
    out[:, i1:i1 + n] *= np.linspace(0.0, 1.0, n)
    # 结尾 24.95-25.0 收干净
    n2 = int(0.05 * SR)
    out[:, -n2:] *= np.linspace(1.0, 0.0, n2)
    return out


def duck(music: np.ndarray, sfx: np.ndarray) -> np.ndarray:
    """简单的包络闪避：大音效时音乐让 3-5 dB。"""
    env = np.abs(sfx).max(axis=0)
    # 平滑包络
    k = int(0.12 * SR)
    kernel = np.ones(k) / k
    env = np.convolve(env, kernel, mode="same")
    gain = 1.0 / (1.0 + 2.2 * env)
    return music * gain


def write_wav(path: Path, data: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    x = np.clip(data.T, -1.0, 1.0)
    pcm = (x * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(pcm.tobytes())


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    music = apply_music_gate(compose_music())
    sfx = apply_freeze_gate(compose_sfx())
    # 冻结瞬间的关键音：环境被切掉，但耳鸣与次低频必须留下
    freeze = np.zeros((2, N))
    add(freeze, 8.5, ring(4.5, 6200, 0.035), 0.0, 1.0)
    add(freeze, 8.5, ring(4.0, 8800, 0.018), 0.15, 1.0)
    add(freeze, 8.5, sub_drop(0.55, 0.22), 0.0, 1.0)
    sfx = sfx + freeze
    music = duck(music, sfx)
    mix = music * 0.80 + sfx * 0.95
    peak = float(np.max(np.abs(mix))) or 1.0
    mix = mix / peak * 0.89
    write_wav(OUT / "music.wav", music)
    write_wav(OUT / "sfx.wav", sfx)
    write_wav(OUT / "mix.wav", mix)
    print(f"wrote {OUT}  music/sfx/mix  25.000s @ {SR}Hz")


if __name__ == "__main__":
    main()
