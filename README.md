# 片场 · Backlot

> **一张 8GB 的卡，就是一间制片厂。**
> 用**单张 8GB 显卡**在本地跑通「参考图 → 分镜图 → 带原生音效的视频 → 20 秒成片」的完整工程化实现。

**为什么叫「片场」**：片场（backlot）是制片厂后院那块地——布景、道具、演员全在那儿搭起来，
拍完就拆。这条流水线把同一件事搬进一张显卡：`styles/` 是布景库，`h3/projects/` 是剧本，
`work/` 是当天拍完的素材。名字只说「这里能拍戏」，不绑定题材——武侠、唐宫、黑色电影、
赛博朋克在同一个片场里换景，不用为每个题材改一遍引擎。

**这个仓库的来历**：《空山剑影》是本流水线的第一个完整作品——20 秒武侠短片，
从参考图一路跑到成片，过程中的每个坑都写进了 `docs/`。拍完这一部之后，把跟题材无关的
部分（ComfyUI 图构建、会话守卫、OOM 降级、QA 闸门、成片装配）抽成引擎，题材搬进
`h3/projects/` 与 `styles/`，于是同一个片场接着拍了《大明宫词》《龙门客栈》
《雨夜东京》《ONE HIT》《汴河荷风》。

> **本仓库已在本机跑通完整链路**：RTX 4060 8GB + 16GB 内存，
> 5 张资产底图 → 10 张分镜图 → 10 段带原生音效视频 → **20.000 秒成片**
> （1204×512 / 2.35:1 / -20.23 LUFS / 无削波）。
> 实测数据与踩坑记录见 [docs/05 本机适配报告](docs/05_本机适配报告.md)。

### 成片实测规格（2026-11-19）

| 项目 | 实测值 |
| --- | --- |
| 时长 | **20.000s**（480 帧 @ 24fps） |
| 分辨率 / 画幅 | 1204×512 = **2.3516:1**（从模型原生 1216×512 中心裁切） |
| 音轨 | AAC LC / 48 kHz / 立体声 |
| 综合响度 | **-20.23 LUFS** |
| 真峰值 | **-3.73 dBTP**（无削波） |
| 响度范围 LRA | **12.20 LU** —— 剧本刻意的动态反差完整保留 |
| 产出耗时 | 资产 231s + 分镜 3140s + 视频 1703s + 合成 6s |
| 显存峰值 | 5340 MiB / 8192 MiB |

---

## 案例：四部成片

同一个片场，换了四次景。四部片子全部在**一张 RTX 4060 8GB** 上本地跑完，
换题材只换 `styles/` 的底座和 `h3/projects/` 的剧本——图构建、会话守卫、OOM 降级、
QA 闸门、成片装配一行没动。

| 《空山剑影》 | 《大明宫词》 |
| :---: | :---: |
| <img src="docs/cases/kongshan.jpg" width="400" alt="《空山剑影》十镜缩略图：雾竹林、斗笠女侠、竹桥收尾"> | <img src="docs/cases/tang-palace.jpg" width="400" alt="《大明宫词》新婚夜海报帧：烛光下的太平与薛绍侧脸"> |
| **20.000s · 1204×512 · 2.35:1 · 10 镜**<br>武侠 · 雾竹林里的空镜与对决 · -20.23 LUFS | **15.000s · 2560×1440 · 16:9 · 8 镜**<br>唐宫 · 新婚夜对手戏，原生中文对白 · -18.32 LUFS |

| 《雨夜东京》 | 《ONE HIT》 |
| :---: | :---: |
| <img src="docs/cases/tokyo-rain.jpg" width="400" alt="《雨夜东京》海报帧：雨夜霓虹街道上的追车"> | <img src="docs/cases/one-hit.jpg" width="400" alt="《ONE HIT》海报帧：黑衣人物压在大字排版上"> |
| **20.000s · 1920×1080 · 16:9 · 8 镜**<br>追车 · 冷蓝霓虹 + 引擎与胎噪同期声 · -16.21 LUFS | **15.000s · 1920×1080 · 16:9 · 9 段**<br>造型手册 · 160 BPM 卡点 + 逐帧排版 · -16.02 LUFS |

