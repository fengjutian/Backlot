"""路径、模型注册表与全局配置。

模型元数据（文件名、**精确字节数**、sha256）于 2026-11-18 从
HuggingFace 与 ModelScope 两个源分别实测核对。两边一致才写进来。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent

GIB = 1024 ** 3

# --------------------------------------------------------------------------
# ComfyUI 启动参数（**唯一事实来源**）
# --------------------------------------------------------------------------
#
# 这套参数原来抄在 5 个地方（project_runner、cli、advice、doctor、web），
# 而且已经漂了：有的写 --reserve-vram 1.0、有的 1.5，有的干脆没有下面那三个
# 「8GB 救星组」标志。照错的那份启动，正好复现 docs/04 §5.5 记录的 OOM。
#
# 所以只在这里定义一次；错误提示、体检建议、ps1 脚本、README 都引用它。
# 回归测试（tests/test_launch_args.py）会检查文档/脚本里没有别的副本。

#: 与显卡无关的基础标志。
COMFY_BASE_FLAGS: tuple[str, ...] = (
    "--preview-method", "none",
    "--use-split-cross-attention",
    "--reserve-vram", "1.5",
    "--disable-metadata",
)

#: 8GB 卡 + 16GB 内存上三者**必须一起用**（实测，见 docs/04 §5.5）：
#:
#: * ``--disable-smart-memory``：用完就卸，编码器才能拿到 6.09 GiB 连续显存；
#: * ``--fast-disk``：offload 落磁盘而不是物理内存；
#: * ``--disable-pinned-memory``：关掉默认 6.4 GB 锁页内存。
#:
#: **不要加 ``--disable-fast-disk``**（那是反过来的意思）。
COMFY_LOW_VRAM_FLAGS: tuple[str, ...] = (
    "--disable-smart-memory",
    "--fast-disk",
    "--disable-pinned-memory",
)

#: 完整的启动标志（不含解释器与 ``main.py``）。
COMFY_LAUNCH_FLAGS: tuple[str, ...] = COMFY_BASE_FLAGS + COMFY_LOW_VRAM_FLAGS

#: ``subprocess`` 用的完整 argv（第一个元素是 ``main.py``，cwd 为 ComfyUI 根目录）。
DEFAULT_COMFY_ARGS: tuple[str, ...] = ("main.py", *COMFY_LAUNCH_FLAGS)


def comfy_launch_command(
    python: str = "python",
    *,
    main: str = "main.py",
    flags: tuple[str, ...] = COMFY_LAUNCH_FLAGS,
) -> str:
    """拼一条**能直接粘贴**的 ComfyUI 启动命令。

    给错误提示和文档用：``python main.py --preview-method none ...``。
    """
    return " ".join([python, main, *flags])


# --------------------------------------------------------------------------
# 模型注册表
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelFile:
    """一个模型文件及其来源与校验信息。"""

    key: str
    filename: str
    subdir: str  #: 相对 ``models/`` 的子目录，如 ``text_encoders``
    size_bytes: int
    sha256: str
    purpose: str
    hf_repo: str | None = None
    hf_path: str | None = None
    ms_repo: str | None = None
    ms_path: str | None = None
    required: bool = True

    @property
    def size_gib(self) -> float:
        return round(self.size_bytes / GIB, 2)

    @property
    def rel_path(self) -> str:
        return f"{self.subdir}/{self.filename}" if self.subdir else self.filename

    def hf_url(self) -> str | None:
        if not self.hf_repo or not self.hf_path:
            return None
        return f"https://huggingface.co/{self.hf_repo}/resolve/main/{self.hf_path}"

    def ms_url(self) -> str | None:
        if not self.ms_repo or not self.ms_path:
            return None
        return f"https://modelscope.cn/models/{self.ms_repo}/resolve/master/{self.ms_path}"

    def urls(self) -> list[tuple[str, str]]:
        """返回 ``[(来源名, URL)]``，ModelScope 优先（国内链路更稳）。"""
        out: list[tuple[str, str]] = []
        ms = self.ms_url()
        hf = self.hf_url()
        if ms:
            out.append(("modelscope", ms))
        if hf:
            out.append(("huggingface", hf))
        return out


#: 出图 + 视频全链路需要的 6 个文件
MODELS: tuple[ModelFile, ...] = (
    ModelFile(
        key="text_encoder",
        filename="qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        subdir="text_encoders",
        size_bytes=15687142551,
        sha256="35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6",
        purpose="图 + 视频共用的 Qwen3-VL-32B 文本编码器（NVFP4/AWQ）",
        hf_repo="Comfy-Org/MiniMax-H3",
        hf_path="text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        ms_repo="Comfy-Org/MiniMax-H3",
        ms_path="text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
    ),
    ModelFile(
        key="image_unet",
        filename="minimax_h3_image_pruned_w4a8.safetensors",
        subdir="diffusion_models",
        size_bytes=12549794530,
        sha256="517cc19b85348386f4df7c806dce80d839d0899e7cdaa3e1dbb09de964381dbb",
        purpose="生图主模型（W4A8），支持文生图与多图参考",
        hf_repo="Comfy-Org/MiniMax-H3-Image",
        hf_path="diffusion_models/minimax_h3_image_pruned_w4a8.safetensors",
        ms_repo="Comfy-Org/MiniMax-H3-Image",
        ms_path="diffusion_models/minimax_h3_image_pruned_w4a8.safetensors",
    ),
    ModelFile(
        key="image_vae",
        filename="minimax_h3_image_vae_fp16.safetensors",
        subdir="vae",
        size_bytes=1168505312,
        sha256="d80e9c2e5cfc9844869961ff5a58c9a9e52182df6bfb30b26018dd7f348721af",
        purpose="生图解码器（24 通道图像 VAE）",
        hf_repo="Comfy-Org/MiniMax-H3-Image",
        hf_path="vae/minimax_h3_image_vae_fp16.safetensors",
        ms_repo="Comfy-Org/MiniMax-H3-Image",
        ms_path="vae/minimax_h3_image_vae_fp16.safetensors",
    ),
    ModelFile(
        key="video_unet",
        filename="minimax_h3_fl2va_pruned_w6a8.safetensors",
        subdir="diffusion_models",
        size_bytes=15983746636,
        sha256="ac746a2e41628ab25afd44d2b22a7fab8d7e66cd07a01bf89ed9d74b0d3f0c35",
        purpose="视频主模型（官方 w6a8 量化），配合下面的 8 步 Turbo LoRA 跑少步数采样",
        # 官方 README 说「能用 cu130 就优先 int8_convrot」。本机是 8GB 卡 + 16GB 内存，
        # int8 版大 4.6 GiB，权重换页会把采样拖垮，所以选 w6a8。
        # 两个源（HF / ModelScope）字节数与 sha256 都已交叉核对。
        hf_repo="Comfy-Org/MiniMax-H3",
        hf_path="diffusion_models/minimax_h3_fl2va_pruned_w6a8.safetensors",
        ms_repo="Comfy-Org/MiniMax-H3",
        ms_path="diffusion_models/minimax_h3_fl2va_pruned_w6a8.safetensors",
    ),
    ModelFile(
        key="video_lora",
        filename="minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        subdir="loras",
        size_bytes=1956193000,
        sha256="2339acdf19bfe123f46b971ea35d367a84adb85de43627e1eceafa5a5b2b111e",
        purpose="8 步 Turbo LoRA：把视频主模型的 20 步压到 8 步",
        hf_repo="Comfy-Org/MiniMax-H3",
        hf_path="loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        ms_repo="Comfy-Org/MiniMax-H3",
        ms_path="loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
    ),
    ModelFile(
        key="video_vae",
        filename="minimax_h3_video_vae_int8_convrot.safetensors",
        subdir="vae",
        size_bytes=2811065184,
        sha256="52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e",
        purpose="视频解码器（视频 + 音频 latent VAE）",
        hf_repo="Comfy-Org/MiniMax-H3",
        hf_path="vae/minimax_h3_video_vae_int8_convrot.safetensors",
        ms_repo="Comfy-Org/MiniMax-H3",
        ms_path="vae/minimax_h3_video_vae_int8_convrot.safetensors",
    ),
    ModelFile(
        key="audio_vae",
        filename="minimax_h3_audio_vae_fp32.safetensors",
        subdir="vae",
        size_bytes=605254808,
        sha256="8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48",
        purpose="音频解码器",
        hf_repo="Comfy-Org/MiniMax-H3",
        hf_path="vae/minimax_h3_audio_vae_fp32.safetensors",
        ms_repo="Comfy-Org/MiniMax-H3",
        ms_path="vae/minimax_h3_audio_vae_fp32.safetensors",
    ),
)

#: 可选：视频主模型的备选量化版本 + 4 步 Turbo LoRA
MODELS_OFFICIAL_VIDEO: tuple[ModelFile, ...] = (
    ModelFile(
        key="video_unet_int8",
        filename="minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        subdir="diffusion_models",
        size_bytes=20970379616,
        sha256="e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a",
        purpose="视频主模型（官方 INT8 版），比 w6a8 大 4.6 GiB 但精度更好",
        hf_repo="Comfy-Org/MiniMax-H3",
        hf_path="diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        ms_repo="Comfy-Org/MiniMax-H3",
        ms_path="diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
    ),
    ModelFile(
        key="video_lora_4step",
        filename="minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors",
        subdir="loras",
        size_bytes=1956192992,
        sha256="c396a9a06f58399e9df9754b18299818d84a2ddd371724ba48fe4a41221437dc",
        purpose="4 步 Turbo LoRA（文件名带 768p，是按 768p 短边训的）",
        hf_repo="Comfy-Org/MiniMax-H3",
        hf_path="loras/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors",
        ms_repo="Comfy-Org/MiniMax-H3",
        ms_path="loras/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors",
    ),
    ModelFile(
        key="video_lora_turbo_v4",
        filename="minimax_h3_turbo_v4_step600_ema.safetensors",
        subdir="loras",
        size_bytes=779849816,
        sha256="5f3a626cd72c93a8b9318d6760c510bc5092d2ab13aaba1f932c5bab07a416d3",
        purpose="larryvrh Turbo LoRA v4-600（作者现役推荐）：带 adaln 时间条件更新，"
               "静态/小动作与微细节（脸、手、纹理）明显更好，6~8 步都稳。"
               "**必须用 MiniMaxH3TurboLoRA 节点挂** —— 普通 LoraLoaderModelOnly 会静默"
               "丢掉 51 个 adaln 补丁（基座是 curve 模式，形状对不上）",
        hf_repo="larryvrh/MiniMax-H3-Turbo-Lora",
        hf_path="minimax_h3_turbo_v4_step600_ema.safetensors",
        ms_repo="larryvrh/MiniMax-H3-Turbo-Lora",
        ms_path="minimax_h3_turbo_v4_step600_ema.safetensors",
        required=False,
    ),
    ModelFile(
        key="video_lora_turbo_v1_850",
        filename="minimax_h3_turbo_4step_ema_ckpt850.safetensors",
        subdir="loras",
        size_bytes=779849816,
        sha256="5a6eeba171cf183020a4ad48774bb2968f29f8168afd6ec17a04987f3528b4ea",
        purpose="larryvrh Turbo LoRA v1-850（旧线）：高步数 + strength 1.0 会过锐/塑料感，"
               "只建议「4 步 + 大幅快速运动」时用。同样必须用 MiniMaxH3TurboLoRA 节点挂",
        hf_repo="larryvrh/MiniMax-H3-Turbo-Lora",
        hf_path="minimax_h3_turbo_4step_ema_ckpt850.safetensors",
        ms_repo="larryvrh/MiniMax-H3-Turbo-Lora",
        ms_path="minimax_h3_turbo_4step_ema_ckpt850.safetensors",
        required=False,
    ),
    ModelFile(
        key="video_unet_community_w4a8",
        filename="minimax_h3_fasth3_vsa_4step_distill_fl2va_pruned_w4a8.safetensors",
        subdir="diffusion_models",
        size_bytes=16394399864,
        sha256="9fca42ce867187e2e0ba7e7ad451e5dfe03cb5c0fee10926c730b3c4338ce05b",
        purpose="社区 4 步蒸馏权重（自带 4 步能力，不挂 LoRA）。"
               "只有 HF 社区仓库有，ModelScope 无镜像，走美国 CDN 实测只有 0.03~0.34 MB/s",
        hf_repo="berryber09/MiniMax-H3-FastH3-VSA-4step-pruned-w4a8",
        hf_path="minimax_h3_fasth3_vsa_4step_distill_fl2va_pruned_w4a8.safetensors",
        ms_repo=None,
        ms_path=None,
    ),
)

#: 可选：提示词扩写（PE）模型。本仓库默认不开
MODEL_PE: ModelFile = ModelFile(
    key="pe_text_encoder",
    filename="qwen3.5_9b_w4a8_gptq.safetensors",
    subdir="text_encoders",
    size_bytes=7343591088,
    sha256="4cc6a1543ad2061806da46f35f90cadb4801dcba246c44782cf42ec0feb6407c",
    purpose="提示词扩写模型（可选，默认不装）",
    hf_repo="Comfy-Org/MiniMax-H3-Image",
    hf_path="text_encoders/qwen3.5_9b_w4a8_gptq.safetensors",
    ms_repo="Comfy-Org/MiniMax-H3-Image",
    ms_path="text_encoders/qwen3.5_9b_w4a8_gptq.safetensors",
    required=False,
)

MODEL_BY_KEY: dict[str, ModelFile] = {m.key: m for m in MODELS}
MODEL_BY_KEY.update({m.key: m for m in MODELS_OFFICIAL_VIDEO})
MODEL_BY_KEY[MODEL_PE.key] = MODEL_PE

#: 出图 + 视频全链路的模型总量（字节）
TOTAL_MODEL_BYTES = sum(m.size_bytes for m in MODELS)


# --------------------------------------------------------------------------
# 路径配置
# --------------------------------------------------------------------------


def _env_path(name: str, default: str) -> Path:
    raw = os.environ.get(name)
    return Path(raw).expanduser() if raw else Path(default)


@dataclass(frozen=True)
class Settings:
    """全局设置。命令行参数优先级高于环境变量，环境变量高于默认值。

    环境变量用 ``default_factory`` 读，**不是**在 import 时读：否则进程起来之后
    再改 ``H3_WORK_DIR``（测试、嵌入式调用、长驻服务）就不生效了。
    """

    comfy_root: Path = field(
        default_factory=lambda: _env_path("H3_COMFY_ROOT", r"C:\ComfyUI")
    )
    server: str = field(
        default_factory=lambda: os.environ.get("H3_SERVER", "http://127.0.0.1:8188")
    )
    work_dir: Path = field(
        default_factory=lambda: _env_path("H3_WORK_DIR", str(PROJECT_ROOT / "work"))
    )
    timeout: float = field(
        default_factory=lambda: float(os.environ.get("H3_TIMEOUT", "3600"))
    )
    verbose: bool = False
    #: 参考图长边上限（像素）。0 = 不缩放（原样送进去）。
    #: 压参考图能显著降低条件序列长度，在低内存机器上是最大的一根提速杠杆。
    ref_max_side: int = field(
        default_factory=lambda: int(os.environ.get("H3_REF_MAX_SIDE", "0"))
    )

    # ---- 派生路径 ----

    @property
    def models_root(self) -> Path:
        return self.comfy_root / "models"

    @property
    def comfy_input(self) -> Path:
        return self.comfy_root / "input"

    @property
    def comfy_output(self) -> Path:
        return self.comfy_root / "output"

    @property
    def assets_dir(self) -> Path:
        return self.work_dir / "assets"

    @property
    def shots_dir(self) -> Path:
        return self.work_dir / "shots"

    @property
    def videos_dir(self) -> Path:
        return self.work_dir / "video"

    @property
    def film_dir(self) -> Path:
        return self.work_dir / "film"

    @property
    def clips_dir(self) -> Path:
        """旁路入口 ``h3 clip`` 的产物目录。

        和成片流水线分开——这里的片段是**试片**，不参与 ``h3 assemble``。
        """
        return self.work_dir / "clip"

    def model_path(self, model: ModelFile) -> Path:
        return self.models_root / model.subdir / model.filename

    def ensure_dirs(self) -> None:
        for path in (
            self.work_dir,
            self.assets_dir,
            self.shots_dir,
            self.videos_dir,
            self.film_dir,
            self.clips_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
