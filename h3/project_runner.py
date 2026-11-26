"""项目运行器：接力式的多镜短片生产。

和 :mod:`h3.runner`（plan 那条线性流水线）的区别是**参考图的来源**：
这里镜 N 的**视频末帧**抽成 PNG，直接当镜 N+1 的唯一参考图。人物长相、
服装、场景布局、灯光色温因此在镜与镜之间天然连贯。

这条链路上踩过的坑全部固化在这里，而不是留在某个临时脚本里：

1. **末帧接力** —— 连续性靠它，不靠多塞几张参考图。
2. **显存守卫** —— 8GB 卡上生图模型和视频模型不能同时驻留，
   而且 ComfyUI 空闲时**不会**主动卸载模型，必须用 ``POST /free`` 逼它卸。
3. **队列清理** —— 客户端被 kill 时它提交的 prompt 会留在 ComfyUI 队列里
   继续采样；两个 prompt 交叠就是显存打爆、CUDA sticky error、
   整个 ComfyUI 进程作废。
4. **失败重试** —— OOM 是随机的（跟 seed 和构图有关），
   重试前要清队列 + 卸显存。
5. **声音分层** —— 每镜自己的环境声和非叙事配乐。
6. **成片响度** —— 12 段原生音轨直连会有音量跳变，
   但要**整体单增益**归一化，不是逐镜拉平（逐镜会抹掉镜间的强弱对比）。
"""

from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from . import assemble as assemble_mod
from . import clip as clip_mod
from . import graphs
from . import manifest
from . import project as project_mod
from . import prompts as prompts_mod
from . import styles as style_packs
from .client import ComfyClient
from .config import Settings
from .styles import StylePack
# 守卫实现住在 h3.session；这里保留同名导入，兼容旧的
# ``project_runner.clear_queue`` / ``wait_ready`` 引用（测试也靠它打桩）。
from .session import (  # noqa: F401
    clear_queue,
    comfy_health,
    comfy_restart,
    free_vram_gib,
    release_vram,
    wait_ready,
)

Logger = Callable[[str], None]

#: 接力帧的存放目录名（相对 work/）
RELAY_DIRNAME = "relay"

#: 成片的目标响度
DEFAULT_TARGET_LUFS = -20.0

#: 单镜最多重启 ComfyUI 几次。
#:
#: 重启不消耗「重试次数」——它是另一层保险：重试治的是**一次**生成失败，
#: 重启治的是**进程本身废了**。两次还救不回来就别折腾了。
MAX_RESTARTS = 2


def _noop(_: str) -> None:
    pass


@dataclass
class ShotResult:
    """一镜的结果。"""

    id: str
    ok: bool
    seconds: float = 0.0
    image: Path | None = None
    video: Path | None = None
    message: str = ""
    #: 这一镜最终成片的帧间差异（``--qa-retry`` 时才量）。
    qa_motion: float | None = None
    #: QA 判定为静帧后自动重拍的次数（0 = 一次过）。
    qa_attempts: int = 0


@dataclass
class ProjectResult:
    """一个项目的运行结果。"""

    name: str
    shots: list[ShotResult] = field(default_factory=list)
    video: Path | None = None
    seconds: float = 0.0
    message: str = ""
    #: 量化验收报告（``--qa`` 时才跑）。类型是 :class:`h3.qa.QaReport`，
    #: 这里用 object 是为了不让「可选依赖」渗进主模块的导入链。
    qa: object | None = None
    #: QA 跑不起来的原因（缺 numpy/Pillow 等）。没跑 QA 时为 None。
    qa_error: str = ""
    #: 是否被 ``should_stop`` 取消（已完成的镜头保留，未拼接）。
    cancelled: bool = False

    @property
    def failed(self) -> list[ShotResult]:
        return [s for s in self.shots if not s.ok]

    @property
    def ok(self) -> bool:
        return bool(self.shots) and not self.failed

    @property
    def qa_ok(self) -> bool | None:
        """``True``/``False`` = 跑了 QA；``None`` = 没跑。"""
        if self.qa is None:
            return None
        return bool(getattr(self.qa, "ok", False))


