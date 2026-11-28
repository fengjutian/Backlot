"""汴河荷风 · 双姝闲游（30 秒 / 16:9 / 24fps / 8 个节拍 / 9 段素材）

**这一段要拍什么**
----------------
北宋汴京的初夏，两个相识多年的女子从荷塘柳岸出发，过木桥、上画舫、入汴河
市井，最后立于拱桥顶端看整座城。没有情节转折，只有一段松弛的同行——
全片的戏在「看」与「被看」之间：看荷、看水、看市井、看彼此。

**为什么是 9 段素材、8 个节拍**
----------------------------
剧本第 7 镜写的是「双人对切」。对切在成片上必须是两个机位，不能靠一条
连续镜头假装。所以把第 7 镜拆成 S07A（青）与 S07B（月）两条 56 帧素材，
剪成 2.0s + 2.33s 的正反打。收尾不再拆：S09 用一条 124 帧素材，剪成
**4.67s 的航拍拉高后拉**，让最后五秒真正是一镜到底。上一版曾在桥顶加
一个 2.0s 的相视镜（S08），结果最后 9 秒连切四刀，节奏太赶；这一版把
那 2 秒还给航拍，收尾重新喘上气。

**为什么每镜独立挂锚点、不走末帧接力**
----------------------------------
这是一条「覆盖拍摄」的片子：航拍、桥上中景、俯拍、水面特写、船内环绕、
市井全景、街市跟拍、桥顶航拍——机位之间没有连续运动。让 S02 接 S01 的
末帧，模型会把航拍的地形硬拉成桥上中景，构图和人物一起崩。

锚点分配：
  * P1 月（月白襦裙）——S04 水面特写、S07B 对切；
  * P2 青（浅青褙子）——S07A 对切；
  * P3 双人桥上全身——S02/S03/S05，锁死两人身高、服色、相对位置；
  * P4 荷塘柳岸航拍——备用环境板，最终未挂（S01/S09 用纯文字航拍，避免
          参考图把机位拉回地面）；
  * P5 汴河市井全景——S06，锁死街市密度与北宋质感；
  * P6 月·桥上特写——S04/S07B，给对切一个和 P3 同脸的特写锚点。
S01/S09 的两个人是航拍远景里的小身影，不挂人脸锚点、也不注入角色 look，
避免模型在远景里再生成两个大的人；S06 的两个人从船窗探身，脸只占很小
面积，靠 P5 的市井 + 角色 look 逐字注入兜住。

**时长**
--------
生成端逐镜 56 / 73 / 107 / 124 帧（2.33 / 3.04 / 4.46 / 5.17s），成片按
``scripts/assemble_song_bianhe.py`` 的 EDL 裁到 **720 帧 = 30.000s**：
4 / 3 / 3 / 3 / 4 / 4 / 2+2.33 / 4.67 秒。生成端凑不出整 30 秒，裁切是
唯一能同时保证「总长 30.000s + 24fps + 每句台词完整」的做法。

**声音**
--------
台词只写在 ``sound`` 里（进视频的 ``overall_soundscape``，不进首帧图），
由 H3 的音视频联合生成直接念中文，口型与声音同一次生成。配乐统一在
成片阶段铺一条古琴/箫，避免每镜各生成一段互不相干的配乐。
"""

from h3.assets import Asset
from h3.project import Character, Project, ProjectShot

#: 首帧图与视频都出 1024×576；8GB 卡上这是能连续跑完 9 段的档位。
#: 交付时 1.875× lanczos 到 1920×1080。
FRAME_RES = (1024, 576)

