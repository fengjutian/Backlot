"""API 图构建器测试。

重点验证两件事：
1. 生成的图里**键名**与 ComfyUI 源码一致（最容易出错的地方）；
2. 非法参数（帧数不在 17k+5 网格、分辨率不是 32 倍数）会被挡住。
"""

from __future__ import annotations

import pytest

from h3 import graphs


# --------------------------------------------------------------------------
# 生图图
# --------------------------------------------------------------------------


def test_image_graph_structure():
    graph = graphs.build_image_graph(
        prompt="hello", width=3136, height=1344, seed=42,
        filename_prefix="h3/shots/S01",
    )
    assert graph["1"]["class_type"] == "UNETLoader"
    assert graph["2"]["class_type"] == "CLIPLoader"
    assert graph["3"]["class_type"] == "VAELoader"
    assert graph["4"]["class_type"] == "MiniMaxH3ImageConditioning"
    assert graph["6"]["class_type"] == "KSampler"
    assert graph["8"]["class_type"] == "SaveImage"


def test_image_sampler_params_match_spec():
    """steps 6 / cfg 1.0 / euler / simple 是硬指标，不能改。"""
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
    )
    sampler = graph["6"]["inputs"]
    assert sampler["steps"] == 6
    assert sampler["cfg"] == 1.0
    assert sampler["sampler_name"] == "euler"
    assert sampler["scheduler"] == "simple"
    assert sampler["denoise"] == 1.0
    assert sampler["seed"] == 1


def test_clip_loader_type_must_be_minimax():
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
    )
    assert graph["2"]["inputs"]["type"] == "minimax"
    assert graph["2"]["inputs"]["clip_name"] == graphs.TEXT_ENCODER


def test_negative_conditioning_is_zeroed_out():
    """无负向提示词架构：negative 恒为空。"""
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
    )
    assert graph["5"]["class_type"] == "ConditioningZeroOut"
    assert graph["6"]["inputs"]["negative"] == ["5", 0]


def test_reference_images_use_dotted_slot_keys():
    """真实键名是 images.image_1，不是 image_1。"""
    graph = graphs.build_image_graph(
        prompt="x", width=3136, height=1344, seed=1, filename_prefix="p",
        refs=[graphs.RefImage("A1.png"), graphs.RefImage("A4.png")],
    )
    cond = graph["4"]["inputs"]
    assert cond["images.image_1"] == ["10", 0]
    assert cond["images.image_2"] == ["11", 0]
    assert "image_1" not in cond


def test_no_reference_images_means_no_slots():
    graph = graphs.build_image_graph(
        prompt="x", width=3136, height=1344, seed=1, filename_prefix="p",
    )
    cond = graph["4"]["inputs"]
    assert not any(k.startswith("images.") for k in cond)


@pytest.mark.parametrize("width,height", [(3135, 1344), (3136, 1343), (0, 100), (100, 0)])
def test_image_graph_rejects_bad_resolution(width, height):
    with pytest.raises(ValueError):
        graphs.build_image_graph(
            prompt="x", width=width, height=height, seed=1, filename_prefix="p",
        )


# --------------------------------------------------------------------------
# 视频图
# --------------------------------------------------------------------------


def _vgraph(**kw):
    base = dict(
        prompt="p", width=1216, height=512, length=73, noise_seed=3001,
        first_frame="S01.png", filename_prefix="video/S01",
    )
    base.update(kw)
    return graphs.build_video_graph(**base)


def test_video_graph_structure():
    graph = _vgraph()
    assert graph["1"]["class_type"] == "UNETLoader"
    assert graph["2"]["class_type"] == "LoraLoaderModelOnly"
    assert graph["3"]["class_type"] == "ModelAttentionBackend"
    assert graph["5"]["class_type"] == "CLIPLoader"
    assert graph["10"]["class_type"] == "MiniMaxH3ImageToVideo"
    assert graph["11"]["class_type"] == "BasicGuider"
    assert graph["12"]["class_type"] == "RandomNoise"
    assert graph["13"]["class_type"] == "KSamplerSelect"
    assert graph["14"]["class_type"] == "BasicScheduler"
    assert graph["15"]["class_type"] == "SamplerCustomAdvanced"
    assert graph["16"]["class_type"] == "VAEDecode"
    assert graph["17"]["class_type"] == "VAEDecodeAudio"
    assert graph["18"]["class_type"] == "CreateVideo"
    assert graph["19"]["class_type"] == "SaveVideo"


