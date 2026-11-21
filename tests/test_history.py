"""本机历史耗时与耗时预估（``h3.history``）的测试。

守住四件事：

1. **历史文件坏了不能炸流水线。** 一行手改坏的 JSON 只该丢那一行。
2. **记录失败绝不能影响出片。** 磁盘满、目录只读都只是「这次没记上」。
3. **估计优先用实测**，没有实测才外推，再没有才退回基线——并且**标注来源**，
   因为「基线」的误差可以到数倍。
4. **视频按帧数、图片按参考图数**，这两项是各自的主导变量——
   混着用会让双参考图镜头被严重低估（实测差 15 倍）。
"""

from __future__ import annotations

import json

import pytest

from h3 import history, plan, project as project_mod
from h3.config import Settings


@pytest.fixture()
def settings(tmp_path):
    return Settings(work_dir=tmp_path)


def _entry(**kwargs) -> history.Entry:
    base = dict(ts="2026-11-21T10:00:00", kind=history.KIND_VIDEO, job="S01", seconds=180.0)
    base.update(kwargs)
    return history.Entry(**base)


# --------------------------------------------------------------------------
# 记录与读取
# --------------------------------------------------------------------------


def test_record_then_load_roundtrip(settings):
    assert history.record(
        settings, history.KIND_VIDEO, "S01", 181.5,
        frames=73, width=1216, height=512, refs=1, vram_mib=4540,
    )
    entries = history.load(settings)
    assert len(entries) == 1
    found = entries[0]
    assert found.kind == history.KIND_VIDEO
    assert found.job == "S01"
    assert found.seconds == 181.5
    assert found.frames == 73
    assert found.refs == 1
    assert found.vram_mib == 4540


def test_record_appends(settings):
    history.record(settings, history.KIND_IMAGE, "S01", 41.3, refs=0)
    history.record(settings, history.KIND_IMAGE, "S03", 70.4, refs=1)
    assert len(history.load(settings)) == 2


def test_load_missing_file_returns_empty(settings):
    assert history.load(settings) == []


def test_load_skips_broken_lines(settings):
    """历史文件是人也会看的，手改坏一行不该让整条流水线读不出历史。"""
    path = history.history_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    good = json.dumps({"kind": "video", "job": "S01", "seconds": 100, "frames": 73})
    path.write_text(
        "\n".join([
            good,
            "{ 这不是 JSON",
            json.dumps({"kind": "video"}),           # 缺 seconds
            json.dumps(["不是对象"]),
            "",
            json.dumps({"kind": "image", "job": "S02", "seconds": 88.0, "refs": 2}),
        ]),
        encoding="utf-8",
    )
    entries = history.load(settings)
    assert [e.job for e in entries] == ["S01", "S02"]


def test_record_swallows_oserror(settings, tmp_path):
    """记账失败不许影响出片：path 指向一个目录时直接返回 False。"""
    assert history.record(settings, history.KIND_VIDEO, "x", 1.0, path=tmp_path) is False


def test_history_lives_under_work_dir(settings, tmp_path):
    assert history.history_path(settings) == tmp_path / history.HISTORY_FILENAME


# --------------------------------------------------------------------------
# 视频估计
# --------------------------------------------------------------------------


def test_video_measured_when_frames_match():
    entries = [_entry(frames=73, seconds=180.0), _entry(frames=73, seconds=190.0)]
    found = history.estimate_video(entries, 73)
    assert found.source == "measured"
    assert found.samples == 2
    assert found.seconds == pytest.approx(185.0)


def test_video_scaled_from_neighbour_frame_count():
    """只有 73 帧的样本时，56 帧按帧数线性外推——并如实标注是外推。"""
    found = history.estimate_video([_entry(frames=73, seconds=182.5)], 56)
    assert found.source == "scaled"
    assert found.seconds == pytest.approx(182.5 * 56 / 73)


