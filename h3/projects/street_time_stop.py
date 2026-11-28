"""日式街拍时间静止喜剧《止まった一秒》—— 项目定义（25 秒成片 / 11 段生成素材）。

这一版是把已经跑通的 `scripts/shoot_street_stop.py` 固化成标准项目：
`h3 project assets street_time_stop` 出 P1/P2/P3/P5，
`h3 project run street_time_stop --no-assemble` 逐镜出片。
成片不是通用 concat，而是 `scripts/assemble_street_stop.py` 的 12 段 EDL：
冻结近景 S04A 在最终剪辑里改用 S05 的裁切静帧（脸 / 手），因此项目里的 S04A 只作备选。
"""

from __future__ import annotations

import dataclasses

from ..assets import Asset
from ..project import Character, Project, ProjectShot

WOMAN_LOOK = 'a Japanese woman in her late twenties, 165 cm, slender with soft natural curves, an oval face with a soft jawline and a tiny mole under her left eye, clear warm skin with visible pores, minimal natural makeup, dark brown shoulder-length hair with a wispy curtain fringe and slightly tousled ends, one side tucked behind her ear, small silver hoop earrings, wearing an oversized oatmeal ribbed-knit crewneck sweater, charcoal-grey high-waisted straight-cut trousers and white leather low-top sneakers'

MAN_LOOK = 'a Japanese man in his mid-forties, 175 cm, lean and a little slouched, unshaven grey-black stubble, messy short black hair, rectangular tortoiseshell-framed glasses, tired amused eyes, deep laugh lines, wearing a faded olive-green shawl-collar knit cardigan with worn elbows and a small hole at the right elbow, a dark brown crew-neck T-shirt, dark brown straight-cut trousers and old navy-blue canvas sneakers'

BOTTLE_LOOK = 'a clear 500 ml PET water bottle with a white screw cap, a plain pale-blue label band, thin plastic seams and bright specular highlights, half full of water'

ALLEY = 'a narrow Japanese residential back alley on an overcast late-autumn afternoon: grey concrete-block walls on both sides, a low concrete wall on the right, a weathered timber lattice sliding door, a grey concrete utility pole with a transformer and overhead wires, an old silver city bicycle leaning against the left wall, a cast-iron grated storm drain in the asphalt near the right kerb, dry fallen leaves and a few weeds at the wall base, damp asphalt with subtle reflections, the alley receding to a bright overcast vanishing point'

ASSETS = (
    Asset(
        id='P1',
        title='女主 · 半身定妆',
        width=1024, height=576, seed=2101,
        refs=(),
        prompt='Waist-up casting portrait of a Japanese woman in her late twenties, 165 cm, slender with soft natural curves, an oval face with a soft jawline and a tiny mole under her left eye, clear warm skin with visible pores, minimal natural makeup, dark brown shoulder-length hair with a wispy curtain fringe and slightly tousled ends, one side tucked behind her ear, small silver hoop earrings, wearing an oversized oatmeal ribbed-knit crewneck sweater, charcoal-grey high-waisted straight-cut trousers and white leather low-top sneakers, standing in the narrow Tokyo alley, body turned three-quarters to her left, face toward the camera with a calm neutral expression, holding the clear plastic water bottle loosely in her right hand at chest height with the white cap on, soft overcast light from above, the grey concrete wall and a timber lattice door softly blurred behind her, shallow depth of field, 85mm portrait lens',
    ),
    Asset(
        id='P2',
        title='女主 · 全身服装',
        width=1024, height=576, seed=2102,
        refs=('P1',),
        prompt='Full-body reference photograph of the same woman from {P1}, a Japanese woman in her late twenties, 165 cm, slender with soft natural curves, an oval face with a soft jawline and a tiny mole under her left eye, clear warm skin with visible pores, minimal natural makeup, dark brown shoulder-length hair with a wispy curtain fringe and slightly tousled ends, one side tucked behind her ear, small silver hoop earrings, wearing an oversized oatmeal ribbed-knit crewneck sweater, charcoal-grey high-waisted straight-cut trousers and white leather low-top sneakers, standing straight on the damp asphalt of the alley, facing the camera, arms relaxed at her sides, the clear plastic water bottle in her right hand, white sneakers planted shoulder-width apart, the whole outfit visible from head to toe, the grey concrete wall and an old silver bicycle behind her, soft overcast light, 50mm lens',
    ),
    Asset(
        id='P3',
        title='大叔 · 全身定妆',
        width=1024, height=576, seed=2103,
        refs=(),
        prompt='Full-body reference photograph of a Japanese man in his late forties, 178 cm, lean and a little slouched, heavy grey-black stubble, messy short black hair with grey at the temples, rectangular tortoiseshell-framed glasses, deep tired eyes, deep nasolabial folds, a faintly weary sheepish half-smile, wearing a faded olive-green shawl-collar knit cardigan with visibly worn elbows and a small hole at the right elbow, a dark brown crew-neck T-shirt, dark brown straight-cut trousers and old navy-blue canvas sneakers, both hands in his cardigan pockets, a vintage silver pocket-watch chain looping from one pocket, the grey concrete wall and a timber lattice door behind him, soft overcast light, 50mm lens',
    ),
    Asset(
        id='P5',
        title='矿泉水瓶 · 道具',
        width=1024, height=576, seed=2105,
        refs=(),
        prompt='Still-life reference photograph of a clear 500 ml PET water bottle with a white screw cap, a plain pale-blue label band, thin plastic seams and bright specular highlights, half full of water, standing upright on the cast-iron storm drain grate, the white cap screwed on, soft overcast light, shallow depth of field, 100mm macro lens',
    ),
)

