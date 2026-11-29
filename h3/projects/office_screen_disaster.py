"""《屏幕里的末日》—— 办公室大屏末日误会（25 秒 / 16:9 / 14 段素材）。

**这一版要拍什么**
----------------
一间高层独立办公室。女上司把文件摔在桌上，训斥年轻下属；下属一边道歉一边
点头。背景的超大屏正在播放晴朗都市天际线，远处忽然落下弹体、升起蘑菇云，
冲击波沿着屏幕里的城市地表推近。下属把屏幕里的灾难当成窗外真实末日，扯下
领带、喊出告白、撑跃上桌，冲动吻了女上司。女上司只是侧头确认了屏幕内容，
拿起左手边的遥控器关屏。播放声骤停，下属睁眼、松手、转头看见黑屏，才明白
自己误判。他转回来想道歉，女上司一记耳光；镜头切进他的双眼，随失衡连续
跌到桌前地面，从桌腿间看见她仍站在桌后，最后闭眼黑场。

**为什么是 14 段**
----------------
H3 单条只能稳定生成几秒，而且原生中文对白一段只放一句最稳。这里按「一个
动作 + 一句台词」拆段；成片 EDL 在 `scripts/assemble_office_disaster.py`，
把 14 段裁到 600 帧 / 25.000 秒，再插帧到 60fps。

**资产说明**
-----------
请求里的 `@image_1` / `@image_2` 只有文字占位、没有图片文件，所以先按角色
描述做了 P1–P3 定妆锚点；P4/P5 锁双人站位与屏幕状态，P6 锁桌底视角，
P7 锁遥控器。拿到原角色卡后，只需换 P1–P3 重拍关键镜头。
"""

from __future__ import annotations

from ..assets import Asset
from ..project import Character, Project, ProjectShot

# ---------------------------------------------------------------------------
# 角色圣经：逐字复用，避免每个镜头各长一张脸
# ---------------------------------------------------------------------------

WOMAN_LOOK = (
    "a fresh-faced, very pretty 20-year-old Chinese woman, 170 cm, slender and elegant "
    "with a narrow waist and long legs, a soft youthful oval face with round cheeks and "
    "a small chin, large clear almond-shaped dark-brown eyes with double eyelids and "
    "natural lashes, a small straight nose, soft rose-tinted lips, dewy fair skin with a "
    "natural healthy glow and visible fine pores, a tiny beauty mole under her left eye, "
    "bare clean eyelids, natural straight eyebrows, a hint of peach blush, long glossy "
    "black hair pulled into a sleek high ponytail with a few loose face-framing strands, "
    "small gold hoop earrings, a short fitted black wool blazer nipped at the waist over a "
    "white silk shell top with a soft V neckline and a thin gold necklace, matching "
    "high-waisted charcoal-black trousers with a sharp front crease, a slim black leather "
    "belt, black leather pointed-toe stiletto heels, and a delicate gold watch on her left "
    "wrist"
)

MAN_LOOK = (
    "a Chinese man in his mid-twenties, 178 cm, slim with slightly rounded shoulders, "
    "a youthful oval face with a soft jaw and a faint shaving shadow, short black hair "
    "cropped close at the sides and slightly longer on top, clean-shaven, dark-brown "
    "eyes, fair skin with visible pores and a faint flush on the ears, a white cotton "
    "poplin dress shirt with the top button undone and the cuffs buttoned, a dark "
    "navy-blue silk necktie with a small dimple at the knot, dark charcoal-grey "
    "tailored trousers with a black leather belt, and black leather lace-up derby shoes"
)

# 镜头里只注入这段短描述；完整造型只留在定妆资产，避免每条提示词都被
# 两百字的外观描述拖慢文本编码器。
BOSS_BRIEF = (
    "the same young Chinese woman from the reference, 20 years old, long glossy black "
    "ponytail, short fitted black blazer, white silk V-neck top, black trousers, black "
    "stiletto heels, small gold hoops"
)
MAN_BRIEF = (
    "the same young Chinese man from the reference, mid-twenties, short black hair, white "
    "dress shirt, dark navy-blue tie, charcoal trousers, black derby shoes"
)

