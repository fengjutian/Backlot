"""``h3 doctor`` 的体检逻辑测试。

重点测两条**曾经误报**的路径：

1. **ffmpeg 不在 PATH 里** —— 装在 ``C:\\ffmpeg\\`` 这种目录时，
   ``shutil.which("ffmpeg")`` 找不到，但合成阶段照样能用。
2. **磁盘空间** —— 模型盘和产物盘是两块盘，模型下齐之后不该再拿
   「模型总大小」去卡产物盘。

体检结果的真实结构是 :class:`h3.doctor.DoctorReport`：
里面装的是 :class:`h3.doctor.Check` 列表，每项有 ``name / status / detail / advice``。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from h3 import doctor


# --------------------------------------------------------------------------
# 工具
# --------------------------------------------------------------------------


def _check(report: doctor.DoctorReport, name: str) -> doctor.Check:
    """按名字取一项体检结果。找不到就让测试失败并列出实际有哪些项。"""
    for item in report.checks:
        if item.name == name:
            return item
    names = [c.name for c in report.checks]
    raise AssertionError(f"报告里没有 {name!r} 这一项，实际有：{names}")


# --------------------------------------------------------------------------
# ffmpeg 定位
# --------------------------------------------------------------------------


def test_doctor_finds_ffmpeg_outside_path(monkeypatch):
    """ffmpeg 不在 PATH 时，doctor 也要说 OK，而不是「未安装」。"""
    pytest.importorskip("imageio_ffmpeg")
    monkeypatch.setattr(shutil, "which", lambda name: None)

    report = doctor.DoctorReport()
    doctor.check_ffmpeg(report)
    row = _check(report, "ffmpeg")
    assert row.status == doctor.OK, row


def test_doctor_ffmpeg_note_mentions_missing_ffprobe(monkeypatch):
    """没装 ffprobe 不该判 FAIL——合成会自动退回解析 ffmpeg -i。"""
    from h3 import assemble

    monkeypatch.setattr(assemble, "find_ffprobe", lambda explicit=None: "")
    report = doctor.DoctorReport()
    doctor.check_ffmpeg(report)
    row = _check(report, "ffmpeg")
    assert row.status == doctor.OK, row
    assert "ffprobe" in row.detail


def test_doctor_ffmpeg_missing_is_fail(monkeypatch):
    """真的找不到 ffmpeg 时，必须判 FAIL 并给出安装办法。"""
    from h3 import assemble

    def _boom(explicit=None):
        raise assemble.FfmpegError("找不到 ffmpeg")

    monkeypatch.setattr(assemble, "find_ffmpeg", _boom)
    report = doctor.DoctorReport()
    doctor.check_ffmpeg(report)
    row = _check(report, "ffmpeg")
    assert row.status == doctor.FAIL, row
    assert "ffmpeg" in row.advice


# --------------------------------------------------------------------------
# 磁盘空间
# --------------------------------------------------------------------------


def _settings_with_models(tmp_path: Path, *, present: bool, monkeypatch=None):
    """造一份 settings：模型要么齐全，要么全部缺失。

    **绝不真的创建模型文件**：7 个模型加起来 47.28 GiB，
    哪怕写稀疏文件也会把磁盘和测试时长拖垮。
    这里直接用 monkeypatch 把 doctor 看到的模型注册表换成一个小的假清单。
    """
    from h3.config import ModelFile, Settings

    settings = Settings(
        comfy_root=tmp_path / "ComfyUI",
        work_dir=tmp_path / "work",
    )
    if not present:
        return settings

    fake = ModelFile(
        key="fake", filename="fake.safetensors", subdir="diffusion_models",
        size_bytes=1024, sha256="0" * 64, purpose="测试用假模型",
    )
    path = settings.model_path(fake)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * fake.size_bytes)

    if monkeypatch is not None:
        monkeypatch.setattr(doctor, "MODELS", (fake,))
    return settings


def test_disk_ok_when_models_present(tmp_path: Path, monkeypatch):
    """模型齐了之后，磁盘检查不该再按「模型总大小」去卡。"""
    settings = _settings_with_models(tmp_path, present=True, monkeypatch=monkeypatch)
    report = doctor.DoctorReport()
    doctor.check_disk(report, settings)
    row = _check(report, "磁盘空间")
    assert row.status == doctor.OK, row


def test_disk_reports_missing_models(tmp_path: Path, monkeypatch):
    """模型没下齐时，要说清楚「还需多少空间」。"""
    settings = _settings_with_models(tmp_path, present=False, monkeypatch=monkeypatch)
    report = doctor.DoctorReport()
    doctor.check_disk(report, settings)
    row = _check(report, "磁盘空间")
    assert "还需" in row.detail, row


def test_disk_mentions_product_drive(tmp_path: Path, monkeypatch):
    """产物盘和模型盘分开报。"""
    settings = _settings_with_models(tmp_path, present=True, monkeypatch=monkeypatch)
    report = doctor.DoctorReport()
    doctor.check_disk(report, settings)
    row = _check(report, "磁盘空间")
    assert "产物盘" in row.detail, row
