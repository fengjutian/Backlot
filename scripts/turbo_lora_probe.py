# -*- coding: utf-8 -*-
"""MiniMax-H3 Turbo LoRA 版本对比探针（larryvrh v1-850 vs v4-600 vs Comfy-Org 基线）。

⚠️ **GPU 单租户警告 —— 跑之前务必确认 ComfyUI 空闲**
8GB 显存的 ComfyUI 只能同时跑**一个** prompt。两个任务交叠时上一个任务的模型
还驻留在显存里，第二个任务再加载一套模型栈就会 OOM
（`Currently allocated 6.13 GiB / Requested 5.64 GiB / Free: 0 bytes`），
而且 OOM 之后 CUDA 上下文会被标成 sticky error，整个 ComfyUI 进程都得重启。
**不要和 `h3 project run` / `h3 gen` 同时跑。**

另外：**不要用 `/system_stats` 判断 ComfyUI 死活**——那个接口会调
`torch.cuda.mem_get_info` 碰 CUDA，在显存打满时可能触发 sticky error。
用 `/queue`（纯 Python，不碰 CUDA）。

用法：
    python scripts/turbo_lora_probe.py --list
    python scripts/turbo_lora_probe.py --run --scene detail
    python scripts/turbo_lora_probe.py --analyze

跑完会出：
    work/probe_out/metrics.json       量化指标
    work/probe_out/contact_strip.png   同区域全分辨率裁切条（各臂纵向拼接）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

OUT = PROJ / "work" / "probe_out"
COMFY = "http://127.0.0.1:8188"
WIDE_RATIO = 1216 / 512

# ---------------------------------------------------------------- 臂位
ARMS: dict[str, dict] = {
    "A_comfyorg_8step": {
        "lora": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        "mode": "stock", "low_vram": False,
        "note": "现行生产基线：Comfy-Org 8 步 LoRA（208 模块，0 个 adaln），merge 语义",
    },
    "B1_v1_850_bypass": {
        "lora": "minimax_h3_turbo_4step_ema_ckpt850.safetensors",
        "mode": "turbo", "low_vram": False,
        "note": "larryvrh v1-850（含 51 个 adaln），运行时旁挂，最锐",
    },
    "B2_v1_850_merge": {
        "lora": "minimax_h3_turbo_4step_ema_ckpt850.safetensors",
        "mode": "turbo", "low_vram": True,
        "note": "larryvrh v1-850，merge 进权重，与 A 同语义",
    },
    "C1_v4_600_bypass": {
        "lora": "minimax_h3_turbo_v4_step600_ema.safetensors",
        "mode": "turbo", "low_vram": False,
        "note": "larryvrh v4-600（含 51 个 adaln），运行时旁挂，最锐",
    },
    "C2_v4_600_merge": {
        "lora": "minimax_h3_turbo_v4_step600_ema.safetensors",
        "mode": "turbo", "low_vram": True,
        "note": "larryvrh v4-600，merge 进权重，与 A 同语义",
    },
}

#: 按显存风险升序跑：merge 臂位在前，bypass 在后。
#: 万一 bypass 在 8GB 卡上 OOM，merge 臂位的版本对比结论照样成立。
ORDER = ["A_comfyorg_8step", "B2_v1_850_merge", "C2_v4_600_merge",
         "B1_v1_850_bypass", "C1_v4_600_bypass"]

# ---------------------------------------------------------------- 场景
SCENES: dict[str, dict] = {
    "detail": {
        "src": "A1.png", "focus": "top",
        "seed": 20261121,
        "prompt": (
            "integrated_multimodal_description: [Shot 1] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Medium close-up of a young woman swordswoman with a "
            "wooden hairpin through her black hair, fine skin texture and individual hair "
            "strands, a pale undyed linen robe with visible woven fabric texture, a steel sword "
            "blade raised behind her shoulder, she looks back over her shoulder toward camera, "
            "she stands still, only her eyes shift slightly and a slow breath moves the robe "
            "collar, dim blue window light raking from the left, shallow depth of field, fine "
            "micro detail on face, hair and fabric, no camera movement.\n\n"
            "overall_soundscape: Faint night wind through bamboo, a single quiet cloth rustle, "
            "her soft breathing close to microphone, distant insects, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    },
    "prod": {
        "src": "dragon-inn-01.png", "focus": "center",
        "seed": 20261121,
        "prompt": (
            "integrated_multimodal_description: [Shot 1] Live-action 1970s King Hu wuxia film "
            "on 35mm Eastmancolor film. Wide shot inside a dim lamplit wooden inn, drifting "
            "candle smoke, torn cloth banners and worn timber grain, a lone swordswoman in pale "
            "linen stands at the bar with a sword at her side, slow torch flicker raking across "
            "the beams, the camera holds still, rich film grain, warm amber against deep blue "
            "shadow.\n\n"
            "overall_soundscape: Low wind through the inn door, a wooden beam creaking, the "
            "clink of a ceramic cup set down, distant muffled voices, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    },
}

COMMON = dict(width=1216, height=512, length=73, steps=8)


# ---------------------------------------------------------------- 工具
def log(msg):
    print("[{}] {}".format(time.strftime("%H:%M:%S"), msg), flush=True)


def _make_stdout_safe():
    """Windows 控制台默认 GBK，emoji / 生僻字会抛 UnicodeEncodeError。

    只放宽到「编不出来就替换」，不改编码本身 —— 这样中文在控制台里照常可读。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass


