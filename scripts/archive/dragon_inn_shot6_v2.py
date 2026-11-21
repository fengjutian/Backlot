r"""Rebuild Dragon Inn shot 6 as an EMPTY HALL.

v1 of shot 6 came back with three Peking-opera-styled figures standing in the
hall instead of nobody. Root cause, confirmed against the actual output:

  1. STYLE_BIBLE ends with "Peking opera inspired stylized martial poses".
     That phrase is a FIGURE ACTIVATOR. The style block is appended LAST by
     prompts.compose(), so it outweighs whatever the scene description says.
  2. The scene description mentioned "two curved sabres and a Ming dynasty
     straight jian lying crossed on the floorboards". Naming a weapon in a
     scene makes the model put a weapon in a HAND.

Merely not mentioning people is NOT enough -- the style block pulls them in
anyway. The fix is a style block without the "martial poses" clause, plus a
scene description that pushes the opposite way.

The style text is byte-identical to h3.prompts.STYLE_BIBLE except for that one
clause, so the grade, grain, palette and lens character stay continuous with
shots 1-8.

Usage:  python scripts\dragon_inn_shot6_v2.py [--image-only]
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

NAME = "dragon-inn-06v2"
SEED = 58204
FRAMES = 56

CORE = (
    "Wide shot inside the lamplit frontier inn hall after the fight, the hall "
    "completely deserted and swept empty, overturned wooden tables and scattered "
    "broken bowls on the wooden floorboards, two curved sabres and a Ming dynasty "
    "straight jian dropped on the floorboards with their handles pointing away, "
    "a lacquered screen split in two behind them, hanging paper lanterns still "
    "swaying, an iron brazier of fire burning on the right, thick smoke drifting "
    "through shafts of light from above"
)
MOTION = (
    "smoke drifts slowly through the hall, the fire in the brazier flickers and "
    "the hanging paper lanterns sway gently in a faint draught"
)
SOUND = (
    "wooden beams creaking underfoot, a faint metallic ring of a drawn blade, a "
    "steady hollow wind through the doorway, fire crackling and a wooden torch "
    "hissing, hooves on packed earth outside"
)


def wait_queue_idle(timeout_sec: int = 5400) -> bool:
    """Block until ComfyUI has nothing queued.

    The image model and the video model cannot be resident at the same time on
    an 8GB card; a second job on top of a running one kills ComfyUI.
    """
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
    assert style.startswith("Visual style:"), "style block must keep its header"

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
    dest = settings.clips_dir
    saved = client.collect_outputs(entry, dest)
    print(f"first frame done in {time.time() - started:.1f}s -> {saved}")
    if not saved:
        return 1
    # normalise the filename the way run_clip does
    target = dest / f"{NAME}.png"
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
        skip_image=True,          # reuse the first frame we just rendered
        log=print,
    )
    print("ok:", result.ok, result.detail)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
