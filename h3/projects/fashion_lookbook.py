"""ONE HIT · SS26 造型手册（15 秒 / 16:9 / 24fps / 10 段）

**这一段要拍什么**
----------------
不是叙事，是一本会动的造型手册：固定机位 → 文字显现 → 特写 → 八套造型快切
→ 收尾主视觉。全片只有一个人、一个中心、一个节奏（160 BPM，1.5 秒一小节，
也就是每 3.0 秒两刀、每 1.5 秒一刀）。

**分辨率**
--------
剧照 1024×576（两张主视觉 1536×864），视频段 1280×736 —— 8 GB 卡能连续跑完 39 帧的
上限档位。成片 1080p 是 1.5× 上采样（早期 1024×576 那版是 1.875×，细节全糊在放大里）。

**为什么是「剧照 + 图生视频」而不是「提示词直接出视频」**
----------------------------------------------------
造型手册的命门是**同一个人换了八套衣服还是同一个人**。让视频模型每次从
提示词重新想象一张脸，八次就是八个人。所以这一条走两段式：

1. ``A0`` 先出一张**特写定妆照**，把脸、肤色、骨相、痣的位置钉死；
2. ``A1``–``A9`` 全部以 ``A0`` 为参考图出**造型剧照**（每套造型一张，
   构图、灯光、背景都在这一步定下来，看片不合格就只重出这一张）；
3. 视频阶段把剧照**直接当首帧**喂给 H3（``--skip-image``），模型只负责
   头发、布料、重心、呼吸这些「活」的部分。

这样人物的连续性由一张图锁住，而不是靠八段视频各自碰运气。代价是镜头运动
得靠后期做（推、拉、冻结），但这恰好是造型手册该有的克制运动。

**为什么开场不用视频**
--------------------
0.0–1.5 秒剧本要求「相机固定」。这一段在后期里用**抠像合成**完成：白棚
剧照扣掉白底，压在排版层上，于是「ONE HIT」是真真正正在她身后的——
如果让模型去画这行字，字号、字距、对齐都不可控，而这是全片第一眼。

**时长**
--------
逐段生成 39 帧（1.625s，1280×736），成片由 ``scripts/assemble_fashion_lookbook.py``
按 ``CUT_FRAMES`` 每段裁到 36 帧，合计 **360 帧 = 15.000s**。
生成端只能落在 ``17k+5`` 网格上，凑不出整 15 秒，裁切是唯一能保证
「总长 15.000s + 24fps」的做法。
"""

from h3.assets import Asset
from h3.project import Character, Project, ProjectShot

#: 剧照与视频都用 16:9 的 1024×576（0.59MP，8GB 卡上稳定跑完 10 段的档位）。
#: 交付时 2.5× 上采样到 2560×1440，再裁到 1920×1080。
FRAME_RES = (1024, 576)

#: 视频段的分辨率：1280×736（8GB 卡 39 帧实测 169s，比 1024×576 贵 35%，
#: 但 1080p 的上采样倍率从 1.875× 降到 1.5×）。736 不是 16:9，成片里上下各切 8px。
VIDEO_RES = (1280, 736)

#: 两张「主视觉」剧照（特写定妆 + 开场全身）出到 1536×864：
#: 前者是身份锚点，后者要在后期抠像后当海报底图，像素多一点经得起放大。
HI_RES = (1536, 864)

#: 脸的部分单独拎出来：黑发版和蓝发版共用同一张脸。
FACE = (
    "a long oval face, a fine straight nose, high smooth cheekbones, narrow dark "
    "almond eyes with a subtle upward tilt at the outer corners, straight dark "
    "brows, full natural lips, clear pale ivory skin with a small beauty mark "
    "just below her left eye"
)

#: 角色圣经：逐字注入每一镜。八套造型、八个背景，只有这段描述不许变。
#: 「左眼下方那颗小痣」是被刻意保留的身份记号——远景和侧脸里它就是同一个人
#: 的证据，也是后期身份复核时肉眼能一眼抓住的锚点。
YUNA_LOOK = (
    f"Yuna, a 24-year-old Korean fashion model with {FACE}, long glossy jet-black "
    "hair, tall and slender with a long neck and narrow shoulders"
)