#: 角色圣经。两人的骨相、发式、发饰、服色必须能在一句话里分辨出来：
#: 月 = 长椭圆脸、低垂鬟、玉簪、月白；青 = 略圆脸、低髻、银钗、浅青。
YUE_LOOK = (
    "Yue, a slender 24-year-old Song dynasty woman with a delicate oval face "
    "and a fine jawline, a long neck, narrow shoulders, a slim waist and a "
    "willowy figure, calm almond-shaped eyes with dark lashes, fine straight "
    "brows, a small straight nose, pale warm skin, black hair parted in the "
    "middle and gathered into a low loose chignon at the nape with a single "
    "pale jade hairpin, wearing a moon-white silk ruqun with a low crossed "
    "collar, a narrow pale grey silk sash cinching the waist, the skirt falling "
    "in a straight narrow line, and a thin translucent ivory shawl"
)
QING_LOOK = (
    "Qing, a slender 23-year-old Song dynasty woman with a bright oval face and "
    "a fine jawline, a long neck, narrow shoulders, a slim waist and a willowy "
    "figure, quick almond eyes, softly arched brows, a small nose, a light warm "
    "complexion, black hair gathered into a neat low bun with a fine silver "
    "hairpin and two tiny silver pins, wearing a pale celadon-green silk beizi "
    "cut close to the shoulders over a white inner robe and a narrow tea-brown "
    "skirt, a small plain cloth pouch at her waist"
)

CHARACTERS = (
    Character(id="yue", look=YUE_LOOK, anchor="P1"),
    Character(id="qing", look=QING_LOOK, anchor="P2"),
)

#: 荷塘柳岸：S01/S05/S08 共用的水域底座。
LOTUS = (
    "a vast lotus pond in early summer outside the Song capital Bianjing, dense "
    "round lotus leaves and tall pale pink blossoms, weeping willows trailing "
    "over the dark green water, a weathered wooden bridge, a distant stone arch "
    "bridge and tiled market roofs in soft haze"
)

