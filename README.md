# MiniMax H3 + H3-Image 本地短片流水线

> 用**单张 8GB 显卡**在本地跑通「参考图 → 分镜图 → 带原生音效的视频 → 20 秒成片」的完整工程化实现。

本仓库复刻自 [hiwise/comfyui](https://github.com/hiwise/comfyui/tree/main/minimax-h3%26h3-image) 的
《空山剑影》工作流，并在其之上补齐了上游**没有公开**的部分：

| 上游提供了 | 本仓库补齐 |
| --- | --- |
| 2 份 ComfyUI UI 工作流 | **API 版的自动化工具链**（`h3` 命令行） |
| 2 篇创作方案文档 | **A1–A5 / S01–S10 全部提示词成稿**（上游只有摘要） |
| 部署要点概述 | **逐节点 API 键名速查**（直接摘自 ComfyUI v0.45.0 源码） |
| 3 条实战踩坑记录 | **扩展排错手册** + 280 项自动回归测试 |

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

## 快速开始

```powershell
# ① 装 ComfyUI（复用系统已装的 torch，省 2.5GB 磁盘）
powershell -ExecutionPolicy Bypass -File scripts\setup_comfyui.ps1 `
    -ComfyRoot C:\ComfyUI -ModelsRoot D:\ComfyUI-models -ReuseSystemTorch

# ② 下模型（约 47.28 GiB，自动挑源 + 校验 sha256）
powershell -ExecutionPolicy Bypass -File scripts\download_models.ps1 -ComfyRoot C:\ComfyUI

# ③ 体检
python -m h3 doctor --comfy-root C:\ComfyUI

# ④ 起 ComfyUI（8GB 显存专用参数）
C:\ComfyUI\venv\Scripts\python.exe C:\ComfyUI\main.py `
    --preview-method none --use-split-cross-attention --reserve-vram 1.0

# ⑤ 跑流水线
python -m h3 gen assets     # 5 张资产底图
python -m h3 gen shots      # 10 张分镜图
python -m h3 gen video      # 10 段带音效视频
python -m h3 assemble       # 20.0s 成片
```

> 本机（RTX 4060 8GB / **16GB 内存**）建议把 ⑤ 拆成两次跑，中间重启 ComfyUI。
> 分镜图阶段再加 `--ref-max-side 1536` 压参考图，能把双参考图镜头的
> 冷启动从 19 分钟压到 5.5 分钟。
> 详见 [docs/05 本机适配报告](docs/05_本机适配报告.md)。

---

## 目录结构

```
minimax-h3/
├── README.md                       本文件
├── docs/
│   ├── 01_部署指南.md               ComfyUI 0.45+ / 模型清单 / 虚拟内存 / ffmpeg
│   ├── 02_工作流与参数速查.md        逐节点说明 + API 键名对照表 + 完整 API 图
│   ├── 03_创作方案与提示词全表.md     A1–A5 / S01–S10 全部提示词成稿
│   ├── 04_踩坑与排错手册.md          实战坑 + 扩展排错 + 出片自检清单
│   ├── 05_本机适配报告.md            本机硬件实测与落地顺序
│   ├── 06_命令行自动化参考.md         h3 工具完整用法
│   ├── showcase.html               项目总览页（自包含单文件，可直接浏览器打开）
│   └── upstream/                    上游原始文档（剧本与视听设计、提示词全表）
├── workflows/                      上游 3 份 ComfyUI UI 工作流（可直接拖进浏览器）
├── h3/                             流水线工具（纯标准库，零第三方依赖）
│   ├── config.py                   路径与模型注册表（含精确字节数 / sha256）
│   ├── prompts.py                  风格底座与提示词拼装
│   ├── plan.py                     制片计划：资产表 / 分镜表 / 时轴（唯一事实来源）
│   ├── graphs.py                   ComfyUI API 图构建器 + 校验器
│   ├── client.py                   ComfyUI HTTP 客户端
│   ├── runner.py                   批量调度（断点续跑、串行、计时）
│   ├── assemble.py                 ffmpeg 裁剪 / 拼接 / 淡入淡出
│   ├── console.py                  控制台输出编码自适应（中文 Windows 不乱码）
│   ├── clip.py                     旁路入口：给一句提示词就出一段带音效的视频
│   ├── doctor.py                   环境体检
│   ├── cli.py                      命令行入口
│   └── web/                        FastAPI 输入页（可选依赖，见下）
├── scripts/                        setup / download_models / run_h3 / run_pipeline / sync_docs_prompts
└── tests/                          280 项 pytest 回归测试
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
上游实测这一项就省下约 6 分钟。

### 旁路入口：`h3 clip` —— 给一句提示词就出视频

成片流水线要求先把资产、分镜、时轴**全部写死**才能批量出片。
但探索阶段要的是「改一句话立刻看到画面」，所以另开了一条旁路，**不碰 `h3/plan.py`**：

```powershell
# 挂参考图锁住人物造型
python -m h3 clip "the same woman from {P1} running fast along a moonlit rooftop" `
    --ref work\assets\A1.png --name rooftop --motion "she runs fast, the camera tracks her"
```

它自动完成「首帧图（2048×864）→ 图生视频（1216×512 / 73 帧 / 24fps / **带原生音效**）」两步，
风格底座与成片流水线**逐字共用同一份** `STYLE_BIBLE`，两边的片子调子不会飘。
产物落在 `work/clip/`。

> 三条铁律和成片流水线完全一致：场景描述不写 `no XXX`、帧数落在 `17k+5` 网格、
> 风格底座逐字复用。

---

## 关键设计决策

**关掉提示词扩写（PE）分支。**
上游 UI 工作流里 `TextGenerateV2` 会额外加载 `qwen3.5_9b_w4a8_gptq`（6.84 GiB）。
本仓库直接提供提示词成稿，整条 PE 分支不进 API 图，省下磁盘、显存和一次加载。

**手写 API 图，不做 UI→API 转换。**
上游的 UI 工作流混着 PE 分支、`ImageCompare` 调试节点和一个 Taxi 示例图。
手写 API 图更可控，而且每个输入键名都能对着 ComfyUI v0.45.0 源码逐个核对
（`images.image_1` 带点号、`shift_video` 不叫 `shift`、`RandomNoise` 用 `noise_seed`——
这几个键名写错一个，ComfyUI 就会直接拒绝整张图）。

**串行 + 断点续跑。**
8GB 显存上生图模型和视频模型不能同时驻留，任何时候只提交一个 prompt。
默认跳过已存在的产物，中途挂了重跑同一条命令即可接着走。

**裁剪时重编码，不用 `-c copy`。**
`-c copy` 配合 `-t` 只能在关键帧处断开，会丢首帧并造成音画不同步。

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
| [upstream/00 剧本与视听设计](docs/upstream/00_剧本与视听设计_空山剑影.md) | 胡金铨美学拆解 + 20 秒卡秒剧本 |
| [upstream/01 人物与分镜提示词全表](docs/upstream/01_人物与分镜提示词全表.md) | 上游原始提示词表 |

### 浏览器输入页：`h3 web` —— FastAPI

想「填个表就出片」，不想记命令行参数：

```powershell
pip install fastapi uvicorn python-multipart
python -m h3 web --port 8080
```

打开 <http://127.0.0.1:8080> 就是输入页：核心提示词、运动描述、音效描述、
参考图上传（多张）、帧数、种子、目标响度，外加两个按钮——

- **预览提示词**：只拼不跑，把首帧图提示词和「画面 / 环境声 / 配乐」三段式视频提示词摊开给你看；
- **生成短片**：提交后轮询进度，完了直接内嵌播放器 + 下载。

后端调的仍然是 `h3.clip.run_clip`，所以**网页版和命令行出来的片子完全一致**。

生成队列是**单 worker**——8GB 显存下并行采样会 OOM，点十次就是排十条队。
本机实测一次 clip：出图 80.1 秒 + 出视频 260.7 秒，**端到端约 5 分半**。

> 服务能直接把显卡跑满，默认只绑 `127.0.0.1`，且没有任何访问控制。


---

## 开发

```powershell
python -m pytest tests -q     # 280 项测试
```

测试覆盖：时轴连续性、17k+5 帧数网格、32 倍数与 ~4.2MP 分辨率约束、
参考图依赖关系、**提示词否定词回归**（守住「无 CFG 模型不写 `no XXX`」这条铁律）、
API 图键名与非法参数拦截、ffmpeg 命令拼装、画幅裁切与音频响度归一化、
**控制台输出编码自适应**（中文 Windows 上不乱码）、CLI 端到端、**FastAPI 输入页的 HTTP 路径**（提交 / 轮询 / 产物读取 / 路径穿越拦截 / 单 worker 队列）。

---

## 许可与来源

- 文档与工作流改编自 [hiwise/comfyui](https://github.com/hiwise/comfyui) 的 `minimax-h3&h3-image` 资料包。
- 模型全部来自 [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3)、
  [Comfy-Org/MiniMax-H3-Image](https://huggingface.co/Comfy-Org/MiniMax-H3-Image)，
  同一批文件在 [ModelScope](https://modelscope.cn/models/Comfy-Org/MiniMax-H3) 有镜像（国内走这个，快两个数量级）。
- 上游工作流原本用的社区 4 步蒸馏权重
  [berryber09/MiniMax-H3-FastH3-VSA-4step-pruned-w4a8](https://huggingface.co/berryber09/MiniMax-H3-FastH3-VSA-4step-pruned-w4a8)
  因为没有 ModelScope 镜像、实测只有 0.03–0.34 MB/s，本仓库改走官方
  「主模型 + Turbo LoRA」路线（见 [docs/01 §3.4](docs/01_部署指南.md)）。
- 模型权重遵循各自的社区许可协议，本仓库不重新分发任何权重。
