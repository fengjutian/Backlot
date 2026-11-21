"""「一段故事 → 自动拆成多个场景 → 逐场景出片 → 串成一条」的模块。

为什么需要它
------------

:mod:`h3.clip` 一次只出一段视频，而成片流水线 :mod:`h3.plan` 要求把
资产、分镜、时轴**全部手写死**。中间缺了一层：**给定一段叙述，自动决定
「这里应该切成几个镜头、每个镜头是什么景别、怎么动、什么声音」**。

这一层补上之后，用就变成：

    一段提示词 → 自动分镜 → 逐镜头生成 → 拼成一条片子

拆分是**规则驱动**的，不调 LLM
--------------------------------

提示词扩写模型要 6.84 GiB，本项目刻意不装。所以拆分靠三张表：

* **分隔符表** —— 句号 / 换行 / 「然后」「接着」「镜头切到」这类**转场词**；
* **景别表** —— 描述里出现「特写」「远景」就直接决定该镜的景别；
* **运动表** —— 出现「转身」「拔剑」就派生出对应的运动描述。

这套东西是**确定性的**：同样的输入永远拆出同样的场景、派生出同样的种子。
代价是它不懂文学，只认关键词；但武侠片的分镜本来就高度套路化，
关键词足够用。真要更聪明的拆分，把 :func:`split_scenes` 换掉即可，
下游接口不用动。

否定词会被**主动剥掉**
--------------------

用户是随手打字的，很容易写出「没有人」「no people」。
H3-Image 没有负向通道，否定词不但无效还会**正向激活**对应概念
（实测写 ``no people`` 反而多出两个大汉）。
所以场景描述在进模型之前会先过一遍 :func:`strip_negations`。

风格底座里的 ``no CGI`` 不受影响——那在底座段，不在用户文本里。
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from . import assemble as assemble_mod
from . import clip as clip_mod
from . import degrade as degrade_mod
from . import graphs
from . import prompts
from . import session
from .client import ComfyClient
from .config import Settings
from .styles import StylePack

# --------------------------------------------------------------------------
# 拆分用的表
# --------------------------------------------------------------------------

#: 句末标点——最可靠的分隔符。
#:
#: 含英文句点：英文故事几乎每句都以 ``.`` 结尾，不切就整段当一镜。
#: 中文编号列表的「1. 」在切分**之前**已经被 :data:`_NUMBER_PREFIX` 剥掉了，
#: 所以句点不会误伤编号。
_SPLIT_PUNCT = "。．.！？!?；;…\n\r"

#: 转场词。命中就切开。
#:
#: 注意顺序：长的排前面，「随后」要先于「后」这类短词被试到。
_SPLIT_WORDS: tuple[str, ...] = (
    "镜头切到", "镜头转向", "画面转场", "转场到", "场景转换", "镜头一转",
    "紧接着", "与此同时", "然后", "接着", "随后", "继而", "再者", "最后",
    "and then", "meanwhile", "cut to", "subsequently", "afterwards",
    "eventually", "finally", "at last", "then", "next",
)

#: 编号前缀：「1.」「(2)」「第三幕：」「场景1：」「Scene 2.」……拆之前先剥掉。
#:
#: **不能只用行首锚点**——单行写成「1. 剑出鞘。2. 刺客倒地。」时，
#: 第二个编号不在行首，``^`` 匹配不到，编号里的句点会被当成分隔符，
#: 把「2.」切成孤零零的「2」再并进上一镜（实测得到「剑出鞘，2」）。
#:
#: 所以除了行首，还要认「句末标点之后」的位置——编号列表天然跟在上一句后面。
#:
#: 小数（``1.5 米``）不会被误伤：分隔符后面跟着数字时整个模式不匹配。
#:
#: 分隔符对「场景1」「第三幕」这类写法是**必需**的——省掉的话
#: 「场景1。场景2。」里的「1」「2」会被当成编号剥掉，正文反而没了。
_NUMBER_PREFIX = re.compile(
    r"(?:\A|(?<=[\n\r。．.！!？?；;]))[ \t]*"
    r"(?:"
    r"[（(]\d{1,2}[)）][ \t]*"                          # (1)
    r"|\d{1,2}[)）][ \t]*"                              # 1)
    r"|\d{1,2}[.．、:：](?!\d)[ \t]*"                   # 1.  1、  1:
    r"|[一二三四五六七八九十]{1,3}[、.．）)][ \t]*"      # 一、 一.
    r"|第[一二三四五六七八九十\d]{1,3}[幕场景章节][：:.]" # 第三幕：
    r"|(?:场景|镜头|scene|shot)[ \t]*\d{1,2}[：:.、]"   # 场景1：
    r")[ \t]*",
    re.I,
)

#: 片段开头的连接词——是「上一镜到这一镜的过场」，不是这一镜的内容。
_LEAD_CONNECTOR = re.compile(
    r"^(?:然后|接着|随后|紧接着|与此同时|再者|最后|而后"
    r"|and then|meanwhile|then|next|finally|eventually|afterwards|subsequently|at last)"
    r"\s*[，,、]?\s*",
    re.I,
)

#: 景别表。**长关键词排前面**——「极远景」必须先于「远景」命中。
_SHOT_TYPES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("极远景", "大远景", "大远", "extreme wide", "panorama", "vast"),
     "Extreme wide establishing shot"),
    (("远山", "天际", "远景", "wide shot", "long shot"),
     "Wide shot"),
    (("中景", "半身", "medium shot", "medium close"),
     "Medium shot"),
    (("近景", "胸像", "close shot", "closeup", "close up"),
     "Close shot"),
    (("极特写", "特写", "extreme close", "close-up"),
     "Extreme close-up"),
    (("仰拍", "低角度", "low angle"),
     "Extreme low angle shot"),
    (("俯拍", "高角度", "high angle"),
     "Extreme high angle shot"),
)

#: 运动表。命中即取第一条（不再累加——一镜一个主动作最稳）。
_MOTION_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("转身", "回头", "turns", "turning", "turns around"), "a slow deliberate turn"),
    (("拔剑", "抽剑", "出剑", "抽出", "draws", "drawing the blade"), "drawing the blade in one smooth motion"),
    (("挥剑", "斩", "劈", "砍", "slash", "swing", "sweeps"), "a swift blade slash"),
    (("冲刺", "疾行", "飞奔", "奔跑", "冲上", "冲向", "runs", "sprints", "dashes"), "running fast"),
    (("走", "步", "漫步", "walk", "walks", "steps"), "walking forward steadily"),
    (("跃", "跳", "腾", "飞身", "leap", "jumps", "leaps"), "a sudden leap"),
    (("坐", "跪", "sit", "kneel", "kneels"), "lowering into a seated posture"),
    (("静止", "不动", "伫立", "still", "stands still", "freezes"), "holding completely still"),
    (("凝视", "注视", "look", "stares", "gazes"), "a fixed unwavering gaze"),
)

#: 英文否定词：``no people`` / ``without rain`` / ``not moving`` ……
#: 最多吃掉三个词——贪心会误伤正常描述，但只吃一个词会留下
#: ``no people in frame`` 这种断头句（``in frame`` 成了孤儿）。
_NEG_EN = re.compile(
    r"\b(?:no|not|without|never|avoid|excluding|absent)\s+"
    r"(?:any\s+)?(?:[a-z][a-z\-]*)(?:\s+[a-z][a-z\-]*){0,2}",
    re.I,
)

#: 中文否定词：``没有人`` / ``无人`` / ``不见了`` …
#: 到标点为止，最多吃 10 个字。
_NEG_CN = re.compile(
    r"(?:没有|无人|无一人|不见了|并无|全无|不含|不出现|不出现任何|看不到|瞧不见)"
    r"[^，。；、,.;:!?！？\s]{0,10}"
)

#: 剥完否定词后残留的**连续**标点（单个的逗号要留着，那是正常断句）。
#:
#: 必须把整串吃掉再换成一个——只匹配「一个标点 + 后面跟着标点」的话，
#: 「，，」会被替换成「，」再加上原本的「，」，还是两个。
_PUNCT_RUN = re.compile(r"([，、,])[ \t，、,]*")


# --------------------------------------------------------------------------
# 上限
# --------------------------------------------------------------------------

#: 一次最多几个场景。
#:
#: 每个场景在 8GB 显存上实测约 3.5 分钟（首帧图 ~30s + 视频 ~172s），
#: 所以 8 个场景 ≈ 28 分钟。不设上限的话，一段 20 句的故事会拆出 20 镜，
#: 跑将近两小时——这不是「自动」，是「失控」。
MAX_SCENES = 8

#: 成片的默认目标响度（LUFS）。
#:
#: 和 :data:`h3.assemble.DEFAULT_AUDIO_TARGET_LUFS` 取同一个值——因为这条线
#: 的产物是**成片**，不是片段，成片就该用成片的响度标准。
#:
#: H3 的原生音效天生偏低：实测这条 4 镜的片子不归一化只有 **-29.22 LUFS**，
#: 直接放几乎听不见。归一化之后是 -20 LUFS，和主流水线出来的
#: 《空山剑影》(-20.23 LUFS) 一个量级。
DEFAULT_STORY_LUFS = assemble_mod.DEFAULT_AUDIO_TARGET_LUFS


def story_slug(text: str, *, fallback: str = "story") -> str:
    """给一条故事派生一个文件名安全的片名。

    和 :func:`h3.clip.slugify` 的区别是**必须能区分开不同的故事**。
    ``slugify`` 只留 ASCII，中文会被整个替换掉——于是两段不同的中文故事
    都叫 ``clip``。而一条故事要产出 N 个文件（``<name>-01.png``…``<name>-NN.mp4``），
    撞名会把上一条的结果整片覆盖掉。

    所以片名后面永远带一段提示词哈希：``story-a3f2``。

    哈希是**确定性**的：同一条故事永远得到同一个名字，
    重跑时覆盖的是自己的旧产物（断点续跑需要这个），
    不同的故事则各占各的名（不会互相踩）。
    """
    slug = clip_mod.slugify(text, fallback=fallback)
    digest = hashlib.sha256(text.strip().encode("utf-8")).digest()
    return f"{slug}-{digest.hex()[:4]}"


def effective_limit(limit: int = 0) -> int:
    """把用户给的场景数上限解析成实际生效的上限。

    ``0`` 表示「自动」，**不等于「不限」**——自动模式下也有 :data:`MAX_SCENES`
    这个硬上限，否则一段长故事能烧掉一整个下午。

    :param limit: 用户指定的场景数上限，``0`` = 自动。
    :return: 实际生效的上限，范围 ``1..MAX_SCENES``。
    """
    if limit <= 0:
        return MAX_SCENES
    return min(limit, MAX_SCENES)


# --------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Scene:
    """一个自动拆出来的场景。"""

    index: int
    """从 1 开始的序号。"""

    description: str
    """场景描述（已剥否定词）。喂给模型的主体文本。"""

    shot_type: str = ""
    """英文景别短语，如 ``Wide shot``。"""

    motion: str = ""
    """派生的运动描述。"""

    soundscape: str = ""
    """派生的音效描述。"""

    title: str = ""
    """人读的标题（取描述的前若干字）。"""

    @property
    def prompt_core(self) -> str:
        """喂给 :func:`h3.clip.compose_clip_prompts` 的主体文本。

        景别放在最前面——和 :mod:`h3.plan` 里各镜头的写法同构
        （``Wide shot, the same woman from {P1} ...``）。
        """
        if self.shot_type:
            return f"{self.shot_type}, {self.description}"
        return self.description

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "title": self.title,
            "description": self.description,
            "shot_type": self.shot_type,
            "motion": self.motion,
            "soundscape": self.soundscape,
        }


@dataclass
class SceneResult:
    """一个场景的生成结果。"""

    scene: Scene
    ok: bool = False
    detail: str = ""
    seconds: float = 0.0
    image: Path | None = None
    video: Path | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            **self.scene.to_dict(),
            "ok": self.ok,
            "detail": self.detail,
            "seconds": round(self.seconds, 2),
            "image": self.image.name if self.image else "",
            "video": self.video.name if self.video else "",
        }


@dataclass
class StoryResult:
    """整条故事的结果。"""

    scenes: list[SceneResult] = field(default_factory=list)
    final: Path | None = None
    ok: bool = False
    detail: str = ""
    seconds: float = 0.0
    note: str = ""
    audio_gain_db: float = 0.0
    """成片实际施加的音频增益（dB）。``0`` = 没处理。"""

    def to_dict(self) -> dict[str, object]:
        return {
            "scenes": [s.to_dict() for s in self.scenes],
            "final": self.final.name if self.final else "",
            "ok": self.ok,
            "detail": self.detail,
            "seconds": round(self.seconds, 2),
            "note": self.note,
            "audio_gain_db": round(self.audio_gain_db, 2),
        }


# --------------------------------------------------------------------------
# 拆分
# --------------------------------------------------------------------------


def strip_negations(text: str) -> str:
    """剥掉否定词。

    H3-Image 没有负向提示词通道，``no people`` 之类的写法会把对应概念
    **正向激活**（实测会多出两个大汉）。所以用户随手写的否定词必须清掉。

    风格底座不受影响——它不在用户文本里，是后面另外拼上去的。

    **正常标点要留着**：逗号是中文断句，删掉会把「山间石阶，斗笠剑客」挤成
    一坨，反而不利于模型理解空间关系。
    """
    out = _NEG_CN.sub("", text)
    out = _NEG_EN.sub("", out)
    out = _PUNCT_RUN.sub(r"\1", out)
    out = re.sub(r"[ \t]+([，。；、,])", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out.strip(" ，,、")


def _split_on_words(piece: str) -> list[str]:
    """按转场词递归切分。

    **必须取最早命中的那个词**，然后对左右两半**各自递归**。
    按固定顺序逐个试词会漏切：一段文字里若先命中了靠后的词
    （比如 ``Meanwhile``），它左半边里的 ``Then`` 就再也不会被检查了。

    同一个词要看**所有出现位置**，不能只看 ``find()`` 的第一次：
    句首那个「然后」左边不足 4 字会被放弃，如果就此跳过这个词，
    后面真正能切开的「然后」也跟着失效。实测：
    ``"然后剑客缓缓转身看着他然后女侠拔剑出鞘"`` 会得到 1 镜，
    去掉句首的「然后」才是 2 镜。
    """
    best: tuple[int, str, str, str] | None = None
    low = piece.lower()
    for word in _SPLIT_WORDS:
        needle = word.lower()
        start = 0
        while True:
            idx = low.find(needle, start)
            if idx < 0:
                break
            left, right = piece[:idx], piece[idx + len(word):]
            # 两侧都得够长，否则会把短语劈成两半
            if len(left.strip()) >= 4 and len(right.strip()) >= 4:
                if best is None or idx < best[0]:
                    best = (idx, word, left, right)
                # 这个词最早的合法切点已经找到，后面的只会更晚
                break
            start = idx + 1
    if best is None:
        return [piece]
    _, _word, left, right = best
    return _split_on_words(left) + _split_on_words(right)


def _split_fragments(text: str) -> list[str]:
    """按标点和转场词切成碎片。"""
    # 先按标点切
    pieces = re.split(f"[{re.escape(_SPLIT_PUNCT)}]+", text)
    out: list[str] = []
    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue
        out.extend(_split_on_words(piece))
    return [p for p in (x.strip() for x in out) if p]


def _pick_shot_type(text: str, index: int, total: int) -> str:
    """按关键词定景别；没有关键词就用电影惯例兜底。"""
    low = text.lower()
    for keys, shot in _SHOT_TYPES:
        if any(key in low for key in keys):
            return shot
    # 兜底：第一镜交代环境用大远景，最后一镜收在远景，中间用中景
    if index == 1:
        return "Extreme wide establishing shot"
    if total > 1 and index == total:
        return "Wide shot"
    return "Medium shot"


def _pick_motion(text: str) -> str:
    """按关键词派生运动描述。"""
    low = text.lower()
    for keys, motion in _MOTION_RULES:
        if any(key in low for key in keys):
            return motion
    return ""


def _make_title(description: str, index: int) -> str:
    """给场景起一个人读的标题。"""
    text = description.strip()
    if len(text) > 18:
        text = text[:18] + "…"
    return f"场景 {index} · {text}" if text else f"场景 {index}"


def split_scenes(
    text: str,
    *,
    limit: int = 0,
    min_len: int = 3,
    style: StylePack | str | None = prompts.DEFAULT_STYLE_PACK,
) -> tuple[list[Scene], str]:
    """把一段叙述拆成场景。

    :param text: 用户写的故事提示词。
    :param limit: 最多几个场景。``0`` = 不限。
    :param min_len: 单个场景的最短字数。太短的碎片会并进上一个场景。
        默认 3——中文场景描述本来就短（「剑出鞘」三个字是完全合格的一镜），
        定高了会把合法的短镜并进上一镜，镜数就不对了。
    :return: ``(场景列表, 备注)``。备注是给人看的提示（比如「已截断」）。
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("提示词不能为空")

    # 先剥编号前缀，让「1. … 2. …」这种写法能干净地切开
    stripped = _NUMBER_PREFIX.sub("", raw)

    fragments = _split_fragments(stripped)

    # 太短的碎片并进前一个
    merged: list[str] = []
    for frag in fragments:
        frag = frag.strip()
        if not frag:
            continue
        if merged and len(frag) < min_len:
            merged[-1] = merged[-1] + "，" + frag
        elif len(frag) < min_len and not merged:
            merged.append(frag)
        else:
            merged.append(frag)

    note = ""
    if limit and len(merged) > limit:
        note = f"检测到 {len(merged)} 个场景，已截断到前 {limit} 个"
        merged = merged[:limit]

    if not merged:
        merged = [raw]

    # 清理 + 派生
    cleaned: list[str] = []
    for frag in merged:
        text2 = strip_negations(_LEAD_CONNECTOR.sub("", frag.strip()))
        if text2:
            cleaned.append(text2)
    if not cleaned:
        cleaned = [strip_negations(raw) or raw]

    total = len(cleaned)
    scenes: list[Scene] = []
    for i, desc in enumerate(cleaned, start=1):
        scenes.append(
            Scene(
                index=i,
                description=desc,
                shot_type=_pick_shot_type(desc, i, total),
                motion=_pick_motion(desc),
                soundscape=clip_mod.derive_soundscape(desc, style),
                title=_make_title(desc, i),
            )
        )
    return scenes, note