def test_video_scaled_ignores_far_frames():
    """差了三档以上就不算「相邻」，但仍有样本可用，只是从整池外推。"""
    found = history.estimate_video([_entry(frames=22, seconds=100.0)], 260)
    assert found.source == "scaled"
    assert found.seconds > 100.0


def test_video_baseline_without_history():
    found = history.estimate_video([], 73)
    assert found.source == "baseline"
    assert found.samples == 0
    assert found.seconds == pytest.approx(
        history.VIDEO_BASE_SECONDS + history.VIDEO_SECONDS_PER_FRAME * 73
    )


def test_failures_are_not_used_as_samples():
    entries = [_entry(frames=73, seconds=180.0, ok=False)]
    assert history.estimate_video(entries, 73).source == "baseline"


# --------------------------------------------------------------------------
# 图片估计
# --------------------------------------------------------------------------


def test_image_measured_when_all_params_match():
    entries = [
        _entry(kind=history.KIND_IMAGE, frames=0, seconds=41.3,
               width=1216, height=512, refs=0),
    ]
    found = history.estimate_image(entries, width=1216, height=512, refs=0)
    assert found.source == "measured"
    assert found.seconds == pytest.approx(41.3)


def test_image_scales_by_area_for_same_refs():
    entries = [
        _entry(kind=history.KIND_IMAGE, frames=0, seconds=40.0,
               width=1216, height=512, refs=1),
    ]
    found = history.estimate_image(entries, width=2048, height=864, refs=1)
    assert found.source == "scaled"
    assert found.seconds == pytest.approx(40.0 * (2048 * 864) / (1216 * 512))


def test_image_refs_dominate_over_area():
    """同分辨率、参考图数不同时，参考图数是主导项。"""
    entries = [
        _entry(kind=history.KIND_IMAGE, frames=0, seconds=41.0,
               width=1216, height=512, refs=0),
    ]
    found = history.estimate_image(entries, width=1216, height=512, refs=2)
    assert found.source == "scaled"
    assert found.seconds > 41.0


def test_image_baseline_without_history():
    found = history.estimate_image([], width=1216, height=512, refs=2)
    assert found.source == "baseline"
    assert found.seconds == history.IMAGE_BASELINE_SECONDS[2]


def test_image_baseline_extrapolates_beyond_two_refs():
    assert history.image_baseline_seconds(3) > history.image_baseline_seconds(2)


# --------------------------------------------------------------------------
# 预测报告
# --------------------------------------------------------------------------


def test_forecast_total_and_slowest():
    forecast = history.Forecast()
    forecast.add("视频", "S01", history.Estimate(100.0))
    forecast.add("视频", "S08", history.Estimate(900.0))
    forecast.add("首帧图", "S08", history.Estimate(300.0))
    assert forecast.total_seconds == pytest.approx(1300.0)
    assert forecast.slowest is not None
    assert forecast.slowest.label == "S08"
    assert forecast.slowest.stage == "视频"


def test_forecast_render_has_a_total_line():
    forecast = history.Forecast()
    forecast.add("视频", "S01", history.Estimate(100.0, 0, "baseline"))
    text = forecast.render()
    assert "合计" in text
    assert "基线" in text
    assert "本机跑过一次之后会自动改用实测值" in text


def test_forecast_render_detail_lists_tasks():
    forecast = history.Forecast()
    forecast.add("视频", "S01", history.Estimate(100.0))
    forecast.add("视频", "S08", history.Estimate(900.0))
    summary = forecast.render()
    # 默认只给阶段合计 + 最慢那一个，其余任务不摊开
    assert "S08" in summary
    assert "S01" not in summary
    assert "S01" in forecast.render(detail=True)


def test_forecast_eta_mentions_sources():
    forecast = history.Forecast()
    forecast.add("视频", "S01", history.Estimate(2430.0, 3, "measured"))
    forecast.add("视频", "S02", history.Estimate(41.0, 0, "baseline"))
    line = forecast.eta()
    assert line.startswith("预计 ~")
    assert "本机历史 1 项" in line
    assert "基线 1 项" in line


