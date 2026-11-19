"""``h3.web`` —— 用 FastAPI 给 ``h3 clip`` 套一个浏览器输入页。

设计原则
--------

* **不重写流水线**：页面只负责收集参数、调度任务、展示产物。
  真正干活的还是 :func:`h3.clip.run_clip`，所以网页版和命令行动作完全一致，
  出来的片子不会两样。
* **严格串行**：生成任务走一个 **单 worker** 的线程池。
  8GB 显存下同时跑两个采样会 OOM，所以队列是刻意排成一条线的。
* **可选依赖**：FastAPI / uvicorn 只在这个子包里 import，
  ``h3`` 核心工具链依旧零第三方依赖。没装 fastapi 时
  ``python -m h3 web`` 会给一句人话提示，而不是抛 ImportError。
"""

from __future__ import annotations

from typing import Any

__all__ = ["create_app"]


def __getattr__(name: str) -> Any:
    """惰性导出 ``create_app``。

    这样 ``import h3.web`` 在**没装 fastapi** 的机器上也不会炸——
    只有真的要起服务时才会去 import FastAPI。
    """
    if name == "create_app":
        from .app import create_app

        return create_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
