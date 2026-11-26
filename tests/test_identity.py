"""身份复核图（``h3.identity``）的测试。"""

from __future__ import annotations

from PIL import Image

from h3 import identity
from h3.config import Settings
from h3.project import Character, Project, ProjectShot


def test_build_review_sheet_with_anchor_and_shots(tmp_path):
    settings = Settings(work_dir=tmp_path / "work")
    settings.ensure_dirs()
    settings.assets_dir.mkdir(parents=True, exist_ok=True)
    settings.clips_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (100, 50), (120, 100, 80)).save(
        settings.assets_dir / "A1.png"
    )
    for sid in ("S01", "S02"):
        Image.new("RGB", (100, 50), (140, 120, 100)).save(
            settings.clips_dir / f"demo-{sid}.png"
        )
    proj = Project(
        name="demo", title="Demo",
        shots=(
            ProjectShot(id="S01", title="a", core="a scene", motion="walks"),
            ProjectShot(id="S02", title="b", core="b scene", motion="walks"),
        ),
        characters=(Character(id="hero", look="a woman", anchor="A1"),),
    )
    dest = tmp_path / "sheet.png"
    identity.build_review_sheet(proj, settings, dest)
    assert dest.is_file()
    with Image.open(dest) as image:
        assert image.width > 0 and image.height > 0
