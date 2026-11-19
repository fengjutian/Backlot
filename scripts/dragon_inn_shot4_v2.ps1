# Dragon Inn shot 4 rebuild (v2) -- fix the scene break.
#
# v1 problem: the shot-4 prompt ended with "in the dusty background".
# "dusty" was meant as "dusty inn floorboards", but the image model read it as
# airborne desert dust and rendered the whole frame as a sunlit desert flat:
# sand ground, open horizon, distant fire. That breaks the interior continuity
# with shots 1-3 (all inside the inn hall) and makes the three agents look
# like they fell in the open desert.
#
# v2 fix: anchor the space explicitly instead of relying on an adjective.
#   - "inside the lamplit frontier inn hall"  -> locks the interior
#   - "wooden floorboards"                    -> locks the ground material
#   - lacquered screen + paper lanterns       -> echoes shot 3, proves same room
#   - iron brazier of fire on the right       -> echoes shot 2's brazier
# The standing pose is kept (the crouching liangxiang pose in v1 produced an
# awkward anatomy); the poster-like "blade held across the chest, three
# fallen enemies" silhouette was the strongest part of the v1 frame.
#
# Usage: powershell -ExecutionPolicy Bypass -File scripts\dragon_inn_shot4_v2.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

$name   = 'dragon-inn-04v2'
$frames = 56
$refA   = 'work\assets\A1.png'
$refB   = 'work\assets\A4.png'
$seed   = 90413
$refMaxSide = 1536

function Wait-QueueIdle {
    param([int]$TimeoutSec = 900)
    for ($i = 0; $i -lt $TimeoutSec; $i += 5) {
        try {
            $q = Invoke-RestMethod -Uri 'http://127.0.0.1:8188/queue' -TimeoutSec 5
            if ($q.queue_running.Count -eq 0 -and $q.queue_pending.Count -eq 0) {
                return $true
            }
        } catch {
            Write-Output "  ComfyUI offline, retry in 5s ..."
        }
        Start-Sleep -Seconds 5
    }
    return $false
}

$sound = 'wooden beams creaking underfoot, a faint metallic ring of a drawn blade, a steady hollow wind through the doorway, fire crackling and a wooden torch hissing, hooves on packed earth outside'

$core4 = 'Medium shot inside the lamplit frontier inn hall, the same woman from {P1} standing motionless in the center foreground with her Ming dynasty straight jian held horizontally across her chest, the three Dongchang agents from {P2} collapsed on the wooden floorboards around her, a lacquered screen and hanging paper lanterns behind them, an iron brazier of fire burning on the right'

$motion4 = 'the woman holds her pose completely still while smoke drifts through the hall and the paper lanterns sway gently, the three agents lie motionless on the floorboards'

$done = Join-Path (Get-Location) "work\clip\$name.mp4"
if ((Test-Path -LiteralPath $done) -and $done.Length -gt 1000) {
    Write-Output "  already done, skip"
    exit 0
}

if (-not (Wait-QueueIdle)) {
    Write-Output "  ComfyUI queue never went idle, skip"
    exit 1
}

python -m h3 clip $core4 `
    --name $name `
    --ref $refA --ref $refB `
    --ref-max-side $refMaxSide `
    --frames $frames `
    --seed $seed `
    --motion $motion4 `
    --sound $sound `
    -v

if ($LASTEXITCODE -ne 0) {
    Write-Output ("  shot 4 v2 failed, exit code {0}" -f $LASTEXITCODE)
    exit $LASTEXITCODE
}

Write-Output '=== rebuild v2 done ==='
