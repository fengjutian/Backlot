"""跨进程任务锁：同一份 ``work/`` 同时只允许一个 GPU 任务。

为什么需要
----------
8GB 卡上任何两个采样同时跑都会 OOM。但 CLI 和网页端是两个进程：
``h3 project run`` 跑到一半，网页再点一次「生成」，两边都会提交 prompt；
更糟的是 :func:`h3.session.clear_queue` 会把**对方正在跑的 prompt 删掉**。
所以「同一时间只跑一个」必须由进程间的锁来保证，不能只靠队列。

实现
----
* Windows 用 ``msvcrt.locking`` 锁文件首字节，POSIX 用 ``flock``；
  进程退出/崩溃时操作系统自动释放，不会留下需要手工清的死锁文件。
* 同一进程内再加一把 ``threading.Lock``（flock/msvcrt 在个别平台对
  同进程的第二个 fd 行为不一致），保证 Web 的线程池也不会自撞。
* 锁文件写在 ``work/.h3.lock``，内容是持有者的 pid/用途/开始时间，
  被挡住时可以把这行原样打给用户。
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Iterator

from .config import Settings

LOCK_NAME = ".h3.lock"
#: 持有者信息单独一个文件：Windows 的强制锁会让「读被锁字节」也失败，
#: 把 JSON 写在锁文件里，被挡住的一方反而读不到是谁占着。
OWNER_NAME = ".h3.lock.owner"

#: 同进程内的互斥（按解析后的绝对路径）。
_PROCESS_GUARD = threading.Lock()
_HELD_IN_PROCESS: set[Path] = set()


class LockBusy(RuntimeError):
    """锁已被另一个任务持有。"""

    def __init__(self, path: Path, owner: str) -> None:
        self.path = path
        self.owner = owner
        detail = f"（{owner}）" if owner else ""
        super().__init__(
            f"另一个 GPU 任务正在跑{detail}。同一份 work/ 同时只能跑一个，"
            "等它结束再试；确认是残留进程的话删掉 " + str(path)
        )


def lock_path(settings: Settings) -> Path:
    return Path(settings.work_dir) / LOCK_NAME


def owner_path(settings: Settings) -> Path:
    return Path(settings.work_dir) / OWNER_NAME


def _read_owner(path: Path) -> str:
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    if not raw:
        return ""
    try:
        data = json.loads(raw)
    except ValueError:
        return raw[:200]
    if not isinstance(data, dict):
        return raw[:200]
    pid = data.get("pid")
    purpose = data.get("purpose") or "未知任务"
    started = data.get("started") or ""
    return f"pid {pid} · {purpose}" + (f" · {started}" if started else "")


def _os_lock(handle) -> bool:
    """尝试非阻塞地独占文件；成功返回 True。"""
    try:
        # Windows 的 LockFile 允许锁 EOF 之后，但先补一个字节更稳。
        if os.fstat(handle.fileno()).st_size == 0:
            handle.write("\n")
            handle.flush()
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except (OSError, ImportError):
        return False


def _os_unlock(handle) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except (OSError, ImportError):
        pass


@contextlib.contextmanager
def task_lock(
    settings: Settings,
    *,
    purpose: str = "run",
    wait: float = 0.0,
    poll: float = 0.5,
) -> Iterator[Path]:
    """独占 ``work/`` 的任务锁。

    :param wait: 最多等多少秒（0 = 立刻失败）。等待期间每 ``poll`` 秒重试。
    :raises LockBusy: 超时仍被占用。
    """
    path = lock_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + max(0.0, float(wait))
    while True:
        with _PROCESS_GUARD:
            if path not in _HELD_IN_PROCESS:
                _HELD_IN_PROCESS.add(path)
                handle = path.open("a+", encoding="utf-8")
                if _os_lock(handle):
                    break
                _HELD_IN_PROCESS.discard(path)
                handle.close()
        if time.time() >= deadline:
            raise LockBusy(path, _read_owner(owner_path(settings)))
        time.sleep(poll)

    owner = owner_path(settings)
    try:
        owner.write_text(json.dumps({
            "pid": os.getpid(),
            "purpose": purpose,
            "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    try:
        yield path
    finally:
        # 不 truncate 锁文件：解锁前清空会让「解锁 + 另一个进程拿到」之间出现空窗。
        # 持有者信息单独文件，退出时删掉即可。
        try:
            owner.unlink(missing_ok=True)
        except OSError:
            pass
        _os_unlock(handle)
        handle.close()
        with _PROCESS_GUARD:
            _HELD_IN_PROCESS.discard(path)
