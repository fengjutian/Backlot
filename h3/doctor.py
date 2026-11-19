"""环境体检：一次把「能不能跑、跑不动会卡在哪」查清楚。

检查项分三档：

* ``OK``   —— 满足要求
* ``WARN`` —— 能跑但有风险，附上具体建议
* ``FAIL`` —— 阻塞，必须先解决

设计成**先跑体检再下载模型**。46 GB 的模型下错地方比装错版本更费时间。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .config import MODELS, MODELS_OFFICIAL_VIDEO, TOTAL_MODEL_BYTES, GIB, Settings

OK = "OK"
WARN = "WARN"
FAIL = "FAIL"


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""
    advice: str = ""


@dataclass
class DoctorReport:
    checks: list[Check] = field(default_factory=list)

    def add(self, name: str, status: str, detail: str = "", advice: str = "") -> None:
        self.checks.append(Check(name, status, detail, advice))

    @property
    def failures(self) -> list[Check]:
        return [c for c in self.checks if c.status == FAIL]

    @property
    def warnings(self) -> list[Check]:
        return [c for c in self.checks if c.status == WARN]

    @property
    def ok(self) -> bool:
        return not self.failures

    def render(self) -> str:
        icons = {OK: "[ OK ]", WARN: "[WARN]", FAIL: "[FAIL]"}
        lines = []
        for check in self.checks:
            lines.append(f"{icons[check.status]} {check.name:<22} {check.detail}")
            if check.status != OK and check.advice:
                lines.append(f"         -> {check.advice}")
        lines.append("")
        lines.append(
            f"结论：{len(self.failures)} 项阻塞，{len(self.warnings)} 项提醒。"
            + ("可以开跑。" if self.ok else "先处理阻塞项。")
        )
        return "\n".join(lines)


# --------------------------------------------------------------------------
# 各项检查
# --------------------------------------------------------------------------


def check_python(report: DoctorReport) -> None:
    version = sys.version_info
    text = f"{version.major}.{version.minor}.{version.micro}"
    if (version.major, version.minor) < (3, 11):
        report.add(
            "Python 版本", FAIL, text,
            "ComfyUI 需要 Python 3.11 及以上。建议用 3.12。",
        )
    else:
        report.add("Python 版本", OK, text)


def check_comfyui(report: DoctorReport, settings: Settings) -> None:
    root = settings.comfy_root
    if not root.is_dir():
        report.add(
            "ComfyUI 目录", FAIL, f"{root} 不存在",
            f"用 scripts\\setup_comfyui.ps1 -ComfyRoot {root} 安装，"
            "或手动克隆 https://github.com/Comfy-Org/ComfyUI",
        )
        return

    version = ""
    for candidate in ("comfyui_version.py", "pyproject.toml"):
        path = root / candidate
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', text)
        if match:
            version = match.group(1)
            break
        match = re.search(r'^version\s*=\s*["\']([^"\']+)["\']', text, re.M)
        if match:
            version = match.group(1)
            break

    if not version:
        report.add(
            "ComfyUI 版本", WARN, f"{root} 存在但读不到版本号",
            "手动确认版本 ≥ 0.45.0：网页右下角齿轮 → About",
        )
        return

    try:
        major, minor = (int(x) for x in version.split(".")[:2])
    except ValueError:
        report.add("ComfyUI 版本", WARN, f"版本号格式异常: {version}")
        return

    if (major, minor) < (0, 45):
        report.add(
            "ComfyUI 版本", FAIL, f"{version}（要求 ≥ 0.45.0）",
            "0.45.0 才包含 MiniMax-H3-Image 支持（PR #17655）与 24 通道图像 VAE。"
            "升级：git -C <root> fetch --tags && git -C <root> checkout v0.45.0",
        )
    else:
        report.add("ComfyUI 版本", OK, version)


def check_models(report: DoctorReport, settings: Settings) -> None:
    missing: list[str] = []
    wrong_size: list[str] = []
    ok_count = 0

    for model in MODELS:
        path = settings.model_path(model)
        if not path.is_file():
            missing.append(model.rel_path)
            continue
        actual = path.stat().st_size
        if actual != model.size_bytes:
            wrong_size.append(f"{model.rel_path}（{actual} != {model.size_bytes}）")
            continue
        ok_count += 1

    if missing or wrong_size:
        detail = []
        if missing:
            detail.append(f"缺 {len(missing)} 个: " + ", ".join(missing))
        if wrong_size:
            detail.append(f"大小不符 {len(wrong_size)} 个")
        report.add(
            "模型文件", FAIL, "；".join(detail),
            "powershell -ExecutionPolicy Bypass -File scripts\\download_models.ps1 "
            f"-ComfyRoot {settings.comfy_root}",
        )
    else:
        report.add(
            "模型文件", OK,
            f"{ok_count}/{len(MODELS)} 个齐全（合计 {TOTAL_MODEL_BYTES / GIB:.2f} GiB）",
        )

    # 可选模型
    optional_missing = [
        m.rel_path for m in MODELS_OFFICIAL_VIDEO
        if not settings.model_path(m).is_file()
    ]
    if optional_missing:
        report.add(
            "可选备选模型", OK,
            "未安装：" + "、".join(m.key for m in MODELS_OFFICIAL_VIDEO
                                  if not settings.model_path(m).is_file()),
            "可选：int8 量化主模型（精度更高但大 4.6 GiB）、"
            "4 步 Turbo LoRA、社区 4 步蒸馏权重（无 ModelScope 镜像，下载极慢）。"
            "默认路线不需要它们。",
        )
    else:
        report.add("可选备选模型", OK, "已安装")


def _nearest_existing(path: Path) -> Path:
    """返回 ``path`` 最近的、真实存在的祖先目录。

    目录还没建的时候，``shutil.disk_usage`` 会直接抛错。
    往上找到第一个存在的目录，就能测到**目标盘**的剩余空间，
    而不是稀里糊涂落到家目录所在的盘上。
    """
    current = path.resolve() if path.is_absolute() else Path(path).absolute()
    for candidate in [current, *current.parents]:
        if candidate.exists():
            return candidate
    return Path.home()


def check_disk(report: DoctorReport, settings: Settings) -> None:
    """检查磁盘空间。

    **模型盘和产物盘是两回事**：本项目 ``C:\\ComfyUI\\models`` 是指向 D: 的 junction，
    但产物（``work/``、成片）写在 C:。所以分开看：

    * 模型盘：只在「还有模型没下齐」时才要求空间
    * 产物盘：模型下齐后只需要给产物留地方
    """
    root = settings.models_root
    probe = _nearest_existing(root)
    try:
        usage = shutil.disk_usage(probe)
    except OSError as exc:
        report.add("磁盘空间", WARN, f"读取失败: {exc}")
        return

    free_gib = usage.free / GIB

    # 分两种情况：
    # * 模型还没下齐 -> 需要「还要下的部分 + 运行环境 + 产物」的空间
    # * 模型已就位   -> 只需要给产物留空间（模型已经占掉了大头）
    missing_bytes = 0
    for model in MODELS:
        path = settings.model_path(model)
        if not path.is_file() or path.stat().st_size != model.size_bytes:
            missing_bytes += model.size_bytes

    if missing_bytes:
        need_gib = missing_bytes / GIB + 8
        detail = f"{probe} 剩余 {free_gib:.1f} GiB（还需 ≈{need_gib:.1f} GiB）"
        if free_gib < need_gib:
            report.add(
                "磁盘空间", FAIL, detail,
                "腾出空间，或把 models 目录指向另一个盘（见 docs/05 本机适配报告.md §2）。",
            )
        elif free_gib < need_gib * 1.3:
            report.add("磁盘空间", WARN, detail, "余量偏紧，跑之前建议再清几个 GB。")
        else:
            report.add("磁盘空间", OK, detail)
        return

    # 模型都齐了。产物写到 work/ 所在的盘，不一定是模型盘。
    work_probe = _nearest_existing(settings.work_dir)
    try:
        work_free = shutil.disk_usage(work_probe).free / GIB
    except OSError:
        work_free = free_gib

    need_gib = 5.0
    detail = (f"模型盘 {probe} 剩 {free_gib:.1f} GiB；"
              f"产物盘 {work_probe} 剩 {work_free:.1f} GiB（产物需 ≈{need_gib:.1f} GiB）")
    if work_free < 1.0:
        report.add(
            "磁盘空间", FAIL, detail,
            "产物空间不足。注意：删掉的大文件若进了回收站，同盘并不会释放空间，"
            "需要清空回收站。",
        )
    elif work_free < need_gib:
        report.add("磁盘空间", WARN, detail, "余量偏紧，够用但别再下大文件。")
    else:
        report.add("磁盘空间", OK, detail)


def check_memory(report: DoctorReport) -> None:
    total_gib = free_gib = None
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        total_gib = stat.ullTotalPhys / GIB
        free_gib = stat.ullAvailPhys / GIB
        page_gib = stat.ullTotalPageFile / GIB
    except Exception:  # noqa: BLE001 - 非 Windows 或权限问题，跳过即可
        pass

    if total_gib is None:
        report.add("内存", WARN, "读取失败")
        return

    detail = f"物理内存 {total_gib:.1f} GiB（可用 {free_gib:.1f} GiB）"
    if total_gib >= 31.5:
        report.add("内存", OK, detail)
        return

    advice = (
        "双模型交替加载时页面提交内存会冲到 45–51 GB，16 GB 物理内存必须靠页面文件顶。"
        "务必确认页面文件 ≥32 GB，并且**分两阶段跑**（出图跑完重启 ComfyUI，再跑视频）。"
    )
    if page_gib is not None and page_gib >= 40:
        report.add("内存", WARN, f"{detail}，页面文件 {page_gib:.1f} GiB", advice)
    elif page_gib is not None:
        report.add(
            "内存", WARN, f"{detail}，页面文件仅 {page_gib:.1f} GiB",
            advice + " 当前页面文件偏小，先调大（见 docs/01 部署指南.md §6）。",
        )
    else:
        report.add("内存", WARN, detail, advice)


def check_pagefile(report: DoctorReport) -> None:
    if sys.platform != "win32":
        return
    try:
        out = subprocess.run(
            [
                "powershell", "-NoProfile", "-Command",
                "Get-CimInstance Win32_PageFileUsage | "
                "Select-Object Name,AllocatedBaseSize | ConvertTo-Json -Compress",
            ],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", timeout=30,
        ).stdout.strip()
        if not out:
            raise ValueError("无输出")
        data = json.loads(out)
        if isinstance(data, dict):
            data = [data]
        total_mb = sum(int(item.get("AllocatedBaseSize") or 0) for item in data)
    except Exception:  # noqa: BLE001
        report.add("页面文件", WARN, "读取失败")
        return

    total_gib = total_mb / 1024
    detail = f"已分配 {total_gib:.1f} GiB"
    if total_gib >= 32:
        report.add("页面文件", OK, detail)
    else:
        report.add(
            "页面文件", FAIL, detail,
            "需要 ≥32 GB。wmic computersystem where name=\"%computername%\" "
            "set AutomaticManagedPagefile=\"False\" && "
            "wmic pagefileset where name=\"C:\\\\pagefile.sys\" "
            "set InitialSize=32768,MaximumSize=65536",
        )


def check_gpu(report: DoctorReport) -> None:
    smi = shutil.which("nvidia-smi")
    if not smi:
        report.add("GPU", WARN, "找不到 nvidia-smi", "确认 NVIDIA 驱动已安装且在 PATH。")
        return
    try:
        out = subprocess.run(
            [smi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", timeout=30,
        ).stdout.strip()
    except Exception:  # noqa: BLE001
        report.add("GPU", WARN, "nvidia-smi 调用失败")
        return

    if not out:
        report.add("GPU", WARN, "nvidia-smi 没有返回数据")
        return

    first = out.splitlines()[0]
    parts = [p.strip() for p in first.split(",")]
    name = parts[0]
    vram_mib = int(float(parts[1])) if len(parts) > 1 else 0
    detail = f"{name}，显存 {vram_mib / 1024:.1f} GiB"
    if vram_mib >= 7000:
        report.add("GPU", OK, detail)
    elif vram_mib >= 5500:
        report.add("GPU", WARN, detail, "显存偏小，建议把分镜分辨率降到 2048x1152。")
    else:
        report.add("GPU", FAIL, detail, "至少需要 8GB 显存。")


def check_ffmpeg(report: DoctorReport) -> None:
    """检查 ffmpeg。

    **不能只看 PATH**：ffmpeg 常常装在 ``C:\\ffmpeg\\`` 这种不在 PATH 的目录里，
    ``imageio-ffmpeg`` 还会在 wheel 里自带一份静态二进制。
    这里复用 :func:`h3.assemble.find_ffmpeg` 的定位逻辑，和合成阶段保持一致。

    **ffprobe 是可选的**：本机只装了 ffmpeg，没装 ffprobe。
    ``h3 assemble`` 会自动退回解析 ``ffmpeg -i`` 的输出，功能不受影响。
    """
    from . import assemble

    try:
        exe = assemble.find_ffmpeg()
    except assemble.FfmpegError as exc:
        report.add(
            "ffmpeg", FAIL, "未安装（合成阶段必需）",
            "winget install --id Gyan.FFmpeg -e --accept-package-agreements "
            "--accept-source-agreements，然后重开终端；"
            "或者 pip install imageio-ffmpeg（自带静态版）",
        )
        return

    try:
        out = subprocess.run(
            [exe, "-version"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", timeout=20,
        ).stdout.splitlines()
        version = out[0] if out else ""
    except Exception:  # noqa: BLE001
        version = ""

    probe = assemble.find_ffprobe()
    detail = version[:60]
    if not probe:
        detail += "（无 ffprobe，合成会自动退回解析 ffmpeg -i，不影响）"
    report.add("ffmpeg", OK, detail)


def check_dirs(report: DoctorReport, settings: Settings) -> None:
    try:
        settings.ensure_dirs()
        report.add("工作目录", OK, str(settings.work_dir))
    except OSError as exc:
        report.add("工作目录", FAIL, f"{settings.work_dir}: {exc}")


def check_server(report: DoctorReport, settings: Settings) -> None:
    from .client import ComfyClient, ComfyError

    client = ComfyClient(settings.server)
    try:
        stats = client.system_stats()
    except ComfyError as exc:
        report.add(
            "ComfyUI 服务", WARN, f"连不上 {settings.server}",
            "先启动 ComfyUI（python main.py --preview-method none "
            "--use-split-cross-attention --reserve-vram 1.5）",
        )
        return

    devices = stats.get("devices", [])
    comfy_version = stats.get("system", {}).get("comfyui_version", "")
    detail = f"{settings.server} 在线"
    if comfy_version:
        detail += f"，版本 {comfy_version}"
    if devices:
        dev = devices[0]
        detail += f"，GPU {dev.get('name', '?')} 显存 {dev.get('vram_total', 0) / GIB:.1f} GiB"
    report.add("ComfyUI 服务", OK, detail)

    # 节点是否齐备
    required_nodes = [
        "MiniMaxH3ImageConditioning",
        "MiniMaxH3ImageToVideo",
        "MiniMaxH3SigmaShift",
        "ModelAttentionBackend",
        "SaveVideo",
    ]
    missing = []
    for node in required_nodes:
        try:
            info = client.object_info(node)
        except ComfyError:
            missing.append(node)
            continue
        if not info or node not in info:
            missing.append(node)
    if missing:
        report.add(
            "H3 节点", FAIL, "缺少: " + ", ".join(missing),
            "ComfyUI 版本需 ≥ 0.45.0，或自定义节点未安装。",
        )
    else:
        report.add("H3 节点", OK, f"{len(required_nodes)} 个关键节点齐备")


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------


def run_doctor(settings: Settings, *, online: bool = True) -> DoctorReport:
    """执行全部体检项。"""
    report = DoctorReport()
    check_python(report)
    check_comfyui(report, settings)
    check_models(report, settings)
    check_disk(report, settings)
    check_memory(report)
    check_pagefile(report)
    check_gpu(report)
    check_ffmpeg(report)
    check_dirs(report, settings)
    if online:
        check_server(report, settings)
    else:
        report.add("ComfyUI 服务", OK, "已跳过（--no-online）")
    return report
