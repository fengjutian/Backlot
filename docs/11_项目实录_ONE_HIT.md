# 11 项目实录：ONE HIT · SS26 造型手册（15 秒 / 16:9 / 1080p）

> 一条**造型手册 MV**：固定机位 → 文字显现 → 特写 → 七套造型快切 → 收尾主视觉。
> 全片只有一个人、一个中心、一个节奏（160 BPM，1.5 秒一小节 = 一刀）。
> 成片在 `work/film/ONE_HIT_SS26_15s_1080p.mp4`（运行时产物，不入库）。
>
> **一句话复现**：
>
> ```powershell
> python -m h3 project assets fashion-lookbook                  # 10 张剧照
> python scripts/fashion_lookbook_shots.py --video-res 1280x736 # 9 段视频（剧照当首帧）
> python scripts/fashion_lookbook_audio.py                      # 160 BPM 配乐
> python scripts/assemble_fashion_lookbook.py --crf 18          # 15.000s 成片
> ```
>
> 提示词全表（由脚本生成，与运行时同一条拼装路径）见
> [`12_ONE_HIT_提示词全表.md`](12_ONE_HIT_提示词全表.md)。

---

## 1. 成片规格

| 项目 | 实测值 |
| --- | --- |
| 时长 | **15.000 s**（360 帧 @ 24 fps，逐帧卡死） |
| 画幅 | 1920×1080（16:9） |
| 生成端原生 | 剧照 1024×576（两张主视觉 1536×864）/ 视频 **1280×736** |
| 上采样 | 1.5×（1280×736 上下各切 8 px 得 1280×720，再 lanczos 到 1080p） |
| 视频编码 | H.264 High / yuv420p / bt709 / CRF 18 / 15.8 Mbps / 28.8 MB |
| 音轨 | AAC LC / 48 kHz / 立体声 / 320 kbps —— **全后期合成**，不取 H3 原生音效 |
| 综合响度 | **-16.02 LUFS** |
| 真峰值 | **-4.18 dBTP** |
| 字幕 / 水印 | 无 |
| 生成耗时 | 剧照 10 张约 15 min；视频 9 段 ×169 s ≈ 25 min；合成 + 编码 ≈ 4 min |
| 显存 | RTX 4060 8 GB，视频段峰值约 7.4 GB，未 OOM |

---

## 2. 创作设定

### 2.1 风格包 `styles/y2k-editorial/`

韩系棚拍 editorial：硬光无缝背景、黑白基底 + 红色点缀、Y2K 杂志排版。
`anamorphic = false`、`aspect = 1.7778`（16:9 球面，不是 2.35 宽银幕）。

### 2.2 一个角色，十张剧照

| 资产 | 内容 | 尺寸 | 参考 |
| --- | --- | --- | --- |
| `Y0` | 特写定妆（脸 / 肤色 / 骨相 / 左眼下方小痣） | 1536×864 | 无 |
| `Y1` | 开场全身（重心在右腿、左手插袋） | 1536×864 | Y0 |
| `Y2`–`Y8` | 造型 01–07（白棚 / 黑棚 / 红白 / 运动 / 灰棚 / 黄+蓝 / 红黑） | 1024×576 | Y0 |
| `Y9` | 收尾主视觉（黑衣抱臂） | 1024×576 | Y0 |

角色圣经（逐字注入每一镜，`YUNA_LOOK`）：

```text
Yuna, a 24-year-old Korean fashion model with a long oval face, a fine straight
nose, high smooth cheekbones, narrow dark almond eyes with a subtle upward tilt
at the outer corners, straight dark brows, full natural lips, clear pale ivory
skin with a small beauty mark just below her left eye, long glossy jet-black
hair, tall and slender with a long neck and narrow shoulders
```

造型 06 的蓝发**单开第二个角色** `yuna-blue`（同一段脸，只换发色）——两个描述同时在
场时，模型会给一顶黑蓝渐变的头发。

### 2.3 为什么「剧照当首帧」而不是每镜重新生成首帧

`h3 project run` 的常规路径是「提示词 + 参考图 → 新首帧图 → 图生视频」。这条片子
不要那一步：剧照已经是定稿的构图、灯光和造型，再重画一遍只会把脸和衣服重掷一次。

所以走 `h3 clip` 的 `--skip-image`：把剧照拷成 `work/clip/oh-SXX.png` 直接当首帧，
模型只负责头发、布料、重心、呼吸。代价是镜头运动要靠后期，但这恰好是造型手册该有的
克制运动。

---

## 3. 时轴与卡点

