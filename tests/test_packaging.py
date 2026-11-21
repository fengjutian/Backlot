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