def test_video_graph_without_lora():
    """不挂 LoRA 时（基座跑 20 步），图里不该有 LoraLoaderModelOnly。"""
    graph = _vgraph(lora_name=None)
    assert all(n["class_type"] != "LoraLoaderModelOnly" for n in graph.values())
    # 模型链只剩 UNET -> AttentionBackend
    assert graph["2"]["class_type"] == "ModelAttentionBackend"
    assert graph["2"]["inputs"]["model"] == ["1", 0]


def test_video_graph_without_attention_backend():
    graph = _vgraph(attention=None)
    assert all(n["class_type"] != "ModelAttentionBackend" for n in graph.values())


# --------------------------------------------------------------------------
# Turbo 节点挂载（larryvrh 那套 LoRA）
# --------------------------------------------------------------------------


def test_needs_turbo_node():
    """larryvrh 那套必须走 Turbo 节点，Comfy-Org 那套不用。"""
    assert graphs.needs_turbo_node(graphs.VIDEO_LORA_TURBO_V4)
    assert graphs.needs_turbo_node(graphs.VIDEO_LORA_TURBO_V1_850)
    assert not graphs.needs_turbo_node(graphs.VIDEO_LORA_8STEP)
    assert not graphs.needs_turbo_node(graphs.VIDEO_LORA_4STEP)
    assert not graphs.needs_turbo_node(None)


def test_turbo_lora_uses_turbo_node():
    """挂 larryvrh 的 LoRA 时用 MiniMaxH3TurboLoRA，而不是 LoraLoaderModelOnly。

    原因：基座是 curve 模式，普通 LoraLoaderModelOnly 会静默丢掉全部 51 个
    adaln 补丁（形状对不上）。
    """
    graph = _vgraph(lora_name=graphs.VIDEO_LORA_TURBO_V4)
    assert graph["2"]["class_type"] == "MiniMaxH3TurboLoRA"
    assert graph["2"]["inputs"]["lora_name"] == graphs.VIDEO_LORA_TURBO_V4
    assert graph["2"]["inputs"]["strength"] == 1.0
    assert graph["2"]["inputs"]["low_vram"] is False
    assert graph["2"]["inputs"]["model"] == ["1", 0]
    # 下游仍然接在节点 2 上（模型链没断）
    assert graph["3"]["class_type"] == "ModelAttentionBackend"
    assert graph["3"]["inputs"]["model"] == ["2", 0]
    assert all(n["class_type"] != "LoraLoaderModelOnly" for n in graph.values())


def test_turbo_lora_low_vram_passthrough():
    """low_vram 是 Turbo 节点的参数，要原样传下去。"""
    graph = _vgraph(lora_name=graphs.VIDEO_LORA_TURBO_V1_850, turbo_low_vram=True)
    assert graph["2"]["class_type"] == "MiniMaxH3TurboLoRA"
    assert graph["2"]["inputs"]["low_vram"] is True
    assert graph["2"]["inputs"]["lora_name"] == graphs.VIDEO_LORA_TURBO_V1_850


def test_turbo_lora_strength_passthrough():
    graph = _vgraph(lora_name=graphs.VIDEO_LORA_TURBO_V4, lora_strength=0.9)
    assert graph["2"]["inputs"]["strength"] == 0.9


def test_turbo_lora_explicit_override():
    """显式 turbo_lora=False 时强制走普通节点（用于对照实验）。"""
    graph = _vgraph(lora_name=graphs.VIDEO_LORA_TURBO_V4, turbo_lora=False)
    assert graph["2"]["class_type"] == "LoraLoaderModelOnly"
    assert graph["2"]["inputs"]["strength_model"] == 1.0


def test_stock_lora_still_uses_plain_loader():
    """向后兼容：Comfy-Org 那套 LoRA 的行为不能变。"""
    graph = _vgraph(lora_name=graphs.VIDEO_LORA_8STEP)
    assert graph["2"]["class_type"] == "LoraLoaderModelOnly"
    assert graph["2"]["inputs"]["lora_name"] == graphs.VIDEO_LORA_8STEP
    assert graph["2"]["inputs"]["strength_model"] == 1.0


def test_turbo_lora_without_lora_name_is_noop():
    """不挂 LoRA 时不该冒出 Turbo 节点。"""
    graph = _vgraph(lora_name=None)
    assert all(n["class_type"] != "MiniMaxH3TurboLoRA" for n in graph.values())


def test_video_graph_with_sigma_shift():
    """社区权重路线要显式接 MiniMaxH3SigmaShift。"""
    graph = _vgraph(sigma_shift=True)
    shifts = [n for n in graph.values() if n["class_type"] == "MiniMaxH3SigmaShift"]
    assert len(shifts) == 1
    inputs = shifts[0]["inputs"]
    assert inputs["shift_video"] == 12.0
    assert inputs["shift_audio"] == 3.0
    assert "shift" not in inputs