def ffmpeg_path():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def prepare_first_frame(scene: str) -> str:
    """把源图裁成 2.375:1 宽银幕，放进 ComfyUI 的 input 目录。"""
    from PIL import Image
    sc = SCENES[scene]
    comfy_input = Path(os.environ.get("H3_COMFY_INPUT", r"C:\ComfyUI\input"))
    out = comfy_input / "probe_{}.png".format(scene)
    if out.exists():
        return out.name
    src = comfy_input / sc["src"]
    if not src.exists():
        raise FileNotFoundError("找不到源图: {}".format(src))
    im = Image.open(src).convert("RGB")
    w, h = im.size
    th = int(round(w / WIDE_RATIO))
    if th <= h:
        y0 = 0 if sc["focus"] == "top" else (h - th if sc["focus"] == "bottom" else (h - th) // 2)
        box = (0, y0, w, y0 + th)
    else:
        tw = int(round(h * WIDE_RATIO))
        x0 = (w - tw) // 2
        box = (x0, 0, x0 + tw, h)
    im.crop(box).save(out)
    log("首帧已裁好: {} <- {} {}".format(out.name, sc["src"], box))
    return out.name


def build_graph(arm: str, scene: str, first_frame: str):
    from h3 import graphs
    spec, sc = ARMS[arm], SCENES[scene]
    graph = graphs.build_video_graph(
        prompt=sc["prompt"], noise_seed=sc["seed"], first_frame=first_frame,
        filename_prefix="probe/{}_{}".format(scene, arm),
        lora_name=spec["lora"], lora_strength=1.0,
        turbo_low_vram=spec["low_vram"],
        **COMMON
    )
    return graph


def queue_ok() -> bool:
    """安全的存活探针：/queue 不碰 CUDA。"""
    import urllib.request
    try:
        with urllib.request.urlopen(COMFY + "/queue", timeout=10) as r:
            json.loads(r.read())
        return True
    except Exception:
        return False


def run_arm(arm: str, scene: str) -> bool:
    from h3.client import ComfyClient, ComfyError
    first_frame = prepare_first_frame(scene)
    graph = build_graph(arm, scene, first_frame)
    client = ComfyClient(server=COMFY, timeout=300.0)
    if not queue_ok():
        log("ComfyUI 不通（用 /queue 探测，不碰 CUDA）")
        return False
    try:
        oi = client.object_info("MiniMaxH3TurboLoRA")
        if "MiniMaxH3TurboLoRA" not in oi:
            log("Turbo 节点未加载 —— 需要 git clone ComfyUI-MiniMax-H3-Turbo 并重启 ComfyUI")
            return False
    except Exception as exc:
        log("取节点信息失败: {}".format(exc))
        return False
    t0 = time.time()
    try:
        pid = client.queue_prompt(graph)
        log("  {} 已提交 ({})".format(arm, pid))
        entry = client.wait_for(pid, poll=3.0, timeout=3600.0)
        dest = OUT / "{}__{}".format(scene, arm)
        files = client.collect_outputs(entry, dest)
        log("  {} 完成 {:.0f}s -> {}".format(arm, time.time() - t0, [f.name for f in files]))
        return bool(files)
    except ComfyError as exc:
        log("  {} 失败 {:.0f}s: {}".format(arm, time.time() - t0, exc))
        return False


# ---------------------------------------------------------------- 指标
def laplacian(g):
    import numpy as np
    p = np.pad(g, 1, mode="edge")
    return p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] - 4.0 * g


