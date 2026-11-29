"""色戒 · 珠宝店 · 王佳芝与易先生（30 秒 / 20:9 / 24fps / 原生中文对白）

**这一段要拍什么**
----------------
1940 年代上海，一间打烊的珠宝店。易先生把一枚戒指推到王佳芝面前，两个人
隔着一只玻璃展柜说话。她身上带着刺杀任务，他心里清楚她的每一分挣扎——
全片没有动作，只有七段脸：正打、过肩、反打、极近特写。空间靠一盏铜罩台灯
和玻璃柜里的反光交代，情绪靠眼神、呼吸、和说话前那半秒的停顿。

**为什么是 7 段素材、不是剧本上的 4 个镜头**
----------------------------------------
剧本给的是四个镜头（5.8 / 10.7 / 7.7 / 5.8 秒），台词 148 字。按中文对白
自然语速（约 5 字/秒）算，148 字要 28–30 秒——四个镜头里塞三句长台词，
模型只能把字挤成一团，念不清也演不出来。所以按**台词密度**拆：

* 镜头一 = S01（易先生，一句）
* 镜头二 = S02A / S02B / S02C（王佳芝三句，机位逐段收紧：胸上 -> 锁骨上 -> 更紧）
* 镜头三 = S03A / S03B（易先生两句，同一机位，第二段略前倾）
* 镜头四 = S04（王佳芝，一句，极近特写）

七段各自只念一句——这是本仓库实测唯一稳定的原生对白单位（《大明宫词》
八镜八句）。代价是镜头二里有两次硬切，收益是每一句都口型干净。
成片仍按剧本的四段节奏走，`scripts/assemble_jewel_1940s.py` 里的 EDL 就是
那四个段落的边界。

**为什么七段都独立挂定妆照、不走近帧接力**
----------------------------------------
接力适合「同一个人在同一空间里连续运动」。这里全是正反打：S02 末帧是
王佳芝，S03 要切回易先生，接力会把易先生的脸往王佳芝的方向改。所以每段
都以角色定妆照为锚点独立生成，轴线靠提示词里的「朝画面右 / 朝画面左」锁死：

    画面左                        画面右
    易先生（深色三件套） ←— 对视 —→ 王佳芝（暗玫瑰色旗袍）
      朝右看                          朝左看

S01 / S03A 用**同一个 seed 与几乎逐字相同的场景描述**，让「硬切回易先生」
落在同一个机位、同一条光位上——剧本要求的「与镜头一完全统一」靠这个实现。

**画幅**
--------
1280×576 = 20:9（2.2222:1）原生画布，首帧图与视频同画幅。交付时 1.5×
lanczos 到 1920×864，仍是精确 20:9，不用裁。2.35 变形宽银幕在这里是错的：
它会压掉玻璃柜的横向层次，而且模型会自己按 2.35 构图。

**声音**
--------
台词写在 ``sound``（只进 ``overall_soundscape``，不进首帧图），由 H3 的
音视频联合生成直接出声，口型天生同步。全片**没有配乐**：每段 ``sound``
结尾都写死 no music / no score，成片只做逐段响度对齐，不加任何音乐层。
"""

from __future__ import annotations

from ..assets import Asset
from ..project import Character, Project, ProjectShot

#: 首帧图与视频共用 20:9 的 1280×576（0.74 MP）。8 GB 卡上比 1024×576
#: 贵约 25%，换来的是交付端只上采样 1.5×，20:9 一个像素都不用裁。
FRAME_RES = (1280, 576)

#: 角色圣经：逐字注入每一段，避免「同一个女人」这种相对描述被模型自由发挥。
JIAZHI_LOOK = (
    "Wang Jiazhi, a 23-year-old Chinese woman with a soft youthful oval face, soft clean "
    "brows, calm dark almond eyes with a faint coldness held behind them, a small "
    "straight nose, pale translucent skin with fine visible texture, delicate natural lips, black "
    "hair gathered into a low glossy roll at the nape with a soft side part and two "
    "small tortoiseshell pins, wearing a slim muted plum-rose silk qipao with a high "
    "mandarin collar, short cap sleeves, small jade buttons along the diagonal "
    "closure and a faint sheen across the shoulder"
)
YI_LOOK = (
    "Mr. Yi, a 38-year-old Chinese man with a gaunt angular face, deep-set narrow "
    "sharp eyes under heavy lids, strong level brows, high cheekbones, a thin hard "
    "mouth, short black hair combed flat and close to the skull with a clean side "
    "part, faint stubble along the jaw, wearing a charcoal-brown three-piece wool "
    "suit with a stiff white shirt collar, a dark muted wine silk tie, a plain "
    "silver tie clip and a folded cream pocket square"
)

