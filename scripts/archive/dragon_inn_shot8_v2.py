r"""Rebuild Dragon Inn shot 8 as a blade-in-the-pillar close-up.

v1 of shot 8 came back with two costumed figures standing beside a pillar
instead of a weapon close-up. Same two causes as the shot-6 failure:

  1. the scene text mentioned "a pair of gloved hands gripping the hilt at the
     bottom of the frame" -- naming HANDS makes the model render people, and
     it rendered two of them;
  2. STYLE_BIBLE's "Peking opera inspired stylized martial poses" pushed them
     into Peking-opera costume.

v2 removes the hands entirely (only the blade, the pillar, the splinters and
the smoke are described) and renders against the no-figures style block.

Usage:  python scripts\dragon_inn_shot8_v2.py [--image-only]
"""
from __future__ import annotations

import argparse
import os
import sys
import time

REPO = r"C:\Users\26401\Desktop\minimax-h3"
sys.path.insert(0, REPO)
os.chdir(REPO)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from h3 import clip as clip_mod
from h3 import graphs
from h3.client import ComfyClient
from h3.config import Settings

NAME = "dragon-inn-08v2"
SEED = 70815
FRAMES = 56

CORE = (
    "Extreme close-up filling the whole frame, the blade of a Ming dynasty "
    "straight jian stabbed deep into a thick round wooden pillar, the pale wood "
    "splintered and split open along the grain around the buried blade, wood "
    "chips and sawdust scattered on the rough surface below, the bark and grain "
    "of the pillar filling the background, warm orange firelight from the right "
    "edge, thick smoke drifting past the blade"
)
MOTION = (
    "the buried blade quivers and sinks a fraction deeper, wood chips tumble "
    "down and dust drifts through the firelight"
)
SOUND = (
    "wooden beams creaking underfoot, a faint metallic ring of a drawn blade, a "
    "steady hollow wind through the doorway, fire crackling and a wooden torch "
    "hissing, hooves on packed earth outside"
)


def wait_queue_idle(timeout_sec: int = 5400) -> bool:
    client = ComfyClient("http://127.0.0.1:8188")
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            q = client._get_json("/queue")  # noqa: SLF001 - local helper
            running = len(q.get("queue_running") or [])
            pending = len(q.get("queue_pending") or [])
            if running == 0 and pending == 0:
                return True
            print(f"  queue busy (running={running} pending={pending}), waiting ...")
        except Exception as exc:  # noqa: BLE001
            print("  ComfyUI offline, retrying:", exc)
        time.sleep(10)
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image-only", action="store_true",
                    help="only render the first frame, skip the video")
    args = ap.parse_args()

    style_path = os.path.join(REPO, "styles", "no-figures-wuxia.txt")
    style = open(style_path, encoding="utf-8").read().strip()
    assert "martial poses" not in style, "style block still activates figures"
    assert "hands" not in CORE.lower(), "mentioning hands brings people back"

    settings = Settings()
    settings.ensure_dirs()

    print("=== waiting for an idle ComfyUI queue ===")
    if not wait_queue_idle():
        print("queue never went idle, abort")
        return 1

    client = ComfyClient(settings.server)
    if not client.ping():
        print("cannot reach ComfyUI at", settings.server)
        return 1

    image_text = clip_mod.prompts.compose(CORE, anamorphic=True, style=style)
    print("--- first frame prompt ---")
    print(image_text)
    print("---")

    graph = graphs.build_image_graph(
        prompt=image_text,
        width=clip_mod.CLIP_IMAGE_RES[0],
        height=clip_mod.CLIP_IMAGE_RES[1],
        seed=SEED,
        filename_prefix=f"h3/clip/{NAME}",
    )
    started = time.time()
    prompt_id = client.queue_prompt(graph)
    print("submitted image prompt_id =", prompt_id)
    entry = client.wait_for(prompt_id)
    saved = client.collect_outputs(entry, settings.clips_dir)
    print(f"first frame done in {time.time() - started:.1f}s -> {saved}")
    if not saved:
        return 1
    target = settings.clips_dir / f"{NAME}.png"
    for path in saved:
        if path.suffix.lower() == ".png" and path != target:
            os.replace(path, target)
            break
    print("first frame:", target, target.stat().st_size)

    if args.image_only:
        print("image-only, done")
        return 0

    print("=== video ===")
    result = clip_mod.run_clip(
        client,
        settings,
        core=CORE,
        name=NAME,
        refs=(),
        frames=FRAMES,
        seed=SEED,
        motion=MOTION,
        soundscape=SOUND,
        style=style,
        skip_image=True,
        log=print,
    )
    print("ok:", result.ok, result.detail)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