| 作品 | 时长 | 画幅 | 声音 | 规模 | 成片 / 记录 |
| --- | --- | --- | --- | --- | --- |
| 《空山剑影》 | 20.000s | 1204×512 · 2.35:1 | -20.23 LUFS / -3.73 dBTP | 5 资产 + 10 分镜 + 10 视频 | `work/film/空山剑影.mp4` · [提示词全表](docs/03_创作方案与提示词全表.md) · [剧作资料](docs/kongshan/00_剧本与视听设计_空山剑影.md) |
| 《大明宫词》 | 15.000s | 2560×1440 · 16:9 | -18.32 LUFS / -1.51 dBTP | 2 定妆 + 8 分镜 + 8 视频 | `work/film/大明宫词_新婚夜_15s_2K.mp4` · [项目实录](docs/08_项目实录_大明宫词.md) |
| 《雨夜东京》 | 20.000s | 1920×1080 · 16:9 | -16.21 LUFS / -1.51 dBTP | 2 锚点 + 8 分镜 + 8 视频 | `work/film/雨夜东京_飙车追逐_20s_1080p.mp4` · [项目实录](docs/10_项目实录_雨夜东京.md) |
| 《ONE HIT》 | 15.000s | 1920×1080 · 16:9 | -16.02 LUFS / -4.18 dBTP | 10 剧照 + 9 视频 | [videos/ONE_HIT/ONE_HIT_SS26_15s_1080p.mp4](videos/ONE_HIT/ONE_HIT_SS26_15s_1080p.mp4) · [项目实录](docs/11_项目实录_ONE_HIT.md) · [提示词全表](docs/12_ONE_HIT_提示词全表.md) |
| 《汴河荷风》 | 30.000s | 1920×1080 · 16:9 | -18.96 LUFS / -1.51 dBTP | 6 资产 + 9 段素材 + 9 视频 | `work/film/汴河荷风_双姝闲游_30s_1080p.mp4` · [项目实录](docs/13_项目实录_汴河荷风.md) · [提示词全表](docs/14_汴河荷风_提示词全表.md) · [工程经验](docs/15_汴河荷风_工程经验与踩坑.md) |
| 《色戒 · 珠宝店》 | 30.000s | 1920×864 · **20:9** | -19.69 LUFS / -1.52 dBTP | 2 定妆 + 7 段素材 + 7 视频 | `work/film/色戒_珠宝店_30s_20x9.mp4` · [项目实录](docs/18_项目实录_色戒珠宝店.md) · [提示词全表](docs/19_色戒珠宝店_提示词全表.md) |
| 《自拍 vlog · 小兔子灯》 | 8.708s | 1080×1920 · **9:16 竖屏** | -18.04 LUFS / 原生中文对白 | 1 参考帧 + 1 条长镜头 + 8 版迭代 | `work/film/自拍vlog_小兔子灯_8p7s_高清版_1080x1920.mp4` · [项目实录](docs/20_项目实录_自拍vlog小兔子灯.md) · [提示词全表](docs/21_自拍vlog小兔子灯_提示词全表.md) |
| 《娘子，我爱你》 | 30.000s | 1920×1080 · 16:9 | -20.00 LUFS / -1.49 dBTP | 2 定妆 + 5 段素材 + 5 视频 | `work/film/娘子我爱你_30s_1080p.mp4` · [项目实录](docs/22_项目实录_娘子我爱你.md) · [提示词全表](docs/23_娘子我爱你_提示词全表.md) · [工程经验](docs/24_娘子我爱你_工程经验与踩坑.md) |

> **成片 mp4 不进仓库**——`work/` 整个目录在 `.gitignore` 里（几 GB 中间产物，
> 跑一遍就重建）。所以前三部的成片写的是本机交付目录 `work/film/` 里的文件名；
> 《ONE HIT》另有一份副本随仓库提交在 `videos/ONE_HIT/`，GitHub 上点开就能播。
> 海报帧同样只存压过的版本：来历和重新生成见
> [docs/cases/README](docs/cases/README.md) 与 `scripts/make_case_thumbnails.py`。

---

## 快速开始

> **命令名**：装包（`pip install -e .`）之后是 `backlot`，例如 `backlot gen assets`；
> 在源码目录里更常见的是 `python -m h3 ...`。`h3` 是同一个入口的兼容别名，
> 旧脚本和 docs 里的写法都不用改——`backlot --version` 与 `h3 --version` 输出的
> 名字跟着你敲的命令走，版本号是同一份。

```powershell
# ① 装 ComfyUI（复用系统已装的 torch，省 2.5GB 磁盘）
powershell -ExecutionPolicy Bypass -File scripts\setup_comfyui.ps1 `
    -ComfyRoot C:\ComfyUI -ModelsRoot D:\ComfyUI-models -ReuseSystemTorch

# ② 下模型（约 47.28 GiB，自动挑源 + 校验 sha256）
powershell -ExecutionPolicy Bypass -File scripts\download_models.ps1 -ComfyRoot C:\ComfyUI

# ③ 体检
python -m h3 doctor --comfy-root C:\ComfyUI

# ④ 起 ComfyUI（8GB 显存专用参数，三个救星标志缺一不可，见 docs/04 §5.5）
C:\ComfyUI\venv\Scripts\python.exe C:\ComfyUI\main.py `
    --preview-method none --use-split-cross-attention --reserve-vram 1.5 `
    --disable-metadata --disable-smart-memory --fast-disk --disable-pinned-memory