SHOTS = (
    ProjectShot(
        id='S01', title='贴地跟拍一镜到底',
        frames=158, seed=2201,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P1', 'P2'), characters=('woman',),
        core='Extreme low-angle tracking shot from directly behind the same woman from {P1}, a Japanese woman in her late twenties, 165 cm, slender with soft natural curves, an oval face with a soft jawline and a tiny mole under her left eye, clear warm skin with visible pores, minimal natural makeup, dark brown shoulder-length hair with a wispy curtain fringe and slightly tousled ends, one side tucked behind her ear, small silver hoop earrings, wearing an oversized oatmeal ribbed-knit crewneck sweater, charcoal-grey high-waisted straight-cut trousers and white leather low-top sneakers, walking away down the narrow Tokyo alley, the camera almost touching the damp asphalt, her white sneakers large in the foreground and her oatmeal sweater and charcoal trousers receding above, the clear plastic water bottle in her right hand, the alley walls and utility pole converging toward a bright overcast vanishing point, a blurred low concrete wall far ahead on the right, 35mm lens',
        video_prompt='integrated_multimodal_description: [Shot 1] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Extreme low-angle tracking shot starting directly behind the woman, camera almost touching the asphalt, her white sneakers stepping toward the lens then away, the camera rises smoothly and continuously up the back of her legs and coat to waist height while she walks, then arcs around her left side to a front three-quarter view as she twists the white cap off the clear plastic bottle with both hands, keeps the cap pinched between her left thumb and index finger, tilts her head back and drinks from the bottle; the camera continues around to her left rear shoulder, her blurred profile and raised bottle in the right foreground, and at the end the focus racks from her face to the far end of the alley where a middle-aged man in an olive cardigan peeks out from behind a low concrete wall and a grey utility pole. The camera move is one continuous silky Steadicam rise and orbit, no cut, no shake, her face and outfit perfectly consistent.\n\noverall_soundscape: soft rubber-soled footsteps on damp asphalt close to the lens, the sharp crack of a plastic bottle cap twisting open, water sloshing gently inside the bottle, a light breeze moving dry leaves, distant Tokyo city hum, faint electricity buzzing in the overhead wires, no dialogue, no music.\n\nnon_diegetic_music: N/A',
        note='一镜到底：贴地正后方 -> 垂直上摇 -> 左侧绕到前侧 45° -> 过肩 -> 拉焦远处大叔',
    ),
    ProjectShot(
        id='S02', title='长焦偷窥',
        frames=39, seed=2202,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P3',), characters=('man',),
        core='Telephoto close-up of the same man from {P1}, a Japanese man in his mid-forties, 175 cm, lean and a little slouched, unshaven grey-black stubble, messy short black hair, rectangular tortoiseshell-framed glasses, tired amused eyes, deep laugh lines, wearing a faded olive-green shawl-collar knit cardigan with worn elbows and a small hole at the right elbow, a dark brown crew-neck T-shirt, dark brown straight-cut trousers and old navy-blue canvas sneakers, crouched low behind the low concrete wall in the alley, only his head and shoulders visible above the wall, his body pressed into the shadow, his eyes locked forward down the alley with intense concentration, a grey concrete utility pole running vertically through the left edge of the frame in soft foreground blur, the concrete wall coping cutting across the bottom of the frame, compressed 100mm lens, shallow depth of field, overcast light',
        video_prompt="integrated_multimodal_description: [Shot 2] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Telephoto close-up of the middle-aged man in the olive cardigan crouched behind the low concrete wall, only his head and shoulders above the coping, a grey utility pole slicing vertically through the left foreground, his eyes fixed on the woman far down the alley, his breathing shallow, one slow blink, the focus rock-solid, the background compressed into soft grey bokeh, the camera locked off with only the faintest handheld breath.\n\noverall_soundscape: a quiet alley, a light breeze, dry leaves scraping asphalt, distant city hum, the man's quiet breathing close to the lens, no dialogue, no music.\n\nnon_diegetic_music: N/A",
        note='100mm 长焦偷窥特写：左侧电线杆竖挡，下方水泥墙沿',
    ),
    ProjectShot(
        id='S03A', title='过肩怀表',
        frames=56, seed=2203,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P3',), characters=('man',),
        core='Over-the-shoulder close shot from behind the same man from {P1}, his blurred grey-black hair and the shoulder of his olive cardigan filling the left foreground, his right hand holding an open vintage silver pocket watch sharply in the centre foreground, a white enamel dial, thin black Roman numerals, blued steel hands and a short silver chain, his thumb resting on the crown, the narrow alley soft behind him, and far down the alley the woman in the oatmeal sweater standing with the clear bottle raised to her lips, small and out of focus, 50mm lens, overcast light',
        video_prompt="integrated_multimodal_description: [Shot 3A] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Tight over-the-shoulder shot behind the man's head, his hair and olive cardigan soft in the left foreground, the open silver pocket watch razor-sharp in the centre of the frame, his thumb presses the crown with a precise click, the second hand stops; at that instant the focus snaps from the watch to the woman far down the alley, the watch going soft and the woman becoming sharp: she is frozen mid-drink with the bottle at her lips, absolutely motionless, a strand of hair suspended, not a single tremor. The camera itself does not move.\n\noverall_soundscape: a tiny metallic click from the watch crown, then the alley ambience cuts to a dead hush, a faint high ringing in the ears, no dialogue, no music.\n\nnon_diegetic_music: N/A",
        note='过肩：左前虚化大叔后脑，中前锐利怀表；8.3s 按表、极速拉焦到远景定格女主',
    ),
    ProjectShot(
        id='S03B', title='坏笑潜出',
        frames=56, seed=2204,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P3',), characters=('man',),
        core='Telephoto medium close-up of the same man from {P1}, a Japanese man in his mid-forties, 175 cm, lean and a little slouched, unshaven grey-black stubble, messy short black hair, rectangular tortoiseshell-framed glasses, tired amused eyes, deep laugh lines, wearing a faded olive-green shawl-collar knit cardigan with worn elbows and a small hole at the right elbow, a dark brown crew-neck T-shirt, dark brown straight-cut trousers and old navy-blue canvas sneakers, half hidden behind the grey utility pole and the low concrete wall in the alley, his face lit softly from above, a sly grin just beginning at the corner of his mouth, his eyes flicking to his left, the pole edge in soft foreground blur on the left, the alley compressed behind him, 100mm lens, overcast light',
        video_prompt='integrated_multimodal_description: [Shot 3B] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Telephoto close-up of the man behind the utility pole, his sly grin widening into a delighted, almost childish smirk, his eyes flick left, then he ducks his head and scuttles sideways out of frame to the left, the olive cardigan bunching at his shoulders, the pole edge sliding across the foreground as he goes, the camera locked off, crisp and stable.\n\noverall_soundscape: the dead hush of frozen time, a faint high ringing, the soft scuff of a canvas shoe and wool sleeve against concrete as he slips away, no dialogue, no music.\n\nnon_diegetic_music: N/A',
        note='硬切：电线杆前景长焦，大叔坏笑、猫腰向左潜出画',
    ),
    ProjectShot(
        id='S04A', title='冻结脸部特写',
        frames=39, seed=2205,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P1',), characters=('woman',),
        core='Extreme close-up of the same frozen woman from {P1}, a Japanese woman in her late twenties, 165 cm, slender with soft natural curves, an oval face with a soft jawline and a tiny mole under her left eye, clear warm skin with visible pores, minimal natural makeup, dark brown shoulder-length hair with a wispy curtain fringe and slightly tousled ends, one side tucked behind her ear, small silver hoop earrings, wearing an oversized oatmeal ribbed-knit crewneck sweater, charcoal-grey high-waisted straight-cut trousers and white leather low-top sneakers, in profile facing frame left, her head tilted back, a clear plastic water bottle pressed to her lips, her right hand wrapped around it, her left hand raised with the small white cap pinched between thumb and index finger, her eyes open and unblinking, a strand of dark hair suspended across her cheek, the grey alley dissolved into soft bokeh behind her, 85mm lens, overcast light, a few dust motes hanging in the air',
        video_prompt='integrated_multimodal_description: [Shot 4A] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Extreme close-up of the woman frozen mid-drink in profile, the bottle at her lips, her eyes open and unblinking, a strand of hair suspended across her cheek, dust motes hanging motionless in the overcast light; she is a statue, absolutely no movement in her face, hands, hair or clothing, only the faintest drift of the camera breathing in place.\n\noverall_soundscape: complete frozen silence, an almost inaudible high-frequency ring, no dialogue, no music.\n\nnon_diegetic_music: N/A',
        note='静止女主侧颜 + 手部极近景：绝对静止',
    ),
    ProjectShot(
        id='S04B', title='舔唇大特写',
        frames=39, seed=2206,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P3',), characters=('man',),
        core="Extreme close-up of the lower half of the same man's face from {P1}, a Japanese man in his mid-forties, 175 cm, lean and a little slouched, unshaven grey-black stubble, messy short black hair, rectangular tortoiseshell-framed glasses, tired amused eyes, deep laugh lines, wearing a faded olive-green shawl-collar knit cardigan with worn elbows and a small hole at the right elbow, a dark brown crew-neck T-shirt, dark brown straight-cut trousers and old navy-blue canvas sneakers, cropped from just below the tortoiseshell glasses to his chin, grey-black stubble, a faint smirk, the tip of his tongue touching his upper lip, the olive cardigan collar soft at the bottom edge, the grey alley completely out of focus behind, 100mm macro lens, overcast light",
        video_prompt="integrated_multimodal_description: [Shot 4B] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Extreme close-up of the lower half of the man's face, stubble and laugh lines in sharp detail, his tongue slowly licks his upper lip once, the corner of his mouth curling into a satisfied smirk, his glasses just at the top edge of the frame, the camera locked off, deadpan and absurdly deliberate.\n\noverall_soundscape: frozen silence, the faint wet sound of a tongue against a lip, no dialogue, no music.\n\nnon_diegetic_music: N/A",
        note='大叔下半张脸舔唇大特写（喜剧误导）',
    ),
    ProjectShot(
        id='S04C', title='贴背逼近',
        frames=73, seed=2207,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P3',), characters=('man',),
        core='Handheld medium-wide shot from directly behind the same man from {P1}, a Japanese man in his mid-forties, 175 cm, lean and a little slouched, unshaven grey-black stubble, messy short black hair, rectangular tortoiseshell-framed glasses, tired amused eyes, deep laugh lines, wearing a faded olive-green shawl-collar knit cardigan with worn elbows and a small hole at the right elbow, a dark brown crew-neck T-shirt, dark brown straight-cut trousers and old navy-blue canvas sneakers, his back and the small hole at his right elbow filling the left-centre foreground, the olive cardigan and dark trousers mid-stride, the narrow alley ahead of him, and a frozen woman in an oatmeal sweater and charcoal trousers standing small in the middle distance with a bottle at her lips, the grey walls and utility pole receding, 35mm lens',
        video_prompt="integrated_multimodal_description: [Shot 4C] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Handheld tracking shot close behind the man's back as he strides eagerly down the alley toward the frozen woman, the camera bobbing with his steps, his cardigan swaying, then the camera slides forward and arcs around his left shoulder into a two-shot: the man stopping in front of the woman, her face still frozen mid-drink, the bottle at her lips, not a hair moving, the man's pleased profile in the left foreground, the grey alley behind them.\n\noverall_soundscape: the dead hush of frozen time, heavy canvas footsteps on asphalt, wool sleeves rustling, a faint high ringing, no dialogue, no music.\n\nnon_diegetic_music: N/A",
        note='手持贴背跟拍大叔逼近，绕肩切入双人对峙',
    ),
    ProjectShot(
        id='S05', title='抽瓶倒水',
        frames=56, seed=2208,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P2',), characters=('woman',),
        core="Over-the-shoulder medium two-shot, a blurred olive-cardigan shoulder and the back of a grey-black-haired man's head filling the left foreground, the frozen woman from {P1} sharp on the right with a clear plastic water bottle still at her lips, her right hand around it, her left hand holding a small white cap, the narrow alley behind them in soft focus, 50mm lens, overcast light",
        video_prompt="integrated_multimodal_description: [Shot 5] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Over-the-shoulder two-shot: the man's blurred shoulder in the left foreground, the frozen woman sharp on the right, the bottle at her lips. He reaches out with his right hand and calmly pulls the bottle straight out of her fingers; her hand remains curled in an empty grip, her other hand still pinching the white cap, her face and eyes absolutely unchanged. He tilts the bottle and pours the remaining water out onto the asphalt, then drops the empty bottle toward the iron drain grate at their feet; the camera dips down with the falling bottle at the very end.\n\noverall_soundscape: frozen silence, a dry plastic creak as the bottle is pulled from her fingers, water splashing thinly onto asphalt, the hollow clatter of an empty bottle hitting an iron grate, no dialogue, no music.\n\nnon_diegetic_music: N/A",
        note='过肩双人中近景：淡定抽瓶、倒水、丢向井盖；17.4 下切地面',
    ),
    ProjectShot(
        id='S06A', title='蚂蚁视角踩瓶',
        frames=39, seed=2209,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P5',), characters=(),
        core="Ant's-eye macro shot at asphalt level: the empty clear plastic bottle from {P1} lying on its side across the cast-iron storm drain grate in the alley, the white cap gone, a little water beaded on the grate, the toe of an old navy-blue canvas shoe entering the frame from the top right, the grey wall and kerb blurred far behind, 35mm lens almost touching the ground, overcast light, extreme low angle",
        video_prompt="integrated_multimodal_description: [Shot 6A] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Ant's-eye macro shot at asphalt level, the empty plastic bottle lying across the iron grate, the old navy canvas shoe entering from the top right and stamping down hard; the bottle collapses flat with a sharp crunch, creases buckling, a few drops of water jumping off the grate, the shoe grinding once, then lifting away, the flattened bottle rocking slightly, the camera locked low and close, shallow depth of field.\n\noverall_soundscape: frozen silence, then a loud hollow plastic crunch as the bottle flattens under the canvas sole, the iron grate ringing faintly, a few water droplets ticking on metal, no dialogue, no music.\n\nnon_diegetic_music: N/A",
        note='蚂蚁视角微距：空瓶横躺井盖，帆布鞋一脚踩扁（18.2s）',
    ),
    ProjectShot(
        id='S06B', title='捡瓶小跑',
        frames=73, seed=2210,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P3',), characters=('man',),
        core="Ultra-low-angle wide shot from asphalt level in the alley: in the left foreground the same man from {P1} is bent over, one hand closing on a crushed, flattened clear plastic bottle beside the iron grate, the bottle crumpled into a flat twisted sheet with sharp white creases and a torn pale-blue label, his olive cardigan and dark trousers filling the left side; in the middle distance a pair of white leather sneakers and charcoal trouser cuffs stand planted on the asphalt, the frozen woman's feet absolutely still and the bottle missing from her hand, the alley receding behind her, 35mm lens, deep focus, overcast light",
        video_prompt="integrated_multimodal_description: [Shot 6B] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Ultra-low-angle wide shot from asphalt level: the man in the left foreground snatches up the flattened plastic bottle, straightens with a satisfied little bounce, turns and jogs away down the alley, his cardigan flapping, shrinking into the bright vanishing point; in the middle distance the frozen woman's white sneakers and charcoal trouser cuffs remain absolutely still, not a single shift of weight, the camera locked at ground level, deep focus.\n\noverall_soundscape: frozen silence, the crisp plastic crackle of the flattened bottle being picked up, quick canvas footsteps receding on asphalt, a faint high ringing, no dialogue, no music.\n\nnon_diegetic_music: N/A",
        note='贴地超低角双层纵深：大叔捡扁瓶小跑远去，中景女主双脚静止',
    ),
    ProjectShot(
        id='S07', title='时间恢复',
        frames=107, seed=2211,
        width=1024, height=576, video_res=(1024, 576),
        refs=('P1',), characters=('woman',),
        core='Full-body low-angle shot from behind the same woman from {P1}, a Japanese woman in her late twenties, 165 cm, slender with soft natural curves, an oval face with a soft jawline and a tiny mole under her left eye, clear warm skin with visible pores, minimal natural makeup, dark brown shoulder-length hair with a wispy curtain fringe and slightly tousled ends, one side tucked behind her ear, small silver hoop earrings, wearing an oversized oatmeal ribbed-knit crewneck sweater, charcoal-grey high-waisted straight-cut trousers and white leather low-top sneakers, she stands upright on the damp asphalt of the alley with her knees straight, her full height stretching from her white sneakers at the bottom edge of the frame to her dark hair near the top edge, her right hand hanging empty at her side, her left hand raised at chest height with a small white bottle cap pinched between thumb and index finger, the clear bottle is gone, the grey walls and utility pole receding ahead of her, 35mm lens close to the ground, overcast light',
        video_prompt="integrated_multimodal_description: [Shot 7] Live-action Japanese street-photography film, a real 35mm frame from a deadpan everyday comedy. Low-angle shot from behind the woman's legs: time snaps back on, she takes half a step forward and jolts to a stop, the camera rises smoothly from her feet to her waist and arcs around to her front-side face as she looks down at her empty right hand, then at the small white bottle cap pinched in her left fingers; her expression passes from blank confusion to flat disbelief, she tucks a loose strand of hair behind her ear with her free hand, looks up the empty alley, then back at the cap, utterly baffled. Her face and outfit stay consistent, the bottle is gone, only the white cap remains.\n\noverall_soundscape: the alley ambience rushes back in, a light breeze, dry leaves, distant city hum, one soft scuff of a sneaker stopping on asphalt, a tiny plastic tick from the cap between her fingers, no dialogue, no music.\n\nnon_diegetic_music: N/A",
        note='镜像低角上摇：时间恢复，女主看空手与白瓶盖，撩发错愕收尾',
    ),
)

