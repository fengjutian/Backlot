"""ComfyUI 启动参数的「唯一事实来源」测试。

这组测试是为了防住一种很贵的漂移：文档/脚本/报错提示各抄一份启动命令，
抄漏了 8GB 卡救星组，用户照着做就 OOM。真踩过。
"""

from __future__ import annotations

from pathlib import Path

from h3 import advice
from h3.config import (
    COMFY_LAUNCH_FLAGS,
    COMFY_LOW_VRAM_FLAGS,
    DEFAULT_COMFY_ARGS,
    Settings,
    comfy_launch_command,
)

ROOT = Path(__file__).resolve().parent.parent

#: 8GB 卡上必须一起用的三个标志。
TRIO = ("--disable-smart-memory", "--fast-disk", "--disable-pinned-memory")


def test_default_args_contain_the_full_flag_set():
    assert DEFAULT_COMFY_ARGS[0] == "main.py"
    for flag in COMFY_LAUNCH_FLAGS:
        assert flag in DEFAULT_COMFY_ARGS
    for flag in TRIO:
        assert flag in DEFAULT_COMFY_ARGS
    assert COMFY_LOW_VRAM_FLAGS == TRIO


def test_reserve_vram_is_1_5():
    """8GB 卡上 1.0 不够（docs/05 实测），统一 1.5。"""
    command = comfy_launch_command()
    assert "--reserve-vram 1.5" in command


def test_launch_command_contains_every_flag():
    command = comfy_launch_command("python.exe")
    for flag in TRIO:
        assert flag in command
    assert "--use-split-cross-attention" in command
    assert "--preview-method none" in command


def test_advice_command_uses_the_shared_flags():
    block = advice.explain("Connection refused")
    assert block
    for flag in TRIO:
        assert flag in block


def _quick_start_block() -> str:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    start = text.index("## 快速开始")
    fence = text.index("```powershell", start)
    end = text.index("```", fence + 1)
    return text[fence:end]


def test_readme_quick_start_has_the_8gb_flags():
    """README 的快速开始就是主路径，不能少救星组。"""
    block = _quick_start_block()
    assert "main.py" in block
    for flag in TRIO:
        assert flag in block, f"README 快速开始缺少 {flag}"
    assert "--reserve-vram 1.5" in block


def test_powershell_scripts_launch_with_the_trio():
    pipeline = (ROOT / "scripts" / "run_pipeline.ps1").read_text(encoding="utf-8")
    for flag in TRIO:
        assert flag in pipeline, f"run_pipeline.ps1 缺少 {flag}"

    setup = (ROOT / "scripts" / "setup_comfyui.ps1").read_text(encoding="utf-8")
    for flag in TRIO:
        assert flag in setup, f"setup_comfyui.ps1 缺少 {flag}"


def test_settings_read_env_at_instantiation(monkeypatch, tmp_path: Path):
    """环境变量必须**每次实例化**时读，不是 import 时读死。"""
    monkeypatch.setenv("H3_WORK_DIR", str(tmp_path / "first"))
    assert Settings().work_dir == tmp_path / "first"

    monkeypatch.setenv("H3_WORK_DIR", str(tmp_path / "second"))
    assert Settings().work_dir == tmp_path / "second"


def test_settings_default_ref_max_side_from_env(monkeypatch):
    monkeypatch.setenv("H3_REF_MAX_SIDE", "1536")
    assert Settings().ref_max_side == 1536