# --------------------------------------------------------------------------
# 显存与队列守卫
# --------------------------------------------------------------------------
#
# 实现已挪到 :mod:`h3.session`（clip / story / web 也复用同一套）。
# 这里保留同名导入：run_project 直接调用模块级名字，
# 老代码和测试里的 ``project_runner.clear_queue`` / ``wait_ready`` 仍然有效。

# --------------------------------------------------------------------------
# 提示词
# --------------------------------------------------------------------------


def build_video_prompt(
    index: int,
    scene: str,
    sound: str,
    music: str,
    *,
    video_header: str = clip_mod.VIDEO_HEADER,
) -> str:
    """自己拼视频提示词，好让配乐能进去。

    :param video_header: 视频第一行。项目/镜头风格包提供，默认用内置武侠。
    :func:`h3.clip.compose_clip_prompts` 的模板把 ``, no music.`` 和
    ``non_diegetic_music: N/A`` 写死了，而 ``video_prompt=`` 那条路是
    **原样使用**整段、且**跳过** ``prompts.substitute_pictures`` ——
    所以 ``{P1}`` 必须在这里自己换成 ``<Picture 1>``，否则模型会把
    ``{P1}`` 当成要画进画面的文字。
    """
    scene = (scene.replace("{P1}", "<Picture 1>")
                  .replace("{P2}", "<Picture 2>"))
    lines = [
        f"integrated_multimodal_description: [Shot {index}] "
        f"{video_header} {scene}",
    ]
    if sound:
        lines += ["", f"overall_soundscape: {sound}."]
    if music:
        lines += ["", f"non_diegetic_music: {music}."]
    return "\n".join(lines)


def shot_video_prompt(
    shot: project_mod.ProjectShot,
    index: int,
    *,
    style: StylePack | None = None,
    core: str | None = None,
) -> str | None:
    """这一镜的视频提示词。``None`` = 走 clip 的默认模板。

    :param core: 已注入角色 look 的最终 core；``None`` = 用 ``shot.core``。
    """
    if shot.video_prompt:
        return shot.video_prompt
    if not (shot.sound or shot.music):
        return None
    scene_core = shot.core if core is None else core
    scene = f"{scene_core}, {shot.motion}" if shot.motion else scene_core
    header = (
        style.video_header if style is not None and style.video_header
        else clip_mod.VIDEO_HEADER
    )
    return build_video_prompt(index, scene, shot.sound, shot.music,
                              video_header=header)


# --------------------------------------------------------------------------
# 接力帧
# --------------------------------------------------------------------------


def relay_dir(settings: Settings) -> Path:
    path = settings.work_dir / RELAY_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def extract_last_frame(
    ffmpeg: str,
    video: Path,
    dest: Path,
    at: float = -0.08,
) -> Path:
    """把一段视频的某一帧抽成 PNG（默认最后一帧）。

    :param at: 相对结尾的秒数，负数（如 ``-0.6`` = 结尾前 0.6 秒）。
        上一镜末帧主体不对时，可以用 ``ProjectShot.relay_at`` 取早一点的帧。
    """
    offset = float(at)
    if offset >= 0:
        offset = -0.001
    subprocess.run(
        [ffmpeg, "-y", "-sseof", f"{offset:.3f}", "-i", str(video),
         "-frames:v", "1", "-update", "1", str(dest)],
        capture_output=True,
    )
    if not dest.is_file():
        raise RuntimeError(f"抽不出接力帧：{video}")
    return dest


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------


def _expected_refs(shot: project_mod.ProjectShot) -> int:
    """这一镜**按设计**要挂几张参考图（dry-run 不解析真实文件，只数张数）。"""
    return (1 if shot.relays else 0) + len(shot.asset_refs)


