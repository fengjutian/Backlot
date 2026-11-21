"""批量生成调度：把制片计划里的每一项变成一次 ComfyUI 推理。

三个阶段各自独立、可断点续跑：

* ``run_assets`` —— 5 张资产底图
* ``run_shots``  —— 10 张分镜图（自动按计划挂参考图）
* ``run_videos`` —— 10 段带音效视频

**串行执行是硬要求**：8GB 显存上生图模型和视频模型不能同时驻留，
所以任何时候只提交一个 prompt。
"""

from __future__ import annotations

import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

from . import advice as advice_mod
from . import graphs, history as history_mod, manifest, plan, prompts
from . import styles as style_packs
from .client import ComfyClient, ComfyError, image_size
from .config import Settings
from .styles import StylePack

Logger = Callable[[str], None]


def _noop(_: str) -> None:
    pass


@dataclass
class JobResult:
    """单个任务的结果。"""

    id: str
    ok: bool
    seconds: float
    output: Path | None = None
    message: str = ""
    vram_peak_mib: int = 0
    style: str = ""

    def summary(self) -> str:
        mark = "OK " if self.ok else "FAIL"
        out = self.output.name if self.output else "-"
        return f"[{mark}] {self.id:<5} {self.seconds:>7.1f}s  {out:<14} {self.message}".rstrip()


@dataclass
class BatchReport:
    """一批任务的汇总。"""

    title: str
    results: list[JobResult] = field(default_factory=list)

    @property
    def total_seconds(self) -> float:
        return sum(r.seconds for r in self.results)

    @property
    def failed(self) -> list[JobResult]:
        return [r for r in self.results if not r.ok]

    def render(self) -> str:
        lines = [f"=== {self.title} ==="]
        lines.extend(r.summary() for r in self.results)
        done = len(self.results) - len(self.failed)
        lines.append(
            f"--- {done}/{len(self.results)} 成功，总耗时 {self.total_seconds:.1f}s"
            + (f"，失败 {len(self.failed)} 个" if self.failed else "")
        )
        # 失败不该只是一行 FAIL：把「原因 + 下一步」直接印在报告里，
        # 别让人再去翻 30 KB 的排错手册。同类失败只讲一次。
        block = advice_mod.summarize([r.message for r in self.failed])
        if block:
            lines.append(block)
        return "\n".join(lines)


# --------------------------------------------------------------------------
# 提示词组装
# --------------------------------------------------------------------------


def asset_prompt(
    asset: plan.Asset,
    *,
    default_style: StylePack | str | None = prompts.DEFAULT_STYLE_PACK,
) -> str:
    """资产图的最终提示词。

    资产可以自带风格（``asset.style``）；``None`` 时用 ``default_style``
    （项目资产会传项目风格，而不是隐式武侠）。
    """
    if asset.style is None:
        pack = prompts.coerce_style(default_style)
    else:
        pack = prompts.resolve_style_pack(asset.style)
    text = prompts.compose(asset.prompt, anamorphic=asset.anamorphic, style=pack)
    return prompts.substitute_pictures(text, len(asset.refs))


def shot_prompt(
    shot: plan.Shot,
    *,
    style: StylePack | str | None = prompts.DEFAULT_STYLE_PACK,
) -> str:
    """分镜图的最终提示词。"""
    pack = prompts.coerce_style(style)
    text = prompts.compose(shot.prompt, anamorphic=True, style=pack)
    return prompts.substitute_pictures(text, len(shot.refs))


# --------------------------------------------------------------------------
# 公共执行骨架
# --------------------------------------------------------------------------


def _pick(
    items: Sequence[object],
    only: Iterable[str] | None,
    skip: Iterable[str] | None,
    id_getter: Callable[[object], str],
) -> list[object]:
    only_set = {x.strip().upper() for x in only} if only else None
    skip_set = {x.strip().upper() for x in skip} if skip else set()
    out = []
    for item in items:
        ident = id_getter(item).upper()
        if only_set is not None and ident not in only_set:
            continue
        if ident in skip_set:
            continue
        out.append(item)
    return out