CHARACTERS = (
    Character(id="jiazhi", look=JIAZHI_LOOK, anchor="Q1"),
    Character(id="yi", look=YI_LOOK, anchor="Q2"),
)

#: 同一间店，逐段复用同一段描述。景别全在胸口以上，背景只需要「对得上」。
ROOM = (
    "inside a sealed 1940s Shanghai jewellery shop at night, brass-framed glass "
    "display cases lining both sides, dark polished walnut and black lacquer "
    "cabinets, a low brass lamp with a cream silk shade throwing one warm pool of "
    "light, a velvet ring tray on the glass counter, heavy wine-red drapes drawn "
    "shut behind, deep amber highlights and dense black shadow, the air still and close"
)

#: 镜头一与镜头三共用的机位描述。**逐字相同**是刻意的：同 seed + 同文本
#: 才能让「硬切回易先生」看起来是一次连续拍摄里的两个时刻。
YI_SETUP = (
    "Close shot from the chest up of Mr. Yi, the same man from {P1}, standing at the glass counter, "
    + ROOM
    + ", his body angled three-quarters toward screen right with his face turned "
    "toward the woman just off screen right, the lamp behind him at frame right "
    "raking warm light across his cheekbone and the bridge of his nose while the far "
    "side of his face sinks into shadow, the display cases melting into soft amber "
    "bokeh behind him, 85mm portrait lens wide open, his chin lowered a little and "
    "his eyes soft and steady"
)

#: 王佳芝过肩三段的共同前景：易先生的肩在左下角占五分之一。
OVER_SHOULDER = (
    "the blurred dark shoulder of his wool suit and the edge of his collar fill the "
    "lower-left fifth of the frame"
)

ASSETS = (
    Asset(
        id="Q1",
        title="王佳芝 · 定妆（暗玫瑰旗袍）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=9301,
        style="shanghai-jewel-1940s",
        prompt=(
            "Casting portrait of Wang Jiazhi, a 23-year-old Chinese woman, youthful and a "
            "little fragile, framed from the waist up, her body turned three-quarters toward screen left, "
            "her face toward the camera with a calm neutral expression and her eyes "
            "open and clear, " + JIAZHI_LOOK + ", standing behind the glass counter "
            "of a sealed 1940s Shanghai jewellery shop at night, the low brass lamp "
            "at frame left lighting her cheek and collar in warm amber while the far "
            "side of her face falls into soft shadow, brass-framed display cases and "
            "dark walnut blurred behind her, the air still and close, 85mm portrait "
            "lens wide open, warm tungsten practical light, fine 35mm grain"
        ),
    ),
    Asset(
        id="Q2",
        title="易先生 · 定妆（深色三件套）",
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        seed=9302,
        style="shanghai-jewel-1940s",
        prompt=(
            "Casting portrait of Mr. Yi, a 38-year-old Chinese man, framed from the "
            "waist up, his body turned three-quarters toward screen right, his face "
            "toward the camera with a still, unreadable expression and his eyes open "
            "and level, " + YI_LOOK + ", standing behind the glass counter of a "
            "sealed 1940s Shanghai jewellery shop at night, the low brass lamp at "
            "frame right raking warm light across his cheekbone and jaw while the far "
            "side of his face sinks into shadow, brass-framed display cases and heavy "
            "wine-red drapes blurred behind him, the air still and close, 85mm "
            "portrait lens wide open, warm tungsten practical light, fine 35mm grain"
        ),
    ),
)

