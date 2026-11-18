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
    """成片总长必须被 -t 卡死到计划值，不受上游分段的 AAC 累积误差影响。"""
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
