"""大明宫词 · 太平与薛绍 · 新婚夜对峙（15 秒 / 16:9 / 24fps）

**这一段要拍什么**
----------------
《大明宫词》里太平公主与薛绍的新婚夜：她以为自己嫁给了爱情，他知道自己
娶的是一道旨意。全片没有动作，只有两句台词之间的逼近与退让 —— 所以镜头
**只拍脸**：特写、近景、过肩、双人中景。没有全身镜头，没有走位，
没有环境交代；空间靠烛火在纱幔上的晃动和两个人之间那一段沉默交代。

**为什么 8 镜都独立挂定妆照、不走末帧接力**
----------------------------------------
接力适合「同一个人在同一空间里连续运动」的戏（龙门客栈那条线）。
正反打恰恰相反：镜 1 是薛绍、镜 2 是太平，若让镜 2 接着镜 1 的末帧长，
模型会试图把薛绍的脸改成太平 —— 性别和骨相都会崩。

所以这里走**覆盖拍摄（coverage）**：每一镜都以角色定妆照为锚点独立生成，
正反打的轴线靠提示词里的「朝画面左 / 朝画面右」锁死（薛绍在画面右、
太平在画面左，180° 轴线不越）。景别全在胸口以上，背景是虚的，
所以每镜各roll一次房间也看不出来。

**声音**
--------
台词写在 ``sound`` 里（只进视频提示词的 ``overall_soundscape``，不进首帧图），
让 H3 的原生音频去念；念不出来再走 ADR（TTS 配音 + 混录）。
配乐走 ``non_diegetic_music``：中式弦乐，对白时压低。

**时长**
--------
逐镜生成 73 帧（3.04s）留足台词气口，成片按 ``CUT_SECONDS`` 逐镜裁到
15.000s —— 生成端不可能正好落在 17k+5 网格上凑出 15 秒，
裁切是唯一能保证「总长 15.000s + 24fps」的做法。
"""

from h3.assets import Asset
from h3.project import Character, Project, ProjectShot

#: 首帧图与视频都用 16:9 的 1024×576（= 0.59MP，和模型原生 1216×512 同一量级，
#: 8GB 卡上这是唯一能稳定跑完 8 镜的档位）。交付时 2.5× 上采样到 2560×1440。
FRAME_RES = (1024, 576)

#: 角色圣经：逐字注入每一镜，避免「同一个女人」这种相对描述被模型自由发挥。
TAIPING_LOOK = (
    "Taiping, a 17-year-old Tang dynasty princess with a soft oval face, wide "
    "clear almond eyes with long dark lashes, delicate straight eyebrows, a small "
    "straight nose, pale translucent skin, black hair parted in the middle and "
    "gathered into a high double-loop knot with two small pearl pins and a soft "
    "fringe at the temples, wearing a pale celadon-green silk ruqun with a low "
    "crossed collar, a narrow ivory silk sash and a translucent white gauze shawl"
)
XUE_SHAO_LOOK = (
    "Xue Shao, a 24-year-old Tang nobleman with a long narrow face, deep-set dark "
    "eyes, strong straight brows, a straight nose, thin pale lips, black hair in a "
    "neat high topknot under a plain black gauze futou cap, wearing an undyed ivory "
    "round-collar robe of fine plain silk with a narrow dark grey belt and a small "
    "jade pendant"
)

CHARACTERS = (
    Character(id="taiping", look=TAIPING_LOOK, anchor="T1"),
    Character(id="xue-shao", look=XUE_SHAO_LOOK, anchor="T2"),
)

#: 同一间厢房，逐镜复用同一段描述 —— 景别全在胸口以上，背景只需要「对得上」。
ROOM = (
    "a dark Tang dynasty bedchamber at night, dark lacquered wooden lattice "
    "windows screened by pale ivory gauze curtains, one bronze candle stand, "
    "thin haze in the air, deep blue-grey shadows"
)

ASSETS = (
    Asset(
        id="T1",
        title="太平 · 定妆（淡绿襦裙）",
        width=1024,
        height=1024,
        seed=7101,
        style="tang-palace",
        prompt=(
            "Bust portrait of Taiping, a 17-year-old Tang dynasty princess, framed "
            "from the chest up, three-quarter view turned slightly toward screen "
            "right, calm neutral expression with her eyes open and clear, black "
            "hair parted in the middle and gathered into a high double-loop knot "
            "with two small pearl pins and a soft fringe at the temples, pale "
            "celadon-green silk ruqun with a low crossed collar and a narrow ivory "
            "silk sash, a translucent white gauze shawl across her shoulders, "
            "standing in a dark Tang bedchamber at night, one bronze candle at "
            "frame left lighting her cheek in warm amber and leaving the far side "
            "of her face in soft blue-grey shadow, pale ivory gauze curtains and "
            "dark lacquered lattice blurred behind her, thin haze in the air, "
            "fine 35mm grain"
        ),
    ),
    Asset(
        id="T2",
        title="薛绍 · 定妆（素色圆领袍）",
        width=1024,
        height=1024,
        seed=7102,
        style="tang-palace",
        prompt=(
            "Bust portrait of Xue Shao, a 24-year-old Tang nobleman, framed from "
            "the chest up, three-quarter view turned slightly toward screen left, "
            "grave restrained expression, long narrow face, deep-set dark eyes, "
            "strong straight brows, straight nose, thin pale lips, black hair in a "
            "neat high topknot under a plain black gauze futou cap, an undyed "
            "ivory round-collar robe of fine plain silk with a narrow dark grey "
            "belt and a small jade pendant, standing in the same dark Tang "
            "bedchamber at night, one bronze candle at frame right lighting his "
            "cheekbone in warm amber and leaving the far side of his face in deep "
            "blue-grey shadow, ivory gauze and dark lacquered lattice blurred "
            "behind him, thin haze in the air, fine 35mm grain"
        ),
    ),
)

