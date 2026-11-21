"""``h3`` 命令行入口。

    python -m h3 doctor              # 环境体检
    python -m h3 plan                # 查看制片计划（资产 / 分镜 / 时轴）
    python -m h3 predict             # 开跑前预估耗时（不连 ComfyUI）
    python -m h3 models --verify     # 检查本地模型文件
    python -m h3 gen assets          # 出 5 张资产底图
    python -m h3 gen shots           # 出 10 张分镜图
    python -m h3 gen video           # 出 10 段带音效视频
    python -m h3 assemble            # 合成成片
    python -m h3 contact             # 生成缩略图墙（HTML）
    python -m h3 clip "..."          # 给一句提示词，出一段带音效的片段
    python -m h3 story "..."         # 给一段故事，自动分镜并串成一条
    python -m h3 web                 # 起浏览器输入页（FastAPI）
    python -m h3 all                 # 一条龙跑完
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from . import advice as advice_mod
from . import assemble as assemble_mod
from . import clip as clip_mod
from . import console as console_mod
from . import doctor as doctor_mod
from . import graphs, history as history_mod, plan, prompts as prompts_mod, runner
from . import project as project_mod
from . import project_runner as project_runner_mod
from . import storyboard as storyboard_mod
from . import __version__
from .client import ComfyClient, ComfyError
from .config import MODELS, MODEL_PE, Settings, comfy_launch_command


# --------------------------------------------------------------------------
# 输出helpers
# --------------------------------------------------------------------------


def _echo(message: str = "") -> None:
    print(message, flush=True)


def _force_utf8_stdio() -> str:
    """按控制台实际代码页配置标准输出，返回编码名。

    **不能**写死 UTF-8：中文 Windows 的控制台默认代码页是 936(GBK)，
    写死 UTF-8 会让终端按 GBK 解码，中文全变成「??」。

    具体策略见 :mod:`h3.console`。想强制某个编码就设 ``H3_IO_ENCODING``。
    """
    return console_mod.configure_stdio()


def _make_logger(verbose: bool):
    def log(message: str) -> None:
        if verbose:
            _echo(message)

    return log


def _settings_from_args(args: argparse.Namespace) -> Settings:
    return Settings(
        comfy_root=Path(args.comfy_root),
        server=args.server,
        work_dir=Path(args.work_dir),
        timeout=args.timeout,
        verbose=bool(getattr(args, "verbose", False)),
        ref_max_side=int(getattr(args, "ref_max_side", 0)),
    )


def _client(settings: Settings) -> ComfyClient:
    client = ComfyClient(settings.server)
    if not client.ping():
        raise SystemExit(
            f"连不上 ComfyUI：{settings.server}\n"
            f"请先启动：{comfy_launch_command()}"
        )
    return client


def _client_offline(settings: Settings) -> ComfyClient:
    """不 ping 的 client：``--dry-run`` 用。

    dry-run 只建 API 图、不提交，本来就不该要求 ComfyUI 在跑。
    """
    return ComfyClient(settings.server)


def _print_advice(subject: object) -> None:
    """打印「原因 + 下一步」，没有命中规则就什么都不做。"""
    block = advice_mod.explain(subject)
    if block:
        _echo("")
        _echo(block)


def _print_eta(forecast: "history_mod.Forecast | None") -> None:
    """开跑前那一行预估。没有任务就不打印。"""
    if forecast is None or not forecast.rows:
        return
    line = forecast.eta()
    if line:
        _echo(line)


def _print_degraded(result: "clip_mod.ClipResult") -> None:
    """把自动降级如实报出来——降级改了参数，用户必须知道。"""
    if not result.degraded:
        return
    _echo("")
    _echo(f"注意：显存不足，已自动降级 {len(result.degraded)} 档：")
    for step in result.degraded:
        _echo(f"  · {step}")
    if result.frames:
        _echo(f"  实际帧数 {result.frames}（{result.duration:.2f}s），不是命令里给的帧数")


#: ``h3 gen <stage>`` 的阶段名 → 预测表里的阶段名。
_STAGE_TITLES = {"assets": "资产底图", "shots": "分镜图", "video": "分镜视频"}


def _forecast_for_stage(settings: Settings, stage: str) -> history_mod.Forecast:
    """只预测当前要跑的这一个阶段——别拿另外两个阶段的耗时吓人。"""
    forecast = history_mod.forecast_film(settings)
    title = _STAGE_TITLES.get(stage, stage)
    return history_mod.Forecast(rows=[r for r in forecast.rows if r.stage == title])


#: Turbo LoRA 的档位表（真身在 :mod:`h3.graphs`）。
#:
#: **步数跟着档位走**：``4step`` 必须配 4 步，``none``（基座）要 20 步。
#: 以前 CLI 里步数恒为 8，接 4 步 LoRA 是白烧时间、接基座是质量塌。
VIDEO_LORA_CHOICES = graphs.VIDEO_LORA_CHOICES


def _video_lora(choice: str) -> str | None:
    """把 ``--video-lora`` 的档位名解析成实际文件名。"""
    try:
        return graphs.resolve_video_lora(choice)[0]
    except ValueError as exc:
        raise SystemExit(str(exc)) from None


def _video_steps(args: argparse.Namespace) -> int:
    """实际生效的采样步数：没显式给就用档位配套的默认值。"""
    explicit = getattr(args, "video_steps", None)
    if explicit is not None:
        return int(explicit)
    return graphs.resolve_video_lora(args.video_lora)[1]


def _style_from_args(args: argparse.Namespace) -> str | None:
    """把 ``--style`` 解析成底座文本。

    没写 ``--style`` → 默认武侠底座。
    ``--style @none`` → 不加底座（``None``）。
    ``--style cyberpunk`` → ``styles/cyberpunk.txt``。
    ``--style styles/foo.txt`` 或绝对路径 → 直接读那个文件。
    """
    raw = getattr(args, "style", None)
    if raw is None:
        return prompts_mod.STYLE_BIBLE
    return prompts_mod.resolve_style(raw)


def _style_label(name: str | None) -> str:
    """底座名字的展示文本。

    ``None`` 在**资产**语境下是「用默认底座」（不是「不加底座」，
    那是 ``"@none"``），所以这里单独说一句人话。
    """
    if name is None:
        return "默认底座"
    return prompts_mod.style_label(name)


# --------------------------------------------------------------------------
# 子命令
# --------------------------------------------------------------------------


def cmd_doctor(args: argparse.Namespace) -> int:
    settings = _settings_from_args(args)
    report = doctor_mod.run_doctor(settings, online=not args.no_online)
    _echo(report.render())
    return 0 if report.ok else 1


def cmd_plan(args: argparse.Namespace) -> int:
    if args.json:
        payload = {
            "duration": plan.TOTAL_DURATION,
            "raw_frames": plan.RAW_FRAMES,
            "raw_duration": plan.RAW_DURATION,
            "assets": [
                {
                    "id": a.id, "title": a.title, "size": [a.width, a.height],
                    "seed": a.seed, "refs": list(a.refs), "note": a.note,
                    "prompt": runner.asset_prompt(a),
                }
                for a in plan.ASSETS
            ],
            "shots": [
                {
                    "id": s.id, "title": s.title, "start": s.start,
                    "duration": s.duration, "end": s.end, "frames": s.frames,
                    "seed": s.seed, "video_seed": s.video_seed,
                    "refs": list(s.refs), "note": s.note,
                    "prompt": runner.shot_prompt(s),
                    "video_prompt": s.video_prompt,
                }
                for s in plan.SHOTS
            ],
        }
        _echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    _echo("=" * 78)
    _echo(f"《空山剑影》制片计划  |  成片 {plan.TOTAL_DURATION}s  |  "
          f"原始素材 {plan.RAW_FRAMES} 帧 ({plan.RAW_DURATION}s)")
    _echo("=" * 78)

    _echo("\n[资产底图]")
    _echo(f"  {'ID':<5}{'名称':<18}{'分辨率':<14}{'Seed':<12}{'参考图':<10}备注")
    for a in plan.ASSETS:
        refs = ", ".join(a.refs) or "-"
        _echo(f"  {a.id:<5}{a.title:<18}{f'{a.width}x{a.height}':<14}{a.seed:<12}{refs:<10}{a.note}")

    _echo("\n[分镜]")
    _echo(f"  {'ID':<6}{'名称':<20}{'时码':<20}{'片长':<7}{'帧':<5}{'参考图':<12}备注")
    for s in plan.SHOTS:
        refs = ", ".join(s.refs) or "-"
        timecode = f"{s.start:05.1f}-{s.end:05.1f}s"
        _echo(f"  {s.id:<6}{s.title:<20}{timecode:<20}{s.duration:<7.2f}{s.frames:<5}{refs:<12}{s.note}")

    _echo("\n[视频参数]")
    _echo(f"  分辨率 {plan.VIDEO_RES[0]}x{plan.VIDEO_RES[1]}  "
          f"fps {graphs.VIDEO_SAMPLER['fps']}  "
          f"steps {graphs.VIDEO_SAMPLER['steps']}  "
          f"sigma {graphs.VIDEO_SAMPLER['shift_video']}/{graphs.VIDEO_SAMPLER['shift_audio']}  "
          f"sampler {graphs.VIDEO_SAMPLER['sampler_name']}")
    _echo("  帧数规则 17k+5: " + ", ".join(str(s.frames) for s in plan.SHOTS))
    return 0


def cmd_models(args: argparse.Namespace) -> int:
    settings = _settings_from_args(args)
    _echo(f"{'用途':<34}{'体积GiB':<11}{'目录':<20}文件")
    _echo("-" * 100)
    for model in MODELS:
        state = ""
        path = settings.model_path(model)
        if args.verify:
            if not path.is_file():
                state = "  [缺失]"
            elif path.stat().st_size != model.size_bytes:
                state = "  [大小不符]"
            else:
                state = "  [OK]"
        _echo(f"{model.purpose[:32]:<34}{model.size_gib:<11}{model.subdir:<20}{model.filename}{state}")

    _echo("")
    _echo(f"合计 {sum(m.size_bytes for m in MODELS) / (1024 ** 3):.2f} GiB")
    _echo(f"可选（提示词扩写，默认不装）: {MODEL_PE.filename} "
          f"{MODEL_PE.size_gib} GiB")

    if args.json:
        payload = [
            {
                "key": m.key, "filename": m.filename, "subdir": m.subdir,
                "size_bytes": m.size_bytes, "size_gib": m.size_gib,
                "sha256": m.sha256, "purpose": m.purpose,
                "hf": m.hf_url(), "modelscope": m.ms_url(),
            }
            for m in MODELS
        ]
        _echo(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_gen(args: argparse.Namespace) -> int:
    settings = _settings_from_args(args)
    settings.ensure_dirs()
    client = _client_offline(settings) if args.dry_run else _client(settings)
    log = _make_logger(args.verbose)
    only = args.only.split(",") if args.only else None
    skip = args.skip.split(",") if args.skip else None

    if not args.dry_run:
        _print_eta(_forecast_for_stage(settings, args.stage))

    if args.stage == "assets":
        report = runner.run_assets(
            client, settings, only=only, skip=skip,
            resume=not args.force, seed_bump=args.seed_bump,
            dry_run=args.dry_run, ref_max_side=settings.ref_max_side, log=log,
        )
    elif args.stage == "shots":
        report = runner.run_shots(
            client, settings, only=only, skip=skip,
            resume=not args.force, seed_bump=args.seed_bump,
            dry_run=args.dry_run, ref_max_side=settings.ref_max_side, log=log,
        )
    else:
        report = runner.run_videos(
            client, settings, only=only, skip=skip,
            resume=not args.force, seed_bump=args.seed_bump,
            dry_run=args.dry_run,
            steps=_video_steps(args),
            lora_name=_video_lora(args.video_lora),
            attention=(None if args.video_attention == "default"
                       else args.video_attention),
            sigma_shift=args.video_sigma_shift,
            turbo_low_vram=args.lora_low_vram,
            log=log,
        )

    _echo("")
    _echo(report.render())
    return 0 if not report.failed else 1


def cmd_clip(args: argparse.Namespace) -> int:
    """``h3 clip`` —— 给一句提示词，出一段带原生音效的武侠片段。"""
    settings = _settings_from_args(args)
    settings.ensure_dirs()
    client = _client_offline(settings) if args.dry_run else _client(settings)
    log = _make_logger(args.verbose)

    core = " ".join(args.prompt).strip()
    if not core:
        _echo("提示词不能为空")
        return 1

    name = args.name or clip_mod.slugify(core)
    refs = [Path(p) for p in (args.ref or [])]

    try:
        style = _style_from_args(args)
    except (ValueError, FileNotFoundError) as exc:
        _echo(f"失败: {exc}")
        return 1

    _echo(f"提示词: {core}")
    _echo(f"片段名: {name}   帧数: {args.frames}   种子: "
          f"{args.seed if args.seed is not None else clip_mod.derive_seed(core)}")
    if refs:
        _echo(f"参考图: {', '.join(str(r) for r in refs)}")
    if args.style:
        _echo(f"风格底座: {args.style}")
    _echo("")

    if not args.dry_run:
        _print_eta(history_mod.forecast_clip(
            settings,
            frames=args.frames,
            refs=len(refs),
            width=args.width,
            height=args.height,
            skip_image=args.skip_image,
        ))
        _echo("")

    try:
        result = clip_mod.run_clip(
            client, settings,
            core=core,
            name=name,
            refs=refs,
            frames=args.frames,
            seed=args.seed,
            motion=args.motion,
            video_prompt=args.video_prompt,
            soundscape=args.sound,
            style=style,
            width=args.width,
            height=args.height,
            steps=_video_steps(args),
            lora_name=_video_lora(args.video_lora),
            attention=(None if args.video_attention == "default"
                       else args.video_attention),
            sigma_shift=args.video_sigma_shift,
            turbo_low_vram=args.lora_low_vram,
            skip_image=args.skip_image,
            dry_run=args.dry_run,
            normalize_lufs=args.normalize_lufs,
            allow_shorter=args.allow_shorter,
            log=log,
        )
    except (clip_mod.ComfyError, ValueError, FileNotFoundError) as exc:
        _echo(f"失败: {exc}")
        _print_advice(exc)
        return 1

    if result.prompts is not None and args.verbose:
        _echo("--- 首帧图提示词 ---")
        _echo(result.prompts.image)
        _echo("--- 视频提示词 ---")
        _echo(result.prompts.video)
        _echo("")

    if not result.ok:
        _echo(f"失败: {result.detail}")
        _print_degraded(result)
        _print_advice(result.detail)
        return 1

    _echo("")
    _echo(f"完成: {result.name}")
    if result.image:
        _echo(f"  首帧图 {result.image}")
    if result.video:
        _echo(f"  视频   {result.video}")
    _echo(f"  用时 {result.seconds:.1f}s  {result.detail}")
    _print_degraded(result)
    return 0


def cmd_story(args: argparse.Namespace) -> int:
    """``h3 story`` —— 给一段故事，自动拆成多个镜头，逐个出片并串成一条。"""
    settings = _settings_from_args(args)
    settings.ensure_dirs()
    log = _make_logger(args.verbose)

    core = " ".join(args.prompt).strip()
    if not core:
        _echo("故事提示词不能为空")
        return 1

    limit = storyboard_mod.effective_limit(args.limit)
    name = args.name or storyboard_mod.story_slug(core)
    refs = [Path(p) for p in (args.ref or [])]

    try:
        style = _style_from_args(args)
    except (ValueError, FileNotFoundError) as exc:
        _echo(f"失败: {exc}")
        return 1

    _echo(f"故事: {core}")
    _echo(f"片名: {name}   帧数: {args.frames}   场景上限: {limit}")
    if args.style:
        _echo(f"风格底座: {args.style}")

    # 先把拆分结果摊开给人看——这一下就决定了要烧几十分钟，
    # 看不到就没法判断值不值。
    try:
        scenes, note = storyboard_mod.split_scenes(core, limit=limit)
    except ValueError as exc:
        _echo(f"失败: {exc}")
        return 1

    if note:
        _echo(f"提示: {note}")
    _echo("")
    for scene in scenes:
        _echo(f"  场景 {scene.index}  [{scene.shot_type}]")
        _echo(f"    {scene.description}")
        if scene.motion:
            _echo(f"    运动: {scene.motion}")
        if scene.soundscape:
            _echo(f"    音效: {scene.soundscape}")
    _echo("")

    if args.dry_run:
        client = _client_offline(settings)
        result = storyboard_mod.run_story(
            client, settings,
            core=core,
            name=name,
            refs=refs,
            frames=args.frames,
            seed=args.seed,
            limit=limit,
            width=args.width,
            height=args.height,
            skip_image=args.skip_image,
            dry_run=True,
            normalize_lufs=args.normalize_lufs,
            style=style,
            steps=_video_steps(args),
            lora_name=_video_lora(args.video_lora),
            attention=(None if args.video_attention == "default"
                       else args.video_attention),
            sigma_shift=args.video_sigma_shift,
            allow_shorter=args.allow_shorter,
            force=args.force,
            log=log,
        )
        _echo("")
        _echo(f"dry-run：{len(result.scenes)} 个场景，未提交、未拼接")
        return 0

    _print_eta(history_mod.forecast_story(
        settings,
        scenes=len(scenes),
        frames=args.frames,
        refs=len(refs),
        width=args.width,
        height=args.height,
        skip_image=args.skip_image,
    ))
    _echo("")

    client = _client(settings)
    try:
        result = storyboard_mod.run_story(
            client, settings,
            core=core,
            name=name,
            refs=refs,
            frames=args.frames,
            seed=args.seed,
            limit=limit,
            width=args.width,
            height=args.height,
            skip_image=args.skip_image,
            normalize_lufs=args.normalize_lufs,
            style=style,
            steps=_video_steps(args),
            lora_name=_video_lora(args.video_lora),
            attention=(None if args.video_attention == "default"
                       else args.video_attention),
            sigma_shift=args.video_sigma_shift,
            allow_shorter=args.allow_shorter,
            force=args.force,
            log=log,
        )
    except (ComfyError, ValueError, FileNotFoundError) as exc:
        _echo(f"失败: {exc}")
        _print_advice(exc)
        return 1

    _echo("")
    if not result.ok:
        _echo(f"失败: {result.detail}")
        for scene in result.scenes:
            if not scene.ok:
                _echo(f"  场景 {scene.scene.index} 失败: {scene.detail}")
        _echo(advice_mod.summarize([s.detail for s in result.scenes if not s.ok]))
        return 1

    _echo(f"完成: {name}（{len(result.scenes)} 个场景）")
    if result.final:
        _echo(f"  成片   {result.final}")
    for scene in result.scenes:
        if scene.video:
            _echo(f"  场景 {scene.scene.index}  {scene.video}")
    if result.audio_gain_db:
        _echo(f"  成片响度归一化 +{result.audio_gain_db:.1f} dB")
    _echo(f"  用时 {result.seconds:.1f}s  {result.detail}")
    return 0


def cmd_project_list(args: argparse.Namespace) -> int:
    """``h3 project list`` —— 列出所有项目。"""
    names = project_mod.list_projects()
    if not names:
        _echo("还没有项目。项目文件放在 h3/projects/<name>.py，"
              "模块里暴露一个 PROJECT。")
        return 1

    _echo(f"{'项目':<16}{'片名':<34}{'镜头':<8}{'时长':<9}底座")
    _echo("-" * 96)
    for name in names:
        try:
            project = project_mod.load_project(name)
        except (FileNotFoundError, ValueError) as exc:
            _echo(f"{name:<16}加载失败：{exc}")
            continue
        _echo(f"{project.name:<16}{project.title[:32]:<34}"
              f"{len(project.shots):<8}{project.duration:<9.2f}"
              f"{project_mod.style_label(project.style)}")
    return 0


def cmd_project_show(args: argparse.Namespace) -> int:
    """``h3 project show <name>`` —— 摊开一个项目的分镜、时轴和提示词。"""
    try:
        project = project_mod.load_project(args.name)
    except (FileNotFoundError, ValueError) as exc:
        _echo(f"失败: {exc}")
        return 1

    _echo("=" * 78)
    _echo(f"《{project.title}》")
    _echo("=" * 78)
    _echo(f"  项目名   {project.name}")
    _echo(f"  镜头     {len(project.shots)}")
    _echo(f"  总帧数   {project.total_frames}（{project.duration:.2f}s @ {project_mod.FPS}fps）")
    _echo(f"  底座     {project_mod.style_label(project.style)}")
    _echo(f"  响度目标 {project.target_lufs or '不处理'} LUFS")
    if project.note:
        _echo("")
        _echo(project.note)

    _echo("")
    _echo(f"  {'#':<4}{'ID':<6}{'片名':<22}{'时码':<18}{'帧':<5}{'参考':<12}备注")
    for index, (start, end, shot) in enumerate(project.timeline(), start=1):
        refs = ", ".join(shot.refs) or "-"
        timecode = f"{start:05.1f}-{end:05.1f}s"
        note = shot.note.splitlines()[0] if shot.note else ""
        _echo(f"  {index:<4}{shot.id:<6}{shot.title[:20]:<22}{timecode:<18}"
              f"{shot.frames:<5}{refs:<12}{note}")

    if project.assets:
        _echo("")
        _echo(f"  项目自带资产（`h3 project assets {project.name}` 生成）")
        for asset in project.assets:
            _echo(f"    {asset.id:<6}{asset.title[:26]:<28}"
                  f"{asset.width}x{asset.height:<8}{_style_label(asset.style)}")

    if args.prompts:
        _echo("")
        for index, (_, _, shot) in enumerate(project.timeline(), start=1):
            _echo("-" * 78)
            _echo(f"[{index}] {shot.id} · {shot.title}")
            _echo(f"  场景：{shot.core}")
            if shot.motion:
                _echo(f"  运动：{shot.motion}")
            if shot.sound:
                _echo(f"  音效：{shot.sound}")
            if shot.music:
                _echo(f"  配乐：{shot.music}")
    return 0


def cmd_project_assets(args: argparse.Namespace) -> int:
    """``h3 project assets <name>`` —— 生成项目自带的资产底图（定妆照）。

    项目模式原本**没有**生成资产的入口：项目只能引用 ``work/assets/``
    里已经存在的图。换题材时这就成了死结——赛博剑客线要 A6/A7 两张定妆照，
    但它们不属于《空山剑影》的资产表，也不该挂到那张计划底下。

    现在资产跟着项目走：定义写在项目模块的 ``Project(assets=(...))`` 里，
    这个子命令负责把它们生成为 ``work/assets/<id>.png``。
    """
    settings = _settings_from_args(args)
    settings.ensure_dirs()

    try:
        project = project_mod.load_project(args.name)
    except (FileNotFoundError, ValueError) as exc:
        _echo(f"失败: {exc}")
        return 1

    if not project.assets:
        _echo(f"项目「{project.title}」没有自带资产。")
        _echo(f"  在 h3/projects/{project.name}.py 里给 Project(assets=(...)) "
              "传资产定义。")
        return 1

    client = _client_offline(settings) if args.dry_run else _client(settings)
    log = _make_logger(args.verbose)
    only = args.only.split(",") if args.only else None
    skip = args.skip.split(",") if args.skip else None

    _echo(f"=== {project.title} · 资产底图 ===")
    for asset in project.assets:
        _echo(f"  {asset.id:<6}{asset.title[:28]:<30}"
              f"{asset.width}x{asset.height:<8}{_style_label(asset.style)}")

    report = runner.run_assets(
        client, settings,
        assets=project.assets,
        only=only, skip=skip,
        resume=not args.force, seed_bump=args.seed_bump,
        dry_run=args.dry_run, ref_max_side=settings.ref_max_side, log=log,
    )

    _echo("")
    _echo(report.render())
    return 0 if not report.failed else 1


def cmd_project_run(args: argparse.Namespace) -> int:
    """``h3 project run <name>`` —— 按接力模式跑一个项目。"""
    settings = _settings_from_args(args)
    settings.ensure_dirs()

    try:
        project = project_mod.load_project(args.name)
    except (FileNotFoundError, ValueError) as exc:
        _echo(f"失败: {exc}")
        return 1

    log = _make_logger(args.verbose)
    only = [x for x in (args.only or "").split(",") if x.strip()]
    skip = [x for x in (args.skip or "").split(",") if x.strip()]

    # dry-run 只拼提示词，**不联网**：连不上 ComfyUI 也应该能看提示词。
    if args.dry_run:
        client = _client_offline(settings)
    elif args.restart_each_shot:
        # ``--restart-each-shot`` 时 ComfyUI 本来就要每镜重启一次，
        # 所以一开始没起来也无所谓 —— 让运行器去拉起来。
        if not ComfyClient(settings.server).ping():
            _echo("ComfyUI 没在跑，每镜重启模式会自己拉起来…")
        client = ComfyClient(settings.server)
    else:
        client = _client(settings)

    if not args.dry_run:
        forecast = history_mod.forecast_project(settings, project)
        only_set = {x.upper() for x in only} or None
        skip_set = {x.upper() for x in skip}
        if args.start > 1 or args.limit or only or skip:
            keep = [
                row for row in forecast.rows
                if _shot_in_window(row.label, project, args.start, args.limit)
                and (only_set is None or row.label.upper() in only_set)
                and row.label.upper() not in skip_set
            ]
            forecast = history_mod.Forecast(rows=keep)
        _print_eta(forecast)
        _echo("")

    try:
        result = project_runner_mod.run_project(
            client, settings, project,
            start=args.start,
            limit=args.limit,
            out_name=args.out,
            retries=args.retries,
            dry_run=args.dry_run,
            assemble=not args.no_assemble,
            restart_each_shot=args.restart_each_shot,
            qa=args.qa,
            only=only or None,
            skip=skip or None,
            force=args.force,
            log=log,
        )
    except (ComfyError, ValueError, FileNotFoundError) as exc:
        _echo(f"失败: {exc}")
        _print_advice(exc)
        return 1

    _echo("")
    done = [shot for shot in result.shots if shot.ok]
    if result.ok:
        _echo(f"完成: {project.title}（{len(done)} 镜）")
    else:
        _echo(f"未完成: {project.title}"
              f"（{len(done)}/{len(result.shots)} 镜成功）")
    for shot in result.shots:
        mark = "OK " if shot.ok else "失败"
        _echo(f"  {mark} {shot.id}  {shot.message}")
    if result.video:
        _echo(f"  成片   {result.video}")
    _echo(f"  用时 {result.seconds:.1f}s")
    if result.failed:
        _echo(advice_mod.summarize([s.message for s in result.failed]))
    if result.qa is not None:
        _echo("")
        _echo(result.qa.render(title="量化验收"))
        if not result.qa.ok:
            _echo("  不达标：对照图在 work/qa/，先把静帧/漂移那几镜补拍")
    elif result.qa_error:
        _echo(f"  QA 未执行：{result.qa_error}")
    if result.qa_ok is False:
        return 1
    return 0 if result.ok or args.dry_run else 1


def _shot_in_window(label: str, project, start: int, limit: int) -> bool:
    """这一镜是否落在 ``--from`` / ``--limit`` 的窗口里。"""
    for index, shot in enumerate(project.shots, start=1):
        if shot.id == label:
            if index < start:
                return False
            return not limit or index < start + limit
    return True


def cmd_predict(args: argparse.Namespace) -> int:
    """``h3 predict`` —— 开跑前预估耗时。

    **刻意不连 ComfyUI**：唯一的目的就是在按下去之前给一个数，
    连服务反而是多余的前置条件（可以在没有显卡的机器上算）。
    """
    settings = _settings_from_args(args)
    history_arg = Path(args.history) if args.history else None
    entries = history_mod.load(settings, history_arg)
    refs = list(args.ref or [])

    if args.project:
        try:
            project = project_mod.load_project(args.project)
        except (FileNotFoundError, ValueError) as exc:
            _echo(f"失败: {exc}")
            return 1
        forecast = history_mod.forecast_project(settings, project, entries)
        title = f"《{project.title}》预计耗时"
    elif args.story:
        limit = storyboard_mod.effective_limit(args.limit)
        try:
            scenes, note = storyboard_mod.split_scenes(args.story, limit=limit)
        except ValueError as exc:
            _echo(f"失败: {exc}")
            return 1
        if note:
            _echo(f"提示: {note}")
        forecast = history_mod.forecast_story(
            settings,
            scenes=len(scenes),
            frames=args.frames,
            refs=len(refs),
            width=args.width,
            height=args.height,
            skip_image=args.skip_image,
            entries=entries,
        )
        title = f"《{storyboard_mod.story_slug(args.story)}》预计耗时"
    elif args.clip:
        forecast = history_mod.forecast_clip(
            settings,
            frames=args.frames,
            refs=len(refs),
            width=args.width,
            height=args.height,
            skip_image=args.skip_image,
            entries=entries,
        )
        title = "单条 clip 预计耗时"
    else:
        forecast = history_mod.forecast_film(settings, entries)
        title = "成片流水线预计耗时"

    if args.json:
        _echo(json.dumps(_forecast_json(forecast, title), ensure_ascii=False, indent=2))
        return 0

    _echo(forecast.render(title=title, detail=args.detail))
    return 0


def _forecast_json(forecast: history_mod.Forecast, title: str) -> dict:
    """预测结果的机器可读形态（给脚本用）。"""
    stages = [
        {
            "stage": stage,
            "tasks": len(rows),
            "seconds": round(sum(row.seconds for row in rows), 1),
            "source": rows[0].source if rows else "",
        }
        for stage, rows in forecast.stages()
    ]
    slowest = forecast.slowest
    return {
        "title": title,
        "total_seconds": round(forecast.total_seconds, 1),
        "total_human": history_mod.humanize(forecast.total_seconds),
        "stages": stages,
        "rows": [
            {
                "stage": row.stage,
                "label": row.label,
                "seconds": round(row.seconds, 1),
                "source": row.source,
                "note": row.note,
            }
            for row in forecast.rows
        ],
        "slowest": (
            None if slowest is None else
            {"label": slowest.label, "seconds": round(slowest.seconds, 1)}
        ),
    }


def cmd_web(args: argparse.Namespace) -> int:
    """``h3 web`` —— 起一个浏览器输入页（FastAPI + uvicorn）。

    页面复用 :func:`h3.clip.run_clip`，所以网页版出来的片子
    和 ``python -m h3 clip`` 一模一样。
    """
    try:
        import uvicorn
    except ImportError:
        _echo("缺少 uvicorn。装一下：")
        _echo("    pip install fastapi uvicorn python-multipart")
        _echo("（python-multipart 是参考图上传用的）")
        return 1
    try:
        from .web.app import create_app
    except ImportError as exc:
        _echo(f"缺少 FastAPI 相关依赖：{exc}")
        _echo("    pip install fastapi uvicorn python-multipart")
        return 1

    settings = _settings_from_args(args)
    settings.ensure_dirs()
    token = args.token if args.token is not None else os.environ.get("H3_WEB_TOKEN", "")
    app = create_app(settings, token=token)

    _echo(f"输入页   http://{args.host}:{args.port}")
    _echo(f"ComfyUI  {settings.server}")
    _echo(f"产物目录 {settings.work_dir}")
    _echo("Ctrl+C 停止")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_dump_graph(args: argparse.Namespace) -> int:
    if args.shot:
        shot = plan.SHOT_BY_ID[args.shot]
        graph = graphs.build_image_graph(
            prompt=runner.shot_prompt(shot),
            width=shot.width, height=shot.height, seed=shot.seed,
            filename_prefix=f"h3/shots/{shot.id}",
            refs=[graphs.RefImage(f"{r}.png", r) for r in shot.refs],
        )
        _echo(f"--- {shot.id} 生图 API 图 ---")
        _echo(graphs.graph_summary(graph))
        _echo("")
        _echo(json.dumps(graph, ensure_ascii=False, indent=2))
        return 0

    if args.asset:
        asset = plan.ASSET_BY_ID[args.asset]
        graph = graphs.build_image_graph(
            prompt=runner.asset_prompt(asset),
            width=asset.width, height=asset.height, seed=asset.seed,
            filename_prefix=f"h3/assets/{asset.id}",
            refs=[graphs.RefImage(f"{r}.png", r) for r in asset.refs],
        )
        _echo(f"--- {asset.id} 生图 API 图 ---")
        _echo(graphs.graph_summary(graph))
        _echo("")
        _echo(json.dumps(graph, ensure_ascii=False, indent=2))
        return 0

    shot = plan.SHOTS[0]
    graph = graphs.build_video_graph(
        prompt=shot.video_prompt,
        width=plan.VIDEO_RES[0], height=plan.VIDEO_RES[1],
        length=shot.frames, noise_seed=shot.video_seed,
        first_frame="S01.png", filename_prefix="h3/video/S01",
    )
    _echo(f"--- {shot.id} 视频 API 图 ---")
    _echo(graphs.graph_summary(graph))
    _echo("")
    _echo(json.dumps(graph, ensure_ascii=False, indent=2))
    return 0


def cmd_assemble(args: argparse.Namespace) -> int:
    settings = _settings_from_args(args)
    settings.ensure_dirs()
    out = Path(args.out) if args.out else (settings.film_dir / "空山剑影.mp4")
    log = _make_logger(True)
    _echo(f"合成成片 -> {out}")
    try:
        result = assemble_mod.assemble(
            settings.videos_dir, out,
            ffmpeg=args.ffmpeg, ffprobe=args.ffprobe,
            fade_in=args.fade_in, fade_out=args.fade_out,
            aspect=args.aspect or None,
            audio_target_lufs=args.audio_target_lufs or None,
            title=args.title, title_font=args.title_font,
            keep_temp=args.keep_temp, log=log,
        )
    except assemble_mod.FfmpegError as exc:
        _echo(f"合成失败: {exc}")
        return 1
    _echo("")
    _echo(f"完成: {result.output}")
    _echo(f"  时长 {result.duration}s  段数 {result.segments}  "
          f"淡入 {result.fade_in}s / 淡出 {result.fade_out}s  用时 {result.seconds}s")
    return 0


def cmd_contact(args: argparse.Namespace) -> int:
    """生成一张 HTML 缩略图墙，方便一眼扫过全部产物。"""
    settings = _settings_from_args(args)
    settings.ensure_dirs()

    items: list[tuple[str, Path, str]] = []
    for asset in plan.ASSETS:
        path = settings.assets_dir / f"{asset.id}.png"
        if path.exists():
            items.append((asset.id, path, asset.title))
    for shot in plan.SHOTS:
        path = settings.shots_dir / f"{shot.id}.png"
        if path.exists():
            items.append((shot.id, path, shot.title))
        video = settings.videos_dir / f"{shot.id}.mp4"
        if video.exists():
            items.append((shot.id + " ▶", video, shot.title + "（视频）"))

    if not items:
        _echo("还没有产物，先跑 `h3 gen assets`。")
        return 1

    html = ["<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>",
            "<title>空山剑影 · 产物总览</title><style>",
            "body{background:#15171a;color:#e8e6e1;font:14px/1.5 system-ui,sans-serif;margin:24px}",
            "h1{font-size:20px;font-weight:600;margin:0 0 18px}",
            ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(380px,1fr));gap:16px}",
            "figure{margin:0;background:#1e2126;border-radius:8px;overflow:hidden}",
            "figure img,figure video{width:100%;display:block;background:#000}",
            "figcaption{padding:8px 12px;font-size:13px;color:#b9b5ad}",
            "figcaption b{color:#f0ede6}",
            "</style></head><body>",
            f"<h1>空山剑影 · 产物总览（{len(items)} 项）</h1><div class='grid'>"]
    for ident, path, title in items:
        rel = path.as_posix()
        tag = ("<video controls preload='metadata' src='%s'></video>" % rel
               if path.suffix.lower() in (".mp4", ".webm") else
               "<img loading='lazy' src='%s' alt='%s'>" % (rel, ident))
        html.append(f"<figure>{tag}<figcaption><b>{ident}</b> · {title}</figcaption></figure>")
    html.append("</div></body></html>")

    out = settings.work_dir / "contact.html"
    out.write_text("\n".join(html), encoding="utf-8")
    _echo(f"缩略图墙: {out}")
    _echo(f"用浏览器打开：file:///{out.as_posix()}")
    return 0


def cmd_all(args: argparse.Namespace) -> int:
    settings = _settings_from_args(args)
    settings.ensure_dirs()
    client = _client(settings)
    log = _make_logger(args.verbose)

    stages = []
    if not args.skip_video:
        stages = ["assets", "shots", "video"]
    else:
        stages = ["assets", "shots"]

    for stage in stages:
        _echo(f"\n=== 阶段：{stage} ===")
        if stage == "assets":
            report = runner.run_assets(
                client, settings, resume=True,
                ref_max_side=settings.ref_max_side, log=log,
            )
        elif stage == "shots":
            report = runner.run_shots(
                client, settings, resume=True,
                ref_max_side=settings.ref_max_side, log=log,
            )
        else:
            report = runner.run_videos(client, settings, resume=True, log=log)
        _echo(report.render())
        if report.failed:
            _echo("该阶段有失败项，已中止。修好后重跑同一条命令即可断点续跑。")
            return 1

    if not args.skip_video:
        _echo("\n=== 阶段：assemble ===")
        out = settings.film_dir / "空山剑影.mp4"
        result = assemble_mod.assemble(
            settings.videos_dir, out, fade_in=args.fade_in, fade_out=args.fade_out,
            title=args.title, title_font=args.title_font, log=log,
        )
        _echo(f"完成: {result.output}  ({result.duration}s)")
    return 0


# --------------------------------------------------------------------------
# 参数解析
# --------------------------------------------------------------------------


def _add_video_options(parser: argparse.ArgumentParser) -> None:
    """三个入口（gen / clip / story）共用的视频参数。

    以前这段在三个子命令里各抄一遍，已经漂过：``--video-steps`` 的默认值
    三处都是 8，配 4 步 LoRA 或基座都是错的。现在只写一份，步数由档位带出。
    """
    parser.add_argument(
        "--video-steps", type=int, default=None,
        help="视频采样步数。默认跟着 --video-lora 走"
             "（8step=8 / 4step=4 / turbo-*=8 / none=20），显式给才覆盖",
    )
    parser.add_argument(
        "--video-lora", choices=sorted(VIDEO_LORA_CHOICES), default="8step",
        help="视频 Turbo LoRA 档位："
             + " / ".join(f"{name}={steps}步"
                          for name, (_file, steps) in VIDEO_LORA_CHOICES.items()),
    )
    parser.add_argument(
        "--video-attention", default=graphs.VIDEO_SAMPLER["attention"],
        help="视频注意力后端；传 default 用 ComfyUI 默认的 pytorch attention",
    )
    parser.add_argument(
        "--video-sigma-shift", action="store_true",
        help="显式接 MiniMaxH3SigmaShift（社区权重路线用，官方路线默认不接）",
    )
    parser.add_argument(
        "--lora-low-vram", action="store_true",
        help="MiniMaxH3TurboLoRA 用 low_vram（merge 进权重，峰值显存最低，"
             "但量化基座上会明显变软；8GB 卡 OOM 时才开）",
    )


def _add_global_options(parser: argparse.ArgumentParser, *, suppress: bool) -> None:
    """把全局参数挂到 parser 上。

    ``suppress=True`` 用于子解析器：默认值设为 ``argparse.SUPPRESS``，
    这样「用户没写这个参数」时 argparse **不会碰这个属性**，
    主解析器已经解析出来的值就不会被子解析器的默认值覆盖。
    效果是 ``h3 --comfy-root X doctor`` 和 ``h3 doctor --comfy-root X`` 都能用。
    """
    if suppress:
        extra: dict[str, Any] = {"default": argparse.SUPPRESS}
    else:
        extra = {}

    parser.add_argument(
        "--comfy-root",
        help="ComfyUI 安装目录（默认 C:\\ComfyUI）",
        **({"default": str(Settings().comfy_root)} if not suppress else extra),
    )
    parser.add_argument(
        "--server",
        help="ComfyUI 地址（默认 http://127.0.0.1:8188）",
        **({"default": Settings().server} if not suppress else extra),
    )
    parser.add_argument(
        "--work-dir",
        help="产物目录（默认 <仓库>/work）",
        **({"default": str(Settings().work_dir)} if not suppress else extra),
    )
    parser.add_argument(
        "--ref-max-side",
        type=int,
        help="参考图长边上限像素（0=不缩放）。压参考图能大幅降低条件序列长度，"
             "在低内存机器上是最大的提速杠杆",
        **({"default": Settings().ref_max_side} if not suppress else extra),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        help="单个任务的超时秒数（默认 3600）",
        **({"default": Settings().timeout} if not suppress else extra),
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="输出详细日志",
        **({"default": False} if not suppress else extra),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="h3",
        description="MiniMax H3 / H3-Image 短片自动化流水线",
    )
    parser.add_argument(
        "--version", action="version", version=f"h3 {__version__}",
        help="打印版本号后退出",
    )
    _add_global_options(parser, suppress=False)

    # 子命令也接受同一批全局参数（用 SUPPRESS 避免默认值互相覆盖）
    common = argparse.ArgumentParser(add_help=False)
    _add_global_options(common, suppress=True)

    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", parents=[common], help="环境体检")
    p.add_argument("--no-online", action="store_true", help="不检查 ComfyUI 服务")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("plan", parents=[common], help="查看制片计划")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("models", parents=[common], help="模型清单")
    p.add_argument("--verify", action="store_true", help="检查本地文件是否齐全")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_models)

    p = sub.add_parser("gen", parents=[common], help="生成产物")
    p.add_argument("stage", choices=["assets", "shots", "video"])
    p.add_argument("--only", help="只跑指定 id，逗号分隔（如 A1,S03）")
    p.add_argument("--skip", help="跳过指定 id，逗号分隔")
    p.add_argument("--force", action="store_true", help="忽略已有产物，强制重跑")
    p.add_argument("--seed-bump", type=int, default=0, help="seed 偏移量（用于换构图）")
    p.add_argument("--dry-run", action="store_true", help="只打印 API 图，不提交、不联网")
    _add_video_options(p)
    p.set_defaults(func=cmd_gen)

    p = sub.add_parser("dump-graph", parents=[common], help="打印某个任务的 API 图")
    p.add_argument("--shot", help="镜头 id（如 S03）")
    p.add_argument("--asset", help="资产 id（如 A1）")
    p.set_defaults(func=cmd_dump_graph)

    p = sub.add_parser(
        "clip", parents=[common],
        help="给一句提示词，出一段带原生音效的武侠片段（旁路入口，不碰 plan.py）",
    )
    p.add_argument("prompt", nargs="+", help="场景描述。可以不加引号，直接写一整句")
    p.add_argument("--name", help="片段名（默认从提示词派生）")
    p.add_argument("--ref", action="append",
                   help="参考图路径，可重复。挂上人物图能锁住造型")
    p.add_argument("--frames", type=int, default=clip_mod.CLIP_FRAMES,
                   help=f"视频帧数，必须落在 17k+5 网格（默认 {clip_mod.CLIP_FRAMES}）")
    p.add_argument("--seed", type=int,
                   help="种子（默认按提示词确定性派生，同样提示词出同样画面）")
    p.add_argument("--motion", default="",
                   help="额外的运动描述，只进视频段，不进首帧图")
    p.add_argument("--sound", help="音效描述（默认按场景关键词自动派生）")
    p.add_argument("--video-prompt", help="完整视频提示词（给了就原样使用，不再拼装）")
    p.add_argument("--style", help="风格底座：@default（默认武侠底座）/ @none（不加底座）"
                                  "/ styles 目录下的名字（如 cyberpunk）/ 底座文件路径")
    p.add_argument("--width", type=int, default=clip_mod.CLIP_IMAGE_RES[0],
                   help="首帧图宽度（32 的倍数）")
    p.add_argument("--height", type=int, default=clip_mod.CLIP_IMAGE_RES[1],
                   help="首帧图高度（32 的倍数）")
    p.add_argument("--skip-image", action="store_true",
                   help="跳过首帧图，直接用已存在的 <name>.png 出视频")
    p.add_argument("--normalize-lufs", type=float, default=0.0,
                   help="音频目标响度（LUFS）。H3 原生音效电平偏低（实测 -42 LUFS），"
                        "默认 0=不处理；想听清楚就传 -20 之类")
    p.add_argument("--allow-shorter", action="store_true",
                   help="显存不足时允许用「减帧数」这一档自动降级（会缩短成片，默认不允许）")
    p.add_argument("--dry-run", action="store_true", help="只打印 API 图，不提交、不联网")
    _add_video_options(p)
    p.set_defaults(func=cmd_clip)

    p = sub.add_parser(
        "story", parents=[common],
        help="给一段故事，自动拆成多个镜头逐个出片并串成一条",
    )
    p.add_argument("prompt", nargs="+", help="故事提示词。可以不加引号，直接写一整段")
    p.add_argument("--name", help="片名（默认从提示词派生）")
    p.add_argument("--ref", action="append",
                   help="参考图路径，可重复。挂上人物图能锁住造型")
    p.add_argument("--limit", type=int, default=0,
                   help=f"最多几个场景。0=自动（自动也封顶 {storyboard_mod.MAX_SCENES}）")
    p.add_argument("--frames", type=int, default=clip_mod.CLIP_FRAMES,
                   help=f"每镜帧数，必须落在 17k+5 网格（默认 {clip_mod.CLIP_FRAMES}）")
    p.add_argument("--seed", type=int,
                   help="种子（默认按每镜描述确定性派生，同样提示词出同样画面）")
    p.add_argument("--width", type=int, default=clip_mod.CLIP_IMAGE_RES[0],
                   help="首帧图宽度（32 的倍数）")
    p.add_argument("--height", type=int, default=clip_mod.CLIP_IMAGE_RES[1],
                   help="首帧图高度（32 的倍数）")
    p.add_argument("--skip-image", action="store_true",
                   help="跳过首帧图，直接用已存在的 <name>-NN.png 出视频")
    p.add_argument("--style", help="风格底座：@default（默认武侠底座）/ @none（不加底座）"
                                  "/ styles 目录下的名字（如 cyberpunk）/ 底座文件路径")
    p.add_argument("--normalize-lufs", type=float, default=storyboard_mod.DEFAULT_STORY_LUFS,
                   help=f"成片目标响度（LUFS）。默认 {storyboard_mod.DEFAULT_STORY_LUFS}"
                        "（和 h3 assemble 的成片一致）；0 = 不处理")
    p.add_argument("--allow-shorter", action="store_true",
                   help="显存不足时允许逐镜用「减帧数」这一档自动降级"
                        "（成片可能变短，默认不允许）")
    p.add_argument("--force", action="store_true",
                   help="已有镜头也重跑。默认按输入指纹跳过已完成的镜头"
                        "（中途失败时重跑只补没跑完的）")
    p.add_argument("--dry-run", action="store_true",
                   help="只拆分并打印每镜的 API 图，不提交、不拼接、不联网")
    _add_video_options(p)
    p.set_defaults(func=cmd_story)

    p = sub.add_parser(
        "project", parents=[common],
        help="项目模式：末帧接力的多镜短片（h3/projects/<name>.py）",
    )
    project_sub = p.add_subparsers(dest="project_command", required=True)

    # 子命令也挂 common：``h3 project run dragon-inn --verbose`` 这种写法
    # 和其它子命令保持一致（以前这里会报 unrecognized arguments）。
    pp = project_sub.add_parser("list", parents=[common], help="列出所有项目")
    pp.set_defaults(func=cmd_project_list)

    pp = project_sub.add_parser("show", parents=[common],
                                help="摊开一个项目的分镜与提示词")
    pp.add_argument("name", help="项目名（如 dragon-inn）")
    pp.add_argument("--prompts", action="store_true", help="连每镜的场景/运动/音效一起打出来")
    pp.set_defaults(func=cmd_project_show)

    pp = project_sub.add_parser(
        "assets", parents=[common], help="生成项目自带的资产底图（定妆照）")
    pp.add_argument("name", help="项目名（如 cyberpunk-duel）")
    pp.add_argument("--only", help="只跑指定 id，逗号分隔（如 A6,A7）")
    pp.add_argument("--skip", help="跳过指定 id，逗号分隔")
    pp.add_argument("--force", action="store_true", help="忽略已有产物，强制重跑")
    pp.add_argument("--seed-bump", type=int, default=0, help="seed 偏移量（用于换构图）")
    pp.add_argument("--dry-run", action="store_true", help="只打印 API 图，不提交、不联网")
    pp.set_defaults(func=cmd_project_assets)

    pp = project_sub.add_parser(
        "run", parents=[common],
        help="跑一个项目（逐镜末帧接力 → 拼接 → 响度归一化）")
    pp.add_argument("name", help="项目名（如 dragon-inn）")
    pp.add_argument("--from", dest="start", type=int, default=1,
                    help="从第几镜开始（1 起）。断点续跑用；越界直接报错")
    pp.add_argument("--limit", type=int, default=0,
                    help="最多跑几镜（在 --only/--skip 筛选之后）。0=全部")
    pp.add_argument("--only", help="只跑指定镜 id，逗号分隔（如 S03,S05）")
    pp.add_argument("--skip", help="跳过指定镜 id，逗号分隔")
    pp.add_argument("--force", action="store_true",
                    help="已有产物也重跑（改了提示词/返工时用；默认按输入指纹跳过）")
    pp.add_argument("--out", help="成片名前缀（默认用项目名）")
    pp.add_argument("--retries", type=int, default=3,
                    help="单镜最多尝试几次（含第一次；重试前会清队列 + 卸显存）")
    pp.add_argument("--no-assemble", action="store_true", help="只出片段，不拼成片")
    pp.add_argument("--restart-each-shot", action="store_true",
                    help="每镜之前重启一次 ComfyUI。8GB 卡上实测："
                         "一个新实例的第一张图能成，之后必 OOM；"
                         "每镜多约 45 秒换稳定")
    pp.add_argument("--dry-run", action="store_true",
                    help="只打印每镜的提示词，不提交、不联网")
    pp.add_argument("--qa", action="store_true",
                    help="成片后跑量化验收（静帧级镜头/跨镜色调漂移）；"
                         "需要 numpy + Pillow，不达标时退出码为 1")
    pp.set_defaults(func=cmd_project_run)

    p = sub.add_parser(
        "predict", parents=[common],
        help="开跑前预估耗时（读 work/history.jsonl + docs/05 基线，不连 ComfyUI）",
    )
    predict_target = p.add_mutually_exclusive_group()
    predict_target.add_argument("--project", help="预测某个项目（h3/projects/<name>.py）")
    predict_target.add_argument("--story", help="预测一段故事：先按规则拆分，再算 N 镜的耗时")
    predict_target.add_argument("--clip", action="store_true", help="预测单条 clip")
    p.add_argument("--limit", type=int, default=0, help="--story 的场景数上限（0=自动）")
    p.add_argument("--frames", type=int, default=clip_mod.CLIP_FRAMES,
                   help=f"--clip / --story 的每镜帧数（默认 {clip_mod.CLIP_FRAMES}）")
    p.add_argument("--ref", action="append", help="参考图路径，可重复（只用来数张数）")
    p.add_argument("--width", type=int, default=clip_mod.CLIP_IMAGE_RES[0],
                   help="首帧图宽度")
    p.add_argument("--height", type=int, default=clip_mod.CLIP_IMAGE_RES[1],
                   help="首帧图高度")
    p.add_argument("--skip-image", action="store_true",
                   help="--clip / --story 时跳过首帧图，只算视频")
    p.add_argument("--history", help="历史文件路径（默认 <work>/history.jsonl）")
    p.add_argument("--detail", action="store_true", help="逐个任务列出来，不只给阶段合计")
    p.add_argument("--json", action="store_true", help="输出 JSON（给脚本用）")
    p.set_defaults(func=cmd_predict)

    p = sub.add_parser(
        "web", parents=[common],
        help="起浏览器输入页（需 pip install fastapi uvicorn python-multipart）",
    )
    p.add_argument("--host", default="127.0.0.1", help="监听地址，默认只绑本地")
    p.add_argument("--port", type=int, default=8080, help="端口，默认 8080")
    p.add_argument("--token", default=None,
                   help="访问 token（默认读 H3_WEB_TOKEN；设了才启用访问控制）。"
                        "非本机监听时强烈建议设置，第一次用 /?token=… 打开")
    p.set_defaults(func=cmd_web)

    p = sub.add_parser("assemble", parents=[common], help="合成成片")
    p.add_argument("--out", help="输出路径")
    p.add_argument("--ffmpeg", help="ffmpeg 可执行文件路径")
    p.add_argument("--ffprobe", help="ffprobe 可执行文件路径")
    p.add_argument("--fade-in", type=float, default=0.5, help="开头淡入秒数")
    p.add_argument("--fade-out", type=float, default=0.5, help="结尾淡出秒数")
    p.add_argument("--aspect", type=float, default=assemble_mod.DEFAULT_ASPECT,
                   help="成片目标画幅比，如 2.35（0=不裁切，保留素材原始画幅）")
    p.add_argument("--audio-target-lufs", type=float,
                   default=assemble_mod.DEFAULT_AUDIO_TARGET_LUFS,
                   help="音频响度目标（LUFS）。0=不做归一化。"
                        "只往上抬且抬有限，保留剧本刻意安排的动态反差")
    p.add_argument("--title", help="叠加的片名（需要 --title-font）")
    p.add_argument("--title-font", help="字体文件路径（.ttf/.otf）")
    p.add_argument("--keep-temp", action="store_true", help="保留中间文件")
    p.set_defaults(func=cmd_assemble)

    p = sub.add_parser("contact", parents=[common], help="生成产物缩略图墙")
    p.set_defaults(func=cmd_contact)

    p = sub.add_parser("all", parents=[common], help="一条龙：资产 → 分镜 → 视频 → 成片")
    p.add_argument("--skip-video", action="store_true", help="只跑到分镜图")
    p.add_argument("--fade-in", type=float, default=0.5)
    p.add_argument("--fade-out", type=float, default=0.5)
    p.add_argument("--title")
    p.add_argument("--title-font")
    p.set_defaults(func=cmd_all)

    return parser


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        _echo("\n已中断。")
        return 130
    except ComfyError as exc:
        _echo(f"ComfyUI 错误: {exc}")
        block = advice_mod.explain(exc)
        if block:
            _echo("")
            _echo(block)
        return 1


if __name__ == "__main__":
    sys.exit(main())
