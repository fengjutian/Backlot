"""赛博剑客 vs 仿生战士 —— 雨夜霓虹街道上的单挑，末帧接力的多镜短片。

题材与底座
------------

《银翼杀手》(1982) 式的 1982 科幻：**琥珀配青**、雨夜湿地面反光、
体积蒸汽、35mm 变形宽银幕。底座是 :file:`styles/cyberpunk-blade-runner/`，
**逐字复用**，全片共用这一份。

两个角色
--------

* **赛博剑客**（女）：长黑风衣、哑光灰装甲片、高马尾，
  直刃剑上有细窄的青色光带。
* **仿生战士**：高个，苍白的仿生皮肤覆盖在深色机械关节上，
  窄长脸上一道横向红色视觉缝。

这两个人物**没有每镜都挂定妆照**——8GB 卡上双参考图会让首帧图从
~270 秒涨到 1474 秒（实测），12 镜根本跑不完。所以这里用的是
**接力帧锚定双方 + 文字自带身份**：

* 接力帧（``{P1}``）负责**场景、雨、光线**，以及画面里确实看得到的两个人；
* 每镜的 core **逐字重复**两个角色的外貌描述——不靠 ``{P1}`` 传身份。

这条规矩是从龙门客栈学来的：``{P1}`` 锚定的是「参考图里**看得见**的那个东西」。
如果某一镜切到特写、主体只剩一只手，接力帧里就没有身份了，
下一镜必然换脸换装（见 :ref:`docs/04` §2.5）。**所以这里刻意不切纯手部特写**，
每一镜都让两个人同框。

首镜例外：``refs=("A6", "A7")`` 挂两张定妆照（剑客 + 仿生战士），
因为第一镜必须**同时**建立两个人，而接力帧还不存在。
这一镜最贵（约 25 分钟），但它换来后面五镜的身份锚点。

这两张定妆照**定义在项目里**（:data:`ASSETS`），用
``h3 project assets cyberpunk-duel`` 生成，产物落在 ``work/assets/``。
它们不属于《空山剑影》的资产表——那是武侠底座、武侠人物，
挂在那张计划底下是错的归属。

时轴
----

6 镜 × 39 帧 = 234 帧 = 9.75 秒 @ 24fps。
帧数必须落在 17k+5 网格上（5/22/39/56/73…），项目模式**永远不许**减帧。

底座与空镜
----------

末镜是空镜：**零参考图 + 换 :file:`styles/no-figures-cyberpunk/` 底座**
（删掉默认底座里 ``futuristic 1980s costumes of long trench coats and
industrial workwear`` 这句——它和武侠底座的 ``Peking opera inspired stylized
martial poses`` 一样是**人物激活器**，会把穿风衣的人拉进空镜），
描述里一个「人」字都不提。
"""

from __future__ import annotations

import dataclasses

from ..assets import Asset
from ..project import Project, ProjectShot

#: 成片原生分辨率。首帧图直接用这个尺寸——成片本来就是这个尺寸，
#: 零画质损失，却省掉大量采样激活与 VAE 解码显存。
FIRST_FRAME_RES = (1216, 512)

#: 剑客的外貌。**每一镜都要逐字重复**，不靠 ``{P1}`` 传。
#:
#: 注意这里**不带占位符**：占位符由每镜自己决定指谁（S01 指定妆照，
#: 后面几镜指接力帧），外貌描述则是两边共用的常量。
SWORD_LOOK = (
    "a lean young female swordfighter in a long black trench coat over matte "
    "grey armour plates, her black hair pulled into a high ponytail, a narrow "
    "straight blade with a thin cyan light running along the fuller"
)

#: 仿生战士的外貌。同上。
ANDROID_LOOK = (
    "a tall pale biomechanical android, smooth white synthetic skin stretched "
    "over exposed dark joint mechanisms, a narrow cybernetic face with a "
    "single horizontal red visor slit"
)

#: 场景。同一段在每一镜里重复，保证雨、光线、色调不飘。
PLACE = (
    "a rain-soaked neon arcade at night, wet asphalt mirroring magenta and "
    "cyan signage, heavy steam drifting through backlit shafts of light"
)

