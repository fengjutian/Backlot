"""雨夜东京 · 特工飙车追逐（20 秒 / 16:9 / 24fps / 8 镜）

**这一段要拍什么**
----------------
好莱坞动作片式的开场追车：一个年轻特工在雨夜的东京被追兵咬住，从车内到
街道、从航拍到隧道，最后冲出隧道甩掉追兵，消失在霓虹人海里。八镜是
一条完整的动作曲线：静（系安全带）→ 起（冲出）→ 压（后视镜看见追兵）
→ 打（猛打方向）→ 险（擦过出租车）→ 大（航拍突围）→ 快（隧道冲刺）
→ 收（冲出隧道、拉远）。

**为什么八镜各自挂锚点图、不走末帧接力**
--------------------------------------
接力适合「同一个人在同一空间里连续运动」（龙门客栈那条线）。这条片子相反：
八镜是**八个完全不同的机位**——车内近景、地面低机位、车内 POV、手部特写、
侧面横移、航拍、隧道、远景。让 S02 接着 S01 的末帧长，模型会把车内的脸
硬拉成车外的街景，构图和人物一起崩。

所以这里走**覆盖拍摄（coverage）**：每一镜以锚点图独立生成。
两张锚点：
  * ``C1`` 人物定妆照（半身）——只有 S01 的正脸和 S03 的后视镜里能看到脸，
    其余镜头脸不可见或极小，人物一致性靠这张图 + ``look`` 逐字注入兜住；
  * ``C2`` 车辆定妆照（四分之三前侧）——车是这条片子真正的主角，
    它在 S02/S05/S06/S07/S08 里反复出现，必须长得一样。
S04 是手套特写，不挂参考图（挂半身像反而会把构图拽回人像）。

**为什么戴手套**
--------------
手部特写是 AI 最容易长出六根手指的地方。黑色驾驶手套把「手指数量」变成
一个可以被描述覆盖的细节（指节轮廓、皮革褶皱），比裸手稳得多，
而且符合特工的人设。

**时长**
--------
生成端逐镜 73 帧（3.04s），成片按 ``scripts/assemble_tokyo_chase.py`` 里的
``EDL`` 逐镜裁到 **480 帧 = 20.000s**——8 镜的帧数只能落在 ``17k+5`` 网格上，
凑不出整 20 秒，裁切是唯一能保证「总长 20.000s + 24fps」的做法。

**本机实测（2026-11-26，RTX 4060 8GB / 16GB 内存）**
------------------------------------------------
* 资产 2 张：81.7s（46.0s + 35.7s）；
* 八镜 2087.4s（34.8 min）：首帧图 43.1–191.8s，视频 172.4–180.6s，全程未 OOM；
* 成片 20.000s / 480 帧 / 1920×1080 / -16.21 LUFS / -1.51 dBTP；
* 完整复盘见 ``docs/10_项目实录_雨夜东京.md``。
"""

from h3.assets import Asset
from h3.project import Character, Project, ProjectShot

#: 首帧图与视频都用 16:9 的 1024×576（= 0.59MP，和模型原生 1216×512 同一量级，
#: 8GB 卡上这是唯一能稳定跑完 8 镜的档位）。交付时 2× 上采样到 1920×1080。
FRAME_RES = (1024, 576)

#: 角色圣经：逐字注入每一镜，避免「同一个男人」这种相对描述被模型自由发挥。
#: 左眉那道细疤是**故意的身份记号**——远景/侧脸里它就是「还是他」的证据。
KAI_LOOK = (
    "Kai, a lean 29-year-old East Asian man with a narrow angular face, high sharp "
    "cheekbones, deep-set dark eyes, straight black brows, a short straight nose, "
    "thin lips, short black hair swept back and damp with rain, a thin pale scar "
    "through his left eyebrow, wearing a black technical trench coat with a high "
    "collar over a charcoal turtleneck"
)

