"""《屏幕里的末日》后段 Foley：耳光、跌落、落地、呼吸、办公室底噪。

S12 的原生音轨被静音（要做局部升格），S13/S14 是程序化第一人称，
所以 19.4–25.0s 的声音全部在这里补：
- 19.82s 一次耳光（唯一一次）
- 20.54–21.05s 衣料/鞋底刮过桌沿，随后落到地毯
- 21.05s 低沉落地与一次余震
- 22.0 / 23.3 / 24.2s 三次贴地呼吸
- 全场办公室空调底噪，结尾随闭眼淡出

输出 work/office/audio/sfx.wav（25.000s / 48kHz / 立体声）。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent

SR = 48_000
DUR = 25.0
N = int(SR * DUR)
OUT = ROOT / "work" / "office" / "audio"


def t_axis(dur: float) -> np.ndarray:
    return np.arange(int(dur * SR), dtype=np.float64) / SR


def noise(dur: float, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(int(dur * SR))


def bandpass(x: np.ndarray, lo: float, hi: float, order: int = 2) -> np.ndarray:
    f = np.fft.rfftfreq(len(x), 1 / SR)
    h = 1.0 / np.sqrt(1.0 + (f / max(hi, 20.0)) ** (2 * order))
    h *= 1.0 / np.sqrt(1.0 + (max(lo, 20.0) / np.maximum(f, 1e-9)) ** (2 * order))
    return np.fft.irfft(np.fft.rfft(x) * h, n=len(x))


def lowpass(x: np.ndarray, cutoff: float, order: int = 2) -> np.ndarray:
    f = np.fft.rfftfreq(len(x), 1 / SR)
    h = 1.0 / np.sqrt(1.0 + (f / max(cutoff, 20.0)) ** (2 * order))
    return np.fft.irfft(np.fft.rfft(x) * h, n=len(x))


def pan_gains(pan: float) -> tuple[float, float]:
    ang = (float(np.clip(pan, -1, 1)) + 1.0) * math.pi / 4.0
    return math.cos(ang), math.sin(ang)


def add(buf: np.ndarray, start: float, sig: np.ndarray, pan: float = 0.0, gain: float = 1.0) -> None:
    i = int(start * SR)
    if i >= buf.shape[1] or i + len(sig) <= 0:
        return
    n = min(len(sig), buf.shape[1] - i)
    gl, gr = pan_gains(pan)
    buf[0, i:i + n] += sig[:n] * gain * gl
    buf[1, i:i + n] += sig[:n] * gain * gr


def env_ad(n: int, attack: float, decay: float) -> np.ndarray:
    a = max(1, int(attack * SR))
    d = max(1, n - a)
    e = np.ones(n)
    e[:a] = np.linspace(0, 1, a) ** 0.5
    e[a:] = np.exp(-np.linspace(0, 1, d) * decay)
    return e


def slap() -> np.ndarray:
    """一次手掌接触：高频脆响 + 低频闷击，不做卡通夸张。"""
    dur = 0.22
    t = t_axis(dur)
    crack = bandpass(noise(dur, 11), 1200, 8000) * np.exp(-t * 70) * 0.9
    body = np.sin(2 * np.pi * 150 * t) * np.exp(-t * 38) * 0.55
    thump = np.sin(2 * np.pi * 70 * t) * np.exp(-t * 22) * 0.35
    return (crack + body + thump) * 0.9


def whoosh(dur: float = 0.55, amp: float = 0.40) -> np.ndarray:
    t = t_axis(dur)
    n = bandpass(noise(dur, 12), 200, 3500)
    env = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 1.4
    # 下降时低频变重
    low = lowpass(noise(dur, 13), 350) * 0.5
    return (n * 0.7 + low) * env * amp


def body_hit(dur: float = 0.55, amp: float = 0.85) -> np.ndarray:
    t = t_axis(dur)
    thud = np.sin(2 * np.pi * 48 * t) * np.exp(-t * 14) * 0.8
    cloth = bandpass(noise(dur, 14), 150, 1800) * np.exp(-t * 12) * 0.45
    return (thud + cloth) * amp


def breath(dur: float = 0.75, amp: float = 0.16, seed: int = 15) -> np.ndarray:
    t = t_axis(dur)
    n = bandpass(noise(dur, seed), 250, 2800)
    env = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 1.8
    trem = 0.75 + 0.25 * np.sin(2 * np.pi * 2.3 * t)
    return n * env * trem * amp


def room_tone(dur: float) -> np.ndarray:
    t = t_axis(dur)
    n = lowpass(noise(dur, 16), 1800) * 0.03
    hum = (np.sin(2 * np.pi * 50 * t) * 0.006 + np.sin(2 * np.pi * 100 * t) * 0.004)
    return n + hum


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    buf = np.zeros((2, N))

    # 19.3 之后的办公室底噪（前段由 H3 原生环境声承担）
    add(buf, 19.30, room_tone(5.7), 0.0, 1.0)

    # 耳光：唯一一次（S12 接触插入的第 10 帧 = 20.12s）
    add(buf, 20.12, slap(), 0.12, 1.0)
    add(buf, 20.10, whoosh(0.16, 0.10), -0.2, 1.0)

    # 身体从桌沿滑出：布料/鞋底 + 短 whoosh
    add(buf, 20.44, whoosh(0.55, 0.38), 0.0, 1.0)
    slide = bandpass(noise(0.42, 17), 300, 2600) * env_ad(int(0.42 * SR), 0.03, 10) * 0.18
    add(buf, 20.50, slide, 0.15, 1.0)

    # 落地
    add(buf, 20.96, body_hit(0.60, 0.95), -0.05, 1.0)
    add(buf, 20.97, lowpass(noise(0.25, 18), 500) * np.exp(-t_axis(0.25) * 30) * 0.20, 0.0, 1.0)
    # 一次短暂余震
    add(buf, 21.08, body_hit(0.25, 0.30), 0.08, 1.0)

    # 贴地呼吸
    add(buf, 22.05, breath(0.85, 0.15, 19), 0.0, 1.0)
    add(buf, 23.35, breath(0.80, 0.13, 20), 0.05, 1.0)
    add(buf, 24.15, breath(0.70, 0.10, 21), -0.05, 1.0)

    # 结尾随闭眼淡出（最后 0.8s）
    fade = int(0.8 * SR)
    buf[:, -fade:] *= np.linspace(1.0, 0.0, fade) ** 1.5

    peak = float(np.max(np.abs(buf))) or 1.0
    buf = buf / peak * 0.85
    # 立体声极轻去相关
    buf[1] = np.roll(buf[1], 7)

    import wave
    pcm = (np.clip(buf.T, -1, 1) * 32767.0).astype("<i2")
    with wave.open(str(OUT / "sfx.wav"), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(pcm.tobytes())
    print(f"wrote {OUT / 'sfx.wav'}  25.000s @ {SR}Hz  peak={np.max(np.abs(buf)):.3f}")


if __name__ == "__main__":
    main()