def _shot_fingerprint(
    settings: Settings,
    all_shots: list[project_mod.ProjectShot],
    shot_index: int,
    prefix: str,
    shot: project_mod.ProjectShot,
    style: StylePack | None,
    seed: int,
    *,
    motion: str | None = None,
    core: str | None = None,
    ref_max_side: int | None = None,
) -> str:
    """这一镜产物的输入指纹。

    接力帧按**内容**参与哈希：上一镜重拍之后末帧变了，这一镜就该重跑。
    ``motion`` / ``core`` 用于 QA 重拍或角色注入后的最终指纹。
    """
    ref_paths: list[Path] = []
    if shot.relays and shot_index > 0:
        ref_paths.append(
            settings.work_dir / RELAY_DIRNAME
            / f"{prefix}-{all_shots[shot_index - 1].id}-last.png"
        )
    ref_paths += [settings.assets_dir / f"{ref_id}.png" for ref_id in shot.asset_refs]

    key_fields = {
        "kind": "project-shot",
        "core": shot.core if core is None else core,
        "motion": shot.motion if motion is None else motion,
        "sound": shot.sound,
        "music": shot.music,
        "video_prompt": shot_video_prompt(
            shot, shot_index + 1, style=style, core=core,
        ),
        "width": shot.width,
        "height": shot.height,
        "frames": shot.frames,
        "seed": seed,
        # 保留旧 key 的底座文本（默认武侠 = STYLE_BIBLE），避免升级后全部重跑。
        "style": style.prompt if style is not None else "",
        "refs": [(path.name, manifest.file_digest(path)) for path in ref_paths],
        "lora": graphs.VIDEO_LORA_8STEP,
        "steps": graphs.VIDEO_SAMPLER["steps"],
        # 参考图缩放会改变条件序列长度，也改变画面，必须参与指纹。
        "ref_max_side": (
            settings.ref_max_side if ref_max_side is None else ref_max_side
        ),
        # 项目模式永远不许减帧，指纹里写死，避免以后改了默认值还以为能复用。
        "allow_shorter": False,
    }
    if style is not None and not style.is_default:
        key_fields["style_hash"] = style_packs.style_hash(style)
    return manifest.fingerprint(key_fields)