def box3(g):
    import numpy as np
    h, w = g.shape
    p = np.pad(g, 1, mode="edge")
    out = np.zeros_like(g)
    for dy in range(3):
        for dx in range(3):
            out += p[dy:dy + h, dx:dx + w]
    return out / 9.0


def hf_ratio(g):
    """高频能量占比。fftfreq(n) 单位已是「周/像素」，0.5 = Nyquist。"""
    import numpy as np
    h, w = g.shape
    p = np.abs(np.fft.fft2(g - g.mean())) ** 2
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.fftfreq(w)[None, :]
    r = np.sqrt(fy ** 2 + fx ** 2) / 0.5
    tot = p.sum()
    return float(p[r > 0.7].sum() / tot) if tot > 0 else 0.0


def dilate(mask, r=2):
    out = mask.copy()
    for _ in range(r):
        m = out.copy()
        m[1:, :] |= out[:-1, :]
        m[:-1, :] |= out[1:, :]
        m[:, 1:] |= out[:, :-1]
        m[:, :-1] |= out[:, 1:]
        out = m
    return out


def ringing(g):
    """(暗环占比, 暗环相对深度)。

    过锐的真实成因是振铃：亮边旁的暗侧被压出一圈暗环（undershoot）。
    **不要**定义成「像素超出 3x3 邻域极值」——那恒等于 0，毫无信息。
    """
    import numpy as np
    au = np.abs(g - box3(g))
    thr = max(np.percentile(au, 97.0), 2.0)
    edge = au > thr
    if edge.sum() < 50:
        return 0.0, 0.0
    band = dilate(edge, 2) & ~edge
    if band.sum() == 0:
        return 0.0, 0.0
    depth = np.maximum(0.0, box3(g) - g)
    dband = depth[band]
    contrast = float(au[edge].mean())
    return float((dband > 2.0).mean()), float(dband.mean() / max(contrast, 1e-6))


def flat_noise(g, block=32):
    import numpy as np
    h, w = g.shape
    hb, wb = h // block, w // block
    if hb < 2 or wb < 2:
        return 0.0
    b = g[:hb * block, :wb * block].reshape(hb, block, wb, block)
    sd = b.std(axis=(1, 3)).ravel()
    k = max(1, int(len(sd) * 0.1))
    return float(np.sort(sd)[:k].mean())


def sharpness(grays):
    """一组灰度帧的锐度指标包。"""
    import numpy as np
    lap, hfs, rates, depths, flats, blacks, whites = [], [], [], [], [], [], []
    for g in grays:
        lg = laplacian(g)
        lap.append(float(lg.var()))
        hfs.append(hf_ratio(g))
        rr, dd = ringing(g)
        rates.append(rr)
        depths.append(dd)
        flats.append(flat_noise(g))
        blacks.append(float((g <= 2).mean()))
        whites.append(float((g >= 253).mean()))
    return {
        "lap_var": float(np.mean(lap)), "hf_ratio": float(np.mean(hfs)),
        "ring_rate": float(np.mean(rates)), "ring_depth": float(np.mean(depths)),
        "flat_noise": float(np.mean(flats)),
        "black_crush": float(np.mean(blacks)), "white_crush": float(np.mean(whites)),
    }