ASSETS = (
    Asset(
        id="P1",
        title="月 · 定妆（月白襦裙）",
        width=1024,
        height=1024,
        seed=1101,
        style="song-bianhe",
        prompt=(
            "Waist-up portrait of Yue, a slender 24-year-old Song dynasty woman "
            "with a delicate oval face and a fine jawline, a long neck, narrow "
            "shoulders, a slim waist and a willowy figure, calm almond-shaped "
            "eyes with dark lashes, fine straight brows, a small straight nose, "
            "pale warm skin, black hair parted in the middle and gathered into a "
            "low loose chignon at the nape with a single pale jade hairpin, "
            "wearing a moon-white silk ruqun with a low crossed collar, a narrow "
            "pale grey silk sash cinching the waist, the skirt falling in a "
            "straight narrow line, and a thin translucent ivory shawl, standing "
            "on a willow-lined lotus pond bank in early summer, soft overcast "
            "morning light, a calm quiet expression, looking slightly toward the "
            "camera, blurred lotus leaves and willow branches behind her, "
            "shallow depth of field, 85mm portrait lens"
        ),
    ),
    Asset(
        id="P2",
        title="青 · 定妆（浅青褙子）",
        width=1024,
        height=1024,
        seed=1102,
        style="song-bianhe",
        prompt=(
            "Waist-up portrait of Qing, a slender 23-year-old Song dynasty woman "
            "with a bright oval face and a fine jawline, a long neck, narrow "
            "shoulders, a slim waist and a willowy figure, quick almond eyes, "
            "softly arched brows, a small nose, a light warm complexion, black "
            "hair gathered into a neat low bun with a fine silver hairpin and two "
            "tiny silver pins, wearing a pale celadon-green silk beizi cut close "
            "to the shoulders over a white inner robe and a narrow tea-brown "
            "skirt, a small plain cloth pouch at her waist, holding a plain round "
            "silk fan with a pale bamboo handle, standing on the same "
            "willow-lined lotus pond bank, soft overcast morning light, a relaxed "
            "half-smile, looking slightly toward the camera, blurred willow and "
            "water behind her, shallow depth of field, 85mm portrait lens"
        ),
    ),
    Asset(
        id="P3",
        title="双人 · 木桥全身",
        width=1024,
        height=576,
        seed=1103,
        style="song-bianhe",
        refs=("P1", "P2"),
        prompt=(
            "Full-body two-shot of the same two women from {P1} and {P2}, Yue on "
            "the left in a moon-white ruqun with a pale jade hairpin, slightly "
            "taller and quieter, Qing on the right in a pale celadon-green beizi "
            "with a silver hairpin, a little shorter, holding her round silk fan, "
            "both slender and willowy with long necks, narrow shoulders and slim "
            "waists, standing tall side by side on a weathered wooden bridge over "
            "a dense lotus pond, the moon-white skirt falling in a straight "
            "narrow line, both turned three-quarters toward the distant river, "
            "calm relaxed expressions, the wooden railing and dark water below, "
            "lotus leaves and tall blossoms crowding the pond, weeping willows at "
            "both edges of the frame, a distant stone arch bridge and tiled river "
            "market in soft morning haze, early summer overcast light, wide 35mm "
            "lens, generous negative space"
        ),
    ),
    Asset(
        id="P4",
        title="荷塘柳岸 · 航拍全景",
        width=1024,
        height=576,
        seed=1104,
        style="song-bianhe",
        refs=("P3",),
        prompt=(
            "Very wide high aerial view of the same lotus pond, weathered wooden "
            "bridge and distant stone arch bridge from {P1}, seen from far above, "
            "the two women in moon-white and pale celadon standing small at the "
            "bridge railing, dense lotus leaves and pale pink blossoms across the "
            "water, weeping willows along the banks, low tiled market roofs and a "
            "slow river in soft haze, early summer overcast morning, muted celadon "
            "and tea-brown palette, 35mm lens, Song painting panorama with "
            "generous negative space"
        ),
    ),
    Asset(
        id="P5",
        title="汴河市井 · 全景",
        width=1024,
        height=576,
        seed=1105,
        style="song-bianhe",
        prompt=(
            "Wide establishing view of the Bianhe riverfront market in Northern "
            "Song Bianjing, wooden wine houses and tea stalls with weathered cloth "
            "banners, low tiled roofs, an arched stone bridge, moored barges and "
            "small boats, porters and strollers in plain Song clothing, willows "
            "along the stone embankment, soft overcast morning light, muted "
            "celadon, ochre and tea-brown palette, fine haze, 35mm lens, panoramic "
            "composition busy with small figures but calm in tone"
        ),
    ),
    Asset(
        id="P6",
        title="月 · 桥上特写（对切锚点）",
        width=1024,
        height=576,
        seed=1106,
        style="song-bianhe",
        refs=("P3",),
        prompt=(
            "Close-up portrait of Yue, the woman on the left in the moon-white "
            "ruqun from {P1}, from the chest up on the wooden bridge, a slender "
            "oval face with a fine jawline, a long neck and narrow shoulders, "
            "soft overcast morning light on her face, calm almond eyes, a single "
            "pale jade hairpin in her low chignon, the lotus pond and willow "
            "branches blurred behind her, shallow depth of field, 85mm portrait "
            "lens"
        ),
    ),
)

