"""「一段提示词 → 一段带原生音效的视频」的旁路入口。

为什么要有它
------------

成片流水线（:mod:`h3.plan` → ``h3 gen``）要求先把资产、分镜、时轴**全部写死**，
才能批量出片。但探索阶段要的是**快速试一个镜头**：改一句话就想立刻看到画面。

所以这里开一条旁路：**不碰** :mod:`h3.plan`，直接给一句场景描述，
自动完成「首帧图 → 图生视频」两步，产出带原生音效的片段。

风格底座仍然**逐字复用** :data:`h3.prompts.STYLE_BIBLE`——
换题材就换 ``style`` 参数，但这段底座一个字都不改，全片的调子才不会飘。

两条铁律（和成片流水线完全一致）
----------------------------------

1. **场景描述里绝不写 ``no XXX``**。H3-Image 走无负向提示词路径，
   否定词不但无效，还会把对应概念**正向激活**。
   风格底座里的 ``no CGI`` / ``not anime`` 是**风格排除**，在底座段不在场景段，可以留。
2. **帧数必须落在 ``17k+5`` 网格上**（5 / 22 / 39 / 56 / 73 / 90...）。
   这是 H3 Video 的 ``length`` 参数硬约束，越界直接抛异常。

关于视频提示词里的 ``no music``
--------------------------------

视频提示词是**三段式结构**（``integrated_multimodal_description`` /
``overall_soundscape`` / ``non_diegetic_music``），H3 Video 会把后两段当**结构化字段**
解析——这正是原生音效的来源。上游工作流自己在 ``overall_soundscape`` 里就写了
``no music``，所以这里逐字沿用。

**这和第 1 条铁律不矛盾**：那条说的是「H3-Image 的**场景描述**」，
这里是「H3-Video 的**音效字段**」。别把它当成 bug 去「修」。
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from . import assemble as assemble_mod
from . import graphs, prompts
from .client import ComfyClient, ComfyError
from .config import Settings
from .runner import make_ref, run_graph

# --------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------

#: 首帧图默认分辨率。
#:
#: 视频输出只有 1216×512（0.62MP），首帧给到 1.77MP 已经绰绰有余，
#: 再大只是白烧时间（3136×1344 出图要 60–110 秒，2048×864 只要 30 秒上下）。
CLIP_IMAGE_RES = (2048, 864)

#: 视频分辨率，和成片流水线保持一致（模型原生 2.375:1）。
CLIP_VIDEO_RES = (1216, 512)

#: 默认帧数。73 帧 = 3.04 秒。
CLIP_FRAMES = 73

#: 视频提示词的固定头部，和 :mod:`h3.plan` 里各镜头的写法保持同构。
_VIDEO_HEADER = "Live-action 1970s King Hu wuxia film on 35mm Eastmancolor film."

#: :data:`_VIDEO_HEADER` 的公开别名。
#:
#: 拼自定义视频提示词（比如给某几镜加配乐）时要用到它——模板里那句
#: ``", no music."`` 和 ``non_diegetic_music: N/A`` 是写死的，
#: 绕开模板的办法是传 ``video_prompt=``，而那条路要自己拼整个头部。
VIDEO_HEADER = _VIDEO_HEADER

#: 场景关键词 → 音效片段。命中即累加。
#:
#: 中文和英文都认，因为用户写提示词可能是任意一种语言。
_SOUND_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("竹林", "竹", "bamboo"), "bamboo stalks creaking and dry leaves rustling"),
    (("山", "mountain", "ridge", "cliff", "peak"), "empty mountain wind long through pine needles"),
    (("雨", "rain"), "rain drumming on roof tiles and dripping from eaves"),
    (("水", "河", "溪", "江", "river", "stream", "water", "rain"), "running water over stones"),
    (("火", "fire", "torch", "lantern", "candle"), "fire crackling and a wooden torch hissing"),
    (("夜", "night", "moon", "midnight"), "night insects and a low night wind"),
    (("城", "街", "市", "town", "street", "market"), "distant crowd murmur and wooden clatter"),
    (("马", "horse"), "hooves on packed earth"),
    (("刀", "剑", "sword", "blade"), "a faint metallic ring of a drawn blade"),
    (("楼", "屋", "瓦", "roof", "house", "tower"), "wooden beams creaking underfoot"),
    (("风", "wind"), "a steady hollow wind"),
)

#: 一个都没命中时的兜底音效。
_DEFAULT_SOUND = "soft wind, faint fabric movement, distant natural ambience"

#: 名字规整：只留 ASCII 字母数字和短横线，其余换成短横线。
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str, *, fallback: str = "clip") -> str:
    """把任意文本变成文件名安全的 slug。中文会全部被替换掉，所以要配合 fallback。"""
    slug = _SLUG_RE.sub("-", text.strip().lower()).strip("-")
    return slug or fallback


def derive_seed(core: str) -> int:
    """从提示词派生一个**稳定**的种子。

    同样的提示词 → 同样的种子 → 同样的结果。
    探索阶段要「改一句话就换一个画面」，但偶尔也需要把某个画面**复现**出来，
    所以默认走确定性派生，而不是每次随机。``--seed`` 可以强制指定。
    """
    digest = hashlib.sha256(core.strip().encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % 100_000


def derive_soundscape(core: str) -> str:
    """按场景关键词派生 ``overall_soundscape``。

    这里**没有**用 LLM——提示词扩写模型要 6.84 GiB，本项目刻意不装。
    关键词映射是确定性的、可预期的，也够用。
    """
    low = core.lower()
    parts: list[str] = []
    for keys, phrase in _SOUND_RULES:
        if any(key in low for key in keys):
            parts.append(phrase)
    if not parts:
        parts.append(_DEFAULT_SOUND)
    # 去重但保持顺序
    seen: set[str] = set()
    unique = [p for p in parts if not (p in seen or seen.add(p))]
    return ", ".join(unique)


@dataclass(frozen=True)
class ClipPrompts:
    """一个 clip 的三样提示词。"""

    image: str
    """首帧图提示词（已含风格底座）。"""

    video: str
    """视频提示词（三段式结构）。"""

    soundscape: str
    """派生（或指定）的音效描述。"""


def compose_clip_prompts(
    core: str,
    *,
    refs_count: int = 0,
    motion: str = "",
    video_prompt: str | None = None,
    soundscape: str | None = None,
    style: str | None = prompts.STYLE_BIBLE,
    shot_index: int = 1,
) -> ClipPrompts:
    """把一句场景描述拼成「首帧图提示词 + 视频提示词」。

    :param core: 场景描述。**不要写否定词**。
    :param refs_count: 参考图数量，用来把 ``{P1}`` 占位符替换成 ``<Picture N>``。
    :param motion: 额外的运动描述。追加在视频段的首帧图不追加——
        首帧图是静态的，写运动反而会画歪。
    :param video_prompt: 完整视频提示词。给了就**原样使用**，不再拼装。
    :param soundscape: 音效描述。``None`` = 按关键词自动派生。
    :param style: 风格底座。``None`` = 不加底座（自定义风格时用）。
    """
    body = core.strip()
    if not body:
        raise ValueError("提示词不能为空")

    # 首帧图：主体 + 宽银幕 + 风格底座（与 plan.shot_prompt 同构）
    image_text = prompts.compose(body, anamorphic=True, style=style)
    image_text = prompts.substitute_pictures(image_text, refs_count)

    if soundscape is None:
        soundscape = derive_soundscape(body)
    soundscape = soundscape.strip()

    if video_prompt:
        video = video_prompt.strip()
    else:
        scene = body
        if motion.strip():
            scene = f"{body}, {motion.strip()}"
        # 视频段也要把 {P1} 占位符换掉——
        # 留着花括号不干净（模型可能把 "{P1}" 当成要画进画面的文字）。
        # plan.py 的手写视频提示词是自洽描述、不含占位符；
        # 这里用同一套 <Picture N> 槽位，和首帧图段保持一致。
        scene = prompts.substitute_pictures(scene, refs_count)
        video = (
            f"integrated_multimodal_description: [Shot {shot_index}] "
            f"{_VIDEO_HEADER} {scene}\n\n"
            f"overall_soundscape: {soundscape}, no music.\n\n"
            "non_diegetic_music: N/A"
        )

    return ClipPrompts(image=image_text, video=video, soundscape=soundscape)


def normalize_audio(
    video_path: Path,
    *,
    target_lufs: float,
    ffmpeg: str | None = None,
) -> float:
    """把片段的音频抬到目标响度，返回实际增益（dB）。

    **为什么 clip 需要这一步**：H3 生成的原生音效电平天生偏低
    （实测空山风声的片段只有 -42 LUFS，直接放几乎听不见）。
    成片流水线有 ``h3 assemble`` 统一做归一化，但 clip 是旁路，不走那一套——
    所以这里复用**同一套** :func:`h3.assemble.plan_audio_gain` 逻辑。

    和 assemble 一样：**只往上抬、抬有限**（每段上限 +20 dB），
    保留模型生成的环境声本身的动态。

    视频流直接 ``-c:v copy``，只重编音频。
    """
    exe = assemble_mod.find_ffmpeg(ffmpeg)
    measured = assemble_mod.measure_loudness(video_path, exe)
    gain = assemble_mod.plan_audio_gain(measured, target_lufs=target_lufs)
    if abs(gain) < 0.1:
        return 0.0

    tmp = video_path.with_suffix(".norm.mp4")
    assemble_mod.run([
        exe, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video_path),
        "-c:v", "copy",
        "-af", f"volume={gain:.2f}dB",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(tmp),
    ])
    tmp.replace(video_path)
    return gain


@dataclass
class ClipResult:
    """一个 clip 的执行结果。"""

    name: str
    image: Path | None = None
    video: Path | None = None
    seconds: float = 0.0
    ok: bool = False
    detail: str = ""
    prompts: ClipPrompts | None = field(default=None, repr=False)
    audio_gain_db: float = 0.0


def run_clip(
    client: ComfyClient,
    settings: Settings,
    *,
    core: str,
    name: str = "clip",
    refs: Sequence[Path] = (),
    frames: int = CLIP_FRAMES,
    seed: int | None = None,
    motion: str = "",
    video_prompt: str | None = None,
    soundscape: str | None = None,
    style: str | None = prompts.STYLE_BIBLE,
    width: int = CLIP_IMAGE_RES[0],
    height: int = CLIP_IMAGE_RES[1],
    steps: int = graphs.VIDEO_SAMPLER["steps"],
    lora_name: str | None = graphs.VIDEO_LORA_8STEP,
    attention: str | None = graphs.VIDEO_SAMPLER["attention"],
    sigma_shift: bool = False,
    skip_image: bool = False,
    dry_run: bool = False,
    normalize_lufs: float = 0.0,
    log=lambda _s: None,
) -> ClipResult:
    """跑一个 clip：首帧图 → 图生视频。

    产物落在 ``work/clip/`` 下：``<name>.png``（首帧）+ ``<name>.mp4``（视频）。

    :param normalize_lufs: 音频目标响度（LUFS）。``0`` = 不处理。
        H3 原生音效电平偏低（实测 -42 LUFS），默认**不开**——
        和 assemble 一样，擅自拉平会抹掉环境声本身的动态。
        想听清楚就显式传一个目标值。
    """
    if (frames - 5) % 17 != 0:
        raise ValueError(
            f"帧数必须落在 17k+5 网格上（5/22/39/56/73...），得到 {frames}"
        )

    started = time.time()
    clips_dir = settings.clips_dir
    clips_dir.mkdir(parents=True, exist_ok=True)

    seed = derive_seed(core) if seed is None else seed

    # 参考图：上传 + 按需降采样
    ref_images = []
    for index, src in enumerate(refs, start=1):
        if not src.exists():
            raise FileNotFoundError(f"参考图不存在: {src}")
        ref_images.append(make_ref(client, src, f"P{index}", settings.ref_max_side))

    texts = compose_clip_prompts(
        core,
        refs_count=len(ref_images),
        motion=motion,
        video_prompt=video_prompt,
        soundscape=soundscape,
        style=style,
    )

    image_path = clips_dir / f"{name}.png"
    video_path = clips_dir / f"{name}.mp4"

    # ---- 第一步：首帧图 ----
    if not skip_image:
        image_graph = graphs.build_image_graph(
            prompt=texts.image,
            width=width,
            height=height,
            seed=seed,
            filename_prefix=f"h3/clip/{name}",
            refs=ref_images,
        )
        if dry_run:
            print("--- 首帧图 API 图 ---")
            print(graphs.graph_summary(image_graph))
        else:
            log(f"  生成首帧图 {name}.png ...")
            try:
                result = run_graph(
                    client=client,
                    settings=settings,
                    job_id=f"clip/{name}/image",
                    graph=image_graph,
                    dest=image_path,
                    log=log,
                    timeout=settings.timeout,
                )
            except ComfyError as exc:
                return ClipResult(name, None, None, time.time() - started, False,
                                  f"首帧图失败: {exc}"[:300], texts)
            if not result.ok:
                return ClipResult(name, None, None, time.time() - started, False,
                                  result.message, texts)
            log(f"  首帧图完成（{result.seconds:.1f}s）")
    elif not image_path.exists():
        return ClipResult(name, None, None, time.time() - started, False,
                          f"--skip-image 但 {image_path} 不存在", texts)

    # ---- 第二步：图生视频 ----
    if dry_run:
        # dry-run 下首帧图并没有真的生成，所以用**占位文件名**建图——
        # 图的结构不依赖这个文件名，只依赖它是个合法的 ComfyUI input 引用。
        uploaded = f"{name}.png"
    else:
        uploaded = client.upload_image(image_path)
    video_graph = graphs.build_video_graph(
        prompt=texts.video,
        width=CLIP_VIDEO_RES[0],
        height=CLIP_VIDEO_RES[1],
        length=frames,
        noise_seed=seed + 1000,
        first_frame=uploaded,
        filename_prefix=f"h3/clip/{name}",
        steps=steps,
        lora_name=lora_name,
        attention=attention,
        sigma_shift=sigma_shift,
    )
    if dry_run:
        print("--- 视频 API 图 ---")
        print(graphs.graph_summary(video_graph))
        return ClipResult(name, image_path if image_path.exists() else None, None,
                          time.time() - started, True, "dry-run", texts)

    log(f"  生成视频 {name}.mp4（{frames} 帧）...")
    try:
        result = run_graph(
            client=client,
            settings=settings,
            job_id=f"clip/{name}/video",
            graph=video_graph,
            dest=video_path,
            log=log,
            timeout=settings.timeout,
        )
    except ComfyError as exc:
        return ClipResult(name, image_path, None, time.time() - started, False,
                          f"视频生成失败: {exc}"[:300], texts)

    # ---- 可选：音频响度归一化 ----
    gain = 0.0
    if normalize_lufs and result.ok:
        try:
            gain = normalize_audio(video_path, target_lufs=normalize_lufs)
            if gain:
                log(f"  音频归一化 +{gain:.1f} dB -> {normalize_lufs} LUFS")
        except assemble_mod.FfmpegError as exc:
            return ClipResult(name, image_path, video_path, time.time() - started,
                              False, f"音频归一化失败: {exc}"[:300], texts, gain)

    return ClipResult(
        name,
        image_path,
        video_path if result.ok else None,
        time.time() - started,
        result.ok,
        result.message,
        texts,
        gain,
    )