#: 定妆照的分辨率。跟《空山剑影》的 A1 一致：H3-Image 按**画面面积**
#: 调优，2048×2048 ≈ 4.2MP 是它的甜点区。
ASSET_RES = (2048, 2048)

#: 项目自带的资产底图。
#:
#: 这两张**不是**《空山剑影》的资产——那是武侠底座、武侠人物。
#: 它们属于这条赛博线，所以定义跟着项目走，用
#: ``h3 project assets cyberpunk-duel`` 生成。
#:
#: 关键约束：**定妆照和成片必须共用同一份底座**
#: （``cyberpunk-blade-runner``）。底座换了，定妆照和成片的调子就飘了，
#: 剑客的脸会从「琥珀配青」漂成别的东西。
ASSETS = (
    Asset(
        id="A6",
        title="赛博剑客定妆照",
        width=ASSET_RES[0],
        height=ASSET_RES[1],
        seed=19710106,
        refs=(),
        style="cyberpunk-blade-runner",
        note=(
            "全片头号锚点。纯文生图，先把这张脸认准再往下走。\n\n"
            "**底座和成片同源** —— 换题材时最容易漏掉这一条："
            "定妆照用武侠底座、成片用赛博底座，脸认准了但调子对不上，"
            "第一镜就会把人物重掷一遍。"
        ),
        prompt=(
            "Film publicity still, waist-up portrait of a cyberpunk blade runner, a lean "
            "young East Asian woman swordfighter, a sharp angular face with high "
            "cheekbones, dark steady eyes, black hair pulled back into a high ponytail, "
            "wearing a long black trench coat with the collar turned up over matte grey "
            "armour plates, a narrow straight steel blade with a thin cyan light running "
            "along the fuller held low across her body, standing in three-quarter view "
            "against a plain dark charcoal backdrop, a hard cyan rim light from the "
            "right and a dim warm amber fill from the left, rain beading on the coat "
            "shoulders, face and both hands inside the frame, sharp focus on the eyes."
        ),
    ),
    Asset(
        id="A7",
        title="仿生战士定妆照",
        width=ASSET_RES[0],
        height=ASSET_RES[1],
        seed=19710107,
        refs=(),
        style="cyberpunk-blade-runner",
        note=(
            "反派锚点。苍白仿生皮肤 + 深色机械关节 + 横向红色视觉缝，"
            "三个特征必须一次定死——它出现得晚，靠的是「不是人」的外形。"
        ),
        prompt=(
            "Film publicity still, waist-up portrait of a biomechanical android, a tall lean "
            "figure of smooth white synthetic skin stretched over exposed dark joint "
            "mechanisms, a narrow cybernetic face with a single horizontal red visor slit "
            "across the eye line, segmented metal fingers on both hands, visible servo "
            "pistons and cable bundles at the neck and shoulder, standing in "
            "three-quarter view against a plain dark charcoal backdrop, a hard red rim "
            "light from the left and a dim cyan fill from the right, head slightly bowed, "
            "face and both hands inside the frame, sharp focus on the face."
        ),
    ),
)