def run_graph(
    *,
    client: ComfyClient,
    settings: Settings,
    job_id: str,
    graph: dict,
    dest: Path,
    log: Logger,
    timeout: float,
) -> JobResult:
    """提交一次推理并把产物落到 ``dest``。

    公共执行骨架——:mod:`h3.clip` 的旁路入口也复用它，
    保证「等 ComfyUI 出结果 → 落盘 → 报显存」的逻辑只有一份。
    """
    started = time.time()
    prompt_id = client.queue_prompt(graph)
    log(f"  提交 {job_id} -> prompt_id={prompt_id}")

    entry = client.wait_for(prompt_id, poll=2.0, timeout=timeout)
    elapsed = time.time() - started

    # staging 目录名要**扁平**：job_id 里可能带 "/"（比如 "clip/rooftop/video"），
    # 直接拼进路径会留下多层空目录，rmtree 只删得掉最底下一层。
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", job_id)
    staging = dest.parent / f".staging_{safe_id}"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    saved = client.collect_outputs(entry, staging)
    if not saved:
        shutil.rmtree(staging, ignore_errors=True)
        return JobResult(job_id, False, elapsed, None, "ComfyUI 没有产出任何文件")

    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    shutil.move(str(saved[0]), str(dest))
    shutil.rmtree(staging, ignore_errors=True)

    used, _total = client.vram_snapshot()
    vram_mib = int(used / 1024 / 1024) if used else 0
    return JobResult(job_id, True, elapsed, dest, f"显存 {vram_mib} MiB", vram_mib)


# --------------------------------------------------------------------------
# 阶段一：资产底图
# --------------------------------------------------------------------------


def make_ref(
    client: ComfyClient,
    src: Path,
    label: str,
    max_side: int = 0,
) -> graphs.RefImage:
    """上传一张参考图，并按需算出缩放后的尺寸。

    ``max_side > 0`` 时给参考图挂一个 ``ImageScale`` 节点，把长边压到
    ``max_side``。参考图是按 VAE 潜空间 token 数参与注意力的：一张 4.2MP
    参考图 ≈ 16k token，两张参考图就顶得上整张输出图，在 8GB 卡 + 16GB 内存
    上会把采样拖慢一个数量级。缩参考图是最直接的一刀。
    """
    uploaded = client.upload_image(src)
    if max_side <= 0:
        return graphs.RefImage(uploaded, label=label)
    try:
        width, height = image_size(src)
    except ComfyError:
        return graphs.RefImage(uploaded, label=label)
    new_w, new_h = graphs.scaled_size(width, height, max_side)
    if (new_w, new_h) == (width, height):
        return graphs.RefImage(uploaded, label=label)
    return graphs.RefImage(uploaded, label=label, width=new_w, height=new_h)


# --------------------------------------------------------------------------
# 阶段定义与统一调度
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Stage:
    """一个批处理阶段的全部差异点。

    三个阶段（资产 / 分镜图 / 分镜视频）原先各写了一遍「查断点 → 传参考图 →
    建图 → dry-run → 提交 → 记账」，差异只在提示词、输出目录和图类型。
    把差异抽成这个 dataclass，循环只留一份。
    """

    title: str
    items: Sequence[object]
    id_of: Callable[[object], str]
    dest_of: Callable[[object], Path]
    ref_ids_of: Callable[[object], Sequence[str]]
    #: ``(item, refs, client, dry_run) -> 图``。dry-run 时**不许**上传任何东西。
    build: Callable[[object, Sequence[graphs.RefImage], ComfyClient, bool], dict]
    #: 这个产物的输入指纹。改提示词/种子/参考图内容/模型参数都会让它变。
    key_of: Callable[[object], str]
    record: Callable[[Settings, object, JobResult], None]
    missing_hint: str = ""
    prereq_of: Callable[[object], Path | None] | None = None
    #: 前置文件的叫法（报错文本用）。默认「前置文件」，视频阶段用「分镜图」，
    #: 这样 h3.advice 的「前置产物缺失」规则仍然能命中。
    prereq_label: str = "前置文件"
    #: 本阶段实际生效的风格 id（写进 history）。
    style: str = ""