#: 车辆圣经。车在这条片子里出场 5 次，必须每一次都是同一台。
CAR = (
    "a matte black 1990s Japanese two-door coupe with a low wide stance, squared "
    "fenders, a thin full-width red tail-light bar, dark tinted glass and wide "
    "black alloy wheels"
)

#: 雨夜东京的街道底座：逐镜复用同一段描述，保证八镜是同一座城市、同一场雨。
CITY = (
    "a rain-soaked Tokyo street at night, walls of stacked vertical neon signage "
    "in Japanese characters, wet asphalt mirroring the signs, rain falling in "
    "visible streaks, low rain haze and backlit spray"
)

CHARACTERS = (
    Character(id="kai", look=KAI_LOOK, anchor="C1"),
)

ASSETS = (
    Asset(
        id="C1",
        title="Kai · 定妆（黑色长风衣）",
        width=1024,
        height=1024,
        seed=9101,
        style="tokyo-rain-chase",
        prompt=(
            "Bust portrait of Kai, a lean 29-year-old East Asian man, framed from "
            "the chest up, three-quarter view turned slightly toward screen right, "
            "cold composed expression with his eyes open and clear, narrow angular "
            "face, high sharp cheekbones, deep-set dark eyes, straight black brows, "
            "a short straight nose, thin lips, short black hair swept back and damp "
            "with rain, a thin pale scar through his left eyebrow, wearing a black "
            "technical trench coat with a high collar over a charcoal turtleneck, "
            "standing under a neon sign on a rain-soaked Tokyo street at night, cold "
            "cyan light raking his cheek from frame left and a small warm sodium "
            "edge on the other side, rain droplets on his shoulders, blurred neon "
            "signage and falling rain behind him, shallow depth of field"
        ),
    ),
    Asset(
        id="C2",
        title="特工座驾 · 定妆（哑光黑双门跑车）",
        width=1024,
        height=576,
        seed=9102,
        style="tokyo-rain-chase",
        prompt=(
            "Three-quarter front view of " + CAR + ", parked on a rain-soaked Tokyo "
            "street at night, headlights on and blazing through the rain haze, "
            "raindrops beading on the matte black paint, wet asphalt mirroring cyan "
            "and red neon signage around it, steam rising from the road, blurred "
            "neon signs and a distant crossing behind the car, low camera at bumper "
            "height, shallow depth of field"
        ),
    ),
)

