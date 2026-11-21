"""合成模块的命令构建测试。

不真的调用 ffmpeg——这里只验证**命令拼装**是否正确：
参数顺序、路径转义、时间轴裁剪量、淡入淡出的起止时间。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from h3 import assemble, plan


# --------------------------------------------------------------------------
# concat 清单
# --------------------------------------------------------------------------


def test_concat_list_uses_forward_slashes(tmp_path: Path):
    """Windows 路径里的反斜杠会让 concat demuxer 解析出错。"""
    files = [tmp_path / "a.mp4", tmp_path / "b.mp4"]
    for f in files:
        f.write_bytes(b"x")
    listing = assemble.write_concat_list(files, tmp_path / "concat.txt")
    text = listing.read_text(encoding="utf-8")
    assert "\\" not in text
    assert text.count("file '") == 2
    assert text.endswith("\n")


def test_concat_list_is_utf8_without_bom(tmp_path: Path):
    files = [tmp_path / "镜头01.mp4"]
    files[0].write_bytes(b"x")
    listing = assemble.write_concat_list(files, tmp_path / "concat.txt")
    raw = listing.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert "镜头01" in raw.decode("utf-8")


# --------------------------------------------------------------------------
# 裁剪命令
# --------------------------------------------------------------------------


def test_trim_cmd_has_duration_and_codec_args(tmp_path: Path):
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=2.5, has_audio_stream=True,
    )
    assert cmd[0] == "ffmpeg"
    assert "-t" in cmd and "2.500" in cmd
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-c:a") + 1] == "aac"
    assert cmd[cmd.index("-r") + 1] == "24"
    assert str(tmp_path / "b.mp4") == cmd[-1]


def test_trim_cmd_adds_silent_audio_when_missing(tmp_path: Path):
    """没有音轨的素材必须补静音轨，否则 concat 时各段流不一致。"""
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=1.0, has_audio_stream=False,
    )
    assert "anullsrc=r=48000:cl=stereo" in cmd
    assert "-map" in cmd
    assert cmd[cmd.index("-map") + 1] == "0:v:0"


def test_trim_cmd_no_extra_input_when_audio_present(tmp_path: Path):
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=1.0, has_audio_stream=True,
    )
    assert not any("anullsrc" in part for part in cmd)
    assert cmd.count("-i") == 1


# --------------------------------------------------------------------------
# 画幅裁切
# --------------------------------------------------------------------------


def test_crop_to_aspect_trims_width_for_wide_source():
    """1216x512（2.375:1）裁到 2.35:1 应该是 1204x512。"""
    assert assemble.crop_to_aspect(1216, 512, 2.35) == (1204, 512)


def test_crop_to_aspect_trims_height_for_tall_source():
    assert assemble.crop_to_aspect(512, 1216, 2.35) == (512, 218)


def test_crop_to_aspect_always_even_dimensions():
    """yuv420p 要求宽高都是偶数。"""
    for src in [(1216, 512), (512, 1216), (1000, 400), (333, 777)]:
        size = assemble.crop_to_aspect(src[0], src[1], 2.35)
        assert size is not None
        assert size[0] % 2 == 0 and size[1] % 2 == 0


def test_crop_to_aspect_never_upscales():
    """只裁不拉：目标尺寸必须小于等于原尺寸。"""
    for src in [(1216, 512), (512, 1216), (1920, 800)]:
        size = assemble.crop_to_aspect(src[0], src[1], 2.35)
        assert size is not None
        assert size[0] <= src[0] and size[1] <= src[1]


def test_crop_to_aspect_keeps_closest_even_ratio():
    """裁完的画幅要尽量贴近目标值。"""
    size = assemble.crop_to_aspect(1216, 512, 2.35)
    assert size is not None
    assert abs(size[0] / size[1] - 2.35) < 0.005


def test_crop_to_aspect_returns_none_when_already_matching():
    assert assemble.crop_to_aspect(1204, 512, 1204 / 512) is None


def test_crop_to_aspect_disabled():
    assert assemble.crop_to_aspect(1216, 512, None) is None
    assert assemble.crop_to_aspect(1216, 512, 0) is None
    assert assemble.crop_to_aspect(0, 0, 2.35) is None


def test_build_crop_filter_centers_the_crop():
    """裁掉的部分要平均分到两侧，不能只切右边。"""
    f = assemble.build_crop_filter(1216, 512, 2.35)
    assert f == "crop=1204:512:6:0"


def test_build_crop_filter_returns_none_without_crop():
    assert assemble.build_crop_filter(1216, 512, None) is None


def test_trim_cmd_with_crop_adds_vf(tmp_path: Path):
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=1.0, has_audio_stream=True, crop="crop=1204:512:6:0",
    )
    assert cmd[cmd.index("-vf") + 1] == "crop=1204:512:6:0"


def test_trim_cmd_without_crop_has_no_vf(tmp_path: Path):
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=1.0, has_audio_stream=True,
    )
    assert "-vf" not in cmd


def test_default_aspect_is_235():
    assert assemble.DEFAULT_ASPECT == 2.35


# --------------------------------------------------------------------------
# 音频响度归一化
# --------------------------------------------------------------------------


def test_plan_audio_gain_raises_quiet_material():
    """-50 LUFS 的空山风声要抬起来。"""
    gain = assemble.plan_audio_gain(-50.6, target_lufs=-20.0)
    assert gain > 0


def test_plan_audio_gain_respects_max_cap():
    """抬太多会把 VAE 底噪放大成嘶嘶声，所以有上限。"""
    gain = assemble.plan_audio_gain(-90.0, target_lufs=-20.0, max_gain=20.0)
    assert gain == 20.0


def test_plan_audio_gain_respects_min_cap():
    """够响的段落最多压 3 dB，动态反差要留住。"""
    gain = assemble.plan_audio_gain(-5.0, target_lufs=-20.0, min_gain=-3.0)
    assert gain == -3.0


def test_plan_audio_gain_keeps_relative_dynamics():
    """安静段抬得多、响段抬得少——不能拉平。"""
    quiet = assemble.plan_audio_gain(-50.0, target_lufs=-20.0, max_gain=20.0)
    loud = assemble.plan_audio_gain(-25.0, target_lufs=-20.0, max_gain=20.0)
    assert quiet > loud


def test_plan_audio_gain_disabled():
    assert assemble.plan_audio_gain(-50.0, target_lufs=None) == 0.0
    assert assemble.plan_audio_gain(-50.0, target_lufs=0) == 0.0


def test_plan_audio_gain_unknown_measurement():
    """测不出响度（静音轨）就不动它。"""
    assert assemble.plan_audio_gain(None, target_lufs=-20.0) == 0.0


def test_trim_cmd_with_gain_adds_af(tmp_path: Path):
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=1.0, has_audio_stream=True, audio_gain_db=12.5,
    )
    assert cmd[cmd.index("-af") + 1] == "volume=12.50dB"


def test_trim_cmd_without_gain_has_no_af(tmp_path: Path):
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=1.0, has_audio_stream=True,
    )
    assert "-af" not in cmd


# --------------------------------------------------------------------------
# 开头定格（head_freeze）
# --------------------------------------------------------------------------


def test_trim_cmd_head_freeze_adds_tpad(tmp_path: Path):
    """开头定格要用 tpad 克隆第一帧。"""
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=2.5, has_audio_stream=True, head_freeze=0.6,
    )
    vf = cmd[cmd.index("-vf") + 1]
    assert "tpad=start_mode=clone:start_duration=0.600" in vf


def test_trim_cmd_without_head_freeze_has_no_tpad(tmp_path: Path):
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=2.5, has_audio_stream=True,
    )
    assert "-vf" not in cmd or "tpad" not in cmd[cmd.index("-vf") + 1]


def test_trim_cmd_head_freeze_delays_audio_too(tmp_path: Path):
    """定格只推迟画面不推迟声音 = A/V 偏移；必须有等长的 adelay。"""
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=2.5, has_audio_stream=True, head_freeze=0.6, audio_gain_db=3.0,
    )
    af = cmd[cmd.index("-af") + 1]
    assert "adelay=delays=600:all=1" in af
    assert af.index("adelay") < af.index("volume")


def test_trim_cmd_combines_crop_and_head_freeze(tmp_path: Path):
    """裁切和定格要在同一条 -vf 链上，顺序是「先裁后垫」。"""
    cmd = assemble.build_trim_cmd(
        ffmpeg="ffmpeg", src=tmp_path / "a.mp4", dest=tmp_path / "b.mp4",
        duration=2.5, has_audio_stream=True,
        crop="crop=1204:512:6:0", head_freeze=0.6,
    )
    vf = cmd[cmd.index("-vf") + 1]
    assert vf.index("crop=") < vf.index("tpad=")
    assert vf.count(",") == 1


def test_only_s09_has_head_freeze():
    """只有片名镜头需要定格——定格是给墨书标题留出可读时间的。"""
    freezes = {s.id: s.head_freeze for s in plan.SHOTS if s.head_freeze}
    assert freezes == {"S09": 0.6}


def test_head_freeze_does_not_change_total_duration():
    """定格是「多出来的画面」，不是「加长镜头」——总时长必须还是 20s。"""
    assert round(sum(s.duration for s in plan.SHOTS), 3) == 20.0
    assert plan.TOTAL_DURATION == 20.0


def test_fade_cmd_has_limiter():
    """限幅必须排在淡入淡出之后，兜住抬增益可能带来的峰值。"""
    cmd = assemble.build_fade_cmd(
        ffmpeg="ffmpeg", src=Path("m.mp4"), dest=Path("o.mp4"),
        total_duration=20.0, fade_in=0.5, fade_out=0.5,
    )
    audio_filter = cmd[cmd.index("-af") + 1]
    assert "alimiter" in audio_filter
    assert audio_filter.index("afade=t=in") < audio_filter.index("alimiter")


def test_fade_cmd_limiter_can_be_disabled():
    cmd = assemble.build_fade_cmd(
        ffmpeg="ffmpeg", src=Path("m.mp4"), dest=Path("o.mp4"),
        total_duration=20.0, fade_in=0.5, fade_out=0.5, limiter="",
    )
    assert "alimiter" not in cmd[cmd.index("-af") + 1]


def test_fade_cmd_escapes_title_and_font_path():
    """片名里的 ``:`` / ``%`` / ``'`` 和 Windows 字体路径都不能截断滤镜串。"""
    cmd = assemble.build_fade_cmd(
        ffmpeg="ffmpeg", src=Path("m.mp4"), dest=Path("o.mp4"),
        total_duration=20.0, fade_in=0.5, fade_out=0.5,
        title="空山:剑影 50% 'x'",
        title_font=r"C:\Windows\Fonts\msyh.ttc",
    )
    vf = cmd[cmd.index("-vf") + 1]
    assert "expansion=none" in vf
    assert vf.index("expansion=none") < vf.index(":text="), (
        "expansion=none 必须排在 text= 前面，否则文本里的 % 会被当成展开变量"
    )
    assert r"空山\:剑影 50\% \'x\'" in vf
    assert r"C\:/Windows/Fonts/msyh.ttc" in vf


