"""项目静态检查（``h3.lint``）与角色注入。"""

from __future__ import annotations

import pytest

from h3 import lint, project
from h3.project import Character, Project, ProjectShot, shot_core


def _project(*shots: ProjectShot, characters: tuple[Character, ...] = ()) -> Project:
    return Project(name="demo", title="演示", shots=shots, characters=characters)


def test_clean_project_passes():
    proj = _project(ProjectShot(id="S01", title="走", core="a woman walks", motion="she walks"))
    assert lint.lint_project(proj) == []


def test_negation_in_core_is_an_error():
    proj = _project(ProjectShot(id="S01", title="x", core="a hall with no people",
                                motion="camera drifts"))
    issues = lint.lint_project(proj)
    assert any(i.level == "error" and "否定词" in i.message for i in issues)


def test_placeholder_p2_with_one_ref_is_an_error():
    proj = _project(ProjectShot(
        id="S01", title="x", core="the same woman from {P2}", motion="she turns",
        refs=("prev",),
    ))
    # 第一镜 prev 本身就是 error；这里只找占位符那条
    assert any("只挂了 1 张参考图" in i.message for i in lint.lint_project(proj))


def test_unknown_asset_ref_is_an_error():
    proj = _project(ProjectShot(id="S01", title="x", core="a scene", motion="walks",
                                refs=("Z9",)))
    assert any("Z9" in i.message for i in lint.lint_project(proj))


def test_first_shot_cannot_relay():
    proj = _project(ProjectShot(id="S01", title="x", core="a scene", motion="walks",
                                refs=("prev",)))
    assert any("第一镜不能引用 prev" in i.message for i in lint.lint_project(proj))


def test_relay_at_out_of_range_is_rejected():
    with pytest.raises(ValueError, match="relay_at"):
        ProjectShot(id="S01", title="x", core="a scene", relay_at=1.5)


def test_character_look_is_injected_once():
    hero = Character(id="hero", look="a woman in a red coat and a silver pin")
    shot = ProjectShot(id="S01", title="x", core="a street at night",
                       motion="she walks", characters=("hero",))
    proj = _project(shot, characters=(hero,))
    text = shot_core(proj, shot)
    assert text.count(hero.look) == 1
    assert text.startswith("a street at night")


def test_character_look_not_duplicated_when_already_present():
    hero = Character(id="hero", look="a woman in a red coat")
    shot = ProjectShot(id="S01", title="x",
                       core="a woman in a red coat walks", motion="she walks",
                       characters=("hero",))
    proj = _project(shot, characters=(hero,))
    assert shot_core(proj, shot).count("a woman in a red coat") == 1


def test_unknown_character_is_rejected():
    with pytest.raises(ValueError, match="未定义的角色"):
        _project(ProjectShot(id="S01", title="x", core="a scene", motion="walks",
                             characters=("nobody",)))


def test_builtin_projects_pass_lint():
    for name in project.list_projects():
        issues = lint.lint_project(project.load_project(name))
        errors = [issue for issue in issues if issue.level == "error"]
        assert not errors, (name, [issue.render() for issue in errors])

def test_invalid_expected_motion_is_rejected():
    with pytest.raises(ValueError, match="expected_motion"):
        ProjectShot(id="S01", title="x", core="a scene", expected_motion="freeze")


def test_negative_ref_max_side_is_rejected():
    with pytest.raises(ValueError, match="ref_max_side"):
        ProjectShot(id="S01", title="x", core="a scene", ref_max_side=-1)

def test_weak_identity_description_without_characters_warns():
    proj = _project(ProjectShot(id="S01", title="x",
                                core="the same woman from {P1} turns",
                                motion="she turns"))
    issues = lint.lint_project(proj)
    assert any(i.level == "warn" and "相对身份" in i.message for i in issues)
