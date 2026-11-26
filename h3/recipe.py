"""可复现配方锁：记录每镜输入 + 产物 SHA，锁死后不再无声漂移。

两种「一样」：

* **Recipe Lock**：记录 seed / 提示词 hash / 参考图 hash / ref_max_side /
  尺寸 / 帧数 / 风格 / 产物 SHA；下次重算前后都能 `verify` 出哪一项变了。
* **Pinned Take**：``project lock`` 默认把镜头标成 pinned；runner 遇到
  pinned 镜头**只校验产物 SHA，不重新生成**。要换版本必须显式
  ``project unlock``，不会手滑重跑把成片换掉。

配方落在 ``work/clip/<项目名>.recipe.json``，不修改项目源码。
"""

from __future__ import annotations

import hashlib
import json
import platform
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from . import project as project_mod
from . import project_runner, prompts, styles
from .config import Settings

RECIPE_VERSION = 1
RECIPE_SUFFIX = ".recipe.json"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def recipe_path(settings: Settings, project_name: str) -> Path:
    return settings.clips_dir / f"{project_name}{RECIPE_SUFFIX}"


def _prefix(project: project_mod.Project) -> str:
    project_style = (
        prompts.DEFAULT_STYLE_PACK if project.style is None
        else prompts.resolve_style_pack(project.style)
    )
    return styles.with_style_suffix(
        project.name, project_style, explicit=project.style is not None,
    )


def _shot_style(project: project_mod.Project, shot: project_mod.ProjectShot):
    if shot.style:
        return prompts.resolve_style_pack(shot.style)
    if project.style is None:
        return prompts.DEFAULT_STYLE_PACK
    return prompts.resolve_style_pack(project.style)


def _ref_entries(
    project: project_mod.Project,
    shot: project_mod.ProjectShot,
    settings: Settings,
    prefix: str,
) -> list[dict]:
    entries: list[dict] = []
    index = project.shots.index(shot)
    for ref in shot.refs:
        if ref == "prev":
            if index == 0:
                entries.append({"ref": "prev", "path": None, "sha256": None})
                continue
            path = (
                project_runner.relay_dir(settings)
                / f"{prefix}-{project.shots[index - 1].id}-last.png"
            )
            entries.append({
                "ref": "prev",
                "path": path.name,
                "sha256": sha256_file(path) if path.is_file() else None,
            })
        else:
            path = settings.assets_dir / f"{ref}.png"
            entries.append({
                "ref": ref,
                "path": path.name,
                "sha256": sha256_file(path) if path.is_file() else None,
            })
    return entries


def shot_entry(
    project: project_mod.Project,
    shot: project_mod.ProjectShot,
    settings: Settings,
    prefix: str,
) -> dict:
    core = project_mod.shot_core(project, shot)
    from . import seeds as seeds_mod
    if shot.seed is not None:
        seed = shot.seed
    else:
        seed = seeds_mod.get_seed(settings, project.name, shot.id)
        if seed is None:
            seed = project_runner.clip_mod.derive_seed(core)
    style = _shot_style(project, shot)
    ref_max_side = (
        shot.ref_max_side if shot.ref_max_side is not None
        else settings.ref_max_side
    )
    video = settings.clips_dir / f"{prefix}-{shot.id}.mp4"
    image = settings.clips_dir / f"{prefix}-{shot.id}.png"
    return {
        "id": shot.id,
        "seed": seed,
        "core_sha256": sha256_text(core),
        "motion_sha256": sha256_text(shot.motion),
        "refs": _ref_entries(project, shot, settings, prefix),
        "ref_max_side": ref_max_side,
        "width": shot.width,
        "height": shot.height,
        "frames": shot.frames,
        "style": shot.style or project.style,
        "style_sha256": sha256_text(style.prompt),
        "video_sha256": sha256_file(video) if video.is_file() else None,
        "image_sha256": sha256_file(image) if image.is_file() else None,
        "pinned": True,
    }