def test_sigma_shift_key_names():
    """API 键名是 shift_video / shift_audio，不是 shift。"""
    graph = _vgraph(sigma_shift=True)
    node = next(n for n in graph.values() if n["class_type"] == "MiniMaxH3SigmaShift")
    shift = node["inputs"]
    assert shift["shift_video"] == 12.0
    assert shift["shift_audio"] == 3.0
    assert "shift" not in shift


def test_attention_backend_key_name():
    graph = _vgraph()
    node = next(n for n in graph.values() if n["class_type"] == "ModelAttentionBackend")
    assert node["inputs"]["attention"] == "comfy kitchen attention"


def test_lora_loader_key_names():
    """LoraLoaderModelOnly 的键是 lora_name / strength_model。"""
    graph = _vgraph()
    assert graph["2"]["inputs"]["lora_name"] == graphs.VIDEO_LORA_8STEP
    assert graph["2"]["inputs"]["strength_model"] == 1.0
    assert graph["2"]["inputs"]["model"] == ["1", 0]


def test_model_chain_is_serial():
    """模型链必须是 UNET -> LoRA -> Attention -> Scheduler/Guider。"""
    graph = _vgraph()
    assert graph["2"]["inputs"]["model"] == ["1", 0]
    assert graph["3"]["inputs"]["model"] == ["2", 0]
    assert graph["11"]["inputs"]["model"] == ["3", 0]
    assert graph["14"]["inputs"]["model"] == ["3", 0]


def test_random_noise_key_is_noise_seed():
    """RandomNoise 的键是 noise_seed，不是 seed。"""
    graph = _vgraph()
    assert graph["12"]["inputs"] == {"noise_seed": 3001}


def test_video_sampler_params():
    graph = _vgraph()
    assert graph["13"]["inputs"]["sampler_name"] == "res_multistep"
    sched = graph["14"]["inputs"]
    assert sched["scheduler"] == "simple"
    assert sched["steps"] == 8
    assert sched["denoise"] == 1.0
    assert graph["18"]["inputs"]["fps"] == 24


def test_steps_can_be_overridden():
    """4 步 LoRA 要配 4 步采样。"""
    graph = _vgraph(steps=4)
    assert graph["14"]["inputs"]["steps"] == 4


def test_video_graph_uses_separate_video_and_audio_vae():
    graph = _vgraph()
    assert graph["6"]["inputs"]["vae_name"] == graphs.VIDEO_VAE
    assert graph["7"]["inputs"]["vae_name"] == graphs.AUDIO_VAE
    # 视频 VAE 喂给图像解码与 I2V，音频 VAE 喂给音频解码
    assert graph["10"]["inputs"]["vae"] == ["6", 0]
    assert graph["17"]["inputs"]["vae"] == ["7", 0]


@pytest.mark.parametrize("length", [39, 56, 73, 5, 22, 90])
def test_video_graph_accepts_17k5_lengths(length):
    graph = _vgraph(length=length)
    assert graph["10"]["inputs"]["length"] == length


@pytest.mark.parametrize("length", [40, 24, 0, 100])
def test_video_graph_rejects_bad_length(length):
    with pytest.raises(ValueError):
        _vgraph(length=length)


def test_last_frame_optional():
    graph = _vgraph()
    assert "last_frame" not in graph["10"]["inputs"]

    graph2 = _vgraph(last_frame="b.png")
    assert graph2["10"]["inputs"]["last_frame"] == ["9", 0]


def test_sampler_uses_both_latent_outputs():
    """SamplerCustomAdvanced 的两个输出：0=视频 latent，1=音频 latent。"""
    graph = _vgraph()
    assert graph["16"]["inputs"]["samples"] == ["15", 0]
    assert graph["17"]["inputs"]["samples"] == ["15", 1]


def test_create_video_sets_bit_depth_and_colorspace():
    """官方模板固定 8bit + sRGB。"""
    graph = _vgraph()
    assert graph["18"]["inputs"]["bit_depth"] == 8
    assert graph["18"]["inputs"]["color_space"] == "sRGB"


def test_video_unet_is_modelscope_mirror():
    """默认视频主模型必须在 ModelScope 有镜像（否则下载会卡死）。"""
    assert graphs.VIDEO_UNET == "minimax_h3_fl2va_pruned_w6a8.safetensors"
    assert graphs.VIDEO_LORA_8STEP.endswith("turbo_8step_v1.0_comfyui_bf16.safetensors")


