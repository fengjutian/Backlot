"""FastAPI 输入页的后端实现。

页面只做三件事：**收集参数 → 排队执行 → 展示产物**。
真正干活的还是 :func:`h3.clip.run_clip`，所以网页版和
``python -m h3 clip`` 出来的东西完全一致。

并发模型刻意做成**单 worker 队列**：8GB 显存下同时跑两个采样会 OOM，
所以生成必须严格串行。用户点十次提交，就是排十条队，不是开十个线程。

路由一览
--------

===========================  ============================================
``GET  /``                   输入页
``GET  /api/health``         ComfyUI 在线状态 + 显存占用
``POST /api/prompts``        只拼提示词、不生成（预览三段式结构）
``POST /api/uploads``        上传参考图，返回可用的路径
``POST /api/clips``          提交生成任务，返回 job id
``GET  /api/clips``          任务列表
``GET  /api/clips/{id}``     单个任务状态（日志、产物）
``GET  /media/{name}``       取首帧图 / 视频产物
===========================  ============================================
"""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from .. import __version__
from .. import clip as clip_mod
from .. import history as history_mod
from .. import lock as lock_mod
from .. import project as project_mod
from .. import project_runner as project_runner_mod
from .. import prompts as prompts_mod
from .. import session
from .. import storyboard as storyboard_mod
from .. import styles as style_packs
from ..client import ComfyClient, ComfyError
from ..config import Settings, comfy_launch_command
from ..styles import StylePack

#: 静态资源目录（输入页）
STATIC_DIR = Path(__file__).parent / "static"

#: 参考图上传上限。输入页只收定妆照/场景图，20 MiB 已经非常宽松；
#: 不设上限的话一个 ``--host 0.0.0.0`` 就能被拿来打内存。
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

#: 内存里最多保留多少个任务（按提交顺序淘汰已结束的）。
#: 不设上限的话，一个常驻服务跑几百单就会把日志全攒在内存里。
MAX_JOBS = 200

#: 单个任务最多保留多少行日志（超了从头截）。
MAX_LOG_LINES = 400

#: 健康检查用的 HTTP 超时（秒）。
#:
#: ComfyUI 的 ``/system_stats`` 会碰 CUDA；分配器卡死时它会**挂住**。
#: 用默认的 120s 超时 + 前端每 5 秒一次轮询，挂住的请求会越积越多。
HEALTH_TIMEOUT = 3.0


def _bearer(header: str | None) -> str:
    """从 ``Authorization: Bearer xxx`` 里取 token。"""
    if header and header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def _check_frames(frames: int) -> int:
    """帧数必须落在 ``17k+5`` 网格上。

    以前这里写死了一张只到 107 的白名单，而模型和命令行都支持任意
    17k+5（124 / 141 / …）。网页因此做不了 4.5 秒以上的镜头。
    """
    if not project_mod.valid_frames(frames):
        raise HTTPException(
            400,
            f"帧数必须落在 17k+5 网格上（5/22/39/56/73/90/107/124...），收到 {frames}",
        )
    return frames


def _check_size(width: int, height: int) -> None:
    """分辨率必须是 32 的倍数，且别大到把 8GB 卡直接打爆。"""
    for value, name in ((width, "宽度"), (height, "高度")):
        if value % 32 or not (256 <= value <= 4096):
            raise HTTPException(
                400, f"{name}必须是 256–4096 之间、32 的倍数，收到 {value}"
            )


def _style_pack(raw: str) -> StylePack | None:
    """把请求里的风格解析成 ``StylePack``。

    空串 = 内置武侠；``@none`` = 明确不加；其它按
    :func:`h3.prompts.resolve_style_pack` 的规则（目录包/旧 txt/路径）。
    """
    try:
        return prompts_mod.resolve_style_pack(raw or prompts_mod.STYLE_DEFAULT)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(400, f"风格包不可用：{exc}") from exc


#: 一次最多几个场景。每个场景约 5 分半，太多就没法等了。
#: 真实定义在 :mod:`h3.storyboard`——这里只做转发，避免两处各写一个数字跑偏。
MAX_SCENES = storyboard_mod.MAX_SCENES


# --------------------------------------------------------------------------
# 请求 / 响应模型
# --------------------------------------------------------------------------


