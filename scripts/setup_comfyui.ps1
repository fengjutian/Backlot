<#
.SYNOPSIS
    安装 MiniMax H3 所需的 ComfyUI 环境。

.DESCRIPTION
    做的事：
      1. 校验 Python 版本（3.11+）
      2. git clone ComfyUI 并 checkout 指定版本（默认 v0.45.0）
      3. 建虚拟环境；默认复用系统已装的 torch（省 2.5GB 磁盘）
      4. 装 ComfyUI 依赖
      5. 建模型目录；若给了 -ModelsRoot 则建目录联接（junction）把大模型放到别的盘

.EXAMPLE
    # 常规安装，模型放在 D 盘
    powershell -ExecutionPolicy Bypass -File scripts\setup_comfyui.ps1 `
        -ComfyRoot C:\ComfyUI -ModelsRoot D:\ComfyUI-models

.EXAMPLE
    # 独立装 torch（不复用系统环境）
    powershell -ExecutionPolicy Bypass -File scripts\setup_comfyui.ps1 `
        -ComfyRoot D:\ComfyUI -ReuseSystemTorch:$false
#>
[CmdletBinding()]
param(
    [string]$ComfyRoot = "C:\ComfyUI",
    [string]$ModelsRoot = "",
    [string]$Python = "python",
    [string]$Version = "v0.45.0",
    [switch]$ReuseSystemTorch,
    [string]$TorchIndex = "https://download.pytorch.org/whl/cu124",
    [switch]$SkipRequirements
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function Step($msg) { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }

# ---------------------------------------------------------------------------
Step "1/6 检查 Python"
$ver = & $Python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($LASTEXITCODE -ne 0) { throw "找不到 Python：$Python" }
Write-Host "Python $ver"
$parts = $ver.Split('.')
if ([int]$parts[0] -lt 3 -or ([int]$parts[0] -eq 3 -and [int]$parts[1] -lt 11)) {
    throw "Python 版本过低（$ver），ComfyUI 需要 3.11 及以上。"
}

# ---------------------------------------------------------------------------
Step "2/6 准备 ComfyUI 源码"
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "找不到 git。请先安装 Git for Windows：winget install --id Git.Git -e"
}
if (Test-Path (Join-Path $ComfyRoot ".git")) {
    Write-Host "已存在克隆，更新到 $Version ..."
    git -C $ComfyRoot fetch --tags
    git -C $ComfyRoot checkout $Version
} else {
    Write-Host "克隆 ComfyUI 到 $ComfyRoot ..."
    New-Item -ItemType Directory -Force -Path (Split-Path $ComfyRoot -Parent) | Out-Null
    git clone https://github.com/Comfy-Org/ComfyUI.git $ComfyRoot
    git -C $ComfyRoot checkout $Version
}
$actualVersion = git -C $ComfyRoot describe --tags --abbrev=0 2>$null
Write-Host "当前版本: $actualVersion"

# ---------------------------------------------------------------------------
Step "3/6 建虚拟环境"
$Venv = Join-Path $ComfyRoot "venv"
$VenvPy = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    if ($ReuseSystemTorch) {
        Write-Host "复用系统 torch（--system-site-packages）"
        & $Python -m venv --system-site-packages $Venv
    } else {
        & $Python -m venv $Venv
    }
} else {
    Write-Host "虚拟环境已存在"
}

# ---------------------------------------------------------------------------
Step "4/6 安装 PyTorch"
$torchCheck = & $VenvPy -c "import torch,sys; print(torch.__version__)" 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Host "torch 已就绪: $torchCheck"
} else {
    Write-Host "安装 torch ($TorchIndex) ..."
    & $VenvPy -m pip install --upgrade pip
    & $VenvPy -m pip install torch torchvision torchaudio --index-url $TorchIndex
}