_SHOTS = (
    ProjectShot(
        id="S01",
        title="立 · 对峙",
        frames=39,
        expected_motion="still",
        # 首镜挂两张定妆照：这一镜必须同时建立两个人，接力帧还不存在。
        # {P1}=剑客定妆照，{P2}=仿生战士定妆照。
        refs=("A6", "A7"),
        core=(
            "Wide shot in " + PLACE + ", the same young swordfighter as in "
            "{P1}, " + SWORD_LOOK + ", standing on the left with her blade "
            "held low across her body, facing the same pale biomechanical "
            "android as in {P2}, " + ANDROID_LOOK + ", advancing from the "
            "right, a long gap of wet asphalt between them, rain streaking "
            "through the neon light, the two figures mirrored in the flooded "
            "pavement below"
        ),
        motion=(
            "rain falls steadily, the neon signs flicker and their reflections "
            "shudder on the wet asphalt, the android takes one slow step "
            "forward, the camera drifts in very slightly"
        ),
        sound=(
            "dense rain on metal and glass, a low electrical hum from the "
            "signage, distant traffic, a slow servo whir from the android"
        ),
        music=(
            "a single sustained bass note under the rain, no melody"
        ),
        note="两角色的定妆照都在这一镜生效，后面五镜靠接力帧续命。",
    ),
    ProjectShot(
        id="S02",
        title="动 · 剑客拔剑",
        frames=39,
        refs=("prev",),
        core=(
            "Medium shot in " + PLACE + ", the same young swordfighter as in "
            "{P1}, " + SWORD_LOOK + ", drawing the blade back and up into a "
            "guard, the same pale biomechanical android as in {P1}, "
            + ANDROID_LOOK + ", closing the distance with its arms raised, "
            "the cyan line of the sword lighting her face and the red visor "
            "slit of the android lighting the rain between them, the same "
            "rain and the same neon as the previous shot"
        ),
        motion=(
            "the blade comes out of the sheath in one continuous draw, a spray "
            "of water arcs off the edge, the android lunges, the camera tracks "
            "the sword across the frame"
        ),
        sound=(
            "a long metallic draw, rain hammering the pavement, a servo "
            "whirring up in pitch, boots skidding on wet ground"
        ),
        music="the bass note tightens into a low pulse",
        note="剑客身份最容易在这一镜丢——接力帧里她是背对镜头的。文字必须写死。",
    ),
    ProjectShot(
        id="S03",
        title="冲 · 仿生战士逼近",
        frames=39,
        refs=("prev",),
        core=(
            "Low angle shot in " + PLACE + ", the same pale biomechanical "
            "android as in {P1}, " + ANDROID_LOOK + ", charging straight down "
            "the arcade toward the camera, the red visor slit glowing harder, "
            "servos and pistons visible under the white synthetic skin, the "
            "same young swordfighter as in {P1}, " + SWORD_LOOK + ", braced "
            "low in the background with the blade across her body, spray of "
            "water kicking up around the android's feet, the same rain and "
            "the same neon as the previous shot"
        ),
        motion=(
            "the android runs, each step throwing a sheet of water, the red "
            "visor flare grows brighter and brighter, the camera shakes with "
            "the impact"
        ),
        sound=(
            "servo motors and hydraulic hissing, heavy impacts in the water, "
            "rain, a rising whine from the android"
        ),
        music=(
            "the pulse doubles in tempo, a snare roll building underneath"
        ),
        note="低机位。让仿生战士的脸占画面，身份由「苍白皮肤 + 红视觉缝」锚定。",
    ),
    ProjectShot(
        id="S04",
        title="击 · 刀剑相交",
        frames=39,
        refs=("prev",),
        core=(
            "Close shot in " + PLACE + ", the straight blade of the same young "
            "swordfighter as in {P1}, " + SWORD_LOOK + ", locked against the "
            "android's forearm blade, the same pale biomechanical android as "
            "in {P1}, " + ANDROID_LOOK + ", the cyan light of the sword and "
            "the red glow of the visor meeting at the point of contact, "
            "sparks and a burst of steam where the rain hits the hot metal, "
            "both fighters fully in frame, the same rain and the same neon as "
            "the previous shot"
        ),
        motion=(
            "the blades grind and lock, sparks spray across the frame, the "
            "steam bursts outward, the camera pushes in hard"
        ),
        sound=(
            "a hard ringing clash of metal on metal, the ring decaying, "
            "grinding metal under strain, rain hissing on hot metal, "
            "heavy breathing close by"
        ),
        music=(
            "one sharp string strike held as a long ringing drone, "
            "everything else drops out"
        ),
        note="全片的力度顶点。**双方都在画面里**——这一镜刻意不做纯手部特写。",
    ),
    ProjectShot(
        id="S05",
        title="收 · 仿生战士倒地",
        frames=39,
        expected_motion="still",
        refs=("prev",),
        core=(
            "Wide shot in " + PLACE + ", the same pale biomechanical android "
            "as in {P1}, " + ANDROID_LOOK + ", collapsing onto the wet asphalt "
            "with its red visor slit flickering and dimming, steam and sparks "
            "rising from the broken forearm, the same young swordfighter as in "
            "{P1}, " + SWORD_LOOK + ", standing over it with the blade "
            "lowered, her trench coat heavy with rain, the neon reflections "
            "broken by the impact, the same rain and the same neon as the "
            "previous shot"
        ),
        motion=(
            "the android hits the ground and slides, a sheet of water spreads "
            "out from under it, the visor light flickers twice and fades, the "
            "woman settles into a low stance, the camera tilts down with the fall"
        ),
        sound=(
            "a heavy impact on asphalt, water and broken metal, a dying "
            "electrical whine, rain, breathing"
        ),
        music=(
            "the snare cuts out, a low drone swells and then recedes"
        ),
        note="张力松开一半。**雨还在下**——和前面同一场雨，别换成另一场。",
    ),
    ProjectShot(
        id="S06",
        title="空镜 · 余韵",
        frames=39,
        expected_motion="still",
        refs=(),
        style="no-figures-cyberpunk",
        core=(
            "Wide shot in " + PLACE + ", the arcade completely deserted, "
            "ripples of rain breaking the neon reflections on the asphalt, a "
            "straight sword dropped on the wet ground with its handle "
            "pointing away, scattered sparks and a torn length of dark "
            "coating lying in the water, steam drifting through the shafts of "
            "sign light, a fire door at the far end throwing warm amber light "
            "across the blue"
        ),
        motion=(
            "rain falls steadily on the flooded asphalt, the neon reflections "
            "shudder, steam drifts slowly through the light shafts, the camera "
            "holds and drifts a little to one side"
        ),
        sound=(
            "rain on asphalt, a distant hum from the signage, a faint "
            "electrical crackle dying away, nothing else"
        ),
        music=(
            "the drone fades out completely, leaving only the rain"
        ),
        note=(
            "**空镜必须断开接力**（refs 为空）—— 上一镜末帧会把人带回来。\n\n"
            "**style 换成 no-figures-cyberpunk** —— 底座里 "
            "``futuristic 1980s costumes of long trench coats and industrial "
            "workwear`` 是**人物激活器**，空镜会被它拉出一个穿风衣的人。\n\n"
            "**一个「人」字都不提** —— H3-Image 没有负向通道，"
            "``no people`` 会被正向激活。\n\n"
            "**武器写 dropped** —— 「描述一件武器」就会顺手画出拿着它的人。"
        ),
    ),
)

