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
from . import graphs, history as history_mod, plan, prompts
from .client import ComfyClient, ComfyError, image_size
from .config import Settings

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


def asset_prompt(asset: plan.Asset) -> str:
    """资产图的最终提示词。

    资产可以自带风格底座（换题材时定妆照要和成片同调子）。
    ``asset.style`` 为 ``None`` 时用默认底座。
    """
    style = (prompts.STYLE_BIBLE if asset.style is None
             else prompts.resolve_style(asset.style))
    text = prompts.compose(asset.prompt, anamorphic=asset.anamorphic, style=style)
    return prompts.substitute_pictures(text, len(asset.refs))


def shot_prompt(shot: plan.Shot) -> str:
    """分镜图的最终提示词。"""
    text = prompts.compose(shot.prompt, anamorphic=True)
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
    log: Logger = _noop,
) -> BatchReport:
    """生成资产底图。

    :param assets: 要生成哪一批资产。``None`` = :data:`h3.plan.ASSETS`
        （《空山剑影》的 A1–A5）。项目自带的定妆照走
        ``h3 project assets <name>``，那里传的是项目自己的资产表。
    """
    settings.ensure_dirs()
    report = BatchReport("资产底图")
    items = _pick(plan.ASSETS if assets is None else assets,
                  only, skip, lambda a: a.id)

    for asset in items:
        dest = settings.assets_dir / f"{asset.id}.png"
        if resume and dest.exists():
            report.results.append(JobResult(asset.id, True, 0.0, dest, "已存在，跳过"))
            log(f"  {asset.id} 已存在，跳过")
            continue

        refs = []
        for ref_id in asset.refs:
            src = settings.assets_dir / f"{ref_id}.png"
            if not src.exists():
                report.results.append(
                    JobResult(asset.id, False, 0.0, None, f"参考图 {ref_id}.png 不存在")
                )
                log(f"  {asset.id} 缺少参考图 {ref_id}.png，终止")
                return report
            refs.append(make_ref(client, src, ref_id, ref_max_side))

        text = asset_prompt(asset)
        graph = graphs.build_image_graph(
            prompt=text,
            width=asset.width,
            height=asset.height,
            seed=asset.seed + seed_bump,
            filename_prefix=f"h3/assets/{asset.id}",
            refs=refs,
        )

        if dry_run:
            print(f"--- {asset.id} ---")
            print(graphs.graph_summary(graph))
            report.results.append(JobResult(asset.id, True, 0.0, None, "dry-run"))
            continue

        try:
            result = run_graph(
                client=client,
                settings=settings,
                job_id=asset.id,
                graph=graph,
                dest=dest,
                log=log,
                timeout=settings.timeout,
            )
        except ComfyError as exc:
            result = JobResult(asset.id, False, 0.0, None, str(exc)[:300])
        history_mod.record(
            settings, history_mod.KIND_IMAGE, asset.id, result.seconds,
            ok=result.ok, width=asset.width, height=asset.height,
            refs=len(asset.refs), vram_mib=result.vram_peak_mib,
        )
        report.results.append(result)
        log("  " + result.summary())

    return report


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
    settings.ensure_dirs()
    report = BatchReport("分镜图")
    items = _pick(plan.SHOTS, only, skip, lambda s: s.id)

    for shot in items:
        dest = settings.shots_dir / f"{shot.id}.png"
        if resume and dest.exists():
            report.results.append(JobResult(shot.id, True, 0.0, dest, "已存在，跳过"))
            log(f"  {shot.id} 已存在，跳过")
            continue

        refs = []
        for ref_id in shot.refs:
            src = settings.assets_dir / f"{ref_id}.png"
            if not src.exists():
                report.results.append(
                    JobResult(shot.id, False, 0.0, None, f"参考图 {ref_id}.png 不存在")
                )
                log(f"  {shot.id} 缺少参考图 {ref_id}.png（先跑 `h3 gen assets`），终止")
                return report
            refs.append(make_ref(client, src, ref_id, ref_max_side))

        text = shot_prompt(shot)
        graph = graphs.build_image_graph(
            prompt=text,
            width=shot.width,
            height=shot.height,
            seed=shot.seed + seed_bump,
            filename_prefix=f"h3/shots/{shot.id}",
            refs=refs,
        )

        if dry_run:
            print(f"--- {shot.id} ---")
            print(graphs.graph_summary(graph))
            report.results.append(JobResult(shot.id, True, 0.0, None, "dry-run"))
            continue

        try:
            result = run_graph(
                client=client,
                settings=settings,
                job_id=shot.id,
                graph=graph,
                dest=dest,
                log=log,
                timeout=settings.timeout,
            )
        except ComfyError as exc:
            result = JobResult(shot.id, False, 0.0, None, str(exc)[:300])
        history_mod.record(
            settings, history_mod.KIND_IMAGE, shot.id, result.seconds,
            ok=result.ok, width=shot.width, height=shot.height,
            refs=len(shot.refs), vram_mib=result.vram_peak_mib,
        )
        report.results.append(result)
        log("  " + result.summary())

    return report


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
    log: Logger = _noop,
) -> BatchReport:
    """把 10 张分镜图转成 10 段带原生音效的视频。

    :param steps: 采样步数。要和 Turbo LoRA 配套（8 步 LoRA 配 8 步）。
    :param lora_name: Turbo LoRA 文件名；``None`` = 不挂 LoRA（基座跑 20 步）。
    :param attention: 注意力后端；``None`` = 用 ComfyUI 默认的 pytorch attention。
    :param sigma_shift: 是否显式接 ``MiniMaxH3SigmaShift``。
    """
    settings.ensure_dirs()
    report = BatchReport("分镜视频")
    items = _pick(plan.SHOTS, only, skip, lambda s: s.id)

    for shot in items:
        dest = settings.videos_dir / f"{shot.id}.mp4"
        if resume and dest.exists():
            report.results.append(JobResult(shot.id, True, 0.0, dest, "已存在，跳过"))
            log(f"  {shot.id} 已存在，跳过")
            continue

        frame = settings.shots_dir / f"{shot.id}.png"
        if not frame.exists():
            report.results.append(
                JobResult(shot.id, False, 0.0, None, f"分镜图 {shot.id}.png 不存在")
            )
            log(f"  {shot.id} 缺少分镜图（先跑 `h3 gen shots`），终止")
            return report

        uploaded = client.upload_image(frame)
        graph = graphs.build_video_graph(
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
        )

        if dry_run:
            print(f"--- {shot.id} ---")
            print(graphs.graph_summary(graph))
            report.results.append(JobResult(shot.id, True, 0.0, None, "dry-run"))
            continue

        try:
            result = run_graph(
                client=client,
                settings=settings,
                job_id=shot.id,
                graph=graph,
                dest=dest,
                log=log,
                timeout=settings.timeout,
            )
        except ComfyError as exc:
            result = JobResult(shot.id, False, 0.0, None, str(exc)[:300])
        history_mod.record(
            settings, history_mod.KIND_VIDEO, shot.id, result.seconds,
            ok=result.ok, frames=shot.frames,
            width=plan.VIDEO_RES[0], height=plan.VIDEO_RES[1], refs=1,
            vram_mib=result.vram_peak_mib,
        )
        report.results.append(result)
        log("  " + result.summary())

    return report
