"""ComfyUI API 图（prompt graph）构建器。

只发 API 格式的 JSON，不依赖 UI 工作流。这带来三个好处：

* **不加载提示词扩写模型**。上游工作流里的 ``TextGenerateV2`` 分支被整段跳过，
  省下 6.84 GiB 模型和一次额外加载。
* **尺寸精确可控**。上游 UI 工作流把 width/height 接到「参考图缩放后」的尺寸上，
  纯文生图时会退化成 2048x2048。这里直接写常量，每个镜头多少像素一目了然。
* **可校验**。构建出来的图会用 ``/object_info`` 逐字段核对键名，
  在提交前就把「键名写错」这类错误挡在本地。

节点 API 键名全部来自 ComfyUI v0.45.0 源码（``comfy_extras/nodes_minimax_h3.py``、
``comfy_extras/nodes_model_advanced.py``），不靠猜。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

# --------------------------------------------------------------------------
# 模型文件名常量
# --------------------------------------------------------------------------

IMAGE_UNET = "minimax_h3_image_pruned_w4a8.safetensors"
TEXT_ENCODER = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
IMAGE_VAE = "minimax_h3_image_vae_fp16.safetensors"

# --------------------------------------------------------------------------
# 视频模型
# --------------------------------------------------------------------------
#
# **为什么用官方 ModelScope 路线而不是社区 4 步蒸馏权重**
#
# 社区权重 ``minimax_h3_fasth3_vsa_4step_distill_fl2va_pruned_w4a8`` 只有
# HuggingFace 社区仓库有，ModelScope 无镜像。实测该文件走
# ``us.aws.cdn.hf.co``（美国边缘节点），单连接速率在 4 MB/s 和 10 KB/s 之间
# 反复横跳，实测平均 0.03~0.34 MB/s，12 路并发反而更差（SSL 错误 / 超时）。
#
# 官方路线（Comfy-Org/MiniMax-H3）全部在 ModelScope 有镜像，实测 14.3 MB/s，
# 差两个数量级。代价是要多挂一个 Turbo LoRA 来做少步数采样。
# 权威参数见 Comfy-Org 官方工作流模板 ``video_minimax_h3_i2v.json``。

#: 视频主模型。w6a8 = 6bit 权重 / 8bit 激活，比官方推荐的 int8_convrot 小 24%，
#: 在 8GB 卡 + 16GB 内存上换页压力小得多（实测本机用 int8 会把权重页换爆）。
VIDEO_UNET = "minimax_h3_fl2va_pruned_w6a8.safetensors"
#: 官方 README 首选的 int8 量化（cu130 环境）。比 w6a8 大 4.6 GiB。
VIDEO_UNET_INT8 = "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
#: 社区 4 步蒸馏权重（HF 社区仓库，无 ModelScope 镜像，下载极慢，仅作备选）
VIDEO_UNET_COMMUNITY = "minimax_h3_fasth3_vsa_4step_distill_fl2va_pruned_w4a8.safetensors"
#: 旧的「官方非蒸馏」命名（实际文件名带 pruned_int8_convrot）
VIDEO_UNET_OFFICIAL = VIDEO_UNET_INT8

#: Turbo LoRA：把 20 步的基座压到 8 步 / 4 步。
VIDEO_LORA_8STEP = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"
#: 4 步版文件名带 768p，是按 768p 短边训的
VIDEO_LORA_4STEP = "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors"

#: larryvrh 的 Turbo LoRA（社区线）。和上面 Comfy-Org 那套**不是同一个文件**：
#: Comfy-Org 的是 1.82 GiB 的 bf16 转换版、只覆盖 backbone（208 模块、0 个 adaln）；
#: larryvrh 的是 0.73 GiB、259 模块、**含 51 个 adaln_proj**。
#:
#: 版本线：``_ckpt850`` 是 v1（旧），``_v4_step600_ema`` 是 v4（作者现役推荐）。
#: v1 在「高步数 + strength 1.0」下会过锐/塑料感；v4 在静态小动作、微细节上明显更好。
VIDEO_LORA_TURBO_V4 = "minimax_h3_turbo_v4_step600_ema.safetensors"
VIDEO_LORA_TURBO_V1_850 = "minimax_h3_turbo_4step_ema_ckpt850.safetensors"

#: ``--video-lora`` 的档位表：名字 → ``(LoRA 文件名, 配套采样步数)``。
#:
#: **步数是档位的一部分**，不能拆成两个互不相干的开关：
#: 4 步 LoRA 跑 8 步是白烧一倍时间，基座(``none``)跑 8 步则是质量塌。
#: 以前 CLI 里这两个参数各写各的，默认步数恒为 8，配 4step 或 none 都是错的。
#:
#: 步数取值的依据：
#:
#: * ``8step`` / ``4step`` —— 与文件名里的步数一致；
#: * ``turbo-v4`` / ``turbo-v1`` —— ``scripts/turbo_lora_probe.py`` 的对比臂
#:   统一用 8 步，所以这里也取 8（v4 在 6~8 步都稳，要更快可以显式
#:   ``--video-steps 6``）；
#: * ``none`` —— 基座按官方 20 步。
VIDEO_LORA_CHOICES: dict[str, tuple[str | None, int]] = {
    "8step": (VIDEO_LORA_8STEP, 8),
    "4step": (VIDEO_LORA_4STEP, 4),
    "turbo-v4": (VIDEO_LORA_TURBO_V4, 8),
    "turbo-v1": (VIDEO_LORA_TURBO_V1_850, 8),
    "none": (None, 20),
}


def resolve_video_lora(choice: str) -> tuple[str | None, int]:
    """把 ``--video-lora`` 的档位名解析成 ``(文件名, 默认步数)``。

    :raises ValueError: 档位名不认识（错误信息里列出可用档位）。
    """
    try:
        return VIDEO_LORA_CHOICES[choice]
    except KeyError:
        raise ValueError(
            f"未知的 --video-lora 取值 {choice!r}，"
            f"可选：{', '.join(VIDEO_LORA_CHOICES)}"
        ) from None


#: 这些 LoRA **必须**用 ``MiniMaxH3TurboLoRA`` 节点挂，不能用普通
#: ``LoraLoaderModelOnly``。
#:
#: 原因（2026-11 实测键结构）：基座 ``minimax_h3_fl2va_pruned_w6a8`` 是 **curve 模式**——
#: ``adaln_t_table`` 是 ``[1025, 8]``、``adaln_proj.linear`` 是 ``[96768, 8]``、
#: 且**没有 time_embedder**（被剪掉了）。而 larryvrh 这套 LoRA 的 adaln 更新活在
#: **2688 维 silu(t_emb)** 空间（``lora_B [96768, 16]`` / ``lora_A [16, 2688]``）。
#: 形状对不上，``LoraLoaderModelOnly`` 会**静默丢掉全部 51 个 adaln 补丁**
#: （不报错，只在日志里 missing key），等于时间条件更新整个丢失。
#: Turbo 节点用随包带的 ``h3_silu_temb_grid.safetensors`` 在运行时把它重新注入。
TURBO_NODE_LORAS: frozenset[str] = frozenset({
    VIDEO_LORA_TURBO_V4,
    VIDEO_LORA_TURBO_V1_850,
})


def needs_turbo_node(lora_name: str | None) -> bool:
    """这份 LoRA 是否必须走 ``MiniMaxH3TurboLoRA`` 节点。

    认两样：登记在 :data:`TURBO_NODE_LORAS` 里的，或文件名前缀是
    ``minimax_h3_turbo_``（larryvrh 那套的命名；Comfy-Org 那套叫
    ``minimax_h3_fl2v_turbo_...``，不含这个前缀）。

    判错的后果是**静默的质量损失**而不是报错，所以宁可判宽。
    """
    if not lora_name:
        return False
    return lora_name in TURBO_NODE_LORAS or "minimax_h3_turbo_" in lora_name

VIDEO_VAE = "minimax_h3_video_vae_int8_convrot.safetensors"
AUDIO_VAE = "minimax_h3_audio_vae_fp32.safetensors"

#: 生图采样参数（照抄，别改）
IMAGE_SAMPLER = {
    "steps": 6,
    "cfg": 1.0,
    "sampler_name": "euler",
    "scheduler": "simple",
    "denoise": 1.0,
}

#: 视频采样参数。
#:
#: ``sampler_name`` / ``scheduler`` / ``denoise`` / ``fps`` 照抄官方工作流模板。
#: ``steps`` 与 Turbo LoRA 是一对：8 步 LoRA 配 8 步，4 步 LoRA 配 4 步。
#:
#: ``shift_video`` / ``shift_audio``：官方模板**不接** ``MiniMaxH3SigmaShift``
#: （基座权重自带采样配置），但上游社区权重的工作流接了且用的是节点默认值
#: 12.0 / 3.0。留成可选项，由 ``build_video_graph(sigma_shift=...)`` 控制。
#:
#: ``attention``：``comfy kitchen attention`` 是 INT8 attention，显存省一半，
#: 在 8GB 卡上做 5 万 token 的注意力是生死线；官方模板用默认的 pytorch attention。
VIDEO_SAMPLER = {
    "sampler_name": "res_multistep",
    "scheduler": "simple",
    "steps": 8,
    "denoise": 1.0,
    "shift_video": 12.0,
    "shift_audio": 3.0,
    "attention": "comfy kitchen attention",
    "fps": 24,
}


@dataclass(frozen=True)
class RefImage:
    """一张参考图。``filename`` 是 ComfyUI ``input/`` 目录下的文件名。

    ``width`` / ``height`` 大于 0 时，会在 ``LoadImage`` 之后插一个 ``ImageScale``
    节点把参考图缩到这个尺寸。参考图是按 VAE 潜空间 **token 数** 参与注意力的，
    一张 4.2MP 参考图 ≈ 16k token，两张就顶得上整张输出图——在 8GB 卡 + 16GB 内存
    上这是把采样拖慢一个数量级的主因。缩参考图是最直接的一刀。
    """

    filename: str
    label: str = ""
    width: int = 0
    height: int = 0


def scaled_size(width: int, height: int, max_side: int) -> tuple[int, int]:
    """等比缩到长边 ``max_side``，并对齐到 8 的倍数（VAE 下采样 8 倍）。"""
    if max_side <= 0 or (width <= max_side and height <= max_side):
        return width, height
    scale = max_side / max(width, height)
    new_w = max(8, int(width * scale) // 8 * 8)
    new_h = max(8, int(height * scale) // 8 * 8)
    return new_w, new_h


def _ref_input_key(index: int) -> str:
    """参考图槽位的 API 键名。

    ``MiniMaxH3ImageConditioning`` 用的是 Autogrow 输入，真实键名带点号：
    ``images.image_1``。写成 ``image_1`` 会报 ``Value not in list``。
    """
    return f"images.image_{index}"


# --------------------------------------------------------------------------
# 生图图
# --------------------------------------------------------------------------


def build_image_graph(
    *,
    prompt: str,
    width: int,
    height: int,
    seed: int,
    filename_prefix: str,
    refs: Sequence[RefImage] = (),
    unet_name: str = IMAGE_UNET,
    clip_name: str = TEXT_ENCODER,
    vae_name: str = IMAGE_VAE,
) -> dict[str, dict[str, Any]]:
    """构建 MiniMax H3-Image 的 API 图。

    :param prompt: 最终提示词（已含风格底座）。
    :param width: 输出宽，必须是 32 的倍数。
    :param height: 输出高，必须是 32 的倍数。
    :param seed: 采样种子。
    :param filename_prefix: ``SaveImage`` 的输出前缀。
    :param refs: 参考图，顺序即 ``<Picture 1>`` / ``<Picture 2>`` 的顺序。
    """
    for value, name in ((width, "width"), (height, "height")):
        if value <= 0 or value % 32 != 0:
            raise ValueError(f"{name} 必须是 32 的正整数倍，得到 {value}")

    nodes: dict[str, dict[str, Any]] = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": unet_name, "weight_dtype": "default"},
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": clip_name, "type": "minimax", "device": "default"},
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": vae_name},
        },
    }

    # 参考图加载器（可选：先 ImageScale 缩到 ref.width x ref.height）
    ref_node_ids: list[str] = []
    next_id = 10
    for ref in refs:
        node_id = str(next_id)
        next_id += 1
        nodes[node_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": ref.filename},
        }
        out_node = node_id
        if ref.width > 0 and ref.height > 0:
            scale_id = str(next_id)
            next_id += 1
            nodes[scale_id] = {
                "class_type": "ImageScale",
                "inputs": {
                    "image": [node_id, 0],
                    "upscale_method": "lanczos",
                    "width": ref.width,
                    "height": ref.height,
                    "crop": "disabled",
                },
            }
            out_node = scale_id
        ref_node_ids.append(out_node)

    cond_inputs: dict[str, Any] = {
        "clip": ["2", 0],
        "vae": ["3", 0],
        "prompt": prompt,
        "width": width,
        "height": height,
    }
    for index, node_id in enumerate(ref_node_ids, start=1):
        cond_inputs[_ref_input_key(index)] = [node_id, 0]

    nodes["4"] = {
        "class_type": "MiniMaxH3ImageConditioning",
        "inputs": cond_inputs,
    }
    nodes["5"] = {
        "class_type": "ConditioningZeroOut",
        "inputs": {"conditioning": ["4", 0]},
    }
    nodes["6"] = {
        "class_type": "KSampler",
        "inputs": {
            "model": ["1", 0],
            "positive": ["4", 0],
            "negative": ["5", 0],
            "latent_image": ["4", 1],
            "seed": seed,
            **IMAGE_SAMPLER,
        },
    }
    nodes["7"] = {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["3", 0]}}
    nodes["8"] = {
        "class_type": "SaveImage",
        "inputs": {"images": ["7", 0], "filename_prefix": filename_prefix},
    }
    return nodes


# --------------------------------------------------------------------------
# 图生视频图
# --------------------------------------------------------------------------


def build_video_graph(
    *,
    prompt: str,
    width: int,
    height: int,
    length: int,
    noise_seed: int,
    first_frame: str,
    filename_prefix: str,
    last_frame: str | None = None,
    unet_name: str = VIDEO_UNET,
    lora_name: str | None = VIDEO_LORA_8STEP,
    lora_strength: float = 1.0,
    steps: int = VIDEO_SAMPLER["steps"],
    clip_name: str = TEXT_ENCODER,
    video_vae_name: str = VIDEO_VAE,
    audio_vae_name: str = AUDIO_VAE,
    attention: str | None = VIDEO_SAMPLER["attention"],
    sigma_shift: bool = False,
    shift_video: float = VIDEO_SAMPLER["shift_video"],
    shift_audio: float = VIDEO_SAMPLER["shift_audio"],
    turbo_lora: bool | None = None,
    turbo_low_vram: bool = False,
) -> dict[str, dict[str, Any]]:
    """构建 MiniMax H3 Video 的 API 图。

    节点顺序照官方工作流模板 ``video_minimax_h3_i2v.json``：

        UNETLoader -> LoraLoaderModelOnly -> BasicScheduler / BasicGuider

    :param length: 帧数。必须是 ``17k+5``（5, 22, 39, 56, 73, 90...），24fps。
    :param first_frame: 首帧图在 ``input/`` 下的文件名。
    :param last_frame: 尾帧文件名；单图转视频时留空。
    :param lora_name: Turbo LoRA 文件名。传 ``None`` 表示不挂 LoRA（基座跑 20 步）。
    :param turbo_lora: 用 ``MiniMaxH3TurboLoRA`` 节点挂 LoRA 而不是
        ``LoraLoaderModelOnly``。``None`` = 自动判断（见 :func:`needs_turbo_node`）——
        larryvrh 那套 LoRA **必须**走 Turbo 节点，否则会静默丢掉全部 adaln 补丁。
    :param turbo_low_vram: Turbo 节点的 ``low_vram`` 开关。``False``（默认）= 运行时
        旁挂，最锐但峰值显存略高；``True`` = 把 LoRA merge 进权重，峰值显存最低，
        但**在量化基座上会明显变软**（小更新被量化 round 掉）。8GB 卡 OOM 时才开。
    :param steps: 采样步数。要和 LoRA 配套：8 步 LoRA 配 8 步，4 步配 4 步。
    :param attention: 注意力后端。``None`` = 不插 ``ModelAttentionBackend`` 节点，
        用 ComfyUI 默认的 pytorch attention。
    :param sigma_shift: 是否插 ``MiniMaxH3SigmaShift``。
        官方模板不接（基座权重自带采样配置），社区权重的工作流接了。
    """
    if (length - 5) % 17 != 0:
        raise ValueError(f"length 必须落在 17k+5 网格上（5/22/39/56/73...），得到 {length}")
    for value, name in ((width, "width"), (height, "height")):
        if value <= 0 or value % 32 != 0:
            raise ValueError(f"{name} 必须是 32 的正整数倍，得到 {value}")

    nodes: dict[str, dict[str, Any]] = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": unet_name, "weight_dtype": "default"},
        },
    }

    # 模型链：UNET -> [LoRA] -> [SigmaShift] -> [AttentionBackend]
    model_ref: list[Any] = ["1", 0]
    next_id = 2
    if lora_name:
        # larryvrh 那套 LoRA 带 adaln 更新，形状和 curve 模式的基座对不上，
        # 必须走 Turbo 节点在运行时注入（见 needs_turbo_node 的注释）。
        use_turbo = needs_turbo_node(lora_name) if turbo_lora is None else turbo_lora
        if use_turbo:
            nodes[str(next_id)] = {
                "class_type": "MiniMaxH3TurboLoRA",
                "inputs": {
                    "model": model_ref,
                    "lora_name": lora_name,
                    "strength": lora_strength,
                    "low_vram": turbo_low_vram,
                },
            }
        else:
            nodes[str(next_id)] = {
                "class_type": "LoraLoaderModelOnly",
                "inputs": {
                    "model": model_ref,
                    "lora_name": lora_name,
                    "strength_model": lora_strength,
                },
            }
        model_ref = [str(next_id), 0]
        next_id += 1
    if sigma_shift:
        nodes[str(next_id)] = {
            "class_type": "MiniMaxH3SigmaShift",
            "inputs": {
                "model": model_ref,
                "shift_video": shift_video,
                "shift_audio": shift_audio,
            },
        }
        model_ref = [str(next_id), 0]
        next_id += 1
    if attention:
        nodes[str(next_id)] = {
            "class_type": "ModelAttentionBackend",
            "inputs": {"model": model_ref, "attention": attention},
        }
        model_ref = [str(next_id), 0]
        next_id += 1

    # 固定用 5/6/7/8/9 这几个 id，方便人肉核对（和官方模板的节点语义对齐）
    clip_id, video_vae_id, audio_vae_id, frame_id = "5", "6", "7", "8"
    nodes[clip_id] = {
        "class_type": "CLIPLoader",
        "inputs": {"clip_name": clip_name, "type": "minimax", "device": "default"},
    }
    nodes[video_vae_id] = {"class_type": "VAELoader", "inputs": {"vae_name": video_vae_name}}
    nodes[audio_vae_id] = {"class_type": "VAELoader", "inputs": {"vae_name": audio_vae_name}}
    nodes[frame_id] = {"class_type": "LoadImage", "inputs": {"image": first_frame}}

    i2v_inputs: dict[str, Any] = {
        "clip": [clip_id, 0],
        "vae": [video_vae_id, 0],
        "prompt": prompt,
        "width": width,
        "height": height,
        "length": length,
        "first_frame": [frame_id, 0],
    }
    if last_frame:
        nodes["9"] = {"class_type": "LoadImage", "inputs": {"image": last_frame}}
        i2v_inputs["last_frame"] = ["9", 0]

    nodes["10"] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": i2v_inputs}
    nodes["11"] = {"class_type": "BasicGuider", "inputs": {"model": model_ref, "conditioning": ["10", 0]}}
    nodes["12"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": noise_seed}}
    nodes["13"] = {
        "class_type": "KSamplerSelect",
        "inputs": {"sampler_name": VIDEO_SAMPLER["sampler_name"]},
    }
    nodes["14"] = {
        "class_type": "BasicScheduler",
        "inputs": {
            "model": model_ref,
            "scheduler": VIDEO_SAMPLER["scheduler"],
            "steps": steps,
            "denoise": VIDEO_SAMPLER["denoise"],
        },
    }
    nodes["15"] = {
        "class_type": "SamplerCustomAdvanced",
        "inputs": {
            "noise": ["12", 0],
            "guider": ["11", 0],
            "sampler": ["13", 0],
            "sigmas": ["14", 0],
            "latent_image": ["10", 1],
        },
    }
    nodes["16"] = {"class_type": "VAEDecode", "inputs": {"samples": ["15", 0], "vae": [video_vae_id, 0]}}
    nodes["17"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["15", 1], "vae": [audio_vae_id, 0]}}
    nodes["18"] = {
        "class_type": "CreateVideo",
        "inputs": {
            "images": ["16", 0],
            "audio": ["17", 0],
            "fps": VIDEO_SAMPLER["fps"],
            "bit_depth": 8,
            "color_space": "sRGB",
        },
    }
    nodes["19"] = {
        "class_type": "SaveVideo",
        "inputs": {
            "video": ["18", 0],
            "filename_prefix": filename_prefix,
            "format": "mp4",
            "codec": "auto",
        },
    }
    return nodes


# --------------------------------------------------------------------------
# 校验
# --------------------------------------------------------------------------


class GraphValidationError(ValueError):
    """API 图与 ComfyUI 节点定义不一致。"""


#: ComfyUI v3 节点里 autogrow 输入的类型标记。
#: 例如 MiniMaxH3ImageConditioning 的 images：
#:   "images": ["COMFY_AUTOGROW_V3", {"template": {"input": "@{required=}", "prefix": "image_", ...}}]
#: 真实传参用扁平键 "images.image_1"，但 /object_info 里只列得出 "images"。
_AUTOGROW_MARKERS = ("COMFY_AUTOGROW", "Autogrow")


def _autogrow_prefixes(spec: Mapping[str, Any]) -> dict[str, str]:
    """返回 ``{基础键名: 子键前缀}``，例如 ``{"images": "image_"}``。"""
    out: dict[str, str] = {}
    inputs = spec.get("input", {})
    for category in ("required", "optional"):
        for key, value in (inputs.get(category) or {}).items():
            if not isinstance(value, (list, tuple)) or not value:
                continue
            type_name = str(value[0])
            if not any(marker in type_name for marker in _AUTOGROW_MARKERS):
                continue
            options = value[1] if len(value) > 1 and isinstance(value[1], dict) else {}
            template = options.get("template") or {}
            prefix = template.get("prefix") or ""
            out[key] = str(prefix)
    return out


def validate_graph(graph: Mapping[str, Any], object_info: Mapping[str, Any]) -> list[str]:
    """用 ``/object_info`` 返回的节点定义校验 API 图。

    返回问题列表，空列表表示通过。**不会抛异常**，方便一次性列出所有问题。

    注意 autogrow 输入：``MiniMaxH3ImageConditioning`` 的 schema 里只列得出
    ``images``，但真实传参是扁平的 ``images.image_1``。两者都要放行。
    """
    problems: list[str] = []

    for node_id, node in graph.items():
        class_type = node.get("class_type")
        if not object_info.get(class_type):
            problems.append(f"节点 {node_id}: 未知 class_type {class_type!r}（ComfyUI 里没有这个节点）")
            continue

        spec = object_info[class_type]
        valid = spec.get("input", {}).get("required", {})
        optional = spec.get("input", {}).get("optional", {})
        allowed = set(valid) | set(optional)
        autogrow = _autogrow_prefixes(spec)

        for key, value in node.get("inputs", {}).items():
            if key not in allowed:
                # autogrow 的扁平子键，例如 images.image_1
                matched = False
                for base_key, prefix in autogrow.items():
                    if key.startswith(f"{base_key}.") and (
                        not prefix or key[len(base_key) + 1:].startswith(prefix)
                    ):
                        matched = True
                        break
                if matched:
                    continue
                problems.append(
                    f"节点 {node_id} ({class_type}): 输入名 {key!r} 不存在。"
                    f"合法输入：{sorted(allowed)}"
                )
                continue
            # 链接必须形如 [node_id, slot]
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                target = value[0]
                if target not in graph:
                    problems.append(f"节点 {node_id} ({class_type}): 指向不存在的节点 {target!r}")
                elif target == node_id:
                    problems.append(f"节点 {node_id} ({class_type}): 自引用")

    return problems


def graph_summary(graph: Mapping[str, Any]) -> str:
    """把 API 图压成一行行可读摘要，方便贴进 issue 或日志。"""
    lines = []
    for node_id in sorted(graph, key=lambda x: int(x) if x.isdigit() else 0):
        node = graph[node_id]
        inputs = node.get("inputs", {})
        rendered = []
        for key, value in inputs.items():
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str):
                rendered.append(f"{key}=<{value[0]}:{value[1]}>")
            else:
                text = repr(value)
                if len(text) > 70:
                    text = text[:67] + "..."
                rendered.append(f"{key}={text}")
        lines.append(f"  {node_id:>3} {node.get('class_type'):<32} " + ", ".join(rendered))
    return "\n".join(lines)


def iter_output_nodes(graph: Mapping[str, Any], class_types: Iterable[str]) -> list[str]:
    """找出图里指定类型的输出节点 id（用于从 history 里定位产物）。"""
    wanted = set(class_types)
    return [nid for nid, node in graph.items() if node.get("class_type") in wanted]