SHOTS = (
    ProjectShot(
        id="S01",
        title="航拍荷塘 · 二人走向木桥",
        frames=107,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=1201,
        refs=(),
        characters=(),
        core=(
            "Extreme high aerial drone view looking down at a steep angle over a "
            "vast lotus pond and willow-lined Bianhe waterway in early summer "
            "Bianjing, dense round lotus leaves and tall pale pink blossoms "
            "covering the water, weeping willows trailing along the banks, a "
            "narrow weathered wooden causeway crossing the pond toward a small "
            "wooden bridge, a distant stone arch bridge and low tiled market roofs "
            "in soft haze, two tiny figures, one in moon-white and one in pale "
            "celadon, walking along the causeway far below, their shadows small on "
            "the boards"
        ),
        motion=(
            "the drone pushes slowly forward and descends a little, willow "
            "branches swaying, lotus leaves rippling in the breeze, the two women "
            "walking toward the bridge, their sleeves and skirts stirring, a few "
            "white water birds crossing the far haze"
        ),
        sound=(
            "a light morning breeze through willow leaves, water lapping softly "
            "against the wooden bridge posts, a distant oar creaking, a few small "
            "birds far away, and Qing's voice, warm and quiet, speaking Chinese off "
            "screen: '荷开得正好。' Natural ambience only, no music."
        ),
        note="开场先给「大」：满池荷、垂柳、远桥，人只是两个小点；台词从画外进来。",
    ),
    ProjectShot(
        id="S02",
        title="桥上递扇 · 快速横移",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=1212,
        refs=("P3",),
        characters=("yue", "qing"),
        core=(
            "Medium waist-up two-shot on the weathered wooden bridge, the same "
            "two women from {P1}, Yue on the left at the railing, Qing on the "
            "right with her arm extended, holding out a plain round silk fan with "
            "a pale bamboo handle toward Yue, Yue's fingers already closing on the "
            "handle as she takes it, their shoulders turned toward each other, "
            "their eyes meeting, the dark green lotus pond and willows softly "
            "blurred behind them, soft overcast morning light on their faces"
        ),
        motion=(
            "the camera whips sideways from a close foreground of lotus leaves and "
            "settles on their faces, Qing extends the round silk fan, Yue takes it "
            "and holds it against her chest, a strand of hair lifting across her "
            "cheek, Yue speaks softly with her lips moving in sync with her Chinese "
            "speech, both relaxed"
        ),
        sound=(
            "the dry whisper of a silk fan opening, silk sleeves brushing, water "
            "lapping under the bridge, and Yue's voice, calm and low, speaking "
            "Chinese: '风很舒服。' Natural ambience only, no music."
        ),
        note="全片第一个「快」：镜头从荷叶横甩到脸；扇子是两人关系的道具，不是摆件。",
    ),
    ProjectShot(
        id="S03",
        title="俯拍凭栏 · 指点汴河",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=1203,
        refs=("P3",),
        characters=("yue", "qing"),
        core=(
            "Overhead view looking straight down at the weathered wooden bridge "
            "and the lotus pond, the same two women from {P1}, Yue and Qing "
            "standing side by side at the railing, their moon-white and pale "
            "celadon sleeves bright against the dark water, their reflections "
            "broken among round lotus leaves, Qing lifting one hand to point "
            "toward the distant Bianhe river, willow branches entering the frame "
            "at the edges"
        ),
        motion=(
            "the camera descends slowly toward the bridge, the two women turn "
            "their heads away from the camera and look down at the river, Qing's "
            "pointing hand steady toward the distant Bianhe, their reflections "
            "trembling in the water, lotus leaves drifting, a light breeze moving "
            "their sleeves"
        ),
        sound=(
            "water gurgling softly around the bridge pilings, willow leaves "
            "rustling, a distant boatman's pole tapping the riverbed. Natural "
            "ambience only, no music."
        ),
        note="俯拍把「人在景里」说清楚：两色衣袖是画面里唯一的亮点，安静看景，无台词。",
    ),
    ProjectShot(
        id="S04",
        title="水面低机位 · 荷间浅笑",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=1204,
        refs=("P6",),
        characters=("yue",),
        core=(
            "Low camera just above the lotus leaves at the edge of the weathered "
            "wooden bridge, looking up at Yue, the same woman from {P1}, standing "
            "at the bridge railing and leaning slightly over it, her face and "
            "shoulders framed among tall pale pink lotus blossoms in the "
            "foreground, her hands resting on the worn wooden rail, a faint "
            "smile, soft overcast light, dark water and lotus leaves below, the "
            "far bank dissolved in haze"
        ),
        motion=(
            "the camera glides low past lotus leaves and blossoms, then tilts up "
            "to Yue at the railing, she looks down at the flowers and her faint "
            "smile deepens, a petal drifting across the foreground, the willow "
            "branches moving behind her"
        ),
        sound=(
            "lotus leaves and blossoms brushing the water surface, tiny water "
            "drips, a soft breeze. Natural ambience only, no music."
        ),
        note="低机位从荷叶间仰拍桥上的人；人在栏杆后，不再站进水里。",
    ),
    ProjectShot(
        id="S05",
        title="画舫备茶 · 竹帘外荷塘",
        frames=107,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=1205,
        refs=("P3",),
        characters=("yue", "qing"),
        core=(
            "Wide interior of a painted pleasure boat on the lotus pond, the same "
            "two women from {P1}, Yue kneeling at a low wooden table preparing "
            "tea, a celadon teapot and two cups, Qing standing beside a bamboo "
            "blind and lifting it with one hand, the lotus pond and willows "
            "sliding past the open window, warm wood, plain silk cushions, soft "
            "morning light"
        ),
        motion=(
            "the camera arcs slowly around the open cabin, Yue pours hot water "
            "into a celadon cup, steam rising, Qing lifts the bamboo blind and "
            "looks out, the lotus pond and willows sliding past, Qing speaks "
            "lightly over her shoulder with her lips moving in sync with her "
            "Chinese speech"
        ),
        sound=(
            "oars dipping and pulling, water running along the hull, a celadon "
            "teacup set down on wood, bamboo blind rings sliding along a wooden "
            "rail, and Qing's voice, light and amused, speaking Chinese: '前面便是"
            "街市了。' Natural ambience only, no music."
        ),
        note="船内是唯一「室内」：茶、帘、窗三层景深；环绕镜头把两人的松弛感拍出来。",
    ),
    ProjectShot(
        id="S06",
        title="画舫入汴河 · 市井长卷",
        frames=107,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=1220,
        refs=("P5",),
        characters=(),
        core=(
            "Extremely wide establishing shot of the same Bianhe riverfront "
            "market from {P1}, seen from a low wooden boat bow, the dark bow only "
            "at the bottom edge of the frame, a dense flow of porters, vendors, "
            "boatmen and strollers along the stone embankment, wooden wine houses "
            "and tea stalls crowded with celadon, tea cakes, silk and bamboo "
            "baskets, weathered cloth banners, an arched stone bridge, several "
            "barges and small boats on the water, willows along the bank, soft "
            "overcast haze, the market filling most of the frame with a pale sky "
            "at the top"
        ),
        motion=(
            "the camera pushes forward slowly over the low bow, the crowd and "
            "boats moving along the waterfront, banners lifting in the breeze, "
            "the market opening up across the bank, the river water sliding past"
        ),
        sound=(
            "a wide river market ambience, soft distant vendor calls, wooden "
            "stalls, oars and water, footsteps on stone, a low crowd murmur, no "
            "distinct words. Natural ambience only, no music."
        ),
        note="全片最大的一镜：从船头铺开汴河市井，繁而不乱；这一镜不拍主角，只留市井。",
    ),
    ProjectShot(
        id="S07A",
        title="市井跟拍 · 青抬眼",
        frames=56,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=1207,
        refs=("P2",),
        characters=("qing",),
        core=(
            "Medium close tracking shot of Qing walking through the Bianhe "
            "riverfront market, the same woman from {P1}, her pale celadon beizi "
            "and silver hairpin catching the soft light, she glances up toward Yue "
            "off screen left with a small smile, weathered stalls and cloth "
            "banners blurred behind her, packed earth underfoot, a few passing "
            "figures at the frame edges"
        ),
        motion=(
            "the camera tracks alongside Qing as she walks, she turns her head and "
            "glances up toward Yue off screen left, her small smile widening, "
            "banners and market stalls sliding past behind her, her sleeve swinging"
        ),
        sound=(
            "cloth banners flapping, footsteps on packed earth, a distant market "
            "murmur. Natural ambience only, no music."
        ),
        note="对切第一刀：青先看月，不说话；2 秒，留一个眼神给下一刀。",
    ),
    ProjectShot(
        id="S07B",
        title="市井跟拍 · 月回话",
        frames=56,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=1218,
        refs=("P6",),
        characters=("yue",),
        core=(
            "Medium close tracking shot of Yue walking beside Qing through the "
            "same Song market, the same woman from {P1}, her moon-white ruqun and "
            "jade hairpin soft in the overcast light, she turns her head toward "
            "Qing off screen right and speaks, behind her the stalls display "
            "stacked celadon bowls, tea cakes wrapped in paper, bolts of silk, "
            "bamboo baskets and wine jars, plain weathered cloth banners with "
            "faint ink brush marks, packed earth underfoot"
        ),
        motion=(
            "the camera tracks alongside Yue as she walks, she turns toward Qing "
            "off screen right and speaks calmly with her lips moving in sync with "
            "her Chinese speech, then looks ahead again, the market sliding past "
            "behind her, her sleeve lifting in the breeze"
        ),
        sound=(
            "footsteps, silk skirts, a vendor's wooden clapper, market murmur, and "
            "Yue's voice, close and relaxed, speaking Chinese: '我们去桥上看看。' "
            "Natural ambience only, no music."
        ),
        note="对切第二刀：月接住目光并给出下一站的提议；背景换成宋式市井道具（陶瓷、茶饼、布匹、酒器）。",
    ),
    ProjectShot(
        id="S09",
        title="航拍拉高后拉 · 宋画收尾",
        frames=124,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=1210,
        refs=(),
        characters=(),
        core=(
            "Extreme high aerial wide shot of an arched stone bridge over the "
            "Bianhe river in Northern Song Bianjing, two tiny figures, one in "
            "moon-white and one in pale celadon, standing side by side at the "
            "crest of the bridge, the river market and low tiled roofs spreading "
            "along the bank, moored boats on the water, willow banks and lotus "
            "ponds stretching into the distance, soft morning haze, a Song "
            "painting panorama with generous negative space"
        ),
        motion=(
            "the drone rises and pulls back slowly, the bridge and the two tiny "
            "figures growing smaller below, the river, market roofs and lotus "
            "ponds opening out to the horizon, mist drifting over the water, the "
            "last of the market sound fading"
        ),
        sound=(
            "wind over the river, willows rustling, the distant market sound "
            "slowly fading, water, a few birds far away"
        ),
        music=(
            "a sparse guqin and xiao melody in a slow pentatonic mode, warm and "
            "open, rising gently as the camera pulls back, then fading into the "
            "river haze"
        ),
        note="真正的收尾：从桥顶拉成宋画全景；古琴/箫在这里升起来，市井声退。",
    ),
)