# --------------------------------------------------------------------------
# 拼接命令
# --------------------------------------------------------------------------


def test_concat_cmd(tmp_path: Path):
    cmd = assemble.build_concat_cmd(
        ffmpeg="ffmpeg", list_file=tmp_path / "concat.txt", dest=tmp_path / "out.mp4",
    )
    assert cmd[cmd.index("-f") + 1] == "concat"
    assert cmd[cmd.index("-safe") + 1] == "0"
    assert cmd[cmd.index("-c") + 1] == "copy"


# --------------------------------------------------------------------------
# 淡入淡出命令
# --------------------------------------------------------------------------


def test_fade_cmd_timings():
    total, fade_in, fade_out = 20.0, 0.5, 0.5
    cmd = assemble.build_fade_cmd(
        ffmpeg="ffmpeg", src=Path("m.mp4"), dest=Path("o.mp4"),
        total_duration=total, fade_in=fade_in, fade_out=fade_out,
    )
    video_filter = cmd[cmd.index("-vf") + 1]
    assert "fade=t=in:st=0:d=0.500" in video_filter
    assert "fade=t=out:st=19.500:d=0.500" in video_filter

    audio_filter = cmd[cmd.index("-af") + 1]
    assert "afade=t=in:st=0:d=0.500" in audio_filter
    assert "afade=t=out:st=19.500:d=0.500" in audio_filter


