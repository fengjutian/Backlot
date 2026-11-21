# Dragon Inn shots 5-6 -- extend the fight from 4 shots / 9.33s to 6 shots / 14.0s.
#
# Frame budget: every shot stays at 56 frames (2.33s).
# h3/plan.py uses 73 frames for static hold shots and 56 for fight shots --
# 73+ frames makes H3 Video accumulate motion until the action smears into
# continuous displacement (docs/04 section 3). 56 is the safe fight length.
#
# Shot 5 is a CLOSE-UP, not another wide fight. Two reasons:
#   - "three Dongchang agents" in a wide frame is where the image model starts
#     duplicating or dropping bodies (shot 4 v1 drew an extra figure tangled
#     behind the heroine).
#   - A close-up of a single gloved hand cannot go wrong on anatomy, and a
#     hand reaching for a sword is a classic King Hu cutaway.
#
# Shot 6 is an EMPTY-HALL cutaway. No character is mentioned anywhere in the
# prompt -- not even "no people", because H3-Image has no negative channel and
# a negated noun gets positively activated (docs/04 section 4 rule).  We only
# describe what IS in frame.
#
# Shot 6 gets NO reference images on purpose: A1 is the heroine's look sheet and
# A4 is three agents, so feeding them would drag people back into an empty shot.
#
# Usage: powershell -ExecutionPolicy Bypass -File scripts\dragon_inn_shots56.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

$name   = 'dragon-inn'
$frames = 56
$refA   = 'work\assets\A1.png'
$refB   = 'work\assets\A4.png'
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

# -- shot 5: close-up, a fallen agent's hand on the sabre ------------------
$core5 = 'Low close shot inside the lamplit frontier inn hall, the gloved hand of a fallen Dongchang agent from {P2} gripping the hilt of a curved sabre flat on the wooden floorboards and straining to lift it, the white robe hem of the same woman from {P1} sweeping into the top of the frame, shards of broken pottery scattered on the floorboards, warm firelight from an iron brazier on the right'
$motion5 = 'the hand tightens on the hilt and lifts the sabre a few inches off the floorboards, the white hem sways across the frame, smoke drifts past'

$seed5 = 31772

# -- shot 6: empty hall, nobody in frame ----------------------------------
$core6 = 'Wide shot inside the lamplit frontier inn hall after the fight, overturned wooden tables and scattered broken bowls on the wooden floorboards, two curved sabres and a Ming dynasty straight jian lying crossed on the floorboards, a lacquered screen split in two behind them, hanging paper lanterns still swaying, an iron brazier of fire burning on the right, thick smoke drifting through shafts of light from above'
$motion6 = 'smoke drifts slowly through the hall, the fire in the brazier flickers and the hanging paper lanterns sway gently in a faint draught'

$seed6 = 58204

function Invoke-Shot {
    param([string]$Label, [string]$Core, [string]$Motion, [int]$Seed, [string[]]$Refs)

    $done = Join-Path (Get-Location) "work\clip\$Label.mp4"
    if ((Test-Path -LiteralPath $done) -and $done.Length -gt 1000) {
        Write-Output "  already done, skip"
        return
    }
    if (-not (Wait-QueueIdle)) {
        Write-Output "  ComfyUI queue never went idle, skip $Label"
        return
    }

    $refArgs = @()
    foreach ($r in $Refs) { $refArgs += @('--ref', $r, '--ref-max-side', $refMaxSide) }

    python -m h3 clip $Core `
        --name $Label `
        @refArgs `
        --frames $frames `
        --seed $Seed `
        --motion $Motion `
        --sound $sound `
        -v

    if ($LASTEXITCODE -ne 0) {
        Write-Output ("  {0} failed, exit code {1}" -f $Label, $LASTEXITCODE)
    }
}

Write-Output '=== shot 5/6 ==='
Invoke-Shot -Label 'dragon-inn-05' -Core $core5 -Motion $motion5 -Seed $seed5 -Refs @($refA, $refB)

Write-Output '=== shot 6/6 ==='
Invoke-Shot -Label 'dragon-inn-06' -Core $core6 -Motion $motion6 -Seed $seed6 -Refs @()

Write-Output '=== shots 5-6 done ==='