#: 造型 06 的蓝发版本：同一张脸，只换发色。用第二个角色而不是在镜头里写
#: 「把黑发染蓝」——两个描述同时在场时，模型会给你一顶黑蓝渐变的头发。
YUNA_BLUE_LOOK = (
    f"Yuna, a 24-year-old Korean fashion model with {FACE}, long glossy hair dyed "
    "a vivid cobalt blue from root to tip, tall and slender with a long neck and "
    "narrow shoulders"
)

CHARACTERS = (
    Character(id="yuna", look=YUNA_LOOK, anchor="Y0"),
    Character(id="yuna-blue", look=YUNA_BLUE_LOOK, anchor="Y0"),
)

#: 视频里的相机必须锁死。1280×736 上模型很爱自己加一个推镜（一镜 1.6 秒能从
#: 全身推到胸上），全片就变成「九个随机推镜」；相机运动交回后期，模型只演人。
LOCK = ("the camera is locked off on a heavy tripod at a fixed distance and the "
        "framing stays exactly as it is, ")

#: 白棚的描述逐字复用：开场、造型 01、造型 04、收尾是同一个棚，
#: 只是灯光和排版不一样。
WHITE_STUDIO = (
    "a pure white seamless cyclorama with a faint soft gradient, one large "
    "softbox from frame left and a white bounce from frame right, bright even "
    "high-key light, a soft faint grey pool of shadow under her feet"
)

#: 黑棚：硬光、深黑无缝纸，红边靠一盏窄光扫出来。
BLACK_STUDIO = (
    "a deep black seamless paper backdrop, one hard beauty dish from frame left "
    "raking a bright edge across her, the far side falling into clean black, a "
    "thin white bounce under her chin"
)