# --------------------------------------------------------------------------
# 校验器
# --------------------------------------------------------------------------

FAKE_OBJECT_INFO = {
    "UNETLoader": {"input": {"required": {"unet_name": {}, "weight_dtype": {}}}},
    "CLIPLoader": {"input": {"required": {"clip_name": {}, "type": {}, "device": {}}}},
    "VAELoader": {"input": {"required": {"vae_name": {}}}},
    "MiniMaxH3ImageConditioning": {"input": {"required": {
        "clip": {}, "prompt": {}, "width": {}, "height": {}},
        "optional": {
            "vae": {},
            "images": ["COMFY_AUTOGROW_V3", {"template": {
                "input": "@{required=}", "prefix": "image_", "min": 0, "max": 100}}],
        }}},
    "ConditioningZeroOut": {"input": {"required": {"conditioning": {}}}},
    "KSampler": {"input": {"required": {
        "model": {}, "seed": {}, "steps": {}, "cfg": {}, "sampler_name": {},
        "scheduler": {}, "positive": {}, "negative": {}, "latent_image": {},
        "denoise": {}}}},
    "VAEDecode": {"input": {"required": {"samples": {}, "vae": {}}}},
    "SaveImage": {"input": {"required": {"images": {}, "filename_prefix": {}}}},
    "LoadImage": {"input": {"required": {"image": {}}}},
}


def test_validate_graph_accepts_known_nodes():
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
    )
    problems = graphs.validate_graph(graph, FAKE_OBJECT_INFO)
    assert problems == [], problems


def test_validate_graph_catches_unknown_input_name():
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
    )
    graph["4"]["inputs"]["image_1"] = ["10", 0]  # 错误键名
    problems = graphs.validate_graph(graph, FAKE_OBJECT_INFO)
    assert any("image_1" in p for p in problems)


def test_validate_graph_catches_unknown_class_type():
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
    )
    graph["9"] = {"class_type": "TotallyMadeUpNode", "inputs": {}}
    problems = graphs.validate_graph(graph, FAKE_OBJECT_INFO)
    assert any("TotallyMadeUpNode" in p for p in problems)


def test_validate_graph_catches_dangling_link():
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
    )
    graph["4"]["inputs"]["clip"] = ["99", 0]
    problems = graphs.validate_graph(graph, FAKE_OBJECT_INFO)
    assert any("99" in p for p in problems)


# --------------------------------------------------------------------------
# autogrow 输入（实机对照实验结论）
# --------------------------------------------------------------------------
# ComfyUI v0.45.0 实测：
#   "images.image_1"              → 正确，参考图被消费
#   "images": {"image_1": [...]}  → 静默忽略！不报错，参考图直接丢失
#   "images": [["1", 0]]          → 静默忽略！
#   "image_1"（写错键名）          → 静默忽略！
# 后三种都不会报错，只会让角色一致性悄无声息地崩掉。


def test_validate_graph_accepts_flattened_autogrow_keys():
    graph = graphs.build_image_graph(
        prompt="x", width=3136, height=1344, seed=1, filename_prefix="p",
        refs=[graphs.RefImage("A1.png"), graphs.RefImage("A4.png")],
    )
    problems = graphs.validate_graph(graph, FAKE_OBJECT_INFO)
    assert problems == [], problems


def test_validate_graph_catches_wrong_autogrow_key():
    """写错成 image_1 会被 ComfyUI 静默忽略，校验器必须拦下来。"""
    graph = graphs.build_image_graph(
        prompt="x", width=3136, height=1344, seed=1, filename_prefix="p",
    )
    graph["4"]["inputs"]["image_1"] = ["10", 0]
    problems = graphs.validate_graph(graph, FAKE_OBJECT_INFO)
    assert any("image_1" in p for p in problems), problems


def test_validate_graph_catches_wrong_autogrow_prefix():
    graph = graphs.build_image_graph(
        prompt="x", width=3136, height=1344, seed=1, filename_prefix="p",
    )
    graph["4"]["inputs"]["images.picture_1"] = ["10", 0]
    problems = graphs.validate_graph(graph, FAKE_OBJECT_INFO)
    assert problems, "images.<错误前缀> 应该被判为非法"


def test_graph_summary_is_readable():
    graph = graphs.build_image_graph(
        prompt="x", width=2048, height=2048, seed=1, filename_prefix="p",
    )
    text = graphs.graph_summary(graph)
    assert "MiniMaxH3ImageConditioning" in text
    assert "KSampler" in text
