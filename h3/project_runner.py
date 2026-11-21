"""项目运行器：接力式的多镜短片生产。

和 :mod:`h3.runner`（plan 那条线性流水线）的区别是**参考图的来源**：
这里镜 N 的**视频末帧**抽成 PNG，直接当镜 N+1 的唯一参考图。人物长相、
服装、场景布局、灯光色温因此在镜与镜之间天然连贯。

这条链路上踩过的坑全部固化在这里，而不是留在某个临时脚本里：

1. **末帧接力** —— 连续性靠它，不靠多塞几张参考图。
2. **显存守卫** —— 8GB 卡上生图模型和视频模型不能同时驻留，
   而且 ComfyUI 空闲时**不会**主动卸载模型，必须用 ``POST /free`` 逼它卸。
3. **队列清理** —— 客户端被 kill 时它提交的 prompt 会留在 ComfyUI 队列里
   继续采样；两个 prompt 交叠就是显存打爆、CUDA sticky error、
   整个 ComfyUI 进程作废。
4. **失败重试** —— OOM 是随机的（跟 seed 和构图有关），
   重试前要清队列 + 卸显存。
5. **声音分层** —— 每镜自己的环境声和非叙事配乐。
6. **成片响度** —— 12 段原生音轨直连会有音量跳变，
   但要**整体单增益**归一化，不是逐镜拉平（逐镜会抹掉镜间的强弱对比）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from . import assemble as assemble_mod
from . import clip as clip_mod
from . import graphs
from . import manifest
from . import project as project_mod
from . import prompts as prompts_mod
from .client import ComfyClient
from .config import DEFAULT_COMFY_ARGS, Settings

Logger = Callable[[str], None]

#: 接力帧的存放目录名（相对 work/）
RELAY_DIRNAME = "relay"

#: 成片的目标响度
DEFAULT_TARGET_LUFS = -20.0

#: 单镜最多重启 ComfyUI 几次。
#:
#: 重启不消耗「重试次数」——它是另一层保险：重试治的是**一次**生成失败，
#: 重启治的是**进程本身废了**。两次还救不回来就别折腾了。
MAX_RESTARTS = 2


def _noop(_: str) -> None:
    pass


@dataclass
class ShotResult:
    """一镜的结果。"""

    id: str
    ok: bool
    seconds: float = 0.0
    image: Path | None = None
    video: Path | None = None
    message: str = ""


@dataclass
class ProjectResult:
    """一个项目的运行结果。"""

    name: str
    shots: list[ShotResult] = field(default_factory=list)
    video: Path | None = None
    seconds: float = 0.0
    message: str = ""
    #: 量化验收报告（``--qa`` 时才跑）。类型是 :class:`h3.qa.QaReport`，
    #: 这里用 object 是为了不让「可选依赖」渗进主模块的导入链。
    qa: object | None = None
    #: QA 跑不起来的原因（缺 numpy/Pillow 等）。没跑 QA 时为 None。
    qa_error: str = ""

    @property
    def failed(self) -> list[ShotResult]:
        return [s for s in self.shots if not s.ok]

    @property
    def ok(self) -> bool:
        return bool(self.shots) and not self.failed

    @property
    def qa_ok(self) -> bool | None:
        """``True``/``False`` = 跑了 QA；``None`` = 没跑。"""
        if self.qa is None:
            return None
        return bool(getattr(self.qa, "ok", False))


# --------------------------------------------------------------------------
# 显存与队列守卫
# --------------------------------------------------------------------------


def clear_queue(client: ComfyClient) -> int:
    """清空 ComfyUI 队列，返回清掉的 prompt 数。

    客户端被 kill 时，它提交的 prompt **不会**自动取消，ComfyUI 会照常采样。
    这时候再提交一个新任务，两个采样叠在 8GB 卡上 → OOM →
    CUDA sticky error → 整个 ComfyUI 进程作废（进程还活着、端口还监听，
    但 ``mem_get_info`` 直接抛错）。所以每次跑之前都要先清。
    """
    try:
        q = client._get_json("/queue")  # noqa: SLF001 - local helper
    except Exception:  # noqa: BLE001
        return 0
    ids: list[str] = []
    for bucket in ("queue_running", "queue_pending"):
        for item in (q.get(bucket) or []):
            if isinstance(item, (list, tuple)) and len(item) > 1:
                ids.append(str(item[1]))
    if ids:
        try:
            client._post_json("/queue", {"delete": ids})  # noqa: SLF001
        except Exception:  # noqa: BLE001
            pass
    client.interrupt()
    return len(ids)


def release_vram(client: ComfyClient) -> None:
    """让 ComfyUI 卸载模型，把显存还回来。

    ComfyUI 跑完不会主动卸载，free VRAM 会卡在 0.7–1.2 GiB。
    实测在这个状态下提交生图任务会以
    ``Currently allocated 6.13 GiB / Requested 5.64 GiB / Free: 0 bytes`` 失败，
    而同一调用在 free 6.9 GiB 时 42 秒就成功。

    ``POST /free`` 返回 200 + 空 body，所以必须走 urllib ——
    :meth:`h3.client.ComfyClient._post_json` 强制要 JSON 响应，会抛
    ``JSONDecodeError``。
    """
    try:
        req = urllib.request.Request(
            f"{client.server.rstrip('/')}/free",
            data=json.dumps({"unload_models": True, "free_memory": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
    except Exception:  # noqa: BLE001
        pass


def free_vram_gib(client: ComfyClient) -> float:
    """当前空闲显存（GiB）。取不到就返回 0。"""
    try:
        used, total = client.vram_snapshot()
    except Exception:  # noqa: BLE001
        return 0.0
    if not total:
        return 0.0
    return max(0.0, (total - used) / (1024 ** 3))


def comfy_health(client: ComfyClient) -> bool | None:
    """ComfyUI 的 CUDA 上下文还活着吗。

    CUDA sticky error 的症状**很有欺骗性**：进程还活着、8188 端口还在监听、
    ``/queue`` 还能返回 ``running=1``，但 ``/system_stats`` 直接报 500 ——
    而 ``/queue`` 里那个 prompt 会永远卡在 running，不会完成也不会失败。

    这时候再等下去是白等，重试也没用，**必须重启进程**。

    :return: ``True`` = 健康，``False`` = 明确坏了，``None`` = 判断不了（网络抖动）。
    """
    try:
        req = urllib.request.Request(f"{client.server.rstrip('/')}/system_stats")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status == 200
    except urllib.error.HTTPError as exc:
        return False if exc.code >= 500 else None
    except Exception:  # noqa: BLE001
        return None


#: ComfyUI 的默认启动参数在 :data:`h3.config.DEFAULT_COMFY_ARGS`。
#:
#: 这套参数（尤其 ``--disable-smart-memory --fast-disk --disable-pinned-memory``
#: 这三个「8GB 救星组」）以前在这个文件里定义、在那个文件里抄一份，已经漂过。
#: 现在**只认 config 里的那一份**；要临时覆盖用环境变量 ``H3_COMFY_ARGS``
#: （空格分隔，必须以 ``main.py`` 开头）。
#:
#: 详细实测见 docs/04 §5.5、docs/06 §21；docs/04 还记了**不要**加
#: ``--disable-fast-disk``（那是反过来的意思）。



def _pid_on_port(port: int) -> int | None:
    """找监听某个端口的进程 id。"""
    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"],
            capture_output=True, text=True, errors="replace", timeout=20,
        ).stdout
    except Exception:  # noqa: BLE001
        out = ""
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        if parts[0].upper() != "TCP":
            continue
        # 端口要**精确**匹配：用 ``":8188" in addr`` 会把 81880 也算进来，
        # 然后去 taskkill 一个毫不相干的进程。
        try:
            local_port = int(parts[1].rsplit(":", 1)[-1])
        except ValueError:
            continue
        if local_port != port:
            continue
        if parts[3].upper() not in ("LISTENING", "侦听"):
            continue
        try:
            return int(parts[4])
        except ValueError:
            continue
    # netstat 的状态词可能随系统语言变，退回 PowerShell
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-NetTCPConnection -LocalPort {port} -State Listen "
             "-ErrorAction SilentlyContinue).OwningProcess"],
            capture_output=True, text=True, errors="replace", timeout=30,
        ).stdout.strip()
        return int(out.splitlines()[0]) if out else None
    except Exception:  # noqa: BLE001
        return None


def comfy_restart(
    settings: Settings,
    *,
    log: Logger = _noop,
    ready_timeout: int = 240,
) -> bool:
    """重启 ComfyUI 进程。

    **什么时候非重启不可**：

    1. **CUDA 分配器卡死** —— 日志里连续刷
       ``recovered from an allocation failure by trimming the pool and retrying``，
       进程活着但 HTTP 线程被拖住，``/queue`` 要么超时要么直接连接被拒。
    2. **CUDA sticky error** —— ``/system_stats`` 报 5xx。

    这两种情况下**重试 prompt 没有任何意义**：卡住的那个 job 还占着采样器，
    队列永远不空，新 prompt 只会排在它后面一起等。

    **重启前一定要确认旧进程真的退出了** —— 否则新进程会撞上旧进程占着的显存。

    :return: 新进程是否就绪。
    """
    port = 8188
    try:
        from urllib.parse import urlparse
        parsed = urlparse(settings.server)
        if parsed.port:
            port = parsed.port
    except Exception:  # noqa: BLE001
        pass

    pid = _pid_on_port(port)
    if pid:
        log(f"    杀掉 ComfyUI（pid {pid}）")
        subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                       capture_output=True, text=True, errors="replace")
        for _ in range(30):
            time.sleep(1)
            if _pid_on_port(port) is None:
                break
        else:
            log(f"    端口 {port} 还是没释放")
            return False
    else:
        log(f"    端口 {port} 上没有进程，直接起一个新的")

    root = Path(settings.comfy_root)
    exe = root / "venv" / "Scripts" / "python.exe"
    if not exe.is_file():
        exe = Path(sys.executable)

    raw = os.environ.get("H3_COMFY_ARGS", "").strip()
    args = tuple(raw.split()) if raw else DEFAULT_COMFY_ARGS

    log(f"    启动 ComfyUI：{' '.join(args)}")
    env = dict(os.environ)
    # **别**开 expandable_segments。
    # 开着的话 CUDA 分配器申请不到大块时会「trim 池子再试」，
    # 于是永远卡在重试循环里（HTTP 线程被拖住、/queue 不响应），
    # 比干脆报错更糟：干脆报错时 ComfyUI 会自己
    # 「Got an OOM, unloading all loaded models」，重试一次就成了。
    env.pop("PYTORCH_CUDA_ALLOC_CONF", None)
    try:
        subprocess.Popen(
            [str(exe), *args],
            cwd=str(root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:  # noqa: BLE001
        log(f"    启动失败：{exc}")
        return False

    client = ComfyClient(settings.server)
    deadline = time.time() + ready_timeout
    while time.time() < deadline:
        time.sleep(3)
        if client.ping():
            log("    ComfyUI 已就绪")
            return True
    log("    ComfyUI 没能就绪")
    return False


def wait_ready(client: ComfyClient, *, timeout_sec: int = 600,
               min_free_gib: float = 2.5, log: Logger = _noop) -> bool:
    """等到 ComfyUI 队列空、且显存够用。

    两个条件缺一不可：队列空防交叠，free VRAM 够防生图阶段 OOM。
    显存不够就主动 ``POST /free`` 卸载模型再等 —— 光等会死等。
    """
    deadline = time.time() + timeout_sec
    failures = 0
    while time.time() < deadline:
        try:
            q = client._get_json("/queue")  # noqa: SLF001
            failures = 0
            running = len(q.get("queue_running") or [])
            pending = len(q.get("queue_pending") or [])
            if running or pending:
                log(f"    队列忙（running={running} pending={pending}）")
                health = comfy_health(client)
                if health is False:
                    log("    ComfyUI 报 5xx —— CUDA 上下文多半已经废了，"
                        "重试没用，得重启进程")
                    return False
                time.sleep(8)
                continue
            free = free_vram_gib(client)
            if free >= min_free_gib:
                log(f"    就绪（空闲显存 {free:.1f} GiB）")
                return True
            log(f"    空闲显存 {free:.1f} GiB < {min_free_gib}，让 ComfyUI 卸载模型")
            release_vram(client)
            time.sleep(8)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            log(f"    ComfyUI 失联（{failures} 次）：{exc}")
            if failures >= 6:
                log("    连不上一分钟了，八成是卡在 CUDA 分配器里出不来")
                return False
            time.sleep(10)
    log(f"    等不到 {min_free_gib} GiB 空闲显存")
    return False


# --------------------------------------------------------------------------
# 提示词
# --------------------------------------------------------------------------


def build_video_prompt(index: int, scene: str, sound: str, music: str) -> str:
    """自己拼视频提示词，好让配乐能进去。

    :func:`h3.clip.compose_clip_prompts` 的模板把 ``, no music.`` 和
    ``non_diegetic_music: N/A`` 写死了，而 ``video_prompt=`` 那条路是
    **原样使用**整段、且**跳过** ``prompts.substitute_pictures`` ——
    所以 ``{P1}`` 必须在这里自己换成 ``<Picture 1>``，否则模型会把
    ``{P1}`` 当成要画进画面的文字。
    """
    scene = (scene.replace("{P1}", "<Picture 1>")
                  .replace("{P2}", "<Picture 2>"))
    lines = [
        f"integrated_multimodal_description: [Shot {index}] "
        f"{clip_mod.VIDEO_HEADER} {scene}",
    ]
    if sound:
        lines += ["", f"overall_soundscape: {sound}."]
    if music:
        lines += ["", f"non_diegetic_music: {music}."]
    return "\n".join(lines)


def shot_video_prompt(shot: project_mod.ProjectShot, index: int) -> str | None:
    """这一镜的视频提示词。``None`` = 走 clip 的默认模板。"""
    if shot.video_prompt:
        return shot.video_prompt
    if not (shot.sound or shot.music):
        return None
    scene = f"{shot.core}, {shot.motion}" if shot.motion else shot.core
    return build_video_prompt(index, scene, shot.sound, shot.music)


# --------------------------------------------------------------------------
# 接力帧
# --------------------------------------------------------------------------


def relay_dir(settings: Settings) -> Path:
    path = settings.work_dir / RELAY_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def extract_last_frame(ffmpeg: str, video: Path, dest: Path) -> Path:
    """把一段视频的最后一帧抽成 PNG。"""
    subprocess.run(
        [ffmpeg, "-y", "-sseof", "-0.08", "-i", str(video),
         "-frames:v", "1", "-update", "1", str(dest)],
        capture_output=True,
    )
    if not dest.is_file():
        raise RuntimeError(f"抽不出末帧：{video}")
    return dest


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------


def _expected_refs(shot: project_mod.ProjectShot) -> int:
    """这一镜**按设计**要挂几张参考图（dry-run 不解析真实文件，只数张数）。"""
    return (1 if shot.relays else 0) + len(shot.asset_refs)


def _shot_fingerprint(
    settings: Settings,
    all_shots: list[project_mod.ProjectShot],
    shot_index: int,
    prefix: str,
    shot: project_mod.ProjectShot,
    style: str | None,
    seed: int,
) -> str:
    """这一镜产物的输入指纹。

    接力帧按**内容**参与哈希：上一镜重拍之后末帧变了，这一镜就该重跑。
    """
    ref_paths: list[Path] = []
    if shot.relays and shot_index > 0:
        ref_paths.append(
            settings.work_dir / RELAY_DIRNAME
            / f"{prefix}-{all_shots[shot_index - 1].id}-last.png"
        )
    ref_paths += [settings.assets_dir / f"{ref_id}.png" for ref_id in shot.asset_refs]

    return manifest.fingerprint({
        "kind": "project-shot",
        "core": shot.core,
        "motion": shot.motion,
        "sound": shot.sound,
        "music": shot.music,
        "video_prompt": shot_video_prompt(shot, shot_index + 1),
        "width": shot.width,
        "height": shot.height,
        "frames": shot.frames,
        "seed": seed,
        "style": style or "",
        "refs": [(path.name, manifest.file_digest(path)) for path in ref_paths],
        "lora": graphs.VIDEO_LORA_8STEP,
        "steps": graphs.VIDEO_SAMPLER["steps"],
        # 项目模式永远不许减帧，指纹里写死，避免以后改了默认值还以为能复用。
        "allow_shorter": False,
    })


def run_project(
    client: ComfyClient,
    settings: Settings,
    project: project_mod.Project,
    *,
    start: int = 1,
    limit: int = 0,
    out_name: str | None = None,
    retries: int = 3,
    dry_run: bool = False,
    assemble: bool = True,
    restart_each_shot: bool = False,
    qa: bool = False,
    only: Sequence[str] | None = None,
    skip: Sequence[str] | None = None,
    force: bool = False,
    log: Logger = _noop,
) -> ProjectResult:
    """跑一个项目：逐镜接力出片 → 拼接 → 响度归一化。

    :param start: 从第几镜开始（1 起）。用来断点续跑；越界直接报错。
    :param limit: 最多跑几镜（在 ``--only/--skip`` 筛选之后）。``0`` = 全部。
    :param only: 只跑这些镜 id（``S03,S05``）；``None`` = 不筛选。
    :param skip: 跳过这些镜 id。
    :param force: 已有产物也重跑（改了提示词/想要返工时用）。
        默认会比对 :mod:`h3.manifest` 里的输入指纹：参数没变才跳过。
    :param out_name: 成片文件名，默认 ``<项目名>.mp4``。
    :param retries: 单镜最多尝试几次（含第一次）。
    :param dry_run: 只打印每镜的提示词/API 图，不提交、不联网。
    :param assemble: 是否拼接成片并做响度归一化。
    :param restart_each_shot: **每镜之前重启一次 ComfyUI**。

        8GB 卡上实测：**一个新 ComfyUI 实例的第一张图能成，之后就会 OOM**
        （``Currently allocated 6.13 GiB / Requested 5.64 GiB / Free: 0 bytes``）。
        那个 5.64 GiB 的申请是文本编码器（14.9 GiB staged）的一次大块连续分配，
        跑过一轮之后 CUDA 分配器的池子就再也凑不出这么一块连续空间了 ——
        表现是分配器无限「trim 池子再试」，HTTP 线程被拖住，队列永远不空。

        重启进程是唯一可靠的办法：代价是每镜多约 45 秒，换来每镜都稳。
        跑得顺（显存够大的机器）就不用开这个开关。
    :param qa: 成片后跑量化验收（静帧级镜头 / 跨镜色调漂移）。需要
        ``numpy`` + ``Pillow``；缺依赖时只记一条 ``qa_error``，不影响出片。
    """
    started = time.time()
    settings.ensure_dirs()
    result = ProjectResult(name=project.name)

    all_shots = list(project.shots)
    if start < 1:
        raise ValueError(f"--from 必须从 1 开始，得到 {start}")
    if start > len(all_shots):
        raise ValueError(
            f"--from {start} 超出镜头数：项目「{project.name}」只有 {len(all_shots)} 镜"
        )

    only_set = {x.strip().upper() for x in only} if only else None
    skip_set = {x.strip().upper() for x in skip} if skip else set()
    selected = [
        index for index, shot in enumerate(all_shots)
        if (only_set is None or shot.id.upper() in only_set)
        and shot.id.upper() not in skip_set
    ]
    indices = [index for index in selected if index >= start - 1]
    if limit:
        indices = indices[:limit]
    if not indices:
        raise ValueError("筛选后没有可跑的镜头（检查 --from / --only / --skip）")

    #: 这次是否覆盖了**整条片子**。只有覆盖全片才允许拼接成片：
    #: 分段跑（``--from`` / ``--limit`` / ``--only``）拼出来的是一条残片，
    #: 而目标文件名和成片是同一个（``work/clip/<项目名>.mp4``），
    #: 会把上次的成片直接覆盖掉。拼不拼不是「顺便」的小事，是数据安全
    #: 问题，所以判定放在这里、只认全片。
    full_run = indices == list(range(len(all_shots)))

    ffmpeg = assemble_mod.find_ffmpeg(None)
    relay = relay_dir(settings)
    prefix = out_name.split(".")[0] if out_name else project.name

    # 项目级底座：``None`` = 没指定，用默认底座；
    # ``"@none"`` = 明确不要底座；``"@default"`` = 默认底座；
    # 其他名字/路径 = 去 styles/ 或指定路径读。
    if project.style is None:
        project_style: str | None = prompts_mod.STYLE_BIBLE
    else:
        project_style = project_mod.resolve_style(project.style)

    log(f"=== 项目「{project.title}」{len(indices)}/{len(all_shots)} 镜，"
        f"{project.total_frames} 帧 / {project.duration:.2f}s ===")
    if project.style is None:
        log("  风格底座：默认")
    elif project_style is None:
        log("  风格底座：无")
    else:
        log(f"  风格底座：{project_mod.style_label(project.style)}")

    if not dry_run:
        stale = clear_queue(client)
        if stale:
            log(f"  清掉队列里 {stale} 个残留 prompt")

    chain_broken = False
    for slot, shot_index in enumerate(indices, start=1):
        shot = all_shots[shot_index]
        # index 是项目里的**绝对**镜号（从 1 起），接力帧按它取上一镜。
        index = shot_index + 1
        label = f"{prefix}-{shot.id}"
        log(f"\n=== 镜 {slot}/{len(indices)}  {label} · {shot.title} ===")

        # ---- 风格底座 ----
        # ``None`` 是**合法值**：``@none`` 表示这一镜不加底座。
        # run_clip 的约定就是 ``style=None`` = 不加底座。
        if shot.style:
            style = project_mod.resolve_style(shot.style)
        else:
            style = project_style

        video_path = settings.clips_dir / f"{label}.mp4"
        image_path = settings.clips_dir / f"{label}.png"

        # ---- dry-run：不联网、也不看产物，只把提示词摊开 ----
        # 参考图可能还没生成（接力帧要跑完上一镜才有），所以这里只数张数、
        # 不去解析真实文件——否则离线 dry-run 会在第二镜就报「参考图缺失」。
        if dry_run:
            texts = clip_mod.compose_clip_prompts(
                shot.core,
                refs_count=_expected_refs(shot),
                motion=shot.motion,
                video_prompt=shot_video_prompt(shot, index),
                soundscape=shot.sound or None,
                style=style,
            )
            log(f"--- 首帧图提示词 ---\n{texts.image}\n--- 视频提示词 ---\n{texts.video}")
            result.shots.append(ShotResult(shot.id, True, 0.0, image_path, video_path,
                                           "dry-run"))
            continue

        seed = shot.seed if shot.seed is not None else clip_mod.derive_seed(shot.core)
        key = _shot_fingerprint(settings, all_shots, shot_index, prefix,
                                shot, style, seed)

        # ---- 已有产物：比指纹，不只看文件在不在 ----
        if not force and video_path.is_file() and video_path.stat().st_size > 1000:
            state = manifest.state(settings.clips_dir, video_path.name, key)
            if state in (manifest.MATCH, manifest.UNKNOWN):
                detail = (
                    "已存在且参数一致，跳过" if state == manifest.MATCH
                    else "已存在（没有指纹记录），跳过；要重算加 --force"
                )
                log(f"    {detail}")
                result.shots.append(ShotResult(shot.id, True, 0.0, image_path, video_path,
                                               detail))
                _pull_relay(ffmpeg, relay, prefix, shot, video_path, log)
                continue
            log("    参数已变，重跑")

        # ---- 参考图：接力帧 / 资产 ----
        refs: list[Path] = []
        broken = False
        if shot.relays:
            if shot_index == 0:
                log("    第一镜却要接力，没有上一镜可接")
                broken = True
            else:
                prev = relay / f"{prefix}-{all_shots[shot_index - 1].id}-last.png"
                if prev.is_file():
                    refs.append(prev)
                    if chain_broken:
                        log("    注意：之前有镜失败，这一镜是从头起的，不是接续")
                        chain_broken = False
                else:
                    fallback = _first_asset(project, shot, settings)
                    if fallback is None:
                        log(f"    接力帧缺失且没有可用的资产参考：{prev.name}")
                        broken = True
                    else:
                        log(f"    接力帧缺失，改用资产参考 {fallback.name}")
                        refs.append(fallback)
                        chain_broken = True
        for ref_id in shot.asset_refs:
            src = settings.assets_dir / f"{ref_id}.png"
            if not src.is_file():
                log(f"    参考资产缺失：{src}")
                broken = True
                break
            refs.append(src)
        if broken:
            result.shots.append(ShotResult(shot.id, False, message="参考图缺失"))
            chain_broken = True
            continue

        # ---- 渲染（带重试）----
        # 每镜**之前**都要等 ComfyUI 就绪：上一镜跑完，生图模型还驻留着，
        # 直接提交下一镜的生图就会在 6.13 GiB 之上再要 5.64 GiB → OOM。
        if restart_each_shot:
            log("    重启 ComfyUI（每镜一次）")
            if not comfy_restart(settings, log=log):
                log("    重启失败，中止")
                result.shots.append(ShotResult(shot.id, False, message="ComfyUI 重启失败"))
                chain_broken = True
                continue
        clip_result = None
        attempt = 1
        restarts = 0
        max_attempts = max(1, retries)
        max_restarts = MAX_RESTARTS
        shot_started = time.time()
        while attempt <= max_attempts:
            if attempt > 1:
                log(f"    重试 {attempt}/{max_attempts}")
                clear_queue(client)
                release_vram(client)
                # OOM 之后 ComfyUI 的显存分配器要时间把碎片还给驱动，
                # 睡太短下一次还是同一片残局 —— 10 秒是实测过的下限。
                time.sleep(10)
            if not wait_ready(client, log=log):
                # ComfyUI 彻底不响应了：卡在 CUDA 分配器里出不来，
                # 或者 sticky error 把 CUDA 上下文废了。
                # 这两种情况**重试 prompt 毫无意义** —— 只能换进程。
                if restarts >= max_restarts:
                    log("    ComfyUI 一直没就绪，重启次数用完，中止")
                    break
                restarts += 1
                log(f"    ComfyUI 不响应，重启进程（第 {restarts}/{max_restarts} 次）")
                if not comfy_restart(settings, log=log):
                    log("    重启失败，中止")
                    break
                # 重启不消耗重试次数
                continue
            try:
                clip_result = clip_mod.run_clip(
                    client,
                    settings,
                    core=shot.core,
                    name=label,
                    refs=refs,
                    frames=shot.frames,
                    seed=seed,
                    motion=shot.motion,
                    video_prompt=shot_video_prompt(shot, index),
                    soundscape=shot.sound or None,
                    style=style,
                    width=shot.width,
                    height=shot.height,
                    # 项目模式**永远**不许减帧：时轴是写死的（docs/03 的卡秒剧本），
                    # 悄悄缩短一镜会让整条片子的卡点全错。
                    # 显存不足时只能压参考图/降首帧图分辨率，最后仍然失败就如实报错。
                    allow_shorter=False,
                    log=log,
                )
            except Exception as exc:  # noqa: BLE001
                log(f"    异常：{exc}")
                clip_result = None
            if clip_result is not None and clip_result.ok:
                break
            detail = clip_result.detail if clip_result is not None else "异常"
            log(f"    失败：{detail}")
            attempt += 1

        if clip_result is None or not clip_result.ok:
            result.shots.append(
                ShotResult(shot.id, False, time.time() - shot_started,
                           message="渲染失败" if clip_result is None
                           else clip_result.detail[:300])
            )
            chain_broken = True
            continue

        result.shots.append(
            ShotResult(shot.id, True, time.time() - shot_started,
                       clip_result.image, clip_result.video, "ok")
        )
        # 记下输入指纹：下次参数没变就跳过，变了就重跑。
        manifest.mark(settings.clips_dir, video_path.name, key)
        _pull_relay(ffmpeg, relay, prefix, shot, clip_result.video, log)

    # ---- 拼接 ----
    if assemble and not dry_run and not full_run:
        # 护栏：分段跑只出片段，**不碰**成片。以前这里会拿本次窗口内的几镜
        # 拼到 ``<prefix>.mp4``，而那个名字正是全片的成片名——
        # 一次 ``--from 5 --limit 4`` 就能把 12 镜成片覆盖成 4 镜残片，
        # 且命令本身还会打印「成片：…」，看起来像成功。
        log(
            f"  分段跑（{len(indices)}/{len(all_shots)} 镜），不拼接成片；"
            "跑完剩余镜头后再做一次不带 --from/--limit 的全量跑即可拼成片"
        )
    if assemble and not dry_run and full_run:
        vids = [s.video for s in result.shots if s.ok and s.video]
        # 产物可能在跑的过程中被外部删掉（手滑清理、别的会话清理、
        # 磁盘工具误伤）。这时候直接交给 ffmpeg 只会得到一句
        # "Impossible to open '...'"，看不出是哪一镜出的问题。
        missing = [v for v in vids if not Path(v).is_file()]
        if missing:
            for v in missing:
                log(f"  产物不见了，跳过拼接：{Path(v).name}")
            vids = [v for v in vids if Path(v).is_file()]
        if len(vids) == len(indices):
            out = settings.clips_dir / f"{prefix}.mp4"
            from . import storyboard  # 延迟导入，避免循环依赖
            storyboard.concat_scenes(vids, out, log=log)
            if project.target_lufs:
                before = assemble_mod.measure_loudness(out, ffmpeg)
                gain = clip_mod.normalize_audio(out, target_lufs=project.target_lufs,
                                                ffmpeg=ffmpeg)
                after = assemble_mod.measure_loudness(out, ffmpeg)
                log(f"  响度 {before} -> {after} LUFS（增益 {gain:+.2f} dB）")
            result.video = out
            log(f"  成片：{out}")
            if qa:
                from . import qa as qa_mod

                try:
                    report = qa_mod.evaluate(
                        vids,
                        labels=[s.id for s in result.shots if s.ok and s.video],
                        ffmpeg=ffmpeg,
                        out_dir=settings.work_dir / "qa",
                        sheet_name=f"{prefix}-qa.png",
                    )
                except qa_mod.QaDependencyError as exc:
                    result.qa_error = str(exc)
                    log(f"  QA 跳过：{exc}")
                else:
                    result.qa = report
                    log(f"  QA：{report.summary()}")
                    for problem in report.problems:
                        log(f"    ! {problem}")
        else:
            log(f"  有镜失败（{len(vids)}/{len(indices)}），不成片")

    result.seconds = time.time() - started
    return result


def _first_asset(project: project_mod.Project, shot: project_mod.ProjectShot,
                 settings: Settings) -> Path | None:
    """接力断了时的兜底：项目声明的资产，或镜头自己声明的资产。"""
    candidates = list(shot.asset_refs) or list(project.asset_refs)
    for ref_id in candidates:
        src = settings.assets_dir / f"{ref_id}.png"
        if src.is_file():
            return src
    return None


def _pull_relay(ffmpeg: str, relay: Path, prefix: str,
                shot: project_mod.ProjectShot, video: Path,
                log: Logger) -> None:
    """抽末帧，作为下一镜的接力源。"""
    try:
        dest = relay / f"{prefix}-{shot.id}-last.png"
        extract_last_frame(ffmpeg, video, dest)
        log(f"    接力帧 -> {dest.name}")
    except Exception as exc:  # noqa: BLE001
        log(f"    抽末帧失败：{exc}")
