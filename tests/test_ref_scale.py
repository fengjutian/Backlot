"""参考图降采样的测试。

为什么要这个功能
----------------
H3-Image 的参考图是按 **VAE 潜空间 token 数** 参与注意力的：

    3136x1344 的图 -> VAE /8 = 392x168 -> patchify /2 = 196x84 = 16,464 token

也就是说，**一张 4.2MP 参考图 ≈ 16k token，和整张输出图的 token 数一样多**。
挂两张参考图，条件序列就变成三倍长度。

在 8GB 显存 + 16GB 内存的机器上，这个代价是灾难性的：参考图越多，
条件序列越长，激活值显存与换页压力越大，实测采样时间可以从 40 秒涨到 19 分钟。

所以给参考图加一个 ``ImageScale`` 节点（ComfyUI 自带，不需要额外依赖），
把长边压到指定像素，是最直接的一刀。上游 UI 工作流同样对参考图做过缩放。

本项目默认 **不缩放**（``ref_max_side=0``），因为缩了会损失面部细节；
在慢机器上可以用 ``--ref-max-side 1536`` 打开。
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest

from h3 import graphs
from h3.client import ComfyError, image_size


# --------------------------------------------------------------------------
# scaled_size
# --------------------------------------------------------------------------


def test_scaled_size_keeps_small_images():
    assert graphs.scaled_size(800, 600, 1536) == (800, 600)


def test_scaled_size_disabled():
    """max_side=0 表示不缩放。"""
    assert graphs.scaled_size(3136, 1344, 0) == (3136, 1344)


def test_scaled_size_scales_long_side():
    width, height = graphs.scaled_size(3136, 1344, 1536)
    assert max(width, height) == 1536
    # 保持比例（允许 8 像素取整误差）
    assert abs(width / height - 3136 / 1344) < 0.02


def test_scaled_size_aligns_to_multiple_of_8():
    """真正发生缩放时，结果要对齐到 8 的倍数（VAE 下采样 8 倍）。

    比上限小的图**不缩也不动**——所以不对齐是允许的。
    """
    for w, h in [(2048, 2048), (3136, 1344), (2720, 1536), (1000, 777)]:
        new_w, new_h = graphs.scaled_size(w, h, 1536)
        if (new_w, new_h) == (w, h):
            continue  # 本来就小，没缩
        assert new_w % 8 == 0 and new_h % 8 == 0
        assert new_w > 0 and new_h > 0
        assert new_w <= w and new_h <= h


def test_scaled_size_never_enlarges():
    """已经是小图时不能被放大（放大只会白费 token）。"""
    assert graphs.scaled_size(512, 512, 1536) == (512, 512)


# --------------------------------------------------------------------------
# build_image_graph 里的 ImageScale 接线
# --------------------------------------------------------------------------


def test_ref_without_scale_has_no_image_scale_node():
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
        refs=[graphs.RefImage("A1.png", "A1")],
    )
    assert not any(n["class_type"] == "ImageScale" for n in graph.values())
    # 参考图直接接进 conditioning
    assert graph["4"]["inputs"]["images.image_1"] == ["10", 0]


def test_ref_with_size_inserts_image_scale_node():
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
        refs=[graphs.RefImage("A1.png", "A1", width=1024, height=1024)],
    )
    scale_nodes = [n for n in graph.values() if n["class_type"] == "ImageScale"]
    assert len(scale_nodes) == 1
    scale = scale_nodes[0]
    assert scale["inputs"]["width"] == 1024
    assert scale["inputs"]["height"] == 1024
    assert scale["inputs"]["crop"] == "disabled"
    # conditioning 接的是 ImageScale 的输出，而不是 LoadImage
    assert graph["4"]["inputs"]["images.image_1"][0] != "10"


def test_two_scaled_refs_get_two_scale_nodes():
    graph = graphs.build_image_graph(
        prompt="x", width=3136, height=1344, seed=1, filename_prefix="p",
        refs=[
            graphs.RefImage("A1.png", "A1", width=1024, height=1024),
            graphs.RefImage("A5.png", "A5", width=1536, height=659),
        ],
    )
    scales = [n for n in graph.values() if n["class_type"] == "ImageScale"]
    assert len(scales) == 2
    # 两个槽位仍然各接各的
    assert graph["4"]["inputs"]["images.image_1"] != graph["4"]["inputs"]["images.image_2"]


def test_scaled_ref_still_validates_against_server_schema():
    """ImageScale 是 ComfyUI 自带节点，键名要合法。"""
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
        refs=[graphs.RefImage("A1.png", "A1", width=1024, height=1024)],
    )
    schema = {
        "LoadImage": {"input": {"required": {"image": ["IMAGE", {}]}}},
        "ImageScale": {
            "input": {
                "required": {
                    "image": ["IMAGE", {}],
                    "upscale_method": [["nearest-exact", "bilinear"], {}],
                    "width": ["INT", {}],
                    "height": ["INT", {}],
                    "crop": [["disabled", "center"], {}],
                }
            }
        },
    }
    # 只校验涉及 ImageScale 的那个节点
    problems = [
        p for p in graphs.validate_graph(graph, schema)
        if "ImageScale" in p
    ]
    assert not problems


# --------------------------------------------------------------------------
# image_size
# --------------------------------------------------------------------------


def _write_png(path: Path, width: int, height: int) -> None:
    """造一张最小可用的 PNG（只用标准库）。"""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x80\x80\x80" * width for _ in range(height))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def test_image_size_reads_png(tmp_path):
    target = tmp_path / "a.png"
    _write_png(target, 3136, 1344)
    assert image_size(target) == (3136, 1344)


def test_image_size_rejects_unknown_format(tmp_path):
    target = tmp_path / "a.bin"
    target.write_bytes(b"not an image at all")
    with pytest.raises(ComfyError):
        image_size(target)


def test_image_size_missing_file(tmp_path):
    with pytest.raises(ComfyError):
        image_size(tmp_path / "nope.png")
