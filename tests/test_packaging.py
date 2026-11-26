"""打包与 CI 约定的测试。

这些不是「跑通逻辑」，而是防住「发布/CI 配置悄悄退化」：
extras 少一个依赖、LICENSE 丢了、打包冒烟被删掉，本地测试都应该先叫。
"""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_optional_dependencies_are_declared():
    extras = _pyproject()["project"]["optional-dependencies"]
    assert {"dev", "web", "qa"} <= set(extras)

    web = " ".join(extras["web"])
    for package in ("fastapi", "uvicorn", "python-multipart"):
        assert package in web, f"web extras 缺少 {package}"

    qa = " ".join(extras["qa"])
    assert "numpy" in qa and "Pillow" in qa

    dev = " ".join(extras["dev"])
    for package in ("pytest", "pytest-cov", "ruff", "build", "httpx"):
        assert package in dev, f"dev extras 缺少 {package}"


def test_license_file_exists_and_is_mit():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in text
    assert "THE SOFTWARE IS PROVIDED" in text


def test_packages_are_discovered_not_hand_listed():
    tool = _pyproject()["tool"]["setuptools"]
    assert tool["packages"]["find"]["include"] == ["h3*"]
    assert tool["license-files"] == ["LICENSE"]


def test_both_entry_points_share_one_main():
    """`backlot` 是产品名，`h3` 是兼容别名——两个 console script 必须同源。

    拆成两个实现是这类改名里最容易埋的雷：`backlot` 能用、旧脚本悄悄坏掉。
    """
    scripts = _pyproject()["project"]["scripts"]
    assert scripts["backlot"] == "h3.cli:main"
    assert scripts["h3"] == "h3.cli:main"


def test_ci_smokes_both_entry_points():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "backlot.exe --version" in workflow
    assert "h3.exe --version" in workflow


def test_pytest_timeout_is_configured():
    """ffmpeg 子进程卡住时，CI 不该跟着挂死。"""
    ini = _pyproject()["tool"]["pytest"]["ini_options"]
    assert ini["timeout"] == 300


def test_ci_runs_coverage_and_packaging_smoke():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "--cov=h3" in workflow
    assert "python -m build --wheel" in workflow
    assert "h3.exe --version" in workflow
    assert 'pip install -e ".[dev]"' in workflow
