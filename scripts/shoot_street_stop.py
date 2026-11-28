"""日式街拍时间静止喜剧《止まった一秒》——本地 MiniMax H3 拍摄脚本。

用法（两阶段，避免图像/视频模型来回换入换出）：

    python scripts/shoot_street_stop.py --stage assets
    python scripts/shoot_street_stop.py --stage frames --ref-max-side 640
    python scripts/shoot_street_stop.py --stage videos
    python scripts/shoot_street_stop.py --stage all

产物：
    work/clip/street/P*.png      角色 / 场景 / 道具锚点
    work/clip/street/S*.png      每镜首帧
    work/clip/street/S*.mp4      每镜视频（含 H3 原生音效）

本片是「覆盖拍摄」：镜头之间是硬切，不做末帧接力，所有镜头各自挂角色锚点。
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from h3.client import ComfyClient  # noqa: E402
from h3.clip import run_clip  # noqa: E402
from h3.config import Settings  # noqa: E402
from h3.prompts import resolve_style_pack  # noqa: E402

STYLE = resolve_style_pack("street-time-stop")

# ---------------------------------------------------------------------------
# 角色圣经：逐字复用，避免每个镜头各长一张脸
# ---------------------------------------------------------------------------

WOMAN = (
    "a Japanese woman in her late twenties, 165 cm, slender with soft natural curves, "
    "an oval face with a soft jawline and a tiny mole under her left eye, clear warm skin "
    "with visible pores, minimal natural makeup, dark brown shoulder-length hair with a "
    "wispy curtain fringe and slightly tousled ends, one side tucked behind her ear, "
    "small silver hoop earrings, wearing an oversized oatmeal ribbed-knit crewneck sweater, "
    "charcoal-grey high-waisted straight-cut trousers and white leather low-top sneakers"
)

MAN = (
    "a Japanese man in his mid-forties, 175 cm, lean and a little slouched, unshaven "
    "grey-black stubble, messy short black hair, rectangular tortoiseshell-framed glasses, "
    "tired amused eyes, deep laugh lines, wearing a faded olive-green shawl-collar knit "
    "cardigan with worn elbows and a small hole at the right elbow, a dark brown crew-neck "
    "T-shirt, dark brown straight-cut trousers and old navy-blue canvas sneakers"
)

BOTTLE = (
    "a clear 500 ml PET water bottle with a white screw cap, a plain pale-blue label band, "
    "thin plastic seams and bright specular highlights, half full of water"
)

WATCH = (
    "a vintage silver pocket watch with an engraved hinged lid, a white enamel dial, thin "
    "black Roman numerals, blued steel hands and a short silver chain"
)

ALLEY = (
    "a narrow Japanese residential back alley on an overcast late-autumn afternoon: grey "
    "concrete-block walls on both sides, a low concrete wall on the right, a weathered timber "
    "lattice sliding door, a grey concrete utility pole with a transformer and overhead wires, "
    "an old silver city bicycle leaning against the left wall, a cast-iron grated storm drain "
    "in the asphalt near the right kerb, dry fallen leaves and a few weeds at the wall base, "
    "damp asphalt with subtle reflections, the alley receding to a bright overcast vanishing point"
)

# ---------------------------------------------------------------------------
# 资产锚点
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AssetSpec:
    id: str
    core: str
    seed: int
    refs: tuple[str, ...] = ()
    width: int = 1024
    height: int = 576


ASSETS: tuple[AssetSpec, ...] = (
    AssetSpec(
        id="P1",
        seed=2101,
        core=(
            f"Waist-up casting portrait of {WOMAN}, standing in the narrow Tokyo alley, body "
            "turned three-quarters to her left, face toward the camera with a calm neutral "
            "expression, holding the clear plastic water bottle loosely in her right hand at "
            "chest height with the white cap on, soft overcast light from above, the grey "
            "concrete wall and a timber lattice door softly blurred behind her, shallow depth "
            "of field, 85mm portrait lens"
        ),
    ),
    AssetSpec(
        id="P2",
        seed=2102,
        refs=("P1",),
        core=(
            f"Full-body reference photograph of the same woman from {{P1}}, {WOMAN}, standing "
            "straight on the damp asphalt of the alley, facing the camera, arms relaxed at her "
            "sides, the clear plastic water bottle in her right hand, white sneakers planted "
            "shoulder-width apart, the whole outfit visible from head to toe, the grey concrete "
            "wall and an old silver bicycle behind her, soft overcast light, 50mm lens"
        ),
    ),
    AssetSpec(
        id="P3",
        seed=2103,
        core=(
            "Full-body reference photograph of a Japanese man in his late forties, 178 cm, lean and "
            "a little slouched, heavy grey-black stubble, messy short black hair with grey at the "
            "temples, rectangular tortoiseshell-framed glasses, deep tired eyes, deep nasolabial "
            "folds, a faintly weary sheepish half-smile, wearing a faded olive-green shawl-collar "
            "knit cardigan with visibly worn elbows and a small hole at the right elbow, a dark "
            "brown crew-neck T-shirt, dark brown straight-cut trousers and old navy-blue canvas "
            "sneakers, both hands in his cardigan pockets, a vintage silver pocket-watch chain "
            "looping from one pocket, the grey concrete wall and a timber lattice door behind him, "
            "soft overcast light, 50mm lens"
        ),
    ),
    AssetSpec(
        id="P4",
        seed=2114,
        core=(
            "Wide architectural street photograph of a deserted narrow Tokyo residential back alley, "
            "the frame filled from edge to edge with grey concrete-block walls, damp asphalt, a low "
            "concrete wall on the right, a weathered timber lattice sliding door, a grey concrete "
            "utility pole with overhead wires, an old silver city bicycle leaning against the left "
            "wall and a cast-iron grated storm drain near the right kerb, dry fallen leaves, the "
            "alley receding to a bright overcast vanishing point, soft 5200K overcast light, 35mm "
            "lens, deep focus"
        ),
    ),
    AssetSpec(
        id="P5",
        seed=2105,
        core=(
            f"Still-life reference photograph of {BOTTLE}, standing upright on the cast-iron storm "
            "drain grate, the white cap screwed on, soft overcast light, shallow depth of field, "
            "100mm macro lens"
        ),
    ),
    AssetSpec(
        id="P7",
        seed=2117,
        core=(
            f"Extreme close-up product photograph of {WATCH}, the open watch filling most of the "
            "frame and lying on a plain grey concrete ledge, the white enamel dial, thin black Roman "
            "numerals and blued steel hands in sharp focus, the silver chain coiled beside the case, "
            "soft overcast light, shallow depth of field, 100mm macro lens"
        ),
    ),
)

# ---------------------------------------------------------------------------
# 镜头表
# ---------------------------------------------------------------------------

FRAME_W, FRAME_H = 1024, 576


@dataclass(frozen=True)
class ShotSpec:
    id: str
    core: str
    video_prompt: str
    frames: int
    seed: int
    refs: tuple[str, ...] = ()
    target: float = 0.0
    note: str = ""


SHOTS: tuple[ShotSpec, ...] = (
    ShotSpec(
        id="S01",
        frames=158,  # 6.583s
        seed=2201,
        target=6.5,
        refs=("P1", "P2"),
        note="一镜到底：贴地正后方 -> 垂直上摇 -> 左侧绕到前侧 45° -> 过肩 -> 拉焦远处大叔",
        core=(
            "Extreme low-angle tracking shot from directly behind the same woman from {P1}, "
            f"{WOMAN}, walking away down the narrow Tokyo alley, the camera almost "
            "touching the damp asphalt, her white sneakers large in the foreground and her "
            "oatmeal sweater and charcoal trousers receding above, the clear plastic water bottle "
            "in her right hand, the alley walls and utility pole converging toward a bright "
            "overcast vanishing point, a blurred low concrete wall far ahead on the right, 35mm lens"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 1] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Extreme low-angle tracking "
            "shot starting directly behind the woman, camera almost touching the asphalt, her "
            "white sneakers stepping toward the lens then away, the camera rises smoothly and "
            "continuously up the back of her legs and coat to waist height while she walks, then "
            "arcs around her left side to a front three-quarter view as she twists the white cap "
            "off the clear plastic bottle with both hands, keeps the cap pinched between her left "
            "thumb and index finger, tilts her head back and drinks from the bottle; the camera "
            "continues around to her left rear shoulder, her blurred profile and raised bottle in "
            "the right foreground, and at the end the focus racks from her face to the far end of "
            "the alley where a middle-aged man in an olive cardigan peeks out from behind a low "
            "concrete wall and a grey utility pole. The camera move is one continuous silky "
            "Steadicam rise and orbit, no cut, no shake, her face and outfit perfectly consistent.\n\n"
            "overall_soundscape: soft rubber-soled footsteps on damp asphalt close to the lens, "
            "the sharp crack of a plastic bottle cap twisting open, water sloshing gently inside "
            "the bottle, a light breeze moving dry leaves, distant Tokyo city hum, faint "
            "electricity buzzing in the overhead wires, no dialogue, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    ShotSpec(
        id="S02",
        frames=39,  # 1.625s -> 1.0s
        seed=2202,
        target=1.0,
        refs=("P3",),
        note="100mm 长焦偷窥特写：左侧电线杆竖挡，下方水泥墙沿",
        core=(
            "Telephoto close-up of the same man from {P1}, "
            f"{MAN}, crouched low behind the low concrete wall in the alley, only his "
            "head and shoulders visible above the wall, his body pressed into the shadow, his eyes "
            "locked forward down the alley with intense concentration, a grey concrete utility pole "
            "running vertically through the left edge of the frame in soft foreground blur, the "
            "concrete wall coping cutting across the bottom of the frame, compressed 100mm lens, "
            "shallow depth of field, overcast light"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 2] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Telephoto close-up of the "
            "middle-aged man in the olive cardigan crouched behind the low concrete wall, only his "
            "head and shoulders above the coping, a grey utility pole slicing vertically through "
            "the left foreground, his eyes fixed on the woman far down the alley, his breathing "
            "shallow, one slow blink, the focus rock-solid, the background compressed into soft "
            "grey bokeh, the camera locked off with only the faintest handheld breath.\n\n"
            "overall_soundscape: a quiet alley, a light breeze, dry leaves scraping asphalt, "
            "distant city hum, the man's quiet breathing close to the lens, no dialogue, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    ShotSpec(
        id="S03A",
        frames=56,  # 2.333s -> 2.1s
        seed=2203,
        target=2.1,
        refs=("P3",),
        note="过肩：左前虚化大叔后脑，中前锐利怀表；8.3s 按表、极速拉焦到远景定格女主",
        core=(
            "Over-the-shoulder close shot from behind the same man from {P1}, his blurred grey-black "
            "hair and the shoulder of his olive cardigan filling the left foreground, his right hand "
            "holding an open vintage silver pocket watch sharply in the centre foreground, a white "
            "enamel dial, thin black Roman numerals, blued steel hands and a short silver chain, his "
            "thumb resting on the crown, the narrow alley soft behind him, "
            "and far down the alley the woman in the oatmeal sweater standing with the clear bottle "
            "raised to her lips, small and out of focus, 50mm lens, overcast light"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 3A] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Tight over-the-shoulder shot "
            "behind the man's head, his hair and olive cardigan soft in the left foreground, the "
            "open silver pocket watch razor-sharp in the centre of the frame, his thumb presses the "
            "crown with a precise click, the second hand stops; at that instant the focus snaps "
            "from the watch to the woman far down the alley, the watch going soft and the woman "
            "becoming sharp: she is frozen mid-drink with the bottle at her lips, absolutely "
            "motionless, a strand of hair suspended, not a single tremor. The camera itself does "
            "not move.\n\n"
            "overall_soundscape: a tiny metallic click from the watch crown, then the alley ambience "
            "cuts to a dead hush, a faint high ringing in the ears, no dialogue, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    ShotSpec(
        id="S03B",
        frames=56,  # 2.333s -> 1.9s
        seed=2204,
        target=1.9,
        refs=("P3",),
        note="硬切：电线杆前景长焦，大叔坏笑、猫腰向左潜出画",
        core=(
            "Telephoto medium close-up of the same man from {P1}, "
            f"{MAN}, half hidden behind the grey utility pole and the low concrete wall in the alley, "
            "his face lit softly from above, a sly grin just beginning at the corner of "
            "his mouth, his eyes flicking to his left, the pole edge in soft foreground blur on the "
            "left, the alley compressed behind him, 100mm lens, overcast light"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 3B] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Telephoto close-up of the man "
            "behind the utility pole, his sly grin widening into a delighted, almost childish smirk, "
            "his eyes flick left, then he ducks his head and scuttles sideways out of frame to the "
            "left, the olive cardigan bunching at his shoulders, the pole edge sliding across the "
            "foreground as he goes, the camera locked off, crisp and stable.\n\n"
            "overall_soundscape: the dead hush of frozen time, a faint high ringing, the soft scuff "
            "of a canvas shoe and wool sleeve against concrete as he slips away, no dialogue, no "
            "music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    ShotSpec(
        id="S04A",
        frames=39,  # 1.625s -> 1.0s
        seed=2205,
        target=1.0,
        refs=("P1",),
        note="静止女主侧颜 + 手部极近景：绝对静止",
        core=(
            "Extreme close-up of the same frozen woman from {P1}, "
            f"{WOMAN}, in profile facing frame left, her head tilted back, a clear plastic water bottle "
            "pressed to her lips, her right hand wrapped around it, her left hand raised "
            "with the small white cap pinched between thumb and index finger, her eyes open and "
            "unblinking, a strand of dark hair suspended across her cheek, the grey alley dissolved "
            "into soft bokeh behind her, 85mm lens, overcast light, a few dust motes hanging in the air"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 4A] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Extreme close-up of the woman "
            "frozen mid-drink in profile, the bottle at her lips, her eyes open and unblinking, a "
            "strand of hair suspended across her cheek, dust motes hanging motionless in the "
            "overcast light; she is a statue, absolutely no movement in her face, hands, hair or "
            "clothing, only the faintest drift of the camera breathing in place.\n\n"
            "overall_soundscape: complete frozen silence, an almost inaudible high-frequency ring, "
            "no dialogue, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    ShotSpec(
        id="S04B",
        frames=39,  # 1.625s -> 1.0s
        seed=2206,
        target=1.0,
        refs=("P3",),
        note="大叔下半张脸舔唇大特写（喜剧误导）",
        core=(
            "Extreme close-up of the lower half of the same man's face from {P1}, "
            f"{MAN}, cropped from just below the tortoiseshell glasses to his chin, grey-black "
            "stubble, a faint smirk, the tip of his tongue touching his upper lip, the olive "
            "cardigan collar soft at the bottom edge, the grey alley completely out of focus behind, "
            "100mm macro lens, overcast light"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 4B] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Extreme close-up of the lower "
            "half of the man's face, stubble and laugh lines in sharp detail, his tongue slowly "
            "licks his upper lip once, the corner of his mouth curling into a satisfied smirk, his "
            "glasses just at the top edge of the frame, the camera locked off, deadpan and absurdly "
            "deliberate.\n\n"
            "overall_soundscape: frozen silence, the faint wet sound of a tongue against a lip, no "
            "dialogue, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    ShotSpec(
        id="S04C",
        frames=73,  # 3.042s -> 2.5s
        seed=2207,
        target=2.5,
        refs=("P3",),
        note="手持贴背跟拍大叔逼近，绕肩切入双人对峙",
        core=(
            "Handheld medium-wide shot from directly behind the same man from {P1}, "
            f"{MAN}, his back and the small hole at his right elbow filling the left-centre "
            "foreground, the olive cardigan and dark trousers mid-stride, the narrow alley "
            "ahead of him, and a frozen woman in an oatmeal sweater and charcoal trousers standing "
            "small in the middle distance with a bottle at her lips, the grey walls and utility pole "
            "receding, 35mm lens"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 4C] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Handheld tracking shot close "
            "behind the man's back as he strides eagerly down the alley toward the frozen woman, "
            "the camera bobbing with his steps, his cardigan swaying, then the camera slides forward "
            "and arcs around his left shoulder into a two-shot: the man stopping in front of the "
            "woman, her face still frozen mid-drink, the bottle at her lips, not a hair moving, the "
            "man's pleased profile in the left foreground, the grey alley behind them.\n\n"
            "overall_soundscape: the dead hush of frozen time, heavy canvas footsteps on asphalt, "
            "wool sleeves rustling, a faint high ringing, no dialogue, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    ShotSpec(
        id="S05",
        frames=56,  # 2.333s -> 1.8s
        seed=2208,
        target=1.8,
        refs=("P2",),
        note="过肩双人中近景：淡定抽瓶、倒水、丢向井盖；17.4 下切地面",
        core=(
            "Over-the-shoulder medium two-shot, a blurred olive-cardigan shoulder and the back of a "
            "grey-black-haired man's head filling the left foreground, the frozen woman from {P1} "
            "sharp on the right with a clear plastic water bottle still at her lips, her right hand "
            "around it, her left hand holding a small white cap, the narrow alley behind them in soft "
            "focus, 50mm lens, overcast light"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 5] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Over-the-shoulder two-shot: "
            "the man's blurred shoulder in the left foreground, the frozen woman sharp on the "
            "right, the bottle at her lips. He reaches out with his right hand and calmly pulls the "
            "bottle straight out of her fingers; her hand remains curled in an empty grip, her other "
            "hand still pinching the white cap, her face and eyes absolutely unchanged. He tilts "
            "the bottle and pours the remaining water out onto the asphalt, then drops the empty "
            "bottle toward the iron drain grate at their feet; the camera dips down with the falling "
            "bottle at the very end.\n\n"
            "overall_soundscape: frozen silence, a dry plastic creak as the bottle is pulled from her "
            "fingers, water splashing thinly onto asphalt, the hollow clatter of an empty bottle "
            "hitting an iron grate, no dialogue, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    ShotSpec(
        id="S06A",
        frames=39,  # 1.625s -> 1.0s
        seed=2209,
        target=1.0,
        refs=("P5",),
        note="蚂蚁视角微距：空瓶横躺井盖，帆布鞋一脚踩扁（18.2s）",
        core=(
            "Ant's-eye macro shot at asphalt level: the empty clear plastic bottle from {P1} lying "
            "on its side across the cast-iron storm drain grate in the alley, the white "
            "cap gone, a little water beaded on the grate, the toe of an old navy-blue canvas shoe "
            "entering the frame from the top right, the grey wall and kerb blurred far behind, 35mm "
            "lens almost touching the ground, overcast light, extreme low angle"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 6A] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Ant's-eye macro shot at "
            "asphalt level, the empty plastic bottle lying across the iron grate, the old navy "
            "canvas shoe entering from the top right and stamping down hard; the bottle collapses "
            "flat with a sharp crunch, creases buckling, a few drops of water jumping off the "
            "grate, the shoe grinding once, then lifting away, the flattened bottle rocking "
            "slightly, the camera locked low and close, shallow depth of field.\n\n"
            "overall_soundscape: frozen silence, then a loud hollow plastic crunch as the bottle "
            "flattens under the canvas sole, the iron grate ringing faintly, a few water droplets "
            "ticking on metal, no dialogue, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    ShotSpec(
        id="S06B",
        frames=73,  # 3.042s -> 2.7s
        seed=2210,
        target=2.7,
        refs=("P3",),
        note="贴地超低角双层纵深：大叔捡扁瓶小跑远去，中景女主双脚静止",
        core=(
            "Ultra-low-angle wide shot from asphalt level in the alley: in the left "
            "foreground the same man from {P1} is bent over, one hand closing on a crushed, "
            "flattened clear plastic bottle beside the iron grate, the bottle crumpled into a flat "
            "twisted sheet with sharp white creases and a torn pale-blue label, his olive cardigan "
            "and dark trousers filling the left side; in the middle distance a pair of white leather "
            "sneakers and charcoal trouser "
            "cuffs stand planted on the asphalt, the frozen woman's feet absolutely still and the "
            "bottle missing from her hand, the alley receding behind her, 35mm lens, deep focus, "
            "overcast light"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 6B] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Ultra-low-angle wide shot from "
            "asphalt level: the man in the left foreground snatches up the flattened plastic bottle, "
            "straightens with a satisfied little bounce, turns and jogs away down the alley, his "
            "cardigan flapping, shrinking into the bright vanishing point; in the middle distance "
            "the frozen woman's white sneakers and charcoal trouser cuffs remain absolutely still, "
            "not a single shift of weight, the camera locked at ground level, deep focus.\n\n"
            "overall_soundscape: frozen silence, the crisp plastic crackle of the flattened bottle "
            "being picked up, quick canvas footsteps receding on asphalt, a faint high ringing, no "
            "dialogue, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
    ShotSpec(
        id="S07",
        frames=107,  # 4.458s -> 3.5s
        seed=2211,
        target=3.5,
        refs=("P1",),
        note="镜像低角上摇：时间恢复，女主看空手与白瓶盖，撩发错愕收尾",
        core=(
            "Full-body low-angle shot from behind the same woman from {P1}, "
            f"{WOMAN}, she stands upright on the damp asphalt of the alley with her knees straight, "
            "her full height stretching from her white sneakers at the bottom edge of the frame to "
            "her dark hair near the top edge, her right hand hanging empty at her side, her left "
            "hand raised at chest height with a small white bottle cap pinched between thumb and "
            "index finger, the clear bottle is gone, the grey walls and utility pole receding ahead "
            "of her, 35mm lens close to the ground, overcast light"
        ),
        video_prompt=(
            "integrated_multimodal_description: [Shot 7] Live-action Japanese street-photography "
            "film, a real 35mm frame from a deadpan everyday comedy. Low-angle shot from behind the "
            "woman's legs: time snaps back on, she takes half a step forward and jolts to a stop, "
            "the camera rises smoothly from her feet to her waist and arcs around to her front-side "
            "face as she looks down at her empty right hand, then at the small white bottle cap "
            "pinched in her left fingers; her expression passes from blank confusion to flat "
            "disbelief, she tucks a loose strand of hair behind her ear with her free hand, looks "
            "up the empty alley, then back at the cap, utterly baffled. Her face and outfit stay "
            "consistent, the bottle is gone, only the white cap remains.\n\n"
            "overall_soundscape: the alley ambience rushes back in, a light breeze, dry leaves, "
            "distant city hum, one soft scuff of a sneaker stopping on asphalt, a tiny plastic tick "
            "from the cap between her fingers, no dialogue, no music.\n\n"
            "non_diegetic_music: N/A"
        ),
    ),
)


# ---------------------------------------------------------------------------
# 执行
# ---------------------------------------------------------------------------


def asset_path(settings: Settings, asset_id: str) -> Path:
    return settings.clips_dir / "street" / f"{asset_id}.png"


def frame_path(settings: Settings, shot_id: str) -> Path:
    return settings.clips_dir / "street" / f"{shot_id}.png"


def run_assets(settings: Settings, client: ComfyClient, only: set[str] | None, force: bool = False) -> None:
    for spec in ASSETS:
        if only and spec.id not in only:
            continue
        if asset_path(settings, spec.id).is_file() and not force:
            print(f"asset {spec.id} 已存在，跳过（--force 重跑）")
            continue
        refs = [asset_path(settings, r) for r in spec.refs]
        missing = [str(p) for p in refs if not p.is_file()]
        if missing:
            raise SystemExit(f"{spec.id} 缺参考图：{missing}")
        print(f"\n=== asset {spec.id} ({spec.width}x{spec.height}) ===")
        result = run_clip(
            client,
            settings,
            core=spec.core,
            name=f"street/{spec.id}",
            refs=refs,
            seed=spec.seed,
            width=spec.width,
            height=spec.height,
            style=STYLE,
            image_only=True,
            skip_existing=True,
            ref_max_side=settings.ref_max_side,
            log=lambda s: print(s),
        )
        print(f"  ok={result.ok} video={result.video} detail={result.detail}")


def run_frames(settings: Settings, client: ComfyClient, only: set[str] | None, force: bool = False) -> None:
    for spec in SHOTS:
        if only and spec.id not in only:
            continue
        if frame_path(settings, spec.id).is_file() and not force:
            print(f"frame {spec.id} 已存在，跳过（--force 重跑）")
            continue
        refs = [asset_path(settings, r) for r in spec.refs]
        missing = [str(p) for p in refs if not p.is_file()]
        if missing:
            raise SystemExit(f"{spec.id} 缺参考图：{missing}")
        print(f"\n=== frame {spec.id} ({len(spec.refs)} refs) ===")
        result = run_clip(
            client,
            settings,
            core=spec.core,
            name=f"street/{spec.id}",
            refs=refs,
            frames=spec.frames,
            seed=spec.seed,
            width=FRAME_W,
            height=FRAME_H,
            video_res=(FRAME_W, FRAME_H),
            style=STYLE,
            image_only=True,
            skip_existing=True,
            ref_max_side=settings.ref_max_side,
            log=lambda s: print(s),
        )
        print(f"  ok={result.ok} video={result.video} detail={result.detail}")


def run_videos(settings: Settings, client: ComfyClient, only: set[str] | None) -> None:
    for spec in SHOTS:
        if only and spec.id not in only:
            continue
        if not frame_path(settings, spec.id).is_file():
            raise SystemExit(f"{spec.id} 缺首帧 {frame_path(settings, spec.id)}")
        print(f"\n=== video {spec.id} ({spec.frames} frames) ===")
        result = run_clip(
            client,
            settings,
            core=spec.core,
            name=f"street/{spec.id}",
            frames=spec.frames,
            seed=spec.seed,
            width=FRAME_W,
            height=FRAME_H,
            video_res=(FRAME_W, FRAME_H),
            style=STYLE,
            video_prompt=spec.video_prompt,
            skip_image=True,
            skip_existing=True,
            ref_max_side=settings.ref_max_side,
            log=lambda s: print(s),
        )
        print(f"  ok={result.ok} video={result.video} detail={result.detail}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=("assets", "frames", "videos", "all"), default="all")
    parser.add_argument("--only", default="", help="逗号分隔的 id")
    parser.add_argument("--force", action="store_true", help="已存在的图也重跑")
    parser.add_argument("--ref-max-side", type=int, default=640)
    parser.add_argument("--server", default="http://127.0.0.1:8188")
    parser.add_argument("--work-dir", default=str(ROOT / "work"))
    args = parser.parse_args()

    settings = Settings(
        work_dir=Path(args.work_dir),
        server=args.server,
        ref_max_side=args.ref_max_side,
        timeout=3600,
    )
    settings.ensure_dirs()
    (settings.clips_dir / "street").mkdir(parents=True, exist_ok=True)
    client = ComfyClient(settings.server, timeout=120)
    if not client.ping():
        raise SystemExit(f"ComfyUI 不在线：{settings.server}")

    only = {x.strip().upper() for x in args.only.split(",") if x.strip()} or None
    if args.stage in ("assets", "all"):
        run_assets(settings, client, only, args.force)
    if args.stage in ("frames", "all"):
        run_frames(settings, client, only, args.force)
    if args.stage in ("videos", "all"):
        run_videos(settings, client, only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