OFFICE = (
    "an executive office on a high floor: a long rectangular warm-walnut desk with a "
    "thick top and four open square legs standing in the centre of the room, a black "
    "steel task chair behind it, board-formed concrete walls in warm grey, a dark steel "
    "shelving unit with a few hardback books and a matte black desk lamp on the left, "
    "and a huge wall-mounted LED display with a thin matte-black bezel covering most of "
    "the back wall behind the desk, the display showing a bright clear-day city skyline "
    "with a blue sky, white clouds and glass towers receding into atmospheric haze"
)

SCREEN_CITY = (
    "the huge wall display behind the desk showing a bright clear-day city skyline with "
    "a blue sky, white clouds and glass towers receding into atmospheric haze, the thin "
    "matte-black bezel visible along its top and side edges"
)

DESK = (
    "the long rectangular warm-walnut executive desk with a thick top, a visible open "
    "under-desk space and four square dark-steel legs, the top holding a neat stack of "
    "papers and a small matte-black remote control on its left side"
)

# ---------------------------------------------------------------------------
# 资产锚点
# ---------------------------------------------------------------------------

ASSETS = (
    Asset(
        id="P1",
        title="女上司 · 半身定妆",
        width=1024, height=1280, seed=4101,
        refs=(),
        prompt=(
            f"High-end beauty portrait of {WOMAN_LOOK}, head-and-shoulders framing, body "
            "angled three-quarters to her right, face turned to the camera with a cool, "
            "confident, faintly challenging expression, lips softly parted, one hand lifted "
            "to tuck a loose strand behind her ear, the other arm relaxed out of frame, a "
            "plain seamless warm-grey studio backdrop, soft beauty-dish key light from the "
            "upper left, a subtle rim light along her jaw, shallow depth of field, 85mm "
            "portrait lens"
        ),
    ),
    Asset(
        id="P2",
        title="女上司 · 全身服装",
        width=832, height=1472, seed=4102,
        refs=("P1",),
        prompt=(
            f"Full-body fashion portrait of the same woman from {{P1}}, {WOMAN_LOOK}, "
            "standing behind the desk with her weight on one leg, one hand resting lightly "
            "on the desk top, the other arm relaxed at her side, face turned to the camera "
            "with a cool confident look, the whole outfit visible from head to toe, black "
            "pointed-toe stiletto heels planted elegantly, the walnut desk edge and open "
            "floor in front of her, the huge display with the sunny city skyline behind "
            "her, soft overhead office light and cool screen glow, 50mm lens, full-length "
            "framing"
        ),
    ),
    Asset(
        id="P3",
        title="年轻下属 · 全身服装",
        width=832, height=1472, seed=4103,
        refs=(),
        prompt=(
            f"Full-body reference photograph of {MAN_LOOK}, standing in front of the walnut "
            "desk, facing the camera, arms hanging awkwardly at his sides, shoulders "
            "slightly rounded, the whole outfit visible from head to toe, black derby shoes "
            "planted close together, the desk edge behind him and the huge display with the "
            "sunny city skyline behind that, soft overhead office light and cool screen "
            "glow, 50mm lens, full-length framing"
        ),
    ),
    Asset(
        id="P4",
        title="双人站位 · 城市屏幕",
        width=1024, height=576, seed=4104,
        refs=("P2",),
        prompt=(
            "Wide two-shot from a slightly high three-quarter angle inside a modern executive "
            "office. The same young woman from {P1} stands behind the left side of a long, "
            "narrow rectangular walnut table on four slim black steel legs, both hands resting "
            "on the table top, facing the young man. He is a slim Chinese man in his "
            "mid-twenties with short black hair, a white dress shirt and a dark navy-blue tie, "
            "standing in front of the right side of the table with his head lowered and "
            "shoulders drawn in. The table top is scattered with loose papers, a small black "
            "remote control on the left side. The space beneath the table top is completely "
            "open, the pale grey carpet visible between the four legs. Behind the woman, the "
            "entire back wall is one seamless LED video wall, its thin matte-black bezel "
            "running along the ceiling and both side walls, showing a bright clear-day city "
            "skyline, blue sky, white clouds and glass towers. 35mm lens, deep focus, soft "
            "office light and cool screen glow."
        ),
    ),
    Asset(
        id="P5",
        title="双人站位 · 黑屏",
        width=1024, height=576, seed=4105,
        refs=("P4",),
        prompt=(
            "Wide two-shot from the same slightly high three-quarter angle: the same two "
            "people from {P1}, the young woman standing behind the left side of the long "
            "walnut table, the young man in the white shirt with his collar open at the "
            "throat, the dark navy tie removed and lying on the carpet beside the right front "
            "leg, now kneeling on the near right edge of the table top and facing her, his "
            "hands at his sides. The entire back wall of LED panels behind them is switched "
            "off, a continuous flat black surface with thin matte-black bezels, a faint "
            "reflection of the room in the glass. The office lights are on, scattered papers "
            "on the table, the small black remote on the left side. 35mm lens, deep focus."
        ),
    ),
    Asset(
        id="P6",
        title="桌底第一人称",
        width=1024, height=576, seed=4106,
        refs=("P5",),
        prompt=(
            "Low first-person view from the carpet in front of the long walnut table, looking "
            "under its open top towards the woman's lower legs. The dark underside of the "
            "table top and the four slim black steel legs frame the top and sides of the "
            "image; between the legs, the same young woman from {P1} stands behind the table, "
            "her charcoal-black trousers, black stiletto heels and ankles visible on the pale "
            "grey carpet. Behind her, between the table legs, the lower edge of the black LED "
            "wall is visible as a flat black surface with a thin matte-black bezel. A few "
            "scattered papers near the right leg, the office lights on, 35mm lens close to the "
            "floor, shallow depth of field."
        ),
    ),
    Asset(
        id="P7",
        title="遥控器 · 桌面",
        width=1024, height=576, seed=4107,
        refs=("P4",),
        prompt=(
            "Extreme close-up of the small matte-black remote control with a single round red "
            "power button, lying flat on the left side of the walnut table, a few scattered "
            "white papers slightly out of focus behind it, the thin black lower edge of the "
            "huge wall display reflected in the table surface, soft office light, 85mm lens, "
            "shallow depth of field."
        ),
    ),
    Asset(
        id="P8",
        title="女上司 · 面部特写",
        width=1024, height=1280, seed=4108,
        refs=("P2",),
        prompt=(
            "Head-and-shoulders beauty portrait of the same 20-year-old woman from {P1}, "
            "facing the camera with a calm, cool, neutral expression, long glossy black "
            "ponytail, a short fitted black blazer over a white silk V-neck top, small gold "
            "hoop earrings, a thin gold necklace, soft even key light from the upper left, a "
            "plain warm-grey studio backdrop falling into soft bokeh, 85mm portrait lens, "
            "shallow depth of field, real skin texture and fine pores"
        ),
    ),
    Asset(
        id="P9",
        title="年轻下属 · 面部特写",
        width=1024, height=1280, seed=4109,
        refs=("P3",),
        prompt=(
            "Head-and-shoulders portrait of the same young Chinese man from {P1}, "
            "mid-twenties, facing the camera with a nervous, guarded expression, short black "
            "hair, clean-shaven, a white dress shirt with the top button undone and a dark "
            "navy-blue tie, soft even key light from the upper left, a plain warm-grey studio "
            "backdrop falling into soft bokeh, 85mm portrait lens, shallow depth of field, "
            "real skin texture"
        ),
    ),
)