def test_fade_cmd_without_title_has_no_drawtext():
    cmd = assemble.build_fade_cmd(
        ffmpeg="ffmpeg", src=Path("m.mp4"), dest=Path("o.mp4"),
        total_duration=20.0, fade_in=0.5, fade_out=0.5,
    )
    assert "drawtext" not in cmd[cmd.index("-vf") + 1]


def test_fade_cmd_with_title_adds_drawtext():
    cmd = assemble.build_fade_cmd(
        ffmpeg="ffmpeg", src=Path("m.mp4"), dest=Path("o.mp4"),
        total_duration=20.0, fade_in=0.5, fade_out=0.5,
        title="空山劍影", title_font="C:/fonts/simhei.ttf",
    )
    video_filter = cmd[cmd.index("-vf") + 1]
    assert "drawtext" in video_filter
    assert "空山劍影" in video_filter
    # 淡入淡出与字幕同时存在
    assert "fade=t=in" in video_filter
    assert "fade=t=out" in video_filter


# --------------------------------------------------------------------------
# 与时轴的一致性
# --------------------------------------------------------------------------


def test_trim_durations_match_timeline():
    """每段的裁剪时长必须等于它在时间轴上的片长。"""
    for shot in plan.SHOTS:
        assert shot.duration in (1.0, 1.5, 2.0, 2.5)
    total = sum(s.duration for s in plan.SHOTS)
    assert total == pytest.approx(20.0)


def test_fade_out_start_is_within_duration():
    cmd = assemble.build_fade_cmd(
        ffmpeg="ffmpeg", src=Path("m.mp4"), dest=Path("o.mp4"),
        total_duration=plan.TOTAL_DURATION, fade_in=0.5, fade_out=0.5,
    )
    video_filter = cmd[cmd.index("-vf") + 1]
    assert "st=19.500" in video_filter


# --------------------------------------------------------------------------
# ffmpeg 定位
# --------------------------------------------------------------------------


def test_find_ffmpeg_rejects_missing_explicit_path():
    with pytest.raises(assemble.FfmpegError):
        assemble.find_ffmpeg("C:/definitely/not/here/ffmpeg.exe")
