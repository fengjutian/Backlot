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
解析——这正是原生音效的来源。UI 工作流自己在 ``overall_soundscape`` 里就写了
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
from typing import Callable, Sequence

from . import assemble as assemble_mod
from . import degrade as degrade_mod
from . import graphs, history as history_mod, manifest, prompts, session
from . import styles as style_packs
from .client import ComfyClient, ComfyError
from .config import Settings
from .runner import make_ref, run_graph
from .styles import StylePack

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

#: 视频提示词的固定头部（内置武侠）。真正的值由风格包提供；
#: 这两个别名保留给旧脚本/测试。
_VIDEO_HEADER = prompts.WUXIA_VIDEO_HEADER
VIDEO_HEADER = _VIDEO_HEADER

#: 内置武侠音效规则（旧格式，保留兼容）。
_SOUND_RULES: tuple[tuple[tuple[str, ...], str], ...] = tuple(
    (rule.keys, rule.phrase) for rule in prompts.WUXIA_SOUND_RULES
)

#: 内置武侠兜底音效。
_DEFAULT_SOUND = prompts.WUXIA_DEFAULT_SOUND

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


def derive_soundscape(
    core: str,
    style: "StylePack | str | None" = prompts.DEFAULT_STYLE_PACK,
) -> str:
    """按场景关键词派生 ``overall_soundscape``。

    优先用风格包的 ``sound_rules`` / ``default_sound``；风格包没配就回退
    内置武侠规则，保持旧行为。这里**没有**用 LLM——关键词映射是确定性的。
    """
    pack = prompts.coerce_style(style)
    if pack is not None and pack.sound_rules:
        rules = pack.sound_rules
    elif pack is not None and not pack.builtin and pack.default_sound:
        # 目录式风格包只给了兜底、没给关键词：不要拿武侠规则去污染它。
        rules = ()
    else:
        rules = prompts.WUXIA_SOUND_RULES
    parts = style_packs.sound_phrase(rules, core)
    if not parts:
        default = (
            pack.default_sound if pack is not None and pack.default_sound
            else prompts.WUXIA_DEFAULT_SOUND
        )
        parts.append(default)
    return ", ".join(parts)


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
    style: StylePack | str | None = prompts.DEFAULT_STYLE_PACK,
    shot_index: int = 1,
) -> ClipPrompts:
    """把一句场景描述拼成「首帧图提示词 + 视频提示词」。

    :param core: 场景描述。**不要写否定词**。
    :param refs_count: 参考图数量，用来把 ``{P1}`` 占位符替换成 ``<Picture N>``。
    :param motion: 额外的运动描述。追加在视频段的首帧图不追加——
        首帧图是静态的，写运动反而会画歪。
    :param video_prompt: 完整视频提示词。给了就**原样使用**，不再拼装。
    :param soundscape: 音效描述。``None`` = 按关键词自动派生。
    :param style: 风格包（或兼容的底座正文）。``None`` = 不加底座。
    """
    body = core.strip()
    if not body:
        raise ValueError("提示词不能为空")

    pack = prompts.coerce_style(style)
    anamorphic = pack.anamorphic if pack is not None else True
    style_text = pack.prompt if pack is not None else None

    # 首帧图：主体 + 宽银幕 + 风格底座（与 plan.shot_prompt 同构）
    image_text = prompts.compose(body, anamorphic=anamorphic, style=style_text)
    image_text = prompts.substitute_pictures(image_text, refs_count)

    if soundscape is None:
        soundscape = derive_soundscape(body, pack)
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
        header = (
            pack.video_header if pack is not None and pack.video_header
            else _VIDEO_HEADER
        )
        video = (
            f"integrated_multimodal_description: [Shot {shot_index}] "
            f"{header} {scene}\n\n"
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
    #: 实际生效的帧数。自动降级减过帧时它**小于**调用方传的 ``frames``，
    #: 所以成片时长要以它为准，不能回读参数。
    frames: int = 0
    #: 自动降级用掉的档位（按顺序）。空元组 = 一次都没降。
    degraded: tuple[str, ...] = ()
    #: 本次生效的风格 id（``@none`` / ``wuxia`` / 自定义 id）。
    style: str = ""

    @property
    def duration(self) -> float:
        """成片时长（秒）。降过帧时按实际帧数算。"""
        fps = graphs.VIDEO_SAMPLER.get("fps", 24) or 24
        return round((self.frames or 0) / fps, 3)


def _upload_refs(
    client: ComfyClient,
    refs: Sequence[Path],
    max_side: int,
) -> list:
    """把参考图按给定长边上限上传，返回建图用的 :class:`graphs.RefImage` 列表。

    抽成函数是因为降级阶梯里**每一档都要重传一遍**（缩放值变了）。
    ComfyUI 的 ``/upload/image`` 默认 ``overwrite=true``，同名文件覆盖，不会堆垃圾。
    """
    return [
        make_ref(client, src, f"P{index}", max_side)
        for index, src in enumerate(refs, start=1)
    ]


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
    style: StylePack | str | None = prompts.DEFAULT_STYLE_PACK,
    width: int = CLIP_IMAGE_RES[0],
    height: int = CLIP_IMAGE_RES[1],
    video_res: tuple[int, int] | None = None,
    steps: int = graphs.VIDEO_SAMPLER["steps"],
    lora_name: str | None = graphs.VIDEO_LORA_8STEP,
    attention: str | None = graphs.VIDEO_SAMPLER["attention"],
    sigma_shift: bool = False,
    turbo_low_vram: bool = False,
    skip_image: bool = False,
    last_frame: Path | None = None,
    dry_run: bool = False,
    normalize_lufs: float = 0.0,
    ref_max_side: int | None = None,
    allow_shorter: bool = False,
    degrade: bool = True,
    skip_existing: bool = False,
    guard: bool = False,
    guard_video: bool | None = None,
    image_only: bool = False,
    should_stop: Callable[[], bool] | None = None,
    log=lambda _s: None,
) -> ClipResult:
    """跑一个 clip：首帧图 → 图生视频。

    产物落在 ``work/clip/`` 下：``<name>.png``（首帧）+ ``<name>.mp4``（视频）。

    :param normalize_lufs: 音频目标响度（LUFS）。``0`` = 不处理。
        H3 原生音效电平偏低（实测 -42 LUFS），默认**不开**——
        和 assemble 一样，擅自拉平会抹掉环境声本身的动态。
        想听清楚就显式传一个目标值。
    :param ref_max_side: 参考图长边上限。``None`` = 用 ``settings.ref_max_side``。
    :param allow_shorter: 允许用「减帧数」这一档降级。**默认不允许**——
        减帧会改变成片时长，只有调用方自己掌管时长时（``h3 clip`` / ``h3 story``）
        才该打开；项目模式的时轴是写死的，永远传 ``False``。
    :param degrade: 关掉阶梯降级（测试和排障用）。关掉后显存不足直接失败。
    :param skip_existing: 已有视频且**输入指纹一致**时直接复用，不重烧 GPU。
        ``h3 story`` 用它做断点续跑：8 镜跑到第 7 镜失败，重跑只补最后一镜。
        ``h3 clip`` 默认关着——探索阶段同名覆盖是预期行为。
    :param last_frame: 可选尾帧图。给了就生成「首帧 → 尾帧」的插值视频，
        用来把结尾的表情/构图钉死；单图转视频时留 ``None``。
    :param guard: 每个阶段提交前先等「队列空 + 空闲显存够」，必要时
        ``POST /free`` 卸载模型（:func:`h3.session.ensure_ready`）。
        命令行和网页端默认开；库调用默认关，方便测试和嵌入式使用。
    :param guard_video: 单独控制视频阶段的守卫。``None`` = 跟随 ``guard``。
        两阶段批处理时，同一阶段内连续提交**不该**每次卸模型——那会把
        「省下的切换」又还回去——所以 story 只在每个阶段的第一镜打开它。
    :param image_only: 只出首帧图就返回。``h3 story`` 的两阶段批处理用它
        把 N 张图先跑完、再统一跑视频，减少图像/视频模型的来回切换。
    :param should_stop: 可选回调；返回真时在**下一个阶段边界**停下。
        网页端的「取消任务」用它：`/interrupt` 打断当前采样，这个回调负责
        不再提交后续阶段。
    """
    guard_video = guard if guard_video is None else guard_video
    style_pack = prompts.coerce_style(style)
    style_id = style_packs.style_id(style_pack)
    if (frames - 5) % 17 != 0:
        raise ValueError(
            f"帧数必须落在 17k+5 网格上（5/22/39/56/73...），得到 {frames}"
        )
    video_width, video_height = video_res or CLIP_VIDEO_RES
    for _value, _name in ((video_width, "video_width"), (video_height, "video_height")):
        if _value % 32:
            raise ValueError(f"{_name} 必须是 32 的倍数，得到 {_value}")

    started = time.time()
    clips_dir = settings.clips_dir
    clips_dir.mkdir(parents=True, exist_ok=True)

    if should_stop is not None and should_stop():
        return ClipResult(name=name, ok=False, detail="已取消", style=style_id)

    seed = derive_seed(core) if seed is None else seed
    base_ref_side = settings.ref_max_side if ref_max_side is None else int(ref_max_side)

    # 参考图存在性检查放在**上传之前**：缺文件要早失败，不能等到降级第三档才发现。
    for src in refs:
        if not Path(src).exists():
            raise FileNotFoundError(f"参考图不存在: {src}")
    if last_frame is not None and not Path(last_frame).exists():
        raise FileNotFoundError(f"尾帧图不存在: {last_frame}")

    texts = compose_clip_prompts(
        core,
        refs_count=len(refs),
        motion=motion,
        video_prompt=video_prompt,
        soundscape=soundscape,
        style=style_pack,
    )

    image_path = clips_dir / f"{name}.png"
    video_path = clips_dir / f"{name}.mp4"

    #: 这次产物的输入指纹。参数没变才允许复用（``skip_existing``）。
    key_fields = {
        "kind": "clip",
        "image_prompt": texts.image,
        "video_prompt": texts.video,
        "width": width,
        "height": height,
        "video_res": list(video_res or CLIP_VIDEO_RES),
        "frames": frames,
        "seed": seed,
        "steps": steps,
        "lora": lora_name,
        "attention": attention,
        "sigma_shift": sigma_shift,
        "turbo_low_vram": turbo_low_vram,
        # --skip-image 时视频的输入是磁盘上那张图，它的内容也算输入。
        "image": manifest.file_digest(image_path) if skip_image else "",
        "last_frame": manifest.file_digest(last_frame) if last_frame else "",
        "refs": [(Path(p).name, manifest.file_digest(p)) for p in refs],
    }
    # 默认武侠保持旧 key，避免升级后所有旧 clip 都被判为「参数已变」。
    if style_pack is not None and not style_pack.is_default:
        key_fields["style"] = style_packs.style_id(style_pack)
        key_fields["style_hash"] = style_packs.style_hash(style_pack)
    key = manifest.fingerprint(key_fields)

    if (skip_existing and not dry_run and video_path.is_file()
            and video_path.stat().st_size > 1000):
        state = manifest.state(clips_dir, video_path.name, key)
        if state in (manifest.MATCH, manifest.UNKNOWN):
            detail = (
                "已存在且参数一致，跳过" if state == manifest.MATCH
                else "已存在（没有指纹记录），跳过"
            )
            log(f"  {detail}")
            return ClipResult(
                name=name,
                image=image_path if image_path.is_file() else None,
                video=video_path,
                seconds=0.0,
                ok=True,
                detail=detail,
                prompts=texts,
                frames=frames,
                style=style_id,
            )

    #: 实际生效的参数——降级会改它们。成功时要按**实际值**记进历史，
    #: 否则下次预测会拿降级后的耗时去套原始参数，越预测越乐观。
    used_ref_side = base_ref_side
    used_width, used_height = width, height
    used_frames = frames
    degraded: list[str] = []
    vram_mib = 0

    def _fail(detail: str, *, image: Path | None = None) -> ClipResult:
        """统一的失败出口：把已用掉的降级档位一并带回去。"""
        return ClipResult(
            name=name,
            image=image,
            video=None,
            seconds=time.time() - started,
            ok=False,
            detail=str(detail)[:300],
            prompts=texts,
            frames=used_frames,
            degraded=tuple(degraded),
            style=style_id,
        )

    # ---- 第一步：首帧图 ----
    if should_stop is not None and should_stop():
        return _fail("已取消")
    if not skip_image:
        if guard and not dry_run and not session.ensure_ready(
            client, settings, log=log,
        ):
            return _fail("ComfyUI 未就绪（队列/显存），首帧图没有提交")
        image_steps = (
            degrade_mod.image_ladder(base_ref_side, has_refs=bool(refs))
            if degrade
            else (degrade_mod.Step(0, "原样"),)
        )
        for position, step in enumerate(image_steps):
            if position > 0:
                degraded.append(step.label)
                log(f"  显存不足 → 自动降级（{position}/{len(image_steps) - 1}）：{step.label}")
            if step.ref_max_side is not None:
                used_ref_side = step.ref_max_side
            used_width, used_height = degrade_mod.scale_res(width, height, step.image_scale)

            image_graph = graphs.build_image_graph(
                prompt=texts.image,
                width=used_width,
                height=used_height,
                seed=seed,
                filename_prefix=f"h3/clip/{name}",
                # dry-run **不上传**参考图：本来就不提交，没必要碰 ComfyUI。
                refs=(
                    [graphs.RefImage(f"P{index}.png", label=f"P{index}")
                     for index in range(1, len(refs) + 1)]
                    if dry_run
                    else _upload_refs(client, refs, used_ref_side)
                ),
            )
            if dry_run:
                print("--- 首帧图 API 图 ---")
                print(graphs.graph_summary(image_graph))
                break

            log(f"  生成首帧图 {name}.png ...")
            elapsed = 0.0
            image_ok = False
            detail = ""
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
                elapsed, image_ok, detail = result.seconds, result.ok, result.message
                vram_mib = result.vram_peak_mib
            except ComfyError as exc:
                detail = f"首帧图失败: {exc}"

            if image_ok:
                history_mod.record(
                    settings, history_mod.KIND_IMAGE, f"clip/{name}", elapsed,
                    ok=True, width=used_width, height=used_height,
                    refs=len(refs), vram_mib=vram_mib,
                    stage=history_mod.STAGE_FIRST_FRAME,
                    style=style_id,
                )
                log(f"  首帧图完成（{elapsed:.1f}s）")
                break
            if position == len(image_steps) - 1 or not degrade_mod.is_oom(detail):
                if degrade_mod.is_oom(detail) and len(image_steps) > 1:
                    # 降到底还是不够：把走过的档位摊开，让人知道还能往哪儿退
                    # （换更小的帧数、或换 --ref-max-side 起步）。
                    log(f"  已降到底仍显存不足{degrade_mod.ladder_note(image_steps, kind='首帧图')}")
                # 失败也记一条（ok=false）：用来看失败率，**不**参与耗时估计。
                # 只记最终结果，中间那些降级重试不单独记——
                # 否则历史会被同一镜的多次尝试灌水。
                history_mod.record(
                    settings, history_mod.KIND_IMAGE, f"clip/{name}", 0.0,
                    ok=False, width=used_width, height=used_height,
                    refs=len(refs), vram_mib=vram_mib,
                    stage=history_mod.STAGE_FIRST_FRAME,
                    style=style_id,
                )
                return _fail(detail)
        if image_only:
            log("  只跑第一阶段：首帧图完成")
            return ClipResult(
                name=name,
                image=image_path,
                video=None,
                seconds=time.time() - started,
                ok=True,
                detail="dry-run" if dry_run else "首帧图完成（仅第一阶段）",
                prompts=texts,
                frames=0,
                degraded=tuple(degraded),
                style=style_id,
            )
    elif not image_path.exists() and not dry_run:
        return _fail(f"--skip-image 但 {image_path} 不存在")
    elif image_only:
        return ClipResult(
            name=name,
            image=image_path if image_path.is_file() else None,
            video=None,
            seconds=time.time() - started,
            ok=True,
            detail="跳过首帧图（仅第一阶段）",
            prompts=texts,
            frames=0,
            style=style_id,
        )

    # ---- 第二步：图生视频 ----
    if should_stop is not None and should_stop():
        return _fail("已取消", image=image_path)
    if guard_video and not dry_run and not session.ensure_ready(
        client, settings, log=log,
    ):
        return _fail("ComfyUI 未就绪（队列/显存），视频没有提交", image=image_path)

    if dry_run:
        # dry-run 下首帧图并没有真的生成，所以用**占位文件名**建图——
        # 图的结构不依赖这个文件名，只依赖它是个合法的 ComfyUI input 引用。
        uploaded = f"{name}.png"
        uploaded_last = f"{name}-last.png" if last_frame is not None else None
    else:
        uploaded = client.upload_image(image_path)
        uploaded_last = (
            client.upload_image(Path(last_frame)) if last_frame is not None else None
        )

    video_steps = (
        degrade_mod.video_ladder(frames, allow_shorter=allow_shorter)
        if degrade
        else (degrade_mod.Step(0, "原样"),)
    )
    result = None
    for position, step in enumerate(video_steps):
        if position > 0:
            degraded.append(step.label)
            log(f"  显存不足 → 自动降级（{position}/{len(video_steps) - 1}）：{step.label}")
        used_frames = step.frames or frames
        video_graph = graphs.build_video_graph(
            prompt=texts.video,
            width=video_width,
            height=video_height,
            length=used_frames,
            noise_seed=seed + 1000,
            first_frame=uploaded,
            last_frame=uploaded_last,
            filename_prefix=f"h3/clip/{name}",
            steps=steps,
            lora_name=lora_name,
            attention=attention,
            sigma_shift=sigma_shift,
            turbo_low_vram=turbo_low_vram,
        )
        if dry_run:
            print("--- 视频 API 图 ---")
            print(graphs.graph_summary(video_graph))
            return ClipResult(
                name=name,
                image=image_path if image_path.exists() else None,
                video=None,
                seconds=time.time() - started,
                ok=True,
                detail="dry-run",
                prompts=texts,
                frames=used_frames,
                style=style_id,
            )

        log(f"  生成视频 {name}.mp4（{used_frames} 帧）...")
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
            detail = f"视频生成失败: {exc}"
            # OOM 也可能在**提交**阶段就抛出来（ComfyUI 先分配显存再排队），
            # 这种同样该走下一档，不能直接判死。
            if position < len(video_steps) - 1 and degrade_mod.is_oom(detail):
                continue
            history_mod.record(
                settings, history_mod.KIND_VIDEO, f"clip/{name}", 0.0,
                ok=False, frames=used_frames,
                width=video_width, height=video_height, refs=1,
                stage=history_mod.STAGE_VIDEO,
                style=style_id,
            )
            return _fail(detail, image=image_path)

        if result.ok:
            # 记下**请求参数**的指纹：下次同样的命令可以跳过。
            # 降级过的这一次也记请求参数——同一个命令重跑通常还是同样的显存条件；
            # 想要一次干净的重拍，删掉产物或换个名字即可。
            manifest.mark(clips_dir, video_path.name, key)
            history_mod.record(
                settings, history_mod.KIND_VIDEO, f"clip/{name}", result.seconds,
                ok=True, frames=used_frames,
                width=video_width, height=video_height, refs=1,
                vram_mib=result.vram_peak_mib,
                stage=history_mod.STAGE_VIDEO,
                style=style_id,
            )
            break
        if position == len(video_steps) - 1 or not degrade_mod.is_oom(result.message):
            history_mod.record(
                settings, history_mod.KIND_VIDEO, f"clip/{name}", 0.0,
                ok=False, frames=used_frames,
                width=video_width, height=video_height, refs=1,
                stage=history_mod.STAGE_VIDEO,
                style=style_id,
            )
            return _fail(result.message, image=image_path)

    if result is None or not result.ok:
        return _fail("视频没有生成出来", image=image_path)

    # ---- 可选：音频响度归一化 ----
    gain = 0.0
    if normalize_lufs and result.ok:
        try:
            gain = normalize_audio(video_path, target_lufs=normalize_lufs)
            if gain:
                log(f"  音频归一化 +{gain:.1f} dB -> {normalize_lufs} LUFS")
        except assemble_mod.FfmpegError as exc:
            return _fail(f"音频归一化失败: {exc}", image=image_path)

    return ClipResult(
        name=name,
        image=image_path,
        video=video_path if result.ok else None,
        seconds=time.time() - started,
        ok=result.ok,
        detail=result.message,
        prompts=texts,
        audio_gain_db=gain,
        frames=used_frames,
        degraded=tuple(degraded),
        style=style_id,
    )
