"""批量执行骨架（``h3.runner.run_graph``）的编排级测试。

这里不碰 ComfyUI、不碰 ffmpeg：用一个假 client 把
「提交 → 等结果 → 落盘 → 报显存」这条路径走通。
之前这段是测试盲区，分段拼片护栏那种 bug 才有机会漏过去。
"""

from __future__ import annotations

from pathlib import Path

from h3 import runner
from h3.config import Settings


class FakeClient:
    def __init__(self, *, outputs: bool = True, vram_used: int = 2 * 1024 ** 3) -> None:
        self.outputs = outputs
        self.vram_used = vram_used
        self.queued: list[dict] = []

    def queue_prompt(self, graph, **kwargs):
        self.queued.append(graph)
        return "p1"

    def wait_for(self, prompt_id, *, poll, timeout):
        return {"outputs": {"8": {"images": [{"filename": "x.png"}]}}}

    def collect_outputs(self, entry, dest_dir: Path):
        if not self.outputs:
            return []
        dest_dir.mkdir(parents=True, exist_ok=True)
        target = dest_dir / "x.png"
        target.write_bytes(b"png")
        return [target]

    def vram_snapshot(self):
        return (self.vram_used, 8 * 1024 ** 3)


def _run(tmp_path, client, job_id="A1"):
    settings = Settings(work_dir=tmp_path / "work")
    dest = settings.assets_dir / f"{job_id}.png"
    return runner.run_graph(
        client=client,
        settings=settings,
        job_id=job_id,
        graph={"1": {"class_type": "X", "inputs": {}}},
        dest=dest,
        log=lambda _s: None,
        timeout=10,
    ), dest


def test_run_graph_saves_output_and_cleans_staging(tmp_path):
    result, dest = _run(tmp_path, FakeClient())
    assert result.ok
    assert result.output == dest
    assert dest.read_bytes() == b"png"
    assert not list(dest.parent.glob(".staging_*")), "staging 目录没清干净"
    assert "显存 2048 MiB" in result.message


def test_run_graph_reports_no_output(tmp_path):
    result, dest = _run(tmp_path, FakeClient(outputs=False))
    assert not result.ok
    assert "没有产出任何文件" in result.message
    assert not dest.exists()
    assert not list(dest.parent.glob(".staging_*"))


def test_run_graph_flattens_slash_in_job_id(tmp_path):
    """job_id 带 "/" 时 staging 目录名必须拍平，否则 rmtree 只删得掉最底层。"""
    result, dest = _run(tmp_path, FakeClient(), job_id="clip/rooftop/video")
    assert result.ok
    assert not list(dest.parent.glob(".staging_*"))
    assert not list(dest.parent.glob(".staging_clip*"))


# --------------------------------------------------------------------------
# 三阶段统一调度：每个阶段仍要落在自己的目录 / 自己的 stage 上
# --------------------------------------------------------------------------


class StageClient:
    """只需要 upload_image 的假 client。"""

    def __init__(self) -> None:
        self.uploaded: list[str] = []

    def upload_image(self, path):
        self.uploaded.append(Path(path).name)
        return Path(path).name


def _fake_run_graph(*, client, settings, job_id, graph, dest, log, timeout):
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    Path(dest).write_bytes(b"out")
    return runner.JobResult(job_id, True, 1.0, Path(dest), "ok")


def _env(tmp_path):
    return Settings(work_dir=tmp_path / "work")


def test_run_assets_records_the_assets_stage(tmp_path, monkeypatch):
    from h3 import history, plan

    monkeypatch.setattr(runner, "run_graph", _fake_run_graph)
    settings = _env(tmp_path)
    report = runner.run_assets(StageClient(), settings, assets=(plan.ASSETS[0],))

    assert report.results[0].ok
    assert (settings.assets_dir / "A1.png").is_file()
    assert history.load(settings)[-1].stage == history.STAGE_ASSETS


def test_run_shots_missing_reference_stops_early(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "run_graph", _fake_run_graph)
    settings = _env(tmp_path)
    report = runner.run_shots(StageClient(), settings, only=["S03"])

    assert not report.results[0].ok
    assert "参考图 A1.png 不存在" in report.results[0].message


def test_run_videos_requires_the_storyboard_first(tmp_path, monkeypatch):
    from h3 import advice

    monkeypatch.setattr(runner, "run_graph", _fake_run_graph)
    settings = _env(tmp_path)
    report = runner.run_videos(StageClient(), settings, only=["S01"])
    assert not report.results[0].ok
    assert "分镜图 S01.png 不存在" in report.results[0].message
    # 这条报错必须继续命中「前置产物缺失」的诊断规则
    assert "前置产物" in advice.explain(report.results[0].message)