# ⑤ 跑流水线
python -m h3 gen assets     # 5 张资产底图
python -m h3 gen shots      # 10 张分镜图
python -m h3 gen video      # 10 段带音效视频
python -m h3 assemble       # 20.0s 成片
```

> **开跑前想知道要等多久**：`python -m h3 predict`（不连 ComfyUI，几秒出结果）。
> 它读 `work/history.jsonl` 里的本机历史；一次都没跑过时退回 docs/05 的参考机基线，
> 并把「这是基线」标出来。`h3 gen` / `clip` / `story` / `project run` 也会在开跑前
> 顺手打一行预估。

> 本机（RTX 4060 8GB / **16GB 内存**）建议把 ⑤ 拆成两次跑，中间重启 ComfyUI。
> 分镜图阶段再加 `--ref-max-side 1536` 压参考图，能把双参考图镜头的
> 冷启动从 19 分钟压到 5.5 分钟。
> 详见 [docs/05 本机适配报告](docs/05_本机适配报告.md)。

---

## 目录结构

```
backlot/
├── README.md                       本文件
├── docs/
│   ├── 01_部署指南.md               ComfyUI 0.45+ / 模型清单 / 虚拟内存 / ffmpeg
│   ├── 02_工作流与参数速查.md        逐节点说明 + API 键名对照表 + 完整 API 图
│   ├── 03_创作方案与提示词全表.md     A1–A5 / S01–S10 全部提示词成稿
│   ├── 04_踩坑与排错手册.md          实战坑 + 扩展排错 + 出片自检清单
│   ├── 05_本机适配报告.md            本机硬件实测与落地顺序
│   ├── 06_命令行自动化参考.md         h3 工具完整用法
│   ├── 07_多风格与风格包设计.md       StylePack / Project 分层与风格包格式
│   ├── 08_项目实录_大明宫词.md        16:9 实战：8 镜提示词 / EDL / 质检 / 踩坑
│   ├── 09_龙门客栈项目复盘.md        12 镜复盘：身份/接力/动作/QA/交付经验
│   ├── 10_项目实录_雨夜东京.md       20s 追车实录：新建风格包 / 双锚点 / 480 帧 EDL / 限幅混音
│   ├── 11_项目实录_ONE_HIT.md       15s 造型手册：剧照当首帧 / 160BPM 卡点 / 排版层 / 12 条教训
│   ├── 12_ONE_HIT_提示词全表.md      生成的提示词全表（剧照 + 三段式视频提示词）
│   ├── 13_项目实录_汴河荷风.md       30s 宋式闲游实录：9 段结构 / 清瘦版迭代 / 质检
│   ├── 14_汴河荷风_提示词全表.md      六张资产 + 九镜的运行时逐字提示词
│   ├── 15_汴河荷风_工程经验与踩坑.md  8GB 显存 / 16GB 内存下的两阶段生产与避坑
│   ├── 18_项目实录_色戒珠宝店.md       30s 20:9 对手戏：七段素材 / 6% 时压 / 无配乐
│   ├── 19_色戒珠宝店_提示词全表.md     定妆照 + 七镜的运行时逐字提示词
│   ├── 20_项目实录_自拍vlog小兔子灯.md  8.7s 竖屏单镜：语速/refine/分辨率的八版迭代
│   ├── 21_自拍vlog小兔子灯_提示词全表.md 从脚本导出的逐字提示词（含 10 档 refine）
│   ├── 22_项目实录_娘子我爱你.md        30s 16:9 夫妻对手戏：四段接力 / 一记耳光 / 无配乐
│   ├── 23_娘子我爱你_提示词全表.md      定妆 + 五段的运行时逐字提示词
│   ├── 24_娘子我爱你_工程经验与踩坑.md   8GB 卡：接力段开头不能剪 / 锁机位 / loudnorm
│   ├── 25_项目实录_深渊潮汐.md          15s 一镜到底：362 帧硬墙 / 175+192 接力 / 尾帧锚定
│   ├── 26_深渊潮汐_提示词全表.md        风格底座 + 定妆/首帧/尾帧 + 两段长镜的逐字提示词
│   ├── 27_深渊潮汐_工程经验与踩坑.md     17k+5 网格 / last_frame / 水与玻璃 / ffmpeg 9
│   ├── showcase.html               项目总览页（自包含单文件，可直接浏览器打开）
│   ├── cases/                      「案例」区的海报帧缩略图（压过的 JPEG，原图在 work/film/）
│   └── kongshan/                    《空山剑影》剧作资料（剧本与视听设计、提示词全表）
├── videos/                         成片副本（目前有《ONE HIT》1080p，可直接播放）
├── workflows/                      3 份 ComfyUI UI 工作流（可直接拖进浏览器）
├── h3/                             流水线工具（纯标准库，零第三方依赖）
│   ├── config.py                   路径与模型注册表（含精确字节数 / sha256）
│   ├── prompts.py                  风格底座与提示词拼装
│   ├── styles.py                   风格包加载（目录式/旧 txt）、风格哈希与命名空间
│   ├── plan.py                     制片计划：资产表 / 分镜表 / 时轴（唯一事实来源）
│   ├── media.py                    资产/镜头共用的画面规格基类（MediaSpec）
│   ├── graphs.py                   ComfyUI API 图构建器 + 校验器
│   ├── client.py                   ComfyUI HTTP 客户端
│   ├── runner.py                   批量调度（断点续跑、串行、计时）
│   ├── assemble.py                 ffmpeg 裁剪 / 拼接 / 淡入淡出
│   ├── deliver.py                  交付后处理：2× 上采样 / 片名 / 底噪 / 切点微淡
│   ├── ab.py                       单镜 A/B：多 seed 按运动量选优
│   ├── identity.py                 身份复核图：定妆照 + 每镜首帧
│   ├── console.py                  控制台输出编码自适应（中文 Windows 不乱码）
│   ├── clip.py                     旁路入口：给一句提示词就出一段带音效的视频
│   ├── storyboard.py               旁路入口：给一段故事自动拆分镜并串成一条
│   ├── project.py                  项目数据模型（Project / ProjectShot）+ 加载器
│   ├── project_runner.py           项目运行器：末帧接力 / 声音分层 / 拼接
│   ├── session.py                  会话守卫：清队列 / 卸显存 / 等就绪 / 重启 / 重试
│   ├── lock.py                     跨进程任务锁（CLI/Web 同时只跑一个 GPU 任务）
│   ├── projects/                   项目实例（每个项目一个 .py，如 dragon_inn.py）
│   ├── doctor.py                   环境体检
│   ├── advice.py                   失败诊断：错误文本 → 原因 + 下一步
│   ├── history.py                  本机耗时历史 + 开跑前预估（按生产阶段取样）
│   ├── manifest.py                 产物输入指纹（改提示词/种子后不再误跳过）
│   ├── recipe.py                   配方锁：seed/输入/产物 SHA + pinned 跳过
│   ├── seeds.py                    选中的 seed 持久化（seed_bump / A/B apply）
│   ├── lint.py                     项目静态检查（角色 look / 占位符 / 参考图 / relay_at）
│   ├── qa.py                       量化验收（静帧/色调/人物一致性），可选 numpy+Pillow
│   ├── degrade.py                  OOM 阶梯降级（参考图 → 分辨率 → 帧数）
│   ├── cli.py                      命令行入口（命令实现）
│   ├── cli_parser.py               命令行参数定义（从 cli.py 拆出来的纯 argparse）
│   └── web/                        FastAPI 输入页（可选依赖，见下）
├── styles/                         风格包目录
│   ├── README.md                   风格包编写指南
│   ├── noir-1940s/                 示例：目录式风格包（style.toml + style.txt）
│   ├── tang-palace/                唐代宫廷 · 烛光 16:9（《大明宫词》）
│   ├── cyberpunk-blade-runner/     赛博朋克 · 1982 模拟科幻（目录式）
│   ├── no-figures-cyberpunk/       空镜赛博朋克（目录式）
│   ├── tokyo-rain-chase/           雨夜东京 · 冷蓝霓虹（《雨夜东京》）
│   ├── y2k-editorial/              韩系棚拍时装 editorial（《ONE HIT》）
│   ├── song-bianhe/                宋式清雅 · 汴河荷塘与市井 16:9（《汴河荷风》）
│   ├── no-figures-wuxia.txt        空镜武侠：删掉默认底座里的「人物激活器」
│   └── _template/                  新风格脚手架（不会被 list 收录）
├── scripts/                        setup / download / run / sync 等通用脚本
│   ├── assemble_tang_palace.py     《大明宫词》15s 成片装配（EDL / 调色 / 2K / 混音）
│   ├── assemble_fashion_lookbook.py 《ONE HIT》15s 装配（排版 / 抠像 / 160BPM 混音）
│   ├── shoot_song_bianhe.py        《汴河荷风》两阶段拍摄（首帧 / 视频分开跑）
│   ├── assemble_song_bianhe.py     《汴河荷风》30s 装配（EDL / 调色 / 底噪 / 混音）
│   ├── fashion_lookbook_shots.py   《ONE HIT》剧照当首帧出 9 段视频
│   ├── fashion_lookbook_audio.py   《ONE HIT》160 BPM 配乐合成
│   ├── dump_project_prompts.py     把项目的全部提示词导成 Markdown（与运行时同路径）
│   └── archive/                    一次性脚本（龙门客栈早期返工用，仅存档）
└── tests/                          819 项 pytest 回归测试
```

---

## 这条流水线在做什么

```
       5 张资产底图                       10 张分镜图                      10 段视频
  ┌───────────────────┐            ┌───────────────────┐          ┌───────────────────┐
  │ A1 凌霜定妆照 ★    │──┐         │ S01 极远景   无参考 │          │ S01 73帧 3.0s 有声 │
  │ A2 四视图    ←A1   │  │         │ S02 双参考   A1+A5 │          │ S02 73帧 3.0s 有声 │
  │ A3 核心道具表      │  ├──►      │ S03 单参考   A1    │          │ ...                │
  │ A4 东厂番子        │  │         │ S04 单参考   A4    │          │ S09 73帧 3.0s 有声 │
  │ A5 雾中竹林        │──┘         │ S08 双参考   A1+A4 │          └─────────┬─────────┘
  └───────────────────┘            └───────────────────┘                    │
         字符级一致性的锚点          按场景复杂度挂 0/1/2 张参考图                 │
                                                                            ▼
                                                            ffmpeg 裁剪→拼接→黑场淡入淡出
                                                                            │
                                                                            ▼
                                                              《空山剑影》20.00s / 2.35:1
