"""量化验收（``h3.qa``）的纯逻辑测试：不抽帧、不碰 numpy。"""

from __future__ import annotations

from h3 import qa


def _row(sid, motion=5.0, rgb=(120.0, 120.0, 120.0)):
    return qa.ShotMetrics(sid, 39, motion, motion, 100.0, rgb)


def test_report_flags_still_shot():
    report = qa.QaReport([_row("S01"), _row("S02", motion=1.2)])
    assert [r.id for r in report.stills] == ["S02"]
    assert any("S02 是静帧级" in p for p in report.problems)
    assert not report.ok


def test_report_flags_tone_spread():
    report = qa.QaReport([
        _row("S01", rgb=(110.0, 110.0, 110.0)),
        _row("S02", rgb=(200.0, 200.0, 200.0)),
    ])
    assert report.tone_spread == 90.0
    assert any("主体亮度极差" in p for p in report.problems)
    assert not report.ok


def test_report_passes_when_motion_and_tone_are_fine():
    report = qa.QaReport([
        _row("S01", motion=5.0, rgb=(120.0, 120.0, 120.0)),
        _row("S02", motion=6.0, rgb=(125.0, 125.0, 125.0)),
    ])
    assert report.problems == []
    assert report.ok


def test_report_summary_and_render():
    report = qa.QaReport([_row("S01", motion=5.0), _row("S02", motion=1.0)])
    text = report.render(title="验收")
    assert "验收" in text
    assert "静帧级镜数(<2.0) 1/2" in text
    assert report.summary().startswith("平均帧间差异")


def test_missing_dependencies_raise_a_clear_error(monkeypatch):
    """缺 numpy/Pillow 时要把安装命令说出来，而不是一个 ImportError。"""
    import builtins

    import pytest

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name in {"numpy", "PIL"} or name.startswith("PIL."):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(qa.QaDependencyError) as excinfo:
        qa._need_deps()
    text = str(excinfo.value)
    assert "pip install" in text
    assert "numpy" in text


def test_measure_video_uses_rawvideo_and_keeps_only_the_mid_frame(tmp_path):
    """不落逐帧 PNG；只有对照图要的中间帧按原分辨率抽一张。"""
    import pytest

    pytest.importorskip("numpy")
    pytest.importorskip("PIL")

    from h3 import assemble

    try:
        ffmpeg = assemble.find_ffmpeg()
    except assemble.FfmpegError as exc:
        pytest.skip(str(exc))

    src = tmp_path / "moving.mp4"
    assemble.run([
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1:r=24",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src),
    ])

    keep = tmp_path / "keep"
    metrics = qa.measure_video(ffmpeg, src, tmp_path, keep, label="S01")

    assert metrics is not None
    assert metrics.id == "S01"
    assert metrics.frames >= 20
    assert metrics.motion > 1.0, "测试图案逐帧变化，不该被判成静帧"
    assert (keep / "S01-mid.png").is_file()
    assert not list(tmp_path.glob("f*.png")), "不该再落逐帧 PNG"

def test_expected_still_shot_is_not_a_problem():
    report = qa.QaReport(
        [_row("S01"), _row("S08", motion=1.2)],
        expected_still=frozenset({"S08"}),
    )
    assert [r.id for r in report.unexpected_stills] == []
    assert report.problems == []
    assert report.ok
    assert "其中有意静止 1" in report.summary()
    assert "静帧级（有意）" in report.render()


def test_unexpected_still_still_fails():
    report = qa.QaReport(
        [_row("S01"), _row("S09", motion=1.2)],
        expected_still=frozenset({"S08"}),
    )
    assert [r.id for r in report.unexpected_stills] == ["S09"]
    assert any("S09 是静帧级" in p for p in report.problems)
    assert not report.ok
