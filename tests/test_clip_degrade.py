"""``h3 clip`` 显存不足自动降级的端到端测试。

这是本仓库最容易「看起来没问题」的一块：降级逻辑本身（``h3.degrade``）可以
单测得很好，但真正决定成败的是 ``run_clip`` 里那个循环——**在哪一步失败之后
才往下走一格**、**降级之后实际生效的参数有没有被用到下一次提交**、
**成片时长有没有被悄悄改掉**。所以这里用假客户端把整条路径跑一遍。

守住五条：

1. 只在**确实是显存不足**时降级；API 图被拒之类的错误必须原地失败。
2. 降级之后提交的参数**真的变了**（不是只改了日志）。
3. 减帧那一档默认**不启用**；启用后 ``ClipResult.frames`` 要如实反映实际值。
4. 阶梯走到底还是失败时，要把用过的档位如实报出来。
5. 两个阶段都成功时，历史文件里要各记一条（预测靠它）。
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest

from h3 import clip, history as history_mod
from h3.client import ComfyError
from h3.config import Settings

OOM_TEXT = (
    "POST /prompt -> HTTP 500: torch.OutOfMemoryError: CUDA out of memory. "
    "Currently allocated 6.13 GiB / Requested 5.64 GiB / Free: 0 bytes"
)


# --------------------------------------------------------------------------
# 假客户端
# --------------------------------------------------------------------------


class _FakeClient:
    """在指定阶段抛 OOM（或任意错误）的假客户端。"""

    def __init__(self, *, stage: str = "", times: int = 0, error: str = "") -> None:
        self.uploaded: list[Path] = []
        self.queued: list[dict] = []
        self.attempts: list[str] = []
        self.stage = stage
        self.remaining = times
        self.error = error

    # -- 接口 --------------------------------------------------------

    def upload_image(self, path: Path) -> str:
        self.uploaded.append(Path(path))
        return Path(path).name

    def queue_prompt(self, graph: dict) -> str:
        stage = "video" if _has_node(graph, "MiniMaxH3ImageToVideo") else "image"
        self.attempts.append(stage)
        if self.error and stage == self.stage:
            raise ComfyError(self.error)
        if stage == self.stage and self.remaining > 0:
            self.remaining -= 1
            raise ComfyError(OOM_TEXT)
        self.queued.append(graph)
        return f"fake-{len(self.queued)}"

    def wait_for(self, prompt_id: str, poll: float = 2.0, timeout: float = 0) -> dict:
        return {"prompt_id": prompt_id, "outputs": {}}

    def collect_outputs(self, entry: dict, staging: Path) -> list[Path]:
        staging.mkdir(parents=True, exist_ok=True)
        out = staging / "fake_output.bin"
        out.write_bytes(b"\0" * 16)
        return [out]

    def vram_snapshot(self) -> tuple[int, int]:
        return (4 * 1024 ** 3, 8 * 1024 ** 3)


def _has_node(graph: dict, class_type: str) -> bool:
    return any(node.get("class_type") == class_type for node in graph.values())


def _image_size(graph: dict) -> tuple[int, int]:
    for node in graph.values():
        if node.get("class_type") == "MiniMaxH3ImageConditioning":
            inputs = node["inputs"]
            return inputs["width"], inputs["height"]
    raise AssertionError("图里没有 MiniMaxH3ImageConditioning")


def _video_frames(graph: dict) -> int:
    for node in graph.values():
        if node.get("class_type") == "MiniMaxH3ImageToVideo":
            return node["inputs"]["length"]
    raise AssertionError("图里没有 MiniMaxH3ImageToVideo")


def _write_png(path: Path, width: int, height: int) -> None:
    """造一张最小可用的 PNG（参考图必须能读出尺寸才会走缩放）。"""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x80\x80\x80" * width for _ in range(height))
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


@pytest.fixture()
def settings(tmp_path):
    return Settings(work_dir=tmp_path)


# --------------------------------------------------------------------------
# 首帧图阶段
# --------------------------------------------------------------------------


def test_image_oom_degrades_the_next_attempt(settings):
    client = _FakeClient(stage="image", times=1)

    result = clip.run_clip(client, settings, core="a lone swordswoman", name="demo")

    assert result.ok, result.detail
    # 第一次用原分辨率提交失败，第二次用 ×0.75
    assert client.attempts == ["image", "image", "video"]
    assert result.degraded == ("首帧图 ×0.75",)
    assert _image_size(client.queued[0]) == (1536, 640)


def test_image_oom_with_refs_falls_back_to_smaller_references_first(settings):
    """压参考图是第一刀——它省的时间最多，画面代价最小。"""
    ref = settings.work_dir / "ref.png"
    _write_png(ref, 2048, 864)
    client = _FakeClient(stage="image", times=1)

    result = clip.run_clip(
        client, settings, core="the woman from {P1} walks", refs=[ref], name="demo",
    )

    assert result.ok, result.detail
    assert result.degraded == ("参考图长边 → 1024",)


def test_image_oom_exhausts_the_ladder_then_fails(settings):
    """阶梯走到底就老老实实失败，并把用过的档位报出来。"""
    client = _FakeClient(stage="image", times=99)

    result = clip.run_clip(client, settings, core="a lone swordswoman", name="demo")

    assert not result.ok
    assert result.degraded == ("首帧图 ×0.75", "首帧图 ×0.6")
    # 首帧图从来没成功过，视频阶段不该被提交
    assert "video" not in client.attempts


def test_non_oom_error_does_not_degrade(settings):
    """API 图被拒是配置问题，降级一万次也没用。"""
    client = _FakeClient(stage="image", error="ComfyUI 拒绝了这个 API 图: node_errors")

    result = clip.run_clip(client, settings, core="a lone swordswoman", name="demo")

    assert not result.ok
    assert result.degraded == ()
    assert client.attempts == ["image"]


def test_degrade_can_be_switched_off(settings):
    client = _FakeClient(stage="image", times=1)

    result = clip.run_clip(
        client, settings, core="a lone swordswoman", name="demo", degrade=False,
    )

    assert not result.ok
    assert result.degraded == ()
    assert client.attempts == ["image"]


# --------------------------------------------------------------------------
# 视频阶段
# --------------------------------------------------------------------------


def test_video_oom_without_permission_fails(settings):
    """减帧会改时长，默认不许动。"""
    client = _FakeClient(stage="video", times=1)

    result = clip.run_clip(client, settings, core="a lone swordswoman", name="demo", frames=73)

    assert not result.ok
    assert result.degraded == ()
    assert client.attempts == ["image", "video"]


def test_video_oom_with_permission_shortens_and_reports_frames(settings):
    client = _FakeClient(stage="video", times=1)

    result = clip.run_clip(
        client, settings, core="a lone swordswoman", name="demo",
        frames=73, allow_shorter=True,
    )

    assert result.ok, result.detail
    assert result.frames == 56
    assert result.duration == pytest.approx(56 / 24, abs=1e-3)
    assert result.degraded == ("帧数 → 56",)
    assert _video_frames(client.queued[-1]) == 56


def test_failure_keeps_the_original_frame_count(settings):
    """没降级成功时 frames 仍是调用方给的值，别把成片时长报成 0。"""
    client = _FakeClient(stage="video", error="ComfyUI 拒绝了这个 API 图")

    result = clip.run_clip(client, settings, core="a lone swordswoman", name="demo", frames=73)

    assert not result.ok
    assert result.frames == 73


# --------------------------------------------------------------------------
# 记账
# --------------------------------------------------------------------------


def test_history_records_both_stages(settings):
    client = _FakeClient()

    result = clip.run_clip(client, settings, core="a lone swordswoman", name="demo", frames=73)
    assert result.ok, result.detail

    entries = history_mod.load(settings)
    kinds = [e.kind for e in entries]
    assert kinds == [history_mod.KIND_IMAGE, history_mod.KIND_VIDEO]
    video = entries[1]
    assert video.frames == 73
    assert video.width == clip.CLIP_VIDEO_RES[0]
    assert video.height == clip.CLIP_VIDEO_RES[1]


def test_history_records_the_degraded_parameters(settings):
    """记的是**实际生效**的参数，否则下次预测会越算越乐观。"""
    client = _FakeClient(stage="image", times=1)

    result = clip.run_clip(client, settings, core="a lone swordswoman", name="demo")
    assert result.ok, result.detail

    image = history_mod.load(settings)[0]
    assert (image.width, image.height) == (1536, 640)


def test_history_records_failures_with_ok_false(settings):
    client = _FakeClient(stage="image", error="ComfyUI 拒绝了这个 API 图")

    result = clip.run_clip(client, settings, core="a lone swordswoman", name="demo")
    assert not result.ok

    entries = history_mod.load(settings)
    assert entries and all(not e.ok for e in entries)
    # 失败样本不参与耗时估计
    assert history_mod.usable(entries, history_mod.KIND_IMAGE) == []
