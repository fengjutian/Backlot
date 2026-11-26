"""项目机制（``h3 project``）的测试。

项目是**接力**流水线：镜 N 的视频末帧当镜 N+1 的唯一参考图。
这条链路上真正会翻车的地方有五处，这里逐个钉死：

1. **帧数必须落在 17k+5 网格** —— 越界直接被模型拒绝。
2. **底座解析** —— ``@default`` / ``@none`` / ``styles/`` 里的名字 / 路径。
3. **接力链的完整性** —— 除了第一镜，每镜都得声明 ``"prev"``；
   链尾的空镜必须**断开**（零参考图 + 换底座），否则上一镜末帧会把人带回来。
4. **底座里的「人物激活器」** —— 默认底座那句
   ``Peking opera inspired stylized martial poses`` 会把空镜拉出人物，
   空镜底座必须逐字删掉它、其余一字不动。
5. **提示词里不能有否定词** —— H3-Image 无负向通道，否定词会正向激活。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from h3 import clip, project, project_runner, prompts, runner

ROOT = Path(__file__).resolve().parent.parent

#: 场景描述专用的否定词检测（和 tests/test_clip.py 同一套）
NEGATION_PATTERN = re.compile(
    r"\b(no|not|without|never|avoid|excluded?|absent)\b",
    re.IGNORECASE,
)


@pytest.fixture(scope="module")
def dragon():
    """龙门客栈项目。"""
    return project.load_project("dragon-inn")


@pytest.fixture(scope="module", params=project.list_projects())
def any_project(request):
    """仓库里**每一个**项目。

    下面几条「铁律」不只对龙门客栈成立——否定词、空镜三件套、
    参考图占位符，任何新项目都得满足。所以这些检查是按项目参数化的。
    """
    return project.load_project(request.param)


# --------------------------------------------------------------------------
# 帧数网格
# --------------------------------------------------------------------------


@pytest.mark.parametrize("frames", [5, 22, 39, 56, 73, 90, 107])
def test_valid_frames_on_grid(frames):
    assert project.valid_frames(frames)


@pytest.mark.parametrize("frames", [0, 1, 12, 24, 38, 40, 55, 72, 74, 100])
def test_invalid_frames_rejected(frames):
    assert not project.valid_frames(frames)


def test_shot_rejects_off_grid_frames():
    with pytest.raises(ValueError, match="17k\\+5"):
        project.ProjectShot(id="S01", title="x", core="a scene", frames=40)


def test_shot_rejects_empty_core():
    with pytest.raises(ValueError, match="不能为空"):
        project.ProjectShot(id="S01", title="x", core="   ")


def test_shot_duration():
    shot = project.ProjectShot(id="S01", title="x", core="a", frames=39)
    assert shot.duration == pytest.approx(1.625, abs=0.001)


# --------------------------------------------------------------------------
# 底座解析
# --------------------------------------------------------------------------


def test_resolve_style_default_alias():
    assert prompts.resolve_style("@default") == prompts.STYLE_BIBLE


def test_resolve_style_none_alias():
    """``@none`` 是**明确**不要底座，和 ``None``（没指定）语义不同。"""
    assert prompts.resolve_style("@none") is None
    assert prompts.resolve_style(None) is None


def test_resolve_style_unknown_alias():
    with pytest.raises(ValueError, match="别名"):
        prompts.resolve_style("@nope")


def test_resolve_style_missing_file():
    with pytest.raises(FileNotFoundError):
        prompts.resolve_style("styles/does-not-exist-xyz")


def test_resolve_style_by_name_in_styles_dir():
    text = prompts.resolve_style("no-figures-wuxia")
    assert text
    assert "Peking opera" not in text


def test_styles_dir_can_be_overridden_for_installed_layout(monkeypatch, tmp_path):
    """装成 wheel 后底座在 <prefix>/share/h3/styles；H3_STYLES_DIR 也能显式覆盖。"""
    (tmp_path / "custom.txt").write_text("CUSTOM BASE", encoding="utf-8")
    monkeypatch.setenv("H3_STYLES_DIR", str(tmp_path))
    assert prompts.resolve_style("custom") == "CUSTOM BASE"


def test_resolve_style_by_path(tmp_path):
    path = tmp_path / "base.txt"
    path.write_text("A very distinctive style bible.\n", encoding="utf-8")
    assert prompts.resolve_style(str(path)) == "A very distinctive style bible."


def test_resolve_style_rejects_empty_file(tmp_path):
    path = tmp_path / "empty.txt"
    path.write_text("   \n", encoding="utf-8")
    with pytest.raises(ValueError, match="空的"):
        prompts.resolve_style(str(path))


def test_no_figures_style_is_bible_minus_the_person_activator():
    """空镜底座必须**只**删掉人物激活器，其余一字不动。

    多删一个字 = 风格漂移；少删一个 = 空镜里会冒出做京剧姿势的人。
    """
    bible = prompts.STYLE_BIBLE
    activator = "Peking opera inspired stylized martial poses"
    assert activator in bible
    text = prompts.resolve_style("no-figures-wuxia")
    expected = bible.replace(", " + activator + ".", ".")
    assert text == expected.strip()
    assert activator not in text


# --------------------------------------------------------------------------
# 项目加载
# --------------------------------------------------------------------------


def test_list_projects_finds_dragon_inn():
    assert "dragon_inn" in project.list_projects()


def test_load_project_by_normalized_name(dragon):
    """``dragon-inn`` 和 ``dragon_inn`` 是同一个项目。"""
    assert project.load_project("dragon_inn").name == dragon.name


def test_load_project_missing():
    with pytest.raises(FileNotFoundError):
        project.load_project("no-such-project")


def test_load_project_rejects_path_traversal():
    with pytest.raises(ValueError):
        project.load_project("../etc/passwd")


def test_project_shot_ids_unique(dragon):
    ids = [s.id for s in dragon.shots]
    assert len(ids) == len(set(ids))


def test_project_rejects_duplicate_shot_ids():
    shot = project.ProjectShot(id="S01", title="a", core="a")
    with pytest.raises(ValueError, match="重复"):
        project.Project(name="x", title="x", shots=(shot, shot))


def test_project_rejects_empty():
    with pytest.raises(ValueError, match="没有任何镜头"):
        project.Project(name="x", title="x", shots=())


def test_project_duration_and_timeline(dragon):
    assert dragon.total_frames == sum(s.frames for s in dragon.shots)
    assert dragon.duration == pytest.approx(dragon.total_frames / project.FPS, abs=0.001)
    timeline = dragon.timeline()
    assert len(timeline) == len(dragon.shots)
    assert timeline[0][0] == 0.0
    for (s0, e0, shot), (s1, _e1, _n) in zip(timeline, timeline[1:], strict=False):
        assert e0 == pytest.approx(s1, abs=0.001)
        assert e0 - s0 == pytest.approx(shot.duration, abs=0.001)


# --------------------------------------------------------------------------
# 接力链
# --------------------------------------------------------------------------


def test_first_shot_uses_asset_not_relay(dragon):
    """第一镜必须挂资产，不能挂 ``prev``（没有上一镜可接）。"""
    first = dragon.shots[0]
    assert first.refs and "prev" not in first.refs
    assert not first.relays
    assert first.asset_refs


def test_middle_shots_relay(dragon):
    """除了第一镜，每一镜都应该接力。"""
    for shot in dragon.shots[1:-1]:
        assert shot.relays, f"{shot.id} 没有接力"


def test_last_shot_breaks_the_chain(dragon):
    """链尾的空镜必须**断开**：零参考图 + 换底座。

    上一镜末帧里有人，不接就一定会把人带回来。
    """
    last = dragon.shots[-1]
    assert last.refs == ()
    assert not last.relays
    assert last.style == "no-figures-wuxia"


def test_no_figures_style_resolves():
    assert project.resolve_style("no-figures-wuxia") is not None


def test_continuity_phrase_present(dragon):
    """接力只锚定「画面里有这个人」，不写这句模型会重新决定她穿什么。"""
    phrase = "the same costume and the same firelight as the previous shot"
    texts = [s.core for s in dragon.shots]
    assert any(phrase in t for t in texts), "接力链里没有连续性声明"


def test_empty_shot_mentions_no_body_parts(any_project):
    """空镜里连「人」和身体部件都不能提——H3-Image 没有负向通道。

    按**单词**匹配——``handles``（刀柄）里含 ``hand``，那是器物不是人。
    """
    last = any_project.shots[-1]
    if not (last.style or "").startswith("no-figures"):
        pytest.skip("这个项目的最后一镜不是空镜（如特写收尾）")
    banned = ["man", "woman", "person", "people", "body", "hand", "face",
              "figure", "silhouette", "shadow", "figure"]
    low = last.core.lower()
    offenders = [w for w in banned if re.search(rf"\b{w}\b", low)]
    assert not offenders, f"空镜描述里出现了人物相关词：{offenders}"


def test_empty_shot_weapons_are_dropped_not_lying_crossed(any_project):
    """「描述一件武器」就会顺手画出拿着它的人。"""
    last = any_project.shots[-1]
    if not (last.style or "").startswith("no-figures"):
        pytest.skip("这个项目的最后一镜不是空镜（如特写收尾）")
    assert "dropped" in last.core
    assert "lying crossed" not in last.core


# --------------------------------------------------------------------------
# 否定词铁律
# --------------------------------------------------------------------------


def test_no_shot_core_contains_negation(any_project):
    """场景描述里不能出现否定词——H3-Image 无负向通道。"""
    offenders = []
    for shot in any_project.shots:
        found = NEGATION_PATTERN.findall(shot.core)
        if found:
            offenders.append(f"{shot.id}: {found}")
    assert not offenders, "场景描述里出现否定词：\n  " + "\n  ".join(offenders)


def test_shot_motion_contains_no_negation(any_project):
    """运动描述也是描述——否定词同样会反向激活。"""
    offenders = []
    for shot in any_project.shots:
        found = NEGATION_PATTERN.findall(shot.motion)
        if found:
            offenders.append(f"{shot.id}: {found}")
    assert not offenders, "运动描述里出现否定词：\n  " + "\n  ".join(offenders)


# --------------------------------------------------------------------------
# 参考图占位符：挂了就必须被引用
# --------------------------------------------------------------------------


def test_no_unresolved_picture_slot(any_project):
    """``{P1}`` / ``{P2}`` 必须全部换成 ``<Picture N>``。

    漏一个占位符，模型收到的是一段字面量 ``{P1}``，
    那一整张参考图就白挂了。
    """
    offenders = []
    for shot in any_project.shots:
        texts = clip.compose_clip_prompts(shot.core, refs_count=len(shot.refs))
        leftover = re.findall(r"\{P\d\}", texts.image)
        if leftover:
            offenders.append(f"{shot.id}: {leftover}")
    assert not offenders, "提示词里有没替换的占位符：\n  " + "\n  ".join(offenders)


def test_asset_refs_are_referenced_in_prompt(any_project):
    """**定妆照必须被点名**，否则模型不知道它是哪个人。

    这是实测踩到的坑：赛博剑客线第一镜挂了两张定妆照（A6 剑客 /
    A7 仿生战士），提示词里却一个 ``<Picture N>`` 都没写——
    模型收到两张图和一段文字，但**不知道哪张对应谁**。
    接力帧（``prev``）可以不点名：它提供的是场景和光线，
    模型会自然用上（龙门客栈镜 8 就是这么用的）。
    """
    offenders = []
    for shot in any_project.shots:
        if not shot.asset_refs:
            continue
        texts = clip.compose_clip_prompts(shot.core, refs_count=len(shot.refs))
        for pos, ref in enumerate(shot.refs, start=1):
            if ref == "prev":
                continue
            if f"<Picture {pos}>" not in texts.image:
                offenders.append(f"{shot.id}: {ref}（<Picture {pos}>）没被引用")
    assert not offenders, "定妆照挂上了但没在提示词里点名：\n  " + "\n  ".join(offenders)


def test_shot_asset_refs_are_declared_in_project(any_project):
    """镜引用的资产 id 必须在项目的 ``asset_refs`` 里声明。"""
    declared = set(any_project.asset_refs)
    offenders = []
    for shot in any_project.shots:
        for ref in shot.asset_refs:
            if ref not in declared:
                offenders.append(f"{shot.id}: {ref}")
    assert not offenders, "镜引用了未声明的资产：\n  " + "\n  ".join(offenders)


def test_style_bible_negations_are_allowed():
    """底座里的 ``no CGI`` / ``not anime`` 是**风格排除**，合法。"""
    assert "no CGI" in prompts.STYLE_BIBLE
    assert "not anime" in prompts.STYLE_BIBLE


# --------------------------------------------------------------------------
# 视频提示词
# --------------------------------------------------------------------------


def test_build_video_prompt_keeps_music():
    """模板把 ``no music.`` 和 ``non_diegetic_music: N/A`` 写死了，
    所以要配乐只能自己拼。"""
    text = project_runner.build_video_prompt(
        3, "a woman raises a sword", "wind and blade ring", "a low erhu drone"
    )
    assert "integrated_multimodal_description: [Shot 3]" in text
    assert "overall_soundscape: wind and blade ring." in text
    assert "non_diegetic_music: a low erhu drone." in text
    assert "no music" not in text
    assert "non_diegetic_music: N/A" not in text


def test_build_video_prompt_substitutes_picture_placeholders():
    """``video_prompt=`` 那条路**跳过** ``substitute_pictures``，
    所以 ``{P1}`` 必须自己换成 ``<Picture 1>``。"""
    text = project_runner.build_video_prompt(1, "the same woman from {P1}", "", "")
    assert "<Picture 1>" in text
    assert "{P1}" not in text


def test_shot_video_prompt_none_without_sound_or_music():
    shot = project.ProjectShot(id="S01", title="x", core="a scene")
    assert project_runner.shot_video_prompt(shot, 1) is None


def test_shot_video_prompt_uses_motion():
    shot = project.ProjectShot(
        id="S01", title="x", core="a scene", motion="the camera pushes in",
        music="a drum pulse",
    )
    text = project_runner.shot_video_prompt(shot, 2)
    assert text is not None
    assert "a scene, the camera pushes in" in text
    assert "[Shot 2]" in text


def test_shot_video_prompt_override_is_verbatim():
    """给了 ``video_prompt`` 就原样使用，一个字都不动。"""
    shot = project.ProjectShot(
        id="S01", title="x", core="a", video_prompt="EXACTLY THIS",
    )
    assert project_runner.shot_video_prompt(shot, 1) == "EXACTLY THIS"


# --------------------------------------------------------------------------
# 首帧图提示词
# --------------------------------------------------------------------------


def test_shot_image_prompt_has_one_picture_slot(dragon):
    """挂一张参考图时，``{P1}`` 要变成 ``<Picture 1>``。"""
    first = dragon.shots[0]
    texts = clip.compose_clip_prompts(first.core, refs_count=1)
    assert "<Picture 1>" in texts.image
    assert "{P1}" not in texts.image


def test_shot_image_prompt_reuses_bible_verbatim(dragon):
    """底座逐字复用——改一个字全片就飘。"""
    first = dragon.shots[0]
    texts = clip.compose_clip_prompts(first.core, refs_count=1)
    assert prompts.STYLE_BIBLE in texts.image


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_project_shot_and_asset_share_media_spec():
    """资产和镜头共用同一套「画面规格」字段，别再各写一遍。"""
    import dataclasses

    from h3 import plan
    from h3.media import MediaSpec

    assert issubclass(plan.Asset, MediaSpec)
    assert issubclass(project.ProjectShot, MediaSpec)
    names = {field.name for field in dataclasses.fields(MediaSpec)}
    for field_name in ("id", "title", "width", "height", "seed", "refs", "style", "note"):
        assert field_name in names


def test_cli_project_parser_has_list_show_run():
    from h3 import cli

    parser = cli.build_parser()
    args = parser.parse_args(["project", "run", "dragon-inn", "--from", "3"])
    assert args.command == "project"
    assert args.project_command == "run"
    assert args.name == "dragon-inn"
    assert args.start == 3


def test_cli_project_list_runs(capsys):
    from h3 import cli

    assert cli.main(["project", "list"]) == 0
    out = capsys.readouterr().out
    assert "dragon-inn" in out


def test_cli_project_show_runs(capsys):
    from h3 import cli

    assert cli.main(["project", "show", "dragon-inn"]) == 0
    out = capsys.readouterr().out
    assert "S01" in out
    assert "S12" in out


def test_cli_project_show_unknown_fails(capsys):
    from h3 import cli

    assert cli.main(["project", "show", "nope"]) == 1
    assert "失败" in capsys.readouterr().out


def test_cli_style_flag_resolves():
    from h3 import cli

    parser = cli.build_parser()
    args = parser.parse_args(["clip", "a scene", "--style", "@none"])
    assert cli._style_from_args(args) is None
    args = parser.parse_args(["clip", "a scene"])
    assert cli._style_from_args(args) == prompts.STYLE_BIBLE
    args = parser.parse_args(["clip", "a scene", "--style", "no-figures-wuxia"])
    assert cli._style_from_args(args) == prompts.resolve_style("no-figures-wuxia")


# --------------------------------------------------------------------------
# 项目自带资产
# --------------------------------------------------------------------------


def test_project_rejects_duplicate_asset_ids():
    from h3.assets import Asset

    asset = Asset(id="A6", title="x", width=2048, height=2048, seed=1, prompt="p")
    shot = project.ProjectShot(id="S01", title="a", core="a")
    with pytest.raises(ValueError, match="资产 id 重复"):
        project.Project(name="x", title="x", shots=(shot,),
                        assets=(asset, asset))


def test_project_asset_lookup():
    """``Project.asset()`` 按 id 找资产定义。"""
    cyber = project.load_project("cyberpunk-duel")
    asset = cyber.asset("A6")
    assert asset is not None
    assert asset.id == "A6"
    assert cyber.asset("A999") is None


def test_project_assets_share_the_project_style(any_project):
    """**定妆照和成片必须共用同一份底座**——不然调子会飘。

    底座换了，定妆照和成片的调子就分家了：脸认准了，但第一镜的
    光线、色温和画风跟定妆照不是一个世界，模型会把人物重掷一遍。
    """
    for asset in any_project.assets:
        assert asset.style == any_project.style, (
            f"{asset.id} 的底座和项目底座不一致："
            f"{asset.style} vs {any_project.style}"
        )


def test_asset_prompt_contains_no_negation(any_project):
    """资产图也是生成图——否定词照样反向激活。"""
    offenders = []
    for asset in any_project.assets:
        found = NEGATION_PATTERN.findall(asset.prompt)
        if found:
            offenders.append(f"{asset.id}: {found}")
    assert not offenders, "资产描述里出现否定词：\n  " + "\n  ".join(offenders)


def test_asset_prompt_uses_its_own_style(any_project):
    """资产的底座是**逐字**拼进去的。"""
    for asset in any_project.assets:
        text = runner.asset_prompt(asset)
        expected = (prompts.STYLE_BIBLE if asset.style is None
                    else prompts.resolve_style(asset.style))
        assert expected in text


def test_asset_prompt_has_no_unresolved_picture_slot(any_project):
    """资产也走 ``{P1}`` 占位规则。"""
    for asset in any_project.assets:
        text = runner.asset_prompt(asset)
        assert not re.findall(r"\{P\d\}", text), f"{asset.id} 有没替换的占位符"


def test_run_assets_defaults_to_plan_assets():
    """不传 ``assets`` 时还是《空山剑影》那张表——不能被改坏。"""
    from h3 import plan

    assert plan.ASSETS[0].id == "A1"
    assert len(plan.ASSETS) == 5


def test_cli_project_assets_parser():
    from h3 import cli

    parser = cli.build_parser()
    args = parser.parse_args(
        ["project", "assets", "cyberpunk-duel", "--only", "A6,A7"]
    )
    assert args.command == "project"
    assert args.project_command == "assets"
    assert args.name == "cyberpunk-duel"
    assert args.only == "A6,A7"


def test_cli_project_assets_without_assets_fails(tmp_path, capsys):
    """没自带资产的项目要**说清楚**，而不是悄悄去生成 plan 的资产。"""
    from h3 import cli

    assert cli.main([
        "project", "assets", "dragon-inn", "--work-dir", str(tmp_path),
    ]) == 1
    assert "没有自带资产" in capsys.readouterr().out


def test_cli_project_assets_dry_run(capsys, monkeypatch):
    from h3 import cli

    # 不连 ComfyUI——dry-run 根本不提交。
    monkeypatch.setattr(cli, "_client", lambda settings: object())
    assert cli.main(["project", "assets", "cyberpunk-duel", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "A6" in out
    assert "A7" in out
    assert "cyberpunk-blade-runner" in out


# --------------------------------------------------------------------------
# 运行器：分段跑不许覆盖成片
# --------------------------------------------------------------------------


def _three_shot_project():
    """一个不依赖真实资产的 3 镜项目（测试运行器用）。"""
    shots = tuple(
        project.ProjectShot(id=f"S{i:02d}", title=f"镜 {i}", core=f"a scene {i}", frames=39)
        for i in (1, 2, 3)
    )
    return project.Project(name="fake", title="Fake", shots=shots)


@pytest.fixture
def run_env(monkeypatch, tmp_path):
    """把 run_project 的外设全部换成假的：ComfyUI、ffmpeg、拼接、响度。"""
    from types import SimpleNamespace

    from h3.config import Settings

    settings = Settings(work_dir=tmp_path / "work", comfy_root=tmp_path / "comfy")
    concat_calls: list[tuple[list[Path], Path]] = []
    logs: list[str] = []
    fail_ids: set[str] = set()
    clip_calls: list[dict] = []

    def fake_run_clip(client, s, *, core, name, frames, **kwargs):
        clip_calls.append({"name": name, "core": core, "frames": frames, **kwargs})
        if any(name.endswith(f"-{sid}") for sid in fail_ids):
            return SimpleNamespace(ok=False, detail="boom", image=None, video=None)
        video = s.clips_dir / f"{name}.mp4"
        image = s.clips_dir / f"{name}.png"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"x" * 2048)
        image.write_bytes(b"x" * 2048)
        return SimpleNamespace(ok=True, detail="", image=image, video=video)

    def fake_concat(videos, dest, **kwargs):
        concat_calls.append((list(videos), Path(dest)))
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(b"film")
        return Path(dest)

    monkeypatch.setattr(project_runner, "clear_queue", lambda *a, **k: 0)
    monkeypatch.setattr(project_runner, "wait_ready", lambda *a, **k: True)
    monkeypatch.setattr(project_runner, "_pull_relay", lambda *a, **k: None)
    monkeypatch.setattr(project_runner.clip_mod, "run_clip", fake_run_clip)
    monkeypatch.setattr(project_runner.assemble_mod, "find_ffmpeg", lambda *a, **k: "ffmpeg")
    monkeypatch.setattr(project_runner.assemble_mod, "measure_loudness", lambda *a, **k: -20.0)
    monkeypatch.setattr(project_runner.clip_mod, "normalize_audio", lambda *a, **k: 0.0)

    from h3 import storyboard

    monkeypatch.setattr(storyboard, "concat_scenes", fake_concat)

    return {
        "settings": settings,
        "concat_calls": concat_calls,
        "logs": logs,
        "fail_ids": fail_ids,
        "clip_calls": clip_calls,
    }


def test_partial_run_never_overwrites_the_film(run_env):
    """``--from/--limit`` 分段跑只出片段，**不许**写 ``<prefix>.mp4``。

    这是真踩过的坑：分段跑把本次窗口内的几镜拼到成片同名路径，
    一次续跑就把 12 镜成片覆盖成 4 镜残片。
    """
    env = run_env
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(),
        start=2, limit=1, log=env["logs"].append,
    )

    assert [s.id for s in result.shots if s.ok] == ["S02"]
    assert env["concat_calls"] == []
    assert result.video is None
    assert any("不拼接成片" in line for line in env["logs"])


def test_full_run_still_assembles(run_env):
    """全量跑照旧拼接——护栏不能把正常路径也挡掉。"""
    env = run_env
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(), log=env["logs"].append,
    )

    assert len(env["concat_calls"]) == 1
    videos, dest = env["concat_calls"][0]
    assert [Path(v).name for v in videos] == ["fake-S01.mp4", "fake-S02.mp4", "fake-S03.mp4"]
    assert dest == env["settings"].clips_dir / "fake.mp4"
    assert result.video == dest


def test_full_run_with_a_failed_shot_does_not_assemble(run_env):
    """全量跑但有一镜失败：仍然不成片（残片没有意义）。"""
    env = run_env
    env["fail_ids"].add("S02")
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(),
        retries=1, log=env["logs"].append,
    )

    assert env["concat_calls"] == []
    assert result.video is None
    assert [s.id for s in result.failed] == ["S02"]


def test_shot_failure_is_retried_then_succeeds(run_env, monkeypatch):
    """OOM 是随机的：同一镜第一次失败、清队列卸显存后重试应当继续。"""
    from types import SimpleNamespace

    env = run_env
    monkeypatch.setattr(project_runner.time, "sleep", lambda *_: None)
    monkeypatch.setattr(project_runner, "release_vram", lambda *a, **k: None)

    attempts = {"n": 0}
    fallback = project_runner.clip_mod.run_clip

    def flaky(client, settings, *, core, name, frames, **kwargs):
        if name.endswith("-S02") and attempts["n"] == 0:
            attempts["n"] += 1
            return SimpleNamespace(ok=False, detail="CUDA out of memory",
                                   image=None, video=None)
        return fallback(client, settings, core=core, name=name, frames=frames, **kwargs)

    monkeypatch.setattr(project_runner.clip_mod, "run_clip", flaky)
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(),
        retries=2, log=env["logs"].append,
    )

    assert [s.id for s in result.shots if s.ok] == ["S01", "S02", "S03"]
    assert attempts["n"] == 1
    assert any("重试 2/2" in line for line in env["logs"])


def test_qa_report_is_attached_when_enabled(run_env, monkeypatch):
    from h3 import qa

    env = run_env
    report = qa.QaReport([
        qa.ShotMetrics("S01", 39, 5.0, 6.0, 100.0, (120.0, 120.0, 120.0)),
    ])
    monkeypatch.setattr(qa, "evaluate", lambda *a, **k: report)
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(), qa=True, log=env["logs"].append,
    )

    assert result.qa is report
    assert result.qa_ok is True
    assert any("QA：" in line for line in env["logs"])


def test_qa_dependency_error_does_not_block_the_film(run_env, monkeypatch):
    """QA 是可选依赖：缺 numpy/Pillow 只记一笔，成片不能因此作废。"""
    from h3 import qa

    env = run_env

    def boom(*args, **kwargs):
        raise qa.QaDependencyError("量化验收需要 numpy；安装：pip install numpy")

    monkeypatch.setattr(qa, "evaluate", boom)
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(), qa=True, log=env["logs"].append,
    )

    assert result.video is not None
    assert result.qa is None
    assert "numpy" in result.qa_error
    assert any("QA 跳过" in line for line in env["logs"])


# --------------------------------------------------------------------------
# 草稿模式 / 镜头级 QA 重拍
# --------------------------------------------------------------------------


def _relay_project():
    """两镜接力项目：S02 的参考图是 S01 的末帧。"""
    return project.Project(
        name="fake", title="Fake",
        shots=(
            project.ProjectShot(id="S01", title="起", core="a scene", frames=39),
            project.ProjectShot(id="S02", title="接", core="another scene", frames=39,
                                refs=("prev",)),
        ),
    )


def test_draft_skips_first_frame_for_relay_shots(run_env, monkeypatch):
    """草稿模式：接力镜头只跑视频，首帧直接用上一镜末帧。"""
    env = run_env
    settings = env["settings"]
    settings.ensure_dirs()

    def fake_pull(ffmpeg, relay, prefix, shot, video, log):
        relay.mkdir(parents=True, exist_ok=True)
        (relay / f"{prefix}-{shot.id}-last.png").write_bytes(b"png")

    monkeypatch.setattr(project_runner, "_pull_relay", fake_pull)
    result = project_runner.run_project(
        None, settings, _relay_project(), draft=True, log=env["logs"].append,
    )

    calls = env["clip_calls"]
    assert calls[0]["skip_image"] is False          # 首镜没有上一帧可接
    assert calls[1]["skip_image"] is True           # 接力镜跳过首帧图
    assert all("-draft" in call["name"] for call in calls)

    prefix = calls[0]["name"].rsplit("-S01", 1)[0]
    assert prefix.endswith("-draft")
    assert (settings.clips_dir / f"{prefix}-S02.png").is_file()

    assert len(env["concat_calls"]) == 1
    _videos, dest = env["concat_calls"][0]
    assert dest.name == f"{prefix}.mp4"
    assert result.video == dest


def test_qa_retry_rerolls_static_shot(run_env, monkeypatch):
    """帧间差异 < 2.0 时自动换 seed 重拍一次，并记下重拍次数。"""
    from h3 import qa

    env = run_env
    motions = iter([1.0, 5.0])

    def fake_measure(ffmpeg, video, work, keep=None, *, label=None):
        return qa.ShotMetrics("S01", 39, next(motions), 6.0, 100.0, (120.0, 120.0, 120.0))

    monkeypatch.setattr(qa, "measure_video", fake_measure)
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(),
        only=["S01"], qa_retry=1, log=env["logs"].append,
    )

    calls = [call for call in env["clip_calls"] if call["name"].endswith("-S01")]
    assert len(calls) == 2
    assert calls[1]["seed"] == calls[0]["seed"] + 101
    assert "continuous movement" in calls[1]["motion"]
    shot = result.shots[0]
    assert shot.ok
    assert shot.qa_attempts == 1
    assert shot.qa_motion == 5.0


def test_qa_retry_skips_cleanly_without_deps(run_env, monkeypatch):
    """缺 numpy/Pillow 时只提示一次，不重拍、也不阻塞出片。"""
    from h3 import qa

    env = run_env

    def boom(*args, **kwargs):
        raise qa.QaDependencyError("量化验收需要 numpy；安装：pip install numpy")

    monkeypatch.setattr(qa, "measure_video", boom)
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(),
        only=["S01"], qa_retry=2, log=env["logs"].append,
    )

    assert len(env["clip_calls"]) == 1
    assert result.shots[0].ok
    assert any("QA 跳过" in line for line in env["logs"])


# --------------------------------------------------------------------------
# 续跑 / 返工：--only / --skip / --force + 输入指纹
# --------------------------------------------------------------------------


def _counting_run_clip(monkeypatch):
    """把 fixture 里的假 run_clip 再包一层，数它被调了几次。"""
    calls: list[str] = []
    original = project_runner.clip_mod.run_clip

    def wrapper(client, settings, *, core, name, frames, **kwargs):
        calls.append(name)
        return original(client, settings, core=core, name=name,
                        frames=frames, **kwargs)

    monkeypatch.setattr(project_runner.clip_mod, "run_clip", wrapper)
    return calls


def test_only_filters_the_shot_list(run_env):
    env = run_env
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(),
        only=["S02"], log=env["logs"].append,
    )

    assert [s.id for s in result.shots] == ["S02"]
    assert env["concat_calls"] == [], "只跑一镜不许拼成片"


def test_skip_filters_the_shot_list(run_env):
    env = run_env
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(),
        skip=["S02"], log=env["logs"].append,
    )

    assert [s.id for s in result.shots] == ["S01", "S03"]
    assert env["concat_calls"] == []


def test_second_run_skips_unchanged_shots(run_env, monkeypatch):
    env = run_env
    calls = _counting_run_clip(monkeypatch)

    project_runner.run_project(
        None, env["settings"], _three_shot_project(), log=env["logs"].append,
    )
    assert len(calls) == 3

    again = project_runner.run_project(
        None, env["settings"], _three_shot_project(), log=env["logs"].append,
    )
    assert len(calls) == 3, "参数没变不该重跑"
    assert all("参数一致" in s.message for s in again.shots)


def test_changed_prompt_reruns_only_that_shot(run_env, monkeypatch):
    env = run_env
    calls = _counting_run_clip(monkeypatch)
    project_runner.run_project(
        None, env["settings"], _three_shot_project(), log=env["logs"].append,
    )

    original = _three_shot_project()
    changed_shots = (
        original.shots[0],
        project.ProjectShot(id="S02", title="镜 2", core="a different scene", frames=39),
        original.shots[2],
    )
    changed = project.Project(name="fake", title="Fake", shots=changed_shots)

    project_runner.run_project(
        None, env["settings"], changed, log=env["logs"].append,
    )

    assert calls == ["fake-S01", "fake-S02", "fake-S03", "fake-S02"]


def test_force_reruns_even_when_fingerprint_matches(run_env, monkeypatch):
    env = run_env
    calls = _counting_run_clip(monkeypatch)
    project_runner.run_project(
        None, env["settings"], _three_shot_project(), only=["S01"],
        log=env["logs"].append,
    )
    assert calls == ["fake-S01"]

    project_runner.run_project(
        None, env["settings"], _three_shot_project(), only=["S01"], force=True,
        log=env["logs"].append,
    )
    assert calls == ["fake-S01", "fake-S01"]


def test_old_artifact_without_fingerprint_is_skipped_with_a_hint(run_env):
    env = run_env
    clips = env["settings"].clips_dir
    clips.mkdir(parents=True, exist_ok=True)
    (clips / "fake-S01.mp4").write_bytes(b"x" * 2048)

    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(), only=["S01"],
        log=env["logs"].append,
    )

    assert result.shots[0].ok
    assert "没有指纹" in result.shots[0].message
    assert any("没有指纹" in line for line in env["logs"])


def test_start_out_of_range_raises(run_env):
    with pytest.raises(ValueError, match="超出镜头数"):
        project_runner.run_project(
            None, run_env["settings"], _three_shot_project(), start=9,
            log=run_env["logs"].append,
        )


def test_dry_run_needs_no_comfy_and_skips_manifest(run_env, monkeypatch):
    """dry-run 只拼提示词：不调用 clear_queue、不跑 run_clip。"""
    env = run_env
    called: list[str] = []
    monkeypatch.setattr(project_runner, "clear_queue",
                        lambda *a, **k: called.append("clear") or 0)

    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(), dry_run=True,
        log=env["logs"].append,
    )

    assert result.ok
    assert called == []
    assert any("首帧图提示词" in line for line in env["logs"])


def test_cyberpunk_project_video_header_uses_style_pack():
    """回归：cyberpunk 项目的视频头部曾被写死成 King Hu 武侠。"""
    from h3 import prompts

    pack = prompts.resolve_style_pack("cyberpunk-blade-runner")
    shot = project.ProjectShot(
        id="S01", title="t", core="rain-soaked neon arcade",
        frames=39, sound="rain on metal",
    )

    text = project_runner.shot_video_prompt(shot, 1, style=pack)

    assert text is not None
    assert "1982 analog science-fiction" in text
    assert "King Hu" not in text


def test_project_style_suffix_isolates_artifacts(run_env, monkeypatch):
    env = run_env
    calls: list[str] = []
    original = project_runner.clip_mod.run_clip

    def wrapper(client, settings, *, core, name, frames, **kwargs):
        calls.append(name)
        return original(client, settings, core=core, name=name,
                        frames=frames, **kwargs)

    monkeypatch.setattr(project_runner.clip_mod, "run_clip", wrapper)
    project_with_style = project.Project(
        name="fake", title="Fake", style="noir-1940s",
        shots=(project.ProjectShot(id="S01", title="t", core="rain street", frames=39),),
    )

    project_runner.run_project(
        None, env["settings"], project_with_style, only=["S01"],
        log=env["logs"].append,
    )

    assert calls == ["fake@noir-1940s-S01"]


def test_cancel_before_first_shot_skips_everything(run_env):
    """网页端「取消」：在镜头边界停下，不提交、不拼片。"""
    env = run_env
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(),
        should_stop=lambda: True, log=env["logs"].append,
    )
    assert result.cancelled
    assert result.shots == []
    assert env["concat_calls"] == []
    assert env["clip_calls"] == []


def test_on_shot_callback_fires_per_shot(run_env):
    env = run_env
    seen = []
    result = project_runner.run_project(
        None, env["settings"], _three_shot_project(),
        only=["S01"], on_shot=seen.append, log=env["logs"].append,
    )
    assert [s.id for s in seen] == ["S01"]
    assert seen[0].ok
    assert result.shots[0].id == "S01"

def test_extract_last_frame_honours_relay_at(tmp_path, monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        Path(args[-1]).write_bytes(b"png")
        calls.append(args)

    monkeypatch.setattr(project_runner.subprocess, "run", fake_run)
    dest = tmp_path / "last.png"
    project_runner.extract_last_frame("ffmpeg", tmp_path / "v.mp4", dest, at=-0.6)
    assert "-0.600" in calls[0]
    assert dest.is_file()


def test_pull_relay_uses_each_shots_relay_at(tmp_path, monkeypatch):
    seen = []

    def fake_extract(ffmpeg, video, dest, at=-0.08):
        seen.append(at)
        return dest

    monkeypatch.setattr(project_runner, "extract_last_frame", fake_extract)
    shot = project.ProjectShot(id="S02", title="x", core="a scene", motion="walks",
                               relay_at=-0.5)
    project_runner._pull_relay("ffmpeg", tmp_path, "demo", shot, tmp_path / "v.mp4",
                               lambda _s: None)
    assert seen == [-0.5]

def test_fingerprint_includes_ref_max_side(tmp_path):
    """改 --ref-max-side 会改变画面，必须让断点续跑失效。"""
    from h3.config import Settings

    shot = project.ProjectShot(id="S01", title="x", core="a scene", motion="walks")
    a = Settings(work_dir=tmp_path, ref_max_side=0)
    b = Settings(work_dir=tmp_path, ref_max_side=1024)
    key_a = project_runner._shot_fingerprint(
        a, [shot], 0, "demo", shot, None, 1,
    )
    key_b = project_runner._shot_fingerprint(
        b, [shot], 0, "demo", shot, None, 1,
    )
    assert key_a != key_b

def test_still_shot_is_not_qa_retried(run_env, monkeypatch):
    """expected_motion="still" 的镜头只量、不重拍。"""
    from h3 import qa

    env = run_env
    monkeypatch.setattr(
        qa, "measure_video",
        lambda *a, **k: qa.ShotMetrics("S01", 39, 1.0, 1.0, 100.0, (100, 100, 100)),
    )
    proj = project.Project(
        name="fake", title="Fake",
        shots=(project.ProjectShot(id="S01", title="亮相", core="a pose",
                                   motion="she holds", expected_motion="still"),),
    )
    result = project_runner.run_project(
        None, env["settings"], proj, qa_retry=2, log=env["logs"].append,
    )
    assert len(env["clip_calls"]) == 1
    assert result.shots[0].ok
    assert result.shots[0].qa_attempts == 0
    assert result.shots[0].qa_motion == 1.0
    assert any("有意静止" in line for line in env["logs"])


def test_shot_ref_max_side_override_reaches_run_clip(run_env):
    env = run_env
    proj = project.Project(
        name="fake", title="Fake",
        shots=(project.ProjectShot(id="S01", title="x", core="a scene",
                                   motion="walks", ref_max_side=768),),
    )
    project_runner.run_project(None, env["settings"], proj, log=env["logs"].append)
    assert env["clip_calls"][0]["ref_max_side"] == 768

def test_video_res_defaults_to_none():
    shot = project.ProjectShot(id="S01", title="x", core="a scene")
    assert shot.video_res is None


def test_video_res_must_be_multiple_of_32():
    with pytest.raises(ValueError):
        project.ProjectShot(id="S01", title="x", core="a scene",
                            video_res=(1000, 576))
    shot = project.ProjectShot(id="S01", title="x", core="a scene",
                               video_res=(1024, 576))
    assert shot.video_res == (1024, 576)


def test_shot_video_res_reaches_run_clip(run_env):
    env = run_env
    proj = project.Project(
        name="fake", title="Fake",
        shots=(project.ProjectShot(id="S01", title="x", core="a scene",
                                   motion="walks", video_res=(1024, 576)),),
    )
    project_runner.run_project(None, env["settings"], proj, log=env["logs"].append)
    assert env["clip_calls"][0]["video_res"] == (1024, 576)


def test_seed_bump_offsets_derived_seed(run_env):
    env = run_env
    shot = project.ProjectShot(id="S01", title="x", core="a scene", motion="walks")
    proj = project.Project(name="fake", title="Fake", shots=(shot,))
    project_runner.run_project(
        None, env["settings"], proj, seed_bump=17, log=env["logs"].append,
    )
    base = project_runner.clip_mod.derive_seed(shot.core)
    assert env["clip_calls"][0]["seed"] == (base + 17) % (2**31 - 1)

def test_pinned_shot_skips_generation_and_verifies_hash(run_env):
    """锁定的镜头只校验，不重新生成。"""
    from h3 import recipe

    env = run_env
    shot = project.ProjectShot(id="S01", title="x", core="a scene", motion="walks")
    proj = project.Project(name="demo", title="Demo", shots=(shot,))
    env["settings"].clips_dir.mkdir(parents=True, exist_ok=True)
    (env["settings"].clips_dir / "demo-S01.mp4").write_bytes(b"video" * 1000)
    (env["settings"].clips_dir / "demo-S01.png").write_bytes(b"image" * 1000)
    recipe.lock_project(proj, env["settings"])
    result = project_runner.run_project(None, env["settings"], proj, log=env["logs"].append)
    assert env["clip_calls"] == []
    assert result.shots[0].ok is True
    assert "pinned" in result.shots[0].message

def test_seed_override_is_used_by_runner(run_env):
    from h3 import seeds

    env = run_env
    shot = project.ProjectShot(id="S01", title="x", core="a scene", motion="walks")
    proj = project.Project(name="demo", title="Demo", shots=(shot,))
    seeds.set_seed(env["settings"], "demo", "S01", 12345)
    project_runner.run_project(None, env["settings"], proj, log=env["logs"].append)
    assert env["clip_calls"][0]["seed"] == 12345
