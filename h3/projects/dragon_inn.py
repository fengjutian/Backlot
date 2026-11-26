"""龙门客栈 —— 边塞客栈里的女侠 vs 三名东厂番子。

12 镜 × 39 帧 = 468 帧 = 19.5 秒 @24fps。

**为什么是接力式的项目**
----------------------
第一版是每镜独立生成的（8 镜 × 56 帧 = 18.7 秒），量化之后：
5 镜的帧间差异 < 2.0（静帧级），人物在镜与镜之间换脸换装
（镜 3/4v2 是同一人白衣，镜 7 是另一张脸 + 米褐长袍），
主体 RGB 均值从 170 漂到 93。读起来就是幻灯片。

改成末帧接力之后：镜 N 的视频末帧当镜 N+1 的唯一参考图，
人物、服装、场景、光线天然连贯。

**每镜的设计要点**
------------------
* **动作要明确。** 旧版几乎每镜 motion 都写 ``stays completely still and frozen``，
  拼出来是 8 张静帧。这一版每镜都有一个人物动作 **加** 一个相机运动
  （推 / 摇 / 跟 / 震）。相机运动提供动势却不累积肢体位移，
  这是绕开「73 帧以上动作糊成一团」那条限制的办法，而不是硬扛。
* **人数逐镜递减。** 宽幅群戏是这模型最容易翻车的地方
  （旧版镜 4 v1 就多画了一个横躺的人形）。所以从镜 5 起一路收窄：
  手部特写 → 单人反打 → 只有刀和柱 → 完全空镜。
* **不许写否定词。** H3-Image 没有负向通道，``no people`` 会被正向激活出人。
  镜 12 要拍空镜，只能靠「描述画面里有的东西」+ 换底座
  （``style="no-figures-wuxia"``，那个底座去掉了 ``Peking opera inspired stylized
  martial poses`` 这句人物激活器）。
* **武器出现在空镜描述里 = 人物出现。** 所以镜 12 写的是
  ``dropped on the floorboards with their handles pointing away``，
  不是 ``lying crossed``。

参考资产用现成的：``work/assets/A1.png``（凌霜定妆照）、
``work/assets/A4.png``（三名东厂番子三视图）。
"""

import dataclasses

from h3.project import Character, Project, ProjectShot

#: 全片首帧图直接用**视频的原生分辨率** 1216×512。
#:
#: 成片本来就是这个尺寸，首帧给到 2048×864 只是白烧显存和时间 ——
#: 而 8GB 卡上这块最吃紧（采样激活 + VAE 解码）。
#: 顺带把参考图也压下去：参考图按 VAE 潜空间 token 数参与注意力。
FIRST_FRAME_RES = (1216, 512)

#: 角色圣经：每镜声明 ``characters=(...)``，由 ``shot_core`` 逐字注入。
#: 只写「same woman」在接力帧主体不确定时会换人（S03 实测）。
LING_SHUANG_LOOK = (
    "a 26-year-old East Asian woman with an oval face, long slender "
    "willow-leaf eyebrows, sharp upturned phoenix eyes, black hair in a high "
    "topknot secured by a plain dark wooden hairpin, wearing an undyed "
    "off-white coarse linen cross-collar robe with a charcoal-grey cloth sash "
    "and narrow cloth wrist guards"
)
DONGCHANG_AGENT_LOOK = (
    "a lean sinister Dongchang secret agent with a gaunt male face, thin "
    "braided hair tucked under a tall pointed brown felt hat, a narrow-sleeved "
    "tea-brown hemp robe belted at the waist, white leather boots and a curved "
    "Ming saber"
)

CHARACTERS = (
    Character(id="ling-shuang", look=LING_SHUANG_LOOK, anchor="A1"),
    Character(id="dongchang-agent", look=DONGCHANG_AGENT_LOOK, anchor="A4"),
)

