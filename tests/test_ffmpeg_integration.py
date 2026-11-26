"""真 ffmpeg 的集成测试。

用真实二进制跑一遍「裁剪 → 拼接 → 淡入淡出」，
验证的不只是命令拼得对，而是**真能产出正确时长的成片**。

没有 ffmpeg 时整组跳过（不假装通过）。
"""

from __future__ import annotations

import pathlib

import pytest

from h3 import assemble


def _ffmpeg_or_skip() -> str:
    try:
        return assemble.find_ffmpeg()
    except assemble.FfmpegError as exc:
        pytest.skip(f"没有可用的 ffmpeg: {exc}")


def _make_clip(ffmpeg: str, dest: pathlib.Path, duration: float, tone: int) -> pathlib.Path:
    assemble.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"color=c=blue:s=1216x512:d={duration}",
        "-f", "lavfi", "-i", f"sine=frequency={tone}:duration={duration}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "24",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", str(dest),
    ])
    return dest


def test_ffmpeg_found():
    ffmpeg = _ffmpeg_or_skip()
    assert pathlib.Path(ffmpeg).exists()


def test_trim_produces_requested_duration(tmp_path: pathlib.Path):
    ffmpeg = _ffmpeg_or_skip()
    src = _make_clip(ffmpeg, tmp_path / "src.mp4", 3.0, 440)
    dest = tmp_path / "trim.mp4"
    assemble.run(assemble.build_trim_cmd(
        ffmpeg=ffmpeg, src=src, dest=dest, duration=2.5, has_audio_stream=True,
    ))
    duration = assemble.probe_duration(dest, assemble.find_ffprobe(), ffmpeg)
    # 24fps 下按帧量化，允许 1 帧误差
    assert abs(duration - 2.5) < 0.06


def test_trim_head_freeze_keeps_duration_and_audio(tmp_path: pathlib.Path):
    """开头定格（tpad + adelay）必须被 ffmpeg 接受，且总时长不变。"""
    ffmpeg = _ffmpeg_or_skip()
    src = _make_clip(ffmpeg, tmp_path / "src.mp4", 3.0, 440)
    dest = tmp_path / "frozen.mp4"
    assemble.run(assemble.build_trim_cmd(
        ffmpeg=ffmpeg, src=src, dest=dest, duration=2.0,
        has_audio_stream=True, head_freeze=0.5,
    ))
    duration = assemble.probe_duration(dest, assemble.find_ffprobe(), ffmpeg)
    assert abs(duration - 2.0) < 0.06
    assert assemble.has_audio(dest, assemble.find_ffprobe(), ffmpeg)


def test_trim_adds_audio_when_missing(tmp_path: pathlib.Path):
    """无声源补静音轨后，成品必须带音轨。"""
    ffmpeg = _ffmpeg_or_skip()
    src = tmp_path / "silent.mp4"
    assemble.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=320x240:d=2.0",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src),
    ])
    assert not assemble.has_audio(src, assemble.find_ffprobe(), ffmpeg)

    dest = tmp_path / "with_audio.mp4"
    assemble.run(assemble.build_trim_cmd(
        ffmpeg=ffmpeg, src=src, dest=dest, duration=1.0, has_audio_stream=False,
    ))
    assert assemble.has_audio(dest, assemble.find_ffprobe(), ffmpeg)


def test_concat_joins_segments(tmp_path: pathlib.Path):
    ffmpeg = _ffmpeg_or_skip()
    a = _make_clip(ffmpeg, tmp_path / "a.mp4", 1.0, 440)
    b = _make_clip(ffmpeg, tmp_path / "b.mp4", 1.0, 660)
    listing = assemble.write_concat_list([a, b], tmp_path / "concat.txt")
    merged = tmp_path / "merged.mp4"
    assemble.run(assemble.build_concat_cmd(
        ffmpeg=ffmpeg, list_file=listing, dest=merged,
    ))
    duration = assemble.probe_duration(merged, assemble.find_ffprobe(), ffmpeg)
    # 每段因 AAC 帧对齐略长于目标（~50ms/段），拼接后累积
    assert 2.0 <= duration <= 2.2


def test_fade_keeps_duration_and_audio(tmp_path: pathlib.Path):
    """成片总长必须被 -t 卡死到计划值，不受前序分段的 AAC 累积误差影响。"""
    ffmpeg = _ffmpeg_or_skip()
    a = _make_clip(ffmpeg, tmp_path / "a.mp4", 2.0, 440)
    b = _make_clip(ffmpeg, tmp_path / "b.mp4", 2.0, 660)
    listing = assemble.write_concat_list([a, b], tmp_path / "concat.txt")
    merged = tmp_path / "merged.mp4"
    assemble.run(assemble.build_concat_cmd(
        ffmpeg=ffmpeg, list_file=listing, dest=merged,
    ))
    final = tmp_path / "final.mp4"
    assemble.run(assemble.build_fade_cmd(
        ffmpeg=ffmpeg, src=merged, dest=final,
        total_duration=4.0, fade_in=0.5, fade_out=0.5,
    ))
    duration = assemble.probe_duration(final, assemble.find_ffprobe(), ffmpeg)
    assert abs(duration - 4.0) < 0.06
    assert assemble.has_audio(final, assemble.find_ffprobe(), ffmpeg)


