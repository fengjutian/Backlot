"""交付后处理（``h3.deliver``）的纯逻辑测试。"""

from __future__ import annotations

from pathlib import Path

from h3 import deliver


def test_build_filters_includes_scale_fade_and_title():
    vf, af = deliver.build_filters(
        10.0,
        deliver.DeliverOptions(
            scale=2, fade_in=0.3, fade_out=0.6, title="龙门客栈",
        ),
    )
    assert "scale=iw*2:ih*2" in vf
    assert "fade=t=in" in vf and "fade=t=out" in vf
    assert "drawtext=" in vf
    assert "fade=t=in" in af


def test_drawtext_escapes_special_chars():
    text = deliver._drawtext_escape("a:b'c%")
    assert r"\:" in text and r"\'" in text and r"\%" in text


def test_cut_volume_expression_dips_at_cuts():
    expr = deliver._cut_volume_expr((3.0, 6.5), 45)
    assert "between(t,2.9550,3.0450)" in expr
    assert "between(t,6.4550,6.5450)" in expr
    assert "0.35" in expr


def test_bed_adds_noise_and_amix():
    cmd = deliver.build_command(
        "ffmpeg", Path("in.mp4"), Path("out.mp4"), 10.0,
        deliver.DeliverOptions(bed_db=-42),
    )
    joined = " ".join(cmd)
    assert "anoisesrc" in joined
    assert "amix=inputs=2" in joined
    assert "-map [v]" in joined and "-map [a]" in joined