_SHOTS = (
    ProjectShot(
        id="S01",
        title="定 · 仰角逼近",
        frames=39,
        refs=("A1",),
        characters=("ling-shuang",),
        core=(
            "Extreme low angle shot inside a frontier desert inn hall, the same "
            "woman from {P1} standing in the center foreground with her Ming "
            "dynasty straight jian held low at her side, three Dongchang agents "
            "in brown robes visible on the wooden gallery above her, hanging "
            "paper lanterns, shafts of sunlight cutting through drifting smoke"
        ),
        motion=(
            "the camera pushes slowly forward toward her while the three "
            "agents advance along the gallery, smoke drifting across the "
            "light shafts"
        ),
        sound=(
            "hollow wind through the doorway, distant hooves on packed earth, "
            "wooden beams creaking overhead, faint cloth and armour movement "
            "above"
        ),
        music=(
            "a single low sustained erhu drone with a slow drum pulse, "
            "sparse and ominous, no percussion fills"
        ),
        note="建立镜头。三层空间一次交代清楚：番子高位压迫 / 女侠低位居中 / 逆光。",
    ),
    ProjectShot(
        id="S02",
        title="动 · 跃下",
        frames=39,
        refs=("prev",),
        characters=("ling-shuang",),
        core=(
            "Medium action shot inside the same inn hall, one Dongchang agent "
            "in a brown robe leaping down from the wooden gallery with a curved "
            "sabre raised overhead, the same woman from {P1} turning to face "
            "him, torn paper lanterns swinging from the jump, raked wooden "
            "beams overhead"
        ),
        motion=(
            "the agent drops through the air and lands hard on the "
            "floorboards, the lanterns swing violently, the camera tilts "
            "down with the fall"
        ),
        sound=(
            "a curved sabre hissing through the air, a heavy body landing on "
            "wood, lanterns swinging on their cords, a sharp grunt of effort"
        ),
        music=(
            "the erhu drone rises in pitch, a faster drum pulse enters, "
            "still sparse"
        ),
        note="第一个真正的动作镜。相机跟着俯冲，落下那一瞬是全片第一个重音。",
    ),
    ProjectShot(
        id="S03",
        title="闪避",
        frames=39,
        # 单参考（prev）+ 角色 look 就够：实测 look-only 首帧已把女侠拉回来。
        # 加 A1 第二锚点会让单镜从 ~4–9 分钟拖到 15+ 分钟，8GB 卡不划算。
        refs=("prev",),
        characters=("ling-shuang",),
        ref_max_side=1024,
        core=(
            "Medium shot inside the same inn hall, the same woman from {P1} "
            "pivoting hard aside as a curved sabre cuts past her shoulder, her "
            "Ming dynasty straight jian sweeping up to counter, dust lifting "
            "off the floorboards, the same costume and the same firelight as "
            "the previous shot"
        ),
        motion=(
            "she whips around in one fast turn and the blade skims past "
            "her, dust kicking up from the floorboards, the camera pans "
            "with her"
        ),
        sound=(
            "a blade hissing past close to the ear, cloth whipping, boots "
            "scraping on wood, a short sharp breath"
        ),
        music=(
            "the drum pulse doubles in speed for a few beats then drops "
            "back, erhu holds a single rising note"
        ),
        note=(
            "**「the same costume and the same firelight as the previous shot」"
            "这句不能删。** 接力帧只锚定「画面里有这个人」，"
            "不写这句模型会重新决定她穿什么。"
        ),
    ),
    ProjectShot(
        id="S04",
        title="掀桌",
        frames=39,
        refs=("prev",),
        core=(
            "Medium shot inside the same inn hall, a long wooden table "
            "flipping over between the same woman from {P1} and the Dongchang "
            "agents, bowls and jugs flying into the air and shattering on the "
            "floorboards, a lacquered screen splitting down the middle behind "
            "them, the same lamplit hall and the same costumes"
        ),
        motion=(
            "the table flips end over end, bowls and jugs burst apart in "
            "the air and come down shattering, the screen splits, the "
            "camera shakes with the impact"
        ),
        sound=(
            "wood crashing and splitting, ceramic shattering on a hard "
            "floor, a heavy wooden thud, splashing liquid"
        ),
        music=(
            "a heavy drum hit on the crash, broken strings, the erhu cuts "
            "off and returns"
        ),
        note="四人群戏。人数开始吃紧，所以这一镜靠器物（桌子、碗、屏风）承担动作。",
    ),
    ProjectShot(
        id="S05",
        title="交击 · 特写",
        frames=39,
        refs=("prev",),
        core=(
            "Tight close shot inside the same inn hall, a Ming dynasty "
            "straight jian and a curved sabre locked together mid-strike, "
            "sparks bursting off the blades, the white sleeve of the same "
            "woman from {P1} and the brown sleeve of a Dongchang agent both "
            "on the hilts, firelight from an iron brazier on the right"
        ),
        motion=(
            "the blades grind and lock, sparks spray across the frame, "
            "both arms strain against each other, the camera pushes in"
        ),
        sound=(
            "a hard ringing clash of steel on steel, the ring decaying, "
            "grinding metal under strain, heavy breathing close by"
        ),
        music=(
            "one sharp string strike held as a long ringing drone, "
            "everything else drops out"
        ),
        note="景别收到特写，人数降到两人。这一镜是全片的力度顶点。",
    ),
    ProjectShot(
        id="S06",
        title="倒地",
        frames=39,
        refs=("prev",),
        core=(
            "Wide shot inside the same inn hall, one Dongchang agent in a "
            "brown robe falling backwards onto the wooden floorboards, the "
            "same woman from {P1} standing over him with her Ming dynasty "
            "straight jian lowered, smoke and dust drifting through the hall, "
            "two more brown-robed agents at the edges of the frame, the same "
            "costumes and the same firelight"
        ),
        motion=(
            "the agent crashes onto his back and slides across the "
            "floorboards, dust bursts outward, the woman settles into a low "
            "stance, the camera tilts down with the fall"
        ),
        sound=(
            "a body slamming onto wood and sliding, dust and loose "
            "bowls scraping, a wooden floor groaning, breathing"
        ),
        music=(
            "the drum pulse returns slow and heavy, the erhu holds a low "
            "note"
        ),
        note="全景释放张力。前 4 镜的紧张在这一镜松开一半。",
    ),
    ProjectShot(
        id="S07",
        title="握刀 · 手部特写",
        frames=39,
        refs=("prev",),
        core=(
            "Low close shot inside the same inn hall, the gloved hand of a "
            "fallen Dongchang agent clutching the hilt of a curved sabre flat "
            "on the wooden floorboards and dragging it toward himself, the "
            "white hem of the same woman from {P1} sweeping past the top of "
            "the frame, shards of broken pottery on the floorboards, the same "
            "floor and the same firelight"
        ),
        motion=(
            "the gloved hand tightens on the hilt, the sabre slides a few "
            "centimeters across the floorboards, the white hem sweeps past "
            "the top of the frame, the camera stays low and steady"
        ),
        sound=(
            "leather and metal scraping across rough wood, the scrape "
            "stopping, fabric brushing past, a strained grunt"
        ),
        music=(
            "almost nothing, a single sustained low note and the sound of "
            "the scrape"
        ),
        note=(
            "贴地机位。只有一只手和一件兵器 —— 人数问题彻底消失，"
            "而且「倒下的还没死」这个悬念全靠这一镜扛。"
        ),
    ),
    ProjectShot(
        id="S08",
        title="俯视反打",
        frames=39,
        expected_motion="still",
        # **必须挂定妆照 A1。** 上一镜是「握刀的手」特写，接力帧里根本
        # 没有女侠——只写 "the same woman from {P1}" 的话，模型会把那只
        # 褐色的手认成主体，画出一个穿褐衣的番子（实测就是这么漂的）。
        # {P1} 给场景/光线，{P2} 给人：两样都要。
        refs=("prev", "A1"),
        core=(
            "Extreme low angle shot from the floorboards of the same inn hall "
            "looking up, the same young swordswoman as in {P2}, wearing a pale "
            "off-white hemp robe with a dark leather belt and her hair in a "
            "high knot, standing over the camera and looking down, her Ming "
            "dynasty straight jian held across her body, the flames of an iron "
            "brazier behind her, heavy wooden ceiling beams and hanging paper "
            "lanterns towering overhead, the same hall and the same firelight "
            "as the previous shot"
        ),
        motion=(
            "she looks down into the lens and slowly raises the jian, the "
            "brazier flames flare behind her, smoke drifts across the "
            "frame"
        ),
        sound=(
            "a slow controlled breath, the jian leaving the scabbard, fire "
            "roaring, wood creaking overhead"
        ),
        music="a single sustained string note swelling, no rhythm at all",
        note="把上一镜的主客关系倒过来：她从「被看的人」变成「看的人」。",
    ),
    ProjectShot(
        id="S09",
        title="最后一击",
        frames=39,
        seed=71178,
        refs=("prev",),
        characters=("ling-shuang", "dongchang-agent"),
        core=(
            "Medium action shot inside the same inn hall, the same woman from "
            "{P1} in her pale off-white hemp robe, driving her Ming dynasty "
            "straight jian in one horizontal slash across the chest of the last "
            "standing Dongchang agent, a gaunt male agent in a tea-brown hemp "
            "robe and a tall pointed brown felt hat, his curved sabre spinning "
            "out of his hand, dust and smoke bursting around them, the same "
            "lamplit hall and the same costumes"
        ),
        motion=(
            "one horizontal slash, the sabre is struck out of the agent's hand "
            "and spins away, the camera tracks the blade"
        ),
        sound=(
            "a heavy impact on the body, a sabre ringing through the air and "
            "landing on wood, a stumble, dust settling"
        ),
        music="a rising drum roll into one heavy hit, strings cut short",
        note="全片唯一的致命一击。用剑击中而不是刺穿，省掉血腥也省掉额外的人体模型。",
    ),
    ProjectShot(
        id="S10",
        title="剑入木柱 · 宣判",
        frames=39,
        refs=("prev",),
        core=(
            "Extreme close-up filling the frame, the blade of a Ming dynasty "
            "straight jian stabbed into a thick round wooden pillar, the wood "
            "splintering open along the grain around the blade, wood chips and "
            "sawdust flying, warm firelight from the right edge, smoke "
            "drifting past the blade"
        ),
        motion=(
            "the blade drives in with force, the wood splits and chips "
            "burst outward, the camera shakes, then steadies"
        ),
        sound=(
            "wood splitting and cracking loudly, the ring of the blade, "
            "chips hitting the floor, fire roaring nearby"
        ),
        music=(
            "a hard woodblock hit, a single low drum, the erhu stops "
            "completely"
        ),
        note=(
            "裁决用「把剑钉进柱子」表达，比刺穿人体高级，"
            "而且画面里只有木纹和铁器，不可能出错。"
        ),
    ),
    ProjectShot(
        id="S11",
        title="三人尽倒 · 收势",
        frames=39,
        expected_motion="still",
        refs=("prev",),
        characters=("ling-shuang",),
        core=(
            "Wide shot inside the same inn hall, the three Dongchang agents "
            "lying still on the wooden floorboards, the same woman from {P1} "
            "standing in the center foreground with her Ming dynasty straight "
            "jian lowered at her side, a lacquered screen and hanging paper "
            "lanterns behind her, an iron brazier of fire burning on the "
            "right, the same hall and the same costumes"
        ),
        motion=(
            "she lowers the jian slowly to her side and stands still as "
            "smoke drifts across the hall, the camera pulls back slowly"
        ),
        sound=(
            "fire crackling in the brazier, lanterns creaking on their "
            "cords, a hollow wind entering the doorway, absolute stillness"
        ),
        music="the erhu returns on one long descending line, nothing else",
        note="镜头开始往后撤，为空镜做过渡。",
    ),
    ProjectShot(
        id="S12",
        title="空镜 · 余韵",
        frames=39,
        expected_motion="still",
        refs=(),
        style="no-figures-wuxia",
        core=(
            "Wide shot inside the lamplit frontier inn hall after the fight, "
            "the hall completely deserted and swept empty, overturned wooden "
            "tables and scattered broken bowls on the wooden floorboards, two "
            "curved sabres and a Ming dynasty straight jian dropped on the "
            "floorboards with their handles pointing away, a lacquered screen "
            "split in two behind them, hanging paper lanterns still swaying, "
            "an iron brazier of fire burning on the right, thick smoke "
            "drifting through shafts of light from above"
        ),
        motion=(
            "smoke drifts slowly through the hall, the fire in the brazier "
            "flickers and the hanging paper lanterns sway gently in a faint "
            "draught, the camera holds and drifts a little to one side"
        ),
        sound=(
            "fire crackling, a hollow wind through the doorway, the faint "
            "creak of the lanterns, distant hooves outside, nothing else"
        ),
        music=(
            "the erhu fades out over a single low drone, leaving only the "
            "room sounds"
        ),
        note=(
            "**空镜必须断开接力**（refs 为空）—— 上一镜末帧会把人带回来。\n\n"
            "**style 换成 no-figures-wuxia** —— 默认底座那句 "
            "``Peking opera inspired stylized martial poses`` 是人物激活器，"
            "空镜会被它拉出三个做京剧姿势的人。\n\n"
            "**一个「人」字都不提** —— H3-Image 没有负向通道，"
            "``no people`` 会被正向激活。"
        ),
    ),
)

#: 全片首帧图统一到视频原生分辨率（见 :data:`FIRST_FRAME_RES`）。
_SHOTS = tuple(
    dataclasses.replace(s, width=FIRST_FRAME_RES[0], height=FIRST_FRAME_RES[1])
    for s in _SHOTS
)

PROJECT = Project(
    name="dragon-inn",
    title="龙门客栈 · 边塞客栈女侠 vs 三名东厂番子",
    shots=_SHOTS,
    style="@default",
    asset_refs=("A1",),
    characters=CHARACTERS,
    target_lufs=-20.0,
    note=(
        "12 镜 × 39 帧 = 468 帧 = 19.5 秒。末帧接力，"
        "12 镜共用同一张脸、同一套米白麻衣、同一间客栈、同一束逆光。"
    ),
)