```

**核心原则**：别让视频模型凭空猜主角和背景长什么样，全部交给前面的参考图锁死。
参考图分配是全流程最省时间的杠杆——极远景不挂图、单人镜只挂 A1、群战才挂双图，
实测这一项就省下约 6 分钟。

### 旁路入口：`h3 clip` —— 给一句提示词就出视频

成片流水线要求先把资产、分镜、时轴**全部写死**才能批量出片。
但探索阶段要的是「改一句话立刻看到画面」，所以另开了一条旁路，**不碰 `h3/plan.py`**：

```powershell
# 挂参考图锁住人物造型
python -m h3 clip "the same woman from {P1} running fast along a moonlit rooftop" `
    --ref work\assets\A1.png --name rooftop --motion "she runs fast, the camera tracks her"
```

它自动完成「首帧图（2048×864）→ 图生视频（1216×512 / 73 帧 / 24fps / **带原生音效**）」两步。
不写 `--style` 时和成片流水线**逐字共用**默认 `STYLE_BIBLE`；写了
`--style noir-1940s` 之类的风格包，图片、视频头部、音效会一起换。
产物落在 `work/clip/`，非默认风格自动加 `@<id>` 后缀。

> 三条铁律和成片流水线完全一致：场景描述不写 `no XXX`、帧数落在 `17k+5` 网格、
> 风格包正文逐字复用。

### 旁路入口：`h3 story` —— 给一段故事，自动分镜并串成一条

`h3 clip` 一次只出一段，`h3 plan` 又要求把资产、分镜、时轴**全部写死**。
`h3 story` 补的是中间那层——**给定一段叙述，自动决定「切几个镜头、每镜什么景别、
怎么动、什么声音」**，然后逐镜出片、最后拼成一条：

```powershell
python -m h3 story "竹林深处，斗笠剑客独自伫立，极远景。然后他缓缓转身，特写。然后抽出长剑，剑光一闪。"
```

拆分靠三张表（分隔符 / 景别 / 运动），**规则驱动、不调 LLM、完全确定性**——
同样的输入永远拆出同样的场景、派生出同样的种子。没命中关键词就用电影惯例兜底：
第一镜交代环境用大远景、最后一镜收在远景、中间用中景。

三处刻意的设计：

- **否定词会被主动剥掉。** H3-Image 没有负向通道，`no people` 不但无效还会
  **正向激活**对应概念（实测反而多出两个大汉）。
- **场景数有硬上限。** 每个场景实测约 3.5 分钟，8 个 ≈ 28 分钟，
  所以「自动」**不等于不限**，自动模式也封顶 8 个。
- **成片响度归一化到 -20 LUFS。** H3 原生音效天生偏低，实测这条 4 镜的片子
  不归一化只有 -29.22 LUFS、几乎听不见。归一化只作用在**拼接后的成片**上，
  不逐镜做——逐镜拉平会把镜与镜的强弱对比（风声 vs 刀鸣）抹掉。

