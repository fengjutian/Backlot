"""跨进程任务锁（``h3.lock``）。"""

from __future__ import annotations

import pytest

from h3 import lock
from h3.config import Settings


def _settings(tmp_path):
    return Settings(work_dir=tmp_path / "work")


def test_lock_is_exclusive_within_a_process(tmp_path):
    settings = _settings(tmp_path)
    with lock.task_lock(settings, purpose="第一个任务"):
        with pytest.raises(lock.LockBusy) as excinfo:
            with lock.task_lock(settings, purpose="第二个任务"):
                pass
        assert "第一个任务" in str(excinfo.value)
        assert str(excinfo.value).startswith("另一个 GPU 任务正在跑")


def test_lock_releases_after_exit(tmp_path):
    settings = _settings(tmp_path)
    with lock.task_lock(settings, purpose="a"):
        pass
    with lock.task_lock(settings, purpose="b"):
        assert lock.lock_path(settings).is_file()


def test_lock_file_records_owner(tmp_path):
    settings = _settings(tmp_path)
    with lock.task_lock(settings, purpose="h3 project run"):
        text = lock.owner_path(settings).read_text(encoding="utf-8")
    assert "h3 project run" in text
    assert '"pid"' in text
    assert not lock.owner_path(settings).exists()


def test_lock_can_wait_then_acquire(tmp_path):
    """``wait`` 只是重试一段时间；这里验证参数被接受且能正常拿到。"""
    settings = _settings(tmp_path)
    with lock.task_lock(settings, purpose="x", wait=0.1):
        pass
