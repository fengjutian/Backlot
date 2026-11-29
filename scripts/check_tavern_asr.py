#!/usr/bin/env python3
"""逐段跑 Vosk 完整中文模型，核对《娘子，我爱你》的台词、起止与字速。

用法::

    python scripts/check_tavern_asr.py --all
    python scripts/check_tavern_asr.py work/clip/tavern/S01A.mp4
"""

from __future__ import annotations

import json
import subprocess
import sys
import wave
from pathlib import Path

import vosk

ROOT = Path(__file__).resolve().parent.parent
CLIPS = ROOT / "work" / "clip" / "tavern"
MODEL = ROOT / "work" / "vosk_model" / "vosk-model-cn-0.22"
SHOTS = ("S01A", "S01B", "S01C", "S01D", "S02")

EXPECTED = {
    "S01A": "娘子我爱你吃饭呢你别这么恶心行不行我跟我自己的娘子说句我爱你怎么就恶心了",
    "S01B": "我们做夫妻这一行最忌的事就是感情",
    "S01C": "你这人真没劲本来今天涨工资想跟你分享一下喜悦呢快点吃你的饭",
    "S01D": "娘子又干嘛你下辈子我还要和你在一起啊",
    "S02": "这么歹毒的话你是怎么说出口的下辈子我就是当王八也不跟你在一个池子里",
}


def ffmpeg() -> str:
    import shutil

    for candidate in ("C:/ffmpeg/ffmpeg.exe", shutil.which("ffmpeg") or ""):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise SystemExit("找不到 ffmpeg")


def decode(mp4: Path) -> Path:
    wav = mp4.with_suffix(".16k.wav")
    subprocess.run(
        [ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp4),
         "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
        check=True,
    )
    return wav


def duration(mp4: Path) -> float:
    out = subprocess.run(
        [ffmpeg(), "-hide_banner", "-i", str(mp4)],
        capture_output=True, text=True, errors="replace",
    ).stderr
    import re

    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", out)
    if not match:
        return 0.0
    h, m, s = match.groups()
    return int(h) * 3600 + int(m) * 60 + float(s)


def transcribe(mp4: Path, model: vosk.Model) -> dict:
    wav = decode(mp4)
    handle = wave.open(str(wav), "rb")
    rec = vosk.KaldiRecognizer(model, handle.getframerate())
    rec.SetWords(True)
    words: list[dict] = []
    while True:
        chunk = handle.readframes(4000)
        if not chunk:
            break
        if rec.AcceptWaveform(chunk):
            words += json.loads(rec.Result()).get("result", [])
    words += json.loads(rec.FinalResult()).get("result", [])
    handle.close()
    wav.unlink(missing_ok=True)
    return {"words": words}


def main(argv: list[str]) -> int:
    if not MODEL.is_dir():
        raise SystemExit(f"缺少 Vosk 完整模型：{MODEL}")
    model = vosk.Model(str(MODEL))
    targets = (
        [CLIPS / f"{sid}.mp4" for sid in SHOTS if (CLIPS / f"{sid}.mp4").is_file()]
        if "--all" in argv
        else [Path(a) for a in argv if not a.startswith("--")]
    )
    report = []
    for mp4 in targets:
        if not mp4.is_file():
            print(f"MISSING {mp4}")
            continue
        info = transcribe(mp4, model)
        words = info["words"]
        text = "".join(w["word"] for w in words)
        item = {
            "shot": mp4.stem,
            "duration": round(duration(mp4), 3),
            "text": text,
            "expected": EXPECTED.get(mp4.stem, ""),
            "match": text.replace(" ", "") == EXPECTED.get(mp4.stem, ""),
            "words": words,
        }
        report.append(item)
        print(f"\n=== {mp4.name} · {item['duration']:.3f}s ===")
        if words:
            speech = words[-1]["end"] - words[0]["start"]
            cps = len(text) / speech if speech > 0 else 0
            print(f"  first {words[0]['start']:.3f}s  last {words[-1]['end']:.3f}s  "
                  f"speech {speech:.2f}s  {cps:.2f} 字/秒")
            print(f"  text: {text}")
            print(f"  match: {'YES' if item['match'] else 'NO'}")
            if not item["match"]:
                print(f"  want: {item['expected']}")
        else:
            print("  （没识别到台词）")
    out = CLIPS / "asr.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nWROTE {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
