"""单镜 A/B：同一镜跑 N 个 seed，按运动量选最好的一版。

为什么单独做
------------
``--qa-retry`` 是「静帧才重拍」，它只保证「不是静帧」，不保证「这一版好看」。
动作镜头真正需要的是 **N 选一**：同提示词、同参考图，只换 seed，
量帧间差异，挑运动最充分的一版。

``h3 project ab`` 不碰正式产物；``--apply`` 才把选中的候选写回
``<prefix>-<shot>.mp4/png`` 并更新 manifest（下游镜头会因此过期）。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import clip as clip_mod
from . import assemble, manifest, project as project_mod, project_runner, prompts, qa, seeds, styles
from .client import ComfyClient
from .config import Settings


@dataclass(frozen=True)
class Candidate:
    index: int
    seed: int
    video: Path | None
    image: Path | None
    motion: float | None

    @property
    def score(self) -> float:
        return -1.0 if self.motion is None else self.motion


def candidate_seed(base: int, index: int, step: int = 101) -> int:
    """第 index 个候选的 seed。"""
    return (int(base) + int(index) * int(step)) % (2**31 - 1)


def pick_best(candidates: list[Candidate]) -> Candidate | None:
    """运动量最大的候选；并列取靠前的。"""
    ok = [c for c in candidates if c.video is not None]
    if not ok:
        return None
    return max(ok, key=lambda c: (c.score, -c.index))


def _resolve_refs(
    settings: Settings,
    project: project_mod.Project,
    shot: project_mod.ProjectShot,
    prefix: str,
) -> list[Path]:
    refs: list[Path] = []
    for ref in shot.refs:
        if ref == "prev":
            prev = project.shots[project.shots.index(shot) - 1]
            refs.append(project_runner.relay_dir(settings) / f"{prefix}-{prev.id}-last.png")
        else:
            refs.append(settings.assets_dir / f"{ref}.png")
    return refs


def generate_candidates(
    client: ComfyClient,
    settings: Settings,
    project: project_mod.Project,
    shot: project_mod.ProjectShot,
    *,
    count: int = 3,
    step: int = 101,
    ffmpeg: str | None = None,
    log=print,
) -> list[Candidate]:
    """跑 N 个候选，返回带运动量的列表。"""
    if count < 1:
        raise ValueError("count 至少为 1")
    index = project.shots.index(shot)
    style = (
        prompts.resolve_style_pack(shot.style) if shot.style
        else prompts.resolve_style_pack(project.style)
    )
    prefix = styles.with_style_suffix(
        project.name, style, explicit=project.style is not None,
    )
    core = project_mod.shot_core(project, shot)
    base_seed = shot.seed if shot.seed is not None else clip_mod.derive_seed(core)
    refs = _resolve_refs(settings, project, shot, prefix)
    ref_side = (
        shot.ref_max_side if shot.ref_max_side is not None
        else settings.ref_max_side
    )
    ffmpeg = ffmpeg or assemble.find_ffmpeg()
    out: list[Candidate] = []
    for i in range(count):
        seed = candidate_seed(base_seed, i, step)
        name = f"{prefix}-{shot.id}-ab{i}"
        log(f"  候选 {i + 1}/{count} seed={seed} -> {name}")
        result = clip_mod.run_clip(
            client, settings,
            core=core,
            name=name,
            refs=refs,
            frames=shot.frames,
            seed=seed,
            motion=shot.motion,
            video_prompt=project_runner.shot_video_prompt(
                shot, index + 1, style=style, core=core,
            ),
            soundscape=shot.sound or None,
            style=style,
            width=shot.width,
            height=shot.height,
            ref_max_side=ref_side,
            log=log,
        )
        motion = None
        if result.ok and result.video:
            try:
                metrics = qa.measure_video(ffmpeg, Path(result.video), settings.work_dir / "qa")
                motion = metrics.motion
            except Exception as exc:  # noqa: BLE001 - 量不出来不阻塞候选
                log(f"    运动量测量失败：{exc}")
        out.append(Candidate(
            index=i, seed=seed,
            video=Path(result.video) if result.video else None,
            image=Path(result.image) if result.image else None,
            motion=motion,
        ))
    return out


def apply_best(
    settings: Settings,
    project: project_mod.Project,
    shot: project_mod.ProjectShot,
    best: Candidate,
    *,
    ffmpeg: str | None = None,
    log=print,
) -> Path:
    """把选中的候选写回正式路径并更新 manifest。"""
    import shutil

    if best.video is None:
        raise ValueError("选中的候选没有视频")
    index = project.shots.index(shot)
    style = (
        prompts.resolve_style_pack(shot.style) if shot.style
        else prompts.resolve_style_pack(project.style)
    )
    prefix = styles.with_style_suffix(
        project.name, style, explicit=project.style is not None,
    )
    final_video = settings.clips_dir / f"{prefix}-{shot.id}.mp4"
    final_image = settings.clips_dir / f"{prefix}-{shot.id}.png"
    shutil.copy2(best.video, final_video)
    if best.image is not None:
        shutil.copy2(best.image, final_image)
    core = project_mod.shot_core(project, shot)
    key = project_runner._shot_fingerprint(
        settings, list(project.shots), index, prefix, shot, style, best.seed,
        core=core,
        ref_max_side=(
            shot.ref_max_side if shot.ref_max_side is not None
            else settings.ref_max_side
        ),
    )
    manifest.mark(settings.clips_dir, final_video.name, key)
    seeds.set_seed(settings, project.name, shot.id, best.seed)
    ffmpeg = ffmpeg or assemble.find_ffmpeg()
    project_runner.extract_last_frame(
        ffmpeg, final_video,
        project_runner.relay_dir(settings) / f"{prefix}-{shot.id}-last.png",
        at=shot.relay_at,
    )
    log(f"  已应用候选 {best.index}（seed={best.seed}）-> {final_video.name}")
    return final_video