#: 全片首帧图统一到视频原生分辨率（见 :data:`FIRST_FRAME_RES`）。
_SHOTS = tuple(
    dataclasses.replace(s, width=FIRST_FRAME_RES[0], height=FIRST_FRAME_RES[1])
    for s in _SHOTS
)

PROJECT = Project(
    name="cyberpunk-duel",
    title="赛博剑客 vs 仿生战士 · 雨夜霓虹街道",
    shots=_SHOTS,
    style="cyberpunk-blade-runner",
    assets=ASSETS,
    asset_refs=("A6", "A7"),
    target_lufs=-20.0,
    note=(
        "6 镜 9.75 秒。首镜挂两张定妆照（A6 剑客 / A7 仿生战士）"
        "——它是全片唯一一次双参考图，约 25 分钟；后面五镜单参考图接力，"
        "每镜约 8 分钟。\n\n"
        "两个角色的外貌在每一镜的 core 里**逐字重复**，不靠 ``{P1}`` 传身份："
        "接力帧只锚定「看得见的」东西（场景、雨、光线），"
        "身份必须由文字 + 首镜定妆照兜住。\n\n"
        "**开跑顺序**：先 ``h3 project assets cyberpunk-duel`` 出 A6/A7，"
        "再 ``h3 project run cyberpunk-duel``。缺定妆照的话第一镜直接"
        "报「参考资产缺失」。"
    ),
)
