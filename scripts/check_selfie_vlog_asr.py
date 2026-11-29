#!/usr/bin/env python3
"""用本地 Vosk 中文模型粗核自拍 vlog 的台词 + 语速/停顿统计（离线）。\n\n用法::\n\n    python scripts/check_selfie_vlog_asr.py work/clip/<name>.mp4

统计口径：Vosk 的词级时间戳。中文字/秒按「去掉标点的字数 ÷ 出声总时长」算，
停顿按相邻词之间 > 0.15 s 的间隔算——这两个数比「听着快不快」更能对比两版。
"""

from __future__ import annotations

import json
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from h3.assemble import find_ffmpeg  # noqa: E402

DEFAULT_CLIP = ROOT / "work" / "clip" / "selfie-vlog-bunny-lamp.mp4"
MODEL = ROOT / "work" / "vosk_model" / "vosk-model-cn-0.22"
WANT = "哈喽大家好！今天终于放假啦，带你们看看我新买的小兔子灯，是不是超级可爱？"
PAUSE = 0.15


def main() -> int:
    from vosk import KaldiRecognizer, Model, SetLogLevel

    clip = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CLIP
    SetLogLevel(-1)
    wav = ROOT / "work" / "_selfie_check" / (clip.stem + ".16k.wav")
    wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [find_ffmpeg(None), "-y", "-hide_banner", "-loglevel", "error", "-i", str(clip),
         "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
        check=True,
    )

    model = Model(str(MODEL))
    rec = KaldiRecognizer(model, 16000)
    rec.SetWords(True)
    with wave.open(str(wav), "rb") as fh:
        while chunk := fh.readframes(4000):
            rec.AcceptWaveform(chunk)
    result = json.loads(rec.FinalResult())

    text = result.get("text", "")
    words = result.get("result", [])
    print(f"\n=== {clip.name} ===")
    print("heard:", text)
    print("want: ", WANT)
    if not words:
        return 0
    start, end = words[0]["start"], words[-1]["end"]
    spoken = end - start
    chars = len([c for c in WANT if "\u4e00" <= c <= "\u9fff"])
    print(f"span:  {start:.2f}s -> {end:.2f}s   出声 {spoken:.2f}s   {chars / spoken:.2f} 字/秒")
    gaps = [
        (words[i + 1]["start"] - words[i]["end"], words[i]["word"])
        for i in range(len(words) - 1)
    ]
    pauses = [(g, w) for g, w in gaps if g > PAUSE]
    print(f"停顿:  {len(pauses)} 处 > {PAUSE}s  总停顿 {sum(g for g, _ in pauses):.2f}s")
    for g, w in pauses:
        print(f"        {g:.2f}s after 「{w}」")
    print("  " + " ".join(f"{w['word']}@{w['start']:.2f}" for w in words))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