def test_run_videos_uploads_frame_and_records_video_stage(tmp_path, monkeypatch):
    from h3 import history

    monkeypatch.setattr(runner, "run_graph", _fake_run_graph)
    settings = _env(tmp_path)
    settings.shots_dir.mkdir(parents=True, exist_ok=True)
    (settings.shots_dir / "S01.png").write_bytes(b"png")

    client = StageClient()
    report = runner.run_videos(client, settings, only=["S01"])

    assert report.results[0].ok
    assert client.uploaded == ["S01.png"]
    assert (settings.videos_dir / "S01.mp4").is_file()
    assert history.load(settings)[-1].stage == history.STAGE_VIDEO


# --------------------------------------------------------------------------
# 产物指纹：参数没变才跳过
# --------------------------------------------------------------------------


def _counting_run(monkeypatch):
    calls: list[str] = []

    def fake(**kwargs):
        calls.append(kwargs["job_id"])
        return _fake_run_graph(**kwargs)

    monkeypatch.setattr(runner, "run_graph", fake)
    return calls


def test_same_parameters_skip_after_first_run(tmp_path, monkeypatch):
    from h3 import plan

    calls = _counting_run(monkeypatch)
    settings = _env(tmp_path)

    first = runner.run_assets(StageClient(), settings, assets=(plan.ASSETS[0],))
    assert first.results[0].ok
    assert calls == ["A1"]

    second = runner.run_assets(StageClient(), settings, assets=(plan.ASSETS[0],))
    assert second.results[0].ok
    assert calls == ["A1"], "同样的参数不该重跑"
    assert "参数一致" in second.results[0].message


def test_changed_seed_reruns(tmp_path, monkeypatch):
    """``--seed-bump`` 必须真的生效，不能被「已存在」吞掉。"""
    from h3 import plan

    calls = _counting_run(monkeypatch)
    settings = _env(tmp_path)

    runner.run_assets(StageClient(), settings, assets=(plan.ASSETS[0],))
    bumped = runner.run_assets(
        StageClient(), settings, assets=(plan.ASSETS[0],), seed_bump=1,
    )

    assert bumped.results[0].ok
    assert calls == ["A1", "A1"], "seed 变了就该重跑"


def test_changed_prompt_reruns(tmp_path, monkeypatch):
    from h3 import plan

    calls = _counting_run(monkeypatch)
    settings = _env(tmp_path)

    runner.run_shots(StageClient(), settings, only=["S01"])
    # 换一份提示词（等价于改了 plan.py），指纹应当变
    original = plan.SHOTS[0]
    changed = type(original)(
        id=original.id, title=original.title, start=original.start,
        duration=original.duration, width=original.width, height=original.height,
        seed=original.seed, video_seed=original.video_seed,
        frames=original.frames, prompt=original.prompt + " extra detail",
        video_prompt=original.video_prompt, refs=original.refs, note=original.note,
    )
    monkeypatch.setattr(runner.plan, "SHOTS", (changed,) + plan.SHOTS[1:])

    report = runner.run_shots(StageClient(), settings, only=["S01"])
    assert report.results[0].ok
    assert calls == ["S01", "S01"]


def test_unknown_fingerprint_skips_with_a_hint(tmp_path, monkeypatch):
    """旧产物没有指纹记录：按「跳过」处理（不白烧 GPU），但要说出来。"""
    from h3 import plan

    calls = _counting_run(monkeypatch)
    settings = _env(tmp_path)
    settings.ensure_dirs()
    (settings.assets_dir / "A1.png").write_bytes(b"legacy")

    report = runner.run_assets(StageClient(), settings, assets=(plan.ASSETS[0],))

    assert report.results[0].ok
    assert calls == []
    assert "没有指纹" in report.results[0].message
    assert "--force" in report.results[0].message


def test_dry_run_skips_nothing_and_uploads_nothing(tmp_path, monkeypatch, capsys):
    """dry-run：不看旧产物、不上传参考图、不联网。"""
    from h3 import plan

    calls = _counting_run(monkeypatch)
    settings = _env(tmp_path)
    settings.ensure_dirs()
    (settings.assets_dir / "A1.png").write_bytes(b"ref")

    client = StageClient()
    report = runner.run_assets(
        client, settings, assets=(plan.ASSETS[1],), dry_run=True,
    )

    assert report.results[0].ok
    assert calls == []
    assert client.uploaded == []
    assert "MiniMaxH3ImageConditioning" in capsys.readouterr().out


def test_video_dry_run_does_not_upload_the_frame(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "run_graph", _fake_run_graph)
    settings = _env(tmp_path)
    settings.shots_dir.mkdir(parents=True, exist_ok=True)
    (settings.shots_dir / "S01.png").write_bytes(b"png")

    client = StageClient()
    report = runner.run_videos(client, settings, only=["S01"], dry_run=True)

    assert report.results[0].ok
    assert client.uploaded == []
    assert "MiniMaxH3ImageToVideo" in capsys.readouterr().out