160 BPM → 1 拍 0.375 s，4 拍 = 1.5 s = 一小节 = 一刀，10 小节 = **15.000 s**。

| 时码 | 段落 | 造型 / 版式 | 后期相机 |
| --- | --- | --- | --- |
| 0.0–1.5 | 固定机位 · ONE HIT 放大 | 白棚剧照抠像压在排版层上 | 固定 |
| 1.5–3.0 | 特写 · 转向镜头 | FACE / 00 | 推 1.00→1.07 |
| 3.0–4.5 | 造型 01 | NOIR / 01 | 推 1.00→1.06 |
| 4.5–6.0 | 造型 02 | RED / 02 | 推 1.00→1.05 |
| 6.0–7.5 | 造型 03 | TURN / 03 | 拉 1.07→1.00 |
| 7.5–9.0 | 造型 04 | SPORT / 04 | 推 1.00→1.05 |
| 9.0–10.5 | 造型 05 | LOW / 05 | 快推 1.00→1.145 |
| 10.5–12.0 | 造型 06 | ACID / 06 | 拉 1.13→1.00 |
| 12.0–13.5 | 造型 07 | SUIT / 07 | 推 1.00→1.05 |
| 13.5–15.0 | 主视觉 | 抱臂中景，**14.625 s 定格** | 1.00→1.02 |

生成端 39 帧（1.625 s），成片每段裁 36 帧。配乐的事件全部落在
`at = bar × 1.5 + beat × 0.375` 的采样级网格上，所以卡点是算出来的。

---

## 4. 提示词要点（全表见 docs/12）

### 4.1 视频运动必须先锁相机

1280×736 下模型很爱自己加推镜：S10 从全身推到脸上（定格毁掉）、S06 一秒推到胸上。
所以每一镜的 `motion` 前面都挂同一条：

```text
LOCK = "the camera is locked off on a heavy tripod at a fixed distance and the
framing stays exactly as it is, "
```

相机运动全部由后期 `Seg.zoom / Seg.anchor` 给，模型只演人。

### 4.2 一镜的完整视频提示词长这样（S02）

```text
integrated_multimodal_description: [Shot 1] Live-action high-end Korean fashion
film, a real studio fashion shoot captured on a cinema camera. Extreme close-up
beauty portrait from the collarbone up, the same woman as the first frame, her
head tilted toward frame right, chin lifted, ... the camera is locked off on a
heavy tripod at a fixed distance and the framing stays exactly as it is, she
turns her head the last few degrees toward the lens, ...

overall_soundscape: a quiet studio, one strand of hair brushing a collar, a soft
breath held and released, no music.

non_diegetic_music: N/A
```

注意 `{P1}` 必须换成「the first frame」——首帧是现成剧照，没有 `<Picture 1>` 槽位；
留着花括号模型会把它当字画进画面（`scripts/fashion_lookbook_shots.py` 里做了替换）。

---

## 5. 后期结构

```
1024/1280 素材 ──裁点/推拉──► 1920×1080 ──调色/颗粒/暗角──► 排版层 ──► 编码
        (10 段)                  (相机运动)        (胶片质感)     (PIL)
```

- **版式层不过调色器**：红章、红条、黄字必须保持纯色（踩过坑，见 §7.4）；
- **颗粒只加在画面层**（2.2σ），字保持锐利；
- **切开第一帧做一条横向「磁带撕裂」**：只撕一条 28–64 px 的带，不是整幅色散；
- 开场 S01 是唯一反向合成：白棚剧照抠像 → 压在排版层**上面**，所以「ONE HIT」真的在
  她身后；人物加一圈 **2 px 纸色描边**把她从黑字里「剪」出来。

---

## 6. 检验记录（QA）

| 项 | 方法 | 结果 |
| --- | --- | --- |
| 时长 / 帧数 | `ffmpeg -i` + 帧差计数 | 15.000 s / 360 帧 |
| 卡点 | 逐帧差分的峰值位置 | 9 个剪点全部落在 36 帧整数倍，差值 80–170 |
| 定格 | 351–358 帧差分 | 0.49–0.53（只有颗粒在动，画面冻住） |
| 响度 | `loudnorm` | -16.02 LUFS / -4.18 dBTP / 无削波 |
| 人物一致性 | 10 张剧照摊平肉眼复核 + 每镜首帧 | 同一张脸；第 06 套只换发色 |
| 构图 | 每段首帧检查头/脚是否被裁 | S06/S08/S09/S10 曾切到额头顶，改锚点解决 |
| 清晰度 | 1:1 裁切 + 「缩回原生再放大」的差 | v1（1024）差 2.7/255，v2（1280）明显更实 |
| 渲染回归 | 每段 0/19/38 帧三连拍 | 第一轮 6/9 段有模型自加推镜 → 全部重出 |