def run_project(
    client: ComfyClient,
    settings: Settings,
    project: project_mod.Project,
    *,
    start: int = 1,
    limit: int = 0,
    out_name: str | None = None,
    retries: int = 3,
    dry_run: bool = False,
    assemble: bool = True,
    restart_each_shot: bool = False,
    qa: bool = False,
    only: Sequence[str] | None = None,
    skip: Sequence[str] | None = None,
    force: bool = False,
    draft: bool = False,
    qa_retry: int = 0,
    seed_bump: int = 0,
    should_stop: Callable[[], bool] | None = None,
    on_shot: Callable[[ShotResult], None] | None = None,
    log: Logger = _noop,
) -> ProjectResult:
    """跑一个项目：逐镜接力出片 → 拼接 → 响度归一化。

    :param start: 从第几镜开始（1 起）。用来断点续跑；越界直接报错。
    :param limit: 最多跑几镜（在 ``--only/--skip`` 筛选之后）。``0`` = 全部。
    :param only: 只跑这些镜 id（``S03,S05``）；``None`` = 不筛选。
    :param skip: 跳过这些镜 id。
    :param force: 已有产物也重跑（改了提示词/想要返工时用）。
        默认会比对 :mod:`h3.manifest` 里的输入指纹：参数没变才跳过。
    :param draft: **草稿模式**。接力镜头不再生成首帧图，直接把上一镜末帧
        当首帧（``skip_image``），产物统一带 ``-draft`` 后缀，不会覆盖正式成片。
        8GB 卡上首帧图占单镜耗时约 3/4，草稿能把 12 镜从 ~1.7h 压到半小时级；
        代价是构图/表演控制变弱，定稿用 ``--only`` 重跑选中的镜头即可。
    :param qa_retry: 每镜视频生成后量一次帧间差异；判定为静帧（< 2.0）时
        自动换 seed 重拍，最多重拍 N 次。需要 ``numpy`` + ``Pillow``，
        缺依赖时只提示一次并跳过，不影响出片。``expected_motion="still"``
        的镜头只量不重拍。
    :param seed_bump: 所有镜头的 seed 统一偏移（用于换构图/换一版）。
        参与指纹，所以会触发重跑。
    :param should_stop: 可选回调；返回真时在**镜头边界**停下（网页端取消用）。
        已经落盘的镜头保留，不再拼接。
    :param on_shot: 每镜结束（成功/失败/跳过）时回调一次，网页端用它更新卡片。
    :param out_name: 成片文件名，默认 ``<项目名>.mp4``。
    :param retries: 单镜最多尝试几次（含第一次）。
    :param dry_run: 只打印每镜的提示词/API 图，不提交、不联网。
    :param assemble: 是否拼接成片并做响度归一化。
    :param restart_each_shot: **每镜之前重启一次 ComfyUI**。

        8GB 卡上实测：**一个新 ComfyUI 实例的第一张图能成，之后就会 OOM**
        （``Currently allocated 6.13 GiB / Requested 5.64 GiB / Free: 0 bytes``）。
        那个 5.64 GiB 的申请是文本编码器（14.9 GiB staged）的一次大块连续分配，
        跑过一轮之后 CUDA 分配器的池子就再也凑不出这么一块连续空间了 ——
        表现是分配器无限「trim 池子再试」，HTTP 线程被拖住，队列永远不空。

        重启进程是唯一可靠的办法：代价是每镜多约 45 秒，换来每镜都稳。
        跑得顺（显存够大的机器）就不用开这个开关。
    :param qa: 成片后跑量化验收（静帧级镜头 / 跨镜色调漂移）。需要
        ``numpy`` + ``Pillow``；缺依赖时只记一条 ``qa_error``，不影响出片。
    """
    started = time.time()
    settings.ensure_dirs()
    result = ProjectResult(name=project.name)
    qa_retry = max(0, int(qa_retry))

    def push(shot_result: ShotResult) -> None:
        result.shots.append(shot_result)
        if on_shot is not None:
            on_shot(shot_result)

    all_shots = list(project.shots)
    if start < 1:
        raise ValueError(f"--from 必须从 1 开始，得到 {start}")
    if start > len(all_shots):
        raise ValueError(
            f"--from {start} 超出镜头数：项目「{project.name}」只有 {len(all_shots)} 镜"
        )

    only_set = {x.strip().upper() for x in only} if only else None
    skip_set = {x.strip().upper() for x in skip} if skip else set()
    selected = [
        index for index, shot in enumerate(all_shots)
        if (only_set is None or shot.id.upper() in only_set)
        and shot.id.upper() not in skip_set
    ]
    indices = [index for index in selected if index >= start - 1]
    if limit:
        indices = indices[:limit]
    if not indices:
        raise ValueError("筛选后没有可跑的镜头（检查 --from / --only / --skip）")

    #: 这次是否覆盖了**整条片子**。只有覆盖全片才允许拼接成片：
    #: 分段跑（``--from`` / ``--limit`` / ``--only``）拼出来的是一条残片，
    #: 而目标文件名和成片是同一个（``work/clip/<项目名>.mp4``），
    #: 会把上次的成片直接覆盖掉。拼不拼不是「顺便」的小事，是数据安全
    #: 问题，所以判定放在这里、只认全片。
    full_run = indices == list(range(len(all_shots)))

    ffmpeg = assemble_mod.find_ffmpeg(None)
    relay = relay_dir(settings)
    prefix = out_name.split(".")[0] if out_name else project.name

    # 项目级风格：``None`` = 默认武侠；``@none`` = 明确不加；其他 = 风格包。
    if project.style is None:
        project_style: StylePack | None = prompts_mod.DEFAULT_STYLE_PACK
    else:
        project_style = prompts_mod.resolve_style_pack(project.style)
    prefix = style_packs.with_style_suffix(
        prefix, project_style, explicit=project.style is not None,
    )
    # 配方锁：pinned 镜头只校验、不重算。锁文件在 work/clip/<项目>.recipe.json。
    from . import recipe as recipe_mod  # 延迟导入，避免模块循环
    from . import seeds as seeds_mod
    recipe = recipe_mod.load_recipe(settings, project.name)
    pinned = recipe_mod.pinned_shots(settings, project.name)
    seed_overrides = seeds_mod.load_seeds(settings, project.name)
    #: 正式产物的前缀。草稿模式借用正式接力帧时要用它去找文件。
    base_prefix = prefix
    if draft:
        prefix = f"{prefix}-draft"
        log("  草稿模式：接力镜头跳过首帧图，产物带 -draft 后缀")

    log(f"=== 项目「{project.title}」{len(indices)}/{len(all_shots)} 镜，"
        f"{project.total_frames} 帧 / {project.duration:.2f}s ===")
    if project.style is None:
        log("  风格底座：默认")
    elif project_style is None:
        log("  风格底座：无")
    else:
        log(f"  风格底座：{project_mod.style_label(project.style)}")

    if not dry_run:
        stale = clear_queue(client)
        if stale:
            log(f"  清掉队列里 {stale} 个残留 prompt")

    chain_broken = False
    for slot, shot_index in enumerate(indices, start=1):
        shot = all_shots[shot_index]
        # index 是项目里的**绝对**镜号（从 1 起），接力帧按它取上一镜。
        index = shot_index + 1
        label = f"{prefix}-{shot.id}"
        log(f"\n=== 镜 {slot}/{len(indices)}  {label} · {shot.title} ===")
        if should_stop is not None and should_stop():
            log("  已取消：停止提交后续镜头，已完成的保留")
            result.cancelled = True
            break

        # ---- 风格底座 ----
        # ``None`` 是**合法值**：``@none`` 表示这一镜不加底座。
        # run_clip 的约定就是 ``style=None`` = 不加底座。
        if shot.style:
            style = prompts_mod.resolve_style_pack(shot.style)
        else:
            style = project_style
        # 角色圣经注入：把声明角色的 look 逐字拼进 core（已存在则不重复）。
        core = project_mod.shot_core(project, shot)
        # 参考图缩放：镜头可以单独覆盖（挂锚点图时压小，避免两张 2048）。
        ref_side = (
            shot.ref_max_side if shot.ref_max_side is not None
            else settings.ref_max_side
        )

        video_path = settings.clips_dir / f"{label}.mp4"
        image_path = settings.clips_dir / f"{label}.png"

        # ---- pinned take：只校验产物 SHA，绝不重新生成 ----
        if not dry_run and recipe is not None and shot.id in pinned:
            current = recipe_mod.shot_entry(project, shot, settings, prefix)
            problems = recipe_mod.verify_shot(
                shot.id, current, recipe.get("shots", {}).get(shot.id),
            )
            if problems:
                detail = "pinned 校验失败：" + "；".join(problems)
                log(f"    {detail}")
                push(ShotResult(shot.id, False, 0.0, image_path, video_path,
                                detail))
                continue
            log("    pinned：产物 SHA 一致，跳过生成")
            push(ShotResult(shot.id, True, 0.0, image_path, video_path,
                            "pinned"))
            _pull_relay(ffmpeg, relay, prefix, shot, video_path, log)
            continue

        # ---- dry-run：不联网、也不看产物，只把提示词摊开 ----
        # 参考图可能还没生成（接力帧要跑完上一镜才有），所以这里只数张数、
        # 不去解析真实文件——否则离线 dry-run 会在第二镜就报「参考图缺失」。
        if dry_run:
            texts = clip_mod.compose_clip_prompts(
                core,
                refs_count=_expected_refs(shot),
                motion=shot.motion,
                video_prompt=shot_video_prompt(shot, index, style=style, core=core),
                soundscape=shot.sound or None,
                style=style,
            )
            log(f"--- 首帧图提示词 ---\n{texts.image}\n--- 视频提示词 ---\n{texts.video}")
            push(ShotResult(shot.id, True, 0.0, image_path, video_path,
                                           "dry-run"))
            continue

        seed = (
            shot.seed if shot.seed is not None
            else seed_overrides.get(shot.id, clip_mod.derive_seed(core))
        )
        if seed_bump:
            seed = (seed + int(seed_bump)) % (2**31 - 1)
        key = _shot_fingerprint(settings, all_shots, shot_index, prefix,
                                shot, style, seed, core=core,
                                ref_max_side=ref_side)

        # ---- 已有产物：比指纹，不只看文件在不在 ----
        if not force and video_path.is_file() and video_path.stat().st_size > 1000:
            state = manifest.state(settings.clips_dir, video_path.name, key)
            if state in (manifest.MATCH, manifest.UNKNOWN):
                detail = (
                    "已存在且参数一致，跳过" if state == manifest.MATCH
                    else "已存在（没有指纹记录），跳过；要重算加 --force"
                )
                log(f"    {detail}")
                push(ShotResult(shot.id, True, 0.0, image_path, video_path,
                                               detail))
                _pull_relay(ffmpeg, relay, prefix, shot, video_path, log)
                continue
            log("    参数已变，重跑")

        # ---- 参考图：接力帧 / 资产 ----
        refs: list[Path] = []
        broken = False
        relay_source: Path | None = None
        if shot.relays:
            if shot_index == 0:
                log("    第一镜却要接力，没有上一镜可接")
                broken = True
            else:
                prev = relay / f"{prefix}-{all_shots[shot_index - 1].id}-last.png"
                if draft and not prev.is_file():
                    # 草稿可能从中间开跑（--from / --only）：正式跑留下的接力帧
                    # 同样是「上一镜的末帧」，借来用比重新生成首帧图便宜得多。
                    official = relay / f"{base_prefix}-{all_shots[shot_index - 1].id}-last.png"
                    if official.is_file():
                        prev = official
                        log("    草稿：借用正式接力的末帧")
                if prev.is_file():
                    refs.append(prev)
                    relay_source = prev
                    if chain_broken:
                        log("    注意：之前有镜失败，这一镜是从头起的，不是接续")
                        chain_broken = False
                else:
                    fallback = _first_asset(project, shot, settings)
                    if fallback is None:
                        log(f"    接力帧缺失且没有可用的资产参考：{prev.name}")
                        broken = True
                    else:
                        log(f"    接力帧缺失，改用资产参考 {fallback.name}")
                        refs.append(fallback)
                        chain_broken = True
        for ref_id in shot.asset_refs:
            src = settings.assets_dir / f"{ref_id}.png"
            if not src.is_file():
                log(f"    参考资产缺失：{src}")
                broken = True
                break
            refs.append(src)
        if broken:
            push(ShotResult(shot.id, False, message="参考图缺失"))
            chain_broken = True
            continue

        # ---- 渲染（带重试）----
        # 每镜**之前**都要等 ComfyUI 就绪：上一镜跑完，生图模型还驻留着，
        # 直接提交下一镜的生图就会在 6.13 GiB 之上再要 5.64 GiB → OOM。
        if restart_each_shot:
            log("    重启 ComfyUI（每镜一次）")
            if not comfy_restart(settings, log=log):
                log("    重启失败，中止")
                push(ShotResult(shot.id, False, message="ComfyUI 重启失败"))
                chain_broken = True
                continue
        # ---- 草稿：跳过首帧图，直接把上一镜末帧当首帧 ----
        skip_image = False
        if draft and relay_source is not None:
            image_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(relay_source, image_path)
            skip_image = True
            log("    草稿：复用上一镜末帧作首帧，跳过首帧图")

        clip_result = None
        best_result = None
        best_seed = seed
        best_motion = shot.motion
        current_seed = seed
        current_motion = shot.motion
        qa_attempts = 0
        qa_motion: float | None = None
        shot_started = time.time()
        # 外层管「QA 静帧重拍」，内层管「OOM / 服务没就绪重试」。
        while True:
            attempt = 1
            restarts = 0
            max_attempts = max(1, retries)
            max_restarts = MAX_RESTARTS
            while attempt <= max_attempts:
                if attempt > 1:
                    log(f"    重试 {attempt}/{max_attempts}")
                    clear_queue(client)
                    release_vram(client)
                    # OOM 之后 ComfyUI 的显存分配器要时间把碎片还给驱动，
                    # 睡太短下一次还是同一片残局 —— 10 秒是实测过的下限。
                    time.sleep(10)
                if not wait_ready(client, log=log):
                    # ComfyUI 彻底不响应了：卡在 CUDA 分配器里出不来，
                    # 或者 sticky error 把 CUDA 上下文废了。
                    # 这两种情况**重试 prompt 毫无意义** —— 只能换进程。
                    if restarts >= max_restarts:
                        log("    ComfyUI 一直没就绪，重启次数用完，中止")
                        break
                    restarts += 1
                    log(f"    ComfyUI 不响应，重启进程（第 {restarts}/{max_restarts} 次）")
                    if not comfy_restart(settings, log=log):
                        log("    重启失败，中止")
                        break
                    # 重启不消耗重试次数
                    continue
                try:
                    clip_result = clip_mod.run_clip(
                        client,
                        settings,
                        core=core,
                        name=label,
                        refs=refs,
                        frames=shot.frames,
                        seed=current_seed,
                        motion=current_motion,
                        video_prompt=shot_video_prompt(shot, index, style=style, core=core),
                        soundscape=shot.sound or None,
                        style=style,
                        width=shot.width,
                        height=shot.height,
                        video_res=shot.video_res,
                        ref_max_side=ref_side,
                        skip_image=skip_image,
                        # 项目模式**永远**不许减帧：时轴是写死的（docs/03 的卡秒剧本），
                        # 悄悄缩短一镜会让整条片子的卡点全错。
                        # 显存不足时只能压参考图/降首帧图分辨率，最后仍然失败就如实报错。
                        allow_shorter=False,
                        should_stop=should_stop,
                        log=log,
                    )
                except Exception as exc:  # noqa: BLE001
                    log(f"    异常：{exc}")
                    clip_result = None
                if clip_result is not None and clip_result.ok:
                    break
                detail = clip_result.detail if clip_result is not None else "异常"
                log(f"    失败：{detail}")
                attempt += 1

            if clip_result is not None and clip_result.ok:
                best_result = clip_result
                best_seed = current_seed
                best_motion = current_motion
            if clip_result is None or not clip_result.ok:
                if best_result is not None:
                    # QA 重拍失败不该把上一版好片也丢掉。
                    log("    QA 重拍失败，保留上一版")
                    clip_result = best_result
                    current_seed = best_seed
                    current_motion = best_motion
                break
            if qa_retry <= 0:
                break

            from . import qa as qa_mod

            motion_value = _measure_shot_motion(ffmpeg, clip_result.video, settings, log)
            if motion_value is None:
                break
            qa_motion = motion_value
            if shot.expected_motion == "still":
                log(f"    本镜标记为有意静止（帧间差异 {motion_value:.2f}），"
                    "不做静帧重拍")
                break
            if motion_value >= qa_mod.STILL_THRESHOLD:
                break
            if qa_attempts >= qa_retry:
                log(f"    QA：重拍 {qa_attempts} 次后仍是静帧级"
                    f"（帧间差异 {motion_value:.2f}），先收下这一版")
                break
            qa_attempts += 1
            current_seed = seed + qa_attempts * 101
            current_motion = _stronger_motion(shot.motion)
            log(f"    QA：帧间差异 {motion_value:.2f} < {qa_mod.STILL_THRESHOLD:.1f}，"
                f"自动重拍 {qa_attempts}/{qa_retry}（seed+{qa_attempts * 101}）")

        if clip_result is None or not clip_result.ok:
            push(
                ShotResult(shot.id, False, time.time() - shot_started,
                           message="渲染失败" if clip_result is None
                           else clip_result.detail[:300])
            )
            chain_broken = True
            continue

        if draft:
            detail = "草稿（跳过首帧图）" if skip_image else "草稿（首镜）"
        else:
            detail = "ok"
        if qa_attempts:
            detail = f"QA 重拍 {qa_attempts} 次（帧间差异 {qa_motion:.2f}）"
        push(
            ShotResult(shot.id, True, time.time() - shot_started,
                       clip_result.image, clip_result.video, detail,
                       qa_motion=qa_motion, qa_attempts=qa_attempts)
        )
        # 记下输入指纹：下次参数没变就跳过，变了就重跑。
        # QA 重拍会换 seed/motion，所以指纹按**最终生效**的那组记。
        final_key = _shot_fingerprint(
            settings, all_shots, shot_index, prefix, shot, style,
            best_seed, motion=best_motion, core=core,
            ref_max_side=ref_side,
        )
        manifest.mark(settings.clips_dir, video_path.name, final_key)
        _pull_relay(ffmpeg, relay, prefix, shot, clip_result.video, log)

    # ---- 拼接 ----
    if should_stop is not None and should_stop():
        result.cancelled = True
    if result.cancelled and assemble and not dry_run:
        log("  任务已取消：不拼接成片（已完成的片段保留在 work/clip/）")
    if assemble and not dry_run and not full_run and not result.cancelled:
        # 护栏：分段跑只出片段，**不碰**成片。以前这里会拿本次窗口内的几镜
        # 拼到 ``<prefix>.mp4``，而那个名字正是全片的成片名——
        # 一次 ``--from 5 --limit 4`` 就能把 12 镜成片覆盖成 4 镜残片，
        # 且命令本身还会打印「成片：…」，看起来像成功。
        log(
            f"  分段跑（{len(indices)}/{len(all_shots)} 镜），不拼接成片；"
            "跑完剩余镜头后再做一次不带 --from/--limit 的全量跑即可拼成片"
        )
    if assemble and not dry_run and full_run and not result.cancelled:
        vids = [s.video for s in result.shots if s.ok and s.video]
        # 产物可能在跑的过程中被外部删掉（手滑清理、别的会话清理、
        # 磁盘工具误伤）。这时候直接交给 ffmpeg 只会得到一句
        # "Impossible to open '...'"，看不出是哪一镜出的问题。
        missing = [v for v in vids if not Path(v).is_file()]
        if missing:
            for v in missing:
                log(f"  产物不见了，跳过拼接：{Path(v).name}")
            vids = [v for v in vids if Path(v).is_file()]
        if len(vids) == len(indices):
            out = settings.clips_dir / f"{prefix}.mp4"
            from . import storyboard  # 延迟导入，避免循环依赖
            storyboard.concat_scenes(vids, out, log=log)
            if project.target_lufs:
                before = assemble_mod.measure_loudness(out, ffmpeg)
                gain = clip_mod.normalize_audio(out, target_lufs=project.target_lufs,
                                                ffmpeg=ffmpeg)
                after = assemble_mod.measure_loudness(out, ffmpeg)
                log(f"  响度 {before} -> {after} LUFS（增益 {gain:+.2f} dB）")
            result.video = out
            log(f"  成片：{out}")
            if qa:
                from . import qa as qa_mod

                try:
                    report = qa_mod.evaluate(
                        vids,
                        labels=[s.id for s in result.shots if s.ok and s.video],
                        ffmpeg=ffmpeg,
                        out_dir=settings.work_dir / "qa",
                        sheet_name=f"{prefix}-qa.png",
                        still_ids=[
                            s.id for s in project.shots
                            if s.expected_motion == "still"
                        ],
                    )
                except qa_mod.QaDependencyError as exc:
                    result.qa_error = str(exc)
                    log(f"  QA 跳过：{exc}")
                else:
                    result.qa = report
                    log(f"  QA：{report.summary()}")
                    for problem in report.problems:
                        log(f"    ! {problem}")
        else:
            log(f"  有镜失败（{len(vids)}/{len(indices)}），不成片")

    result.seconds = time.time() - started
    return result


