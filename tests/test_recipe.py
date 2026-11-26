"""配方锁（``h3.recipe``）的测试。"""

from __future__ import annotations

from h3 import recipe
from h3.config import Settings
from h3.project import Project, ProjectShot


def _project(core: str = "a woman walks") -> Project:
    return Project(
        name="demo", title="Demo",
        shots=(ProjectShot(id="S01", title="x", core=core, motion="walks"),),
    )


def _settings(tmp_path) -> Settings:
    settings = Settings(work_dir=tmp_path / "work")
    settings.ensure_dirs()
    settings.clips_dir.mkdir(parents=True, exist_ok=True)
    (settings.clips_dir / "demo.mp4").write_bytes(b"film" * 1000)
    return settings


def test_lock_then_verify_passes(tmp_path):
    settings = _settings(tmp_path)
    proj = _project()
    (settings.clips_dir / "demo-S01.mp4").write_bytes(b"video" * 1000)
    (settings.clips_dir / "demo-S01.png").write_bytes(b"image" * 1000)
    path = recipe.lock_project(proj, settings)
    assert path.is_file()
    problems, _ = recipe.verify_project(proj, settings)
    assert problems == []


def test_verify_detects_changed_input(tmp_path):
    settings = _settings(tmp_path)
    proj = _project()
    (settings.clips_dir / "demo-S01.mp4").write_bytes(b"video" * 1000)
    (settings.clips_dir / "demo-S01.png").write_bytes(b"image" * 1000)
    recipe.lock_project(proj, settings)
    changed = _project(core="a woman runs")
    problems, _ = recipe.verify_project(changed, settings)
    assert any("core_sha256" in p for p in problems)


def test_verify_detects_changed_output(tmp_path):
    settings = _settings(tmp_path)
    proj = _project()
    video = settings.clips_dir / "demo-S01.mp4"
    video.write_bytes(b"video" * 1000)
    (settings.clips_dir / "demo-S01.png").write_bytes(b"image" * 1000)
    recipe.lock_project(proj, settings)
    video.write_bytes(b"tampered" * 1000)
    problems, _ = recipe.verify_project(proj, settings)
    assert any("video_sha256" in p for p in problems)


def test_partial_lock_preserves_other_shots(tmp_path):
    settings = _settings(tmp_path)
    proj = Project(
        name="demo", title="Demo",
        shots=(
            ProjectShot(id="S01", title="a", core="a", motion="walks"),
            ProjectShot(id="S02", title="b", core="b", motion="walks"),
        ),
    )
    for sid in ("S01", "S02"):
        (settings.clips_dir / f"demo-{sid}.mp4").write_bytes(b"video" * 1000)
        (settings.clips_dir / f"demo-{sid}.png").write_bytes(b"image" * 1000)
    recipe.lock_project(proj, settings, shots=["S01"])
    recipe.lock_project(proj, settings, shots=["S02"])
    data = recipe.load_recipe(settings, "demo")
    assert set(data["shots"]) == {"S01", "S02"}
    assert recipe.unlock_project(settings, "demo", shots=["S01"]) == 1
    assert recipe.pinned_shots(settings, "demo") == {"S02"}

def test_seed_override_is_part_of_recipe(tmp_path):
    from h3 import seeds

    settings = _settings(tmp_path)
    proj = _project()
    (settings.clips_dir / "demo-S01.mp4").write_bytes(b"video" * 1000)
    (settings.clips_dir / "demo-S01.png").write_bytes(b"image" * 1000)
    seeds.set_seed(settings, "demo", "S01", 4242)
    recipe.lock_project(proj, settings)
    data = recipe.load_recipe(settings, "demo")
    assert data["shots"]["S01"]["seed"] == 4242
