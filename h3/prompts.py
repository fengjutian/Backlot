"""提示词底座与拼装规则。

两条硬规则，来自上游实战的翻车记录：

1. H3-Image 走**无负向提示词**路径，**场景描述**里绝不能出现 ``no XXX`` /
   ``not XXX`` 这类否定词。否定词不但无效，还会把对应概念**正向激活**
   （详见 docs/04 踩坑与排错手册.md §2）。

   唯一的例外是本模块底部的 ``STYLE_BIBLE``——它是「风格约束清单」，
   里面的 ``no CGI`` / ``not anime`` 属于风格排除而非画面元素排除，
   上游实测可用，因此逐字保留。

2. 风格底座必须**逐字复用**。改写等于换风格，全片会飘。
"""

from __future__ import annotations

# --------------------------------------------------------------------------
# 风格底座（Style Bible）
# --------------------------------------------------------------------------
# 上游资料包原文，逐字复用。所有资产与分镜共享这一段后缀。

STYLE_BIBLE = (
    "Visual style: a genuine frame from a 1970s Taiwanese wuxia film directed by King Hu, "
    "in the exact look of A Touch of Zen (1971) and Dragon Inn (1967): shot on 35mm "
    "Eastmancolor negative film, real location photography, soft natural daylight, "
    "thick drifting white mist and backlit smoke with visible shafts of sunlight, "
    "muted faded film palette of ochre, earthy brown, slate grey, pale jade green and "
    "misty white, low saturation, gentle warm highlights, visible organic film grain, "
    "slight softness and halation of vintage anamorphic lenses, composition like a Song "
    "dynasty Chinese ink landscape painting with generous empty negative space, Ming "
    "dynasty costumes of real coarse linen and cotton, Peking opera inspired stylized "
    "martial poses. Practical film-set realism, no CGI, no digital glow, no modern "
    "teal-and-orange grading, not anime, not illustration, no watermark, no subtitles."
)

#: 2.35:1 宽银幕分镜额外追加的这一句
ANAMORPHIC = "Anamorphic 2.35:1 widescreen cinema framing."

#: 全片统一的胶片色彩约束（写进正向描述，不作为负向提示词）
PALETTE = (
    "Colour palette restricted to ochre, earthy brown, slate grey, pale jade green and "
    "misty white, low saturation, no teal and orange grading."
)


def compose(core: str, *, anamorphic: bool = False, style: str | None = STYLE_BIBLE) -> str:
    """把主体描述、宽银幕声明与风格底座拼成最终提示词。

    顺序固定为「主体 → 宽银幕 → 风格底座」，与上游工作流的实际拼法一致。
    """
    parts: list[str] = []
    body = core.strip()
    if body:
        parts.append(body)
    if anamorphic:
        parts.append(ANAMORPHIC)
    if style:
        parts.append(style.strip())
    return "\n\n".join(parts)


def picture_labels(count: int) -> list[str]:
    """参考图槽位标签，形如 ``["<Picture 1>", "<Picture 2>"]``。

    H3-Image 的文本编码器通过 ``<Picture N>`` 引用第 N 张参考图，
    N 从 1 开始，与节点输入 ``images.image_N`` 一一对应。
    """
    return [f"<Picture {i}>" for i in range(1, count + 1)]


def substitute_pictures(prompt: str, count: int) -> str:
    """把提示词里的 ``<Picture N>`` 占位替换成真实槽位标签。

    提示词作者用 ``{P1}`` / ``{P2}`` 这样的占位符声明"这里引用第几张参考图"，
    运行时再按实际挂载顺序填成 ``<Picture 1>``。这样改挂载顺序时提示词不会写错。
    """
    out = prompt
    for index, label in enumerate(picture_labels(count), start=1):
        out = out.replace("{P%d}" % index, label)
    return out