def test_humanize():
    assert history.humanize(41) == "41 秒"
    assert history.humanize(600) == "10.0 分钟"
    assert history.humanize(9000).startswith("2 小时")


# --------------------------------------------------------------------------
# 三条流水线的入口
# --------------------------------------------------------------------------


def test_forecast_film_covers_every_task(settings):
    forecast = history.forecast_film(settings)
    expected = len(plan.ASSETS) + len(plan.SHOTS) * 2
    assert len(forecast.rows) == expected
    # 没有历史时全部走基线，并且不会崩
    assert {row.source for row in forecast.rows} == {"baseline"}


def test_forecast_film_uses_history_when_available(settings):
    """有实测样本时，对应那一档必须从基线切成实测。"""
    shot = plan.SHOTS[0]
    history.record(
        settings, history.KIND_VIDEO, shot.id, 123.0, frames=shot.frames,
        width=plan.VIDEO_RES[0], height=plan.VIDEO_RES[1], refs=1,
    )
    forecast = history.forecast_film(settings)
    row = next(r for r in forecast.rows if r.stage == "分镜视频" and r.label == shot.id)
    assert row.seconds == pytest.approx(123.0)
    assert row.source in {"measured", "scaled"}


def test_forecast_project_counts_relay_as_a_reference(settings):
    proj = project_mod.Project(
        name="demo",
        title="演示",
        shots=(
            project_mod.ProjectShot(id="S01", title="空镜", core="a empty ridge", frames=39),
            project_mod.ProjectShot(id="S02", title="接力", core="she walks", frames=73,
                                    refs=("prev",)),
        ),
    )
    forecast = history.forecast_project(settings, proj)
    rows = {(r.stage, r.label): r for r in forecast.rows}
    # S01 无参考图 → 走 0 图基线；S02 接力一张 → 走 1 图基线
    assert rows[("首帧图", "S01")].seconds == pytest.approx(history.IMAGE_BASELINE_SECONDS[0])
    assert rows[("首帧图", "S02")].seconds == pytest.approx(history.IMAGE_BASELINE_SECONDS[1])
    assert rows[("视频", "S02")].note.startswith("73 帧")


def test_forecast_clip_can_skip_the_image_stage(settings):
    with_image = history.forecast_clip(settings, frames=73)
    without = history.forecast_clip(settings, frames=73, skip_image=True)
    assert len(with_image.rows) == 2
    assert len(without.rows) == 1


def test_forecast_story_scales_with_scene_count(settings):
    two = history.forecast_story(settings, scenes=2, frames=73)
    four = history.forecast_story(settings, scenes=4, frames=73)
    assert len(two.rows) == 4
    assert four.total_seconds == pytest.approx(two.total_seconds * 2)


def test_cold_start_note_only_for_two_or_more_refs():
    assert history._cold_start_note(1) == ""
    assert "冷启动" in history._cold_start_note(2)


# --------------------------------------------------------------------------
# 阶段隔离：项目首帧图的样本不许污染分镜图预估
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("job", "kind", "expected"),
    [
        ("clip/rooftop", history.KIND_IMAGE, history.STAGE_FIRST_FRAME),
        ("clip/dragon-inn-S03", history.KIND_IMAGE, history.STAGE_FIRST_FRAME),
        ("S03", history.KIND_IMAGE, history.STAGE_SHOTS),
        ("A1", history.KIND_IMAGE, history.STAGE_ASSETS),
        ("S01", history.KIND_VIDEO, history.STAGE_VIDEO),
    ],
)
def test_effective_stage_infers_legacy_entries(job, kind, expected):
    """旧 history.jsonl 没有 stage 字段，按任务名补推，不能一刀切。"""
    entry = _entry(job=job, kind=kind)
    assert history.effective_stage(entry) == expected


