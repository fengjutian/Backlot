"""制片计划的一致性测试。

这些断言守住的是「改了 plan.py 就必须同步改的东西」：
时轴、帧数网格、分辨率、参考图依赖、提示词铁律。
"""

from __future__ import annotations

import re

import pytest

from h3 import plan, prompts, runner


# --------------------------------------------------------------------------
# 时轴
# --------------------------------------------------------------------------


def test_total_duration_is_20s():
    assert plan.TOTAL_DURATION == pytest.approx(20.0, abs=1e-6)


def test_timeline_is_contiguous():
    """每一镜的起点必须紧接上一镜的终点，中间不能有空隙或重叠。"""
    cursor = 0.0
    for shot in plan.SHOTS:
        assert shot.start == pytest.approx(cursor, abs=1e-6), f"{shot.id} 起点不连续"
        assert shot.end == pytest.approx(shot.start + shot.duration, abs=1e-6)
        cursor = shot.end
    assert cursor == pytest.approx(20.0, abs=1e-6)


def test_shot_ids_unique_and_ordered():
    ids = [s.id for s in plan.SHOTS]
    assert len(ids) == len(set(ids))
    assert ids == sorted(ids, key=lambda x: plan.SHOT_BY_ID[x].start)


def test_shot_index_matches_position():
    for index, shot in enumerate(plan.SHOTS, start=1):
        assert shot.shot_index == index


# --------------------------------------------------------------------------
# 视频参数
# --------------------------------------------------------------------------


def test_frames_on_17k5_grid():
    """H3 Video 的 length 必须是 17k+5：5 / 22 / 39 / 56 / 73 ..."""
    for shot in plan.SHOTS:
        assert (shot.frames - 5) % 17 == 0, f"{shot.id} 帧数 {shot.frames} 不在 17k+5 网格上"
        assert shot.frames in (39, 56, 73), f"{shot.id} 帧数超出本片实际使用的三档"


def test_raw_frames_sum():
    assert plan.RAW_FRAMES == sum(s.frames for s in plan.SHOTS)
    assert plan.RAW_FRAMES == 611
    assert plan.RAW_DURATION == pytest.approx(611 / 24, abs=1e-3)


def test_video_resolution_is_32_multiple():
    width, height = plan.VIDEO_RES
    assert width % 32 == 0 and height % 32 == 0
    assert width == 1216 and height == 512


# --------------------------------------------------------------------------
# 分辨率
# --------------------------------------------------------------------------


def test_all_resolutions_are_32_multiples():
    for asset in plan.ASSETS:
        assert asset.width % 32 == 0, f"{asset.id} 宽不是 32 的倍数"
        assert asset.height % 32 == 0, f"{asset.id} 高不是 32 的倍数"
    for shot in plan.SHOTS:
        assert shot.width % 32 == 0
        assert shot.height % 32 == 0


def test_resolutions_stay_near_4_2_megapixels():
    """模型按 2048x2048 的画面面积调优，尺寸偏离太多会塌糊或变慢。"""
    for asset in plan.ASSETS:
        megapixels = asset.width * asset.height / 1e6
        assert 4.0 <= megapixels <= 4.4, f"{asset.id} 是 {megapixels:.2f}MP"
    for shot in plan.SHOTS:
        megapixels = shot.width * shot.height / 1e6
        assert 4.0 <= megapixels <= 4.4, f"{shot.id} 是 {megapixels:.2f}MP"


# --------------------------------------------------------------------------
# 参考图依赖
# --------------------------------------------------------------------------


def test_all_refs_exist():
    for item in list(plan.ASSETS) + list(plan.SHOTS):
        for ref in item.refs:
            assert ref in plan.ASSET_BY_ID, f"{item.id} 引用了不存在的资产 {ref}"


def test_a2_depends_on_a1():
    """A2 四视图必须挂 A1，否则女主脸对不上。"""
    assert "A1" in plan.ASSET_BY_ID["A2"].refs


def test_shots_with_ling_shuang_have_a1():
    """凡是出现凌霜的镜头都必须挂 A1 锁脸。"""
    needs_a1 = {
        "S02", "S03", "S05", "S06A", "S06B", "S07", "S08", "S09",
    }
    for shot in plan.SHOTS:
        if shot.id in needs_a1:
            assert "A1" in shot.refs, f"{shot.id} 缺少 A1 参考图"


def test_ref_count_is_not_excessive():
    """参考图越多推理越慢，本片最多挂 2 张。"""
    for item in list(plan.ASSETS) + list(plan.SHOTS):
        assert len(item.refs) <= 2, f"{item.id} 挂了 {len(item.refs)} 张参考图"