产物落在 `work/clip/`：成片 `<片名>.mp4`，每镜另有 `<片名>-01.png` / `<片名>-01.mp4`。
片名带一段提示词哈希（`story-ed2a`）——一条故事要产出 N 个文件，撞名会把上一条整片覆盖。

**实机记录（4 场景，2026-11-19）**：整条 817.8 s，成片 12.2 s / 1216×512 /
带音轨 / -20.15 LUFS。网页端的「多场景」模式先给「拆分预览」——
拆分结果、每镜景别 / 运动 / 音效和预计耗时摊开给你看，再决定要不要开跑。

### 项目模式：`h3 project` —— 末帧接力的多镜短片

`h3 plan` 要求把资产、分镜、时轴**全部写死**，`h3 story` 又只能给一段叙述、
由规则表替你拆镜。真要拍**一条戏**（人物必须始终是同一个人），
两条都不够用——`h3 project` 补的就是这一层。

```powershell
python -m h3 project list                      # 有哪些项目
python -m h3 project show dragon-inn           # 摊开分镜、时轴、设计备注
python -m h3 project lint dragon-inn           # 提交前静态检查（不连 ComfyUI）
python -m h3 project identity dragon-inn       # 定妆照 + 每镜首帧的复核图
python -m h3 project ab dragon-inn --shot S09 --candidates 3  # 单镜多 seed 选优
python -m h3 project lock dragon-inn            # 锁配方 + 产物 SHA（pinned）
python -m h3 project verify dragon-inn          # 校验锁：有漂移返回 1
python -m h3 project unlock dragon-inn --shots S01,S02  # 只解锁这两镜
python -m h3 project assets cyberpunk-duel     # 生成项目自带的定妆照
python -m h3 -v project run dragon-inn         # 跑
python -m h3 -v project run dragon-inn --draft # 草稿：跳过首帧图，约半小时看节奏
python -m h3 -v project run dragon-inn --only S08 --force --qa-retry 2  # 静帧自动重拍
python -m h3 -v project run dragon-inn --qa    # 跑完顺带做量化验收（静帧/色调漂移）
python -m h3 -v project run dragon-inn --from 7 --limit 6   # 断点续跑
python -m h3 -v project run dragon-inn --only S07 --force --seed-bump 17  # 单镜换一版
python -m h3 -v project run dragon-inn --restart-each-shot  # 长批防显存退化

# 交付层：2× 上采样 + 片名 + 底噪 + 切点微淡
python -m h3 deliver work/clip/dragon-inn.mp4 --scale 2 --title "龙门客栈" \
    --bed-db -42 --cuts 1.625,3.25,4.875
```

> **分段跑不拼成片**：`--from/--limit` 只补片段，只有覆盖全片的那次运行才写
> `work/clip/<项目名>.mp4`。`--qa` 需要 numpy + Pillow（只这个开关要），
> 不达标时退出码为 1，对照图落在 `work/qa/`。
>
> **两遍法**：`--draft` 让接力镜头跳过首帧图（首帧图占单镜约 3/4 耗时），
> 产物带 `-draft` 后缀、不覆盖正式成片；挑出要精修的镜头后用
> `--only` + `--force` 重跑。`--qa-retry N` 会在每镜生成后量帧间差异，
> 低于 2.0 判静帧并自动换 seed 重拍，最多 N 次。
>
> **角色圣经 + 静态检查**：项目可声明 `Character(id=..., look=..., anchor=...)`，
> 镜头写 `characters=("ling-shuang",)`，`shot_core()` 会把 look 逐字注入——
> 只写「same woman from {P1}」在接力帧主体不确定时会换人（S03 实测）。
> 实测**只加 look、保留单参考**就能把 S03 修回女侠；再加 A1 第二锚点会把
> 单镜从 4–9 分钟拖到 15+ 分钟，8GB 卡不划算，锚点只在确实需要时加。
> `h3 project lint <name>` 在提交前检查否定词、`{P2}` 占位符与参考图数量、
> 未知资产 id、第一镜 `prev`、`relay_at` 越界等；有 error 时退出码 1。
> `ProjectShot.relay_at` 可指定「结尾前多少秒」抽接力帧，默认 `-0.08`。
> `expected_motion="still"` 标记刻意静止的镜头，`--qa-retry` 只量不重拍；
> `ref_max_side` 可按镜头压小参考图（挂第二锚点时建议 768）。
>
> **配方锁**：`h3 project lock` 把每镜 seed/提示词/参考图 hash/产物 SHA 写进
> `work/clip/<项目>.recipe.json`，并把镜头标成 `pinned`。之后 `project run`
> 遇到 pinned 镜头只校验 SHA、**不重新生成**；要换版本必须先 `project unlock`。
> `h3 project verify` 能逐项指出哪一镜的输入或产物变了。

**16:9 与自定义画幅。** 视频端默认 1216×512（2.35:1）。要拍 16:9，
给镜头写 `video_res=(1024, 576)`——**首帧图和视频必须同一个画幅**，
只改首帧会让 i2v 把构图拉宽。`ProjectShot.video_res=None` 时行为不变。
《大明宫词》那条 15 秒对手戏就是 8 镜各自挂定妆照（不接力）、16:9、
原生中文对白，完整记录见 [docs/08](docs/08_项目实录_大明宫词.md)：

```powershell
python -m h3 project assets tang-palace
python -m h3 project run tang-palace --no-assemble
python scripts/assemble_tang_palace.py          # 裁 360 帧 → 调色 → 2K → 混音
python scripts/dump_project_prompts.py tang-palace   # 导出全部提示词
```

**它和 `h3 plan` 的根本区别在参考图的来源**：

| | `h3 plan`（`h3 gen`） | `h3 project` |
| --- | --- | --- |
| 参考图 | 资产底图，每镜独立挂 | **上一镜的视频末帧** |
| 人物一致性 | 靠参考图锚定，实测会换脸换装 | 靠接力锚定，天然连贯 |