def analyze(video: Path, work: Path, crop=None) -> dict:
    import numpy as np
    from PIL import Image
    ff = ffmpeg_path()
    frames_dir = work / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("f_*.png"):
        old.unlink()
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-i", str(video),
                    "-start_number", "0", "-q:v", "2", str(frames_dir / "f_%05d.png")], check=True)
    frames = sorted(frames_dir.glob("f_*.png"))
    if not frames:
        return {"error": "no frames"}
    grays, rgbs = [], []
    for p in frames:
        im = Image.open(p).convert("RGB")
        rgbs.append(np.asarray(im))
        grays.append(np.asarray(im.convert("L"), dtype=np.float32))

    m = sharpness(grays)
    motion = [float(np.abs(grays[i] - grays[i - 1]).mean()) for i in range(1, len(grays))]

    # 固定区域（脸）的局部指标 —— 消掉「不同 LoRA 生成内容略有差异」这个干扰项。
    roi = {}
    if crop:
        x0, y0, x1, y1 = crop
        h, w = grays[0].shape[:2]
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(w, x1), min(h, y1)
        if x1 > x0 and y1 > y0:
            sub = [g[y0:y1, x0:x1] for g in grays]
            roi = {"roi_" + k: v for k, v in sharpness(sub).items()}
            roi["roi_box"] = [x0, y0, x1, y1]

    wav = work / "a.wav"
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
                    "-vn", "-ac", "1", "-ar", "48000", "-f", "wav", str(wav)], check=False)
    am = {}
    if wav.exists() and wav.stat().st_size > 44:
        with wave.open(str(wav), "rb") as w:
            a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        if a.size:
            win = 2048
            mags = [np.abs(np.fft.rfft(a[s:s + win] * np.hanning(win))) ** 2
                    for s in range(0, max(1, len(a) - win), win)]
            if mags:
                psd = np.mean(mags, axis=0)
                freqs = np.fft.rfftfreq(win, 1.0 / 48000)
                tot = psd.sum()
                am = {"rms": float(np.sqrt(np.mean(a ** 2))),
                      "peak": float(np.max(np.abs(a))),
                      "hf8k_ratio": float(psd[freqs > 8000].sum() / tot) if tot > 0 else 0.0,
                      "clip_ratio": float(np.mean(np.abs(a) > 0.99))}
    return {
        "file": video.name, "frames": len(grays), "size": list(rgbs[0].shape[:2]),
        **m,
        "motion_mean": float(np.mean(motion)) if motion else 0.0,
        "rgb_mean": [float(x) for x in np.mean([r.reshape(-1, 3).mean(axis=0) for r in rgbs], axis=0)],
        "audio": am, "_rgbs": rgbs,
        **roi,
    }


def _label_font(size=20):
    from PIL import ImageFont
    for path in (r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\arial.ttf",
                 r"C:\Windows\Fonts\msyh.ttc"):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return None


def _stack(panels, labels, out_png: Path):
    """把若干原生分辨率面板纵向拼成一张对比条，每块上面压一行标签。"""
    from PIL import Image, ImageDraw
    if not panels:
        return
    bar = 26
    gap = 4
    w = max(p.shape[1] for p in panels)
    h = sum(p.shape[0] for p in panels) + bar * len(panels) + gap * (len(panels) - 1)
    canvas = Image.new("RGB", (w, h), (18, 18, 20))
    draw = ImageDraw.Draw(canvas)
    font = _label_font()
    y = 0
    for panel, lab in zip(panels, labels, strict=False):
        draw.rectangle([0, y, w, y + bar - 1], fill=(32, 32, 38))
        draw.text((6, y + 4), lab, fill=(235, 235, 240), font=font)
        y += bar
        canvas.paste(Image.fromarray(panel), (0, y))
        y += panel.shape[0] + gap
    canvas.save(out_png)