# --------------------------------------------------------------------------
# 提示词铁律
# --------------------------------------------------------------------------

#: 场景描述里禁止的否定词形式
NEGATION_PATTERN = re.compile(
    r"\b(no|not|without|never|avoid|excluded?|absent)\b",
    re.IGNORECASE,
)


def _scene_text(item) -> str:
    """取「场景描述」部分，不含风格底座。"""
    if hasattr(item, "refs") and hasattr(item, "video_prompt"):
        return item.prompt
    return item.prompt


@pytest.mark.parametrize("item", list(plan.ASSETS), ids=lambda a: a.id)
def test_asset_prompt_has_no_negation(item):
    """实战坑 2：在无 CFG 模型里写否定词会把对应概念正向激活。"""
    offenders = NEGATION_PATTERN.findall(_scene_text(item))
    assert not offenders, f"{item.id} 的场景描述里出现了否定词: {offenders}"


@pytest.mark.parametrize("item", list(plan.SHOTS), ids=lambda s: s.id)
def test_shot_prompt_has_no_negation(item):
    offenders = NEGATION_PATTERN.findall(_scene_text(item))
    assert not offenders, f"{item.id} 的场景描述里出现了否定词: {offenders}"


@pytest.mark.parametrize("item", list(plan.SHOTS), ids=lambda s: s.id)
def test_video_prompt_has_three_sections(item):
    """视频提示词必须是三段式，否则 H3 解析不出音效。"""
    text = item.video_prompt
    assert "integrated_multimodal_description:" in text
    assert "overall_soundscape:" in text
    assert "non_diegetic_music:" in text
    # 三段顺序固定
    assert (
        text.index("integrated_multimodal_description:")
        < text.index("overall_soundscape:")
        < text.index("non_diegetic_music:")
    )


@pytest.mark.parametrize("item", list(plan.SHOTS), ids=lambda s: s.id)
def test_video_prompt_has_shot_number(item):
    assert f"[Shot {item.shot_index}]" in item.video_prompt


def test_style_bible_is_appended_to_every_asset_and_shot():
    for asset in plan.ASSETS:
        assert prompts.STYLE_BIBLE in runner.asset_prompt(asset)
    for shot in plan.SHOTS:
        assert prompts.STYLE_BIBLE in runner.shot_prompt(shot)


def test_only_wide_shots_get_anamorphic_suffix():
    """只有 2.35:1 的分镜图加宽银幕声明，2048x2048 的定妆照不加。"""
    for shot in plan.SHOTS:
        text = runner.shot_prompt(shot)
        assert prompts.ANAMORPHIC in text
    assert prompts.ANAMORPHIC not in runner.asset_prompt(plan.ASSET_BY_ID["A1"])
    assert prompts.ANAMORPHIC in runner.asset_prompt(plan.ASSET_BY_ID["A5"])


def test_picture_placeholders_are_all_substituted():
    """提示词里不能残留 {P1} 这样的未替换占位符。"""
    for asset in plan.ASSETS:
        text = runner.asset_prompt(asset)
        assert "{P" not in text, f"{asset.id} 有未替换的占位符"
    for shot in plan.SHOTS:
        text = runner.shot_prompt(shot)
        assert "{P" not in text, f"{shot.id} 有未替换的占位符"


def test_picture_labels_match_reference_order():
    """提示词里的 <Picture N> 必须对得上实际挂载顺序。"""
    shot = plan.SHOT_BY_ID["S06A"]  # refs = A1, A4
    text = runner.shot_prompt(shot)
    assert "<Picture 1>" in text and "<Picture 2>" in text
    assert text.index("<Picture 1>") < text.index("<Picture 2>")
    assert text.index("the same woman from <Picture 1>") < text.index("agent from <Picture 2>")


# --------------------------------------------------------------------------
# 种子
# --------------------------------------------------------------------------


def test_seeds_are_unique():
    asset_seeds = [a.seed for a in plan.ASSETS]
    shot_seeds = [s.seed for s in plan.SHOTS]
    video_seeds = [s.video_seed for s in plan.SHOTS]
    assert len(set(asset_seeds)) == len(asset_seeds)
    assert len(set(shot_seeds)) == len(shot_seeds)
    assert len(set(video_seeds)) == len(video_seeds)


def test_resolve_refs_rejects_unknown():
    with pytest.raises(KeyError):
        plan.resolve_refs(("A9",))