def preview_scenes(
    text: str,
    *,
    limit: int = 0,
    style: StylePack | str | None = prompts.DEFAULT_STYLE_PACK,
) -> dict[str, object]:
    """只拆分、不生成。给网页的「拆分预览」用。"""
    scenes, note = split_scenes(text, limit=limit, style=style)
    return {
        "scenes": [s.to_dict() for s in scenes],
        "note": note,
        "count": len(scenes),
    }


# --------------------------------------------------------------------------
# 生成
# --------------------------------------------------------------------------


def run_story(
    client: ComfyClient,
    settings: Settings,
    *,
    core: str,
    name: str = "story",
    refs: Sequence[Path] = (),
    frames: int = clip_mod.CLIP_FRAMES,
    seed: int | None = None,
    limit: int = 0,
    width: int = clip_mod.CLIP_IMAGE_RES[0],
    height: int = clip_mod.CLIP_IMAGE_RES[1],
    skip_image: bool = False,
    dry_run: bool = False,
    normalize_lufs: float = DEFAULT_STORY_LUFS,
    style: StylePack | str | None = prompts.DEFAULT_STYLE_PACK,
    steps: int = graphs.VIDEO_SAMPLER["steps"],
    lora_name: str | None = graphs.VIDEO_LORA_8STEP,
    attention: str | None = graphs.VIDEO_SAMPLER["attention"],
    sigma_shift: bool = False,
    allow_shorter: bool = False,
    force: bool = False,
    phase_split: bool = True,
    retries: int = 2,
    guard: bool = True,
    should_stop: Callable[[], bool] | None = None,
    log=lambda _s: None,
    on_scene=None,
) -> StoryResult:
    """拆场景 → 逐场景出片 → 拼成一条。

    **逐个串行**，不是并发——8GB 显存下并行采样会 OOM。

    :param limit: 场景数上限，``0`` = 自动。实际生效值见 :func:`effective_limit`，
        自动模式也有 :data:`MAX_SCENES` 硬上限。
    :param normalize_lufs: **成片**的目标响度（LUFS），默认 :data:`DEFAULT_STORY_LUFS`
        （-20，和 ``h3 assemble`` 的成片一致）。``0`` = 不处理。
        归一化只作用于**拼接后的成片**，不逐镜做——逐镜拉平会把镜与镜之间
        原本的强弱对比（风声 vs 刀鸣）抹掉。
    :param dry_run: 只打印每镜的 API 图，不提交、不拼接。
    :param allow_shorter: 允许显存不足时用「减帧数」这一档降级。默认**不允许**——
        打开之后成片可能比 ``场景数 × frames`` 短，实际帧数以每镜的
        :attr:`h3.clip.ClipResult.frames` 为准。
    :param force: 已有镜头也重跑。默认按输入指纹跳过——8 镜跑到第 7 镜失败，
        重跑只补最后一镜，不用再烧前 6 镜。
    :param phase_split: 两阶段批处理：先跑完 N 张首帧图，再统一跑 N 段视频。
        逐镜「图→视频→图→视频」会让图像模型和视频模型来回换进换出；
        两阶段只在阶段边界换一次。输出完全等价（同样的提示词/种子），
        所以可以用 ``--no-phase-split`` 做 A/B 对比。
    :param retries: 单镜最多尝试几次（含第一次）。只有**显存不足**才重试，
        重试前会清队列 + 卸显存。
    :param guard: 每阶段提交前等「队列空 + 空闲显存够」（:mod:`h3.session`）。
        两阶段模式下只在每个阶段的**第一镜**打开，同阶段内不反复卸模型。
    :param should_stop: 可选回调；返回真时在下一个镜头边界停下（网页取消用）。
        已经出好的镜头会保留，未跑的镜头直接放弃，**不拼接**。
    :param style: 风格底座。``None`` = 不加底座；默认是 :data:`h3.prompts.STYLE_BIBLE`。
        换题材时用 :func:`h3.prompts.resolve_style` 读 ``styles/<name>.txt``。
    :param on_scene: 进度回调 ``(index, status, SceneResult)``。
        状态是 ``running`` / ``done`` / ``error``。网页端靠它实时刷新分镜进度。
    """
    started = time.time()
    limit = effective_limit(limit)
    style_pack = prompts.coerce_style(style)
    scenes, note = split_scenes(core, limit=limit, style=style_pack)
    log(f"拆出 {len(scenes)} 个场景")

    def _stopped() -> bool:
        return bool(should_stop is not None and should_stop())

    if _stopped():
        return StoryResult([], None, False, "已取消", time.time() - started, note)

    # 产物全部平铺在 clips_dir 下——``/media/{name}`` 只能读一层，
    # 平铺了网页端取产物才不用另外开路由。
    results_by_index: dict[int, SceneResult] = {}

    def _run_scene(
        scene: Scene,
        *,
        image_only: bool = False,
        skip_image_stage: bool = False,
        guard_stage: bool = False,
        guard_video_stage: bool = False,
    ):
        return clip_mod.run_clip(
            client,
            settings,
            core=scene.prompt_core,
            name=f"{name}-{scene.index:02d}",
            refs=refs,
            frames=frames,
            # 种子按「场景描述 + 序号」派生：同一场景在同一条故事里永远同一画面，
            # 换个故事顺序或换个种子才会变。
            seed=None if seed is None else seed + scene.index * 977,
            motion=scene.motion,
            soundscape=scene.soundscape,
            style=style_pack,
            width=width,
            height=height,
            steps=steps,
            lora_name=lora_name,
            attention=attention,
            sigma_shift=sigma_shift,
            skip_image=skip_image_stage,
            image_only=image_only,
            dry_run=dry_run,
            allow_shorter=allow_shorter,
            # 逐镜**不**归一化——留到成片那一步统一做，
            # 否则镜与镜之间的强弱对比会被拉平。
            normalize_lufs=0.0,
            # 默认按指纹跳过已完成的镜头：跑到第 7 镜失败时，
            # 重跑只补最后那几镜（8 镜全量重烧约 25 分钟）。
            skip_existing=not force,
            guard=guard_stage,
            guard_video=guard_video_stage,
            should_stop=should_stop,
            log=log,
        )

    def _attempt(scene: Scene, **kwargs):
        """单镜执行 + OOM 重试（只有显存不足才重试，API 图被拒重试没意义）。"""
        try:
            return session.run_with_retry(
                lambda: _run_scene(scene, **kwargs),
                attempts=max(1, retries),
                should_retry=lambda result: (
                    not result.ok and degrade_mod.is_oom(result.detail)
                ),
                before_retry=lambda: session.prepare_retry(client, log=log),
                log=log,
            )
        except Exception as exc:  # noqa: BLE001 - 单镜失败不该炸掉整条
            return clip_mod.ClipResult(
                name=f"{name}-{scene.index:02d}",
                ok=False,
                detail=f"{type(exc).__name__}: {exc}"[:300],
            )

    def _store(
        scene: Scene,
        result,
        *,
        status: str,
        previous: SceneResult | None = None,
    ) -> SceneResult:
        image = result.image if result.image is not None else (
            previous.image if previous is not None else None
        )
        record = SceneResult(
            scene, result.ok, result.detail, result.seconds, image, result.video,
        )
        results_by_index[scene.index] = record
        if on_scene is not None:
            on_scene(scene.index, status, record)
        if not result.ok:
            log(f"  场景 {scene.index} 失败: {result.detail}")
        return record

    if phase_split and not skip_image:
        # ---- 阶段 A：所有首帧图 ----
        log(f"阶段 A：首帧图 ×{len(scenes)}（先图后视频，减少模型切换）")
        phase_started = time.time()
        image_ok: dict[int, bool] = {}
        first_a = True
        for scene in scenes:
            if _stopped():
                break
            log(f"[A {scene.index}/{len(scenes)}] "
                f"{scene.shot_type} · {scene.description[:28]}")
            if on_scene is not None:
                on_scene(scene.index, "running", None)
            result = _attempt(
                scene,
                image_only=True,
                # 同一阶段内连续提交不要反复卸模型，只在第一镜守一次。
                guard_stage=guard and first_a,
                guard_video_stage=False,
            )
            first_a = False
            image_ok[scene.index] = result.ok
            partial = SceneResult(
                scene, result.ok, result.detail, result.seconds, result.image, None,
            )
            results_by_index[scene.index] = partial
            # 首帧图一出来就先推给网页端（"running" 而不是 "done"，视频还没跑）。
            if on_scene is not None:
                on_scene(scene.index, "running" if result.ok else "error", partial)
            if not result.ok:
                log(f"  场景 {scene.index} 首帧图失败: {result.detail}")
        log(f"阶段 A 完成：{time.time() - phase_started:.1f}s")

        # ---- 阶段 B：所有视频 ----
        pending = sum(1 for ok in image_ok.values() if ok)
        log(f"阶段 B：视频 ×{pending}")
        phase_started = time.time()
        first_b = True
        for scene in scenes:
            if _stopped():
                break
            if not image_ok.get(scene.index):
                continue
            previous = results_by_index.get(scene.index)
            log(f"[B {scene.index}/{len(scenes)}] 视频")
            result = _attempt(
                scene,
                skip_image_stage=True,
                guard_stage=False,
                guard_video_stage=guard and first_b,
            )
            first_b = False
            _store(
                scene, result,
                status="done" if result.ok else "error",
                previous=previous,
            )
        log(f"阶段 B 完成：{time.time() - phase_started:.1f}s")
    else:
        # 单趟模式：逐镜「图 → 视频」，每镜两次模型切换（A/B 对照用）。
        for scene in scenes:
            if _stopped():
                break
            log(f"[{scene.index}/{len(scenes)}] "
                f"{scene.shot_type} · {scene.description[:28]}")
            if on_scene is not None:
                on_scene(scene.index, "running", None)
            result = _attempt(
                scene,
                skip_image_stage=skip_image,
                guard_stage=guard,
                guard_video_stage=guard,
            )
            _store(scene, result, status="done" if result.ok else "error")

    results = [
        results_by_index[scene.index]
        for scene in scenes
        if scene.index in results_by_index
    ]

    if _stopped():
        done = sum(1 for row in results if row.ok and row.video is not None)
        return StoryResult(
            results, None, False,
            f"已取消（{done}/{len(scenes)} 镜完成，未拼接）",
            time.time() - started, note,
        )

    # dry-run 下每镜只打印了 API 图，没有真正的视频文件，没得可拼。
    if dry_run:
        return StoryResult(
            results, None, True,
            f"dry-run：{len(results)} 个场景，未提交、未拼接",
            time.time() - started, note,
        )

    good = [r for r in results if r.ok and r.video is not None]
    if not good:
        return StoryResult(
            results, None, False,
            "所有场景都失败了", time.time() - started, note,
        )

    # ---- 串接 ----
    final: Path | None = None
    detail = ""
    gain = 0.0
    try:
        final = concat_scenes(
            [r.video for r in good],  # type: ignore[misc]
            settings.clips_dir / f"{name}.mp4",
            log=log,
        )
        detail = f"拼接 {len(good)} 个场景"
    except Exception as exc:  # noqa: BLE001
        detail = f"拼接失败: {exc}"[:300]
        # 单镜的成片还在，别让人以为白跑了。
        log(f"  {detail}（{len(good)} 个场景的视频已生成，仍在 work/clip/ 下）")
        detail = f"{detail}（{len(good)} 个场景的视频已生成，仍在 work/clip/ 下）"

    ok = final is not None
    if not ok:
        detail = detail or "拼接失败"

    # ---- 成片响度归一化 ----
    # 只做一次，且只作用在拼接后的成片上。
    if final is not None and normalize_lufs:
        try:
            gain = clip_mod.normalize_audio(final, target_lufs=normalize_lufs)
            if gain:
                log(f"  成片响度归一化 +{gain:.1f} dB -> {normalize_lufs} LUFS")
        except Exception as exc:  # noqa: BLE001
            # 归一化失败**不影响**成片本身——片子已经在手上了。
            # 这里连 ffmpeg 缺失都要兜住：宁可片子响度不理想，也不能把片子搞没。
            log(f"  成片响度归一化失败: {type(exc).__name__}: {exc}"[:200])

    return StoryResult(
        results, final, ok, detail, time.time() - started, note, gain,
    )


def concat_scenes(
    videos: Sequence[Path],
    dest: Path,
    *,
    ffmpeg: str | None = None,
    log=lambda _s: None,
) -> Path:
    """把若干段视频拼成一条。

    所有片段都来自同一个模型，分辨率 / 帧率 / 编码参数一致，
    所以直接用 concat demuxer + ``-c copy``，不重编码。
    """
    if not videos:
        raise ValueError("没有可拼接的片段")
    exe = assemble_mod.find_ffmpeg(ffmpeg)
    dest.parent.mkdir(parents=True, exist_ok=True)

    list_file = dest.parent / f".concat_{dest.stem}.txt"
    assemble_mod.write_concat_list(lists := list(videos), list_file)
    try:
        log(f"  拼接 {len(lists)} 段 -> {dest.name}")
        assemble_mod.run(
            assemble_mod.build_concat_cmd(ffmpeg=exe, list_file=list_file, dest=dest)
        )
    finally:
        list_file.unlink(missing_ok=True)
    return dest