**资产跟着项目走。** 项目可以自带资产底图（定妆照），定义写在
`h3/projects/<name>.py` 的 `Project(assets=(...))` 里，用
`h3 project assets <name>` 生成，产物落在 `work/assets/`。
换题材时不必去改《空山剑影》的制片计划（`h3/plan.py`）——那是武侠底座、
武侠人物，把赛博剑客挂在那张计划底下是错的归属。
**定妆照和成片必须共用同一份底座**（`Asset.style`），底座换了，
脸认准了但调子会分家，第一镜会把人物重掷一遍。

龙门客栈第一版（8 镜各自独立生成）量化之后：5 镜帧间差异 < 2.0（静帧级），
人物在镜与镜之间换脸换装，主体 RGB 均值从 170 漂到 93——读起来就是幻灯片。
换成末帧接力后：平均帧间差异 3.52 → **5.86**，静帧级镜头 **5/8 → 0/7**，
逐镜色调漂移收到逐通道 < 7。

**项目文件是 Python 模块**（`h3/projects/<name>.py`），不是 JSON——
为了能在文件里写清楚每一镜的设计意图（为什么用这个机位、为什么这一镜要拉长），
那些注释比参数本身更值钱。

**运行器把踩过的坑都固化了**（`h3/project_runner.py`）：末帧接力、
每镜声音分层、成片整体单增益响度归一化。显存/队列那一层抽在
`h3/session.py`：就绪 = 队列空 **且** 空闲显存 ≥ 2.5 GiB（ComfyUI 不会主动
卸载模型）、队列清理（客户端被 kill 提交的 prompt 不会取消）、失败重试、
CUDA 粘滞错误探测（进程还活着但 `/system_stats` 报 500 → 必须重启进程）。
`clip` / `story` / `web` 现在共用同一套守卫与重试。

**空镜必须断开接力**——零参考图 + 换 `styles/no-figures-wuxia.txt` 底座 +
描述里一个「人」字都不提。默认底座那句
`Peking opera inspired stylized martial poses` 是**人物激活器**，
H3-Image 又没有负向通道，少一样就会在空镜里冒出做京剧姿势的人。

**8GB 卡上的「启动参数救星组」。** 生图 OOM 的真正爆点不是参考图尺寸，
而是 `MiniMaxH3ImageConditioning` 节点要申请一块 **6.09 GiB 的连续显存**
（qwen3vl_32b 视觉编码器），此时显存已被 DiT 占掉 6.51 GiB——
压参考图、降首帧图分辨率都只压「激活」，压不动这块「权重」，
所以降级阶梯在这里必然无效。解法是三个 ComfyUI 标志一起上
（已固化进 `DEFAULT_COMFY_ARGS`）：

```
--disable-smart-memory --fast-disk --disable-pinned-memory
```

**三者缺一不可**：只加 `--disable-smart-memory` 虽不 OOM，但权重全回物理内存，
16 GB 机器的空闲内存掉到 0.27 GiB，单镜跑 10 分钟仍未出图；
三个齐用则**单镜 7.5 分钟稳出**（首帧图 ~270s + 视频 ~150s + 重启 45s），
无降级、无重试。细节见 `docs/04` §5.5、`docs/06` §21。

**风格包现在有四份现成的**：`styles/no-figures-wuxia.txt`（空镜武侠，
去掉人物激活器那句）、`styles/cyberpunk-blade-runner/`（1982 模拟科幻：35mm
变形宽银幕、琥珀配青、雨夜蒸汽、镜面湿地反光）、`styles/noir-1940s/`
（黑白硬光、百叶窗阴影、银盐颗粒）和 `styles/tang-palace/`（唐代宫廷：
烛火侧光、青灰暗调、纱幔、35mm 柔光，16:9）。目录式风格包还能带视频头部/音效规则：

```powershell
python -m h3 styles list
python -m h3 styles show noir-1940s
python -m h3 clip "雨夜街头，风衣男人点烟" --style noir-1940s --dry-run
```

换题材就复制 `styles/_template/` 改一份；同一批产物指向同一个风格包。

---

## 关键设计决策

**关掉提示词扩写（PE）分支。**
UI 工作流里 `TextGenerateV2` 会额外加载 `qwen3.5_9b_w4a8_gptq`（6.84 GiB）。
本仓库直接提供提示词成稿，整条 PE 分支不进 API 图，省下磁盘、显存和一次加载。

**手写 API 图，不做 UI→API 转换。**
UI 工作流混着 PE 分支、`ImageCompare` 调试节点和一个 Taxi 示例图。
手写 API 图更可控，而且每个输入键名都能对着 ComfyUI v0.45.0 源码逐个核对
（`images.image_1` 带点号、`shift_video` 不叫 `shift`、`RandomNoise` 用 `noise_seed`——
这几个键名写错一个，ComfyUI 就会直接拒绝整张图）。

**串行 + 断点续跑。**
8GB 显存上生图模型和视频模型不能同时驻留，任何时候只提交一个 prompt。
默认跳过已存在的产物，中途挂了重跑同一条命令即可接着走。

**裁剪时重编码，不用 `-c copy`。**
`-c copy` 配合 `-t` 只能在关键帧处断开，会丢首帧并造成音画不同步。

**显存不足时按阶梯退让，不直接报错收工。**
生图/视频两个阶段各自有一条阶梯：先压参考图（省得最多、画面代价最小），
再降首帧图分辨率，**最后**才减帧数——减帧会改时长，所以默认关着，
只在 `h3 clip` / `h3 story` 里用 `--allow-shorter` 显式打开；
`h3 project run` 永远不许（时轴写死，缩短一镜会让卡点全错）。
只在**确实 OOM** 时降级，API 图被拒之类的错误原地失败。降了就大声说：
每降一档打一行，结束时列出用掉的档位，减过帧还会报实际时长。

