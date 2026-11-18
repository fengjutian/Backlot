"""提示词拼装、模型注册表与 CLI 的测试。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from h3 import cli, graphs, plan, prompts
from h3.config import GIB, MODELS, MODEL_BY_KEY, TOTAL_MODEL_BYTES

ROOT = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------
# 提示词
# --------------------------------------------------------------------------


def test_compose_order():
    text = prompts.compose("SUBJECT", anamorphic=True)
    assert text.startswith("SUBJECT")
    assert prompts.ANAMORPHIC in text
    assert text.rstrip().endswith(prompts.STYLE_BIBLE.strip())
    assert text.index("SUBJECT") < text.index(prompts.ANAMORPHIC)


def test_compose_without_anamorphic():
    text = prompts.compose("SUBJECT", anamorphic=False)
    assert prompts.ANAMORPHIC not in text


def test_picture_labels():
    assert prompts.picture_labels(1) == ["<Picture 1>"]
    assert prompts.picture_labels(3) == ["<Picture 1>", "<Picture 2>", "<Picture 3>"]


def test_substitute_pictures():
    out = prompts.substitute_pictures("a {P1} b {P2}", 2)
    assert out == "a <Picture 1> b <Picture 2>"


def test_substitute_pictures_leaves_unknown_placeholder():
    out = prompts.substitute_pictures("{P1} {P3}", 1)
    assert "<Picture 1>" in out
    assert "{P3}" in out


# --------------------------------------------------------------------------
# 模型注册表
# --------------------------------------------------------------------------


def test_model_registry_has_six_required_files():
    assert len(MODELS) == 6


def test_model_sizes_are_exact_and_unique():
    sizes = [m.size_bytes for m in MODELS]
    assert len(set(sizes)) == len(sizes)
    for model in MODELS:
        assert model.size_bytes > 0
        assert len(model.sha256) == 64
        assert model.sha256 == model.sha256.lower()


def test_total_model_bytes_matches_45_84_gib():
    assert TOTAL_MODEL_BYTES / GIB == pytest.approx(45.84, abs=0.01)
    assert TOTAL_MODEL_BYTES == 49216162249


def test_every_model_has_at_least_one_download_url():
    for model in MODELS:
        urls = model.urls()
        assert urls, f"{model.key} 没有可用的下载地址"
        assert all(url.startswith("https://") for _name, url in urls)


def test_community_model_lacks_modelscope_mirror():
    """第 4 个文件来自社区仓库，ModelScope 没有镜像——脚本要能处理这种情况。"""
    community = MODEL_BY_KEY["video_unet"]
    assert community.ms_url() is None
    assert community.hf_url() is not None
    assert community.hf_repo.startswith("berryber09/")


def test_official_models_are_on_modelscope():
    for key in ("text_encoder", "image_unet", "image_vae", "video_vae", "audio_vae"):
        assert MODEL_BY_KEY[key].ms_url() is not None


def test_model_relative_paths():
    assert MODEL_BY_KEY["text_encoder"].rel_path == \
        "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
    assert MODEL_BY_KEY["image_vae"].rel_path == \
        "vae/minimax_h3_image_vae_fp16.safetensors"


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_parser_has_all_subcommands():
    parser = cli.build_parser()
    for command in ("doctor", "plan", "models", "gen", "assemble", "contact", "all"):
        args = parser.parse_args([command] + (["assets"] if command == "gen" else []))
        assert args.func is not None


def test_global_options_work_before_subcommand():
    parser = cli.build_parser()
    args = parser.parse_args(["--comfy-root", "D:\\ComfyUI", "plan"])
    assert args.comfy_root == "D:\\ComfyUI"


def test_global_options_work_after_subcommand():
    """``h3 doctor --comfy-root X`` 必须能用——这是最自然的写法。"""
    parser = cli.build_parser()
    args = parser.parse_args(["plan", "--comfy-root", "D:\\ComfyUI"])
    assert args.comfy_root == "D:\\ComfyUI"


def test_global_options_default_survives_subcommand():
    """子命令没给全局参数时，不能被子解析器的默认值覆盖成 None。"""
    parser = cli.build_parser()
    args = parser.parse_args(["plan"])
    assert args.comfy_root is not None
    assert args.server is not None
    assert args.work_dir is not None
    assert args.timeout is not None


def test_global_options_before_subcommand_not_clobbered():
    parser = cli.build_parser()
    args = parser.parse_args(["--server", "http://x:1234", "plan"])
    assert args.server == "http://x:1234"


def test_plan_json_output(capsys):
    assert cli.main(["plan", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["duration"] == 20.0
    assert len(payload["assets"]) == 5
    assert len(payload["shots"]) == 10
    assert payload["shots"][0]["id"] == "S01"
    assert payload["shots"][-1]["id"] == "S09"


def test_plan_text_output(capsys):
    assert cli.main(["plan"]) == 0
    out = capsys.readouterr().out
    assert "S01" in out and "A1" in out


def test_models_json_output(capsys):
    assert cli.main(["models", "--json"]) == 0
    out = capsys.readouterr().out
    payload = json.loads(out[out.index("["):])
    assert len(payload) == 6
    assert payload[0]["sha256"]


def test_dump_graph_shot(capsys):
    assert cli.main(["dump-graph", "--shot", "S06A"]) == 0
    out = capsys.readouterr().out
    assert "MiniMaxH3ImageConditioning" in out
    assert "images.image_1" in out


def test_dump_graph_video(capsys):
    assert cli.main(["dump-graph"]) == 0
    out = capsys.readouterr().out
    assert "MiniMaxH3ImageToVideo" in out
    assert "shift_video" in out


# --------------------------------------------------------------------------
# 端到端（子进程）
# --------------------------------------------------------------------------


def test_module_entrypoint_runs():
    proc = subprocess.run(
        [sys.executable, "-m", "h3", "plan", "--json"],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["duration"] == 20.0


def test_help_works():
    proc = subprocess.run(
        [sys.executable, "-m", "h3", "--help"],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
    )
    assert proc.returncode == 0
    assert "doctor" in proc.stdout


def test_output_is_valid_utf8():
    """Windows 控制台编码容易把中文输出搞坏，这里守住 UTF-8。"""
    proc = subprocess.run(
        [sys.executable, "-m", "h3", "plan"],
        cwd=str(ROOT), capture_output=True, encoding="utf-8",
        errors="replace", timeout=120,
    )
    assert proc.returncode == 0
    assert "空山剑影" in proc.stdout