# ---------------------------------------------------------------------------
Step "5/6 安装 ComfyUI 依赖"
if (-not $SkipRequirements) {
    # 注意：国内镜像（清华等）上 comfyui-workflow-templates-media-* 系列往往只有
    # 要求 Python <3.12 的旧版，在 3.12 上会解析失败：
    #   "Could not find a version that satisfies the requirement
    #    comfyui-workflow-templates-media-assets-02==0.1.30 (from versions: none)"
    # 所以额外挂官方 PyPI 作为备用索引，让 pip 能取到新版。
    & $VenvPy -m pip install -r (Join-Path $ComfyRoot "requirements.txt") `
        --extra-index-url https://pypi.org/simple
    if ($LASTEXITCODE -ne 0) {
        Write-Host "带备用索引安装失败，改用纯官方 PyPI 重试 ..." -ForegroundColor Yellow
        & $VenvPy -m pip install -r (Join-Path $ComfyRoot "requirements.txt") `
            --index-url https://pypi.org/simple
    }
    if ($LASTEXITCODE -ne 0) { throw "ComfyUI 依赖安装失败。" }
}

# ---------------------------------------------------------------------------
Step "6/6 建模型目录"
$models = Join-Path $ComfyRoot "models"
# $modelsBase 指向「真正存数据的那一侧」。
# 必须直接对目标侧建子目录：对着 junction 路径做 New-Item -Directory -Force
# 会把 junction 悄悄替换成普通目录（实测踩过），联接就废了。
$modelsBase = $models
if ($ModelsRoot) {
    $resolved = [System.IO.Path]::GetFullPath($ModelsRoot)
    if (-not (Test-Path $resolved)) {
        New-Item -ItemType Directory -Force -Path $resolved | Out-Null
    }
    if (Test-Path $models) {
        $item = Get-Item $models -Force
        if ($item.LinkType -eq "Junction") {
            Write-Host "models 已经是目录联接，跳过"
            $modelsBase = $resolved
        } else {
            Write-Host "models 已存在且不是联接，保持原样。" -ForegroundColor Yellow
            $modelsBase = $models
        }
    } else {
        Write-Host "创建联接: $models -> $resolved"
        New-Item -ItemType Junction -Path $models -Target $resolved -ErrorAction Stop | Out-Null
        $modelsBase = $resolved
    }
} else {
    New-Item -ItemType Directory -Force -Path $models | Out-Null
    $modelsBase = $models
}
foreach ($sub in @("text_encoders", "diffusion_models", "vae", "loras", "embeddings")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $modelsBase $sub) | Out-Null
}
foreach ($sub in @("input", "output")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $ComfyRoot $sub) | Out-Null
}
# 建完立刻自检：确认联接真的还在（否则模型会静默落到系统盘）
if ($ModelsRoot) {
    $check = Get-Item $models -Force
    if ($check.LinkType -ne "Junction") {
        Write-Warning "警告：$models 不是目录联接，模型可能写错盘。请检查。"
    } else {
        Write-Host "联接自检通过: $models -> $((Get-Item $models -Force).Target)"
    }
}

# ---------------------------------------------------------------------------
$free = (Get-PSDrive -Name ((Get-Item $ComfyRoot).PSDrive.Name)).Free / 1GB
Write-Host ""
Write-Host "=== 安装完成 ===" -ForegroundColor Green
Write-Host "ComfyUI : $ComfyRoot"
Write-Host "Python  : $VenvPy"
Write-Host "剩余空间: {0:N1} GiB" -f $free
Write-Host ""
Write-Host "下一步：" -ForegroundColor White
Write-Host "  1) 下载模型（约 45.84 GiB）："
Write-Host "     powershell -ExecutionPolicy Bypass -File scripts\download_models.ps1 -ComfyRoot `"$ComfyRoot`""
Write-Host "  2) 启动 ComfyUI（8GB 卡救星组三个标志缺一不可，见 docs/04 §5.5）："
Write-Host "     & `"$VenvPy`" `"$ComfyRoot\main.py`" --preview-method none --use-split-cross-attention --reserve-vram 1.5 --disable-metadata --disable-smart-memory --fast-disk --disable-pinned-memory"
Write-Host "  3) 体检："
Write-Host "     python -m h3 doctor --comfy-root `"$ComfyRoot`""
exit 0
