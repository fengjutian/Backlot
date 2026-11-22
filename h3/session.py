"""ComfyUI 会话守卫：清队列、卸显存、等就绪、重启进程、失败重试。

为什么单独一个模块
------------------

这些坑最早是在 ``project_runner`` 里逐个踩出来、逐个固化下来的：

1. **队列清理** —— 客户端被 kill 时它提交的 prompt 不会取消，两个采样交叠
   在 8GB 卡上就是 OOM + CUDA sticky error；
2. **显存守卫** —— ComfyUI 空闲时不会主动卸载模型，``POST /free`` 才能把
   free VRAM 从 0.7–1.2 GiB 拉回来；
3. **CUDA 粘滞探测** —— 进程活着、端口在听、``/queue`` 也回话，但
   ``/system_stats`` 报 5xx，这时重试 prompt 毫无意义，只能换进程；
4. **重启进程** —— 8GB 卡上「新实例第一张图能成、之后必 OOM」的解药。

但这些能力一度只有 ``h3 project run`` 用得上，``h3 clip`` / ``h3 story`` /
网页端拿到的是**裸 run_clip**，第二单照样会踩同一个坑。所以这里抽成公共层，
所有入口复用；``project_runner`` 保留同名导出，老代码和测试不用改。

设计边界
--------

* 只依赖 :mod:`h3.client` 和 :mod:`h3.config`，**不导入** clip/runner，
  避免循环依赖；
* 所有函数都「尽力而为」：网络抖动、``/free`` 返回空 body 这类问题吞掉，
  由返回值/日志表达，不把已经跑出来的产物搞没；
* 破坏性动作（清队列、杀进程）只在明确的 `ensure_ready` / `comfy_restart`
  里做，且会打日志。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, TypeVar

from .client import ComfyClient
from .config import DEFAULT_COMFY_ARGS, Settings

Logger = Callable[[str], None]

T = TypeVar("T")


def _noop(_: str) -> None:
    pass


# --------------------------------------------------------------------------
# 队列与显存
# --------------------------------------------------------------------------


def clear_queue(client: ComfyClient) -> int:
    """清空 ComfyUI 队列，返回清掉的 prompt 数。

    客户端被 kill 时，它提交的 prompt **不会**自动取消，ComfyUI 会照常采样。
    这时候再提交一个新任务，两个采样叠在 8GB 卡上 → OOM →
    CUDA sticky error → 整个 ComfyUI 进程作废（进程还活着、端口还监听，
    但 ``mem_get_info`` 直接抛错）。所以每次跑之前都要先清。
    """
    try:
        q = client.queue()
    except Exception:  # noqa: BLE001
        return 0
    ids: list[str] = []
    for bucket in ("queue_running", "queue_pending"):
        for item in (q.get(bucket) or []):
            if isinstance(item, (list, tuple)) and len(item) > 1:
                ids.append(str(item[1]))
    if ids:
        try:
            client.delete_queue(ids)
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
    """
    try:
        client.free()
    except Exception:  # noqa: BLE001 - 老版本 / 网络抖动都不影响主流程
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

    :return: ``True`` = 健康，``False`` = 明确坏了，``None`` = 判断不了（网络抖动）。
    """
    try:
        return client.health()
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------------------
# 进程级重启
# --------------------------------------------------------------------------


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


def _pid_is_comfy(pid: int) -> bool | None:
    """这个 pid 看起来像 ComfyUI 吗？

    ``True`` / ``False`` 是明确判断，``None`` 是查不到（宁可继续旧逻辑，
    也不因为一次 WMI 查询失败就把重启卡死）。
    """
    if os.name != "nt":
        try:
            raw = Path(f"/proc/{pid}/cmdline").read_bytes().lower()
        except OSError:
            return None
        return b"main.py" in raw and (
            b"comfy" in raw or b"--preview-method" in raw
            or b"--use-split-cross-attention" in raw
        )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
            capture_output=True, text=True, errors="replace", timeout=15,
        ).stdout.strip()
    except Exception:  # noqa: BLE001
        return None
    if not out:
        return None
    low = out.lower()
    if "main.py" not in low:
        return False
    return (
        "comfy" in low or "--preview-method" in low
        or "--use-split-cross-attention" in low
    )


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
        comfy = _pid_is_comfy(pid)
        if comfy is False:
            log(f"    端口 {port} 被 pid {pid} 占用，但命令行不像 ComfyUI，拒绝杀进程")
            return False
        if comfy is None:
            log(f"    无法确认 pid {pid} 是否 ComfyUI，按原逻辑继续重启")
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


# --------------------------------------------------------------------------
# 就绪 / 重试
# --------------------------------------------------------------------------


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
            q = client.queue()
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


def ensure_ready(
    client: ComfyClient,
    settings: Settings,
    *,
    log: Logger = _noop,
    timeout_sec: int = 180,
    min_free_gib: float = 2.5,
    restarts: int = 1,
) -> bool:
    """开跑前把 ComfyUI 调到能用的状态；必要时重启一次进程。

    和 ``project_runner`` 里那段内联逻辑等价，但抽出来给所有入口复用。
    ``restarts=0`` 只等不重启（测试/排障用）。
    """
    if wait_ready(client, timeout_sec=timeout_sec,
                  min_free_gib=min_free_gib, log=log):
        return True
    for attempt in range(1, max(0, restarts) + 1):
        log(f"    ComfyUI 不响应，重启进程（第 {attempt}/{restarts} 次）")
        if not comfy_restart(settings, log=log):
            log("    重启失败")
            return False
        if wait_ready(client, timeout_sec=timeout_sec,
                      min_free_gib=min_free_gib, log=log):
            return True
    return False


def prepare_retry(client: ComfyClient, *, log: Logger = _noop,
                  pause: float = 10.0) -> None:
    """重试前的标准动作：清队列 → 卸显存 → 等分配器把碎片还给驱动。

    OOM 之后 ComfyUI 的显存分配器需要时间恢复，睡太短下一次还是同一片残局；
    10 秒是实测过的下限。
    """
    clear_queue(client)
    release_vram(client)
    log(f"    清队列 + 卸显存，等 {pause:.0f}s 再重试")
    time.sleep(pause)


def run_with_retry(
    attempt: Callable[[], T],
    *,
    attempts: int = 1,
    should_retry: Callable[[T], bool] = lambda _value: False,
    before_retry: Callable[[], None] | None = None,
    log: Logger = _noop,
) -> T:
    """执行 ``attempt``，结果不理想时最多跑 ``attempts`` 次。

    :param should_retry: 拿到结果后判断要不要重试。只有「确实可能靠重试解决」
        的错误才该返回 ``True``（比如 OOM）；API 图被拒、帧数非法这类重试无意义。
    :param before_retry: 重试前的清理动作（通常是 :func:`prepare_retry`）。
    """
    total = max(1, int(attempts))
    result = attempt()
    for index in range(1, total):
        if not should_retry(result):
            return result
        log(f"    第 {index + 1}/{total} 次尝试")
        if before_retry is not None:
            before_retry()
        result = attempt()
    return result