ASSETS = (
    Asset(
        id="Y0",
        title="Yuna · 特写定妆（黑白大片）",
        width=HI_RES[0],
        height=HI_RES[1],
        seed=2601,
        style="y2k-editorial",
        prompt=(
            "Beauty portrait of " + YUNA_LOOK + ", framed from the collarbone up, "
            "her face centred in the frame with a little space above her hair, her "
            "head tilted a few degrees toward frame right, her shoulders square to "
            "the lens, her chin slightly lifted, her eyes on the lens with a calm "
            "confident stare, her hair smoothed back with two loose strands at her "
            "temples, a small silver hoop in her left ear, bare shoulders above a "
            "minimal black ribbed top, a clean pale grey seamless backdrop filling "
            "the frame behind her, a large beauty dish high on frame left with the "
            "fixture itself well outside the frame, raking a bright edge down her "
            "cheekbone and leaving a clean soft shadow under her jaw, crisp "
            "catchlights in both eyes, visible skin texture and fine pores, 85mm "
            "lens at f/2, shallow depth of field, fine grain"
        ),
    ),
    Asset(
        id="Y1",
        title="开场 · 白棚全身体态",
        width=HI_RES[0],
        height=HI_RES[1],
        seed=2602,
        style="y2k-editorial",
        refs=("Y0",),
        prompt=(
            "Full-length fashion photograph, the same woman from {P1}, standing in "
            "the centre of the frame with her weight on her right leg and her left "
            "knee slightly bent, her left hand slipped into the pocket of "
            "high-waisted black tailored trousers, her right arm relaxed at her "
            "side, her shoulders dropped, her chin lifted a little and turned "
            "slightly toward frame left, a calm confident gaze into the camera, a "
            "minimal black ribbed tank top, pointed black boots, glossy jet-black "
            "hair loose with a soft side part, a pure white infinity cove, "
            "shadowless white light filling the studio, one small soft shadow under "
            "her boots, 50mm lens, sharp from head to toe, fine grain"
        ),
    ),
    Asset(
        id="Y2",
        title="造型 01 · 黑色廓形西装（白棚）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=2603,
        style="y2k-editorial",
        refs=("Y0",),
        prompt=(
            "Three-quarter body fashion photograph framed from the knees up, the "
            "same woman from {P1}, standing in the centre facing the lens with her "
            "right hand pushed into her pocket, shoulders back, chin slightly "
            "down, wearing an oversized black wool blazer with sharp padded "
            "shoulders over a black silk shirt, wide-leg black wool trousers, a "
            "thin silver choker and pointed black boots, her hair slicked back "
            f"into a low bun, {WHITE_STUDIO}, a hard key light from frame right "
            "with a deep clean shadow falling to the left, 80mm lens, high "
            "contrast, fine grain"
        ),
    ),
    Asset(
        id="Y3",
        title="造型 02 · 红色漆皮风衣（黑棚）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=2604,
        style="y2k-editorial",
        refs=("Y0",),
        prompt=(
            "Medium fashion photograph framed from the thighs up, the same woman "
            "from {P1}, taking one confident step toward the camera in the centre "
            "of the frame, her shoulders square, her chin up, wearing a glossy "
            "pillar-box-red vinyl trench coat cinched at the waist over a black "
            "turtleneck, black leather trousers and black boots, her long hair "
            "loose and swept slightly to one side, "
            f"{BLACK_STUDIO}, the red vinyl catching a hard specular highlight "
            "along the shoulder and lapel, 80mm lens, deep contrast, fine grain"
        ),
    ),
    Asset(
        id="Y4",
        title="造型 03 · 猩红针织长裙（红白版式）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=2605,
        style="y2k-editorial",
        refs=("Y0",),
        prompt=(
            "Medium full fashion photograph, the same woman from {P1}, caught "
            "mid-turn in the centre of the frame, her torso turning away while her "
            "face comes back over her left shoulder toward the camera, her long "
            "hair swinging out with the turn, wearing a scarlet wool knit midi "
            "dress with a high neck and long sleeves, a thin white belt, white "
            "leather knee boots, a flat white studio backdrop with one large bold "
            "red panel standing behind her, a hard on-axis flash from the front "
            "left, crisp shadow on the white floor, 70mm lens, saturated red, "
            "fine grain"
        ),
    ),
    Asset(
        id="Y5",
        title="造型 04 · 运动夹克（低机位）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=2606,
        style="y2k-editorial",
        refs=("Y0",),
        prompt=(
            "Low-angle medium full fashion photograph from a camera at knee "
            "height looking up, the same woman from {P1}, leaning slightly forward "
            "toward the lens in the centre of the frame with a relaxed confident "
            "smile, wearing an oversized black varsity jacket with red leather "
            "sleeves over a white ribbed crop top, black cycling shorts, chunky "
            "white and red sneakers and a black visor, her long hair pulled back "
            "into a high ponytail, a pure white studio backdrop with one wide red "
            "stripe painted across the floor, hard light from above frame right, "
            "35mm lens, fine grain"
        ),
    ),
    Asset(
        id="Y6",
        title="造型 05 · 皮束胸蹲姿（灰棚）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=2607,
        style="y2k-editorial",
        refs=("Y0",),
        prompt=(
            "Medium full fashion photograph, the same woman from {P1}, dropping "
            "into a low fashion crouch in the centre of the frame, one knee up "
            "with her forearm resting on it, her other hand flat on the floor, "
            "chin lifted, eyes on the lens, wearing a black leather corset over a "
            "crisp white cotton shirt with the sleeves rolled, a voluminous black "
            "tulle skirt spread around her and tall black leather boots, her hair "
            "in a low wet-look ponytail, a seamless light grey studio backdrop "
            "with a grid of thin black tape lines running across the floor, one "
            "hard side light from frame left, 50mm lens, fine grain"
        ),
    ),
    Asset(
        id="Y7",
        title="造型 06 · 黄油黄制服 + 钴蓝长发",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=2608,
        style="y2k-editorial",
        refs=("Y0",),
        prompt=(
            "Medium full fashion photograph, the same woman from {P1}, standing "
            "tall in the centre of the frame with her hands behind her back, chin "
            "up, a cool direct gaze, wearing a butter-yellow cropped wool uniform "
            "jacket with a stand collar and gold buttons over a matching pleated "
            "mini skirt, white knee socks and black loafers, her long cobalt blue "
            "hair worn loose and straight past her shoulders, a pure white studio "
            "backdrop with one bold black diagonal stripe behind her, a hard "
            "directional flash from frame right, saturated colour, 70mm lens, "
            "fine grain"
        ),
    ),
    Asset(
        id="Y8",
        title="造型 07 · 黑西装红衬衫（红棚）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=2609,
        style="y2k-editorial",
        refs=("Y0",),
        prompt=(
            "Full-length fashion photograph, the same woman from {P1}, walking "
            "straight toward the camera in the centre of the frame in mid-stride, "
            "one hand adjusting the front of her jacket, wearing a sharply "
            "tailored black double-breasted suit with wide trousers over a deep "
            "red silk shirt, black leather loafers, her hair pulled back into a "
            "tight low ponytail, a deep red seamless studio backdrop with a black "
            "painted floor, one hard key light from frame left throwing a long "
            "shadow to the right, 50mm lens, high contrast, fine grain"
        ),
    ),
    Asset(
        id="Y9",
        title="收尾主视觉 · 极简黑衣抱臂（白棚）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=2610,
        style="y2k-editorial",
        refs=("Y0",),
        prompt=(
            "Medium fashion photograph framed from the knees up, the same woman "
            "from {P1}, standing square to the lens in the centre of the frame "
            "with her arms crossed over her chest, chin level, a calm confident "
            "stare, wearing a minimal black column dress with a high neck and long "
            "sleeves, black pointed heels, her hair slicked back into a low bun, "
            "a pure white seamless backdrop with one soft strip light from frame "
            "right leaving a gentle gradient across the white, 85mm lens, clean "
            "high-key light, fine grain"
        ),
    ),
)

