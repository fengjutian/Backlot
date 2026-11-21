<#
.SYNOPSIS
    一键流水线：起 ComfyUI -> 跑完整条链路 -> 关 ComfyUI。

.DESCRIPTION
    16GB 内存的机器上，生图阶段和视频阶段**必须分开跑**（中间重启 ComfyUI），
    否则两个大模型会同时占用内存/页面文件导致闪退。
    本脚本用 -Stage 参数把这两个阶段隔开。

.EXAMPLE
    # 阶段一：资产 + 分镜
    powershell -ExecutionPolicy Bypass -File scripts\run_pipeline.ps1 -Stage images

.EXAMPLE
    # 阶段二：视频 + 合成
    powershell -ExecutionPolicy Bypass -File scripts\run_pipeline.ps1 -Stage video
#>
[CmdletBinding()]
param(
    [ValidateSet("images", "video", "all")]
    [string]$Stage = "all",
    [string]$ComfyRoot = "C:\ComfyUI",
    [string]$Server = "http://127.0.0.1:8188",
    [string]$Python = "",
    [string]$WorkDir = "",
    [double]$ReserveVram = 1.5,
    [switch]$KeepComfy,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
$env:PYTHONIOENCODING = "utf-8"

$root = Split-Path $PSScriptRoot -Parent
if (-not $Python) {
    $candidate = Join-Path $ComfyRoot "venv\Scripts\python.exe"
    $Python = if (Test-Path $candidate) { $candidate } else { "python" }
}
if (-not $WorkDir) { $WorkDir = Join-Path $root "work" }

$comfyPy = Join-Path $ComfyRoot "main.py"
if (-not (Test-Path $comfyPy)) { throw "找不到 $comfyPy，先跑 scripts\setup_comfyui.ps1" }

$proc = $null

function Start-Comfy {
    Write-Host "启动 ComfyUI ..." -ForegroundColor Cyan
    $args = @(
        $comfyPy,
        "--preview-method", "none",
        "--use-split-cross-attention",
        "--reserve-vram", $ReserveVram,
        "--disable-metadata",
        # 8GB 卡救星组：三者必须一起用（见 docs/04 §5.5）。
        # 少一个都会在生图阶段 OOM 或把 16GB 内存榨干。
        "--disable-smart-memory",
        "--fast-disk",
        "--disable-pinned-memory"
    )
    $script:proc = Start-Process -FilePath $Python -ArgumentList $args `
        -WorkingDirectory $ComfyRoot -PassThru -WindowStyle Minimized `
        -RedirectStandardOutput (Join-Path $WorkDir "comfyui.out.log") `
        -RedirectStandardError (Join-Path $WorkDir "comfyui.err.log")
    Write-Host ("PID = {0}" -f $script:proc.Id)
}

function Wait-Comfy {
    param([int]$TimeoutSec = 180)
    Write-Host "等待 ComfyUI 就绪 ..."
    for ($i = 0; $i -lt $TimeoutSec; $i++) {
        try {
            $r = Invoke-RestMethod -Uri "$Server/system_stats" -TimeoutSec 5
            $ver = $r.system.comfyui_version
            $dev = $r.devices | Select-Object -First 1
            Write-Host ("就绪：版本 {0}，GPU {1}" -f $ver, $dev.name) -ForegroundColor Green
            return $true
        } catch { Start-Sleep -Seconds 2 }
    }
    Write-Host "等待超时。" -ForegroundColor Red
    return $false
}

function Stop-Comfy {
    if ($script:proc -and -not $script:proc.HasExited) {
        Write-Host "关闭 ComfyUI ..."
        try { Invoke-RestMethod -Uri "$Server/interrupt" -Method Post -TimeoutSec 5 | Out-Null } catch { }
        Start-Sleep -Seconds 3
        if (-not $script:proc.HasExited) { $script:proc.Kill() }
    }
}

function Invoke-H3 {
    param([string[]]$H3Args)
    Write-Host ("python -m h3 " + ($H3Args -join " ")) -ForegroundColor White
    Push-Location $root
    try {
        & python -m h3 @H3Args
        return $LASTEXITCODE
    } finally { Pop-Location }
}

try {
    switch ($Stage) {
        "images" {
            Start-Comfy
            if (-not (Wait-Comfy)) { throw "ComfyUI 未就绪" }
            $code = Invoke-H3 @("gen", "assets")
            if ($code -ne 0) { throw "资产阶段失败" }
            $code = Invoke-H3 @("gen", "shots")
            if ($code -ne 0) { throw "分镜阶段失败" }
            Invoke-H3 @("contact") | Out-Null
            Write-Host "阶段一完成。请**重启 ComfyUI** 后再跑 -Stage video。" -ForegroundColor Yellow
        }
        "video" {
            Start-Comfy
            if (-not (Wait-Comfy)) { throw "ComfyUI 未就绪" }
            $code = Invoke-H3 @("gen", "video")
            if ($code -ne 0) { throw "视频阶段失败" }
            $code = Invoke-H3 @("assemble")
            if ($code -ne 0) { throw "合成阶段失败" }
            Write-Host "阶段二完成，成片在 $WorkDir\film" -ForegroundColor Green
        }
        "all" {
            Start-Comfy
            if (-not (Wait-Comfy)) { throw "ComfyUI 未就绪" }
            $code = Invoke-H3 @("all")
            if ($code -ne 0) { throw "流水线失败" }
        }
    }
} finally {
    if (-not $KeepComfy) { Stop-Comfy }
}
exit 0
