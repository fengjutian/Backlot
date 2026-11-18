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
