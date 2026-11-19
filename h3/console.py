"""Windows 控制台的中文输出编码适配。

问题
----

中文 Windows 的控制台默认代码页是 936（GBK），PowerShell 7 的
``[Console]::OutputEncoding`` 默认也跟随控制台代码页。
Python 这边如果一厢情愿地写死 UTF-8，终端拿 GBK 去解码，中文就全成了「??」。

实测（本机中文 Windows + PowerShell 7，跑 ``python -m h3 assemble -v``）::

    裁剪 S01: 73 帧 -> 2.5s        # 正确
    裁剪 S01: 73 ?? -> 2.5s        # 强制 UTF-8 之后变成的样子

这在终端里看是灾难性的：所有中文提示都是乱码，而命令本身「看起来是成功的」。

办法
----

不要猜终端会用什么编码去解码，而是**按终端真正的代码页写字节**：

1. 读控制台输出代码页（``GetConsoleOutputCP()``），65001 就是 UTF-8；
2. 其余代码页用 ``cp<编号>`` 这个 Python codec（936 -> ``cp936``）；
3. 再拿 :func:`locale.getpreferredencoding` 交叉验证一次——两者一致才采用，
   免得在 Git Bash / CI 这种「控制台是 936、但父进程按 UTF-8 解码」的环境里翻车；
4. 对不上、或者压根读不到代码页，就退回 UTF-8（最坏结果是乱码，不会崩）。

另外有两条硬规则（见 :func:`configure_stdio`）：

* **流已经是 UTF-8 就不动它**——pytest 的 ``capsys`` 捕获缓冲区就是这种，
  改它的编码会让已写入的字节解码失败，直接抛 UnicodeDecodeError；
* 当前编码和目标编码本来就是同一个 codec（``gbk`` == ``cp936``）时也不动。

环境变量 ``H3_IO_ENCODING`` 可以强制指定编码，留给特殊场景。
"""

from __future__ import annotations

import locale
import os
import sys
from typing import Sequence

#: 用来验证「这个编码真的写得下中文」的样本。
_SAMPLE = "裁剪 帧 响度 空山剑影 斗笠 番子"

#: 环境变量名：强制指定输出编码。
ENV_VAR = "H3_IO_ENCODING"


def _console_codepage() -> int:
    """返回 Windows 控制台输出代码页。取不到时返回 0。

    只有 Windows 才有这个东西；非 Windows 平台一律返回 0。
    """
    if os.name != "nt":
        return 0
    try:
        import ctypes

        return int(ctypes.windll.kernel32.GetConsoleOutputCP())
    except Exception:  # noqa: BLE001 - 拿不到就当没有
        return 0


def _locale_encoding() -> str:
    """返回 Python 自己认定的本地编码（小写、下划线）。"""
    try:
        value = locale.getpreferredencoding(False) or ""
    except Exception:  # noqa: BLE001
        return ""
    return value.lower().replace("-", "_")


def _can_encode(encoding: str) -> bool:
    """这个编码是不是认识中文。"""
    try:
        _SAMPLE.encode(encoding)
    except (LookupError, UnicodeEncodeError):
        return False
    return True


def pick_io_encoding() -> str:
    """挑一个「终端能正确解码」的输出编码名。

    顺序：

    1. ``H3_IO_ENCODING`` 环境变量说了算；
    2. 控制台代码页 65001 → ``utf-8``；
    3. 控制台代码页其它值 → ``cp<编号>``，但要和 Python 的 locale 编码一致才用；
    4. 兜底 ``utf-8``。
    """
    forced = os.environ.get(ENV_VAR, "").strip()
    if forced:
        return forced

    codepage = _console_codepage()
    if codepage == 65001:
        return "utf-8"
    if codepage > 0:
        candidate = f"cp{codepage}"
        if _can_encode(candidate):
            # 控制台代码页与 Python 的 locale 编码一致，才说明父进程也会用它解码
            locale_enc = _locale_encoding()
            if locale_enc in {candidate.lower(), candidate.lower().removeprefix("cp")}:
                return candidate
    return "utf-8"


def _canonical(encoding: str) -> str:
    """把编码名归一化，让 ``gbk`` / ``cp936`` / ``GBK`` 归成同一个。

    Python 的 ``codecs.lookup`` 会把别名折叠掉：
    ``cp936`` 和 ``gbk`` 是同一个 codec，``utf8`` 和 ``utf-8`` 也是。
    """
    if not encoding:
        return ""
    try:
        import codecs

        return codecs.lookup(encoding).name
    except LookupError:
        return encoding.lower().replace("-", "_")


def configure_stdio(streams: "Sequence[object] | None" = None) -> str:
    """按 :func:`pick_io_encoding` 重配 stdout / stderr。

    **两条硬规则**：

    1. 流已经是 UTF-8 的，一律**不动**。
       UTF-8 永远写得下中文；更重要的是某些捕获器（pytest 的 ``capsys``）
       底层是 ``TextIOWrapper(BytesIO(), encoding="UTF-8")``，
       改它的编码会让**已经写进去的字节**按新编码解码，直接抛 UnicodeDecodeError。
    2. 流的当前编码和目标编码本来就是同一个 codec（``gbk`` == ``cp936``）时也不动，
       免得做无意义的重配。

    :param streams: 要重配的流，默认是 ``(sys.stdout, sys.stderr)``。
        显式传参是为了**可测**——测试里不该真去替换 ``sys.stdout``，
        那会破坏 pytest 的输出捕获。

    返回目标编码名，方便测试和排查。
    """
    encoding = pick_io_encoding()
    target = _canonical(encoding)
    if streams is None:
        streams = (sys.stdout, sys.stderr)
    for stream in streams:
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        current = _canonical(getattr(stream, "encoding", "") or "")
        if current in {"utf-8", "utf_8"}:
            continue
        if current and current == target:
            continue
        try:
            reconfigure(encoding=encoding, errors="replace")
        except (ValueError, OSError, LookupError):
            continue
    return encoding