def build_recipe(
    project: project_mod.Project,
    settings: Settings,
    *,
    shots: list[str] | None = None,
) -> dict:
    prefix = _prefix(project)
    wanted = {s.upper() for s in shots} if shots else None
    entries = {}
    for shot in project.shots:
        if wanted is not None and shot.id.upper() not in wanted:
            continue
        entries[shot.id] = shot_entry(project, shot, settings, prefix)
    if not entries:
        raise ValueError("没有选中任何镜头")
    return {
        "version": RECIPE_VERSION,
        "project": project.name,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "h3_version": __version__,
        "python": platform.python_version(),
        "host": platform.node(),
        "prefix": prefix,
        "film_sha256": (
            sha256_file(settings.clips_dir / f"{prefix}.mp4")
            if (settings.clips_dir / f"{prefix}.mp4").is_file() else None
        ),
        "shots": entries,
    }


def lock_project(
    project: project_mod.Project,
    settings: Settings,
    *,
    shots: list[str] | None = None,
) -> Path:
    path = recipe_path(settings, project.name)
    existing = load_recipe(settings, project.name) if shots else None
    fresh = build_recipe(project, settings, shots=shots)
    if existing is not None:
        # 只锁部分镜头时保留其他镜头的锁，不要整文件覆盖。
        existing.setdefault("shots", {}).update(fresh["shots"])
        existing["created"] = fresh["created"]
        existing["prefix"] = fresh["prefix"]
        recipe = existing
    else:
        recipe = fresh
    path.write_text(
        json.dumps(recipe, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def load_recipe(settings: Settings, project_name: str) -> dict | None:
    path = recipe_path(settings, project_name)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or "shots" not in data:
        return None
    return data


def pinned_shots(settings: Settings, project_name: str) -> set[str]:
    recipe = load_recipe(settings, project_name)
    if not recipe:
        return set()
    return {
        sid for sid, entry in recipe.get("shots", {}).items()
        if entry.get("pinned")
    }


def verify_shot(
    shot_id: str,
    current: dict,
    pinned: dict | None,
) -> list[str]:
    """比较当前输入/产物与锁定值，返回问题列表。"""
    problems: list[str] = []
    if pinned is None:
        return [f"{shot_id} 不在锁里"]
    for key in (
        "seed", "core_sha256", "motion_sha256", "refs", "ref_max_side",
        "width", "height", "frames", "style", "style_sha256",
    ):
        if current.get(key) != pinned.get(key):
            problems.append(f"{shot_id} 输入变化：{key}")
    for key in ("video_sha256", "image_sha256"):
        if pinned.get(key) is None:
            problems.append(f"{shot_id} 锁里没有 {key}")
        elif current.get(key) != pinned.get(key):
            problems.append(f"{shot_id} 产物变化：{key}")
    return problems


def verify_project(
    project: project_mod.Project,
    settings: Settings,
) -> tuple[list[str], dict | None]:
    """返回 ``(problems, recipe)``；空 problems = 完全一致。"""
    recipe = load_recipe(settings, project.name)
    if recipe is None:
        return [f"没有锁文件：{recipe_path(settings, project.name)}"], None
    prefix = _prefix(project)
    problems: list[str] = []
    for shot in project.shots:
        pinned = recipe.get("shots", {}).get(shot.id)
        if pinned is None:
            problems.append(f"{shot.id} 不在锁里")
            continue
        current = shot_entry(project, shot, settings, prefix)
        problems.extend(verify_shot(shot.id, current, pinned))
    film = settings.clips_dir / f"{prefix}.mp4"
    if recipe.get("film_sha256") is None:
        problems.append("锁里没有 film_sha256")
    elif not film.is_file():
        problems.append(f"成片缺失：{film.name}")
    elif sha256_file(film) != recipe.get("film_sha256"):
        problems.append("成片变化：film_sha256")
    return problems, recipe


def unlock_project(
    settings: Settings,
    project_name: str,
    *,
    shots: list[str] | None = None,
) -> int:
    """取消 pinned；``shots=None`` = 删除整个锁文件。"""
    path = recipe_path(settings, project_name)
    if not path.is_file():
        return 0
    if not shots:
        path.unlink()
        return 1
    recipe = load_recipe(settings, project_name)
    if recipe is None:
        return 0
    wanted = {s.upper() for s in shots}
    count = 0
    for sid, entry in recipe.get("shots", {}).items():
        if sid.upper() in wanted and entry.get("pinned"):
            entry["pinned"] = False
            count += 1
    path.write_text(
        json.dumps(recipe, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return count