def _measure_shot_motion(
    ffmpeg: str,
    video: Path,
    settings: Settings,
    log: Logger,
) -> float | None:
    """量一镜的帧间差异；缺依赖/量不出来时返回 ``None``（只提示一次）。"""
    from . import qa as qa_mod

    try:
        metrics = qa_mod.measure_video(ffmpeg, Path(video), settings.work_dir)
    except qa_mod.QaDependencyError as exc:
        log(f"    QA 跳过：{exc}")
        return None
    except Exception as exc:  # noqa: BLE001 - 量不出来不该毁掉已出的片
        log(f"    QA 测量失败：{exc}")
        return None
    return None if metrics is None else metrics.motion


def _stronger_motion(motion: str) -> str:
    """静帧重拍时把运动描述加强一档（确定性，不调 LLM）。"""
    base = motion.strip().rstrip(".,;")
    extra = "a clear continuous movement of the subject and the camera"
    return f"{base}, {extra}" if base else extra


def _first_asset(project: project_mod.Project, shot: project_mod.ProjectShot,
                 settings: Settings) -> Path | None:
    """接力断了时的兜底：项目声明的资产，或镜头自己声明的资产。"""
    candidates = list(shot.asset_refs) or list(project.asset_refs)
    for ref_id in candidates:
        src = settings.assets_dir / f"{ref_id}.png"
        if src.is_file():
            return src
    return None


def _pull_relay(ffmpeg: str, relay: Path, prefix: str,
                shot: project_mod.ProjectShot, video: Path,
                log: Logger) -> None:
    """抽末帧，作为下一镜的接力源。"""
    try:
        dest = relay / f"{prefix}-{shot.id}-last.png"
        extract_last_frame(ffmpeg, video, dest, at=shot.relay_at)
        log(f"    接力帧 -> {dest.name}（结尾前 {abs(shot.relay_at):.2f}s）")
    except Exception as exc:  # noqa: BLE001
        log(f"    抽末帧失败：{exc}")