SHOTS = (
    ProjectShot(
        id="S01",
        title="烛火扫过侧脸 · 薛绍",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("T2",),
        characters=("xue-shao",),
        core=(
            "Tight close-up on Xue Shao's face and shoulders filling the frame, "
            "the same nobleman from {P1}, his face turned slightly toward screen "
            "left, standing in "
            + ROOM +
            ", a single bronze candle at frame right throwing warm amber light "
            "across his cheekbone and jaw while the far side of his face sinks "
            "into blue-grey shadow, pale ivory gauze and dark lacquered lattice "
            "blurred behind him, his jaw tight, his eyes lowered and heavy"
        ),
        motion=(
            "the candle flame flickers and sweeps a warm edge across his cheek as "
            "he slowly lifts his eyes toward the woman off screen left, his jaw "
            "tight, his breath shallow"
        ),
        sound=(
            "a candle wick crackling softly, the dry hush of a large old wooden "
            'chamber, and a low restrained male voice speaking quietly in Chinese: '
            '"你知道什么是爱情吗？"'
        ),
        music="a single low sustained erhu note, barely audible, no rhythm",
        note="开场即特写：不给环境，先把「这个问题问不出口」压在脸上。",
    ),
    ProjectShot(
        id="S02",
        title="慌乱 · 太平",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("T1",),
        characters=("taiping",),
        core=(
            "Tight close-up on the princess's face and shoulders, the same "
            "princess from {P1}, 17 years old, her face turned slightly toward "
            "screen right, in "
            + ROOM +
            ", a bronze candle at frame left, warm light on her cheek and the "
            "shadow of her lashes on the far cheek, gauze hanging behind her, her "
            "eyes darting, her brows drawn together, her lips parted"
        ),
        motion=(
            "her eyes flick away and back, her brows knit, she swallows, the gauze "
            "shawl stirs with her breath"
        ),
        sound=(
            "a still room, a faint silk rustle, and a clear soft young female "
            'voice speaking Chinese with a tremor: "我……我不知道。"'
        ),
        music="the erhu note holds, a faint plucked-string harmonic underneath",
        note="正反打第一刀。她不敢看他，眼神先躲再回来。",
    ),
    ProjectShot(
        id="S03",
        title="过肩 · 为何嫁我",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("T2",),
        characters=("xue-shao",),
        core=(
            "Over-the-shoulder close shot from behind the princess: the blurred "
            "edge of her pale green silk shoulder and the back of her black hair "
            "fill the left foreground, while Xue Shao's face at frame right is in "
            "sharp focus, the same nobleman from {P1}, leaning slightly forward "
            "toward her, candlelight from frame left carving his cheekbone, the "
            "dark lattice screen and gauze behind him"
        ),
        motion=(
            "he leans a few centimetres closer, his eyes fixed on her, the candle "
            "flame guttering between them"
        ),
        sound=(
            "silk sleeves shifting, and a low male voice, cold and grieved, close "
            'to the ear: "那你为何要嫁我？"'
        ),
        music="the erhu drops a semitone, a low drum heartbeat once",
        note="越肩把「压迫」拍出来：她的肩在前景虚掉，他的脸逼过来。",
    ),
    ProjectShot(
        id="S04",
        title="攥紧袖口 · 太平",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("T1",),
        characters=("taiping",),
        core=(
            "Medium close shot of the princess from the chest up, the same "
            "princess from {P1}, her hands gripping the cuff of her pale green "
            "sleeve, knuckles pale, her face turned up toward screen right, eyes "
            "bright and wet at the corners, in "
            + ROOM +
            ", gauze and lacquered wood blurred behind her"
        ),
        motion=(
            "her fingers tighten on the silk cuff, her chin trembles once, a "
            "breath catches in her throat"
        ),
        sound=(
            "a soft breath drawn in, silk twisting under her fingers, and a clear "
            'young female voice, quiet and determined: "因为我喜欢你。"'
        ),
        music="a single guzheng note, warm, allowed to ring",
        note="全片唯一一句「直球」。手比脸先说话：袖口被攥出褶。",
    ),
    ProjectShot(
        id="S05",
        title="悲怆 · 薛绍",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("T2",),
        characters=("xue-shao",),
        core=(
            "Tight close-up on Xue Shao's face from the collarbone up, the same "
            "nobleman from {P1}, the candle flame reflected as two small points in "
            "his dark eyes, the far side of his face sunk in deep blue-grey "
            "shadow, a faint sheen at his lower lid, his lips pressed thin, the "
            "ivory collar of his round-collar robe at the frame edge"
        ),
        motion=(
            "the camera holds steady in one continuous take, his eyes lower and "
            "then lift, his throat moves as he swallows, the flame reflection "
            "trembles in his eyes, his lips part to speak, his breath shallow"
        ),
        sound=(
            "a candle flame wavering, and a low male voice almost a whisper, weary "
            'and grieved: "爱情是长相守，生死纠缠。"'
        ),
        music="the erhu returns, a long descending phrase",
        note="他说的不是拒绝，是他自己信的东西。眼睛比嘴更早崩。",
    ),
    ProjectShot(
        id="S06",
        title="抬眼 · 太平",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("T1",),
        characters=("taiping",),
        core=(
            "Close-up on the princess's face, the same princess from {P1}, her "
            "chin lifted, her eyes raised toward screen right, the candle flame at "
            "frame left lighting the tears standing in her lower lashes, her jaw "
            "set, the pale green collar and gauze shawl soft at the frame edge"
        ),
        motion=(
            "she lifts her chin and holds his gaze, her eyes wide and open, a tear "
            "trembles on her lower lash and stays there"
        ),
        sound=(
            "a small wet catch in her breath, and a clear young female voice, "
            'quiet and stubborn: "那我，便要给你这份爱情。"'
        ),
        music="the erhu rises one octave, a single sustained note",
        note="反打的第二刀：她第一次正面接住他的目光。",
    ),
    ProjectShot(
        id="S07",
        title="双人中景 · 烛影之间",
        frames=73,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("T1", "T2"),
        characters=("taiping", "xue-shao"),
        core=(
            "Medium two-shot in profile, the same princess from {P1} on the left in "
            "pale celadon green facing right, and the same nobleman from {P2} on "
            "the right in undyed ivory facing left, a single candle flame burning "
            "between them in the foreground, their faces half lit and half in "
            "shadow, the pale gauze curtain behind them moving slightly, dark "
            "lacquered lattice at the frame edge, the space between them heavy "
            "with silence"
        ),
        motion=(
            "they hold each other's gaze, the candle flame wavers between them, "
            "their shadows slide across the gauze behind"
        ),
        sound=(
            "a candle flame fluttering, the gauze stirring, and a low male voice, "
            'quiet and broken: "公主，你不懂其中的苦。"'
        ),
        music="Chinese strings enter slowly, low and mournful, a slow rising line",
        note="双人中景交代「距离」：一根烛火刚好卡在两张脸中间。",
    ),
    ProjectShot(
        id="S08",
        title="收束 · 含泪的眼",
        frames=39,
        width=FRAME_RES[0],
        height=FRAME_RES[1],
        video_res=FRAME_RES,
        refs=("T1",),
        characters=("taiping",),
        core=(
            "Tight close-up on the princess's face filling the frame, the same "
            "princess from {P1}, tears standing in her eyes and one wet track on "
            "her cheek, her gaze steady toward screen right, candlelight soft on "
            "her wet lashes, the background dissolved into dark gauze and shadow"
        ),
        motion=(
            "she holds perfectly still, only her eyes shining, a single tear slips "
            "down her cheek as the candle flame flickers once"
        ),
        sound=(
            "a single soft breath, a candle flame guttering, then a clear young "
            'female voice speaking one short line alone in the silence, quiet and '
            'certain: "我懂。"'
        ),
        music="the strings resolve into one long low note and fade",
        note="定格收在眼睛上。台词两个字，气口比字更重要。",
    ),
)

#: 成片剪辑点（秒）。逐镜视频生成 3.04s，这里裁到剧本的节奏，
#: 合计 15.000s —— 生成端凑不出这个总长，只能靠裁。
CUT_SECONDS = {
    "S01": 2.0,
    "S02": 1.7,
    "S03": 1.9,
    "S04": 1.7,
    "S05": 2.3,
    "S06": 2.3,
    "S07": 2.1,
    "S08": 1.0,
}

PROJECT = Project(
    name="tang-palace",
    title="大明宫词 · 新婚夜",
    style="tang-palace",
    asset_refs=("T1", "T2"),
    assets=ASSETS,
    characters=CHARACTERS,
    shots=SHOTS,
    target_lufs=-20.0,
    note=(
        "8 镜 / 16:9 / 24fps。只拍特写、近景、过肩、双人中景，没有全身镜头。"
        "正反打轴线：薛绍在画面右、太平在画面左。"
    ),
)