SHOTS = (
    ProjectShot(
        id="S01",
        title="固定机位 · ONE HIT 放大",
        frames=39,
        width=VIDEO_RES[0],
        height=VIDEO_RES[1],
        video_res=VIDEO_RES,
        refs=("Y1",),
        characters=("yuna",),
        expected_motion="still",
        core=(
            "Full-length fashion photograph, the same woman from {P1}, standing "
            "naturally in the centre of a pure white seamless cyclorama, her "
            "weight on her left leg, arms relaxed at her sides, chin level, "
            "looking straight into the camera, a minimal black tank top and "
            "high-waisted black tailored trousers, long glossy black hair loose "
            "and straight, bright even high-key studio light, 50mm lens"
        ),
        motion=(
            "she holds perfectly still and breathes once, a single strand of hair "
            "lifting at her shoulder"
        ),
        sound=(
            "the dry hush of an empty white photo studio, one soft shutter click "
            "far away"
        ),
        note=(
            "后期不做视频：白棚剧照抠像后压在排版层上，"
            "「ONE HIT」才是真的在她身后。机位固定，动的是字。"
        ),
    ),
    ProjectShot(
        id="S02",
        title="特写 · 转向镜头",
        frames=39,
        width=VIDEO_RES[0],
        height=VIDEO_RES[1],
        video_res=VIDEO_RES,
        refs=("Y0",),
        characters=("yuna",),
        core=(
            "Extreme close-up beauty portrait from the collarbone up, the same "
            "woman from {P1}, her head tilted toward frame right, chin lifted, her "
            "eyes on the lens, glossy black hair smoothed back with two loose "
            "strands at her temples, a small silver hoop in her left ear, bare "
            "shoulders above a black ribbed top, seamless pale grey backdrop, one "
            "large beauty dish above frame left, clean shadow under her jaw, 85mm "
            "lens at f/2, fine grain"
        ),
        motion=(
            LOCK +
            "she turns her head the last few degrees toward the lens, her hair "
            "settling with the turn, her eyes lock on the camera and stay there, a "
            "slow calm breath lifts her shoulders"
        ),
        sound=(
            "a quiet studio, one strand of hair brushing a collar, a soft breath "
            "held and released"
        ),
        note="全片第一次直视。推近在后期做，模型只负责那几度的转头。",
    ),
    ProjectShot(
        id="S03",
        title="造型 01 · 黑色廓形西装",
        frames=39,
        width=VIDEO_RES[0],
        height=VIDEO_RES[1],
        video_res=VIDEO_RES,
        refs=("Y2",),
        characters=("yuna",),
        core=(
            "Three-quarter body fashion shot from the knees up, the same woman from "
            "{P1}, standing in the centre facing the lens, her right hand pushed "
            "into the pocket of an oversized black wool blazer with sharp padded "
            "shoulders over a black silk shirt and wide-leg black trousers, a thin "
            "silver choker, hair slicked back into a low bun, a pure white "
            "cyclorama, hard key light from frame right, 80mm lens"
        ),
        motion=(
            LOCK +
            "her weight shifts onto one hip, her chin turns a few degrees, the "
            "wool of the blazer settles, her hand stays in the pocket"
        ),
        sound=(
            "heavy wool shifting, a single heel settling on a hard studio floor"
        ),
        note="第一个造型：先给「廓形」，肩线就是这一刀的记忆点。",
    ),
    ProjectShot(
        id="S04",
        title="造型 02 · 红色漆皮风衣",
        frames=39,
        width=VIDEO_RES[0],
        height=VIDEO_RES[1],
        video_res=VIDEO_RES,
        refs=("Y3",),
        characters=("yuna",),
        core=(
            "Medium fashion shot from the thighs up, the same woman from {P1}, "
            "taking one step toward the camera, a glossy pillar-box-red vinyl "
            "trench coat cinched at the waist over a black turtleneck, black "
            "leather trousers, hair loose and swept to one side, a deep black "
            "seamless backdrop, one hard beauty dish from frame left, 80mm lens"
        ),
        motion=(
            LOCK +
            "she steps forward once, the vinyl coat catching the light and swinging "
            "with the step, her hair moving with her, then she settles and holds "
            "the lens"
        ),
        sound=(
            "stiff vinyl creaking with the step, one sharp heel click on a hard floor"
        ),
        note="红色第一次大面积进场：漆皮的高光就是这一刀的节拍点。",
    ),
    ProjectShot(
        id="S05",
        title="造型 03 · 猩红针织长裙转身",
        frames=39,
        width=VIDEO_RES[0],
        height=VIDEO_RES[1],
        video_res=VIDEO_RES,
        refs=("Y4",),
        characters=("yuna",),
        core=(
            "Medium full fashion shot, the same woman from {P1}, mid-turn in the "
            "centre of the frame, her torso turning away while her face comes back "
            "over her left shoulder, a scarlet wool knit midi dress with a high "
            "neck, a thin white belt, white leather knee boots, a flat white "
            "backdrop with one large red panel behind her, hard on-axis flash, "
            "70mm lens"
        ),
        motion=(
            LOCK +
            "she carries the half turn through, her long hair swinging out and "
            "settling across her shoulder, the knit dress twisting with her waist, "
            "then she stops with her eyes on the lens"
        ),
        sound=(
            "hair sweeping through the air, knit fabric twisting, one heel turning "
            "on a hard floor"
        ),
        note="整支片子唯一一个「转」：头发甩出去的那一帧就是剪辑点。",
    ),
    ProjectShot(
        id="S06",
        title="造型 04 · 运动夹克低机位",
        frames=39,
        width=VIDEO_RES[0],
        height=VIDEO_RES[1],
        video_res=VIDEO_RES,
        refs=("Y5",),
        characters=("yuna",),
        core=(
            "Low-angle medium full fashion shot from a camera at knee height, the "
            "same woman from {P1}, leaning slightly forward toward the lens with a "
            "relaxed confident smile, an oversized black varsity jacket with red "
            "leather sleeves over a white ribbed crop top, black cycling shorts, "
            "chunky white and red sneakers, a black visor, hair in a high "
            "ponytail, a white backdrop with a wide red stripe across the floor, "
            "35mm lens"
        ),
        motion=(
            LOCK +
            "she tips her chin up with a wider smile, her ponytail swinging forward "
            "over one shoulder and back"
        ),
        sound=(
            "the creak of a leather sleeve, a soft breath, a scuff of a sneaker on "
            "a painted floor"
        ),
        note="低机位 + 笑：整支片子唯一的「松」，留给运动风。",
    ),
    ProjectShot(
        id="S07",
        title="造型 05 · 皮束胸蹲姿",
        frames=39,
        width=VIDEO_RES[0],
        height=VIDEO_RES[1],
        video_res=VIDEO_RES,
        refs=("Y6",),
        characters=("yuna",),
        core=(
            "Medium full fashion shot, the same woman from {P1}, in a low fashion "
            "crouch in the centre of the frame, one knee up with her forearm "
            "resting on it, her other hand flat on the floor, chin lifted, eyes on "
            "the lens, a black leather corset over a white cotton shirt with "
            "rolled sleeves, a black tulle skirt spread around her, tall black "
            "boots, hair in a low wet-look ponytail, a light grey backdrop with "
            "thin black tape lines on the floor, hard side light from frame left, "
            "50mm lens"
        ),
        motion=(
            LOCK +
            "she holds the crouch and shifts her weight forward onto the raised "
            "knee, her chin lifting, the tulle settling around her boots"
        ),
        sound=(
            "leather creaking as she settles lower, tulle rustling on the floor"
        ),
        note="姿态最「时装」的一刀：蹲下去把身体折成一个三角形。",
    ),
    ProjectShot(
        id="S08",
        title="造型 06 · 黄油黄制服 + 蓝发",
        frames=39,
        width=VIDEO_RES[0],
        height=VIDEO_RES[1],
        video_res=VIDEO_RES,
        refs=("Y7",),
        characters=("yuna-blue",),
        core=(
            "Medium full fashion shot, the same woman from {P1}, standing tall in "
            "the centre with her hands behind her back, chin up, a cool direct "
            "gaze, a butter-yellow cropped wool uniform jacket with a stand collar "
            "and gold buttons over a matching pleated mini skirt, white knee socks "
            "and black loafers, long cobalt blue hair loose and straight, a white "
            "backdrop with one bold black diagonal stripe, hard directional flash "
            "from frame right, 70mm lens"
        ),
        motion=(
            LOCK +
            "she rises the last few centimetres into a full stand, her shoulders "
            "setting back, the blue hair falling into place behind her shoulders, "
            "the pleated skirt settling"
        ),
        sound=(
            "wool and pleats settling, one heel setting down on a hard floor"
        ),
        note="唯一的彩色爆点：黄制服 + 蓝发，前后两刀都是黑白的，它才跳得出来。",
    ),
    ProjectShot(
        id="S09",
        title="造型 07 · 黑西装红衬衫走来",
        frames=39,
        width=VIDEO_RES[0],
        height=VIDEO_RES[1],
        video_res=VIDEO_RES,
        refs=("Y8",),
        characters=("yuna",),
        core=(
            "Full-length fashion shot, the same woman from {P1}, walking straight "
            "toward the camera in mid-stride, one hand adjusting the front of a "
            "sharply tailored black double-breasted suit with wide trousers over a "
            "deep red silk shirt, black leather loafers, hair in a tight low "
            "ponytail, a deep red seamless backdrop with a black painted floor, "
            "hard key light from frame left, 50mm lens"
        ),
        motion=(
            LOCK +
            "she keeps walking toward the lens, two firm steps, the wide trousers "
            "swinging, one hand tugging the jacket straight, her eyes locked on the "
            "camera"
        ),
        sound=(
            "two heel clicks on a hard floor, heavy wool trousers swinging, silk "
            "shifting at the collar"
        ),
        note="节奏最快的一刀之前先给「逼近」：她走过来的方向就是镜头的方向。",
    ),
    ProjectShot(
        id="S10",
        title="收尾主视觉 · 抱臂定格",
        frames=39,
        width=VIDEO_RES[0],
        height=VIDEO_RES[1],
        video_res=VIDEO_RES,
        refs=("Y9",),
        characters=("yuna",),
        core=(
            "Medium fashion shot from the knees up, the same woman from {P1}, "
            "standing square to the lens in the centre with her arms crossed over "
            "her chest, chin level, a calm confident stare, a minimal black column "
            "dress with a high neck and long sleeves, black pointed heels, hair "
            "slicked back into a low bun, a pure white seamless backdrop, one soft "
            "strip light from frame right, 85mm lens"
        ),
        motion=(
            LOCK +
            "her arms stay crossed, her shoulders settle with a slow breath, her "
            "eyes hold the lens, steady and unblinking"
        ),
        expected_motion="still",
        sound=(
            "the hush of an empty studio, one soft breath, a faint fabric rustle"
        ),
        note="最后一拍定格：后期在 14.625s 冻帧，让 logo 落在静帧上。",
    ),
)

#: 成片剪辑点（帧 / 24fps）。逐段生成 39 帧（1.625s，1280×736），这里每段裁到 36 帧，
#: 合计 **360 帧 = 15.000s**。与 ``scripts/assemble_fashion_lookbook.py`` 的
#: ``EDL`` 一一对应（那里是入帧 + 时长）。
CUT_FRAMES = {f"S{i:02d}": 36 for i in range(1, 11)}

PROJECT = Project(
    name="fashion-lookbook",
    title="ONE HIT · SS26 造型手册",
    style="y2k-editorial",
    asset_refs=tuple(f"Y{i}" for i in range(10)),
    assets=ASSETS,
    characters=CHARACTERS,
    shots=SHOTS,
    target_lufs=-16.0,
    note=(
        "10 段 / 16:9 / 24fps / 15.000s。A0 锁脸，A1–A9 是九套造型剧照，"
        "视频阶段直接把剧照当首帧（--skip-image）。开场段走后期抠像合成，不生成视频。"
    ),
)