def test_ffmpeg_parse_fallback_matches_ffprobe(tmp_path: pathlib.Path):
    """没有 ffprobe 时，解析 ffmpeg -i 的回退路径要给出同样的答案。"""
    ffmpeg = _ffmpeg_or_skip()
    src = _make_clip(ffmpeg, tmp_path / "a.mp4", 1.5, 440)
    ffprobe = assemble.find_ffprobe()
    with_probe = assemble.probe_duration(src, ffprobe, ffmpeg)
    without_probe = assemble.probe_duration(src, "", ffmpeg)
    assert abs(with_probe - without_probe) < 0.05
    assert assemble.has_audio(src, "", ffmpeg) is True


def test_parse_fallback_reads_resolution(tmp_path: pathlib.Path):
    """只装了 ffmpeg、没装 ffprobe 时，也必须能读出分辨率。"""
    ffmpeg = _ffmpeg_or_skip()
    src = _make_clip(ffmpeg, tmp_path / "a.mp4", 1.0, 440)
    width, height = assemble.probe_dimensions(src, "", ffmpeg)
    assert (width, height) == (1216, 512)


def test_crop_changes_output_resolution(tmp_path: pathlib.Path):
    """真的跑一遍 ffmpeg，确认裁切生效且画幅落到 2.35:1。"""
    ffmpeg = _ffmpeg_or_skip()
    src = _make_clip(ffmpeg, tmp_path / "src.mp4", 2.0, 440)
    crop = assemble.build_crop_filter(1216, 512, 2.35)
    assert crop is not None
    dest = tmp_path / "cropped.mp4"
    assemble.run(assemble.build_trim_cmd(
        ffmpeg=ffmpeg, src=src, dest=dest, duration=1.0,
        has_audio_stream=True, crop=crop,
    ))
    width, height = assemble.probe_dimensions(dest, assemble.find_ffprobe(), ffmpeg)
    assert (width, height) == (1204, 512)
    assert abs(width / height - 2.35) < 0.005


def _make_tone(ffmpeg: str, dest: pathlib.Path, duration: float, gain_db: float) -> pathlib.Path:
    """造一段指定电平的纯音，用来验证响度测量。"""
    assemble.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
        "-af", f"volume={gain_db}dB",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", str(dest),
    ])
    return dest


def test_measure_loudness_finds_quiet_and_loud(tmp_path: pathlib.Path):
    """能区分出「很轻」和「正常」的素材，差值要对得上。"""
    ffmpeg = _ffmpeg_or_skip()
    quiet = _make_tone(ffmpeg, tmp_path / "quiet.m4a", 3.0, -30.0)
    loud = _make_tone(ffmpeg, tmp_path / "loud.m4a", 3.0, 0.0)

    quiet_lufs = assemble.measure_loudness(quiet, ffmpeg)
    loud_lufs = assemble.measure_loudness(loud, ffmpeg)
    assert quiet_lufs is not None and loud_lufs is not None
    # 30 dB 的电平差 ≈ 30 LU
    assert 25 <= (loud_lufs - quiet_lufs) <= 35


def test_measure_loudness_on_silent_track(tmp_path: pathlib.Path):
    """纯静音测不出来时返回 None（而不是抛异常或返回 -inf）。"""
    ffmpeg = _ffmpeg_or_skip()
    silent = tmp_path / "silent.m4a"
    assemble.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=1.0",
        "-c:a", "aac", str(silent),
    ])
    assert assemble.measure_loudness(silent, ffmpeg) is None


def test_gain_actually_raises_loudness(tmp_path: pathlib.Path):
    """给一段加 +18 dB，实测响度应该真的上去。"""
    ffmpeg = _ffmpeg_or_skip()
    src = _make_tone(ffmpeg, tmp_path / "src.m4a", 3.0, -30.0)
    before = assemble.measure_loudness(src, ffmpeg)
    assert before is not None

    dest = tmp_path / "boosted.m4a"
    assemble.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src), "-af", "volume=18dB", "-c:a", "aac", str(dest),
    ])
    after = assemble.measure_loudness(dest, ffmpeg)
    assert after is not None
    assert 15 <= (after - before) <= 21