**失败即下一步。**
报错之后终端会追加 `原因：…` / `下一步：…`，能给出命令的直接给命令
（规则表在 `h3/advice.py`，覆盖 OOM、CUDA 粘滞、服务没起、API 图被拒、
无产物、超时、帧数网格、抽末帧、ffmpeg 缺失、前置产物缺失十类）。
批量任务同类只讲一次，不刷屏；**判不出来就什么都不说**，不瞎猜。

**每跑一个任务记一条耗时。**
`work/history.jsonl` 攒本机实测（失败也记，但不参与中位数），
`h3 predict` 用它把「要等多久」从猜测变成估算；预测记录的是**实际生效**的参数，
降级过的那一次不会被当成原始参数的样本。

---

## 文档索引

| 文档 | 什么时候看 |
| --- | --- |
| [01 部署指南](docs/01_部署指南.md) | 装环境、下模型、配虚拟内存 |
| [02 工作流与参数速查](docs/02_工作流与参数速查.md) | 改参数、接 API、核对节点键名 |
| [03 创作方案与提示词全表](docs/03_创作方案与提示词全表.md) | 改剧情、换提示词、查时轴 |
| [04 踩坑与排错手册](docs/04_踩坑与排错手册.md) | 出图不对、OOM、闪退、乱码 |
| [05 本机适配报告](docs/05_本机适配报告.md) | 本机怎么装、内存够不够、多久能跑完 |
| [06 命令行自动化参考](docs/06_命令行自动化参考.md) | 用 `h3` 跑流水线 |
| [07 多风格与风格包设计](docs/07_多风格与风格包设计.md) | StylePack / Project 分层、风格包格式、Phase 1 范围 |
| [08 项目实录 · 大明宫词](docs/08_项目实录_大明宫词.md) | 16:9 对手戏实战：8 镜提示词全文 / EDL / 调色混音链 / 质检 / 踩坑 |
| [09 龙门客栈项目复盘](docs/09_龙门客栈项目复盘.md) | 12 镜复盘：身份锚定 / 接力 / 动作 / QA / 交付经验 |
| [10 项目实录 · 雨夜东京](docs/10_项目实录_雨夜东京.md) | 20s 飙车实录：新建风格包 / 双锚点（人+车）/ 73 帧上限与 480 帧 EDL / 限幅混音 / 踩坑 |
| [13 项目实录 · 汴河荷风](docs/13_项目实录_汴河荷风.md) | 30s 宋式闲游：八拍九段 / 人物清瘦化 / 对切与收尾取舍 / 质检 |
| [14 汴河荷风 · 提示词全表](docs/14_汴河荷风_提示词全表.md) | 六张资产 + 九镜的运行时逐字提示词（图 + 三段式视频） |
| [15 汴河荷风 · 工程经验](docs/15_汴河荷风_工程经验与踩坑.md) | 8GB 显存 / 16GB 内存的两阶段生产、锚点陷阱、音效电平漂移 |
| [22 项目实录 · 娘子我爱你](docs/22_项目实录_娘子我爱你.md) | 30s 16:9 夫妻对手戏：四段末帧接力 / 一记耳光 / 无配乐 |
| [23 娘子我爱你 · 提示词全表](docs/23_娘子我爱你_提示词全表.md) | 定妆 + 五段的运行时逐字提示词（图 + 三段式视频） |
| [24 娘子我爱你 · 工程经验](docs/24_娘子我爱你_工程经验与踩坑.md) | 接力段开头不能剪、锁机位正向写法、loudnorm 与 720 帧 |
| [25 项目实录 · 深渊潮汐](docs/25_项目实录_深渊潮汐.md) | 15s 一镜到底：362 帧硬墙、175+192 末帧接力、尾帧锚定、原生水效 |
| [26 深渊潮汐 · 提示词全表](docs/26_深渊潮汐_提示词全表.md) | 风格底座 + 定妆/首帧/尾帧 + 两段长镜的运行时逐字提示词 |
| [27 深渊潮汐 · 工程经验](docs/27_深渊潮汐_工程经验与踩坑.md) | 17k+5 网格、last_frame、水与玻璃的写法、ffmpeg 9 与交付 |
| [styles/README](styles/README.md) | 风格包编写指南（模板、字段、音效、视频头部） |
| [kongshan/00 剧本与视听设计](docs/kongshan/00_剧本与视听设计_空山剑影.md) | 胡金铨美学拆解 + 20 秒卡秒剧本 |
| [kongshan/01 人物与分镜提示词全表](docs/kongshan/01_人物与分镜提示词全表.md) | 《空山剑影》人物与分镜提示词表 |

### 浏览器输入页：`h3 web` —— FastAPI

想「填个表就出片」，不想记命令行参数：

```powershell
pip install -e ".[web]"      # fastapi / uvicorn / python-multipart
python -m h3 web --port 8080
```

> 量化验收（`h3 project run --qa`）另装 `pip install -e ".[qa]"`；
> 两个都要就 `pip install -e ".[web,qa]"`。核心 `h3` 本身仍是零运行时依赖。

打开 <http://127.0.0.1:8080> 就是输入页。顶部有**两种模式**：

- **单场景**：核心提示词、运动描述、音效描述、参考图上传（多张）、帧数、种子、目标响度。
  两个按钮——**预览提示词**（只拼不跑，把首帧图提示词和「画面 / 环境声 / 配乐」三段式视频提示词摊开给你看）
  和**生成短片**（提交后轮询进度，完了直接内嵌播放器 + 下载）。
- **多场景**：写一整段故事，**拆分预览**会先告诉你会拆成几个镜头、每镜什么景别 / 运动 / 音效、
  预计多少分钟；确认后再跑，页面上每个镜头一张卡片，实时显示单镜进度。
  成片默认归一化到 -20 LUFS（多场景模式有独立的「成片响度」输入框）。

