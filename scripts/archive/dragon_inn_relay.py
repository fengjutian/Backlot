r"""Dragon Inn -- 12-shot, 39-frame cut built as a LAST-FRAME RELAY.

Why a relay
-----------
The previous cut was shot as 12 independent "text to image -> image to video"
jobs. Every shot re-rolled the heroine's face, her costume, the layout of the
hall and the colour of the light, so the cut read as a slideshow: measured
frame-to-frame difference was below 2.0 on five of eight shots, and shot 7
showed a different woman in a different robe than shots 3 and 4.

The relay fixes continuity at the source. The last frame of shot N is pulled
out of the video, saved as a PNG, and handed to shot N+1 as its only
reference image. Shot N+1 therefore starts from a picture of the same room,
the same person, the same robe and the same light, and only the described
action changes.

That also makes it cheap. A 4.2MP reference sheet costs about 16k tokens and
takes 800+ seconds to render; a relay frame is 1216x512, already below the
downscale threshold, so the shot's first frame costs ~45 seconds.

Each shot carries
-----------------
* one explicit physical action, so the shot is not a still (the previous cut
  had five shots under 2.0 frame-to-frame difference);
* a camera move, which supplies momentum without deforming a body -- this is
  how the 73-frame smear limit is dodged rather than fought;
* its own soundscape, and a non-diegetic music line, because the previous cut
  used one identical soundscape on all eight shots.

Frame count
-----------
39 frames = 1.63s at 24fps, on the required 17k+5 grid. 12 x 39 = 468 frames
= 19.5s.

Usage:
    python scripts\dragon_inn_relay.py --limit 2      # smoke test, 2 shots
    python scripts\dragon_inn_relay.py                # full 12-shot run
    python scripts\dragon_inn_relay.py --from 5       # resume from shot 5
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = r"C:\Users\26401\Desktop\minimax-h3"
sys.path.insert(0, REPO)
os.chdir(REPO)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from h3 import assemble as assemble_mod
from h3 import clip as clip_mod
from h3 import prompts as prompts_mod
from h3.client import ComfyClient
from h3.config import Settings

# The video header is hardcoded inside clip.py's template; we rebuild the
# whole video prompt ourselves so that the "no music" hardcoding and the
# "non_diegetic_music: N/A" line can be replaced.
VIDEO_HEADER = "Live-action 1970s King Hu wuxia film on 35mm Eastmancolor film."

FRAMES = 39
WIDTH, HEIGHT = clip_mod.CLIP_IMAGE_RES

RELAY_DIR = os.path.join(REPO, "work", "relay")
STYLE_NO_FIGURES = os.path.join(REPO, "styles", "no-figures-wuxia.txt")
REF_A1 = os.path.join(REPO, "work", "assets", "A1.png")


def s(core: str, motion: str, sound: str, music: str, ref: str = "prev",
      style: str = "default") -> dict:
    return dict(core=core, motion=motion, sound=sound, music=music,
                ref=ref, style=style)


# --------------------------------------------------------------------------
# The 12 shots.
#
# ref="prev"  -> the last frame of the previous shot (the relay)
# ref="A1"    -> the heroine look sheet (only the opening shot needs it)
# ref="none"  -> no reference at all (the empty hall finale)
#
# Shot 12 uses the no-figures style block and zero references: the relay
# would otherwise drag the heroine back into an empty room, and the style
# block's "Peking opera inspired stylized martial poses" would put actors
# in it.
# --------------------------------------------------------------------------
SHOTS = [
    s(
        core="Extreme low angle shot inside a frontier desert inn hall, the same "
             "woman from {P1} standing in the center foreground with her Ming "
             "dynasty straight jian held low at her side, three Dongchang agents "
             "in brown robes visible on the wooden gallery above her, hanging "
             "paper lanterns, shafts of sunlight cutting through drifting smoke",
        motion="the camera pushes slowly forward toward her while the three "
               "agents advance along the gallery, smoke drifting across the "
               "light shafts",
        sound="hollow wind through the doorway, distant hooves on packed earth, "
              "wooden beams creaking overhead, faint cloth and armour movement "
              "above",
        music="a single low sustained erhu drone with a slow drum pulse, "
              "sparse and ominous, no percussion fills",
        ref="A1",
    ),
    s(
        core="Medium action shot inside the same inn hall, one Dongchang agent "
             "in a brown robe leaping down from the wooden gallery with a curved "
             "sabre raised overhead, the same woman from {P1} turning to face "
             "him, torn paper lanterns swinging from the jump, raked wooden "
             "beams overhead",
        motion="the agent drops through the air and lands hard on the "
               "floorboards, the lanterns swing violently, the camera tilts "
               "down with the fall",
        sound="a curved sabre hissing through the air, a heavy body landing on "
              "wood, lanterns swinging on their cords, a sharp grunt of effort",
        music="the erhu drone rises in pitch, a faster drum pulse enters, "
              "still sparse",
    ),
    s(
        core="Medium shot inside the same inn hall, the same woman from {P1} "
             "pivoting hard aside as a curved sabre cuts past her shoulder, her "
             "Ming dynasty straight jian sweeping up to counter, dust lifting off "
             "the floorboards, the same costume and the same firelight as the "
             "previous shot",
        motion="she whips around in one fast turn and the blade skims past "
               "her, dust kicking up from the floorboards, the camera pans "
               "with her",
        sound="a blade hissing past close to the ear, cloth whipping, boots "
              "scraping on wood, a short sharp breath",
        music="the drum pulse doubles in speed for a few beats then drops "
              "back, erhu holds a single rising note",
    ),
    s(
        core="Medium shot inside the same inn hall, a long wooden table "
             "flipping over between the same woman from {P1} and the Dongchang "
             "agents, bowls and jugs flying into the air and shattering on the "
             "floorboards, a lacquered screen splitting down the middle behind "
             "them, the same lamplit hall and the same costumes",
        motion="the table flips end over end, bowls and jugs burst apart in "
               "the air and come down shattering, the screen splits, the "
               "camera shakes with the impact",
        sound="wood crashing and splitting, ceramic shattering on a hard "
              "floor, a heavy wooden thud, splashing liquid",
        music="a heavy drum hit on the crash, broken strings, the erhu cuts "
              "off and returns",
    ),
    s(
        core="Tight close shot inside the same inn hall, a Ming dynasty "
             "straight jian and a curved sabre locked together mid-strike, "
             "sparks bursting off the blades, the white sleeve of the same "
             "woman from {P1} and the brown sleeve of a Dongchang agent both on "
             "the hilts, firelight from an iron brazier on the right",
        motion="the blades grind and lock, sparks spray across the frame, "
               "both arms strain against each other, the camera pushes in",
        sound="a hard ringing clash of steel on steel, the ring decaying, "
              "grinding metal under strain, heavy breathing close by",
        music="one sharp string strike held as a long ringing drone, "
              "everything else drops out",
    ),
    s(
        core="Wide shot inside the same inn hall, one Dongchang agent in a "
             "brown robe falling backwards onto the wooden floorboards, the "
             "same woman from {P1} standing over him with her Ming dynasty "
             "straight jian lowered, smoke and dust drifting through the hall, "
             "two more brown-robed agents at the edges of the frame, the same "
             "costumes and the same firelight",
        motion="the agent crashes onto his back and slides across the "
               "floorboards, dust bursts outward, the woman settles into a low "
               "stance, the camera tilts down with the fall",
        sound="a body slamming onto wood and sliding, dust and loose "
              "bowls scraping, a wooden floor groaning, breathing",
        music="the drum pulse returns slow and heavy, the erhu holds a low "
              "note",
    ),
    s(
        core="Low close shot inside the same inn hall, the gloved hand of a "
             "fallen Dongchang agent clutching the hilt of a curved sabre flat "
             "on the wooden floorboards and dragging it toward himself, the "
             "white hem of the same woman from {P1} sweeping past the top of "
             "the frame, shards of broken pottery on the floorboards, the same "
             "floor and the same firelight",
        motion="the hand drags the sabre across the floorboards and tightens "
               "on the hilt, the white hem sweeps past, the camera tracks "
               "along the floor",
        sound="leather and metal scraping across rough wood, the scrape "
              "stopping, fabric brushing past, a strained grunt",
        music="almost nothing, a single sustained low note and the sound of "
              "the scrape",
    ),
    s(
        core="Extreme low angle shot from the floorboards of the same inn hall "
             "looking up, the same woman from {P1} standing over the camera and "
             "looking down, her Ming dynasty straight jian held across her "
             "body, the flames of an iron brazier behind her, heavy wooden "
             "ceiling beams and hanging paper lanterns towering overhead, the "
             "same costume and the same lamplit hall",
        motion="she looks down into the lens and slowly raises the jian, the "
               "brazier flames flare behind her, smoke drifts across the "
               "frame",
        sound="a slow controlled breath, the jian leaving the scabbard, fire "
              "roaring, wood creaking overhead",
        music="a single sustained string note swelling, no rhythm at all",
    ),
    s(
        core="Medium action shot inside the same inn hall, the same woman from "
             "{P1} swinging her Ming dynasty straight jian in a wide arc, the "
             "blade striking the last standing Dongchang agent in the chest, "
             "his curved sabre knocked flying out of his hand, dust and smoke "
             "bursting around them, the same lamplit hall and the same "
             "costumes",
        motion="the jian sweeps through in one wide arc, the sabre is struck "
               "out of his hand and spins away, the agent staggers back, the "
               "camera tracks the swing",
        sound="a heavy impact on the body, a sabre ringing through the air and "
              "landing on wood, a stumble, dust settling",
        music="a rising drum roll into one heavy hit, strings cut short",
    ),
    s(
        core="Extreme close-up filling the frame, the blade of a Ming dynasty "
             "straight jian stabbed into a thick round wooden pillar, the wood "
             "splintering open along the grain around the blade, wood chips and "
             "sawdust flying, warm firelight from the right edge, smoke "
             "drifting past the blade",
        motion="the blade drives in with force, the wood splits and chips "
               "burst outward, the camera shakes, then steadies",
        sound="wood splitting and cracking loudly, the ring of the blade, "
              "chips hitting the floor, fire roaring nearby",
        music="a hard woodblock hit, a single low drum, the erhu stops "
              "completely",
    ),
    s(
        core="Wide shot inside the same inn hall, the three Dongchang agents "
             "lying still on the wooden floorboards, the same woman from {P1} "
             "standing in the center foreground with her Ming dynasty straight "
             "jian lowered at her side, a lacquered screen and hanging paper "
             "lanterns behind her, an iron brazier of fire burning on the "
             "right, the same hall and the same costumes",
        motion="she lowers the jian slowly to her side and stands still as "
               "smoke drifts across the hall, the camera pulls back slowly",
        sound="fire crackling in the brazier, lanterns creaking on their "
              "cords, a hollow wind entering the doorway, absolute stillness",
        music="the erhu returns on one long descending line, nothing else",
    ),
    s(
        core="Wide shot inside the lamplit frontier inn hall after the fight, "
             "the hall completely deserted and swept empty, overturned wooden "
             "tables and scattered broken bowls on the wooden floorboards, two "
             "curved sabres and a Ming dynasty straight jian dropped on the "
             "floorboards with their handles pointing away, a lacquered screen "
             "split in two behind them, hanging paper lanterns still swaying, "
             "an iron brazier of fire burning on the right, thick smoke "
             "drifting through shafts of light from above",
        motion="smoke drifts slowly through the hall, the fire in the brazier "
               "flickers and the hanging paper lanterns sway gently in a faint "
               "draught, the camera holds and drifts a little to one side",
        sound="fire crackling, a hollow wind through the doorway, the faint "
              "creak of the lanterns, distant hooves outside, nothing else",
        music="the erhu fades out over a single low drone, leaving only the "
              "room sounds",
        ref="none",
        style="nofigures",
    ),
]


def clear_queue(client: ComfyClient) -> None:
    """Drop anything still queued in ComfyUI.

    This matters when a previous run was killed mid-flight: the prompt it had
    submitted keeps sampling inside ComfyUI, because ComfyUI does not know
    the client is gone. Starting a new run on top of that means two sampling
    jobs share the 8GB card, the image model and the video model end up
    resident at the same time, and CUDA dies with a sticky
    CUDA_ERROR_OUT_OF_MEMORY that poisons the whole ComfyUI process and forces
    a restart. Measured on 2026-11-21: exactly that, twice.

    So every run starts by wiping the queue.
    """
    try:
        q = client._get_json("/queue")  # noqa: SLF001 - local helper
    except Exception:  # noqa: BLE001
        return
    ids = []
    for bucket in ("queue_running", "queue_pending"):
        for item in (q.get(bucket) or []):
            if isinstance(item, (list, tuple)) and len(item) > 1:
                ids.append(item[1])
    if ids:
        try:
            client._post_json("/queue", {"delete": ids})  # noqa: SLF001
            print(f"    cleared {len(ids)} stale prompt(s) from the queue")
        except Exception as exc:  # noqa: BLE001
            print("    could not clear the queue:", exc)
    client.interrupt()


def release_vram(client: ComfyClient) -> None:
    """Ask ComfyUI to unload its models and return the VRAM.

    ComfyUI keeps the image model resident after a render and only unloads it
    opportunistically -- measured on 2026-11-21, the free figure sat at
    0.7-1.2 GiB before several submissions, and the image conditioning node
    then wanted 5.64 GiB on top of the 6.13 GiB already held, so the job died
    with "Free: 0 bytes". The very next shot, submitted when free happened to
    be 6.9 GiB, succeeded in 42 seconds.

    So do not just wait for the free figure to climb -- ask for the unload.
    POST /free answers 200 with an empty body, which is why this goes through
    urllib instead of client._post_json: that helper insists on a JSON reply.
    """
    try:
        req = urllib.request.Request(
            f"{client.server.rstrip('/')}/free",
            data=json.dumps({"unload_models": True, "free_memory": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
    except Exception as exc:  # noqa: BLE001
        print("    /free failed:", exc)


def wait_ready(client: ComfyClient, timeout_sec: int = 600,
               min_free_gib: float = 2.5) -> bool:
    """Block until ComfyUI is idle AND has room for the next job.

    Two conditions, both necessary:
      * an empty queue -- two stacked prompts put the image model and the
        video model on the 8GB card together and killed the process;
      * enough free VRAM for the ~5.64 GiB the image conditioning node wants.

    When free VRAM is short, ask ComfyUI to unload rather than hoping.
    """
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            q = client._get_json("/queue")  # noqa: SLF001 - local helper
            running = len(q.get("queue_running") or [])
            pending = len(q.get("queue_pending") or [])
            if running or pending:
                print(f"    queue busy (running={running} pending={pending})")
                time.sleep(10)
                continue
            used, total = client.vram_snapshot()
            free_gib = (total - used) / (1024 ** 3) if total else 0.0
            if free_gib >= min_free_gib:
                print(f"    ready (free VRAM {free_gib:.1f} GiB)")
                return True
            print(f"    free VRAM {free_gib:.1f} GiB < {min_free_gib}, "
                  f"asking ComfyUI to unload ...")
            release_vram(client)
            time.sleep(8)
        except Exception as exc:  # noqa: BLE001
            print("    ComfyUI offline:", exc)
            time.sleep(10)
    print(f"    gave up waiting for {min_free_gib} GiB of free VRAM")
    return False


def extract_last_frame(exe: str, video: str, out_png: str) -> str:
    """Pull the final frame of a clip out as a PNG."""
    subprocess.run(
        [exe, "-y", "-sseof", "-0.08", "-i", video, "-frames:v", "1",
         "-update", "1", out_png],
        capture_output=True,
    )
    if not os.path.isfile(out_png):
        raise RuntimeError(f"could not extract last frame from {video}")
    return out_png


def build_video_prompt(index: int, scene: str, sound: str, music: str) -> str:
    """Rebuild the video prompt so the music line is not hardcoded away.

    clip.py's template always appends ", no music." to the soundscape and
    "non_diegetic_music: N/A". compose_clip_prompts honours a fully
    supplied video_prompt verbatim, so the whole block is written here
    instead. {P1} is substituted by hand because the verbatim path skips
    prompts.substitute_pictures.
    """
    scene = scene.replace("{P1}", "<Picture 1>").replace("{P2}", "<Picture 2>")
    return (
        f"integrated_multimodal_description: [Shot {index}] "
        f"{VIDEO_HEADER} {scene}\n\n"
        f"overall_soundscape: {sound}.\n\n"
        f"non_diegetic_music: {music}."
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0,
                    help="only run the first N shots (smoke test)")
    ap.add_argument("--from", dest="start", type=int, default=1,
                    help="resume from this shot number")
    ap.add_argument("--name", default="relay",
                    help="prefix for the generated clip files")
    args = ap.parse_args()

    os.makedirs(RELAY_DIR, exist_ok=True)
    settings = Settings(ref_max_side=1536)
    settings.ensure_dirs()

    client = ComfyClient(settings.server)
    if not client.ping():
        print("cannot reach ComfyUI at", settings.server)
        return 1
    exe = assemble_mod.find_ffmpeg(None)

    print("=== clearing any stale ComfyUI queue ===")
    clear_queue(client)

    nofig = open(STYLE_NO_FIGURES, encoding="utf-8").read().strip()

    shots = SHOTS
    if args.limit:
        shots = shots[: args.limit]

    t0 = time.time()
    failed: list[str] = []
    chain_broken = False
    for idx, shot in enumerate(shots, start=1):
        if idx < args.start:
            continue
        label = f"{args.name}-{idx:02d}"
        print(f"\n=== shot {idx}/{len(shots)}  {label} ===", flush=True)

        # ---- reference images: the relay frame from the previous shot ----
        refs = []
        if shot["ref"] == "A1":
            refs = [Path(REF_A1)]
        elif shot["ref"] == "prev":
            prev = os.path.join(RELAY_DIR, f"{args.name}-{idx-1:02d}-last.png")
            if not os.path.isfile(prev):
                if os.path.isfile(REF_A1):
                    print(f"    no relay frame yet, falling back to the look "
                          f"sheet: {prev}")
                    refs = [Path(REF_A1)]
                    chain_broken = True
                else:
                    print(f"    relay frame missing: {prev}")
                    return 1
            else:
                refs = [Path(prev)]
                if chain_broken:
                    print("    NOTE: relay chain was broken earlier, this shot "
                          "restarts from a look sheet rather than inheriting "
                          "the previous room")
                    chain_broken = False

        style = prompts_mod.STYLE_BIBLE if shot["style"] == "default" else nofig

        # ---- reuse an existing clip when it is already there ----
        done_mp4 = os.path.join(settings.clips_dir, f"{label}.mp4")
        if os.path.isfile(done_mp4) and os.path.getsize(done_mp4) > 1000:
            print("    already rendered, skipping")
        else:
            if not wait_ready(client):
                print("    ComfyUI never became ready, abort")
                return 1
            video_prompt = build_video_prompt(
                idx, f"{shot['core']}, {shot['motion']}",
                shot["sound"], shot["music"])
            result = None
            for attempt in range(1, 4):
                if attempt > 1:
                    print(f"    retry {attempt}/3 after a failed render")
                    clear_queue(client)
                    release_vram(client)
                    time.sleep(10)
                    if not wait_ready(client):
                        print("    ComfyUI never became ready, abort")
                        return 1
                try:
                    result = clip_mod.run_clip(
                        client,
                        settings,
                        core=shot["core"],
                        name=label,
                        refs=refs,
                        frames=FRAMES,
                        seed=clip_mod.derive_seed(shot["core"]),
                        motion=shot["motion"],
                        video_prompt=video_prompt,
                        style=style,
                        width=WIDTH,
                        height=HEIGHT,
                        log=print,
                    )
                except Exception as exc:  # noqa: BLE001
                    print(f"    FAILED (exception): {exc}")
                    result = None
                if result is not None and result.ok:
                    break
                detail = result.detail if result is not None else "exception"
                print(f"    FAILED: {detail}")
            if result is None or not result.ok:
                failed.append(label)
                # A failed shot breaks the relay chain: the next shot would
                # fall back to the look sheet instead of inheriting this
                # room, so the chain is dead from here on.
                chain_broken = True
                continue
            chain_broken = False

        # ---- pull the relay frame for the next shot ----
        last = os.path.join(RELAY_DIR, f"{label}-last.png")
        try:
            extract_last_frame(exe, done_mp4, last)
            print(f"    relay frame -> {last}")
        except Exception as exc:  # noqa: BLE001
            print(f"    could not pull the relay frame: {exc}")
            failed.append(label)

    print(f"\nall done in {(time.time() - t0) / 60:.1f} min")
    if failed:
        print(f"FAILED SHOTS ({len(failed)}): {', '.join(failed)}")
        print("the relay chain is broken at these points; re-run them with "
              "--from N to restore continuity")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
