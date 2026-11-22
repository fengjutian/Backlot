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

from . import styles as style_packs
from .styles import (
    STYLE_DEFAULT,
    STYLE_NONE,
    SoundRule,
    StylePack,
    styles_dir,
)

PACKAGE_ROOT = style_packs.PACKAGE_ROOT
PROJECT_ROOT = style_packs.PROJECT_ROOT

#: 风格底座目录（``styles/<name>.txt`` 或 ``styles/<name>/style.toml``）。
STYLES_DIR = styles_dir()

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

#: 内置武侠风格的视频头部。
WUXIA_VIDEO_HEADER = (
    "Live-action 1970s King Hu wuxia film on 35mm Eastmancolor film."
)

#: 内置武侠风格的音效规则（旧 ``clip._SOUND_RULES`` 的正式归属）。
WUXIA_SOUND_RULES: tuple[SoundRule, ...] = (
    SoundRule(("竹林", "竹", "bamboo"), "bamboo stalks creaking and dry leaves rustling"),
    SoundRule(("山", "mountain", "ridge", "cliff", "peak"),
              "empty mountain wind long through pine needles"),
    SoundRule(("雨", "rain"), "rain drumming on roof tiles and dripping from eaves"),
    SoundRule(("水", "河", "溪", "江", "river", "stream", "water", "rain"),
              "running water over stones"),
    SoundRule(("火", "fire", "torch", "lantern", "candle"),
              "fire crackling and a wooden torch hissing"),
    SoundRule(("夜", "night", "moon", "midnight"),
              "night insects and a low night wind"),
    SoundRule(("城", "街", "市", "town", "street", "market"),
              "distant crowd murmur and wooden clatter"),
    SoundRule(("马", "horse"), "hooves on packed earth"),
    SoundRule(("刀", "剑", "sword", "blade"),
              "a faint metallic ring of a drawn blade"),
    SoundRule(("楼", "屋", "瓦", "roof", "house", "tower"),
              "wooden beams creaking underfoot"),
    SoundRule(("风", "wind"), "a steady hollow wind"),
)

#: 内置武侠风格的音效兜底。
WUXIA_DEFAULT_SOUND = "soft wind, faint fabric movement, distant natural ambience"

#: 内置默认风格。默认风格不加产物后缀，保持旧路径不变。
DEFAULT_STYLE_PACK = StylePack(
    id="wuxia",
    title="胡金铨武侠 / 35mm 伊斯曼彩色",
    description="1970s 台湾武侠、实景自然光、东方式留白",
    prompt=STYLE_BIBLE,
    anamorphic=True,
    video_header=WUXIA_VIDEO_HEADER,
    default_sound=WUXIA_DEFAULT_SOUND,
    sound_rules=WUXIA_SOUND_RULES,
    version="1",
    builtin=True,
)


def default_style_pack() -> StylePack:
    """内置默认风格（武侠）。"""
    return DEFAULT_STYLE_PACK


def coerce_style(value: StylePack | str | None) -> StylePack | None:
    """把库调用方传进来的风格统一成 ``StylePack`` / ``None``。

    **字符串按“正文”处理**（兼容旧库调用）；名字解析请用
    :func:`resolve_style_pack`——CLI/Web 在入口处做这一步。
    """
    if isinstance(value, StylePack):
        return value
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        return StylePack(id="", title="", prompt=text, version="custom")
    raise TypeError(f"不支持的 style 类型：{type(value).__name__}")


def compose(
    core: str,
    *,
    anamorphic: bool = False,
    style: StylePack | str | None = STYLE_BIBLE,
) -> str:
    """把主体描述、宽银幕声明与风格底座拼成最终提示词。

    顺序固定为「主体 → 宽银幕 → 风格底座」，与上游工作流的实际拼法一致。
    """
    parts: list[str] = []
    body = core.strip()
    if body:
        parts.append(body)
    if anamorphic:
        parts.append(ANAMORPHIC)
    text = style.prompt if isinstance(style, StylePack) else style
    if text:
        parts.append(text.strip())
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


# --------------------------------------------------------------------------
# 底座解析
# --------------------------------------------------------------------------
# ``STYLE_DEFAULT`` / ``STYLE_NONE`` 从 h3.styles 导入；这里不再重复定义。


def resolve_style_pack(name: str | StylePack | None) -> StylePack | None:
    """把风格名字解析成 :class:`StylePack`。

    * ``None`` → ``None``（调用方自己决定，不隐式加底座）；
    * ``"@default"`` → 内置武侠风格 :data:`DEFAULT_STYLE_PACK`；
    * ``"@none"`` → ``None``（明确不要底座）；
    * ``"noir-1940s"`` → ``styles/noir-1940s/style.toml``；
    * ``"cyberpunk"`` → ``styles/cyberpunk.txt``（旧格式）；
    * 路径 → 目录式或 ``.txt`` 直接读。

    :raises FileNotFoundError: 风格包不存在。
    :raises ValueError: 别名不认识，或风格包格式不合法。
    """
    if name is None:
        return None
    if isinstance(name, StylePack):
        return name
    if name == STYLE_DEFAULT:
        return DEFAULT_STYLE_PACK
    if name == STYLE_NONE:
        return None
    if name.startswith("@"):
        raise ValueError(
            f"未知的风格别名：{name}（可用：{STYLE_DEFAULT} / {STYLE_NONE}）"
        )
    if name == DEFAULT_STYLE_PACK.id:
        try:
            return style_packs.load_style(name)
        except FileNotFoundError:
            return DEFAULT_STYLE_PACK
    return style_packs.load_style(name)


def resolve_style(name: str | None) -> str | None:
    """把底座名字解析成底座**文本**（兼容旧 API）。

    新代码请优先用 :func:`resolve_style_pack`，这样视频头部/音效/画幅
    这些元数据才不会丢。
    """
    pack = resolve_style_pack(name)
    return pack.prompt if pack is not None else None


def style_label(name: str | None) -> str:
    """给 CLI 展示用的底座名字。"""
    if name is None:
        return STYLE_NONE
    if name == STYLE_DEFAULT:
        return STYLE_DEFAULT
    return name