class ClipRequest(BaseModel):
    """一次生成的参数。字段和 ``h3 clip`` 的命令行参数一一对应。"""

    prompt: str = Field(..., min_length=1, max_length=2000, description="核心提示词")
    motion: str = Field("", max_length=500, description="运动描述")
    sound: str = Field("", max_length=500, description="音效描述，留空自动派生")
    video_prompt: str = Field("", max_length=4000, description="自定义视频提示词")
    name: str = Field("", max_length=64, description="片段名，留空自动生成")
    frames: int = Field(73, description="帧数，必须落在 17k+5 网格")
    seed: int | None = Field(None, description="种子，留空按提示词确定性派生")
    normalize_lufs: float = Field(0.0, description="目标响度 LUFS，0 = 不处理")
    refs: list[str] = Field(default_factory=list, description="参考图路径")
    skip_image: bool = Field(False, description="跳过出图，复用已有首帧图")
    width: int = Field(2048, description="首帧图宽度，32 的倍数")
    height: int = Field(864, description="首帧图高度，32 的倍数")
    style: str = Field(
        "", max_length=300,
        description="风格包：留空=默认武侠；@none=不加；styles 目录 id 或路径",
    )


class StoryRequest(BaseModel):
    """一次多场景生成的参数。"""

    prompt: str = Field(..., min_length=1, max_length=8000, description="故事提示词")
    name: str = Field("", max_length=64, description="片名，留空自动生成")
    limit: int = Field(0, ge=0, le=MAX_SCENES,
                       description=f"场景数上限，0 = 自动（自动也封顶 {MAX_SCENES}）")
    frames: int = Field(73, description="每镜帧数，必须落在 17k+5 网格")
    seed: int | None = Field(None, description="种子，留空按场景描述确定性派生")
    normalize_lufs: float = Field(
        storyboard_mod.DEFAULT_STORY_LUFS,
        description=f"成片目标响度 LUFS，0 = 不处理（默认 {storyboard_mod.DEFAULT_STORY_LUFS}）",
    )
    refs: list[str] = Field(default_factory=list, description="参考图路径")
    width: int = Field(2048, description="每镜首帧图宽度，32 的倍数")
    height: int = Field(864, description="每镜首帧图高度，32 的倍数")
    style: str = Field(
        "", max_length=300,
        description="风格包：留空=默认武侠；@none=不加；styles 目录 id 或路径",
    )


class SplitRequest(BaseModel):
    """只拆分、不生成。"""

    prompt: str = Field(..., min_length=1, max_length=8000)
    limit: int = Field(0, ge=0, le=MAX_SCENES)
    style: str = Field("", max_length=300)


class ProjectRunRequest(BaseModel):
    """跑一个项目（h3/projects/<name>.py）。"""

    start: int = Field(1, ge=1, description="从第几镜开始（1 起）")
    limit: int = Field(0, ge=0, description="最多几镜，0=全部")
    only: str = Field("", max_length=200, description="只跑这些镜 id，逗号分隔")
    skip: str = Field("", max_length=200, description="跳过这些镜 id，逗号分隔")
    force: bool = Field(False, description="已有产物也重跑")
    draft: bool = Field(False, description="草稿模式：接力镜跳过首帧图")
    qa: bool = Field(False, description="成片后跑量化验收")
    qa_retry: int = Field(0, ge=0, le=5, description="静帧自动重拍次数")
    retries: int = Field(3, ge=1, le=10, description="单镜最多尝试几次")


class PromptRequest(BaseModel):
    """只拼提示词，不生成。"""

    prompt: str = Field(..., min_length=1, max_length=2000)
    motion: str = Field("", max_length=500)
    sound: str = Field("", max_length=500)
    refs_count: int = Field(0, ge=0, le=4)
    style: str = Field("", max_length=300)


# --------------------------------------------------------------------------
# 任务
# --------------------------------------------------------------------------


@dataclass
class Job:
    """一次生成任务的完整状态。"""

    id: str
    name: str
    prompt: str
    kind: str = "clip"  # clip | story
    status: str = "queued"  # queued | running | done | error | cancelled
    logs: list[str] = field(default_factory=list)
    error: str = ""
    cancel_requested: bool = False
    """用户点了取消 / 服务正在退出。worker 在下一个边界处停下。"""
    image: str = ""  # /media/ 下的文件名
    video: str = ""
    seconds: float = 0.0
    audio_gain_db: float = 0.0
    created: float = field(default_factory=time.time)
    prompts: dict[str, str] | None = None
    scenes: list[dict[str, Any]] = field(default_factory=list)
    """多场景模式下每个镜头的状态（单场景模式恒为空）。"""
    style: str = ""
    """实际生效的风格 id（``@none`` / ``wuxia`` / 目录包 id）。"""
    style_pack: StylePack | None = field(default=None, repr=False)
    width: int = clip_mod.CLIP_IMAGE_RES[0]
    height: int = clip_mod.CLIP_IMAGE_RES[1]

    def snapshot(self) -> dict[str, Any]:
        """给前端看的快照（JSON 友好）。"""
        return {
            "id": self.id,
            "name": self.name,
            "prompt": self.prompt,
            "kind": self.kind,
            "status": self.status,
            "logs": list(self.logs),
            "error": self.error,
            "image": f"/media/{self.image}" if self.image else "",
            "video": f"/media/{self.video}" if self.video else "",
            "seconds": round(self.seconds, 2),
            "audio_gain_db": round(self.audio_gain_db, 2),
            "created": self.created,
            "prompts": self.prompts,
            "scenes": list(self.scenes),
            "style": self.style,
        }


