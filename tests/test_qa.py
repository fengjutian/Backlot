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

