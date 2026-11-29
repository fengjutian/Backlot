"""自拍 vlog · 小兔子灯（8.000 秒 / 9:16 竖屏 / 24fps / 单条手持长镜头 / 原生中文对白）

**这一段要拍什么**
----------------
一张参考图（`<Picture 1>`）→ 一段八秒的自拍 vlog。女孩坐在床上，右手把手机
举到臂长、略高于眼睛的位置，先冲镜头笑、左手张开挥两下，说到「小兔子灯」时
扭头看左后方的灯并指过去，再转回来挑眉坏笑，最后歪头收成一个抿嘴的笑和
一个小点头。全程一条镜头，没有剪辑点。

**为什么用 `h3 clip` 这条路，而不是 `h3 project`**
----------------------------------------------
项目模式会先出「定妆照资产」，再由 `core` **重新画一遍**首帧图——对多镜短片
这是人物一致性的来源，但对**一条独镜**是纯粹的二度生成：脸会被重画一遍，
痣、小蝴蝶结、项链吊坠这些细节每重画一次就掉一档。这里要的是
「这张图就是 `<Picture 1>`，视频只从它出发」，所以走 `run_clip`：

    阶段一 `--phase image`：出一张 576×1024 的首帧图 → `work/clip/<name>.png`
    阶段二 `--phase video`：`skip_image=True` 直接拿这张图当 first_frame 出视频

**为什么纵向 9:16**
------------------
手机前置、自拍 vlog、抖音/小红书语汇，竖屏才是这个题材的原生画幅。576×1024
是精确 9:16 且宽高都是 32 的倍数（VAE/patchify 的硬要求），交付端 1.875×
lanczos 到 1080×1920。

**为什么正好 192 帧**
--------------------
H3 Video 的 `length` 只能落在 `17k+5` 网格上：192 = 17×11+5，192/24 = 8.000 秒，
一个像素都不用裁。这一点比「大概八秒」重要——时轴写死之后，任何 `--allow-shorter`
的自动降级都会把成片变成 7.3 秒，所以第二阶段**不开** allow_shorter：
显存不够就报错，由人决定是降分辨率还是缩时长。

**声音**
--------
台词只写在 `overall_soundscape` 里（不进首帧图），H3 的音视频联合生成直接出声，
口型天生同步——这是本仓库实测唯一稳定的原生中文对白写法（《大明宫词》八镜八句、
《色戒》七段七句）。整条没有配乐。H3 原生电平偏低，交付前统一抬到 -18 LUFS。

用法::

    python scripts/shoot_selfie_vlog.py --phase image            # 先出 <Picture 1>
    # 看一眼 work/clip/selfie-vlog-bunny-lamp.png，不满意就改提示词/换 seed
    python scripts/shoot_selfie_vlog.py --phase video            # 再出 8 秒视频
    python scripts/shoot_selfie_vlog.py --phase deliver          # 上采样到 1080×1920
    python scripts/shoot_selfie_vlog.py --phase all              # 一条龙

    # A/B 两版口播（共用一个首帧，只换视频提示词）
    python scripts/shoot_selfie_vlog.py --phase video --prompt v2 \
        --name selfie-vlog-bunny-lamp-v2 --video-seed 7711
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from h3 import clip as clip_mod  # noqa: E402
from h3.client import ComfyClient  # noqa: E402
from h3.config import Settings  # noqa: E402
from h3.styles import StylePack  # noqa: E402

# --------------------------------------------------------------------------
# 规格
# --------------------------------------------------------------------------

NAME = "selfie-vlog-bunny-lamp"

#: 首帧图与视频共用同一个画幅：576×1024 = 精确 9:16，宽高都是 32 的倍数。
#:
#: 首帧图和视频**必须同画幅**——i2v 会把不一致的构图直接拉变形
#: （docs/04 §5.4、docs/07 §6.3）。这里两者逐像素相同，连缩放都不发生。
RES = (576, 1024)

#: 192 帧 = 17×11+5 = 8.000 秒 @24fps。
FRAMES = 192

#: 两个阶段各自一个 seed：图定构图，视频定动作。视频噪声实际用 seed+1000。
IMAGE_SEED = 7701
VIDEO_SEED = 7711

#: 换装重绘（`--phase refine`）的 seed：换一版衣服就换一个数，产物不会互相覆盖。
REFINE_SEED = 7805

#: 交付响度。H3 原生音效/人声电平偏低（实测 -42 LUFS 量级），不抬基本听不见。
TARGET_LUFS = -18.0

# --------------------------------------------------------------------------
# 风格底座
# --------------------------------------------------------------------------
#
# 不用内置武侠底座（@default），也不用 @none——`coerce_style(None)` 之后
# `compose_clip_prompts` 会把 anamorphic 当 True，往提示词里塞
# 「Anamorphic 2.35:1 widescreen cinema framing.」，竖屏自拍会被这句带跑。
# 所以给一个**空的、非宽银幕**风格包：底座正文留空，只提供视频头。

STYLE = StylePack(
    id="selfie-vlog",
    title="手机前置自拍 vlog / 暖光室内夜",
    prompt="",
    description="真实手机前置竖屏自拍，暖色室内夜灯，自然皮肤质感，轻微手持抖动",
    anamorphic=False,
    aspect=9 / 16,
    target_lufs=TARGET_LUFS,
    video_header=(
        "Live-action handheld smartphone selfie vlog shot on a phone front camera, "
        "vertical framing, warm soft indoor evening light, natural skin texture, "
        "slight handheld sway, candid and unpolished."
    ),
    version="1",
)

# --------------------------------------------------------------------------
# 人物与场景（逐字复用）
# --------------------------------------------------------------------------
#
# 这两段是「角色圣经」：首帧图、视频描述都逐字用同一份，避免「同一个女孩」
# 这种相对描述被模型自由发挥。写的是**具体的 token**，不是形容词。

LOOK = (
    "a young East Asian woman in her early twenties, a soft youthful face with full "
    "cheeks, large dark-brown eyes with clear catchlights, a small dark beauty mole on "
    "the skin of her right cheek just below the outer corner of her right eye, fair "
    "skin with a natural pink blush high on the cheekbones and visible fine skin "
    "texture, black hair pulled up into a loose high bun, a thin curtain of wispy "
    "see-through bangs falling across her forehead so the skin of her forehead shows "
    "between the strands, a few soft loose strands framing both sides of her face, a "
    "cream floral camisole with thin shoulder straps, delicate lace trim along the "
    "neckline and a small white bow at the centre of the chest, a thin silver necklace "
    "with a tiny flower pendant sitting at her collarbone, a white scrunchie pushed up "
    "on her left wrist"
)

ROOM = (
    "a small cozy bedroom late in the evening: behind her on the left a white shelf "
    "holding stacked books, a glowing white bunny-shaped night lamp standing at the "
    "front edge of the shelf in full view and a cream plush bunny with a pink bow "
    "beside a trailing green pothos plant that spills off the shelf edge, small "
    "polaroid photos taped to the pale wall above the bed, a light-grey curtain along "
    "the right side of the frame, and the bed itself with blue-and-white gingham "
    "bedding and a beige plush pillow with two dot eyes"
)

LIGHT = (
    "the warm glow of the bunny lamp and a soft ceiling light falling evenly on her "
    "face, a gentle shadow under her chin, the background slightly soft"
)

#: 首帧图提示词（只写静帧，运动留给视频段——写了运动反而会把图画出动态模糊）。
#:
#: 按本仓库铁律：**场景描述里不写 no XXX**，H3-Image 无负向提示词路径，
#: 否定词会把对应概念正向激活（docs/04 §2）。所以这里不写「不要字幕/水印」，
#: 改用正面约束「画面里唯一的印刷物是墙上的宝丽来」。
IMAGE_CORE = (    "Amateur selfie photograph taken with a phone front camera, held at arm's length: "
    + LOOK
    + ", sitting cross-legged on the bed, her right arm stretched toward the lens and "
    "entering the frame from the lower-left corner, her right hand just out of frame "
    "holding the phone slightly above eye level, framing her from the chest up in a "
    "medium close-up with a slightly wide front-camera lens and its soft natural "
    "perspective, the top of her bun and a strip of the pale wall above her head inside "
    "the frame, the bedroom clearly spread out behind her at arm's length, her left "
    "hand raised loosely beside her chest with the fingers open and the whole of her "
    "left hand inside the frame, her head tipped a "
    "little toward the camera and a bright easy smile on her face, looking straight "
    "into the lens. The setting is "
    + ROOM
    + ". "
    + LIGHT
    + ", 35mm-equivalent front-camera look, faint smartphone grain, the polaroid photos "
    "on the wall being the only printed material in the frame, candid vlog snapshot, "
    "one continuous vertical frame"
)

#: 内搭那一句的原文——`LOOK` / `IMAGE_CORE` 里逐字出现，改版时按这句做替换。
CAMISOLE_FULL = (
    "a cream floral camisole with thin shoulder straps, delicate lace trim along the "
    "neckline and a small white bow at the centre of the chest"
)

#: 改版：吊带直接贴身穿，肩上只有它自己的细缎带肩带，布料平滑不透。
#:
#: 只换这一句、别的一个字不动，是因为 `REFINE_CORE` 会拿**现有首帧**当
#: `<Picture 1>` 参考图重绘：脸、痣、丸子头、姿势、机位、光线都沿用，
#: 换的只有衣服——否则等于重新抽一张脸，前面几条片子就白拍了。
CAMISOLE_BARE = (
    "a cream floral camisole worn on bare skin with its thin ribbon straps resting "
    "directly on her shoulders, the fabric smooth and softly draped, delicate lace trim "
    "along the neckline and a small white bow at the centre of the chest"
)

#: 换装重绘用的场景描述（配 ``--phase refine``）。
REFINE_CORE = (
    "The same young woman as {P1} — the same face, the same small mole on her right "
    "cheek, the same loose high bun with wispy see-through bangs, the same pose, the "
    "same bedroom and the same warm lamp light — "
    + IMAGE_CORE.replace(CAMISOLE_FULL, CAMISOLE_BARE)
)

#: 第二档改版：领口那件不动，只把**上半身的剪裁**改丰满一点。
#:
#: 措辞刻意走「版型」而不是「器官」：`the bodice softly gathered over a fuller bust`
#: 是服装剪裁的语言，模型会去调胸线、肩带长度和衣料堆叠；写成身体部位反而
#: 容易把肩膀、锁骨一起画肿，脸也会跟着变。
#:
#: `lined and opaque` 是硬约束——布料一旦被画透，整条片子的调性就变了，
#: 这不是这次要的效果。
CAMISOLE_BARE_FULL = (
    "a cream floral camisole worn on bare skin with its thin ribbon straps resting "
    "directly on her shoulders, the bodice softly gathered over a fuller bust, the "
    "fabric smooth, lined and opaque, delicate lace trim along the neckline and a small "
    "white bow at the centre of the chest"
)

REFINE_CORE_FULL = (
    "The same young woman as {P1} — the same face, the same small mole on her right "
    "cheek, the same loose high bun with wispy see-through bangs, the same pose, the "
    "same bedroom and the same warm lamp light — "
    + IMAGE_CORE.replace(CAMISOLE_FULL, CAMISOLE_BARE_FULL)
)

#: `--refine` 的三档：`bare` = 原来的贴身版；`full` = 版型略丰满；`fuller` = 再明显一档。
REFINE_CORES = {"bare": REFINE_CORE, "full": REFINE_CORE_FULL}

#: 第三档：`full` 在画面上只多了一点点（领口填起来、胸线略低），要再明显一档
#: 就得把「版型」写实：`noticeably fuller` + `softly rounded` + `the neckline filled
#: out`。仍然只动剪裁，不动构图和布料透明度。
CAMISOLE_BARE_FULLER = (
    "a cream floral camisole worn on bare skin with its thin ribbon straps resting "
    "directly on her shoulders, the bodice filled out over a noticeably fuller, softly "
    "rounded bust, the fabric smooth, lined and opaque, delicate lace trim along the "
    "neckline and a small white bow at the centre of the chest"
)

REFINE_CORE_FULLER = (
    "The same young woman as {P1} — the same face, the same small mole on her right "
    "cheek, the same loose high bun with wispy see-through bangs, the same pose, the "
    "same bedroom and the same warm lamp light — "
    + IMAGE_CORE.replace(CAMISOLE_FULL, CAMISOLE_BARE_FULLER)
)

REFINE_CORES["fuller"] = REFINE_CORE_FULLER

#: 第四档：再满一档，并把面料换成**薄的浅色棉**——想要「轻」的观感，
#: 但 `fully opaque, lined` 是写死的：薄不等于透。
#:
#: 这是这条片子上限。再往上就是裸露，不是版型问题了。
CAMISOLE_BARE_MAX = (
    "a cream floral camisole cut close to the body and filled out over a very full, "
    "softly rounded bust, in a thin light cotton with a fine visible weave, the fabric "
    "smooth, lined and fully opaque, delicate lace trim along the neckline and a small "
    "white bow at the centre of the chest"
)

REFINE_CORE_MAX = (
    "The same young woman as {P1} — the same face, the same small mole on her right "
    "cheek, the same loose high bun with wispy see-through bangs, the same pose, the "
    "same bedroom and the same warm lamp light — "
    + IMAGE_CORE.replace(CAMISOLE_FULL, CAMISOLE_BARE_MAX)
)

REFINE_CORES["max"] = REFINE_CORE_MAX

#: `max` 把碎花弄丢了（面料变成素色罗纹）——人物设定里是 **cream floral camisole**，
#: 所以再来一档：版型保持 `max` 的满，但把「碎花印满整块布」写死两遍。
CAMISOLE_BARE_MAX_FLORAL = (
    "a cream camisole with a small delicate floral print covering the whole fabric, cut "
    "close to the body and filled out over a very full, softly rounded bust, in a thin "
    "light cotton with a fine visible weave, the fabric smooth, lined and fully opaque, "
    "delicate lace trim along the neckline and a small white bow at the centre of the "
    "chest"
)

REFINE_CORE_MAX_FLORAL = (
    "The same young woman as {P1} — the same face, the same small mole on her right "
    "cheek, the same loose high bun with wispy see-through bangs, the same pose, the "
    "same bedroom and the same warm lamp light — "
    + IMAGE_CORE.replace(CAMISOLE_FULL, CAMISOLE_BARE_MAX_FLORAL)
)

REFINE_CORES["max-floral"] = REFINE_CORE_MAX_FLORAL

#: 第五档：不再加码版型，改**面料与光**。
#:
#: 要的是「薄、贴、带织纹、边缘透光、主体不露」——三件事各有一句：
#:
#: * `very fine thin modal jersey with a visible knit texture`：薄和织纹；
#: * `cut close and softly clinging`：贴身；
#: * `lined and fully opaque` + `the front of the bodice stays solid`：主体不露；
#: * 光交给**轮廓光**：把兔灯放在她左肩后当 rim light，薄布的边才会亮起来——
#:   这是照明问题，不是布料透明度问题，所以不越线。
CAMISOLE_MODAL = (
    "a cream floral camisole in a very fine thin modal jersey with a visible knit "
    "texture, cut close and softly clinging, the fabric smooth, lined and fully opaque, "
    "delicate lace trim along the neckline and a small white bow at the centre of the "
    "chest"
)

#: 轮廓光的句子，图与视频共用同一份说法。
RIM_LIGHT = (
    "the warm bunny lamp behind her left shoulder rim-lighting the edge of the thin "
    "fabric so the knit glows faintly along her shoulder and the outside of her arm, "
    "while the front of the bodice stays solid and fully covered"
)

REFINE_CORE_MODAL = (
    "The same young woman as {P1} — the same face, the same small mole on her right "
    "cheek, the same loose high bun with wispy see-through bangs, the same pose, the "
    "same bedroom and the same warm lamp light — "
    + IMAGE_CORE.replace(CAMISOLE_FULL, CAMISOLE_MODAL).replace(
        LIGHT, LIGHT + ", " + RIM_LIGHT,
    )
)

REFINE_CORES["modal"] = REFINE_CORE_MODAL

#: `modal` 那一版把吊带画成了**短袖紧身 T**（"cut close and softly clinging" 被理解成
#: 一件合身针织衫，肩带没了）——人物设定是细吊带，所以这一档把「细肩带 + 裸肩 +
#: 无袖」写死，再叠薄面料与轮廓光。
CAMISOLE_MODAL2 = (
    "a cream floral camisole with two thin ribbon straps and bare shoulders, in a very "
    "fine thin modal jersey with a visible knit texture, cut close and softly clinging, "
    "sleeveless with all of her arms and shoulders bare, the fabric smooth, lined and "
    "fully opaque, delicate lace trim along the neckline and a small white bow at the "
    "centre of the chest"
)

REFINE_CORE_MODAL2 = (
    "The same young woman as {P1} — the same face, the same small mole on her right "
    "cheek, the same loose high bun with wispy see-through bangs, the same pose, the "
    "same bedroom and the same warm lamp light — "
    + IMAGE_CORE.replace(CAMISOLE_FULL, CAMISOLE_MODAL2).replace(
        LIGHT, LIGHT + ", " + RIM_LIGHT,
    )
)

REFINE_CORES["modal2"] = REFINE_CORE_MODAL2
#: `modal2` 面料对了，但碎花又没了。这一档把碎花写两遍、位置也交代清楚，
#: 其余（薄莫代尔、贴身、无袖、轮廓光）逐字不动。
CAMISOLE_MODAL3 = (
    "a cream camisole printed all over with a small dense floral pattern, the print "
    "covering the whole fabric including the bodice, with two thin ribbon straps and "
    "bare shoulders, in a very fine thin modal jersey with a visible knit texture, cut "
    "close and softly clinging, sleeveless with all of her arms and shoulders bare, the "
    "fabric smooth, lined and fully opaque, delicate lace trim along the neckline and a "
    "small white bow at the centre of the chest"
)

REFINE_CORE_MODAL3 = (
    "The same young woman as {P1} — the same face, the same small mole on her right "
    "cheek, the same loose high bun with wispy see-through bangs, the same pose, the "
    "same bedroom and the same warm lamp light — "
    + IMAGE_CORE.replace(CAMISOLE_FULL, CAMISOLE_MODAL3).replace(
        LIGHT, LIGHT + ", " + RIM_LIGHT,
    )
)

REFINE_CORES["modal3"] = REFINE_CORE_MODAL3
#: `modal3` 的皮肤上全是黑点——碎花的小黑点「漏」到脖子、锁骨、肩膀上了。
#:
#: 两个原因叠加：① 碎花就是密集小黑点，模型把图案纹理铺到了皮肤上；
#: ② 这一版是 c1→c2→m→m2→m3 一路 refine 过来的，每过一遍都会攒一点噪点。
#:
#: 所以这一档**回到最初那张干净首帧**重新开一条链（不是从 m3 再 refine），
#: 并显式写死「印花只在布上、皮肤干净均匀」。
CAMISOLE_MODAL_CLEAN = (
    "a cream camisole printed all over with a small soft floral pattern, the print "
    "sitting on the fabric only, with two thin ribbon straps and bare shoulders, in a "
    "very fine thin modal jersey with a visible knit texture, cut close and softly "
    "clinging, sleeveless with all of her arms and shoulders bare, the fabric smooth, "
    "lined and fully opaque, worn directly on her skin, delicate lace trim along the "
    "neckline and a small white bow at the centre of the chest"
)

#: 皮肤这几句是这次的重点：**干净、均匀、有光**，只留右脸颊那颗痣。
CLEAN_SKIN = (
    "her skin is clean, even and smooth on her face, neck, chest and shoulders, with a "
    "soft natural glow and only the one small mole on her right cheek"
)

REFINE_CORE_MODAL_CLEAN = (
    "The same young woman as {P1} — the same face, the same small mole on her right "
    "cheek, the same loose high bun with wispy see-through bangs, the same pose, the "
    "same bedroom and the same warm lamp light — "
    + IMAGE_CORE.replace(CAMISOLE_FULL, CAMISOLE_MODAL_CLEAN).replace(
        "fair skin with a natural pink blush high on the cheekbones and visible fine "
        "skin texture",
        "fair skin with a natural pink blush high on the cheekbones, " + CLEAN_SKIN,
    ).replace(
        LIGHT, LIGHT + ", " + RIM_LIGHT,
    )
)

REFINE_CORES["modal-clean"] = REFINE_CORE_MODAL_CLEAN
#: `modal-clean` 皮肤干净了，但两条新毛病：右臂上被画出一只**薄纱袖**（「fine
#: modal」把袖子画透了），版型也退回平胸。这一档针对性收紧：
#:
#: * 袖子：`sleeveless ... both arms completely bare, no sleeves of any kind`
#:   （「薄纱」靠 `matte, solid, full coverage` 压）；
#: * 版型：把`filled out over a fuller bust` 写回来；
#: * 皮肤与碎花沿用上一档的干净写法。
CAMISOLE_MODAL_CLEAN2 = (
    "a cream camisole printed all over with a small soft floral pattern, the print "
    "sitting on the fabric only, with two thin ribbon straps, sleeveless, both shoulders "
    "and both arms completely bare with no sleeves of any kind, the bodice filled out "
    "over a fuller bust, in a fine thin ribbed modal knit with a visible knit texture, "
    "cut close and softly clinging, the fabric matte, solid, lined and fully opaque, "
    "delicate lace trim along the neckline and a small white bow at the centre of the "
    "chest"
)

REFINE_CORE_MODAL_CLEAN2 = (
    "The same young woman as {P1} — the same face, the same small mole on her right "
    "cheek, the same loose high bun with wispy see-through bangs, the same pose, the "
    "same framing, the same bedroom and the same warm lamp light — "
    + IMAGE_CORE.replace(CAMISOLE_FULL, CAMISOLE_MODAL_CLEAN2).replace(
        "fair skin with a natural pink blush high on the cheekbones and visible fine "
        "skin texture",
        "fair skin with a natural pink blush high on the cheekbones, " + CLEAN_SKIN,
    ).replace(
        LIGHT, LIGHT + ", " + RIM_LIGHT,
    )
)

REFINE_CORES["modal-clean2"] = REFINE_CORE_MODAL_CLEAN2

#: 视频提示词：三段式结构化字段（H3 Video 会把后两段当字段解析，原生音效即来自此）。
#:
#: * `integrated_multimodal_description` 写画面与调度，一个镜头一个机位；
#: * `overall_soundscape` 写环境声 + **台词原文**（口型同步的唯一来源）；
#: * `non_diegetic_music` 写 N/A（这条片子不要配乐）。
VIDEO_PROMPT = (
    "integrated_multimodal_description: [Shot 1] "
    + STYLE.video_header
    + " The young woman from <Picture 1>, in the same cream floral camisole in the same "
    "cozy bedroom, sits on the bed and films herself at arm's length: a medium "
    "close-up from the chest up, her extended right arm entering from the lower-left "
    "corner, the glowing bunny lamp, the white shelf with books, the cream plush bunny "
    "with its pink bow and the trailing pothos behind her on the left, the polaroid "
    "photos on the pale wall above, the light-grey curtain and the blue-and-white "
    "gingham bedding filling the right side, the warm lamp glow and a soft ceiling "
    "light even on her face with a gentle shadow under her chin and the background "
    "staying slightly soft. The frame sways gently with her breathing and shakes with "
    "a small handheld amplitude, one continuous take, one camera position, no cuts. "
    "She smiles brightly at the lens, then opens her left palm toward the camera and "
    "waves twice, the white scrunchie sliding on her wrist, her lips moving as she "
    "chats cheerfully and quickly. On the words about the lamp she turns her head to "
    "glance over her left shoulder toward the glowing bunny lamp on the shelf and "
    "points at it with her left hand, the loose strands of her hair moving, her silver "
    "flower pendant catching the warm light, then she turns back to the lens with "
    "raised eyebrows and a playful grin. At the end of the line she tilts her head, "
    "closes her lips into a smile and gives one small nod. The camera pushes in with "
    "a small amplitude at slow speed during the last second.\n\n"
    "overall_soundscape: A quiet bedroom with a faint room tone, the soft rustle of "
    "the duvet as she shifts her weight, the light brushing sound of her hair and the "
    "scrunchie when she turns her head, and a sweet bright slightly breathy young "
    "female voice speaking Chinese, lively and close to the microphone: "
    '"哈喽大家好！今天终于放假啦，带你们看看我新买的小兔子灯，是不是超级可爱？" '
    "No music, no score.\n\n"
    "non_diegetic_music: N/A"
)

#: 第二版口播：**放慢、加停顿、给呼吸**。
#:
#: 第一版（`VIDEO_PROMPT`）台词 0.63–7.56 s 念完，34 字 / 6.93 s ≈ 4.9 字/秒——
#: 数字上不算离谱，但听感是「一口气赶完」：没有停顿、没有换气、每个字都同样用力。
#: H3 的语速不是靠 `speed` 参数，而是靠**怎么描述这段表演**：
#:
#: * 在 `overall_soundscape` 里写 pace 与 breathing（relaxed / unhurried /
#:   little natural pauses / a breath before the last question / never rushed），
#: * 在画面段里把动作也放缓（a slow easy wave、chatting calmly、taking her time），
#:   动作一慢，模型自己会把嘴部节律也放慢——音频和画面是同一次联合生成。
#:
#: 同时收掉第一版的三处毛刺：回头从「整个转身」收成「头只转一点、脸还对着镜头」，
#: 大肠发圈写死 `thin`，末两秒的缓推写成 `very slightly`（第一版看不见）。
VIDEO_PROMPT_NATURAL = (
    "integrated_multimodal_description: [Shot 1] "
    + STYLE.video_header
    + " The young woman from <Picture 1>, in the same cream floral camisole in the same "
    "cozy bedroom, sits on the bed and films herself at arm's length: a medium "
    "close-up from the chest up, her extended right arm entering from the lower-left "
    "corner, the glowing bunny lamp, the white shelf with books, the cream plush bunny "
    "with its pink bow and the trailing pothos behind her on the left, the polaroid "
    "photos on the pale wall above, the light-grey curtain and the blue-and-white "
    "gingham bedding filling the right side, the warm lamp glow and a soft ceiling "
    "light even on her face with a gentle shadow under her chin and the background "
    "staying slightly soft. The frame sways gently with her breathing and shakes with "
    "a small handheld amplitude, one continuous take, one camera position, no cuts. "
    "She is relaxed and unhurried: she smiles warmly at the lens, lifts her open left "
    "hand and gives one slow easy wave, the thin white scrunchie on her wrist barely "
    "moving, and her lips move as she chats calmly, taking her time. Partway through "
    "she turns her head only a little toward her left shoulder, her face staying mostly "
    "toward the camera, glances at the glowing bunny lamp on the shelf, and points at "
    "it with her left hand, the loose strands of her hair drifting, her silver flower "
    "pendant catching the warm light, then she brings her eyes back to the lens with a "
    "soft playful grin. She finishes by tilting her head, letting her lips close into a "
    "warm smile, and giving one small slow nod. The camera pushes in very slightly "
    "during the last two seconds.\n\n"
    "overall_soundscape: A quiet bedroom with a faint room tone, the soft rustle of "
    "the duvet as she shifts her weight, a light brushing sound of her hair when she "
    "turns her head, and a sweet warm young female voice speaking Chinese at a "
    "relaxed, unhurried, conversational pace, taking her time with the words, with "
    "little natural pauses between the phrases, a soft breath before the last "
    "question, never rushed, close and intimate like a phone selfie video: "
    '"哈喽大家好！今天终于放假啦，带你们看看我新买的小兔子灯，是不是超级可爱？" '
    "No music, no score.\n\n"
    "non_diegetic_music: N/A"
)

#: 提示词版本表：`--prompt v2` 用放慢的那一版。
VIDEO_PROMPTS = {"v1": VIDEO_PROMPT, "v2": VIDEO_PROMPT_NATURAL}

#: 第三版：v2 的「放慢」在 192 帧上被证明没用——两版都是 4.62 字/秒。
#:
#: 原因不在形容词，在**秒数**：34 个汉字按自然口播 4.5–4.8 字/秒就是要 7 秒多，
#: 模型会把台词硬塞进 8 秒里，于是每个字都被压紧。所以 v3 做两件事：
#:
#: 1. **给更多秒**：配 `--frames 209`（= 8.708 s），台词有了伸展空间；
#: 2. **把台词铺满整条**：明确「第一个画面就开口、最后一个字落在片尾」，
#:    否则模型会花前半秒笑、后半秒收，白白浪费掉能用来放慢的时间。
VIDEO_PROMPT_SLOW = (
    VIDEO_PROMPT_NATURAL
    .replace(
        "She is relaxed and unhurried: she smiles warmly at the lens, lifts her open left "
        "hand and gives one slow easy wave, the thin white scrunchie on her wrist barely "
        "moving, and her lips move as she chats calmly, taking her time.",
        "She is relaxed and unhurried, and she starts talking the moment the clip begins: "
        "she smiles warmly at the lens, lifts her open left hand and gives one slow easy "
        "wave, the thin white scrunchie on her wrist barely moving, and her lips move as "
        "she chats calmly, taking her time, in short relaxed phrases with a clear beat "
        "between each one.",
    )
    .replace(
        "She finishes by tilting her head, letting her lips close into a warm smile, and "
        "giving one small slow nod.",
        "Her last words land at the very end of the clip, the final word drawn out warm "
        "and soft, and she tilts her head as her lips close into a smile.",
    )
    .replace(
        "a sweet warm young female voice speaking Chinese at a "
        "relaxed, unhurried, conversational pace, taking her time with the words, with "
        "little natural pauses between the phrases, a soft breath before the last "
        "question, never rushed, close and intimate like a phone selfie video: ",
        "a sweet warm young female voice speaking Chinese slowly and softly, "
        "in short relaxed phrases with a clear beat between each one, taking her time, "
        "the words gently drawn out, a soft breath before the last question, never "
        "rushed, close and intimate like a phone selfie video: ",
    )
)

VIDEO_PROMPTS["v3"] = VIDEO_PROMPT_SLOW

#: 第四版：v3 的语速对了（4.01 字/秒、3 处停顿），但机位漂——4–5 s 画面压下去、
#: 天花板吸顶灯入画，抽帧一看就是换了个构图。209 帧比 192 帧多 0.7 秒，漂移
#: 也就多攒了 0.7 秒。所以 v4 只改一件事：**把构图钉住**，别的逐字不动。
#:
#: 注意这不是把 handheld 关掉——`slight handheld sway` 留着，但明确写
#: 「主体始终在画面中央、画面不上下漂」，因为 8 GB 卡上一镜到底没有任何
#: 二次构图的余地，漂出去就回不来。
VIDEO_PROMPT_SLOW_STEADY = (
    VIDEO_PROMPT_SLOW
    .replace(
        "The frame sways gently with her breathing and shakes with "
        "a small handheld amplitude, one continuous take, one camera position, no cuts.",
        "The camera holds the same framing at arm's length for the whole shot, her face "
        "staying centred in the upper middle of the frame, the frame only swaying gently "
        "with her breathing at a small amplitude, no reframing and no tilt up or down, "
        "one continuous take, one camera position, no cuts.",
    )
    .replace(
        "The camera pushes in very slightly "
        "during the last two seconds.",
        "The framing stays exactly where it is "
        "until the last frame.",
    )
)

VIDEO_PROMPTS["v4"] = VIDEO_PROMPT_SLOW_STEADY

#: 第五版：v4 + **薄布轮廓光**。
#:
#: 画面段的照明句子是唯一的差别：把「evne on her face」那盏灯再加一个作用——
#: 从左肩后方给薄布勾一道边。只勾边、不勾正面，所以不会把衣服画透。
VIDEO_PROMPT_MODAL = VIDEO_PROMPT_SLOW_STEADY.replace(
    "the warm lamp glow and a soft ceiling "
    "light even on her face with a gentle shadow under her chin and the background "
    "staying slightly soft.",
    "the warm lamp glow and a soft ceiling light even on her face with a gentle shadow "
    "under her chin and the background staying slightly soft, the bunny lamp behind her "
    "left shoulder rim-lighting the edge of her thin modal camisole so the knit glows "
    "faintly along her shoulder while the front of the bodice stays solid.",
)

VIDEO_PROMPTS["v5"] = VIDEO_PROMPT_MODAL
#: 第六版：v5 + **皮肤干净 + 焦点锐**。
#:
#: 前几版画面里脖子、锁骨、肩膀上一片小黑点，那是碎花的小点在皮肤上「长」出来了，
#: 视频段又把它放大。两句对症的话：皮肤整条保持干净均匀、印花留在布上；
#: 再加一句 `crisp and sharp` 把软糊压一压。
VIDEO_PROMPT_CLEAN = VIDEO_PROMPT_MODAL.replace(
    "one continuous take, one camera position, no cuts.",
    "her skin stays clean and even across the whole shot, the floral print stays on the "
    "fabric, and the image stays crisp and sharp with her face in focus, one continuous "
    "take, one camera position, no cuts.",
)

VIDEO_PROMPTS["v6"] = VIDEO_PROMPT_CLEAN

# --------------------------------------------------------------------------
# 跑
# --------------------------------------------------------------------------


def _settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings


def _log(message: str) -> None:
    print(message, flush=True)


def run_phase(
    settings: Settings,
    phase: str,
    *,
    name: str = NAME,
    image_seed: int = IMAGE_SEED,
    video_seed: int = VIDEO_SEED,
    prompt_key: str = "v1",
    frames: int = FRAMES,
    refine_key: str = "bare",
    refine_seed: int = REFINE_SEED,
    ref_path: str | None = None,
    res: tuple[int, int] = RES,
) -> int:
    """跑一个阶段。返回进程退出码。"""
    client = ComfyClient(settings.server)
    common = dict(
        core=IMAGE_CORE,
        name=name,
        frames=frames,
        width=res[0],
        height=res[1],
        video_res=res,
        video_prompt=VIDEO_PROMPTS[prompt_key],
        style=STYLE,
        normalize_lufs=TARGET_LUFS,
        # 阶段内不重复卸模型：两个阶段本来就是两次调用，每次自己会等显存。
        guard=True,
        log=_log,
    )

    if phase == "image":
        _log(f"阶段一：首帧图 <Picture 1>  {res[0]}×{res[1]}  seed {image_seed}  name {name}")
        result = clip_mod.run_clip(
            client, settings, **common, seed=image_seed,
            image_only=True,
            # 时长在这里没有意义（首帧是静帧），但帧数仍要过网格校验。
            allow_shorter=False,
        )
        if not result.ok:
            _log(f"失败：{result.detail}")
            return 1
        _log(f"完成：{result.image}  ({result.seconds:.1f}s)")
        return 0

    if phase == "refine":
        # 换装重绘：拿一张现有首帧当 <Picture 1>，只改衣服那一句。
        ref = Path(ref_path) if ref_path else settings.clips_dir / f"{NAME}.png"
        if not ref.is_file():
            _log(f"找不到参考首帧：{ref}")
            return 1
        _log(
            f"换装重绘（{refine_key}）  {res[0]}×{res[1]}  seed {refine_seed}  "
            f"name {name}  ref {ref.name}"
        )
        result = clip_mod.run_clip(
            client, settings,
            core=REFINE_CORES[refine_key],
            name=name,
            refs=(ref,),
            frames=frames,
            width=res[0],
            height=res[1],
            video_res=res,
            style=STYLE,
            seed=refine_seed,
            image_only=True,
            guard=True,
            log=_log,
        )
        if not result.ok:
            _log(f"失败：{result.detail}")
            return 1
        _log(f"完成：{result.image}  ({result.seconds:.1f}s)")
        return 0

    if phase == "video":
        _log(f"阶段二：图生视频  {frames} 帧 = {frames / 24:.3f}s  seed {video_seed}  name {name}")
        result = clip_mod.run_clip(
            client, settings, **common, seed=video_seed,
            skip_image=True,
            # 8.000 秒是写死的：显存不够就失败，**不**允许悄悄减帧。
            allow_shorter=False,
        )
        if not result.ok:
            _log(f"失败：{result.detail}")
            return 1
        detail = f"，降级 {'/'.join(result.degraded)}" if result.degraded else ""
        _log(
            f"完成：{result.video}  实际 {result.frames} 帧 = "
            f"{result.duration:.3f}s  ({result.seconds:.1f}s{detail})"
        )
        return 0

    if phase == "deliver":
        return deliver(settings, name=name)

    _log(f"未知阶段：{phase}")
    return 2


def deliver(settings: Settings, *, name: str = NAME) -> int:
    """把 576×1024 的片段 1.875× 上采样到 1080×1920，落到 `work/film/`。

    ``name`` 不是默认名时，成片名后面补上那一截后缀（``...-v2`` → ``_v2``），
    这样 A/B 两版能并排比，不会互相覆盖。
    """
    from h3.assemble import find_ffmpeg, run

    src = settings.clips_dir / f"{name}.mp4"
    if not src.is_file():
        _log(f"找不到片段：{src}")
        return 1
    suffix = "" if name == NAME else "_" + name[len(NAME):].lstrip("-")
    dest = settings.film_dir / f"自拍vlog_小兔子灯_8s_1080x1920{suffix}.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    exe = find_ffmpeg(None)
    _log(f"上采样 {src.name} → {dest.name}")
    run([
        exe, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-vf", "scale=1080:1920:flags=lanczos,unsharp=5:5:0.5:5:5:0.0",
        "-c:v", "libx264", "-preset", "slow", "-crf", "18",
        "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(dest),
    ])
    size_mb = dest.stat().st_size / 1024 / 1024
    _log(f"完成：{dest}  ({size_mb:.1f} MB)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="自拍 vlog · 小兔子灯（8 秒 / 9:16）")
    parser.add_argument(
        "--phase",
        choices=("image", "refine", "video", "deliver", "all"),
        default="all",
        help="image=只出首帧图；refine=换装重绘首帧；video=只出视频；deliver=上采样；all=一条龙",
    )
    parser.add_argument("--name", default=NAME, help="片段名（试 seed 时用不同名字，别互相覆盖）")
    parser.add_argument("--image-seed", type=int, default=IMAGE_SEED, dest="image_seed",
                        help="首帧图 seed（换构图/换脸）")
    parser.add_argument("--video-seed", type=int, default=VIDEO_SEED, dest="video_seed",
                        help="视频 seed（视频噪声实际是 seed+1000）")
    parser.add_argument(
        "--prompt", choices=("v1", "v2", "v3", "v4", "v5", "v6"), default="v1", dest="prompt",
        help="视频提示词版本：v1=快；v2=放慢措辞；v3=v2+铺满整条；v4=v3+钉住构图",
    )
    parser.add_argument("--frames", type=int, default=FRAMES,
                        help=f"视频帧数，必须落在 17k+5 网格（默认 {FRAMES} = 8.000s）")
    parser.add_argument(
        "--refine", choices=("bare", "full", "fuller", "max", "max-floral", "modal", "modal2", "modal3", "modal-clean", "modal-clean2"), default="bare", dest="refine",
        help="refine 阶段用哪一档：bare=贴身版；full=版型更丰满",
    )
    parser.add_argument("--refine-seed", type=int, default=REFINE_SEED, dest="refine_seed",
                        help="换装重绘的 seed（每改一版换一个数，产物不互相覆盖）")
    parser.add_argument("--res", default=None,
                        help="首帧与视频分辨率 WxH（默认 576x1024；宽高都要是 32 的倍数）")
    parser.add_argument("--ref", default=None, dest="ref_path",
                        help="refine 阶段拿哪张图当 <Picture 1>（默认工作目录里的正式首帧）")
    args = parser.parse_args(argv)
    if args.res:
        w_str, _, h_str = args.res.lower().partition("x")
        res = (int(w_str), int(h_str))
        for _v in res:
            if _v % 32:
                parser.error(f"--res 的宽高必须是 32 的倍数，得到 {args.res}")
    else:
        res = RES

    settings = _settings()
    started = time.time()
    if args.phase == "all":
        for phase in ("image", "video", "deliver"):
            code = run_phase(
                settings, phase,
                name=args.name, image_seed=args.image_seed, video_seed=args.video_seed,
                prompt_key=args.prompt, frames=args.frames,
                refine_key=args.refine, refine_seed=args.refine_seed,
                ref_path=args.ref_path, res=res,
            )
            if code:
                return code
    else:
        code = run_phase(
            settings, args.phase,
            name=args.name, image_seed=args.image_seed, video_seed=args.video_seed,
            prompt_key=args.prompt, frames=args.frames,
            refine_key=args.refine, refine_seed=args.refine_seed,
            ref_path=args.ref_path, res=res,
        )
        if code:
            return code
    _log(f"总用时 {time.time() - started:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
