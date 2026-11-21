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

import os
import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent


def styles_dir() -> Path:
    """风格底座目录。按「用户覆盖 → 仓库 → 包内 → 安装前缀」的顺序找。

    ``pip install .`` 之后仓库根目录不存在，wheel 里的 ``styles/*.txt``
    会落到 ``sys.prefix/share/h3/styles``（见 pyproject 的 ``data-files``）；
    开发时则直接用仓库根目录的 ``styles/``，改完立刻生效。
    也支持 ``H3_STYLES_DIR`` 显式指定（部署时把底座放别处）。
    """
    override = os.environ.get("H3_STYLES_DIR")
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override).expanduser())
    candidates += [
        PROJECT_ROOT / "styles",          # git 仓库 / 可编辑安装
        PACKAGE_ROOT / "styles",          # 把底座打进包内时
        Path(sys.prefix) / "share" / "h3" / "styles",  # wheel data-files
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


#: 风格底座文件目录（``styles/<name>.txt``）。
#:
#: 底座**逐字复用**，所以想换个题材就复制一份改，改完存成新文件，
#: 同一批产物全部指向这一个文件 —— 底座一改全片的调子就跟着变。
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


# --------------------------------------------------------------------------
# 底座解析
# --------------------------------------------------------------------------

#: 底座别名。
STYLE_DEFAULT = "@default"
STYLE_NONE = "@none"


def resolve_style(name: str | None) -> str | None:
    """把底座名字解析成底座文本。

    * ``None`` → ``None``（表示「不加底座」）。
    * ``"@default"`` → 默认武侠底座 :data:`STYLE_BIBLE`。
    * ``"@none"`` → ``None``（同样是不加底座，但和 ``None`` 语义不同：
      ``None`` 表示「没指定，调用方自己决定」，``"@none"`` 表示「明确不要底座」）。
    * ``"cyberpunk"`` → ``styles/cyberpunk.txt``。
    * ``"styles/foo.txt"`` 或绝对路径 → 直接读那个文件。

    :raises FileNotFoundError: 底座文件不存在。
    :raises ValueError: 底座别名不认识，或者文件是空的。
    """
    if name is None:
        return None
    if name == STYLE_DEFAULT:
        return STYLE_BIBLE
    if name == STYLE_NONE:
        return None
    if name.startswith("@"):
        raise ValueError(
            f"未知的风格底座别名：{name}（可用：{STYLE_DEFAULT} / {STYLE_NONE}）"
        )

    path = Path(name)
    if not path.is_absolute() and not path.exists():
        candidate = styles_dir() / f"{name}.txt"
        if candidate.exists():
            path = candidate
        else:
            raise FileNotFoundError(
                f"风格底座不存在：{name}（也没找到 {candidate}）"
            )
    if not path.is_file():
        raise FileNotFoundError(f"风格底座不存在：{path}")
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"风格底座是空的：{path}")
    return text


def style_label(name: str | None) -> str:
    """给 CLI 展示用的底座名字。"""
    if name is None:
        return STYLE_NONE
    if name == STYLE_DEFAULT:
        return STYLE_DEFAULT
    return name
