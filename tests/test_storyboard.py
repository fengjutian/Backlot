"""``h3 storyboard``（一段故事 → 自动分镜 → 逐镜出片 → 串成一条）的测试。

重点守住六条：

1. **拆分必须确定性** —— 同样的输入永远拆出同样的场景，派生出同样的种子。
2. **否定词必须剥掉** —— H3-Image 无负向通道，写了反而会**正向激活**对应概念。
3. **景别 / 运动 / 音效按关键词派生** —— 不调 LLM，靠三张表。
4. **场景数必须有硬上限** —— 「自动」不等于「不限」，否则一段长故事能烧一下午。
5. **片名必须能区分不同故事** —— 一条故事产出 N 个文件，撞名会把上一条整片覆盖。
6. **拼接只做命令拼装** —— 真跑 ffmpeg 的事留给 ``test_ffmpeg_integration.py``。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from h3 import clip as clip_mod
from h3 import storyboard


# --------------------------------------------------------------------------
# 拆分
# --------------------------------------------------------------------------


def test_split_on_chinese_period():
    """中文句号是最可靠的分隔符。"""
    scenes, _ = storyboard.split_scenes("剑出鞘。刺客倒下。")
    assert len(scenes) == 2
    assert scenes[0].description == "剑出鞘"
    assert scenes[1].description == "刺客倒下"


def test_split_on_english_period():
    """英文故事几乎每句都以 ``.`` 结尾——不切就整段当一镜。"""
    scenes, _ = storyboard.split_scenes("The blade is drawn. The assassin falls.")
    assert len(scenes) == 2


def test_split_on_transition_word():
    """转场词命中就切开。"""
    scenes, _ = storyboard.split_scenes("斗笠剑客伫立竹海，然后抽出长剑，剑光一闪")
    assert len(scenes) == 2
    assert "抽出长剑" in scenes[1].description


def test_split_on_newline():
    scenes, _ = storyboard.split_scenes("第一镜\n第二镜\n第三镜")
    assert len(scenes) == 3


def test_number_prefix_stripped():
    """「1. 」「(2)」「场景1：」这类编号要在切分**之前**剥掉。

    剥不掉的话编号里的句点会被当成分隔符，把「1. 剑出鞘」切成两半。
    """
    scenes, _ = storyboard.split_scenes("1. 剑出鞘。2. 刺客倒地。")
    assert len(scenes) == 2
    assert scenes[0].description == "剑出鞘"


def test_chinese_number_prefix_stripped():
    scenes, _ = storyboard.split_scenes("一、剑出鞘。二、刺客倒地。")
    assert len(scenes) == 2


def test_lead_connector_removed():
    """「然后」是上一镜到这一镜的过场，不该留在场景描述里。"""
    scenes, _ = storyboard.split_scenes("剑客伫立。然后抽出长剑")
    assert len(scenes) == 2
    assert not scenes[1].description.startswith("然后")


def test_empty_prompt_rejected():
    with pytest.raises(ValueError):
        storyboard.split_scenes("   ")


def test_split_is_deterministic():
    """同样的输入永远拆出同样的场景——这是「可复现」的前提。"""
    text = "剑出鞘。刺客冲上。他挥剑斩击。刺客倒地。"
    a, _ = storyboard.split_scenes(text)
    b, _ = storyboard.split_scenes(text)
    assert [s.description for s in a] == [s.description for s in b]
    assert [s.shot_type for s in a] == [s.shot_type for s in b]
    assert [s.motion for s in a] == [s.motion for s in b]


# --------------------------------------------------------------------------
# 否定词剥离
# --------------------------------------------------------------------------


def test_negation_cn_stripped():
    scenes, _ = storyboard.split_scenes("竹林空无一人，斗笠剑客独立")
    assert "无人" not in scenes[0].description
    assert "斗笠剑客独立" in scenes[0].description


def test_negation_en_stripped():
    scenes, _ = storyboard.split_scenes("no people in frame, a lone swordswoman stands")
    assert "no people" not in scenes[0].description.lower()


def test_negation_leaves_orphan_tail():
    """``no people`` 后面跟着 ``in frame`` 时，尾巴不能变成孤儿。"""
    out = storyboard.strip_negations("no people in frame")
    assert "in frame" not in out.lower()


def test_single_comma_kept():
    """逗号是中文断句，删掉会把两个意象挤成一坨。"""
    out = storyboard.strip_negations("山间石阶，斗笠剑客")
    assert "，" in out
    assert "山间石阶" in out and "斗笠剑客" in out


def test_punctuation_run_collapsed():
    """连续标点要收成一个，不能留下「，，」。"""
    out = storyboard.strip_negations("剑客，，独立")
    assert "，，" not in out


# --------------------------------------------------------------------------
# 景别 / 运动 / 音效派生
# --------------------------------------------------------------------------


def test_shot_type_from_keyword():
    scenes, _ = storyboard.split_scenes("极远景，荒原上的剑客。然后特写，剑客的面容。")
    assert scenes[0].shot_type == "Extreme wide establishing shot"
    assert scenes[1].shot_type == "Extreme close-up"


def test_shot_type_long_keyword_wins():
    """「极远景」必须先于「远景」命中——顺序错了就退化成普通远景。"""
    scenes, _ = storyboard.split_scenes("极远景，剑客")
    assert scenes[0].shot_type == "Extreme wide establishing shot"


def test_shot_type_fallback_by_position():
    """没有关键词就用电影惯例兜底：开头交代环境、结尾收远景、中间中景。"""
    scenes, _ = storyboard.split_scenes("剑客独立。刺客冲上。剑光闪过。")
    assert scenes[0].shot_type == "Extreme wide establishing shot"
    assert scenes[-1].shot_type == "Wide shot"
    assert scenes[1].shot_type == "Medium shot"


def test_motion_derived():
    scenes, _ = storyboard.split_scenes("他缓缓转身。")
    assert scenes[0].motion == "a slow deliberate turn"


def test_motion_draw_and_slash():
    scenes, _ = storyboard.split_scenes("他抽出长剑。然后挥剑斩击。")
    assert scenes[0].motion == "drawing the blade in one smooth motion"
    assert scenes[1].motion == "a swift blade slash"


def test_motion_run():
    scenes, _ = storyboard.split_scenes("刺客冲上来。")
    assert scenes[0].motion == "running fast"


def test_soundscape_derived():
    """音效走 :func:`h3.clip.derive_soundscape`，不另起一套映射。"""
    scenes, _ = storyboard.split_scenes("竹林中有风。")
    assert scenes[0].soundscape == clip_mod.derive_soundscape(scenes[0].description)


def test_prompt_core_leads_with_shot_type():
    """景别放最前面——和 plan.py 里各镜头的写法同构。"""
    scene = storyboard.Scene(index=1, description="剑客独立", shot_type="Wide shot")
    assert scene.prompt_core == "Wide shot, 剑客独立"


def test_prompt_core_without_shot_type():
    scene = storyboard.Scene(index=1, description="剑客独立")
    assert scene.prompt_core == "剑客独立"


# --------------------------------------------------------------------------
# 场景数上限
# --------------------------------------------------------------------------


def test_effective_limit_auto_is_capped():
    """「自动」不等于「不限」——自动也有硬上限。"""
    assert storyboard.effective_limit(0) == storyboard.MAX_SCENES


def test_effective_limit_explicit():
    assert storyboard.effective_limit(3) == 3


def test_effective_limit_never_exceeds_max():
    assert storyboard.effective_limit(999) == storyboard.MAX_SCENES


def test_effective_limit_negative_treated_as_auto():
    assert storyboard.effective_limit(-1) == storyboard.MAX_SCENES


def test_split_truncates_to_limit_and_notes_it():
    text = "。".join(f"场景{i}" for i in range(1, 12))
    scenes, note = storyboard.split_scenes(text, limit=3)
    assert len(scenes) == 3
    assert "截断" in note


def test_preview_scenes_shape():
    out = storyboard.preview_scenes("剑出鞘。刺客倒地。")
    assert out["count"] == 2
    assert out["scenes"][0]["index"] == 1
    assert "description" in out["scenes"][0]


# --------------------------------------------------------------------------
# 片名
# --------------------------------------------------------------------------


def test_story_slug_is_stable():
    """同一条故事永远同一个名字——重跑要能覆盖自己的旧产物。"""
    assert storyboard.story_slug("竹林剑客") == storyboard.story_slug("竹林剑客")


def test_story_slug_differs_between_stories():
    """不同故事必须不同名，否则整片被覆盖。"""
    assert storyboard.story_slug("故事一") != storyboard.story_slug("故事二")


def test_story_slug_is_ascii_safe():
    """ComfyUI 的 filename_prefix 和 /media/ 路由都吃 ASCII 最省事。"""
    slug = storyboard.story_slug("竹林剑客 拔剑")
    assert re.fullmatch(r"[a-z0-9-]+", slug)


def test_story_slug_keeps_readable_english():
    slug = storyboard.story_slug("a lone swordswoman in the mist")
    assert slug.startswith("a-lone-swordswoman")


# --------------------------------------------------------------------------
# 拼接
# --------------------------------------------------------------------------


def _capture_concat(monkeypatch: pytest.MonkeyPatch) -> dict:
    """把 ffmpeg 调用截下来，不真跑。"""
    captured: dict = {}

    monkeypatch.setattr(
        storyboard.assemble_mod, "find_ffmpeg", lambda explicit=None: "ffmpeg"
    )

    def fake_run(cmd):
        captured["cmd"] = list(cmd)
        Path(cmd[-1]).write_bytes(b"joined")

    monkeypatch.setattr(storyboard.assemble_mod, "run", fake_run)
    return captured


def test_concat_scenes_builds_concat_command(monkeypatch, tmp_path: Path):
    captured = _capture_concat(monkeypatch)
    vids = []
    for i in range(3):
        p = tmp_path / f"s{i}.mp4"
        p.write_bytes(b"x")
        vids.append(p)

    dest = tmp_path / "out.mp4"
    storyboard.concat_scenes(vids, dest)

    cmd = captured["cmd"]
    assert cmd[0] == "ffmpeg"
    assert "-f" in cmd and "concat" in cmd
    assert "-c" in cmd and "copy" in cmd
    assert cmd[-1] == str(dest)
    assert dest.read_bytes() == b"joined"


def test_concat_scenes_removes_temp_list(monkeypatch, tmp_path: Path):
    """concat 清单用完要删掉——留在产物目录里会被当成成片。"""
    _capture_concat(monkeypatch)
    vids = []
    for i in range(2):
        p = tmp_path / f"s{i}.mp4"
        p.write_bytes(b"x")
        vids.append(p)

    dest = tmp_path / "out.mp4"
    storyboard.concat_scenes(vids, dest)
    assert not list(tmp_path.glob(".concat_*"))


def test_concat_scenes_rejects_empty():
    with pytest.raises(ValueError):
        storyboard.concat_scenes([], Path("out.mp4"))


# --------------------------------------------------------------------------
# 整条流程
# --------------------------------------------------------------------------


def _stub_run_clip(monkeypatch: pytest.MonkeyPatch, settings, *, fail_index: int = -1):
    """假的 run_clip：落真文件，但不碰 ComfyUI。"""
    calls: list[str] = []

    def stub(client, settings_, *, core, name="clip", **kw):
        calls.append(core)
        img = settings.clips_dir / f"{name}.png"
        vid = settings.clips_dir / f"{name}.mp4"
        img.write_bytes(b"\x89PNG\r\n\x1a\n")
        vid.write_bytes(b"\x00\x00\x00\x18ftypmp42")
        ok = fail_index != len(calls) - 1
        if kw.get("image_only"):
            return clip_mod.ClipResult(
                name, img, None, 1.0, ok, "ok" if ok else "boom", None, 0.0,
            )
        return clip_mod.ClipResult(
            name, img, vid if ok else None, 1.0, ok,
            "ok" if ok else "boom", None, 0.0,
        )

    monkeypatch.setattr(storyboard.clip_mod, "run_clip", stub)
    return calls


def _stub_normalize(monkeypatch: pytest.MonkeyPatch, gain: float = 0.0) -> list:
    """把成片响度归一化截下来——不真跑 ffmpeg。

    顺带挡掉 ``_capture_concat`` 打的 ``find_ffmpeg`` 补丁：
    那个补丁改的是**同一个** assemble 模块，会连带影响
    :func:`h3.clip.normalize_audio`（它也调 ``assemble.find_ffmpeg``）。
    """
    calls: list = []

    def fake(path, *, target_lufs, ffmpeg=None):
        calls.append((path, target_lufs))
        return gain

    monkeypatch.setattr(storyboard.clip_mod, "normalize_audio", fake)
    return calls


def test_run_story_generates_every_scene(monkeypatch, tmp_path):
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    calls = _stub_run_clip(monkeypatch, settings)
    _capture_concat(monkeypatch)
    _stub_normalize(monkeypatch)

    result = storyboard.run_story(
        None, settings,
        core="剑出鞘。刺客冲上。他挥剑斩击。",
        name="story-test",
    )

    assert result.ok
    assert len(result.scenes) == 3
    # 两阶段：3 张图 + 3 段视频
    assert len(calls) == 6
    assert result.final is not None and result.final.is_file()
    assert result.final.name == "story-test.mp4"


def test_run_story_applies_scene_cap(monkeypatch, tmp_path):
    """场景数超过上限时，只生成前 N 个。"""
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    calls = _stub_run_clip(monkeypatch, settings)

    text = "。".join(f"场景{i}剑客独立" for i in range(1, 20))
    result = storyboard.run_story(None, settings, core=text, name="story-cap")

    assert len(result.scenes) == storyboard.MAX_SCENES
    # 两阶段：每镜两次调用（首帧图 + 视频）
    assert len(calls) == storyboard.MAX_SCENES * 2


def test_run_story_survives_a_failed_scene(monkeypatch, tmp_path):
    """单镜失败不该炸掉整条——其余的镜头照样拼。"""
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    _capture_concat(monkeypatch)
    _stub_normalize(monkeypatch)
    _stub_run_clip(monkeypatch, settings, fail_index=1)

    result = storyboard.run_story(
        None, settings,
        core="剑出鞘。刺客冲上。他挥剑斩击。",
        name="story-partial",
    )

    assert result.ok
    assert len(result.scenes) == 3
    assert result.scenes[1].ok is False
    assert result.scenes[1].detail == "boom"
    assert result.scenes[0].ok and result.scenes[2].ok


def test_run_story_dry_run_skips_concat(monkeypatch, tmp_path):
    """dry-run 下没有真视频，没得可拼——不能报「所有场景都失败了」。"""
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()

    def stub(client, settings_, *, core, name="clip", **kw):
        assert kw.get("dry_run") is True
        return clip_mod.ClipResult(name, None, None, 0.1, True, "dry-run", None, 0.0)

    monkeypatch.setattr(storyboard.clip_mod, "run_clip", stub)

    result = storyboard.run_story(
        None, settings, core="剑出鞘。刺客倒地。", name="story-dry", dry_run=True
    )

    assert result.ok
    assert result.final is None
    assert "dry-run" in result.detail


def test_run_story_reports_all_failed(monkeypatch, tmp_path):
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()

    def stub(client, settings_, *, core, name="clip", **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(storyboard.clip_mod, "run_clip", stub)

    result = storyboard.run_story(
        None, settings, core="剑出鞘。刺客倒地。", name="story-fail"
    )

    assert not result.ok
    assert result.final is None
    assert "失败" in result.detail


# --------------------------------------------------------------------------
# 成片响度
# --------------------------------------------------------------------------


def test_default_story_lufs_matches_assemble_default():
    """成片响度默认跟 ``h3 assemble`` 对齐——这条线出的也是**成片**。"""
    from h3 import assemble

    assert storyboard.DEFAULT_STORY_LUFS == assemble.DEFAULT_AUDIO_TARGET_LUFS
    assert storyboard.DEFAULT_STORY_LUFS == -20.0


def test_run_story_normalizes_only_the_final_film(monkeypatch, tmp_path):
    """逐镜**不**归一化，归一化只作用在拼接后的成片上。

    逐镜拉平会把镜与镜之间的强弱对比（风声 vs 刀鸣）抹掉。
    """
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()

    clip_kwargs: list[dict] = []

    def stub(client, settings_, *, core, name="clip", **kw):
        clip_kwargs.append(kw)
        img = settings.clips_dir / f"{name}.png"
        vid = settings.clips_dir / f"{name}.mp4"
        img.write_bytes(b"\x89PNG\r\n\x1a\n")
        vid.write_bytes(b"\x00\x00\x00\x18ftypmp42")
        return clip_mod.ClipResult(name, img, vid, 1.0, True, "ok", None, 0.0)

    monkeypatch.setattr(storyboard.clip_mod, "run_clip", stub)
    _capture_concat(monkeypatch)

    norm_calls = _stub_normalize(monkeypatch, 9.2)

    result = storyboard.run_story(
        None, settings, core="剑出鞘。刺客倒地。", name="story-norm"
    )

    assert len(clip_kwargs) == 4  # 2 镜 × 2 阶段
    assert all(kw.get("normalize_lufs") == 0.0 for kw in clip_kwargs)
    assert len(norm_calls) == 1
    assert norm_calls[0][0].name == "story-norm.mp4"
    assert norm_calls[0][1] == storyboard.DEFAULT_STORY_LUFS
    assert result.audio_gain_db == 9.2


def test_run_story_normalization_can_be_disabled(monkeypatch, tmp_path):
    """``0`` = 不处理——保留原生电平。"""
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    _stub_run_clip(monkeypatch, settings)
    _capture_concat(monkeypatch)

    norm_calls = _stub_normalize(monkeypatch)

    result = storyboard.run_story(
        None, settings, core="剑出鞘。刺客倒地。", name="story-loud", normalize_lufs=0
    )

    assert norm_calls == []
    assert result.audio_gain_db == 0.0
    assert result.ok


def test_run_story_survives_normalization_failure(monkeypatch, tmp_path):
    """归一化失败**不能**把成片搞没——片子已经在手上了。"""
    from h3 import assemble
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    _stub_run_clip(monkeypatch, settings)
    _capture_concat(monkeypatch)

    def boom(path, *, target_lufs, ffmpeg=None):
        raise assemble.FfmpegError("boom")

    monkeypatch.setattr(storyboard.clip_mod, "normalize_audio", boom)
    result = storyboard.run_story(
        None, settings, core="剑出鞘。刺客倒地。", name="story-badnorm"
    )

    assert result.ok
    assert result.final is not None and result.final.is_file()
    assert result.audio_gain_db == 0.0

# --------------------------------------------------------------------------
# 切分：句首转场词不能把后面的切点一起废掉
# --------------------------------------------------------------------------


def test_leading_connector_does_not_block_later_splits():
    """句首的「然后」左侧不足 4 字，不能因此放弃后面真正的切点。

    真踩过：``"然后剑客缓缓转身看着他然后女侠拔剑出鞘"`` 只切出 1 镜。
    """
    from h3 import storyboard

    scenes, _note = storyboard.split_scenes(
        "然后剑客缓缓转身看着他然后女侠拔剑出鞘", limit=0,
    )
    assert len(scenes) == 2
    assert "女侠" in scenes[1].description


def test_split_still_works_without_leading_connector():
    from h3 import storyboard

    scenes, _note = storyboard.split_scenes(
        "剑客缓缓转身看着他然后女侠拔剑出鞘", limit=0,
    )
    assert len(scenes) == 2

# --------------------------------------------------------------------------
# 续跑：completed scenes are skipped by fingerprint
# --------------------------------------------------------------------------


def test_story_resumes_completed_scenes_by_fingerprint(monkeypatch, tmp_path):
    """默认 skip_existing=True：同样的故事重跑时，已完成的镜头不再重烧。"""
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    _stub_run_clip(monkeypatch, settings)
    _capture_concat(monkeypatch)
    _stub_normalize(monkeypatch)

    captured: list[bool | None] = []
    base = storyboard.clip_mod.run_clip

    def spy(client, settings_, *, core, name="clip", **kw):
        captured.append(kw.get("skip_existing"))
        return base(client, settings_, core=core, name=name, **kw)

    monkeypatch.setattr(storyboard.clip_mod, "run_clip", spy)

    result = storyboard.run_story(
        None, settings, core="剑出鞘。刺客冲上。他挥剑斩击。", name="story-resume",
    )

    assert result.ok
    assert captured == [True] * 6  # 3 镜 × 2 阶段，两个阶段都续跑


def test_story_force_disables_resume(monkeypatch, tmp_path):
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    _stub_run_clip(monkeypatch, settings)
    _capture_concat(monkeypatch)
    _stub_normalize(monkeypatch)

    captured: list[bool | None] = []
    base = storyboard.clip_mod.run_clip

    def spy(client, settings_, *, core, name="clip", **kw):
        captured.append(kw.get("skip_existing"))
        return base(client, settings_, core=core, name=name, **kw)

    monkeypatch.setattr(storyboard.clip_mod, "run_clip", spy)

    storyboard.run_story(
        None, settings, core="剑出鞘。刺客冲上。他挥剑斩击。",
        name="story-force", force=True,
    )

    assert captured == [False] * 6  # 3 镜 × 2 阶段，--force 全部重跑

def _phase_spy(monkeypatch, settings):
    """记录每次 run_clip 的 (image_only, skip_image)。"""
    seen: list[tuple[bool, bool]] = []
    base = storyboard.clip_mod.run_clip

    def spy(client, settings_, *, core, name="clip", **kw):
        seen.append((bool(kw.get("image_only")), bool(kw.get("skip_image"))))
        return base(client, settings_, core=core, name=name, **kw)

    monkeypatch.setattr(storyboard.clip_mod, "run_clip", spy)
    return seen


def test_phase_split_runs_all_images_then_all_videos(monkeypatch, tmp_path):
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    _stub_run_clip(monkeypatch, settings)
    _capture_concat(monkeypatch)
    _stub_normalize(monkeypatch)
    seen = _phase_spy(monkeypatch, settings)

    result = storyboard.run_story(
        None, settings, core="剑出鞘。刺客冲上。他挥剑斩击。", name="story-phase",
    )

    assert result.ok
    # 前三镜只出图，后三镜只出视频——不是逐镜交替
    assert seen[:3] == [(True, False)] * 3
    assert seen[3:] == [(False, True)] * 3


def test_no_phase_split_keeps_the_old_interleaved_order(monkeypatch, tmp_path):
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    _stub_run_clip(monkeypatch, settings)
    _capture_concat(monkeypatch)
    _stub_normalize(monkeypatch)
    seen = _phase_spy(monkeypatch, settings)

    result = storyboard.run_story(
        None, settings, core="剑出鞘。刺客冲上。他挥剑斩击。",
        name="story-single", phase_split=False,
    )

    assert result.ok
    assert len(seen) == 3
    assert all(pair == (False, False) for pair in seen)

def test_story_stops_between_scenes_when_cancelled(monkeypatch, tmp_path):
    """取消回调为真时，下一个镜头不再提交，也不拼成片。"""
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    calls = _stub_run_clip(monkeypatch, settings)

    result = storyboard.run_story(
        None, settings, core="剑出鞘。刺客冲上。他挥剑斩击。",
        name="story-cancel", phase_split=False,
        should_stop=lambda: len(calls) >= 1,
    )

    assert len(calls) == 1
    assert "已取消" in result.detail
    assert result.final is None
    assert result.ok is False