SHOTS = (
    ProjectShot(
        id="S01",
        title="系紧安全带 · 车内近景",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("C1",),
        characters=("kai",),
        core=(
            "Tight close-up inside the cabin of the coupe, Kai's face and shoulders "
            "filling the frame, the same man from {P1}, sitting in the driver's seat, "
            "his right hand pulling the black seatbelt strap across his chest, rain "
            "streaking down the side window behind him, cold blue neon from the "
            "street sweeping across his cheekbone, a faint dashboard glow under his "
            "jaw, the dark cabin falling away behind him, shallow depth of field"
        ),
        motion=(
            "his hand snaps the buckle home with a solid click, his jaw tightens and "
            "his eyes lock forward, a band of blue neon light sweeps across his face "
            "as the engine catches and revs"
        ),
        sound=(
            "rain hammering the roof of the car, the hard click of a seatbelt "
            "buckle, a low engine idling and then revving, a distant siren far down "
            "the street"
        ),
        music="a low pulsing synth bass with a metallic tick, tense and slow",
        # 开场本来就是「静」的：实测帧间差异 2.20，踩在静帧判定的边上。
        # 标 still 是为了将来跑 --qa-retry 时**只量不重拍**——它没有被拍坏。
        expected_motion="still",
        note="开场不给城市，先给一张脸和一声卡扣。观众从这里开始紧张。",
    ),
    ProjectShot(
        id="S02",
        title="冲出街口 · 低机位跟拍",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("C2",),
        core=(
            "Low-angle tracking shot at street level in front of " + CAR + ", the "
            "same car from {P1}, its headlights blazing through the rain haze, tires "
            "cutting through standing water on the flooded asphalt, " + CITY + " "
            "on both sides, the camera close to the road surface so the car looms "
            "over it, buildings and neon smeared with speed"
        ),
        motion=(
            "the coupe launches forward and fills the frame, sheets of water "
            "exploding from the tires, the camera whipping back to keep it in frame "
            "as it passes, neon reflections dragging across the wet road"
        ),
        sound=(
            "a hard downshift and a roaring engine, water slapping the underbody, "
            "rain hammering the ground, a siren rising somewhere behind"
        ),
        music="driving percussion enters, a distorted bass pulse on the beat",
        note="第一个爆点：低机位把「冲出来」拍成压迫感，水花是这次爆点的形体。",
    ),
    ProjectShot(
        id="S03",
        title="后视镜里的追兵 · 车内 POV",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("C1",),
        characters=("kai",),
        core=(
            "First-person view from the driver's seat looking forward through the "
            "windshield of the coupe, rain sheeting across the glass, the wet street "
            "and neon signs rushing toward the camera, and at the top of the frame "
            "the rear-view mirror holds a clear reflection of Kai's eyes, the same "
            "man from {P1}, with two pairs of headlights swelling in the mirror "
            "behind him, the dark dashboard and steering wheel rim in the lower "
            "foreground"
        ),
        motion=(
            "the wipers slap across the glass, the headlights in the mirror swell "
            "and flare into glare, his eyes flick up to the mirror and back to the "
            "road, neon streaks smearing across the windshield"
        ),
        sound=(
            "rain drumming on the roof, windshield wipers thumping, a strained "
            "engine, wet tires and a second engine growing louder behind"
        ),
        music="a ticking hi-hat pattern under a rising synth drone",
        note="压力来自镜子：观众和他同时看见追兵。一镜里只有「向前」和「后面」两个方向。",
    ),
    ProjectShot(
        id="S04",
        title="猛打方向盘 · 手部特写",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=(),
        core=(
            "Tight close-up on a pair of black leather gloved hands wrenching a "
            "black three-spoke steering wheel hard to the right, knuckles taut under "
            "the leather, a thin red centering stripe on the wheel rim, water "
            "droplets flung across the windshield in the foreground bokeh, cold blue "
            "and red neon smearing across the dashboard, the cabin dark around the "
            "hands"
        ),
        motion=(
            "the hands snap the wheel hard right, the wheel shudders under the "
            "strain, water droplets streak across the frame, the whole cabin leans "
            "into the slide"
        ),
        sound=(
            "a sharp tire squeal, water hissing under the tires, a low engine growl, "
            "the steering column creaking under the strain"
        ),
        music="one low brass hit, then the percussion drops out for a beat",
        note="不挂参考图：手套+方向盘是纯物件特写，挂人像会把构图拽回脸。",
    ),
    ProjectShot(
        id="S05",
        title="擦过的出租车 · 侧面横移",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("C2",),
        core=(
            "Fast lateral tracking shot beside " + CAR + ", the same car from {P1}, "
            "as it skims past a yellow Tokyo taxi at a flooded intersection, sheets "
            "of water bursting outward from both cars, crosswalk stripes and neon "
            "signage mirrored in the standing water, the taxi's roof light swinging, "
            "blurred figures under umbrellas on the far pavement, " + CITY
        ),
        motion=(
            "the coupe slices past the taxi within centimetres, a wall of water "
            "exploding outward and splattering the lens, the camera racing sideways "
            "to keep pace, neon reflections tearing across the frame"
        ),
        sound=(
            "a violent splash and a long tire screech, the taxi horn blaring once, "
            "rain and neon hum, a pursuing engine closing in"
        ),
        music="percussion slams back in, double time",
        note="第二个爆点：水花就是碰撞。擦身而过的距离必须小到不真实。",
    ),
    ProjectShot(
        id="S06",
        title="车流突围 · 低空航拍",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("C2",),
        ref_max_side=768,
        core=(
            "Low aerial drone shot looking down at a rain-soaked Tokyo avenue at "
            "night, " + CAR + ", the same car from {P1}, cutting across lanes "
            "between glowing traffic, a black pursuer SUV locked two cars behind "
            "it, long light trails from headlights and tail-lights, the whole street "
            "washed in cold blue haze, stacked neon signs along both sides, "
            "rainwater sheeting across the asphalt"
        ),
        motion=(
            "the drone descends and tracks forward as the coupe weaves through "
            "traffic, the pursuer swerving to follow, light trails stretching behind "
            "both cars, rain haze drifting through the frame"
        ),
        sound=(
            "a wide city roar of wet traffic, two engines weaving through it, rain "
            "on metal and a distant siren"
        ),
        music="strings enter high and tight over the driving percussion",
        note="唯一一个把城市摊开的镜头：观众需要知道「他们在哪、被谁咬住」。",
    ),
    ProjectShot(
        id="S07",
        title="隧道冲刺 · 明暗交错",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("C2",),
        core=(
            "Inside a concrete Tokyo tunnel, " + CAR + ", the same car from {P1}, "
            "surging down the centre lane toward a bright tunnel exit, red and blue "
            "tail-lights smearing along the tiled walls, sodium tunnel lamps "
            "strobing across the wet bodywork, rain blowing in from the tunnel mouth "
            "ahead, the road glossy with water"
        ),
        motion=(
            "the car accelerates and cuts across a lane, tunnel lamps flashing over "
            "the bodywork in a rapid strobe, the bright exit swelling ahead, spray "
            "kicking up from the tires"
        ),
        sound=(
            "a tunnel roar with a long concrete echo, sodium lamps whipping past, "
            "the engine at full throttle, water hissing under the tires"
        ),
        music="a rising snare roll and a sustained high string",
        note="节奏最快的一镜：灯光频闪替代剪辑点，出口的光就是倒计时。",
    ),
    ProjectShot(
        id="S08",
        title="冲出隧道 · 拉远收尾",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("C2",),
        core=(
            "Wide shot outside the mouth of the tunnel: " + CAR + ", the same car "
            "from {P1}, bursts out into the neon rain, a black pursuer SUV skidding "
            "to a stop behind a row of orange traffic barriers across the tunnel "
            "exit, the wet street opening into a crowded neon avenue, umbrellas and "
            "blurred figures on the pavements, the city receding into blue rain haze"
        ),
        motion=(
            "the coupe races out into the rain and shrinks down the avenue, the "
            "pursuer skids and stops hard against the barriers, the camera pulls "
            "back and rises, neon reflections spreading across the wet road"
        ),
        sound=(
            "the engine note opening up and fading away, tires hissing, a barrier "
            "clattering, rain and a far-off siren, then the city ambience alone"
        ),
        music="the percussion drops away, one long low string note holds and fades",
        note="收尾要「松开」：追兵被路障拦住，镜头拉远，人海把车吃掉。",
    ),
)

#: 成片剪辑点（帧 / 24fps）。逐镜视频生成 73 帧（3.042s），这里裁到剧本的节奏，
#: 合计 **480 帧 = 20.000s** —— 生成端凑不出这个总长，只能靠裁。
#: 与 ``scripts/assemble_tokyo_chase.py`` 里的 ``EDL`` 一一对应（那里是入帧+时长）。
CUT_FRAMES = {
    "S01": 58,
    "S02": 58,
    "S03": 58,
    "S04": 52,
    "S05": 52,
    "S06": 58,
    "S07": 71,
    "S08": 73,
}

PROJECT = Project(
    name="tokyo-chase",
    title="雨夜东京 · 特工飙车追逐",
    style="tokyo-rain-chase",
    asset_refs=("C1", "C2"),
    assets=ASSETS,
    characters=CHARACTERS,
    shots=SHOTS,
    target_lufs=-17.0,
    note=(
        "8 镜 / 16:9 / 24fps / 20.000s。覆盖拍摄：每镜以锚点图独立生成，"
        "C1 锁人物、C2 锁车。S04 手部特写不挂参考图。"
    ),
)
