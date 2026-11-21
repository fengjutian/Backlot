# Serialize: shots 5-6 -> shots 7-8 -> concat 8 shots.
#
# The image model and the video model cannot be resident at the same time on an
# 8GB card. Two stacked jobs killed ComfyUI on 2026-11-19 (WinError 10054).
# So shots78 must NOT start until shots56 has fully released the queue.
#
# Waiting for dragon-inn-06.mp4 alone is not enough: there is a window between
# shot 6's clip landing and shots56.ps1 exiting where the queue looks idle.
# We wait for BOTH the shot-6 artefact and the absence of a running
# "python -m h3 clip" process.
#
# Usage: powershell -ExecutionPolicy Bypass -File scripts\dragon_inn_chain78.ps1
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

Write-Output '=== waiting for shots 5-6 to finish ==='
$flag = Join-Path (Get-Location) 'work\clip\dragon-inn-06.mp4'
$deadline = (Get-Date).AddMinutes(75)
while ((Get-Date) -lt $deadline) {
    $haveFile = (Test-Path -LiteralPath $flag) -and (Get-Item -LiteralPath $flag).Length -gt 1000
    $jobs = Get-ClipJobsRunning
    if ($haveFile -and $jobs -eq 0) {
        Write-Output ("  shots56 finished at {0}" -f (Get-Date -Format 'HH:mm:ss'))
        break
    }
    Write-Output ("  {0} file={1} clipJobs={2}" -f (Get-Date -Format 'HH:mm:ss'), $haveFile, $jobs)
    Start-Sleep -Seconds 20
}

Write-Output '=== shots 7-8 ==='
& pwsh -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'dragon_inn_shots78.ps1')
if ($LASTEXITCODE -ne 0) { Write-Output "shots78 exit $LASTEXITCODE" }

Write-Output '=== concat 8 shots ==='
python work\_finalize_8shot.py
if ($LASTEXITCODE -ne 0) { Write-Output "finalize exit $LASTEXITCODE" }

Write-Output '=== chain done ==='
