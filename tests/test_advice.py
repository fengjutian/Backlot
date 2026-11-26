"""失败诊断规则（``h3.advice``）的测试。

守住三件事：

1. **OOM 和 CUDA 粘滞错误不能判反。** 判反的后果很具体：让用户去重启一个
   健康的 ComfyUI 进程（白等 2 分钟 + 丢掉已加载的模型），或者在一个已经废掉的
   进程上反复重试（永远是 500）。
2. **判不出来就什么都不说。** 瞎猜的「下一步」比没有更糟——用户会照着做，
   然后更困惑。
3. **批量报告里同类只讲一次。** 十镜都 OOM 不能刷十段一样的字。
"""

from __future__ import annotations

from h3 import advice


# --------------------------------------------------------------------------
# 分类
# --------------------------------------------------------------------------


def test_oom_recognised_from_torch_error():
    found = advice.diagnose(
        "torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 5.64 GiB"
    )
    assert found is not None
    assert found.kind == "oom"
    assert found.next_step and found.commands


def test_cuda_error_out_of_memory_is_oom_not_sticky():
    """``CUDA error: out of memory`` 既是 CUDA 错也是显存不足——该做的是降级。"""
    found = advice.diagnose("CUDA error: out of memory")
    assert found is not None
    assert found.kind == "oom"


def test_illegal_memory_access_is_sticky():
    found = advice.diagnose("CUDA error: an illegal memory access was encountered")
    assert found is not None
    assert found.kind == "cuda-sticky"


def test_system_stats_5xx_is_sticky():
    found = advice.diagnose(
        "GET http://127.0.0.1:8188/system_stats -> HTTP 500: Internal Server Error"
    )
    assert found is not None
    assert found.kind == "cuda-sticky"


def test_allocation_failure_spam_is_sticky():
    """分配器卡死的典型症状是刷这一行——文档里写明了只能重启。"""
    found = advice.diagnose(
        "recovered from an allocation failure by trimming the pool and retrying"
    )
    assert found is not None
    assert found.kind == "cuda-sticky"


def test_connection_refused_is_service_down():
    found = advice.diagnose(
        "POST /prompt 失败: <urlopen error [WinError 10061] "
        "由于目标计算机积极拒绝，无法连接。>"
    )
    assert found is not None
    assert found.kind == "comfy-down"


def test_graph_rejected_mentions_the_key_name_trap():
    """API 图被拒时，下一步必须指向那份键名表。"""
    found = advice.diagnose("ComfyUI 拒绝了这个 API 图: node_errors {...}")
    assert found is not None
    assert found.kind == "graph-rejected"
    assert "dump-graph" in " ".join(found.commands)


def test_frame_grid_error_names_the_grid():
    found = advice.diagnose("帧数必须落在 17k+5 网格上（5/22/39/56/73...），得到 74")
    assert found is not None
    assert found.kind == "frame-grid"


def test_missing_prerequisite_artifact_points_at_the_order():
    found = advice.diagnose("分镜图 S07.png 不存在")
    assert found is not None
    assert found.kind == "missing-input"
    commands = " ".join(found.commands)
    assert commands.index("gen assets") < commands.index("gen shots") < commands.index("gen video")


# --------------------------------------------------------------------------
# 不瞎猜
# --------------------------------------------------------------------------


def test_unknown_text_yields_nothing():
    assert advice.diagnose("totally unrelated text") is None
    assert advice.diagnose("") is None
    assert advice.explain("whatever") == ""


def test_explain_renders_cause_and_next_step():
    block = advice.explain("CUDA out of memory")
    assert "原因：" in block
    assert "下一步：" in block


def test_diagnose_accepts_exception_objects():
    found = advice.diagnose(RuntimeError("CUDA out of memory"))
    assert found is not None
    assert found.kind == "oom"


# --------------------------------------------------------------------------
# 批量汇总
# --------------------------------------------------------------------------


def test_summarize_dedupes_by_kind():
    block = advice.summarize([
        "CUDA out of memory",
        "torch.OutOfMemoryError: CUDA out of memory",
        "[WinError 10061] connection refused",
    ])
    assert block.count("[oom]") == 1
    assert block.count("[comfy-down]") == 1
    assert "--- 诊断 ---" in block


def test_summarize_of_only_unknown_text_is_empty():
    """全都判不出来时不该冒出一个空壳的「诊断」标题。"""
    assert advice.summarize(["???", "nope"]) == ""
