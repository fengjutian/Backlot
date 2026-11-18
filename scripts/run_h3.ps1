<#
.SYNOPSIS
    h3 命令行工具的 PowerShell 包装器（解决 Windows 控制台中文乱码）。

.DESCRIPTION
    直接跑 `python -m h3` 在部分 Windows 终端下会出现中文乱码：
    Python 输出 UTF-8，而 PowerShell 的原生进程输出解码用的是
    [Console]::OutputEncoding（默认 GB2312）。这个脚本把它强制成 UTF-8。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\run_h3.ps1 doctor
    powershell -ExecutionPolicy Bypass -File scripts\run_h3.ps1 gen shots
    powershell -ExecutionPolicy Bypass -File scripts\run_h3.ps1 assemble
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Args
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
try { $OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
$env:PYTHONIOENCODING = "utf-8"

$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & python -m h3 @Args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
