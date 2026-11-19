"""控制台输出编码适配的测试。

核心命题：**Python 写出去的字节，终端必须能按同一个编码解码回来**。
中文 Windows 的控制台代码页是 936(GBK)，写死 UTF-8 就会变成「??」。
"""

from __future__ import annotations

import sys

import pytest

from h3 import console


# --------------------------------------------------------------------------
# pick_io_encoding
# --------------------------------------------------------------------------


def test_env_var_overrides_everything(monkeypatch):
    monkeypatch.setenv(console.ENV_VAR, "latin-1")
    monkeypatch.setattr(console, "_console_codepage", lambda: 65001)
    assert console.pick_io_encoding() == "latin-1"


def test_blank_env_var_is_ignored(monkeypatch):
    monkeypatch.setenv(console.ENV_VAR, "   ")
    monkeypatch.setattr(console, "_console_codepage", lambda: 65001)
    assert console.pick_io_encoding() == "utf-8"


def test_codepage_65001_is_utf8(monkeypatch):
    monkeypatch.delenv(console.ENV_VAR, raising=False)
    monkeypatch.setattr(console, "_console_codepage", lambda: 65001)
    assert console.pick_io_encoding() == "utf-8"


def test_codepage_936_matches_gbk_locale(monkeypatch):
    """中文 Windows：控制台 936 + locale cp936 -> 用 cp936，中文才不会乱码。"""
    monkeypatch.delenv(console.ENV_VAR, raising=False)
    monkeypatch.setattr(console, "_console_codepage", lambda: 936)
    monkeypatch.setattr(console, "_locale_encoding", lambda: "cp936")
    assert console.pick_io_encoding() == "cp936"


def test_codepage_936_with_bare_936_locale(monkeypatch):
    """有些 Python 版本把 locale 报成 '936' 而不是 'cp936'，同样算一致。"""
    monkeypatch.delenv(console.ENV_VAR, raising=False)
    monkeypatch.setattr(console, "_console_codepage", lambda: 936)
    monkeypatch.setattr(console, "_locale_encoding", lambda: "936")
    assert console.pick_io_encoding() == "cp936"


def test_codepage_disagreeing_with_locale_falls_back_to_utf8(monkeypatch):
    """控制台 936 但父进程按 UTF-8 解码（Git Bash / CI）-> 退回 utf-8。"""
    monkeypatch.delenv(console.ENV_VAR, raising=False)
    monkeypatch.setattr(console, "_console_codepage", lambda: 936)
    monkeypatch.setattr(console, "_locale_encoding", lambda: "utf-8")
    assert console.pick_io_encoding() == "utf-8"


def test_no_codepage_falls_back_to_utf8(monkeypatch):
    monkeypatch.delenv(console.ENV_VAR, raising=False)
    monkeypatch.setattr(console, "_console_codepage", lambda: 0)
    assert console.pick_io_encoding() == "utf-8"


def test_unknown_codepage_falls_back_to_utf8(monkeypatch):
    """Python 不认识的代码页不能拿来用。"""
    monkeypatch.delenv(console.ENV_VAR, raising=False)
    monkeypatch.setattr(console, "_console_codepage", lambda: 999999)
    monkeypatch.setattr(console, "_locale_encoding", lambda: "cp999999")
    assert console.pick_io_encoding() == "utf-8"


def test_picked_encoding_can_write_chinese(monkeypatch):
    """不管挑了哪个编码，都必须写得下中文——否则还是乱码。"""
    monkeypatch.delenv(console.ENV_VAR, raising=False)
    monkeypatch.setattr(console, "_console_codepage", lambda: 936)
    monkeypatch.setattr(console, "_locale_encoding", lambda: "cp936")
    encoding = console.pick_io_encoding()
    assert "空山剑影".encode(encoding)


# --------------------------------------------------------------------------
# configure_stdio
# --------------------------------------------------------------------------


def test_configure_stdio_returns_encoding(monkeypatch):
    monkeypatch.setenv(console.ENV_VAR, "utf-8")
    assert console.configure_stdio() == "utf-8"


def test_configure_stdio_survives_broken_stream(monkeypatch):
    """stream 没有 reconfigure、或者 reconfigure 抛异常时都不能炸。

    传假流进来，**不要**替换 ``sys.stdout``——那会破坏 pytest 自己的输出捕获。
    """

    class _NoReconfigure:
        pass

    class _Broken:
        def reconfigure(self, **_kwargs):
            raise ValueError("boom")

    monkeypatch.setenv(console.ENV_VAR, "utf-8")
    encoding = console.configure_stdio(streams=(_NoReconfigure(), _Broken()))
    assert encoding == "utf-8"