def contact_sheet(results, out_png: Path, crop=None):
    """对比条。

    ``crop`` 给定时额外出一张同区域的面部特写条 —— 锐度差异在脸上最明显，
    而整帧缩小看是看不出「过锐」的。**所有裁切都保持原生像素，不做缩放。**
    """
    if not results:
        return
    panels, labels = [], []
    zooms, zlabels = [], []
    for r in results:
        f = r["_rgbs"][r["frames"] // 2]
        panels.append(f)
        labels.append("{}  |  {} frames  |  lap={:.1f} hf={:.5f}  ROI lap={:.1f} ring={:.3f}".format(
            r.get("arm", "?"), r.get("frames", 0), r.get("lap_var", 0.0), r.get("hf_ratio", 0.0),
            r.get("roi_lap_var", 0.0), r.get("roi_ring_rate", 0.0)))
        if crop:
            x0, y0, x1, y1 = crop
            h, w = f.shape[:2]
            x0, y0 = max(0, x0), max(0, y0)
            x1, y1 = min(w, x1), min(h, y1)
            if x1 > x0 and y1 > y0:
                zooms.append(f[y0:y1, x0:x1])
                zlabels.append("{}  |  ZOOM x{} (native px)".format(
                    r.get("arm", "?"), max(1, (x1 - x0) // 32)))
    _stack(panels, labels, out_png)
    if zooms:
        _stack(zooms, zlabels, out_png.with_name(out_png.stem + "_zoom.png"))


#: 各场景的面部特写裁切框（视频像素 1216x512 坐标系，x0,y0,x1,y1）。
#: detail 场景的脸在首帧 A1.png 顶部对齐裁切后落在 x~520-760 / y~200-440。
CROP_BOX = {
    "detail": (500, 190, 780, 470),
    "prod": None,
}


def scene_of(video: Path) -> str:
    parent = video.parent.name
    if "__" in parent:
        return parent.split("__", 1)[0]
    return "detail"


def arm_of(video: Path) -> str:
    """从产物路径反推臂位名。

    ComfyUI 的 ``SaveVideo`` 落盘名带全局计数器（``..._00001_.mp4``），
    所以不能直接拿 stem 当臂位名 —— 优先用父目录 ``<scene>__<arm>``，
    再退回按 ARMS 键前缀匹配。
    """
    parent = video.parent.name
    if "__" in parent:
        return parent.split("__", 1)[1]
    stem = video.stem
    for key in sorted(ARMS, key=len, reverse=True):
        if key in stem:
            return key
    return stem


def do_analyze():
    vids = sorted(OUT.rglob("*.mp4"))
    if not vids:
        log("没有产物可分析")
        return 1
    results = []
    for v in vids:
        arm = arm_of(v)
        log("分析 " + v.name + "  ->  " + arm)
        m = analyze(v, OUT / "_work" / arm, crop=CROP_BOX.get(scene_of(v)))
        m["arm"] = arm
        m["scene"] = scene_of(v)
        results.append(m)
    print("\n=== 全帧指标 ===")
    print("{:<22} {:>9} {:>9} {:>9} {:>9} {:>9} {:>8} {:>7} {:>8}".format(
        "臂位", "lap_var", "hf_ratio", "ring_rate", "ring_dpth", "flat_noise",
        "black", "motion", "a_rms"))
    print("-" * 104)
    for r in results:
        if "error" in r:
            print(r["arm"], "ERR", r["error"])
            continue
        a = r.get("audio", {})
        print("{:<22} {:>9.2f} {:>9.5f} {:>9.4f} {:>9.4f} {:>9.4f} {:>8.4f} {:>7.3f} {:>8.4f}".format(
            r["arm"], r["lap_var"], r["hf_ratio"], r["ring_rate"], r["ring_depth"],
            r["flat_noise"], r["black_crush"], r["motion_mean"], a.get("rms", 0)))
    if any("roi_lap_var" in r for r in results):
        print("\n=== 固定脸部区域指标（消掉构图差异）===")
        print("{:<22} {:>9} {:>9} {:>9} {:>9} {:>9} {:>8}".format(
            "臂位", "roi_lap", "roi_hf", "roi_ring", "roi_dpth", "roi_flat", "roi_black"))
        print("-" * 84)
        for r in results:
            if "error" in r or "roi_lap_var" not in r:
                continue
            print("{:<22} {:>9.2f} {:>9.5f} {:>9.4f} {:>9.4f} {:>9.4f} {:>8.4f}".format(
                r["arm"], r["roi_lap_var"], r["roi_hf_ratio"], r["roi_ring_rate"],
                r["roi_ring_depth"], r["roi_flat_noise"], r["roi_black_crush"]))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "metrics.json").write_text(
        json.dumps([{k: v for k, v in r.items() if k != "_rgbs"} for r in results],
                   ensure_ascii=False, indent=2), encoding="utf-8")
    for scene in sorted({r.get("scene", "detail") for r in results}):
        subset = [r for r in results if r.get("scene", "detail") == scene and "error" not in r]
        if not subset:
            continue
        out = OUT / "contact_strip_{}.png".format(scene)
        contact_sheet(subset, out, crop=CROP_BOX.get(scene))
        log("对比条: " + str(out))
    return 0


def main():
    _make_stdout_safe()
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="打印臂位表")
    ap.add_argument("--run", action="store_true", help="跑对比")
    ap.add_argument("--analyze", action="store_true", help="只分析已有产物")
    ap.add_argument("--scene", default="detail", choices=sorted(SCENES))
    ap.add_argument("--arms", default="", help="逗号分隔的臂位名，默认按显存风险升序")
    args = ap.parse_args()

    if args.list:
        for k, v in ARMS.items():
            print("{:<20} {:6s} low_vram={:<6} {}".format(k, v["mode"], str(v["low_vram"]), v["lora"]))
            print("{:<20} {}".format("", v["note"]))
        return 0
    if args.analyze:
        return do_analyze()
    if args.run:
        arms = [a.strip() for a in args.arms.split(",") if a.strip()] or ORDER
        log("确认 ComfyUI 空闲、且没有别的任务在提交 prompt")
        results = {}
        for arm in arms:
            results[arm] = run_arm(arm, args.scene)
            time.sleep(5)
        log("结果: {}".format(results))
        return 0 if all(results.values()) else 1
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
