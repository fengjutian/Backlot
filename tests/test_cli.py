"""提示词拼装、模型注册表与 CLI 的测试。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from h3 import __version__, cli, cli_parser, clip as clip_mod, graphs, prompts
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


def test_model_registry_has_seven_required_files():
    """7 个必装文件：文本编码器 + 生图主模型 + 生图 VAE + 视频主模型 + Turbo LoRA + 2 个 VAE。"""
    assert len(MODELS) == 7


def test_model_sizes_are_exact_and_unique():
    sizes = [m.size_bytes for m in MODELS]
    assert len(set(sizes)) == len(sizes)
    for model in MODELS:
        assert model.size_bytes > 0
        assert len(model.sha256) == 64
        assert model.sha256 == model.sha256.lower()


def test_total_model_bytes_matches_47_28_gib():
    """换源到官方 w6a8 + Turbo LoRA 之后的总量。"""
    assert TOTAL_MODEL_BYTES / GIB == pytest.approx(47.28, abs=0.01)
    assert TOTAL_MODEL_BYTES == 50761702021


def test_every_model_has_at_least_one_download_url():
    for model in MODELS:
        urls = model.urls()
        assert urls, f"{model.key} 没有可用的下载地址"
        assert all(url.startswith("https://") for _name, url in urls)


def test_community_model_lacks_modelscope_mirror():
    """社区 4 步蒸馏权重 ModelScope 没有镜像——脚本要能处理这种情况。

    它已经从「必装」降级成「可选备选」：实测那个文件走美国 CDN 只有
    0.03~0.34 MB/s，官方 ModelScope 路线是 14~18 MB/s。
    """
    community = MODEL_BY_KEY["video_unet_community_w4a8"]
    assert community.ms_url() is None
    assert community.hf_url() is not None
    assert community.hf_repo.startswith("berryber09/")


def test_video_route_is_fully_on_modelscope():
    """视频链路的每个文件都必须有 ModelScope 镜像，否则下载会卡死。"""
    for key in ("text_encoder", "video_unet", "video_lora", "video_vae", "audio_vae"):
        assert MODEL_BY_KEY[key].ms_url() is not None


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


def test_parser_has_story_subcommand():
    parser = cli.build_parser()
    args = parser.parse_args(["story", "一段故事"])
    assert args.func is not None
    assert args.limit == 0
    assert args.frames == clip_mod.CLIP_FRAMES
    assert args.prompt == ["一段故事"]


def test_story_prints_split_before_generating(tmp_path, monkeypatch, capsys):
    """拆分结果必须在开跑**之前**打印出来。

    一次 8 个场景 ≈ 45 分钟，看不到拆成什么样就没法判断值不值。
    这里把连 ComfyUI 那一步打断掉，断言拆分已经打出来了。
    """
    def _boom(settings):
        raise SystemExit("no comfy")

    monkeypatch.setattr(cli, "_client", _boom)

    with pytest.raises(SystemExit):
        cli.main(["story", "剑出鞘。刺客冲上来。", "--work-dir", str(tmp_path)])

    out = capsys.readouterr().out
    assert "场景 1" in out
    assert "场景 2" in out
    assert "Extreme wide establishing shot" in out


def test_story_limit_caps_scene_count(tmp_path, monkeypatch, capsys):
    def _boom(settings):
        raise SystemExit("no comfy")

    monkeypatch.setattr(cli, "_client", _boom)

    text = "。".join(f"场景{i}剑客独立" for i in range(1, 20))
    with pytest.raises(SystemExit):
        cli.main(["story", text, "--limit", "3", "--work-dir", str(tmp_path)])

    out = capsys.readouterr().out
    assert "场景 3" in out
    assert "场景 4" not in out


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
    assert len(payload) == 7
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
    # 官方路线：UNET -> Turbo LoRA -> AttentionBackend
    assert "LoraLoaderModelOnly" in out
    assert "ModelAttentionBackend" in out
    assert "minimax_h3_fl2v_turbo_8step" in out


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


def test_version_flag():
    proc = subprocess.run(
        [sys.executable, "-m", "h3", "--version"],
        cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
    )
    assert proc.returncode == 0
    assert proc.stdout.strip() == f"h3 {__version__}"


def test_prog_follows_entry_point():
    """两个 console script 共用一个入口：显示的名字跟着敲的命令走。

    `python -m h3` 拿不到脚本名（argv[0] 是 `__main__.py`），一律退回 `h3`，
    这样 10 篇文档里 `usage: h3 ...` 的截图不用重拍。
    """
    assert cli_parser._prog_name(r"C:\ComfyUI\venv\Scripts\backlot.exe") == "backlot"
    assert cli_parser._prog_name("/usr/local/bin/backlot") == "backlot"
    assert cli_parser._prog_name(r"C:\ComfyUI\venv\Scripts\h3.exe") == "h3"
    assert cli_parser._prog_name("__main__.py") == "h3"
    assert cli_parser._prog_name("") == "h3"


def test_backlot_parser_reports_its_own_name(capsys):
    parser = cli.build_parser(prog="backlot")
    assert parser.prog == "backlot"
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"backlot {__version__}"


# --------------------------------------------------------------------------
# 视频参数：步数跟着 LoRA 档位走
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("choice", "steps", "filename"),
    [
        ("8step", 8, graphs.VIDEO_LORA_8STEP),
        ("4step", 4, graphs.VIDEO_LORA_4STEP),
        ("turbo-v4", 8, graphs.VIDEO_LORA_TURBO_V4),
        ("turbo-v1", 8, graphs.VIDEO_LORA_TURBO_V1_850),
        ("none", 20, None),
    ],
)
def test_video_lora_brings_its_own_steps(choice, steps, filename):
    parser = cli.build_parser()
    args = parser.parse_args(["clip", "一段描述", "--video-lora", choice])
    assert cli._video_steps(args) == steps
    assert cli._video_lora(choice) == filename


def test_video_steps_can_override_the_default():
    args = cli.build_parser().parse_args(
        ["clip", "一段描述", "--video-lora", "4step", "--video-steps", "6"]
    )
    assert cli._video_steps(args) == 6


def test_lora_low_vram_flag_exists():
    args = cli.build_parser().parse_args(["clip", "一段描述", "--lora-low-vram"])
    assert args.lora_low_vram is True


# --------------------------------------------------------------------------
# project 子命令：全局参数、筛选参数、边界
# --------------------------------------------------------------------------


def test_project_subcommand_accepts_global_options_after_command():
    """``h3 project run <name> -v --server X`` 要和其它子命令一样能用。"""
    parser = cli.build_parser()
    args = parser.parse_args([
        "project", "run", "dragon-inn",
        "--server", "http://x:1234", "-v", "--only", "S03",
    ])
    assert args.server == "http://x:1234"
    assert args.verbose is True
    assert args.only == "S03"
    assert args.force is False


def test_project_run_rejects_out_of_range_from(capsys):
    assert cli.main([
        "project", "run", "dragon-inn", "--from", "13", "--dry-run",
        "--server", "http://127.0.0.1:9",
    ]) == 1
    out = capsys.readouterr().out
    assert "超出镜头数" in out


# --------------------------------------------------------------------------
# dry-run 完全不联网
# --------------------------------------------------------------------------


def test_clip_dry_run_does_not_need_a_server(capsys):
    """dry-run 只建 API 图，连不上 ComfyUI 也必须能出图。"""
    assert cli.main([
        "clip", "竹林空镜", "--dry-run", "--server", "http://127.0.0.1:9",
    ]) == 0
    out = capsys.readouterr().out
    assert "MiniMaxH3ImageConditioning" in out


def test_gen_dry_run_shows_graph_even_if_artifact_exists(tmp_path, capsys):
    """有旧产物时 dry-run 不能被「已存在」挡掉——它本来就不写盘。"""
    from h3.config import Settings

    settings = Settings(work_dir=tmp_path)
    settings.ensure_dirs()
    (settings.assets_dir / "A1.png").write_bytes(b"old")

    code = cli.main([
        "gen", "assets", "--only", "A1", "--dry-run",
        "--work-dir", str(tmp_path), "--server", "http://127.0.0.1:9",
    ])
    assert code == 0
    out = capsys.readouterr().out
    assert "UNETLoader" in out
    assert "已存在" not in out


def test_output_chinese_is_not_mangled():
    """中文输出必须**按终端会用的编码**写出，不能变成一串问号。

    契约不是「永远是 UTF-8」，而是「**终端用哪个编码解码，CLI 就用哪个编码写**」：

    * 中文 Windows 控制台代码页 936 -> CLI 写 GBK，终端按 GBK 解，中文完好；
    * ``chcp 65001`` 之后 -> CLI 写 UTF-8，终端按 UTF-8 解，中文完好。

    写死 UTF-8 才是那个真正的 bug：终端按 GBK 解 UTF-8，中文全成「??」。
    """
    from h3 import console

    proc = subprocess.run(
        [sys.executable, "-m", "h3", "plan"],
        cwd=str(ROOT), capture_output=True, timeout=120,
    )
    assert proc.returncode == 0
    raw = proc.stdout

    candidates = []
    for name in (console.pick_io_encoding(), "utf-8", "gbk", "cp936"):
        if name and name not in candidates:
            candidates.append(name)

    decoded = None
    for name in candidates:
        try:
            text = raw.decode(name)
        except (UnicodeDecodeError, LookupError):
            continue
        if "空山剑影" in text:
            decoded = (name, text)
            break

    assert decoded is not None, (
        f"中文输出在所有候选编码里都解不出来：{candidates}；"
        f"原始字节前 120 个：{raw[:120]!r}"
    )

def test_web_refuses_public_bind_without_token(capsys, tmp_path, monkeypatch):
    """绑非本机地址却没 token：拒绝启动，不能悄悄把显卡暴露出去。"""
    monkeypatch.delenv("H3_WEB_TOKEN", raising=False)
    rc = cli.main([
        "--work-dir", str(tmp_path),
        "web", "--host", "0.0.0.0", "--port", "8099",
    ])
    assert rc == 1
    text = capsys.readouterr().out
    assert "拒绝启动" in text
    assert "--allow-insecure" in text

def test_project_lint_runs(capsys):
    assert cli.main(["project", "lint", "dragon-inn"]) == 0
    assert "通过" in capsys.readouterr().out


def test_cli_project_lint_parser():
    parser = cli.build_parser()
    args = parser.parse_args(["project", "lint", "dragon-inn"])
    assert args.command == "project"
    assert args.project_command == "lint"
    assert args.name == "dragon-inn"

def test_deliver_dry_run_prints_command(tmp_path, capsys, monkeypatch):
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x")
    monkeypatch.setattr(cli.assemble_mod, "find_ffmpeg", lambda *a, **k: "ffmpeg")
    monkeypatch.setattr(cli.assemble_mod, "probe_duration", lambda *a, **k: 1.0)
    code = cli.main([
        "deliver", str(src), "--work-dir", str(tmp_path),
        "--scale", "2", "--title", "龙门客栈", "--dry-run",
    ])
    assert code == 0
    out = capsys.readouterr().out
    assert "scale=iw*2" in out
    assert "drawtext" in out