def _run_stage(
    client: ComfyClient,
    settings: Settings,
    stage: _Stage,
    *,
    resume: bool,
    dry_run: bool,
    ref_max_side: int,
    log: Logger,
    seed_bump: int = 0,
) -> BatchReport:
    """跑一个阶段：断点跳过 → 前置检查 → 参考图 → 建图 → 提交 → 记账。

    「跳过」不再只看文件在不在：比对 :mod:`h3.manifest` 里的输入指纹。
    参数没变才跳；改过就重跑。旧产物没有指纹时按「跳过」处理（不白烧 GPU），
    但会把这件事说出来，并提示用 ``--force``。
    """
    settings.ensure_dirs()
    report = BatchReport(stage.title)
    for item in stage.items:
        ident = stage.id_of(item)
        dest = stage.dest_of(item)
        key = stage.key_of(item)

        if resume and dest.exists() and not dry_run:
            state = manifest.state(dest.parent, dest.name, key)
            if state == manifest.MATCH:
                report.results.append(
                    JobResult(ident, True, 0.0, dest,
                              "已存在且参数一致，跳过", style=stage.style)
                )
                log(f"  {ident} 已存在且参数一致，跳过")
                continue
            if state == manifest.UNKNOWN and not seed_bump:
                report.results.append(
                    JobResult(ident, True, 0.0, dest,
                              "已存在（没有指纹记录），跳过；要重算加 --force",
                              style=stage.style)
                )
                log(f"  {ident} 已存在（没有指纹记录），跳过；要重算加 --force")
                continue
            log(f"  {ident} 参数已变，重跑")

        if stage.prereq_of is not None and not dry_run:
            prereq = stage.prereq_of(item)
            if prereq is not None and not prereq.is_file():
                report.results.append(JobResult(
                    ident, False, 0.0, None,
                    f"{stage.prereq_label} {prereq.name} 不存在",
                    style=stage.style,
                ))
                log(f"  {ident} 缺少{stage.prereq_label} {prereq.name}"
                    f"（{stage.missing_hint}），终止")
                return report

        refs: list[graphs.RefImage] = []
        for ref_id in stage.ref_ids_of(item):
            if dry_run:
                # dry-run 不联网、不上传、也不要求前置产物已存在：
                # 用占位文件名建图即可，图结构只依赖「这里有一张图」。
                refs.append(graphs.RefImage(f"{ref_id}.png", label=ref_id))
                continue
            src = settings.assets_dir / f"{ref_id}.png"
            if not src.is_file():
                report.results.append(
                    JobResult(ident, False, 0.0, None,
                              f"参考图 {ref_id}.png 不存在", style=stage.style)
                )
                log(f"  {ident} 缺少参考图 {ref_id}.png（{stage.missing_hint}），终止")
                return report
            refs.append(make_ref(client, src, ref_id, ref_max_side))

        graph = stage.build(item, refs, client, dry_run)

        if dry_run:
            print(f"--- {ident} ---")
            print(graphs.graph_summary(graph))
            report.results.append(
                JobResult(ident, True, 0.0, None, "dry-run", style=stage.style)
            )
            continue

        try:
            result = run_graph(
                client=client,
                settings=settings,
                job_id=ident,
                graph=graph,
                dest=dest,
                log=log,
                timeout=settings.timeout,
            )
        except ComfyError as exc:
            result = JobResult(ident, False, 0.0, None, str(exc)[:300])
        result.style = stage.style
        if result.ok:
            manifest.mark(dest.parent, dest.name, key)
        stage.record(settings, item, result)
        report.results.append(result)
        log("  " + result.summary())

    return report


def ref_fingerprint(settings: Settings, ref_ids: Iterable[str]) -> list[dict[str, str]]:
    """参考图指纹：按**内容**算，不按文件名。

    接力帧、换过的定妆照都会让下一镜的指纹跟着变——这是想要的行为。
    """
    return [
        {
            "id": ref_id,
            "sha256": manifest.file_digest(settings.assets_dir / f"{ref_id}.png"),
        }
        for ref_id in ref_ids
    ]


def _record_image(stage: str):
    """生成「图片类阶段」的记账函数。"""

    def record(settings: Settings, item: object, result: JobResult) -> None:
        history_mod.record(
            settings, history_mod.KIND_IMAGE, item.id, result.seconds,
            ok=result.ok, width=item.width, height=item.height,
            refs=len(item.refs), vram_mib=result.vram_peak_mib, stage=stage,
            style=result.style,
        )

    return record