SHOTS = (
    ProjectShot(
        id="S01",
        title="正打 · 我不懂这些珠宝",
        frames=124,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=9311,
        refs=("Q2",),
        characters=("yi",),
        core=YI_SETUP,
        motion=(
            "he stays almost perfectly still, only the slow rise and fall of his "
            "breathing and one small shift of his eyes across her face, then his lips "
            "part and he speaks quietly and evenly, his gaze resting on her the whole "
            "time, the lamp glow trembling faintly on his cheekbone"
        ),
        sound=(
            "the sealed hush of a small jewellery shop, a faint electric clock ticking "
            "behind the counter, one dry rustle of wool suiting, and a low warm male "
            "voice speaking Chinese, slow and quiet, close and intimate: "
            '"我不懂这些珠宝，只是唯独喜欢看你戴上它的样子。" '
            "No music, no score, no narration"
        ),
        note="开场即脸：他卸掉杀气，用最轻的语气说最占有的一句话。",
    ),
    ProjectShot(
        id="S02A",
        title="过肩 · 我配不上",
        frames=107,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=9321,
        refs=("Q1",),
        characters=("jiazhi",),
        core=(
            "Over-the-shoulder close shot from behind Mr. Yi: " + OVER_SHOULDER +
            ", Wang Jiazhi, the same woman from {P1}, stands at the centre of the "
            "frame from the chest up facing screen left toward him, " + ROOM + ", warm lamp light from frame left on "
            "her brow and cheek with the rest of her face in soft shadow, her "
            "shoulders drawn in, the glass cases behind her melting into amber bokeh, "
            "85mm lens wide open, the two of them very close across the counter"
        ),
        motion=(
            "her eyes drop to the ring tray and then flick back up to his, her breath "
            "catches, her lips part and she speaks with a small tremor, her hands "
            "still at her sides"
        ),
        sound=(
            "the dead hush of the shop, the faint clock, a thread of silk shifting, "
            "and a soft young female voice speaking Chinese, quiet and unsteady: "
            '"我配不上这么贵重的东西，我承受不起。" No music, no score'
        ),
        note="过肩第一刀：他的肩压左下角，她在正中，退无可退。",
    ),
    ProjectShot(
        id="S02B",
        title="收紧 · 我们本来就不该有牵扯",
        frames=124,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=9322,
        refs=("Q1",),
        characters=("jiazhi",),
        core=(
            "Over-the-shoulder close shot from behind Mr. Yi, now closer: " +
            OVER_SHOULDER + ", Wang Jiazhi, the same woman from {P1}, fills the "
            "centre of the frame from the collarbone up, facing screen left, " + ROOM + ", the lamp light catching "
            "the wet lower rim of her eyes, her mouth slightly open, the shop behind "
            "her in soft amber blur, 85mm lens wide open, shallow focus on her lashes"
        ),
        motion=(
            "her eyes fill and shine, her lashes tremble, she swallows and forces the "
            "words out low, a breath snagging in her throat, her chin lifting a little "
            "as if to hold herself together"
        ),
        sound=(
            "the shop's stillness, one silk rustle, a short wet breath drawn in, and a "
            "soft young female voice speaking Chinese, low and strained: "
            '"我们本来就不该有牵扯，这条路，从一开始就是错的。" No music, no score'
        ),
        note="机位比 S02A 紧一档，水光先起，字才出来。",
    ),
    ProjectShot(
        id="S02C",
        title="再收紧 · 像一场虚无的美梦",
        frames=141,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=9323,
        refs=("Q1",),
        characters=("jiazhi",),
        core=(
            "Tight close shot of Wang Jiazhi's face, the same woman from {P1}, from the "
            "collarbone up, filling most of the frame, facing screen left, " + ROOM + ", the blurred edge of "
            "Mr. Yi's dark shoulder just at the lower-left corner, warm lamp light "
            "soft on her wet lashes and her trembling mouth, everything behind her "
            "sinking into dark amber, 85mm lens wide open, her eyes bright with "
            "standing tears"
        ),
        motion=(
            "the camera holds steady in one continuous take, her eyes swim, one breath "
            "shudders out of her, her lips move as if confessing rather than speaking, "
            "her gaze held on his"
        ),
        sound=(
            "a sealed room, a faint clock, a small wet catch in her throat, and a soft "
            "young female voice speaking Chinese, breaking and quiet: "
            '"我每次和你在一起，都像一场虚无的美梦，清醒之后，只剩满身罪孽。" '
            "No music, no score"
        ),
        note="镜头二的收尾：伪装全掉，只剩身不由己。",
    ),
    ProjectShot(
        id="S03A",
        title="反打 · 眼底的暗沉",
        frames=124,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=9311,
        refs=("Q2",),
        characters=("yi",),
        core=YI_SETUP,
        motion=(
            "he holds perfectly still, the warmth drains out of his eyes and his jaw "
            "tightens once, his gaze dropping to her mouth and back up, then he speaks "
            "slowly, his voice low and even"
        ),
        sound=(
            "the shop's dead hush, a faint electric clock, the creak of a glass case "
            "settling in its brass frame, and a low warm male voice speaking Chinese, "
            "quiet and certain: "
            '"你和我在一起，就无需惧怕任何风雨，没人敢惊扰你半分。" No music, no score'
        ),
        note="同 seed 同机位硬切回来：温柔还在，掌控欲从眼底浮上来。",
    ),
    ProjectShot(
        id="S03B",
        title="前倾 · 都抵不过你",
        frames=90,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=9312,
        refs=("Q2",),
        characters=("yi",),
        core=(
            "Close shot from the chest up of Mr. Yi, the same man from {P1}, leaning a few centimetres closer "
            "to the glass counter, " + ROOM + ", his face turned toward screen right, "
            "the lamp light now harder on his cheekbone and the far side of his face "
            "in deep shadow, the display cases soft amber behind him, 85mm lens wide "
            "open, his eyes locked forward and his mouth thin"
        ),
        motion=(
            "he leans in a fraction more and holds her eyes, unblinking, his "
            "voice dropping to almost a whisper, absolutely certain, the lamp glow "
            "steady on his cheek"
        ),
        sound=(
            "the hush of the sealed shop, a faint clock, one dry rustle of wool as he "
            "leans closer, and a low warm male voice speaking Chinese, barely above a "
            "whisper: "
            '"对错、利弊、身份，在我这里，都抵不过你。" No music, no score'
        ),
        note="同一轴线再压近：这句话是他的投降，也是他的占有。",
    ),
    ProjectShot(
        id="S04",
        title="极近 · 心甘情愿，别无退路",
        frames=124,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        seed=9331,
        refs=("Q1",),
        characters=("jiazhi",),
        core=(
            "Tight close shot of Wang Jiazhi's face, the same woman from {P1}, from the "
            "collarbone up, filling the frame, her gaze steady toward screen left, tears standing in her eyes "
            "and one wet line already on her cheek, the warm lamp light soft on her wet "
            "lashes and the corner of her mouth, the shop behind her dissolved into "
            "dark amber and shadow, 85mm lens wide open"
        ),
        motion=(
            "the camera holds steady in one continuous take, a tear trembles on her "
            "lower lash and stays there, her lower lip shakes once, then her eyes "
            "clear and she speaks almost calmly, a breath leaving her at the end"
        ),
        sound=(
            "the sealed room, the faint clock, a soft unsteady breath, and a soft young "
            "female voice speaking Chinese, broken and quiet, almost at peace: "
            '"可我这一生，终究是栽在你手里，心甘情愿，别无退路。" No music, no score'
        ),
        note="收在眼睛里：不哭出来，比哭出来更狠。",
    ),
)

PROJECT = Project(
    name="lust-caution-jewel",
    title="色戒 · 珠宝店",
    style="shanghai-jewel-1940s",
    asset_refs=("Q1", "Q2"),
    assets=ASSETS,
    characters=CHARACTERS,
    shots=SHOTS,
    target_lufs=-20.0,
    note=(
        "7 段素材 / 720 帧 EDL / 30.000s / 20:9 / 24fps。\n"
        "四段剧情节拍：S01 正打 → S02A-B-C 过肩三段收紧 → S03A-B 反打两段 → S04 极近特写。\n"
        "轴线：易先生在画面左、朝右看；王佳芝在画面右、朝左看，全程不互换。\n"
        "无配乐：台词只走 H3 原生音视频联合生成，成片不加音乐层。"
    ),
)
