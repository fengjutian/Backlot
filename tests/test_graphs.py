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


def test_video_graph_structure():
    graph = graphs.build_video_graph(
        prompt="p", width=1216, height=512, length=73, noise_seed=3001,
        first_frame="S01.png", filename_prefix="video/S01",
    )
    assert graph["2"]["class_type"] == "MiniMaxH3SigmaShift"
    assert graph["3"]["class_type"] == "ModelAttentionBackend"
    assert graph["9"]["class_type"] == "MiniMaxH3ImageToVideo"
    assert graph["11"]["class_type"] == "RandomNoise"
    assert graph["12"]["class_type"] == "KSamplerSelect"
    assert graph["13"]["class_type"] == "BasicScheduler"
    assert graph["14"]["class_type"] == "SamplerCustomAdvanced"
    assert graph["15"]["class_type"] == "VAEDecode"
    assert graph["16"]["class_type"] == "VAEDecodeAudio"
    assert graph["17"]["class_type"] == "CreateVideo"
    assert graph["18"]["class_type"] == "SaveVideo"


def test_sigma_shift_key_names():
    """API 键名是 shift_video / shift_audio，不是 shift。"""
    graph = graphs.build_video_graph(
        prompt="p", width=1216, height=512, length=73, noise_seed=3001,
        first_frame="S01.png", filename_prefix="v",
    )
    shift = graph["2"]["inputs"]
    assert shift["shift_video"] == 12.0
    assert shift["shift_audio"] == 3.0
    assert "shift" not in shift


def test_attention_backend_key_name():
    graph = graphs.build_video_graph(
        prompt="p", width=1216, height=512, length=73, noise_seed=3001,
        first_frame="S01.png", filename_prefix="v",
    )
    assert graph["3"]["inputs"]["attention"] == "comfy kitchen attention"


def test_random_noise_key_is_noise_seed():
    """RandomNoise 的键是 noise_seed，不是 seed。"""
    graph = graphs.build_video_graph(
        prompt="p", width=1216, height=512, length=73, noise_seed=3001,
        first_frame="S01.png", filename_prefix="v",
    )
    assert graph["11"]["inputs"] == {"noise_seed": 3001}


def test_video_sampler_params():
    graph = graphs.build_video_graph(
        prompt="p", width=1216, height=512, length=73, noise_seed=3001,
        first_frame="S01.png", filename_prefix="v",
    )
    assert graph["12"]["inputs"]["sampler_name"] == "res_multistep"
    sched = graph["13"]["inputs"]
    assert sched["scheduler"] == "simple"
    assert sched["steps"] == 4
    assert sched["denoise"] == 1.0
    assert graph["17"]["inputs"]["fps"] == 24


def test_video_graph_uses_separate_video_and_audio_vae():
    graph = graphs.build_video_graph(
        prompt="p", width=1216, height=512, length=73, noise_seed=3001,
        first_frame="S01.png", filename_prefix="v",
    )
    assert graph["5"]["inputs"]["vae_name"] == graphs.VIDEO_VAE
    assert graph["6"]["inputs"]["vae_name"] == graphs.AUDIO_VAE
    # 视频 VAE 喂给图像解码与 I2V，音频 VAE 喂给音频解码
    assert graph["9"]["inputs"]["vae"] == ["5", 0]
    assert graph["16"]["inputs"]["vae"] == ["6", 0]


@pytest.mark.parametrize("length", [39, 56, 73, 5, 22, 90])
def test_video_graph_accepts_17k5_lengths(length):
    graph = graphs.build_video_graph(
        prompt="p", width=1216, height=512, length=length, noise_seed=1,
        first_frame="S01.png", filename_prefix="v",
    )
    assert graph["9"]["inputs"]["length"] == length


@pytest.mark.parametrize("length", [40, 24, 0, 100])
def test_video_graph_rejects_bad_length(length):
    with pytest.raises(ValueError):
        graphs.build_video_graph(
            prompt="p", width=1216, height=512, length=length, noise_seed=1,
            first_frame="S01.png", filename_prefix="v",
        )


def test_last_frame_optional():
    graph = graphs.build_video_graph(
        prompt="p", width=1216, height=512, length=73, noise_seed=1,
        first_frame="a.png", filename_prefix="v",
    )
    assert "last_frame" not in graph["9"]["inputs"]

    graph2 = graphs.build_video_graph(
        prompt="p", width=1216, height=512, length=73, noise_seed=1,
        first_frame="a.png", last_frame="b.png", filename_prefix="v",
    )
    assert graph2["9"]["inputs"]["last_frame"] == ["8", 0]


def test_sampler_uses_both_latent_outputs():
    """SamplerCustomAdvanced 的两个输出：0=视频 latent，1=音频 latent。"""
    graph = graphs.build_video_graph(
        prompt="p", width=1216, height=512, length=73, noise_seed=1,
        first_frame="S01.png", filename_prefix="v",
    )
    assert graph["15"]["inputs"]["samples"] == ["14", 0]
    assert graph["16"]["inputs"]["samples"] == ["14", 1]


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