def _record_video(settings: Settings, item: object, result: JobResult) -> None:
    history_mod.record(
        settings, history_mod.KIND_VIDEO, item.id, result.seconds,
        ok=result.ok, frames=item.frames,
        width=plan.VIDEO_RES[0], height=plan.VIDEO_RES[1], refs=1,
        vram_mib=result.vram_peak_mib, stage=history_mod.STAGE_VIDEO,
        style=result.style,
    )


# --------------------------------------------------------------------------
# 阶段一：资产底图
# --------------------------------------------------------------------------


def run_assets(
    client: ComfyClient,
    settings: Settings,
    *,
    only: Iterable[str] | None = None,
    skip: Iterable[str] | None = None,
    resume: bool = True,
    seed_bump: int = 0,
    dry_run: bool = False,
    ref_max_side: int = 0,
    assets: Sequence[plan.Asset] | None = None,
    default_style: StylePack | str | None = prompts.DEFAULT_STYLE_PACK,
    log: Logger = _noop,
) -> BatchReport:
    """生成资产底图。

    :param assets: 要生成哪一批资产。``None`` = :data:`h3.plan.ASSETS`
        （《空山剑影》的 A1–A5）。项目自带的定妆照走
        ``h3 project assets <name>``，那里传的是项目自己的资产表。
    :param default_style: 资产自己没写 ``style`` 时继承的风格（项目资产
        应传项目风格，而不是隐式武侠）。
    """
    items = _pick(plan.ASSETS if assets is None else assets,
                  only, skip, lambda a: a.id)
    style_id = style_packs.style_id(prompts.coerce_style(default_style))

    def key_of(asset: plan.Asset) -> str:
        return manifest.fingerprint({
            "stage": history_mod.STAGE_ASSETS,
            "id": asset.id,
            "prompt": asset_prompt(asset, default_style=default_style),
            "style": style_id,
            "width": asset.width,
            "height": asset.height,
            "seed": asset.seed + seed_bump,
            "refs": ref_fingerprint(settings, asset.refs),
        })

    stage = _Stage(
        title="资产底图",
        items=items,
        id_of=lambda asset: asset.id,
        dest_of=lambda asset: settings.assets_dir / f"{asset.id}.png",
        ref_ids_of=lambda asset: asset.refs,
        build=lambda asset, refs, _client, _dry: graphs.build_image_graph(
            prompt=asset_prompt(asset, default_style=default_style),
            width=asset.width,
            height=asset.height,
            seed=asset.seed + seed_bump,
            filename_prefix=f"h3/assets/{asset.id}",
            refs=refs,
        ),
        key_of=key_of,
        record=_record_image(history_mod.STAGE_ASSETS),
        missing_hint="先跑 `h3 gen assets`",
        style=style_id,
    )
    return _run_stage(
        client, settings, stage,
        resume=resume, dry_run=dry_run,
        ref_max_side=ref_max_side, log=log, seed_bump=seed_bump,
    )


# --------------------------------------------------------------------------
# 阶段二：分镜图
# --------------------------------------------------------------------------


def run_shots(
    client: ComfyClient,
    settings: Settings,
    *,
    only: Iterable[str] | None = None,
    skip: Iterable[str] | None = None,
    resume: bool = True,
    seed_bump: int = 0,
    dry_run: bool = False,
    ref_max_side: int = 0,
    log: Logger = _noop,
) -> BatchReport:
    """生成 S01–S09 共 10 张分镜图。"""
    items = _pick(plan.SHOTS, only, skip, lambda s: s.id)

    def key_of(shot: plan.Shot) -> str:
        return manifest.fingerprint({
            "stage": history_mod.STAGE_SHOTS,
            "id": shot.id,
            "prompt": shot_prompt(shot),
            "style": prompts.DEFAULT_STYLE_PACK.id,
            "width": shot.width,
            "height": shot.height,
            "seed": shot.seed + seed_bump,
            "refs": ref_fingerprint(settings, shot.refs),
        })

    stage = _Stage(
        title="分镜图",
        items=items,
        id_of=lambda shot: shot.id,
        dest_of=lambda shot: settings.shots_dir / f"{shot.id}.png",
        ref_ids_of=lambda shot: shot.refs,
        build=lambda shot, refs, _client, _dry: graphs.build_image_graph(
            prompt=shot_prompt(shot),
            width=shot.width,
            height=shot.height,
            seed=shot.seed + seed_bump,
            filename_prefix=f"h3/shots/{shot.id}",
            refs=refs,
        ),
        key_of=key_of,
        record=_record_image(history_mod.STAGE_SHOTS),
        missing_hint="先跑 `h3 gen assets`",
        style=prompts.DEFAULT_STYLE_PACK.id,
    )
    return _run_stage(
        client, settings, stage,
        resume=resume, dry_run=dry_run,
        ref_max_side=ref_max_side, log=log, seed_bump=seed_bump,
    )