#: 成片剪辑点（帧）。9 段素材裁成 8 个节拍，总和 720 帧 = 30.000s。
#: 生成端只能是 17k+5 网格，所以必须裁；入点/时长在装配脚本里逐镜可调。
CUTS = (
    ("S01", 107, 96),   # 4.0s
    ("S02", 73, 72),    # 3.0s
    ("S03", 73, 72),    # 3.0s
    ("S04", 73, 72),    # 3.0s
    ("S05", 107, 96),   # 4.0s
    ("S06", 107, 96),   # 4.0s
    ("S07A", 56, 48),   # 2.0s
    ("S07B", 56, 56),   # 2.33s
    ("S09", 124, 112),  # 4.67s
)

PROJECT = Project(
    name="song-bianhe",
    title="汴河荷风 · 双姝闲游",
    style="song-bianhe",
    asset_refs=("P1", "P2", "P3", "P4", "P5", "P6"),
    assets=ASSETS,
    characters=CHARACTERS,
    shots=SHOTS,
    target_lufs=-20.0,
    note=(
        "8 个节拍 / 9 段素材 / 30.000s / 16:9 / 24fps。"
        "人物：月（月白襦裙、玉簪）与青（浅青褙子、银钗）。"
        "场景：汴京荷塘柳岸 → 木桥 → 画舫 → 汴河市井 → 拱桥。"
        "台词四句，全部由 H3 原生音视频联合生成；古琴/箫只在 S09 的收尾升起。"
    ),
)
