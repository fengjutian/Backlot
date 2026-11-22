"""``h3.session``（显存/队列守卫与重试）的测试。

这些函数以前只活在 ``project_runner`` 里，clip / story / web 拿不到；
抽出来之后必须保证：行为不变、失败不炸、``project_runner`` 的旧引用还能用。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from h3 import project_runner, session
from h3.config import Settings

GiB = 1024 ** 3


class FakeClient:
    server = "http://127.0.0.1:8188"

    def __init__(self, *, free_gib: float = 8.0, queue: dict | None = None,
                 health: bool | None = True) -> None:
        self.free_gib = free_gib
        self._queue = queue or {"queue_running": [], "queue_pending": []}
        self.health_value = health
        self.deleted: list[str] = []
        self.interrupted = False
        self.freed = False

    def queue(self) -> dict:
        return self._queue

    def delete_queue(self, ids: list[str]) -> None:
        self.deleted = list(ids)

    def interrupt(self) -> None:
        self.interrupted = True

    def free(self) -> None:
        self.freed = True

    def vram_snapshot(self) -> tuple[int, int]:
        total = 8 * GiB
        return (int(total - self.free_gib * GiB), total)

    def health(self) -> bool | None:
        return self.health_value


def test_project_runner_reexports_the_same_functions():
    """旧代码/测试里的 ``project_runner.wait_ready`` 必须仍然有效。"""
    assert project_runner.clear_queue is session.clear_queue
    assert project_runner.wait_ready is session.wait_ready
    assert project_runner.comfy_restart is session.comfy_restart


def test_clear_queue_deletes_pending_and_interrupts():
    client = FakeClient(queue={
        "queue_running": [["1", "aaa"]],
        "queue_pending": [["2", "bbb"]],
    })

    assert session.clear_queue(client) == 2
    assert client.deleted == ["aaa", "bbb"]
    assert client.interrupted is True


def test_clear_queue_survives_a_dead_client():
    class Dead:
        server = "http://x"

        def queue(self):
            raise RuntimeError("offline")

        def interrupt(self):
            raise RuntimeError("offline")

    assert session.clear_queue(Dead()) == 0


def test_release_vram_calls_free_and_swallows_errors():
    client = FakeClient()
    session.release_vram(client)
    assert client.freed is True

    class Broken(FakeClient):
        def free(self):
            raise RuntimeError("no /free")

    session.release_vram(Broken())  # 不抛


def test_free_vram_gib():
    assert session.free_vram_gib(FakeClient(free_gib=3.5)) == pytest.approx(3.5)


def test_wait_ready_returns_true_when_idle_and_enough_free():
    assert session.wait_ready(FakeClient(free_gib=3.0), min_free_gib=2.5)


def test_wait_ready_returns_false_when_health_is_bad():
    client = FakeClient(
        queue={"queue_running": [["1", "aaa"]], "queue_pending": []},
        health=False,
    )
    assert session.wait_ready(client, timeout_sec=30) is False


def test_ensure_ready_restarts_once(monkeypatch):
    calls = {"waits": 0, "restarts": 0}

    def fake_wait(*args, **kwargs):
        calls["waits"] += 1
        return calls["waits"] > 1

    def fake_restart(*args, **kwargs):
        calls["restarts"] += 1
        return True

    monkeypatch.setattr(session, "wait_ready", fake_wait)
    monkeypatch.setattr(session, "comfy_restart", fake_restart)

    assert session.ensure_ready(FakeClient(), Settings(), restarts=1)
    assert calls == {"waits": 2, "restarts": 1}


def test_ensure_ready_gives_up_after_restart_failure(monkeypatch):
    monkeypatch.setattr(session, "wait_ready", lambda *a, **k: False)
    monkeypatch.setattr(session, "comfy_restart", lambda *a, **k: False)

    assert session.ensure_ready(FakeClient(), Settings(), restarts=1) is False


def test_prepare_retry_clears_and_releases(monkeypatch):
    client = FakeClient(queue={
        "queue_running": [["1", "aaa"]], "queue_pending": [],
    })
    monkeypatch.setattr(session.time, "sleep", lambda _s: None)

    session.prepare_retry(client, pause=0)

    assert client.deleted == ["aaa"]
    assert client.freed is True


def test_run_with_retry_retries_only_when_asked():
    attempts: list[int] = []
    cleanups: list[int] = []

    def attempt():
        attempts.append(1)
        return {"ok": len(attempts) >= 2}

    result = session.run_with_retry(
        attempt,
        attempts=3,
        should_retry=lambda value: not value["ok"],
        before_retry=lambda: cleanups.append(1),
    )

    assert result["ok"] is True
    assert len(attempts) == 2
    assert len(cleanups) == 1


def test_run_with_retry_stops_on_non_retryable_result():
    attempts: list[int] = []

    def attempt():
        attempts.append(1)
        return {"ok": False, "fatal": True}

    result = session.run_with_retry(
        attempt, attempts=3,
        should_retry=lambda value: not value.get("fatal"),
    )

    assert result["ok"] is False
    assert len(attempts) == 1


def test_run_with_retry_never_exceeds_attempts():
    attempts: list[int] = []

    def attempt():
        attempts.append(1)
        return False

    assert session.run_with_retry(
        attempt, attempts=3, should_retry=lambda _value: True,
    ) is False
    assert len(attempts) == 3


def test_comfy_restart_without_process_starts_one(tmp_path: Path, monkeypatch):
    """端口上没有进程时不该去 taskkill，直接拉起新进程。"""
    started: list[list[str]] = []

    class Proc:
        pass

    monkeypatch.setattr(session, "_pid_on_port", lambda _port: None)
    monkeypatch.setattr(session.subprocess, "Popen",
                        lambda argv, **kwargs: started.append(argv) or Proc())
    monkeypatch.setattr(session.ComfyClient, "ping", lambda self: True)
    monkeypatch.setattr(session.time, "sleep", lambda _s: None)

    settings = Settings(comfy_root=tmp_path)
    assert session.comfy_restart(settings, ready_timeout=5)
    assert started
    assert "python" in Path(started[0][0]).name.lower()
    assert "--disable-smart-memory" in started[0]


def test_comfy_restart_refuses_to_kill_an_unrelated_process(tmp_path: Path, monkeypatch):
    """8188 被别的程序占用时，宁可失败也不能 taskkill 它。"""
    monkeypatch.setattr(session, "_pid_on_port", lambda _port: 424242)
    monkeypatch.setattr(session, "_pid_is_comfy", lambda _pid: False)
    killed: list[object] = []
    monkeypatch.setattr(session.subprocess, "run",
                        lambda *args, **kwargs: killed.append(args) or None)

    settings = Settings(comfy_root=tmp_path)
    assert session.comfy_restart(settings) is False
    assert killed == []


@pytest.mark.skipif(os.name != "nt", reason="Windows WMI 查询分支")
def test_pid_is_comfy_matches_main_py_launch(monkeypatch):
    class Proc:
        stdout = r"C:\ComfyUI\venv\Scripts\python.exe main.py --preview-method none"

    monkeypatch.setattr(session.subprocess, "run", lambda *a, **k: Proc())
    assert session._pid_is_comfy(1234) is True


@pytest.mark.skipif(os.name != "nt", reason="Windows WMI 查询分支")
def test_pid_is_comfy_rejects_other_processes(monkeypatch):
    class Proc:
        stdout = r"C:\Windows\notepad.exe C:\Users\me\notes.txt"

    monkeypatch.setattr(session.subprocess, "run", lambda *a, **k: Proc())
    assert session._pid_is_comfy(1234) is False