### 已知不足

- 全身体态的剧照里脸只有 40–75 px，放大看必然软；这是「全身构图 + 0.6 MP 剧照」的
  物理上限，要更清楚只能提高剧照分辨率或改半身构图；
- S01 是抠像合成，不是实拍合成：脚没有接地影，靠纸色描边和排版「贴纸感」圆过去；
- 红白段（造型 03）的文字对比靠描边，纯色背景上仍不如黑白段干净。

---

## 7. 教训

1. **i2v 会自己加推镜，而且分辨率越高越爱加。**
   不锁相机就会出现「九个随机推镜」，收尾定格直接变脸部特写。`motion` 里显式写
   三脚架锁死，把 `zoom/anchor` 收到后期——这是这条片子里最贵的一课（多跑了两轮 9 段）。

2. **分辨率要在开跑前定死。**
   第一版跑 1024×576，1080p 是 1.875× 上采样；量出来的「高频」几乎全是颗粒。
   1280×736 只贵 35%，但上采样降到 1.5×，是这条片子最划算的一次重跑。
   8 GB 卡上 1280×736 / 39 帧 ≈ 169 s，1536×864 未测（预计 OOM）。

3. **判定清晰度不能只看高频能量。**
   颗粒会把 high-pass 抬得很高：v1 的 high-pass（7.28）反而比 v2（5.97）高，但 v2 明显
   更清楚。要么先低通再量，要么直接看 1:1 裁切。

4. **版式层绝对不能过调色器。**
   第一版先合成再调色，B&W 曲线把红章、红条、黄字全吃了，整片没有红色。
   正确顺序：调画面 → 压字 → （只在画面层）加颗粒。

5. **黑字压黑衣服 = 剪影消失。**
   全黑的标题落在全黑的西装/长裙上，人会「缺一块」。给大字加 1–5 px 对比色描边，
   给抠像人物加 2 px 纸色描边——白底看不见，黑字上立得住。

6. **抠像的敌人不是头发，是影棚灯架。**
   剧照边缘的柔光箱、灯架是深色大块，会被判成「人物的一部分」。最省事的修法不是更强
   的分割算法，而是**中央竖带裁切**（只保留画面中段 29%–71%）。

7. **按 alpha 包围盒摆人，不要按图片尺寸。**
   剧照从 1024 换成 1536 后，原来的固定倍率让人物直接爆框。用
   `bbox → 目标高度 0.60×H` 定位，换任何分辨率的剧照都不跑版。

8. **`h3 project assets` 只要目标文件存在就跳过**（没有指纹也跳）。
   复用 `A1–A7` 这种通用 id 会静默沿用《空山剑影》的旧图。项目资产用独立 id
   （这里 `Y0–Y9`），并且换图时显式 `--force`。

9. **`-ss` 定位小片段会少一帧。**
   39 帧的素材 `-ss 0.083` 只解出 37 帧。整段解码再切片，稳且不慢。

10. **先看版式再烧 GPU。**
    `assemble_fashion_lookbook.py --stills 0,40 --preview-plates` 用剧照预览排版，
    省掉「等 20 分钟发现字号压到脸上」的返工。

11. **配乐要按小节写，不要按秒剪。**
    160 BPM / 4 拍一小节让 1.5 秒正好是 4 拍；所有鼓点、剪点、定格点都是同一个网格上
    的整数，所以不需要「对齐」。

12. **项目文件里写清楚「为什么」。**
    这条片子的 `fashion_lookbook.py` 里，`LOCK`、`VIDEO_RES`、`yuna-blue` 这些
    设计决策都带注释——下次改的人（包括自己）才不会再犯一遍。

---

## 8. 文件

| 路径 | 内容 |
| --- | --- |
| `h3/projects/fashion_lookbook.py` | 10 张剧照 + 10 段分镜的完整提示词与设计注释 |
| `scripts/fashion_lookbook_shots.py` | 剧照当首帧出视频（`--video-res` / `--only` / `--force`） |
| `scripts/fashion_lookbook_audio.py` | 160 BPM 配乐 + 音效（numpy 合成） |
| `scripts/assemble_fashion_lookbook.py` | 裁点 / 调色 / 排版 / 抠像 / 混音 / 编码 |
| `styles/y2k-editorial/` | 风格包 |
| `docs/12_ONE_HIT_提示词全表.md` | 生成的提示词全表 |
| `work/film/ONE_HIT_*` | 成片、海报帧、尾帧、制作说明（不入库） |
