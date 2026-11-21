"""OOM 阶梯降级（``h3.degrade``）的测试。

守住四条：

1. **只往更小的方向走。** 已经是 ``--ref-max-side 768`` 时，阶梯里不该出现 1024。
2. **没挂参考图就别压参考图。** 压了个不存在的参考图只是白白多跑一次。
3. **帧数阶梯默认不启用。** 减帧会改时长，必须由调用方明确授权。
4. **对齐到 32。** 降级后的分辨率仍然是 ComfyUI 能吃的（VAE /8 + patchify /4）。
"""

from __future__ import annotations

import pytest

from h3 import degrade


# --------------------------------------------------------------------------
# 显存不足的判定
# --------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "torch.OutOfMemoryError: CUDA out of memory",
    "Currently allocated 6.13 GiB / Requested 5.64 GiB / Free: 0 bytes",
    "CUDA error: out of memory",
    "memory allocation failed",
    "显存不足",
])
def test_is_oom_true(text):
    assert degrade.is_oom(text)


@pytest.mark.parametrize("text", [
    "ComfyUI 拒绝了这个 API 图",
    "connection refused",
    "帧数必须落在 17k+5 网格上",
])
def test_is_oom_false(text):
    assert not degrade.is_oom(text)


def test_is_oom_accepts_exception():
    assert degrade.is_oom(RuntimeError("CUDA out of memory"))


# --------------------------------------------------------------------------
# 分辨率对齐
# --------------------------------------------------------------------------


def test_scale_res_aligns_to_32():
    width, height = degrade.scale_res(2048, 864, 0.75)
    assert width % 32 == 0 and height % 32 == 0
    assert (width, height) == (1536, 640)


def test_scale_res_keeps_ratio_roughly():
    width, height = degrade.scale_res(2048, 864, 0.75)
    # 32 对齐会让短边有 ±16 像素的误差，所以容差给到 5%
    assert abs(width / height - 2048 / 864) < 0.05


def test_scale_res_noop_at_one():
    assert degrade.scale_res(2048, 864, 1.0) == (2048, 864)


def test_scale_res_has_a_floor():
    width, height = degrade.scale_res(320, 320, 0.6)
    assert width >= degrade.MIN_RES and height >= degrade.MIN_RES


# --------------------------------------------------------------------------
# 帧数网格
# --------------------------------------------------------------------------


@pytest.mark.parametrize("frames,expected", [(73, 56), (56, 39), (39, 22), (22, None), (5, None)])
def test_previous_grid(frames, expected):
    assert degrade.previous_grid(frames) == expected


def test_previous_grid_stays_on_grid():
    nxt = degrade.previous_grid(73)
    assert nxt is not None and (nxt - 5) % 17 == 0


# --------------------------------------------------------------------------
# 图片阶梯
# --------------------------------------------------------------------------


def test_image_ladder_starts_with_identity():
    steps = degrade.image_ladder(0, has_refs=True)
    assert steps[0] == degrade.Step(0, "原样")
    assert steps[0].image_scale == 1.0


def test_image_ladder_with_refs_goes_smaller_only():
    steps = degrade.image_ladder(1536, has_refs=True)
    sides = [step.ref_max_side for step in steps if step.image_scale == 1.0 and step.level > 0]
    assert sides == [1024, 768, 512]


def test_image_ladder_respects_already_small_setting():
    """已经是 768 的机器不该被「降级」到 1024。"""
    steps = degrade.image_ladder(768, has_refs=True)
    sides = [step.ref_max_side for step in steps if step.image_scale == 1.0 and step.level > 0]
    assert 1024 not in sides
    assert sides == [512]


def test_image_ladder_without_refs_skips_ref_steps():
    steps = degrade.image_ladder(1536, has_refs=False)
    assert all(step.ref_max_side is None for step in steps)
    assert [step.image_scale for step in steps] == [1.0, 0.75, 0.6]


def test_image_ladder_keeps_last_ref_side_for_later_steps():
    steps = degrade.image_ladder(0, has_refs=True)
    last = steps[-1]
    assert last.image_scale < 1.0
    assert last.ref_max_side == min(degrade.REF_SIDES)


def test_image_ladder_levels_are_sequential():
    steps = degrade.image_ladder(0, has_refs=True)
    assert [step.level for step in steps] == list(range(len(steps)))


# --------------------------------------------------------------------------
# 视频阶梯
# --------------------------------------------------------------------------


def test_video_ladder_is_identity_by_default():
    """减帧会改时长——默认一个字都不许动。"""
    steps = degrade.video_ladder(73)
    assert len(steps) == 1
    assert steps[0].frames is None


def test_video_ladder_with_permission_steps_down():
    steps = degrade.video_ladder(73, allow_shorter=True)
    frames = [step.frames for step in steps[1:]]
    assert frames == [56, 39, 22]


def test_video_ladder_never_goes_below_floor():
    steps = degrade.video_ladder(22, allow_shorter=True)
    assert len(steps) == 1


def test_video_ladder_caps_at_three_steps():
    """再往下降就没有成片价值了。"""
    steps = degrade.video_ladder(260, allow_shorter=True)
    assert len(steps) <= 4


# --------------------------------------------------------------------------
# 日志
# --------------------------------------------------------------------------


def test_ladder_note_says_when_there_is_nothing_to_do():
    note = degrade.ladder_note(degrade.video_ladder(73), kind="视频")
    assert "没有可降级" in note


def test_ladder_note_lists_the_steps():
    note = degrade.ladder_note(degrade.image_ladder(0, has_refs=True), kind="首帧图")
    assert "1024" in note and "×0.75" in note