class JobManager:
    """**单 worker** 的任务队列。

    只有一个线程在跑生成——这是显存约束逼出来的，不是偷懒。
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="h3-web")
        self._counter = 0
        #: 服务正在退出：worker 看到它就不再提交新阶段。
        self._closed = False

    # -- 查询 ------------------------------------------------------------

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self, limit: int = 50) -> list[Job]:
        with self._lock:
            ids = list(reversed(self._order))[:limit]
            return [self._jobs[i] for i in ids if i in self._jobs]

    def queue_depth(self) -> int:
        """排队中 + 运行中的任务数。"""
        with self._lock:
            return sum(1 for j in self._jobs.values() if j.status in {"queued", "running"})

    def cancel(self, job_id: str) -> Job:
        """取消任务。

        * 排队中：直接标记取消，worker 拿到它时不会提交；
        * 运行中：标记取消 + ``/interrupt`` 打断当前采样，worker 在下一个
          阶段边界（或当前 prompt 结束后）停下来，已经落盘的镜头保留。
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise HTTPException(404, "任务不存在")
            if job.status in {"done", "error", "cancelled"}:
                return job
            was_running = job.status == "running"
            job.cancel_requested = True
            job.status = "cancelled"
            job.error = "已取消"
            self._log_to(job)("用户取消任务")

        if was_running:
            # 打断正在采样/排队的 prompt。用短超时的 client：取消是用户
            # 在等结果，不能反过来卡 120 秒。
            client = ComfyClient(self.settings.server, timeout=5.0)
            try:
                session.clear_queue(client)
            except Exception:  # noqa: BLE001 - 取消失败也不该让接口 500
                pass
        return job

    # -- 提交 ------------------------------------------------------------

    def submit(self, req: ClipRequest) -> Job:
        _check_frames(req.frames)
        _check_size(req.width, req.height)
        style_pack = self._resolve_style(req.style)

        core = req.prompt.strip()
        name = self._resolve_name(
            req.name or clip_mod.slugify(core), style_pack,
            explicit=bool(req.style),
        )
        job_id = uuid.uuid4().hex[:12]
        job = Job(
            id=job_id, name=name, prompt=core,
            style=style_packs.style_id(style_pack), style_pack=style_pack,
            width=req.width, height=req.height,
        )
        with self._lock:
            self._jobs[job_id] = job
            self._order.append(job_id)
            self._prune_locked()
        self._pool.submit(self._run, job, req)
        return job

    def submit_story(self, req: StoryRequest) -> Job:
        """提交一条多场景的故事。"""
        _check_frames(req.frames)
        _check_size(req.width, req.height)
        style_pack = self._resolve_style(req.style)
        core = req.prompt.strip()
        # 「自动」要解析成真实上限：否则 limit=0 会被当成不限，
        # 一段 20 句的故事能拆出 20 镜，跑将近两小时。
        limit = storyboard_mod.effective_limit(req.limit)
        try:
            scenes, note = storyboard_mod.split_scenes(
                core, limit=limit, style=style_pack,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

        name = self._resolve_name(
            req.name or storyboard_mod.story_slug(core), style_pack,
            explicit=bool(req.style),
        )
        job_id = uuid.uuid4().hex[:12]
        job = Job(
            id=job_id, name=name, prompt=core, kind="story",
            style=style_packs.style_id(style_pack), style_pack=style_pack,
            width=req.width, height=req.height,
        )
        # 先把分镜结果填进去，页面立刻就能看到拆分结果（不用等生成）
        job.scenes = [{**s.to_dict(), "status": "pending"} for s in scenes]
        with self._lock:
            self._jobs[job_id] = job
            self._order.append(job_id)
            self._prune_locked()
        if note:
            job.logs.append(note)
        self._pool.submit(self._run_story, job, req)
        return job

    def submit_project(self, name: str, req: ProjectRunRequest) -> Job:
        """提交一个项目（逐镜末帧接力）。"""
        try:
            proj = project_mod.load_project(name)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(404, f"项目不存在：{exc}") from exc

        job_id = uuid.uuid4().hex[:12]
        job = Job(
            id=job_id, name=proj.name, prompt=proj.title, kind="project",
            style=proj.style or "",
        )
        job.scenes = [
            {
                "index": index,
                "id": shot.id,
                "title": shot.title,
                "frames": shot.frames,
                "duration": shot.duration,
                "relays": shot.relays,
                "status": "pending",
                "message": "",
            }
            for index, shot in enumerate(proj.shots, start=1)
        ]
        with self._lock:
            self._jobs[job_id] = job
            self._order.append(job_id)
            self._prune_locked()
        self._pool.submit(self._run_project, job, proj, req)
        return job

    def _resolve_style(self, raw: str) -> StylePack | None:
        """把请求里的风格解析成风格包（空串 = 内置武侠）。"""
        return _style_pack(raw)

    def _prune_locked(self) -> None:
        """只淘汰**已结束**的旧任务，别把正在跑的那条删掉。"""
        while len(self._order) > MAX_JOBS:
            for position, job_id in enumerate(self._order):
                job = self._jobs.get(job_id)
                if job is None or job.status not in {"queued", "running"}:
                    self._order.pop(position)
                    self._jobs.pop(job_id, None)
                    break
            else:
                return

    def _resolve_name(
        self,
        base: str,
        style: StylePack | None = None,
        *,
        explicit: bool = False,
    ) -> str:
        """片段名去重，并按风格加后缀（默认风格不加）。"""
        base = clip_mod.slugify(base) or "clip"
        base = style_packs.with_style_suffix(base, style, explicit=explicit)
        clips = self.settings.clips_dir
        target = clips / f"{base}.mp4"
        if not target.exists():
            return base
        with self._lock:
            self._counter += 1
            n = self._counter
        return f"{base}-{n:02d}"

    # -- 执行 ------------------------------------------------------------

    @staticmethod
    def _log_to(job: Job) -> Any:
        """给任务挂一个「写日志」函数，超过上限从头截断。"""
        def log(message: str) -> None:
            text = message.strip()
            if not text:
                return
            job.logs.append(text)
            if len(job.logs) > MAX_LOG_LINES:
                del job.logs[: len(job.logs) - MAX_LOG_LINES]

        return log

    def _offline_error(self) -> RuntimeError:
        return RuntimeError(
            f"连不上 ComfyUI（{self.settings.server}）。"
            f"请先启动：{comfy_launch_command()}"
        )

    def _run(self, job: Job, req: ClipRequest) -> None:
        job.status = "running"
        started = time.time()
        log = self._log_to(job)

        if job.cancel_requested or self._closed:
            job.status = "cancelled"
            job.error = "已取消（未开始）"
            job.seconds = 0.0
            return

        try:
            client = ComfyClient(self.settings.server)
            if not client.ping():
                raise self._offline_error()

            refs = [self._resolve_ref(r) for r in req.refs]
            for ref in refs:
                if not ref.is_file():
                    raise FileNotFoundError(f"参考图不存在: {ref}")

            with lock_mod.task_lock(self.settings, purpose="web clip"):
                result = clip_mod.run_clip(
                    client,
                    self.settings,
                    core=req.prompt.strip(),
                    name=job.name,
                    refs=refs,
                    frames=req.frames,
                    seed=req.seed,
                    motion=req.motion,
                    video_prompt=req.video_prompt or None,
                    soundscape=req.sound or None,
                    style=job.style_pack,
                    width=job.width,
                    height=job.height,
                    skip_image=req.skip_image,
                    normalize_lufs=req.normalize_lufs,
                    guard=True,
                    should_stop=lambda: job.cancel_requested or self._closed,
                    log=log,
                )

            # 用户在这一单跑到一半时点了取消：已经落盘的图/视频保留，
            # 但状态必须停在 cancelled，不能被后面的 done/error 覆盖。
            if job.cancel_requested or self._closed:
                job.status = "cancelled"
                job.error = "已取消"
                return

            if result.prompts is not None:
                job.prompts = {
                    "image": result.prompts.image,
                    "video": result.prompts.video,
                    "soundscape": result.prompts.soundscape,
                }
            if result.image is not None and result.image.is_file():
                job.image = result.image.name
            if result.video is not None and result.video.is_file():
                job.video = result.video.name
            job.audio_gain_db = result.audio_gain_db

            if result.ok:
                job.status = "done"
                job.logs.append(f"完成，用时 {result.seconds:.1f}s")
            else:
                job.status = "error"
                job.error = result.detail or "生成失败"
        except Exception as exc:  # noqa: BLE001 - 后台线程里不能往上抛
            if job.cancel_requested or self._closed:
                job.status = "cancelled"
                job.error = "已取消"
            else:
                job.status = "error"
                job.error = f"{type(exc).__name__}: {exc}"[:500]
        finally:
            job.seconds = time.time() - started

    def _run_story(self, job: Job, req: StoryRequest) -> None:
        """多场景任务：拆 → 逐镜生成 → 串接。"""
        job.status = "running"
        started = time.time()
        log = self._log_to(job)

        if job.cancel_requested or self._closed:
            job.status = "cancelled"
            job.error = "已取消（未开始）"
            job.seconds = 0.0
            return

        def on_scene(index: int, status: str, result) -> None:
            """把单镜进度写回 job.scenes，网页端轮询就能看到实时进度。"""
            for row in job.scenes:
                if row.get("index") != index:
                    continue
                row["status"] = status
                if result is not None:
                    row["ok"] = result.ok
                    row["detail"] = result.detail
                    row["seconds"] = round(result.seconds, 2)
                    # 和顶层 job.image / job.video 一样，给的是**完整路径**——
                    # 前端一律直接拿来用，不要再拼一遍 /media/。
                    row["image"] = f"/media/{result.image.name}" if result.image else ""
                    row["video"] = f"/media/{result.video.name}" if result.video else ""
                return

        try:
            client = ComfyClient(self.settings.server)
            if not client.ping():
                raise self._offline_error()

            refs = [self._resolve_ref(r) for r in req.refs]
            for ref in refs:
                if not ref.is_file():
                    raise FileNotFoundError(f"参考图不存在: {ref}")

            with lock_mod.task_lock(self.settings, purpose="web story"):
                result = storyboard_mod.run_story(
                    client,
                    self.settings,
                    core=req.prompt.strip(),
                    name=job.name,
                    refs=refs,
                    frames=req.frames,
                    seed=req.seed,
                    limit=storyboard_mod.effective_limit(req.limit),
                    width=job.width,
                    height=job.height,
                    style=job.style_pack,
                    normalize_lufs=req.normalize_lufs,
                    should_stop=lambda: job.cancel_requested or self._closed,
                    log=log,
                    on_scene=on_scene,
                )

            if job.cancel_requested or self._closed:
                # 已出的镜头保留，未跑的放弃，成片不拼。
                job.status = "cancelled"
                job.error = "已取消"
                return

            if result.final is not None and result.final.is_file():
                job.video = result.final.name
            job.audio_gain_db = result.audio_gain_db
            first_image = next(
                (r.image for r in result.scenes if r.image is not None), None
            )
            if first_image is not None:
                job.image = first_image.name

            if result.ok:
                job.status = "done"
                job.logs.append(
                    f"完成：{len(result.scenes)} 个场景，用时 {result.seconds:.1f}s"
                )
            else:
                job.status = "error"
                job.error = result.detail or "生成失败"
        except Exception as exc:  # noqa: BLE001 - 后台线程里不能往上抛
            if job.cancel_requested or self._closed:
                job.status = "cancelled"
                job.error = "已取消"
            else:
                job.status = "error"
                job.error = f"{type(exc).__name__}: {exc}"[:500]
        finally:
            job.seconds = time.time() - started

    def _run_project(self, job: Job, proj, req: ProjectRunRequest) -> None:
        """项目任务：逐镜接力 → 拼接 → 可选 QA。"""
        job.status = "running"
        started = time.time()
        log = self._log_to(job)

        def on_shot(result) -> None:
            for row in job.scenes:
                if row.get("id") != result.id:
                    continue
                row["status"] = "done" if result.ok else "error"
                row["message"] = result.message
                row["qa_motion"] = result.qa_motion
                row["qa_attempts"] = result.qa_attempts

        if job.cancel_requested or self._closed:
            job.status = "cancelled"
            job.error = "已取消（未开始）"
            job.seconds = 0.0
            return

        try:
            client = ComfyClient(self.settings.server)
            if not client.ping():
                raise self._offline_error()

            only = [x.strip() for x in req.only.split(",") if x.strip()]
            skip = [x.strip() for x in req.skip.split(",") if x.strip()]
            with lock_mod.task_lock(self.settings, purpose=f"web project {proj.name}"):
                result = project_runner_mod.run_project(
                    client,
                    self.settings,
                    proj,
                    start=req.start,
                    limit=req.limit,
                    only=only or None,
                    skip=skip or None,
                    force=req.force,
                    draft=req.draft,
                    qa=req.qa,
                    qa_retry=req.qa_retry,
                    retries=req.retries,
                    should_stop=lambda: job.cancel_requested or self._closed,
                    on_shot=on_shot,
                    log=log,
                )

            if job.cancel_requested or self._closed or result.cancelled:
                job.status = "cancelled"
                job.error = "已取消"
                return

            if result.video is not None and result.video.is_file():
                job.video = result.video.name
            if result.qa is not None and not result.qa.ok:
                for problem in result.qa.problems:
                    log(f"QA: {problem}")

            if result.ok:
                job.status = "done"
                log(f"完成：{len(result.shots)} 镜，用时 {result.seconds:.1f}s")
            else:
                job.status = "error"
                details = "；".join(
                    f"{shot.id}: {shot.message}" for shot in result.failed
                )
                job.error = details[:500] or "生成失败"
        except Exception as exc:  # noqa: BLE001 - 后台线程里不能往上抛
            if job.cancel_requested or self._closed:
                job.status = "cancelled"
                job.error = "已取消"
            else:
                job.status = "error"
                job.error = f"{type(exc).__name__}: {exc}"[:500]
        finally:
            job.seconds = time.time() - started

    def _resolve_ref(self, raw: str) -> Path:
        """参考图路径：只允许 ``work/`` 目录内（相对路径按 work 解析）。

        以前绝对路径原样放行——本地服务问题不大，但一旦 ``--host 0.0.0.0``
        就是一个「把任意本地文件喂给 ComfyUI」的读取口子。参考图本来就该
        是上传产物或资产图，没必要越出 work。
        """
        p = Path(raw)
        root = self.settings.work_dir.resolve()
        target = p.resolve() if p.is_absolute() else (root / p).resolve()
        if not target.is_relative_to(root):
            raise HTTPException(400, "参考图必须位于 work 目录内")
        return target

    def shutdown(self) -> None:
        """服务退出：取消在跑/排队的任务，打断 ComfyUI，再关线程池。

        这一条是补以前的坑：Ctrl+C 只杀掉 web 进程时，已经提交给 ComfyUI
        的 prompt **不会被取消**，它会继续采样并把显存占着——下一次启动
        再提交就是两个任务交叠 → OOM / CUDA sticky error。
        """
        with self._lock:
            self._closed = True
            pending = [
                job for job in self._jobs.values()
                if job.status in {"queued", "running"}
            ]
            for job in pending:
                job.cancel_requested = True
                job.status = "cancelled"
                job.error = "服务退出，已取消"

        if pending:
            client = ComfyClient(self.settings.server, timeout=5.0)
            try:
                session.clear_queue(client)
            except Exception:  # noqa: BLE001 - 退出路径上不能再抛
                pass

        self._pool.shutdown(wait=False)


# --------------------------------------------------------------------------
# 应用
# --------------------------------------------------------------------------


def create_app(settings: Settings | None = None, *, token: str = "") -> FastAPI:
    """构造 FastAPI 应用。

    :param token: 非空时启用访问控制：请求必须带 ``X-H3-Token`` 头、
        ``Authorization: Bearer``、``?token=`` 或同名 cookie。
        浏览器第一次用 ``http://127.0.0.1:8080/?token=…`` 打开即可，
        服务端会种一个 HttpOnly cookie，页面里的 fetch 不用改。
    """
    settings = settings or Settings()
    settings.ensure_dirs()

    manager = JobManager(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        manager.shutdown()

    app = FastAPI(
        title="空山剑影 · H3 输入页",
        description="给一段描述，本地生成带音效的武侠短片。",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.jobs = manager

    # -- 访问控制（可选）------------------------------------------------
    if token:
        @app.middleware("http")
        async def require_token(request, call_next):
            supplied = (
                request.headers.get("X-H3-Token")
                or _bearer(request.headers.get("Authorization"))
                or request.query_params.get("token")
                or request.cookies.get("h3_token")
                or ""
            )
            if not supplied or not secrets.compare_digest(
                supplied.encode("utf-8"), token.encode("utf-8")
            ):
                return JSONResponse(
                    {"detail": "需要访问 token：用 /?token=… 打开，或带 X-H3-Token 头"},
                    status_code=401,
                )
            response = await call_next(request)
            if request.query_params.get("token") == token:
                response.set_cookie("h3_token", token, httponly=True, samesite="lax")
            return response

    # -- 页面 ----------------------------------------------------------

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        page = STATIC_DIR / "index.html"
        if not page.is_file():
            raise HTTPException(500, f"页面文件缺失: {page}")
        return FileResponse(page)

    # -- 状态 ----------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        """ComfyUI 在不在、显存用了多少、队列有多长。

        **采样期间绝对不碰 ``/system_stats``**：那个接口会调
        ``torch.cuda.mem_get_info``，在显存吃紧时（视频采样）每 5 秒戳一次
        CUDA 可能把 ComfyUI 弄出 sticky error / 打断执行。
        存活判断改用 ``/queue``（纯 Python）；只有队列空闲时才读一次显存。
        """
        client = ComfyClient(settings.server, timeout=HEALTH_TIMEOUT)
        online = False
        used = total = 0
        try:
            queue = client.queue()
        except ComfyError:
            queue = None
        if queue is not None:
            online = True
            busy = bool(queue.get("queue_running") or queue.get("queue_pending"))
            if not busy:
                try:
                    stats = client.system_stats()
                except ComfyError:
                    stats = None
                if stats is not None:
                    used, total = client.vram_snapshot(stats)
        return {
            "comfy": online,
            "server": settings.server,
            "vram_used": used,
            "vram_total": total,
            "queue": manager.queue_depth(),
            "work_dir": str(settings.work_dir),
        }

    # -- 风格列表 ------------------------------------------------------

    @app.get("/api/styles")
    def list_styles_api() -> dict[str, Any]:
        """可用的风格包（内置 + styles 目录）。

        不返回风格正文——提示词正文是产品资产，预览时再按需解析。
        """
        packs: dict[str, StylePack] = {
            prompts_mod.DEFAULT_STYLE_PACK.id: prompts_mod.DEFAULT_STYLE_PACK,
        }
        for pack in style_packs.list_styles():
            packs[pack.id] = pack
        rows = [
            {
                "id": pack.id,
                "title": pack.title,
                "description": pack.description,
                "builtin": pack.builtin,
            }
            for pack in sorted(packs.values(), key=lambda item: (not item.builtin, item.id))
        ]
        return {"styles": rows}

    # -- 提示词预览 ----------------------------------------------------

    @app.post("/api/prompts")
    def preview_prompts(req: PromptRequest) -> dict[str, Any]:
        """只拼提示词，不跑生成。

        用来让人**看清楚三段式结构**（画面 / 环境声 / 配乐）长什么样，
        以及风格底座是怎么被拼进去的。
        """
        texts = clip_mod.compose_clip_prompts(
            req.prompt.strip(),
            refs_count=req.refs_count,
            motion=req.motion,
            soundscape=req.sound or None,
            style=_style_pack(req.style),
        )
        return {
            "image": texts.image,
            "video": texts.video,
            "soundscape": texts.soundscape,
        }

    # -- 参考图上传 ----------------------------------------------------

    @app.post("/api/uploads")
    async def upload_ref(file: UploadFile = File(...)) -> dict[str, Any]:
        """上传一张参考图，返回一个可直接填进 ``refs`` 的相对路径。"""
        original = Path(file.filename or "ref.png")
        suffix = original.suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise HTTPException(400, f"不支持的图片格式: {suffix or '(无)'}")

        target_dir = settings.clips_dir / "_uploads"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{uuid.uuid4().hex[:10]}{suffix}"

        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if not data:
            raise HTTPException(400, "文件是空的")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                413, f"参考图太大（上限 {MAX_UPLOAD_BYTES // 1024 // 1024} MiB）"
            )
        target.write_bytes(data)
        return {
            "path": str(target.relative_to(settings.work_dir)),
            "bytes": len(data),
        }

    # -- 项目模式 ------------------------------------------------------

    @app.get("/api/projects")
    def list_projects_api() -> dict[str, Any]:
        """可跑的项目列表（h3/projects/*.py）。"""
        items = []
        for name in project_mod.list_projects():
            try:
                proj = project_mod.load_project(name)
            except (FileNotFoundError, ValueError):
                continue
            items.append({
                "name": proj.name,
                "title": proj.title,
                "shots": len(proj.shots),
                "duration": round(proj.duration, 2),
                "style": proj.style or "@default",
            })
        return {"projects": items}

    @app.get("/api/projects/{name}")
    def project_detail(name: str) -> dict[str, Any]:
        try:
            proj = project_mod.load_project(name)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(404, f"项目不存在：{exc}") from exc
        forecast = history_mod.forecast_project(settings, proj)
        return {
            "name": proj.name,
            "title": proj.title,
            "style": proj.style or "@default",
            "seconds": round(proj.duration, 2),
            "frames": proj.total_frames,
            "eta_seconds": round(forecast.total_seconds, 1),
            "shots": [
                {
                    "index": index,
                    "id": shot.id,
                    "title": shot.title,
                    "frames": shot.frames,
                    "duration": shot.duration,
                    "relays": shot.relays,
                    "note": shot.note,
                }
                for index, shot in enumerate(proj.shots, start=1)
            ],
        }

    @app.post("/api/projects/{name}/run", status_code=202)
    def run_project_api(name: str, req: ProjectRunRequest) -> dict[str, Any]:
        """提交一个项目任务（单 worker 排队）。"""
        return manager.submit_project(name, req).snapshot()

    @app.get("/api/project-jobs/{job_id}")
    def get_project_job(job_id: str) -> dict[str, Any]:
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(404, "任务不存在")
        return job.snapshot()

    @app.post("/api/project-jobs/{job_id}/cancel")
    def cancel_project_job(job_id: str) -> dict[str, Any]:
        return manager.cancel(job_id).snapshot()

    @app.get("/projects", include_in_schema=False)
    def projects_page() -> FileResponse:
        page = STATIC_DIR / "project.html"
        if not page.is_file():
            raise HTTPException(500, f"页面文件缺失: {page}")
        return FileResponse(page)

    # -- 提交生成 ------------------------------------------------------

    @app.post("/api/clips", status_code=202)
    def create_clip(req: ClipRequest) -> dict[str, Any]:
        """提交一个生成任务，立刻返回 job id（不阻塞）。"""
        if not req.prompt.strip():
            raise HTTPException(400, "提示词不能为空")
        job = manager.submit(req)
        return job.snapshot()

    @app.get("/api/clips")
    def list_clips(limit: int = 50) -> dict[str, Any]:
        jobs = manager.list(limit=max(1, min(limit, 200)))
        return {"jobs": [j.snapshot() for j in jobs]}

    @app.get("/api/clips/{job_id}")
    def get_clip(job_id: str) -> dict[str, Any]:
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(404, "任务不存在")
        return job.snapshot()

    @app.post("/api/clips/{job_id}/cancel")
    def cancel_clip(job_id: str) -> dict[str, Any]:
        """取消排队/运行中的任务；已出的镜头保留，不拼成片。"""
        return manager.cancel(job_id).snapshot()

    # -- 多场景 --------------------------------------------------------

    @app.post("/api/story/split")
    def split_story(req: SplitRequest) -> dict[str, Any]:
        """只拆分、不生成。

        让用户在烧掉几十分钟之前**先看清楚会拆成几个镜头**——
        每个镜头的景别、运动、音效，以及被剥掉的否定词。
        """
        try:
            # 预览要和真跑用同一个上限，否则「预览 8 镜 / 实跑 20 镜」对不上。
            return storyboard_mod.preview_scenes(
                req.prompt.strip(),
                limit=storyboard_mod.effective_limit(req.limit),
                style=_style_pack(req.style),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/story", status_code=202)
    def create_story(req: StoryRequest) -> dict[str, Any]:
        """提交一条多场景故事，立刻返回 job id。"""
        if not req.prompt.strip():
            raise HTTPException(400, "故事提示词不能为空")
        job = manager.submit_story(req)
        return job.snapshot()

    @app.get("/api/story/{job_id}")
    def get_story(job_id: str) -> dict[str, Any]:
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(404, "任务不存在")
        return job.snapshot()

    @app.post("/api/story/{job_id}/cancel")
    def cancel_story(job_id: str) -> dict[str, Any]:
        return manager.cancel(job_id).snapshot()

    # -- 产物 ----------------------------------------------------------

    @app.get("/media/{filename}")
    def media(filename: str) -> FileResponse:
        """取首帧图 / 视频。路径被限制在 ``work/clip`` 内。"""
        root = settings.clips_dir.resolve()
        target = (root / filename).resolve()
        if not target.is_relative_to(root):
            raise HTTPException(400, "非法路径")
        if not target.is_file():
            raise HTTPException(404, f"文件不存在: {filename}")
        return FileResponse(target)

    return app
