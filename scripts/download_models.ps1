<#
.SYNOPSIS
    下载 MiniMax H3 / H3-Image 全链路所需的模型文件。

.DESCRIPTION
    自动在 ModelScope 与 HuggingFace 之间挑源（国内优先 ModelScope），
    使用 curl 断点续传，逐个校验 sha256。
    **校验不通过的文件会被删除**，绝不会被安装到 ComfyUI 里。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\download_models.ps1 -ComfyRoot D:\ComfyUI

.EXAMPLE
    # 只下第 4 个文件（视频主模型），并且跳过校验（不建议）
    powershell -ExecutionPolicy Bypass -File scripts\download_models.ps1 -Only 4 -SkipVerify
#>
[CmdletBinding()]
param(
    [string]$ComfyRoot = "C:\ComfyUI",
    [ValidateSet("auto", "modelscope", "huggingface")]
    [string]$Source = "auto",
    [switch]$SkipVerify,
    [string]$Only = "",
    [int]$MaxRetries = 3,
    [switch]$WhatIfOnly,
    [switch]$IncludeOptional
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# ---------------------------------------------------------------------------
# 模型清单（体积与 sha256 于 2026-11-18 从 HF 与 ModelScope 双源核对）
# ---------------------------------------------------------------------------
$Models = @(
    [PSCustomObject]@{
        Id = 1; Key = "text_encoder"
        Purpose = "图+视频共用文本编码器 Qwen3-VL-32B (NVFP4)"
        Subdir = "text_encoders"
        File = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
        Size = 15687142551
        Sha256 = "35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6"
        MsRepo = "Comfy-Org/MiniMax-H3"
        MsPath = "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
        HfRepo = "Comfy-Org/MiniMax-H3"
        HfPath = "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
    },
    [PSCustomObject]@{
        Id = 2; Key = "image_unet"
        Purpose = "生图主模型 (W4A8)"
        Subdir = "diffusion_models"
        File = "minimax_h3_image_pruned_w4a8.safetensors"
        Size = 12549794530
        Sha256 = "517cc19b85348386f4df7c806dce80d839d0899e7cdaa3e1dbb09de964381dbb"
        MsRepo = "Comfy-Org/MiniMax-H3-Image"
        MsPath = "diffusion_models/minimax_h3_image_pruned_w4a8.safetensors"
        HfRepo = "Comfy-Org/MiniMax-H3-Image"
        HfPath = "diffusion_models/minimax_h3_image_pruned_w4a8.safetensors"
    },
    [PSCustomObject]@{
        Id = 3; Key = "image_vae"
        Purpose = "生图解码器 (24 通道图像 VAE)"
        Subdir = "vae"
        File = "minimax_h3_image_vae_fp16.safetensors"
        Size = 1168505312
        Sha256 = "d80e9c2e5cfc9844869961ff5a58c9a9e52182df6bfb30b26018dd7f348721af"
        MsRepo = "Comfy-Org/MiniMax-H3-Image"
        MsPath = "vae/minimax_h3_image_vae_fp16.safetensors"
        HfRepo = "Comfy-Org/MiniMax-H3-Image"
        HfPath = "vae/minimax_h3_image_vae_fp16.safetensors"
    },
    [PSCustomObject]@{
        Id = 4; Key = "video_unet"
        Purpose = "视频主模型 (官方 w6a8 量化)  [Comfy-Org 官方发布]"
        Subdir = "diffusion_models"
        File = "minimax_h3_fl2va_pruned_w6a8.safetensors"
        Size = 15983746636
        Sha256 = "ac746a2e41628ab25afd44d2b22a7fab8d7e66cd07a01bf89ed9d74b0d3f0c35"
        MsRepo = "Comfy-Org/MiniMax-H3"
        MsPath = "diffusion_models/minimax_h3_fl2va_pruned_w6a8.safetensors"
        HfRepo = "Comfy-Org/MiniMax-H3"
        HfPath = "diffusion_models/minimax_h3_fl2va_pruned_w6a8.safetensors"
    },
    [PSCustomObject]@{
        Id = 5; Key = "video_lora"
        Purpose = "8 步 Turbo LoRA (视频主模型 20 步 -> 8 步)"
        Subdir = "loras"
        File = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"
        Size = 1956193000
        Sha256 = "2339acdf19bfe123f46b971ea35d367a84adb85de43627e1eceafa5a5b2b111e"
        MsRepo = "Comfy-Org/MiniMax-H3"
        MsPath = "loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"
        HfRepo = "Comfy-Org/MiniMax-H3"
        HfPath = "loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors"
    },
    [PSCustomObject]@{
        Id = 8; Key = "video_lora_turbo_v4"
        Purpose = "larryvrh Turbo LoRA v4-600 (作者现役推荐; 带 adaln 时间条件更新; 需 MiniMaxH3TurboLoRA 节点)"
        Subdir = "loras"
        File = "minimax_h3_turbo_v4_step600_ema.safetensors"
        Size = 779849816
        Sha256 = "5f3a626cd72c93a8b9318d6760c510bc5092d2ab13aaba1f932c5bab07a416d3"
        MsRepo = "larryvrh/MiniMax-H3-Turbo-Lora"
        MsPath = "minimax_h3_turbo_v4_step600_ema.safetensors"
        HfRepo = "larryvrh/MiniMax-H3-Turbo-Lora"
        HfPath = "minimax_h3_turbo_v4_step600_ema.safetensors"
        Optional = $true
    },
    [PSCustomObject]@{
        Id = 9; Key = "video_lora_turbo_v1_850"
        Purpose = "larryvrh Turbo LoRA v1-850 (旧线; 高步数+strength 1.0 会过锐; 需 MiniMaxH3TurboLoRA 节点)"
        Subdir = "loras"
        File = "minimax_h3_turbo_4step_ema_ckpt850.safetensors"
        Size = 779849816
        Sha256 = "5a6eeba171cf183020a4ad48774bb2968f29f8168afd6ec17a04987f3528b4ea"
        MsRepo = "larryvrh/MiniMax-H3-Turbo-Lora"
        MsPath = "minimax_h3_turbo_4step_ema_ckpt850.safetensors"
        HfRepo = "larryvrh/MiniMax-H3-Turbo-Lora"
        HfPath = "minimax_h3_turbo_4step_ema_ckpt850.safetensors"
        Optional = $true
    },
    [PSCustomObject]@{
        Id = 6; Key = "video_vae"
        Purpose = "视频解码器 (视频+音频 latent VAE)"
        Subdir = "vae"
        File = "minimax_h3_video_vae_int8_convrot.safetensors"
        Size = 2811065184
        Sha256 = "52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e"
        MsRepo = "Comfy-Org/MiniMax-H3"
        MsPath = "vae/minimax_h3_video_vae_int8_convrot.safetensors"
        HfRepo = "Comfy-Org/MiniMax-H3"
        HfPath = "vae/minimax_h3_video_vae_int8_convrot.safetensors"
    },
    [PSCustomObject]@{
        Id = 7; Key = "audio_vae"
        Purpose = "音频解码器"
        Subdir = "vae"
        File = "minimax_h3_audio_vae_fp32.safetensors"
        Size = 605254808
        Sha256 = "8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48"
        MsRepo = "Comfy-Org/MiniMax-H3"
        MsPath = "vae/minimax_h3_audio_vae_fp32.safetensors"
        HfRepo = "Comfy-Org/MiniMax-H3"
        HfPath = "vae/minimax_h3_audio_vae_fp32.safetensors"
    }
)

# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
function Get-Curl {
    $c = Get-Command curl.exe -ErrorAction SilentlyContinue
    if (-not $c) { throw "找不到 curl.exe。Windows 10 1803+ 自带，请检查系统版本。" }
    return $c.Source
}

function Get-UrlFor {
    param($Model, [string]$Which)
    switch ($Which) {
        "modelscope" {
            if (-not $Model.MsRepo) { return $null }
            return "https://modelscope.cn/models/$($Model.MsRepo)/resolve/master/$($Model.MsPath)"
        }
        "huggingface" {
            if (-not $Model.HfRepo) { return $null }
            return "https://huggingface.co/$($Model.HfRepo)/resolve/main/$($Model.HfPath)"
        }
        "hf-mirror" {
            if (-not $Model.HfRepo) { return $null }
            return "https://hf-mirror.com/$($Model.HfRepo)/resolve/main/$($Model.HfPath)"
        }
    }
    return $null
}

function Test-Model {
    param([string]$Path, $Model)
    if (-not (Test-Path $Path)) { return $false }
    $actual = (Get-Item $Path).Length
    if ($actual -ne $Model.Size) {
        Write-Host ("    大小不符：{0} != {1}" -f $actual, $Model.Size) -ForegroundColor Yellow
        return $false
    }
    if (-not $SkipVerify) {
        Write-Host "    校验 sha256 ..."
        $hash = (Get-FileHash -Path $Path -Algorithm SHA256).Hash.ToLower()
        if ($hash -ne $Model.Sha256) {
            Write-Host ("    sha256 不匹配！期望 {0}，实际 {1}" -f $Model.Sha256, $hash) -ForegroundColor Red
            return $false
        }
    }
    return $true
}

function Invoke-Download {
    param([string]$Url, [string]$Dest, [int]$Retries = 3)
    $curl = Get-Curl
    for ($i = 1; $i -le $Retries; $i++) {
        Write-Host ("    尝试 {0}/{1}: {2}" -f $i, $Retries, $Url)
        & $curl -L -C - --fail --retry 3 --retry-delay 5 --connect-timeout 30 `
            --speed-limit 10240 --speed-time 120 -o $Dest $Url
        if ($LASTEXITCODE -eq 0) { return $true }
        Write-Host ("    curl 退出码 {0}" -f $LASTEXITCODE) -ForegroundColor Yellow
        Start-Sleep -Seconds 5
    }
    return $false
}

# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
$modelsRoot = Join-Path $ComfyRoot "models"
foreach ($m in $Models) {
    $dir = Join-Path $modelsRoot $m.Subdir
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
}

Write-Host ""
Write-Host "=== MiniMax H3 模型下载 ===" -ForegroundColor Cyan
Write-Host ("目标目录: {0}" -f $modelsRoot)
Write-Host ("总大小  : {0:N2} GiB" -f (($Models | Measure-Object -Property Size -Sum).Sum / 1GB))
Write-Host ("下载源  : {0}" -f $Source)
Write-Host ""

$selected = $Models
if ($Only) {
    $ids = $Only.Split(",") | ForEach-Object { [int]$_.Trim() }
    $selected = $Models | Where-Object { $ids -contains $_.Id }
} elseif (-not $IncludeOptional) {
    # Optional 的条目（目前是 larryvrh 那两套 Turbo LoRA）默认不拉：
    # 它们是 Comfy-Org 官方 8 步 LoRA 的**替代品**，不是必需品，
    # 默认全下会让首次部署凭空多 1.46 GiB。要拉就 -Only 8,9 或 -IncludeOptional。
    $selected = $Models | Where-Object { $_.Optional -ne $true }
}

$failed = @()
foreach ($m in $selected) {
    $dest = Join-Path (Join-Path $modelsRoot $m.Subdir) $m.File
    Write-Host ("[{0}] {1}" -f $m.Id, $m.Purpose) -ForegroundColor White
    Write-Host ("    {0}" -f $m.File)

    if (Test-Model -Path $dest -Model $m) {
        Write-Host "    已就绪，跳过。" -ForegroundColor DarkGreen
        continue
    }
    if ($WhatIfOnly) {
        foreach ($s in @("modelscope", "huggingface", "hf-mirror")) {
            $u = Get-UrlFor -Model $m -Which $s
            if ($u) { Write-Host ("    计划下载 [{0}] {1}" -f $s, $u) }
        }
        continue
    }

    # 源优先级
    $order = switch ($Source) {
        "modelscope"  { @("modelscope", "huggingface", "hf-mirror") }
        "huggingface" { @("huggingface", "hf-mirror", "modelscope") }
        default       { @("modelscope", "huggingface", "hf-mirror") }
    }

    $ok = $false
    foreach ($s in $order) {
        $url = Get-UrlFor -Model $m -Which $s
        if (-not $url) { continue }
        if (Invoke-Download -Url $url -Dest $dest -Retries $MaxRetries) {
            if (Test-Model -Path $dest -Model $m) {
                Write-Host "    完成。" -ForegroundColor Green
                $ok = $true
                break
            }
            Write-Host "    校验失败，删除文件并换下一个源。" -ForegroundColor Red
            if (Test-Path $dest) { Remove-Item -Force $dest }
        }
    }
    if (-not $ok) { $failed += $m.File }
    Write-Host ""
}

if ($failed.Count -gt 0) {
    Write-Host "=== 以下文件下载失败 ===" -ForegroundColor Red
    $failed | ForEach-Object { Write-Host "  $_" }
    exit 1
}
Write-Host "全部模型就绪。" -ForegroundColor Green
exit 0