# ---------------------------------------------------------------------------
# 镜头表（源 24fps；成片 EDL 另裁到 600 帧）
# ---------------------------------------------------------------------------

SHOTS = (
    ProjectShot(
        id="S01", title="文件落桌 · D1",
        frames=56, seed=4201,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P4",), characters=("boss", "subordinate"),
        core=(
            "35mm slightly high-angle medium-wide two-shot inside the executive office. "
            "The woman stands behind the left side of the long walnut desk, her body "
            "squared to the young man, her right hand resting flat on a thick stack of "
            "papers on the desk top, her fingers just closing on the stack. The young man "
            "stands in front of the right side of the desk facing her, his shoulders drawn "
            "in, his head lowered, his eyes on the papers. The huge wall display behind the "
            "woman shows a bright clear-day city skyline with blue sky, white clouds and "
            "glass towers, the thin black bezel visible. A small black remote lies on the "
            "left side of the desk. 35mm lens, deep focus."
        ),
        motion=(
            "She lifts the stack a few inches and slams it flat onto the desk, the pages "
            "splaying outward; she releases the papers and stares at the young man; he "
            "flinches and gives two small nods, then freezes."
        ),
        sound=(
            "a thick stack of papers slamming flat onto a wooden desk, pages skidding and "
            "settling, the air-conditioning hum, a man's nervous swallow, then a woman's "
            "voice in crisp Mandarin: \"真是个没用的废物！\" No music."
        ),
        note="开场已经在摔文件；D1 落在文件拍击之后。",
    ),
    ProjectShot(
        id="S02", title="连续道歉 · D2",
        frames=39, seed=4202,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P3",), characters=("subordinate",),
        core=(
            "50mm close shot from the young man's front-left, waist-up. He stands in front "
            "of the walnut desk, head lowered, shoulders pulled in, eyes on the desk edge, "
            "the blurred office and the bright city display far behind him, 50mm lens, "
            "shallow depth of field."
        ),
        motion=(
            "He nods twice from the neck, his shoulders following slightly, and speaks "
            "hurriedly under his breath."
        ),
        sound=(
            "a shaky indrawn breath, fabric shifting, a young man's voice low and urgent in "
            "Mandarin: \"对不起，对不起。\" Office air-conditioning hum underneath. No music."
        ),
        note="点头来自脖颈，身体轻微跟随，不是循环。",
    ),
    ProjectShot(
        id="S03", title="打断 · D3",
        frames=39, seed=4203,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P1",), characters=("boss",),
        core=(
            "50mm close shot of the woman from the young man's eye line, chest-up, standing "
            "behind the left side of the desk. Her brow is tight, her lips pressed, her eyes "
            "fixed slightly downward on him. The bright city display is soft behind her "
            "right shoulder, its thin black bezel visible. 50mm lens, shallow depth of field."
        ),
        motion=(
            "She cuts him off with a short, flat, impatient line, one small sharp shake of "
            "her head, her jaw tightening."
        ),
        sound=(
            "a woman's voice, short and impatient, in Mandarin: \"我不想听道歉。\" The office "
            "air-conditioning hum continues. No music."
        ),
        note="延续开场的不耐烦，不是突然换情绪。",
    ),
    ProjectShot(
        id="S04", title="屏幕核爆",
        frames=73, seed=4204,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P4",), characters=("boss", "subordinate"),
        core=(
            "35mm slightly high-angle medium-wide two-shot, the same blocking: the woman "
            "behind the left side of the desk, the young man in front of the right side, "
            "the desk and scattered papers between them. Behind the woman, the huge wall "
            "display shows the same sunny city skyline; in the distant sky a bright point "
            "is falling, then a blinding flash blooms low on the horizon, a fireball and a "
            "towering mushroom cloud rise, and a shockwave races outward across the city "
            "surface. The flash lights the sides of both faces and the desk top with a cold "
            "white glare. The display's thin black bezel stays visible; the city, fire and "
            "smoke remain flat inside the screen. 35mm lens, deep focus."
        ),
        motion=(
            "The young man's head lifts first, his eyes widening, his lips parting, his "
            "breath quickening; the woman turns her head toward the screen to check what is "
            "playing, her expression wary rather than panicked. The blast grows behind them."
        ),
        sound=(
            "a deep rising rumble from the display's speakers, a distant bass-heavy "
            "explosion, the shockwave roaring closer, the office air-conditioning still "
            "audible underneath. No dialogue, no music."
        ),
        note="灾难影像始终留在屏幕平面内；办公室不受真实冲击。",
    ),
    ProjectShot(
        id="S05", title="扯下领带",
        frames=56, seed=4205,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P3",), characters=("subordinate",),
        core=(
            "50mm medium shot of the young man from the waist up, standing in front of the "
            "desk, the huge display behind him showing an enormous mushroom cloud and a "
            "wall of dust racing across the city. His hands are at his collar: his right "
            "hand pulls the knot of his dark navy tie loose, his left hand takes the "
            "loosened loop, and he lifts the tie over his head. His white shirt collar is "
            "open. 50mm lens, shallow depth of field."
        ),
        motion=(
            "He yanks the knot down, pulls the tie over his head in one motion, swings it "
            "toward the floor at the front-left of the desk and lets go; his hands come "
            "back empty. The mushroom cloud continues to boil on the screen behind him."
        ),
        sound=(
            "silk and cotton sliding and snapping, a tie hitting the carpet, fast shaky "
            "breathing, the muffled roar of the screen's explosion. No dialogue, no music."
        ),
        note="领带先松结、再过顶、脱手落地；双手空了才准备撑桌。",
    ),
    ProjectShot(
        id="S06", title="冲动告白 · D4",
        frames=56, seed=4206,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P3",), characters=("subordinate",),
        core=(
            "50mm close shot of the young man from the chest up, the dark tie gone, his "
            "white shirt collar open, standing in front of the desk with the huge display behind him "
            "showing a towering mushroom cloud and a dust wall. His face is lit by the cold "
            "screen glow, eyes wide, jaw set, desperate. 50mm lens, shallow depth of field."
        ),
        motion=(
            "He stops nodding, plants his feet, and shouts at the woman with his whole body, "
            "his voice cracking with fear and adrenaline."
        ),
        sound=(
            "a young man's voice bursting out in Mandarin: \"靠！我喜欢你啊！\" A sharp intake "
            "of breath before it, the screen's muffled explosion underneath. No music."
        ),
        note="粗口像压住情绪突然爆开，后半句大声直接。",
    ),
    ProjectShot(
        id="S07", title="撑跃上桌",
        frames=73, seed=4207,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P4",), characters=("boss", "subordinate"),
        core=(
            "35mm side medium-wide shot at desk height, the long walnut table running across "
            "the frame, the open floor and four legs visible beneath it. The young man "
            "stands at the near right end of the table, his dark tie gone, his white shirt "
            "collar open, both palms planted flat on the table top, his knees deeply bent, "
            "his hips low and his body coiled to jump. The woman stands behind the table on "
            "the left, watching him. The huge wall display behind her still shows the same "
            "city skyline with a towering mushroom cloud and a wall of dust rising behind the "
            "glass towers. 35mm lens, deep focus."
        ),
        motion=(
            "He pushes off the floor, arms taking his weight, swings his legs up and over "
            "the near edge, and lands on the desktop on both knees near the right end, "
            "settling into a low kneel with his hips slightly forward; the desk takes his "
            "weight with a low creak, loose papers lift and resettle. The camera holds the "
            "side view."
        ),
        sound=(
            "palms slapping the wooden desktop, a sharp exhale, shoes scraping, knees "
            "thumping onto the wood, the desk creaking under the weight, papers rustling, "
            "the screen's muffled roar. No dialogue, no music."
        ),
        note="双掌撑桌 -> 双腿发力 -> 越沿 -> 双膝落桌 -> 稳定低跪。",
    ),
    ProjectShot(
        id="S08", title="越界亲吻",
        frames=39, seed=4208,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P4",), characters=("boss", "subordinate"),
        core=(
            "Extreme close-up from behind the young man's head: the back of his short black "
            "hair and the shoulder of his white shirt fill the left half of the frame in soft "
            "foreground blur; just past his ear, the young woman's right eye and brow are "
            "visible, sharp and wide open, her mouth hidden behind his head. They are pressed "
            "close together. Behind them, the huge screen shows a mushroom cloud over the "
            "city. 85mm lens, shallow depth of field."
        ),
        motion=(
            "He holds her head and presses one brief kiss; her visible eye stays wide, her "
            "shoulder stiff, her head pulling back a fraction. He keeps his eyes shut."
        ),
        sound=(
            "a sudden breath, fabric pulled taut, a faint wet contact, then the room's "
            "air-conditioning hum. No music, no romantic swell."
        ),
        note="只交代一次短暂越界；不拍口腔或缠绵特写。",
    ),
    ProjectShot(
        id="S09", title="惊愕 · 眼部",
        frames=39, seed=4209,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P1",), characters=("boss",),
        core=(
            "Extreme macro close-up of the young woman's wide-open right eye and eyebrow, "
            "filling the frame, the iris sharp, the whites showing, a strand of black hair "
            "across her temple, the skin around the eye with fine pores, the background a "
            "soft dark blur. 100mm macro lens, shallow depth of field."
        ),
        motion=(
            "Her eye widens further, the pupil contracting, her brow lifting; the camera "
            "holds absolutely still."
        ),
        sound=(
            "a sharp caught breath, the faint slide of fabric at her collar, the office hum, "
            "the screen's muffled roar far behind. No music."
        ),
        note="惊愕与排斥，不是害羞或接受。",
    ),
    ProjectShot(
        id="S10", title="左手关屏",
        frames=39, seed=4210,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P7",), characters=(),
        core=(
            "85mm close-up of the left side of the walnut desk. A woman's left hand enters "
            "from the right, picks up the small matte-black remote control, and her thumb "
            "presses the single round red power button. The thin black lower edge of the "
            "huge display and a faint reflection of the city are visible at the top of the "
            "frame. 85mm lens, shallow depth of field."
        ),
        motion=(
            "Her fingers close around the remote, lift it a few centimetres, her thumb "
            "presses the power button with a crisp click, the screen image dies instantly to "
            "black, and she sets the remote back down in the same spot."
        ),
        sound=(
            "a single crisp plastic button click, the display's low electrical hum cutting "
            "off, the explosion sound stopping dead, leaving only the office air-conditioning "
            "and her breathing. No music."
        ),
        note="左手拿、按、放回；右手始终空闲。",
    ),
    ProjectShot(
        id="S11", title="声音骤停 · 误会",
        frames=73, seed=4211,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P5",), characters=("boss", "subordinate"),
        core=(
            "35mm wide two-shot, the huge wall of LED panels behind them now a continuous "
            "flat black surface with thin matte-black bezels, a faint room reflection in the "
            "glass. The young man still kneels on the near right edge of the table, his white "
            "shirt collar open, the dark tie gone, both hands at his sides. The woman stands "
            "behind the table on the left, her head tilted back slightly, watching him. The "
            "office lights are on, scattered papers on the table. 35mm lens, deep focus."
        ),
        motion=(
            "The young man's eyes snap open; he lets go of her head and pulls his hands "
            "back; he turns his head slowly toward the black display, stares at it, then "
            "turns back to the woman, his face draining from impulse into blank "
            "embarrassment; he inhales, his mouth opens on a silent intake of breath. The "
            "woman waits, her eyes on him."
        ),
        sound=(
            "the sudden absence of the screen sound, a high faint room tone, the young man's "
            "quick breathing, fabric shifting as he lets go, a single intake of breath as he "
            "tries to speak. No dialogue, no music."
        ),
        note="先听见声音停，再睁眼；松手之后才独立转头。",
    ),
    ProjectShot(
        id="S12", title="一次耳光",
        frames=39, seed=4212,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P3",), characters=("boss", "subordinate"),
        core=(
            "50mm side close shot at the height of the kneeling young man's face: his face "
            "on the right side of the frame, the dark tie gone and his white collar open. On "
            "the left, the woman's right arm is pulled back behind her shoulder, her open "
            "right hand raised at head height with the palm facing his left cheek, her body "
            "coiled to swing. Her left hand is empty at her side. The black display is a dark "
            "blur behind them. 50mm lens, shallow depth of field."
        ),
        motion=(
            "Her right arm rises from her side, her shoulder driving the open palm across; "
            "the palm strikes his left cheek once, his cheek compressing and dragging "
            "sideways, the corner of his mouth pulled, his head beginning to turn with the "
            "blow; she follows through and stops. The moment of contact is held in slow "
            "motion, then returns to real time."
        ),
        sound=(
            "a single sharp open-palm slap on skin, the follow-through of fabric, a short "
            "shocked exhale, the office hum. No music."
        ),
        note="唯一一次耳光；接触瞬间短暂升格，不重复、不夸张变形。",
    ),
    ProjectShot(
        id="S13", title="第一人称跌落",
        frames=73, seed=4213,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P6",), characters=(),
        core=(
            "First-person point of view from the young man's eyes, at the height of a man "
            "kneeling on the near right edge of the desk, looking across the desktop toward "
            "the woman behind it. The walnut desktop tilts in the foreground, the black "
            "display behind her, the desk edge and floor below. The camera is the man's "
            "eyes; his own body stays out of frame. 35mm lens, deep focus."
        ),
        motion=(
            "The view lurches sideways with the slap, the desktop tilts, the near edge "
            "sweeps past close to the lens, the floor rushes up, the camera falls out of "
            "the desk edge and lands low on the carpet in front of the right side of the "
            "desk, the impact jolting the frame once and settling at floor level, looking "
            "back under the desk."
        ),
        sound=(
            "fabric and shoe scraping on wood, a body sliding off the edge, a heavy muffled "
            "landing on carpet, a short knocked-out breath, the office hum. No music."
        ),
        note="从跪姿头部高度连续下降；不穿桌，不出现自己的身体。",
    ),
    ProjectShot(
        id="S14", title="桌腿间 · 闭眼",
        frames=56, seed=4214,
        width=1024, height=576, video_res=(1024, 576),
        refs=("P6",), characters=(),
        core=(
            "First-person view from the carpet in front of the right side of the desk, head "
            "very low and tilted, looking under the open desk: the dark underside of the "
            "walnut top and the four square legs frame the top and sides of the frame, and "
            "between the legs the woman's lower body is visible standing behind the desk, "
            "charcoal-grey trousers and black low heels on the pale carpet, a few scattered "
            "papers near the right leg. The office lights are on. 35mm lens at floor level, "
            "shallow depth of field."
        ),
        motion=(
            "The view holds low and slightly tilted, breathing once, then the edges of the "
            "frame slowly darken as the young man's eyelids close, the image fading to "
            "black; the office lights stay on until the frame is black."
        ),
        sound=(
            "slow shallow breathing close to the floor, the office air-conditioning hum, one "
            "distant creak of the desk, then silence as the image fades. No music."
        ),
        note="通过开放桌底看见她仍站在桌后；缓慢闭眼，灯光不灭。",
    ),
)

PROJECT = Project(
    name="office_screen_disaster",
    title="屏幕里的末日 · 办公室误会",
    shots=SHOTS,
    style="office-screen-disaster",
    assets=ASSETS,
    asset_refs=("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9"),
    characters=(
        Character(id="boss", look=BOSS_BRIEF, anchor="P1"),
        Character(id="subordinate", look=MAN_BRIEF, anchor="P3"),
    ),
    target_lufs=-18.0,
    note=(
        "14 段素材 / 733 帧 / 30.542s；成片 EDL 裁到 600 帧 / 25.000s，再插帧到 60fps。\n\n"
        "屏幕灾难、领带落地、关屏、耳光与第一人称跌落均按分镜顺序剪。\n\n"
        "@image_1 / @image_2 未随请求提供，P1–P3 为按角色描述生成的定妆替代；"
        "拿到原角色卡后换 P1–P3 重拍关键镜头即可。"
    ),
)