后端调的仍然是 `h3.clip.run_clip` 和 `h3.storyboard.run_story`，
所以**网页版和命令行出来的片子完全一致**。

### 项目运行台：`/projects`

同一个服务还挂了一个项目模式页面：<http://127.0.0.1:8080/projects>。
它列出 `h3/projects/*.py`，摊开每镜时长/是否接力/预计耗时，可以直接跑
`--from/--limit/--only/--skip`、草稿模式、`--qa-retry`、取消任务；
支持 `?project=dragon-inn` 直接深链到某个项目。后端仍是
`h3.project_runner.run_project`，与命令行同一条执行路径。

生成队列是**单 worker**——8GB 显存下并行采样会 OOM，点十次就是排十条队。
本机实测：首帧图 30 秒（冷启动 80 秒）+ 出视频 172 秒，
单场景端到端约 3 分半（冷启动约 5 分半），4 场景故事端到端 817.8 秒。

页面上的**取消任务**会 `POST /api/clips/{id}/cancel`（故事是
`/api/story/{id}/cancel`）：排队中的任务直接不跑，运行中的任务额外
`/interrupt` 打断当前采样，在下一个阶段/镜头边界停下；已经出好的镜头保留，
但不会拼成片。**Ctrl+C 退出服务时**也会先取消任务并清一次 ComfyUI 队列，
不会把一个还在采样的 prompt 留在 GPU 上。

> 服务能直接把显卡跑满，默认只绑 `127.0.0.1`。要从别的机器访问，请同时设 token：
> `python -m h3 web --host 0.0.0.0 --token <随机串>`（或 `H3_WEB_TOKEN`），
> 然后第一次用 `/?token=<随机串>` 打开。参考图上传上限 20 MiB，
> `refs` 只接受 `work/` 内的路径。


---

## 开发

```powershell
pip install -e ".[dev]"        # 测试 / lint / 打包 / web+qa 依赖
python -m pytest tests -q      # 819 项测试
python -m pytest tests --cov=h3 --cov-report=term-missing --cov-fail-under=70   # 覆盖率（基线 75%）
python -m ruff check h3 tests scripts   # 只开 E4/E7/E9/F/B，不跟风格较劲
python -m build --wheel        # 打包冒烟（CI 还会装进干净 venv 跑 backlot/h3 --version）
```

CI 跑：ruff、pytest（带覆盖率）、`scripts/sync_docs_prompts.py --check`、
`scripts/sync_test_count.py --check`，以及**打包冒烟**（build wheel →
干净 venv 安装 → `backlot --version` / `h3 --version` / `backlot plan`）。两个入口
都从同一个 `h3.cli:main` 出发，冒烟会一起验。单测有 5 分钟超时，
ffmpeg 子进程卡住不会把 CI 挂死。

测试覆盖：时轴连续性、17k+5 帧数网格、32 倍数与 ~4.2MP 分辨率约束、
参考图依赖关系、**提示词否定词回归**（守住「无 CFG 模型不写 `no XXX`」这条铁律）、
**产物输入指纹**（改提示词 / 改 seed / 换参考图必须重跑，参数没变必须跳过）、
**会话守卫**（队列 / 空显存 / 重启 / OOM 重试，clip 与 story 共用同一套）、
**story 两阶段批处理**（先图后视频、`--no-phase-split` 对照、阶段边界只切换一次）、
**qa rawvideo 抽帧**（不落逐帧 PNG、只留一张中间帧、运动量判静帧）、
**启动参数单一来源**（README / ps1 / 报错提示不许抄漏 8GB 救星组）、
API 图键名与非法参数拦截、ffmpeg 命令拼装、画幅裁切与音频响度归一化、
**控制台输出编码自适应**（中文 Windows 上不乱码）、CLI 端到端、**FastAPI 输入页的 HTTP 路径**（提交 / 轮询 / 产物读取 / 路径穿越拦截 / 单 worker 队列 / **取消与退出清理**）、
**故事自动分镜**（拆分规则、否定词剥离、景别 / 运动派生、场景数硬上限、拼接、
成片响度只归一化一次、API 契约）、**失败诊断**（OOM 与 CUDA 粘滞不能判反、
判不出来就不说话、批量同类只讲一次）、**OOM 阶梯降级**（只在 OOM 时降、
降级后的参数真的被下一次提交用上、减帧默认关闭、历史记实际生效值）、
**耗时预估**（坏行容错、实测 → 外推 → 基线三级回退、**按生产阶段隔离样本**）、
**提交前 API 图校验**（`/object_info` 键名/悬空链接拦截）、**编排级路径**
（`run_graph` 落盘与 staging 清理、`run_project` 的分段跑护栏 / 重试 / QA 门禁）、
**量化验收**（静帧与色调阈值、缺依赖时不阻塞出片）、
**Web 安全边界**（token / 上传上限 / 参考图越界拒绝）。

---

## 许可

- 模型全部来自 [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3)、
  [Comfy-Org/MiniMax-H3-Image](https://huggingface.co/Comfy-Org/MiniMax-H3-Image)，
  同一批文件在 [ModelScope](https://modelscope.cn/models/Comfy-Org/MiniMax-H3) 有镜像（国内走这个，快两个数量级）。
- 社区 4 步蒸馏权重
  [berryber09/MiniMax-H3-FastH3-VSA-4step-pruned-w4a8](https://huggingface.co/berryber09/MiniMax-H3-FastH3-VSA-4step-pruned-w4a8)
  因为没有 ModelScope 镜像、实测只有 0.03–0.34 MB/s，本仓库改走官方
  「主模型 + Turbo LoRA」路线（见 [docs/01 §3.4](docs/01_部署指南.md)）。
- 模型权重遵循各自的社区许可协议，本仓库不重新分发任何权重。