# --------------------------------------------------------------------------
# 阶段三：图生视频
# --------------------------------------------------------------------------


def run_videos(
    client: ComfyClient,
    settings: Settings,
    *,
    only: Iterable[str] | None = None,
    skip: Iterable[str] | None = None,
    resume: bool = True,
    seed_bump: int = 0,
    dry_run: bool = False,
    steps: int = graphs.VIDEO_SAMPLER["steps"],
    lora_name: str | None = graphs.VIDEO_LORA_8STEP,
    attention: str | None = graphs.VIDEO_SAMPLER["attention"],
    sigma_shift: bool = False,
    turbo_low_vram: bool = False,
    log: Logger = _noop,
) -> BatchReport:
    """把 10 张分镜图转成 10 段带原生音效的视频。

    :param steps: 采样步数。要和 Turbo LoRA 配套（8 步 LoRA 配 8 步）。
        命令行侧由 ``graphs.VIDEO_LORA_CHOICES`` 自动带出来，不手填。
    :param lora_name: Turbo LoRA 文件名；``None`` = 不挂 LoRA（基座跑 20 步）。
    :param attention: 注意力后端；``None`` = 用 ComfyUI 默认的 pytorch attention。
    :param sigma_shift: 是否显式接 ``MiniMaxH3SigmaShift``。
    :param turbo_low_vram: ``MiniMaxH3TurboLoRA`` 的 ``low_vram`` 开关。
    """
    items = _pick(plan.SHOTS, only, skip, lambda s: s.id)

    def build(
        shot: plan.Shot,
        _refs: Sequence[graphs.RefImage],
        client: ComfyClient,
        dry_run: bool,
    ) -> dict:
        frame = settings.shots_dir / f"{shot.id}.png"
        uploaded = f"{shot.id}.png" if dry_run else client.upload_image(frame)
        return graphs.build_video_graph(
            prompt=shot.video_prompt,
            width=plan.VIDEO_RES[0],
            height=plan.VIDEO_RES[1],
            length=shot.frames,
            noise_seed=shot.video_seed + seed_bump,
            first_frame=uploaded,
            filename_prefix=f"h3/video/{shot.id}",
            steps=steps,
            lora_name=lora_name,
            attention=attention,
            sigma_shift=sigma_shift,
            turbo_low_vram=turbo_low_vram,
        )

    def key_of(shot: plan.Shot) -> str:
        return manifest.fingerprint({
            "stage": history_mod.STAGE_VIDEO,
            "id": shot.id,
            "prompt": shot.video_prompt,
            "width": plan.VIDEO_RES[0],
            "height": plan.VIDEO_RES[1],
            "frames": shot.frames,
            "noise_seed": shot.video_seed + seed_bump,
            "first_frame": manifest.file_digest(settings.shots_dir / f"{shot.id}.png"),
            "steps": steps,
            "lora": lora_name,
            "attention": attention,
            "sigma_shift": sigma_shift,
            "turbo_low_vram": turbo_low_vram,
            "style": prompts.DEFAULT_STYLE_PACK.id,
        })

    stage = _Stage(
        title="分镜视频",
        items=items,
        id_of=lambda shot: shot.id,
        dest_of=lambda shot: settings.videos_dir / f"{shot.id}.mp4",
        ref_ids_of=lambda _shot: (),
        build=build,
        key_of=key_of,
        record=_record_video,
        missing_hint="先跑 `h3 gen shots`",
        prereq_of=lambda shot: settings.shots_dir / f"{shot.id}.png",
        prereq_label="分镜图",
        style=prompts.DEFAULT_STYLE_PACK.id,
    )
    return _run_stage(
        client, settings, stage,
        resume=resume, dry_run=dry_run,
        ref_max_side=0, log=log, seed_bump=seed_bump,
    )
