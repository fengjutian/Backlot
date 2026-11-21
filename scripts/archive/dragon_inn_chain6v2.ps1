# Chain: wait for shots 7-8 -> rebuild shot 6 as an empty hall -> concat 8 shots.
#
# shot 6 v1 came back with three figures in an empty hall (STYLE_BIBLE's
# "Peking opera inspired stylized martial poses" is a figure activator, and the
# scene text naming weapons on the floor makes the model put them in a hand).
# shot6_v2 renders that one frame with a style block that drops the clause.
#
# Serialised on purpose: image model and video model cannot share the 8GB card.
#
# Usage: powershell -ExecutionPolicy Bypass -File scripts\dragon_inn_chain6v2.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

function Get-ClipJobsRunning {
    $procs = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue
    $n = 0
    foreach ($p in $procs) {
        if ($p.CommandLine -and $p.CommandLine -match 'h3\s+clip') { $n++ }
    }
    return $n
}

Write-Output '=== waiting for shots 7-8 to finish ==='
$flag = Join-Path (Get-Location) 'work\clip\dragon-inn-08.mp4'
$deadline = (Get-Date).AddMinutes(90)
while ((Get-Date) -lt $deadline) {
    $haveFile = (Test-Path -LiteralPath $flag) -and (Get-Item -LiteralPath $flag).Length -gt 1000
    $jobs = Get-ClipJobsRunning
    if ($haveFile -and $jobs -eq 0) {
        Write-Output ("  shots78 finished at {0}" -f (Get-Date -Format 'HH:mm:ss'))
        break
    }
    Write-Output ("  {0} file={1} clipJobs={2}" -f (Get-Date -Format 'HH:mm:ss'), $haveFile, $jobs)
    Start-Sleep -Seconds 20
}

Write-Output '=== shot 6 v2 (empty hall) ==='
python scripts\dragon_inn_shot6_v2.py
if ($LASTEXITCODE -ne 0) { Write-Output "shot6v2 exit $LASTEXITCODE" }

Write-Output '=== concat 8 shots ==='
python work\_finalize_8shot.py '龙门客栈打斗-8镜最终版.mp4'
if ($LASTEXITCODE -ne 0) { Write-Output "finalize exit $LASTEXITCODE" }

Write-Output '=== chain done ==='