def test_configure_stdio_never_touches_utf8_streams(monkeypatch):
    """已经是 UTF-8 的流不能动。

    pytest 的 ``capsys`` 捕获缓冲区就是 ``TextIOWrapper(BytesIO(), encoding="UTF-8")``，
    改它的编码会让**已经写进去的字节**按新编码解码，直接抛 UnicodeDecodeError。
    这条规则是踩过坑之后加的。
    """
    import io

    calls: list[str] = []

    class _Recorder(io.TextIOWrapper):
        def reconfigure(self, **kwargs):  # noqa: D102
            calls.append(kwargs.get("encoding", ""))

    buf = io.BytesIO()
    stream = _Recorder(buf, encoding="utf-8")
    try:
        monkeypatch.delenv(console.ENV_VAR, raising=False)
        monkeypatch.setattr(console, "_console_codepage", lambda: 936)
        monkeypatch.setattr(console, "_locale_encoding", lambda: "cp936")
        console.configure_stdio(streams=(stream,))
        assert calls == [], "不该碰已经是 UTF-8 的流"
    finally:
        stream.detach()


def test_configure_stdio_leaves_equivalent_encoding_alone(monkeypatch):
    """当前编码和目标编码是同一个 codec（gbk == cp936）时不做无意义的重配。"""
    calls: list[str] = []

    class _Stream:
        encoding = "gbk"

        def reconfigure(self, **kwargs):  # noqa: D102
            calls.append(kwargs.get("encoding", ""))

    monkeypatch.delenv(console.ENV_VAR, raising=False)
    monkeypatch.setattr(console, "_console_codepage", lambda: 936)
    monkeypatch.setattr(console, "_locale_encoding", lambda: "cp936")
    console.configure_stdio(streams=(_Stream(),))
    assert calls == []


def test_configure_stdio_reconfigures_mismatched_stream(monkeypatch):
    """当前编码和目标不一致时（chcp 65001 的场景）要真的改。"""
    calls: list[str] = []

    class _Stream:
        encoding = "gbk"

        def reconfigure(self, **kwargs):  # noqa: D102
            calls.append(kwargs.get("encoding", ""))

    monkeypatch.delenv(console.ENV_VAR, raising=False)
    monkeypatch.setattr(console, "_console_codepage", lambda: 65001)
    console.configure_stdio(streams=(_Stream(),))
    assert calls == ["utf-8"]


# --------------------------------------------------------------------------
# 端到端：中文真的不乱码
# --------------------------------------------------------------------------


def test_cli_output_round_trips_through_console_encoding():
    """子进程写中文，父进程按同一个编码解码——中文必须完好。

    这是整个模块存在的意义：以前 CLI 写死 UTF-8，
    中文 Windows 的终端按 GBK 解码，中文全变「?」。

    注意**不能**只信子进程自己报的编码：``configure_stdio()`` 返回的是「目标编码」，
    而实际写出的字节还取决于流当前的编码（比如设了 ``PYTHONIOENCODING=utf-8`` 时）。
    所以这里用候选列表逐个试，命中即止。
    """
    import subprocess
    from pathlib import Path

    code = (
        "import sys;"
        "sys.path.insert(0, '.');"
        "from h3 import console;"
        "print(console.configure_stdio());"
        "print('裁剪 S01: 73 帧 -> 2.5s')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(Path(__file__).resolve().parent.parent),
    )
    raw = proc.stdout
    candidates = []
    for name in (console.pick_io_encoding(), "utf-8", "gbk", "cp936"):
        if name and name not in candidates:
            candidates.append(name)

    for name in candidates:
        try:
            text = raw.decode(name)
        except (UnicodeDecodeError, LookupError):
            continue
        if "裁剪 S01: 73 帧 -> 2.5s" in text:
            return
    raise AssertionError(
        f"中文输出在所有候选编码里都解不出来：{candidates}；原始字节：{raw[:160]!r}"
    )


@pytest.mark.parametrize("codepage,locale_enc,expect", [
    (65001, "utf-8", "utf-8"),
    (936, "cp936", "cp936"),
    (936, "utf-8", "utf-8"),
])
def test_pick_io_encoding_table(monkeypatch, codepage, locale_enc, expect):
    monkeypatch.delenv(console.ENV_VAR, raising=False)
    monkeypatch.setattr(console, "_console_codepage", lambda: codepage)
    monkeypatch.setattr(console, "_locale_encoding", lambda: locale_enc)
    assert console.pick_io_encoding() == expect