def test_effective_stage_keeps_explicit_value():
    entry = _entry(kind=history.KIND_IMAGE, job="S03", stage=history.STAGE_FIRST_FRAME)
    assert history.effective_stage(entry) == history.STAGE_FIRST_FRAME


def test_unknown_job_stage_stays_unknown():
    """认不出来的任务名保持 unknown——宁可退回基线，也不猜。"""
    assert history.effective_stage(_entry(kind=history.KIND_IMAGE, job="whatever")) == (
        history.UNKNOWN_STAGE
    )


def test_record_writes_stage_and_load_reads_it(settings):
    history.record(
        settings, history.KIND_IMAGE, "clip/demo", 12.0, refs=1,
        width=1216, height=512, stage=history.STAGE_FIRST_FRAME,
    )
    (entry,) = history.load(settings)
    assert entry.stage == history.STAGE_FIRST_FRAME


def test_shot_estimate_ignores_first_frame_samples():
    """核心回归：clip 的首帧图样本再慢，也不许被当成 3136x1344 分镜图的样本。"""
    clips = [
        _entry(kind=history.KIND_IMAGE, job="clip/dragon-inn-S08", frames=0,
               seconds=1473.6, width=1216, height=512, refs=2),
        _entry(kind=history.KIND_IMAGE, job="clip/dragon-inn-S09", frames=0,
               seconds=589.2, width=1216, height=512, refs=1),
    ]
    shot = plan.SHOT_BY_ID["S03"]  # 3136x1344，单参考
    found = history.estimate_image(
        clips, width=shot.width, height=shot.height, refs=len(shot.refs),
        stage=history.STAGE_SHOTS,
    )
    assert found.source == "baseline"
    assert found.seconds == pytest.approx(history.IMAGE_BASELINE_SECONDS[1])


def test_shot_estimate_still_uses_shot_samples():
    shot = plan.SHOT_BY_ID["S03"]
    entries = [
        _entry(kind=history.KIND_IMAGE, job=shot.id, frames=0, seconds=63.0,
               width=shot.width, height=shot.height, refs=len(shot.refs),
               stage=history.STAGE_SHOTS),
    ]
    found = history.estimate_image(
        entries, width=shot.width, height=shot.height, refs=len(shot.refs),
        stage=history.STAGE_SHOTS,
    )
    assert found.source == "measured"
    assert found.seconds == pytest.approx(63.0)


def test_forecast_film_is_not_poisoned_by_clip_history(settings):
    """把本机那份被 clip 样本污染的历史复现出来：预估必须退回基线量级。"""
    for job, refs, seconds in (
        ("clip/dragon-inn-S06", 1, 517.0),
        ("clip/dragon-inn-S07", 1, 484.6),
        ("clip/dragon-inn-S08", 2, 1473.6),
    ):
        history.record(
            settings, history.KIND_IMAGE, job, seconds,
            width=1216, height=512, refs=refs,
        )
    forecast = history.forecast_film(settings)
    shots = [r for r in forecast.rows if r.stage == "分镜图"]
    assert {r.source for r in shots} == {"baseline"}
    assert forecast.total_seconds < 4 * 3600


def test_forecast_project_uses_first_frame_stage(settings):
    """项目模式自己的样本（clip/）仍然可用——隔离不是禁用。"""
    history.record(
        settings, history.KIND_IMAGE, "clip/dragon-inn-S01", 30.0,
        width=1216, height=512, refs=0, stage=history.STAGE_FIRST_FRAME,
    )
    proj = project_mod.Project(
        name="demo",
        title="演示",
        shots=(
            project_mod.ProjectShot(id="S01", title="空镜", core="a ridge", frames=39,
                                    width=1216, height=512),
        ),
    )
    forecast = history.forecast_project(settings, proj)
    row = next(r for r in forecast.rows if r.stage == "首帧图")
    assert row.source in {"measured", "scaled"}
    assert row.seconds == pytest.approx(30.0)