_MOTION = {
    "S01": "the camera rises from the asphalt and orbits left to the front while she twists the cap off and drinks, then racks focus to the man at the far wall",
    "S02": "the man holds utterly still behind the wall, one slow blink, his eyes locked down the alley",
    "S03A": "his thumb presses the crown, the watch stops, and the focus snaps to the frozen woman",
    "S03B": "his grin widens, he ducks left and scuttles out of frame",
    "S04A": "her face, hands and hair stay perfectly still; only a barely perceptible camera push",
    "S04B": "his tongue slowly licks his upper lip, the corner of his mouth curling into a smirk",
    "S04C": "handheld follow as he strides toward her, the camera arcing around his shoulder into a two-shot",
    "S05": "he pulls the bottle from her fingers, pours the water out and drops the empty bottle",
    "S06A": "the canvas shoe stamps down, the bottle crumples flat, the shoe grinds once and lifts",
    "S06B": "he snatches up the flat bottle, stands and jogs away; her feet stay planted",
    "S07": "time resumes, she half-steps and stops, looks at her empty hand and the cap, then tucks her hair",
}

SHOTS = tuple(dataclasses.replace(s, motion=_MOTION[s.id]) for s in SHOTS)

PROJECT = Project(
    name="street_time_stop",
    title="止まった一秒 · 日式街拍时间静止",
    shots=SHOTS,
    style="street-time-stop",
    assets=ASSETS,
    asset_refs=("P1","P2","P3","P5"),
    characters=(
        Character(id="woman", look=WOMAN_LOOK, anchor="P1"),
        Character(id="man", look=MAN_LOOK, anchor="P3"),
    ),
    target_lufs=-18.0,
    note=(
        "11 段生成素材 / 735 帧 / 30.625s；成片由 scripts/assemble_street_stop.py 裁到 25.000s。\n\n"
        "8.5s 的拉焦在最终剪辑里用硬切 + 冻结近景 + 音乐骤停实现；18.26s 踩瓶；21.5s 恢复。\n\n"
        "S04A 的 H3 版本会保留白瓶盖在嘴边，最终成片改用 S05 裁切静帧；重跑项目时请以装配脚本为准。"
    ),
)
