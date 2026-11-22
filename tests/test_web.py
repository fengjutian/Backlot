"""``h3.web``（FastAPI 输入页）的测试。

重点守住四条：

1. **网页版和命令行产出必须一致** —— 后端调的必须是 ``h3.clip.run_clip``，
   不能自己另写一套拼装逻辑，否则两边片子会分叉。
2. **帧数 / 分辨率的硬约束要在入口就拦住** —— 别等提交到 ComfyUI 才失败。
3. **产物路径不能被穿越** —— ``/media/`` 只准读 ``work/clip`` 里的东西。
4. **任务队列是单 worker** —— 8GB 显存不能并行采样。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from h3 import clip as clip_mod
from h3.client import ComfyError
from h3.config import Settings
from h3.web import app as web_app


# --------------------------------------------------------------------------
# 夹具
# --------------------------------------------------------------------------


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    s = Settings(work_dir=tmp_path)
    s.ensure_dirs()
    return s


@pytest.fixture()
def client(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """ComfyUI 离线的客户端。"""
    monkeypatch.setattr(web_app, "ComfyClient", _OfflineComfy)
    return TestClient(web_app.create_app(settings))


class _OfflineComfy:
    """连不上的 ComfyUI。"""

    def __init__(self, server: str, **kwargs) -> None:
        self.server = server
        self.kwargs = kwargs

    def ping(self) -> bool:
        return False

    def queue(self) -> dict:
        raise ComfyError("offline")

    def system_stats(self) -> dict:
        raise ComfyError("offline")

    def vram_snapshot(self, stats=None) -> tuple[int, int]:
        return (0, 0)


class _OnlineComfy(_OfflineComfy):
    def ping(self) -> bool:
        return True

    def queue(self) -> dict:
        return {"queue_running": [], "queue_pending": []}

    def system_stats(self) -> dict:
        return {"devices": [{"vram_total": 8 * 10**9, "vram_free": 4 * 10**9}]}

    def vram_snapshot(self, stats=None) -> tuple[int, int]:
        return (4 * 10**9, 8 * 10**9)


def _stub_run_clip(client, settings, *, core, name="clip", log=None, **kw):
    """假的 run_clip：真的落文件，但完全不碰 ComfyUI。"""
    texts = clip_mod.compose_clip_prompts(core)
    img = settings.clips_dir / f"{name}.png"
    vid = settings.clips_dir / f"{name}.mp4"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 32)
    if log:
        log("  生成首帧图 ...")
        log("  生成视频 ...")
    return clip_mod.ClipResult(name, img, vid, 1.5, True, "ok", texts, 0.0)


# --------------------------------------------------------------------------
# 页面
# --------------------------------------------------------------------------


def test_index_page_served(client: TestClient):
    r = client.get("/")
    assert r.status_code == 200
    body = r.text
    assert "空山剑影" in body
    assert 'id="prompt"' in body
    assert 'id="btn-run"' in body


def test_index_page_has_no_external_asset_dependency(client: TestClient):
    """页面不能有外链图片——离线打开不能裂图（字体 CDN 除外）。"""
    body = client.get("/").text
    for bad in ('src="http://', 'src="https://', "src='http://", "src='https://"):
        assert bad not in body, f"页面里有外链图片: {bad}"


def test_openapi_schema_available(client: TestClient):
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert "/api/clips" in r.json()["paths"]


# --------------------------------------------------------------------------
# 健康状态
# --------------------------------------------------------------------------


def test_health_reports_comfy_offline(client: TestClient):
    h = client.get("/api/health").json()
    assert h["comfy"] is False
    assert h["vram_total"] == 0


def test_health_reports_comfy_online(settings: Settings, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(web_app, "ComfyClient", _OnlineComfy)
    h = TestClient(web_app.create_app(settings)).get("/api/health").json()
    assert h["comfy"] is True
    assert h["vram_total"] == 8 * 10**9


# --------------------------------------------------------------------------
# 提示词预览
# --------------------------------------------------------------------------


def test_prompts_endpoint_returns_three_part_structure(client: TestClient):
    r = client.post(
        "/api/prompts",
        json={"prompt": "a lone swordswoman in the mist", "motion": "she walks slowly"},
    )
    assert r.status_code == 200
    data = r.json()
    assert "integrated_multimodal_description:" in data["video"]
    assert "overall_soundscape:" in data["video"]
    assert "non_diegetic_music:" in data["video"]
    assert data["image"].startswith("a lone swordswoman")


def test_prompts_endpoint_rejects_empty_prompt(client: TestClient):
    r = client.post("/api/prompts", json={"prompt": ""})
    assert r.status_code == 422


def test_prompts_endpoint_never_leaks_negation_into_scene(client: TestClient):
    """和命令行同一套铁律：主体段不许出现否定词。"""
    import re

    data = client.post(
        "/api/prompts", json={"prompt": "a swordswoman standing on a rooftop"}
    ).json()
    body = data["image"].split("\n\n")[0]
    assert not re.findall(r"\b(no|not|without|never|avoid)\b", body, re.I)


# --------------------------------------------------------------------------
# 参考图上传
# --------------------------------------------------------------------------


def test_upload_saves_file_and_returns_relative_path(client: TestClient, settings: Settings):
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 16
    r = client.post("/api/uploads", files={"file": ("ref.png", png, "image/png")})
    assert r.status_code == 200
    path = r.json()["path"]
    assert not Path(path).is_absolute()
    assert (settings.work_dir / path).is_file()


def test_upload_rejects_unsupported_extension(client: TestClient):
    r = client.post("/api/uploads", files={"file": ("x.txt", b"hello", "text/plain")})
    assert r.status_code == 400


def test_upload_rejects_empty_file(client: TestClient):
    r = client.post("/api/uploads", files={"file": ("ref.png", b"", "image/png")})
    assert r.status_code == 400


# --------------------------------------------------------------------------
# 访问控制 / 上传上限 / 参考图越界
# --------------------------------------------------------------------------


@pytest.fixture()
def token_client(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(web_app, "ComfyClient", _OfflineComfy)
    return TestClient(web_app.create_app(settings, token="s3cret"))


def test_token_is_required_for_api(token_client: TestClient):
    assert token_client.get("/api/health").status_code == 401
    assert token_client.get("/api/health", headers={"X-H3-Token": "s3cret"}).status_code == 200


def test_query_token_sets_cookie_for_the_page(token_client: TestClient):
    """浏览器第一次用 /?token=… 打开，之后页面里的 fetch 靠 cookie 通过。"""
    r = token_client.get("/?token=s3cret")
    assert r.status_code == 200
    assert "h3_token" in token_client.cookies
    assert token_client.get("/api/health").status_code == 200


def test_wrong_token_is_rejected(token_client: TestClient):
    assert token_client.get("/api/health?token=nope").status_code == 401


def test_upload_has_a_size_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(web_app, "MAX_UPLOAD_BYTES", 16)
    r = client.post("/api/uploads", files={"file": ("ref.png", b"x" * 17, "image/png")})
    assert r.status_code == 413


def test_ref_must_stay_inside_work(settings: Settings, tmp_path: Path):
    manager = web_app.JobManager(settings)
    outside = tmp_path.parent / "outside.png"
    with pytest.raises(web_app.HTTPException) as excinfo:
        manager._resolve_ref(str(outside))
    assert excinfo.value.status_code == 400

    inside = settings.clips_dir / "_uploads" / "ok.png"
    inside.parent.mkdir(parents=True, exist_ok=True)
    inside.write_bytes(b"png")
    assert manager._resolve_ref(str(inside)) == inside.resolve()


# --------------------------------------------------------------------------
# 提交生成
# --------------------------------------------------------------------------


def test_submit_rejects_frame_off_grid(client: TestClient):
    """帧数不在 17k+5 网格上，必须在入口就拦下。"""
    r = client.post("/api/clips", json={"prompt": "a swordswoman", "frames": 60})
    assert r.status_code == 400
    assert "17k+5" in r.json()["detail"]


def test_submit_rejects_resolution_not_multiple_of_32(client: TestClient):
    r = client.post(
        "/api/clips",
        json={"prompt": "a swordswoman", "frames": 73, "width": 1000, "height": 864},
    )
    assert r.status_code == 400
    assert "32" in r.json()["detail"]


def test_submit_rejects_empty_prompt(client: TestClient):
    r = client.post("/api/clips", json={"prompt": "   "})
    assert r.status_code in (400, 422)


def test_submit_returns_job_id_immediately(client: TestClient):
    """提交接口**不阻塞**：立刻返回 job id，生成在后台跑。

    注意状态不一定是 queued——ComfyUI 离线时后台线程会秒失败，
    直接进 error。这反而是想要的行为：早失败早知道。
    """
    r = client.post("/api/clips", json={"prompt": "a lone swordswoman", "frames": 73})
    assert r.status_code == 202
    body = r.json()
    assert body["id"]
    assert body["status"] in {"queued", "running", "done", "error"}
    # 返回的 id 能取回来
    assert client.get(f"/api/clips/{body['id']}").json()["id"] == body["id"]


def test_job_completes_and_media_is_served(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    """整条 HTTP 路径：提交 → 轮询 → 拿到视频。"""
    monkeypatch.setattr(web_app.clip_mod, "run_clip", _stub_run_clip)
    monkeypatch.setattr(web_app, "ComfyClient", _OnlineComfy)

    job_id = client.post(
        "/api/clips", json={"prompt": "a lone swordswoman", "frames": 73, "name": "demo"}
    ).json()["id"]

    # 后台线程是异步的，轮询到结束为止
    import time

    for _ in range(100):
        job = client.get(f"/api/clips/{job_id}").json()
        if job["status"] in {"done", "error"}:
            break
        time.sleep(0.05)

    assert job["status"] == "done", job
    assert job["video"] == "/media/demo.mp4"
    assert job["image"] == "/media/demo.png"
    assert job["prompts"]["video"].startswith("integrated_multimodal_description:")

    vid = client.get(job["video"])
    assert vid.status_code == 200
    assert vid.content

    img = client.get(job["image"])
    assert img.status_code == 200


def test_job_uses_real_run_clip(settings: Settings, monkeypatch: pytest.MonkeyPatch):
    """**回归**：网页版必须调 h3.clip.run_clip，不能另写一套。

    这条断言锁的是「网页版和命令行产出必须一致」这条底线——
    一旦有人为了让网页跑得快而在 web 包里重写拼装逻辑，这测试立刻红。
    """
    seen: dict = {}

    def _spy(client, settings_, **kw):
        seen.update(kw)
        return _stub_run_clip(client, settings_, **kw)

    monkeypatch.setattr(web_app.clip_mod, "run_clip", _spy)
    monkeypatch.setattr(web_app, "ComfyClient", _OnlineComfy)
    tc = TestClient(web_app.create_app(settings))

    tc.post("/api/clips", json={"prompt": "a lone swordswoman", "frames": 56, "motion": "walks"})

    import time

    for _ in range(100):
        jobs = tc.get("/api/clips").json()["jobs"]
        if jobs and jobs[0]["status"] in {"done", "error"}:
            break
        time.sleep(0.05)

    assert seen.get("core") == "a lone swordswoman"
    assert seen.get("frames") == 56
    assert seen.get("motion") == "walks"


def test_job_reports_error_when_comfy_offline(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    """ComfyUI 挂了要把原因写进任务状态，而不是静默失败。"""
    monkeypatch.setattr(web_app.clip_mod, "run_clip", _stub_run_clip)

    job_id = client.post("/api/clips", json={"prompt": "a lone swordswoman"}).json()["id"]

    import time

    for _ in range(100):
        job = client.get(f"/api/clips/{job_id}").json()
        if job["status"] in {"done", "error"}:
            break
        time.sleep(0.05)

    assert job["status"] == "error"
    assert "ComfyUI" in job["error"]


def test_missing_reference_image_marks_job_failed(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(web_app.clip_mod, "run_clip", _stub_run_clip)
    monkeypatch.setattr(web_app, "ComfyClient", _OnlineComfy)

    job_id = client.post(
        "/api/clips", json={"prompt": "a lone swordswoman", "refs": ["work/clip/nope.png"]}
    ).json()["id"]

    import time

    for _ in range(100):
        job = client.get(f"/api/clips/{job_id}").json()
        if job["status"] in {"done", "error"}:
            break
        time.sleep(0.05)

    assert job["status"] == "error"
    assert "nope.png" in job["error"]


def test_unknown_job_id_returns_404(client: TestClient):
    assert client.get("/api/clips/doesnotexist").status_code == 404


def test_history_lists_submitted_jobs(client: TestClient):
    client.post("/api/clips", json={"prompt": "a lone swordswoman", "name": "one"})
    client.post("/api/clips", json={"prompt": "a lone swordsman", "name": "two"})
    jobs = client.get("/api/clips").json()["jobs"]
    assert len(jobs) == 2
    # 最近的排前面
    assert jobs[0]["name"] == "two"


# --------------------------------------------------------------------------
# 产物读取
# --------------------------------------------------------------------------


def test_media_blocks_path_traversal(client: TestClient, settings: Settings):
    """``/media/`` 不准跳出 work/clip。"""
    outside = settings.work_dir / "secret.txt"
    outside.write_text("top secret", encoding="utf-8")
    r = client.get("/media/../secret.txt")
    assert r.status_code in (400, 404)
    assert "top secret" not in r.text


def test_media_missing_file_returns_404(client: TestClient):
    assert client.get("/media/nothing.mp4").status_code == 404


# --------------------------------------------------------------------------
# 并发模型
# --------------------------------------------------------------------------


def test_job_pool_is_single_worker(settings: Settings):
    """8GB 显存下不能并行采样——队列必须是单 worker。"""
    manager = web_app.JobManager(settings)
    assert manager._pool._max_workers == 1
    manager.shutdown()


def test_names_do_not_collide(settings: Settings):
    """同名片段不能互相覆盖，否则第二次生成会把第一次的产物顶掉。"""
    manager = web_app.JobManager(settings)
    (settings.clips_dir / "demo.mp4").write_bytes(b"x")
    name = manager._resolve_name("demo")
    assert name != "demo"
    assert name.startswith("demo")
    manager.shutdown()


# --------------------------------------------------------------------------
# 多场景故事
# --------------------------------------------------------------------------


def _stub_run_story(client, settings, *, core, name="story", log=None, on_scene=None, **kw):
    """假的 run_story：真的落文件，但不碰 ComfyUI。

    刻意走真实的 :func:`split_scenes`，这样「网页看到的场景数」
    和「拆分逻辑算出来的场景数」是同一份，不会各算各的。
    """
    sb = web_app.storyboard_mod
    scenes, note = sb.split_scenes(core, limit=kw.get("limit") or 0)
    results = []
    for scene in scenes:
        stem = f"{name}-{scene.index:02d}"
        img = settings.clips_dir / f"{stem}.png"
        vid = settings.clips_dir / f"{stem}.mp4"
        img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
        vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 32)
        r = sb.SceneResult(scene, True, "ok", 1.5, img, vid)
        results.append(r)
        if on_scene is not None:
            on_scene(scene.index, "done", r)
    final = settings.clips_dir / f"{name}.mp4"
    final.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 32)
    return sb.StoryResult(results, final, True, f"拼接 {len(results)} 个场景", 3.0, note)


def test_story_split_returns_scenes(client: TestClient):
    r = client.post(
        "/api/story/split",
        json={"prompt": "剑出鞘。刺客冲上来。他挥剑斩击。"},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["count"] == 3
    assert data["scenes"][0]["index"] == 1
    assert data["scenes"][0]["shot_type"]


def test_story_split_caps_scene_count(client: TestClient):
    """「自动」也要有硬上限——一段长故事不能拆出二十个场景。"""
    text = "。".join(f"场景{i}剑客独立" for i in range(1, 20))
    data = client.post("/api/story/split", json={"prompt": text}).json()
    assert data["count"] == web_app.storyboard_mod.MAX_SCENES


def test_story_split_rejects_empty_prompt(client: TestClient):
    r = client.post("/api/story/split", json={"prompt": "   "})
    assert r.status_code in (400, 422)


def test_story_submit_rejects_frames_off_grid(client: TestClient):
    """帧数不在 17k+5 网格上，入口就拦掉，别等提交到 ComfyUI 才失败。"""
    r = client.post(
        "/api/story", json={"prompt": "剑出鞘。", "frames": 30}
    )
    assert r.status_code == 400
    assert "17k+5" in r.json()["detail"]


def test_story_submit_rejects_limit_over_max(client: TestClient):
    r = client.post(
        "/api/story", json={"prompt": "剑出鞘。", "limit": web_app.MAX_SCENES + 1}
    )
    assert r.status_code == 422


def test_story_submit_returns_job_with_scenes(client: TestClient):
    """提交后**立刻**就能看到拆分结果，不用等生成。"""
    r = client.post(
        "/api/story", json={"prompt": "剑出鞘。刺客冲上来。"}
    )
    assert r.status_code == 202
    job = r.json()
    assert job["kind"] == "story"
    assert len(job["scenes"]) == 2
    assert job["scenes"][0]["status"] == "pending"


def test_story_job_completes_and_media_served(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    """整条 HTTP 路径：提交 → 轮询 → 分镜视频能取到。"""
    monkeypatch.setattr(web_app.storyboard_mod, "run_story", _stub_run_story)
    monkeypatch.setattr(web_app, "ComfyClient", _OnlineComfy)

    job_id = client.post(
        "/api/story", json={"prompt": "剑出鞘。刺客冲上来。", "name": "story-demo"}
    ).json()["id"]

    import time

    for _ in range(100):
        job = client.get(f"/api/story/{job_id}").json()
        if job["status"] in {"done", "error"}:
            break
        time.sleep(0.05)

    assert job["status"] == "done", job
    assert job["kind"] == "story"
    assert job["video"] == "/media/story-demo.mp4"
    assert len(job["scenes"]) == 2

    # 分镜的媒体路径也是完整路径（前端直接拿来用，不再拼 /media/）
    assert job["scenes"][0]["video"] == "/media/story-demo-01.mp4"
    assert job["scenes"][0]["status"] == "done"

    assert client.get(job["video"]).status_code == 200
    assert client.get(job["scenes"][0]["video"]).status_code == 200


def test_story_scene_media_paths_are_served(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
):
    """分镜行的 /media/ 路径要真的取得到。"""
    monkeypatch.setattr(web_app.storyboard_mod, "run_story", _stub_run_story)
    monkeypatch.setattr(web_app, "ComfyClient", _OnlineComfy)

    job_id = client.post(
        "/api/story", json={"prompt": "剑出鞘。刺客冲上来。", "name": "s2"}
    ).json()["id"]

    import time

    for _ in range(100):
        job = client.get(f"/api/story/{job_id}").json()
        if job["status"] in {"done", "error"}:
            break
        time.sleep(0.05)

    for scene in job["scenes"]:
        assert scene["video"].startswith("/media/")
        assert client.get(scene["video"]).status_code == 200


def test_story_jobs_use_distinct_names(settings: Settings):
    """两段不同的中文故事不能撞名——一条故事要产出 N 个文件。"""
    manager = web_app.JobManager(settings)
    a = manager._resolve_name(web_app.storyboard_mod.story_slug("第一段故事"))
    b = manager._resolve_name(web_app.storyboard_mod.story_slug("第二段故事"))
    assert a != b
    manager.shutdown()


def test_story_job_appears_in_history(client: TestClient):
    client.post("/api/story", json={"prompt": "剑出鞘。刺客冲上来。"})
    jobs = client.get("/api/clips").json()["jobs"]
    assert any(j["kind"] == "story" for j in jobs)

# --------------------------------------------------------------------------
# 帧数网格 / 风格底座 / 健康检查 / 任务淘汰
# --------------------------------------------------------------------------


def test_frame_counts_beyond_107_are_accepted(client: TestClient):
    """124 也在 17k+5 网格上，不该被一张只到 107 的白名单挡住。"""
    response = client.post("/api/clips", json={"prompt": "竹林空镜", "frames": 124})
    assert response.status_code == 202


def test_frames_off_grid_are_rejected(client: TestClient):
    response = client.post("/api/clips", json={"prompt": "竹林空镜", "frames": 123})
    assert response.status_code == 400


def test_preview_respects_the_style_request(client: TestClient):
    from h3 import prompts

    default = client.post("/api/prompts", json={"prompt": "竹林空镜"}).json()
    assert prompts.STYLE_BIBLE in default["image"]

    none = client.post(
        "/api/prompts", json={"prompt": "竹林空镜", "style": "@none"},
    ).json()
    assert prompts.STYLE_BIBLE not in none["image"]


def test_unknown_style_is_rejected(client: TestClient):
    response = client.post("/api/prompts", json={"prompt": "竹林", "style": "@nope"})
    assert response.status_code == 400


def test_absurd_resolution_is_rejected(client: TestClient):
    response = client.post(
        "/api/clips",
        json={"prompt": "竹林", "width": 8192, "height": 8192},
    )
    assert response.status_code == 400


def test_health_uses_a_single_system_stats_call(settings: Settings, monkeypatch):
    calls: list[dict] = []

    class _Counting(_OnlineComfy):
        def __init__(self, server: str, **kwargs) -> None:
            super().__init__(server, **kwargs)
            calls.append(kwargs)

        def system_stats(self) -> dict:
            calls.append({"hit": True})
            return super().system_stats()

    monkeypatch.setattr(web_app, "ComfyClient", _Counting)
    client = TestClient(web_app.create_app(settings))

    payload = client.get("/api/health").json()

    assert payload["comfy"] is True
    assert sum(1 for call in calls if call.get("hit")) == 1
    assert calls[0]["timeout"] == web_app.HEALTH_TIMEOUT


def test_job_pruning_keeps_running_jobs(settings: Settings, monkeypatch):
    manager = web_app.JobManager(settings)
    monkeypatch.setattr(web_app, "MAX_JOBS", 3)

    with manager._lock:
        for index, status in enumerate(["done", "running", "done", "queued", "done"]):
            job = web_app.Job(id=f"j{index}", name=f"n{index}", prompt="p", status=status)
            manager._jobs[job.id] = job
            manager._order.append(job.id)
        manager._prune_locked()
        kept = list(manager._order)

    manager.shutdown()
    assert len(kept) == 3
    assert "j1" in kept and "j3" in kept, "运行/排队的任务不能被淘汰"

# --------------------------------------------------------------------------
# 取消 / 退出清理
# --------------------------------------------------------------------------


def test_cancel_queued_job(settings: Settings, monkeypatch):
    manager = web_app.JobManager(settings)
    monkeypatch.setattr(manager._pool, "submit", lambda *a, **k: None)

    job = manager.submit(web_app.ClipRequest(prompt="竹林", frames=73))
    assert job.status == "queued"

    cancelled = manager.cancel(job.id)

    assert cancelled.status == "cancelled"
    assert cancelled.cancel_requested is True
    manager.shutdown()


def test_cancel_running_job_interrupts_comfy(settings: Settings, monkeypatch):
    manager = web_app.JobManager(settings)
    job = web_app.Job(id="running1", name="n", prompt="p", status="running")
    with manager._lock:
        manager._jobs[job.id] = job
        manager._order.append(job.id)

    calls: list[object] = []

    class _Comfy:
        def __init__(self, server: str, timeout: float | None = None) -> None:
            self.server = server

        def queue(self) -> dict:
            return {"queue_running": [["1", "pid-1"]], "queue_pending": []}

        def delete_queue(self, ids: list[str]) -> None:
            calls.append(("delete", ids))

        def interrupt(self) -> None:
            calls.append("interrupt")

    monkeypatch.setattr(web_app, "ComfyClient", _Comfy)

    manager.cancel("running1")

    assert job.status == "cancelled"
    assert job.cancel_requested is True
    assert ("delete", ["pid-1"]) in calls
    assert "interrupt" in calls
    manager.shutdown()


def test_cancel_unknown_job_is_404(client: TestClient):
    response = client.post("/api/clips/nope/cancel")
    assert response.status_code == 404


def test_shutdown_cancels_pending_and_interrupts(settings: Settings, monkeypatch):
    manager = web_app.JobManager(settings)
    with manager._lock:
        for index, status in enumerate(["queued", "running", "done"]):
            job = web_app.Job(id=f"j{index}", name="n", prompt="p", status=status)
            manager._jobs[job.id] = job
            manager._order.append(job.id)

    calls: list[str] = []

    class _Comfy:
        def __init__(self, server: str, timeout: float | None = None) -> None:
            pass

        def queue(self) -> dict:
            return {"queue_running": [], "queue_pending": []}

        def delete_queue(self, ids: list[str]) -> None:
            pass

        def interrupt(self) -> None:
            calls.append("interrupt")

    monkeypatch.setattr(web_app, "ComfyClient", _Comfy)
    manager.shutdown()

    assert manager._jobs["j0"].status == "cancelled"
    assert manager._jobs["j1"].status == "cancelled"
    assert manager._jobs["j2"].status == "done", "已完成的任务不该被改状态"
    assert calls == ["interrupt"]

def test_health_does_not_touch_cuda_while_a_job_is_running(settings: Settings, monkeypatch):
    """采样期间只读 /queue；/system_stats 会碰 CUDA，不能每 5 秒戳。"""
    calls: list[int] = []

    class _Busy(_OfflineComfy):
        def queue(self) -> dict:
            return {"queue_running": [["1", "pid"]], "queue_pending": []}

        def system_stats(self) -> dict:
            calls.append(1)
            return {"devices": []}

    monkeypatch.setattr(web_app, "ComfyClient", _Busy)
    client = TestClient(web_app.create_app(settings))

    payload = client.get("/api/health").json()

    assert payload["comfy"] is True
    assert calls == [], "队列忙时不许读 /system_stats"


# --------------------------------------------------------------------------
# 项目运行台（/projects）
# --------------------------------------------------------------------------


def test_projects_page_is_served(client: TestClient):
    r = client.get("/projects")
    assert r.status_code == 200
    assert "项目运行台" in r.text


def test_projects_list_includes_builtin_projects(client: TestClient):
    data = client.get("/api/projects").json()
    names = {p["name"] for p in data["projects"]}
    assert {"dragon-inn", "cyberpunk-duel"} <= names


def test_project_detail_has_shots_and_eta(client: TestClient):
    data = client.get("/api/projects/dragon-inn").json()
    assert data["name"] == "dragon-inn"
    assert len(data["shots"]) == 12
    assert data["shots"][0]["id"] == "S01"
    assert data["eta_seconds"] > 0


def test_unknown_project_returns_404(client: TestClient):
    assert client.get("/api/projects/no-such-project").status_code == 404


def test_project_run_creates_job_and_reports_video(client: TestClient, settings: Settings,
                                                   monkeypatch: pytest.MonkeyPatch):
    from h3 import project_runner

    monkeypatch.setattr(web_app, "ComfyClient", _OnlineComfy)

    def fake_run(client_, settings_, proj, **kwargs):
        video = settings_.clips_dir / "dragon-inn.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"film")
        shot = project_runner.ShotResult("S01", True, 1.0, None, video, "ok")
        if kwargs.get("on_shot"):
            kwargs["on_shot"](shot)
        return project_runner.ProjectResult(
            name=proj.name, shots=[shot], video=video, seconds=1.0,
        )

    monkeypatch.setattr(web_app.project_runner_mod, "run_project", fake_run)
    r = client.post("/api/projects/dragon-inn/run",
                    json={"start": 1, "limit": 1, "only": "S01"})
    assert r.status_code == 202
    job_id = r.json()["id"]

    import time

    for _ in range(100):
        job = client.get(f"/api/project-jobs/{job_id}").json()
        if job["status"] in {"done", "error", "cancelled"}:
            break
        time.sleep(0.05)

    assert job["status"] == "done"
    assert job["video"] == "/media/dragon-inn.mp4"
    assert job["scenes"][0]["status"] == "done"
