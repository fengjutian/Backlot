# 龙门客栈打斗场景 —— 4 镜短切快切
#
# 依据 docs/04 §3「坑 3」：H3 Video 运动幅度随帧数累积，
# 73 帧（3s）以上会把「动作」理解成连续位移而不是「一个姿势」，
# 后半秒衣袖刀剑糊成一团。所以每镜只给 56 帧（2.33s），靠快切出节奏。
#
# 参考图：work/assets/A1.png（凌霜，直剑）+ work/assets/A4.png（三名东厂番子，弯刀）
# 这一组双参考图在成片流水线 S08 上实测跑通过（能冻住前景女侠、番子依次倒地）。
#
# 用法：powershell -ExecutionPolicy Bypass -File scripts\dragon_inn.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

$name   = 'dragon-inn'
$frames = 56
$refA   = 'work\assets\A1.png'
$refB   = 'work\assets\A4.png'

# 参考图按长边压到 1536。
# 一张 4.2MP 参考图 ≈ 16k token（和整张输出图一样多），两张全分辨率参考图
# + 2048×864 输出 ≈ 48k token，8GB 卡上跟视频模型撞车会直接把 ComfyUI 打死
# （2026-11-19 实测：与另一条任务同时跑 → WinError 10054 进程被杀）。
# 压到 1536 是 token 数降到 1/4，代价只是参考图里面部细节变软——本镜是全景群战，可接受。
$refMaxSide = 1536

# 队列空闲守卫：ComfyUI 队列非空说明还有别的任务在采样。
# 8GB 卡上生图与视频模型不能同时驻留，两个任务叠一起就是显存打爆。
function Wait-QueueIdle {
    param([int]$TimeoutSec = 900)
    for ($i = 0; $i -lt $TimeoutSec; $i += 5) {
        try {
            $q = Invoke-RestMethod -Uri 'http://127.0.0.1:8188/queue' -TimeoutSec 5
            if ($q.queue_running.Count -eq 0 -and $q.queue_pending.Count -eq 0) {
                return $true
            }
        } catch {
            Write-Output "  ComfyUI 不在线，等 5 秒重试 ..."
        }
        Start-Sleep -Seconds 5
    }
    return $false
}

# 环境声：客栈(楼/屋) + 刀剑 + 边塞风 + 灯火 + 门外马匹
$sound = 'wooden beams creaking underfoot, a faint metallic ring of a drawn blade, a steady hollow wind through the doorway, fire crackling and a wooden torch hissing, hooves on packed earth outside'

# ── 镜 1 · 定 ────────────────────────────────────────────────
# 极低机位，客栈大堂。凌霜背对镜头静立，番子从二楼回廊逼近。
$core1 = 'Extreme low angle shot inside a frontier desert inn, the same woman from {P1} standing perfectly motionless in the center foreground with her Ming dynasty straight jian held low at her side, the three Dongchang agents from {P2} descending the wooden gallery on the right, overturned wine tables, hanging paper lanterns, sand blowing in through the open doorway'
$motion1 = 'the woman stays completely still and frozen, the three agents move half a beat slower'

# ── 镜 2 · 动 ────────────────────────────────────────────────
# 番子自回廊腾身跃下，弯刀出鞘，凌霜侧身让过。
$core2 = 'Medium action shot inside the same frontier inn, the three Dongchang agents from {P2} leaping down from the wooden gallery with curved sabres drawn, the same woman from {P1} pivoting aside as the first sabre cuts past her shoulder, a raked wooden beam overhead, torn paper lanterns swinging'
$motion2 = 'a sudden downward leap from the gallery, the woman pivoting aside in one smooth motion'

# ── 镜 3 · 交锋 ──────────────────────────────────────────────
# 桌案掀翻、碗碟碎裂、屏风劈开、刀剑交击。
$core3 = 'Medium action shot in the same inn hall, a long table flipping over between the same woman from {P1} and the three Dongchang agents from {P2}, bowls and jugs shattering on the floorboards, a lacquered screen splitting down the middle, blades crossing at the center of the frame'
$motion3 = 'one continuous clash, the table flipping, the screen splitting'

# ── 镜 4 · 亮相 ──────────────────────────────────────────────
# 抄 S08 实测有效的写法：前景女侠冻住，后景番子慢半拍依次倒地。
$core4 = 'The same woman from {P1} stays completely frozen in a low crouching Peking opera liangxiang pose in center foreground with jian across chest, while three Dongchang agents from {P2} collapse one by one in the dusty background'
$motion4 = 'the woman stays completely still and frozen while the three agents fall one by one'

$shots = @(
  @{ core = $core1; motion = $motion1 },
  @{ core = $core2; motion = $motion2 },
  @{ core = $core3; motion = $motion3 },
  @{ core = $core4; motion = $motion4 }
)

$i = 0
foreach ($s in $shots) {
  $i++
  $label = '{0}-{1:d2}' -f $name, $i
  Write-Output ("=== 镜 {0}/4  {1} ===" -f $i, $label)
  $done = Join-Path (Get-Location) "work\clip\$label.mp4"
  if ((Test-Path -LiteralPath $done) -and $done.Length -gt 1000) {
    Write-Output "  已存在，跳过（断点续跑）"
    continue
  }
  if (-not (Wait-QueueIdle)) {
    Write-Output "  队列一直不空，跳过本镜"
    continue
  }
  python -m h3 clip $s.core `
    --name $label `
    --ref $refA --ref $refB `
    --ref-max-side $refMaxSide `
    --frames $frames `
    --motion $s.motion `
    --sound $sound `
    -v
  if ($LASTEXITCODE -ne 0) {
    Write-Output ("  镜 {0} 失败，退出码 {1}" -f $i, $LASTEXITCODE)
  }
}

Write-Output '=== 拼接 ==='
python -c @"
from h3 import storyboard
from h3.config import Settings
s = Settings(); s.ensure_dirs()
vids = [p for p in (s.clips_dir / ('dragon-inn-%02d.mp4' % i) for i in (1,2,3,4)) if p.is_file()]
if not vids:
    raise SystemExit('一个片段都没有')
print('拼接 %d 个片段' % len(vids))
out = s.clips_dir / '龙门客栈打斗.mp4'
storyboard.concat_scenes(vids, out, log=print)
print('成片:', out)
"@
